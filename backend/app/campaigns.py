from datetime import timedelta
from decimal import Decimal
from math import ceil
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError

from app.agent_configuration import agent_configuration
from app.database import set_tenant
from app.models import Agent, CallJob, Campaign, Contact
from app.providers import Language
from app.security import Admin, DB, audit, require_origin
from app.telephony.lifecycle import TERMINAL, now, quote
from app.telephony.models import TelephoneCall
from app.telephony.routes import Initiate
from app.telephony.service import row

router = APIRouter(prefix="/api/v1/campaigns")
write = [Depends(require_origin)]


class CampaignInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=2, max_length=120, pattern=r"^[^\x00-\x1f\x7f]+$")
    agent_id: UUID
    contacts: list[UUID] = Field(min_length=1, max_length=40)
    language: Language = "te-IN"
    start_at: AwareDatetime | None = None
    attempts_per_hour: int = Field(default=120, ge=30, le=300)
    spending_limit_inr: Decimal = Field(default=Decimal(25), gt=0, le=1000, decimal_places=2)
    scenario: Literal["busy", "unanswered", "answered"] = "unanswered"


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["start", "pause", "resume", "stop"]


def view(campaign, total=0, finished=0, estimates=Decimal(0)):
    state = "completed" if campaign.status == "scheduled" and total and total == finished else campaign.status
    summary = campaign.configuration.get("admission", {})
    return {"id": campaign.id, "name": campaign.name, "status": state, "planned": len(campaign.configuration.get("contacts", [])),
            "queued_total": total, "finished": finished, "estimated_inr": str(estimates),
            "skipped": summary.get("skipped", 0), "schedule": campaign.configuration.get("start_at")}


@router.get("")
async def list_campaigns(db: DB, actor: Admin):
    totals = (select(CallJob.campaign_id.label("campaign_id"), func.count(TelephoneCall.id).label("total"),
                     func.count(TelephoneCall.ended_at).label("finished"),
                     func.sum(TelephoneCall.cost_inr).label("estimated"))
              .join(TelephoneCall, and_(TelephoneCall.job_id == CallJob.id,
                                       TelephoneCall.organization_id == CallJob.organization_id))
              .where(CallJob.organization_id == actor.organization_id, CallJob.campaign_id.is_not(None))
              .group_by(CallJob.campaign_id).subquery())
    configured = (await db.execute(select(Campaign, totals.c.total, totals.c.finished, totals.c.estimated)
        .outerjoin(totals, totals.c.campaign_id == Campaign.id)
        .where(Campaign.organization_id == actor.organization_id).order_by(Campaign.created_at.desc()).limit(50))).all()
    return [view(entry, total or 0, finished or 0, estimate or Decimal(0)) for entry, total, finished, estimate in configured]


@router.post("", status_code=201, dependencies=write)
async def create(data: CampaignInput, db: DB, actor: Admin):
    org = actor.organization_id
    agent = await row(db, Agent, org, data.agent_id)
    if not agent or not agent.active:
        raise HTTPException(404, "Active agent not found")
    if data.language not in agent_configuration(agent).supported_languages:
        raise HTTPException(422, "Campaign language is unavailable for this agent")
    if data.start_at and data.start_at > now() + timedelta(days=7):
        raise HTTPException(422, "Choose a start time within the next seven days")
    data.contacts = list(dict.fromkeys(data.contacts))
    count = await db.scalar(select(func.count(Contact.id)).where(Contact.organization_id == org,
        Contact.id.in_(data.contacts), Contact.synthetic_phone.is_(True)))
    if count != len(data.contacts):
        raise HTTPException(404, "Choose fictional contacts in this workspace")
    campaign = Campaign(organization_id=org, agent_id=agent.id, name=data.name,
                        configuration=data.model_dump(mode="json", exclude={"name", "agent_id"}))
    db.add(campaign)
    try:
        await db.flush()
        await audit(db, org, actor.user_id, "campaign.create", campaign.id)
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Campaign name already exists") from None
    return view(campaign)


@router.post("/{identifier}/command", dependencies=write)
async def command(identifier: UUID, data: Command, request: Request, db: DB, actor: Admin):
    org, action = actor.organization_id, data.action
    service = request.app.state.telephone
    campaign = await row(db, Campaign, org, identifier, lock=True)
    if not campaign:
        raise HTTPException(404, "Campaign not found")
    transitions = {("draft", "start"): "scheduled", ("scheduled", "pause"): "paused", ("paused", "resume"): "scheduled",
                   ("draft", "stop"): "cancelled", ("scheduled", "stop"): "cancelled", ("paused", "stop"): "cancelled",
                   ("cancelled", "stop"): "cancelled"}
    state = transitions.get((campaign.status, action))
    if not state:
        raise HTTPException(409, "Campaign action is unavailable in its current state")
    calls = []
    if action == "start":
        if "contacts" not in campaign.configuration:
            raise HTTPException(409, "Create a new campaign with a contact list")
        profile = CampaignInput.model_validate({"name": campaign.name, "agent_id": campaign.agent_id, **campaign.configuration})
        maximum = quote(service.config, service.config.call_seconds, service.config.voice_reserve_inr).total
        budget = profile.spending_limit_inr
        start = max(now(), profile.start_at) if profile.start_at else now()
        gap = ceil(3600 / min(profile.attempts_per_hour, service.config.org_attempts_hour))
        for contact_id in profile.contacts:
            if maximum > budget:
                break
            try:
                async with db.begin_nested():
                    call = await service.create(db, actor, Initiate(
                        key=f"cm-{campaign.id.hex}-{contact_id.hex}", contact_id=contact_id,
                        agent_id=profile.agent_id, language=profile.language, scenario=profile.scenario,
                    ), campaign_id=campaign.id, scheduled_at=start + timedelta(seconds=gap * len(calls)))
            except HTTPException as error:
                if error.status_code != 409:
                    raise
            else:
                calls.append(call)
                budget -= maximum
        if not calls:
            raise HTTPException(409, "No selected contacts passed consent, calling hours and budget checks")
        campaign.configuration = campaign.configuration | {"admission": {"skipped": len(profile.contacts) - len(calls)}}
    campaign.status = state
    await audit(db, org, actor.user_id, f"campaign.{action}", identifier)
    await db.commit()
    if action == "stop":
        # Release the campaign row before locking calls, matching the worker's lock order.
        await set_tenant(db, org)
        open_calls = (await db.scalars(select(TelephoneCall).join(CallJob, and_(
            CallJob.id == TelephoneCall.job_id, CallJob.organization_id == TelephoneCall.organization_id,
        )).where(TelephoneCall.organization_id == org, CallJob.campaign_id == identifier,
                 TelephoneCall.status.not_in(TERMINAL)).order_by(TelephoneCall.id).with_for_update(of=TelephoneCall))).all()
        for call in open_calls:
            await service.apply(db, call, "cancelled", "admin:campaign-stopped")
        await db.commit()
        for call in open_calls:
            await service.publish(call)
    for call in calls:
        await service.publish(call)
    return view(campaign, len(calls))
