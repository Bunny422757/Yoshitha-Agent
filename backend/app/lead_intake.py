import asyncio
import hashlib
import secrets
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import and_, or_, select, text
from sqlalchemy.dialects.postgresql import insert

from app.agent_configuration import agent_configuration
from app.database import set_tenant
from app.models import Agent, Contact, LeadIntake, Organization, RealEstateProject
from app.providers import Language
from app.security import Admin, DB, Principal, audit, require_origin
from app.telephony.lifecycle import now, permitted
from app.telephony.models import TelephoneCall
from app.telephony.providers import SYNTHETIC
from app.telephony.routes import Initiate
from app.telephony.service import current_consent, is_suppressed, row

router = APIRouter(prefix="/api/v1/leads")


class LeadInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")
    phone_e164: str = Field(pattern=r"^[+][1-9][0-9]{7,14}$")
    agent_id: UUID
    project_id: UUID | None = None
    language: Language = "te-IN"
    budget_inr: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    location: str | None = Field(default=None, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")
    source: Literal["website", "crm", "landing_page", "import", "playground"]
    external_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-zA-Z0-9_.:-]+$")
    idempotency_key: str = Field(min_length=16, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    consent_evidence: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$")
    queue_simulation: bool = False


async def read_lead(request):
    if request.headers.get("content-type", "").split(";")[0].lower() != "application/json":
        raise HTTPException(415, "Lead intake accepts JSON")
    payload = bytearray()
    try:
        async with asyncio.timeout(4):
            async for chunk in request.stream():
                if len(payload) + len(chunk) > 8192:
                    raise HTTPException(413, "Lead payload is too large")
                payload.extend(chunk)
        return LeadInput.model_validate_json(payload)
    except TimeoutError:
        raise HTTPException(408, "Lead upload timed out") from None
    except ValidationError:
        raise HTTPException(422, "Invalid lead data") from None


def receipt(record, contact, call_id=None):
    return {"id": record.id, "status": record.status, "call_id": call_id, "job_id": record.job_id,
            "name": contact.display_name, "masked_phone": "•••• " + contact.phone_e164[-4:],
            "source": record.source, "external_id": record.external_id, "language": record.language,
            "budget_inr": record.budget_inr, "location": record.location, "created_at": record.created_at}


async def intake(request, db, actor, data):
    org = actor.organization_id
    service = request.app.state.telephone
    # Use the same lock order as manual telephone intake before touching contacts or call reservations.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:org, 4))"), {"org": str(org)})
    digest = hashlib.sha256(data.model_dump_json(exclude={"idempotency_key"}).encode()).hexdigest()
    previous_matches = (await db.scalars(select(LeadIntake).where(LeadIntake.organization_id == org, or_(
        LeadIntake.idempotency_key == data.idempotency_key,
        and_(LeadIntake.source == data.source, LeadIntake.external_id == data.external_id),
    )))).all()
    if previous_matches:
        previous = previous_matches[0]
        if len(previous_matches) != 1 or previous.request_digest != digest:
            raise HTTPException(409, "Lead identifier already belongs to a different request")
        contact = await row(db, Contact, org, previous.contact_id)
        call_id = await db.scalar(select(TelephoneCall.id).where(
            TelephoneCall.organization_id == org, TelephoneCall.job_id == previous.job_id)) if previous.job_id else None
        return receipt(previous, contact, call_id)
    agent = await row(db, Agent, org, data.agent_id)
    if not agent or not agent.active:
        raise HTTPException(404, "Active agent not found")
    if data.language not in agent_configuration(agent).supported_languages:
        raise HTTPException(422, "The agent does not support the requested language")
    if data.project_id and (not await row(db, RealEstateProject, org, data.project_id)
                            or (agent.project_id and agent.project_id != data.project_id)):
        raise HTTPException(404, "Project not available for this agent")
    await db.execute(insert(Contact).values(
        organization_id=org, display_name=data.name, phone_e164=data.phone_e164,
        synthetic_phone=bool(SYNTHETIC.fullmatch(data.phone_e164)),
    ).on_conflict_do_nothing(index_elements=["organization_id", "phone_e164"]))
    contact = await db.scalar(select(Contact).where(Contact.organization_id == org, Contact.phone_e164 == data.phone_e164))
    at, status, call = now(), "stored", None
    consent = await current_consent(db, org, contact.id, "service", at)
    if await is_suppressed(db, org, contact.phone_e164):
        status = "contact_suppressed"
    elif not consent or consent.source != data.consent_evidence:
        status = "consent_required"
    elif data.queue_simulation and contact.synthetic_phone:
        if not permitted(at, service.config.permitted_start, service.config.permitted_end):
            status = "outside_permitted_hours"
        else:
            try:
                async with db.begin_nested():
                    call = await service.create(db, actor, Initiate(
                        key="lead-" + digest[:48], contact_id=contact.id, agent_id=agent.id,
                        language=data.language, scenario="answered",
                    ))
            except HTTPException as error:
                if error.status_code not in {409, 503}:
                    raise
                status = "call_pending" if error.detail == "A call for this contact is already active" else "dispatch_unavailable"
            else:
                status = "queued"
    record = LeadIntake(organization_id=org, contact_id=contact.id, agent_id=agent.id,
        project_id=data.project_id or agent.project_id, job_id=call.job_id if call else None,
        language=data.language, external_id=data.external_id, source=data.source, idempotency_key=data.idempotency_key,
        request_digest=digest, consent_reference=data.consent_evidence, budget_inr=data.budget_inr,
        location=data.location, status=status)
    db.add(record)
    await db.flush()
    await audit(db, org, actor.user_id, "lead.accepted", record.id)
    await db.commit()
    if call:
        await service.publish(call)
    return receipt(record, contact, call.id if call else None)


@router.post("/preview", status_code=202, dependencies=[Depends(require_origin)])
async def preview(request: Request, db: DB, actor: Admin):
    data = await read_lead(request)
    if data.source != "playground" or not SYNTHETIC.fullmatch(data.phone_e164):
        raise HTTPException(422, "Lead Playground accepts only reserved fictional numbers")
    return await intake(request, db, actor, data)


@router.post("/intake", status_code=202)
async def webhook(request: Request, db: DB):
    settings = request.app.state.settings
    if not settings.lead_webhook_key:
        raise HTTPException(404, "Lead intake integration is disabled")
    header = request.headers.get("authorization", "")
    expected = "Bearer " + settings.lead_webhook_key.get_secret_value()
    if not header.isascii() or len(header) > 150 or not secrets.compare_digest(header, expected):
        raise HTTPException(401, "Invalid lead intake credentials")
    throttle = f"{settings.redis_namespace}:lead-intake"
    async with request.app.state.redis.pipeline(transaction=True) as pipe:
        attempts, _ = await pipe.incr(throttle).expire(throttle, 60, nx=True).execute()
    if attempts > 60:
        raise HTTPException(429, "Lead intake rate limit reached", {"Retry-After": "60"})
    org = await db.scalar(select(Organization).where(Organization.slug == settings.lead_webhook_workspace))
    if not org:
        raise HTTPException(503, "Lead workspace unavailable")
    data = await read_lead(request)
    if data.source == "playground" or data.queue_simulation:
        raise HTTPException(422, "Use the administrator Playground to schedule a simulation")
    await set_tenant(db, org.id)
    accepted = await intake(request, db, Principal(None, org.id, org.name, "integration"), data)
    return {field: accepted[field] for field in ("id", "status", "source", "external_id")}


@router.get("")
async def leads(db: DB, actor: Admin, offset: int = Query(0, ge=0, le=1_000_000)):
    records = (await db.execute(select(LeadIntake, Contact, TelephoneCall.id).join(Contact, and_(
        Contact.id == LeadIntake.contact_id, Contact.organization_id == LeadIntake.organization_id
    )).outerjoin(TelephoneCall, and_(
        TelephoneCall.job_id == LeadIntake.job_id, TelephoneCall.organization_id == LeadIntake.organization_id,
    )).where(LeadIntake.organization_id == actor.organization_id).order_by(
        LeadIntake.created_at.desc(), LeadIntake.id.desc()).offset(offset).limit(50))).all()
    return [receipt(*value) for value in records]
