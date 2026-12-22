import csv
from io import StringIO
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.models import Agent, CallSession, ConsentRecord, Contact, TranscriptTurn
from app.security import Admin, CurrentUser, DB, audit, require_origin
from app.telephony.lifecycle import ACTIONS, PURPOSE, STATES, TERMINAL, now, quote
from app.telephony.models import TelephoneCall, TelephoneEvent, TelephoneHandoff
from app.telephony.service import outcome, row, seed_fixtures

router = APIRouter(prefix="/api/v1/telephony")
write = [Depends(require_origin)]


class Initiate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=16, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    contact_id: UUID
    agent_id: UUID
    language: Literal["te-IN", "hi-IN", "en-IN", "auto"] = "auto"
    direction: Literal["outbound", "inbound"] = "outbound"
    category: Literal["service", "promotional"] = "service"
    scenario: Literal["manual", "busy", "unanswered", "rejected", "answered"] = "manual"


class SimulationEvent(BaseModel):
    target: Literal["ringing", "answered", "busy", "unanswered", "rejected", "on_hold",
                    "transferring", "in_progress", "completed", "cancelled", "failed"]
    key: str = Field(min_length=8, max_length=70, pattern=r"^[A-Za-z0-9_-]+$")


class Outcome(BaseModel):
    kind: str = Field(max_length=40)
    customer_confirmed: bool = False


class HandoffUpdate(BaseModel):
    state: Literal["acknowledged", "dismissed"]


class ConsentUpdate(BaseModel):
    category: Literal["service", "promotional"]
    decision: Literal["granted", "withdrawn", "denied"]
    source: Literal["synthetic_test_confirmation"]
    expires_at: AwareDatetime | None = None


def call_keys(call, session, contact, agent):
    return {"id": call.id, "status": call.status, "direction": call.direction, "language": call.language,
            "created_at": call.created_at, "started_at": call.started_at, "connected_at": call.connected_at,
            "ended_at": call.ended_at, "agent": agent.name, "masked_number": "•••• " + contact.phone_e164[-4:],
            "connected_seconds": session.connected_seconds if call.ended_at else max(0, int((now() - call.connected_at).total_seconds()))
            if call.connected_at else 0, "billed_seconds": call.billed_seconds, "outcome": call.outcome, "failure": call.failure,
            "estimated_inr": str(call.cost_inr), "simulation": True}


def scoped_calls(org):
    return select(TelephoneCall, CallSession, Contact, Agent).join(CallSession,
        (CallSession.id == TelephoneCall.session_id) & (CallSession.organization_id == TelephoneCall.organization_id)
    ).join(Contact, (Contact.id == TelephoneCall.contact_id) & (Contact.organization_id == TelephoneCall.organization_id)
    ).join(Agent, (Agent.id == TelephoneCall.agent_id) & (Agent.organization_id == TelephoneCall.organization_id)
    ).where(TelephoneCall.organization_id == org)


@router.get("/options")
async def options(request: Request, db: DB, actor: CurrentUser):
    org = actor.organization_id
    agents = (await db.scalars(select(Agent).where(Agent.organization_id == org, Agent.active.is_(True))
                               .order_by(Agent.name).limit(100))).all()
    contacts = (await db.scalars(select(Contact).where(Contact.organization_id == org, Contact.synthetic_phone.is_(True))
                                 .order_by(Contact.display_name).limit(100))).all()
    return {"mode": "mock", "disabled": request.app.state.telephone.config.disabled,
            "can_start": actor.role == "admin", "transcripts_enabled": request.app.state.telephone.config.retain_transcripts,
            "agents": [{"id": item.id, "name": item.name, "language": item.language} for item in agents],
            "contacts": [{"id": item.id, "name": item.display_name, "masked_number": "•••• "+item.phone_e164[-4:]} for item in contacts]}


@router.post("/fixtures", dependencies=write)
async def fixtures(db: DB, actor: Admin, amount: int = Query(4, ge=1, le=100)):
    await seed_fixtures(db, actor.organization_id, amount)
    await audit(db, actor.organization_id, actor.user_id, "telephone_seed_fixtures")
    await db.commit()
    return {"status": "ready"}


@router.post("/calls", dependencies=write)
async def create(data: Initiate, request: Request, db: DB, actor: Admin):
    service = request.app.state.telephone
    call = await service.create(db, actor, data)
    await db.commit()
    await service.publish(call)
    return {"id": call.id, "status": call.status, "simulation": True}


@router.post("/contacts/{identifier}/consent", dependencies=write)
async def set_consent(identifier: UUID, data: ConsentUpdate, db: DB, actor: Admin):
    org, at = actor.organization_id, now()
    contact = await row(db, Contact, org, identifier, lock=True)
    if not contact or not contact.synthetic_phone:
        raise HTTPException(404, "Synthetic contact not found")
    if data.expires_at is not None and (data.decision != "granted" or data.expires_at <= at):
        raise HTTPException(422, "A consent expiry must be in the future")
    db.add(ConsentRecord(organization_id=org, contact_id=contact.id, purpose=PURPOSE[data.category],
            decision="revoked" if data.decision == "withdrawn" else data.decision, source=data.source,
            captured_at=at, expires_at=data.expires_at))
    await audit(db, org, actor.user_id, "telephone_consent_changed", contact.id)
    await db.commit()
    return {"decision": data.decision, "category": data.category}


@router.get("/calls")
async def list_calls(db: DB, actor: CurrentUser, status: str = "", q: str = Query("", max_length=80),
                     page: int = Query(1, ge=1, le=1000), per_page: int = Query(20, ge=1, le=50)):
    stmt = scoped_calls(actor.organization_id)
    if status:
        if status not in STATES:
            raise HTTPException(422, "Unknown call state")
        stmt = stmt.where(TelephoneCall.status == status)
    if q:
        try:
            identifier = UUID(q)
        except ValueError:
            stmt = stmt.where(Agent.name.icontains(q, autoescape=True) | Contact.phone_e164.endswith(q, autoescape=True))
        else:
            stmt = stmt.where(TelephoneCall.id == identifier)
    result = (await db.execute(stmt.order_by(TelephoneCall.created_at.desc(), TelephoneCall.id)
                               .offset((page-1)*per_page).limit(per_page+1))).all()
    items = [call_keys(*item) for item in result[:per_page]]
    if items:
        calls = [item["id"] for item in items]
        handoffs = (await db.execute(select(TelephoneHandoff.call_id, TelephoneHandoff.state).where(
            TelephoneHandoff.organization_id == actor.organization_id, TelephoneHandoff.call_id.in_(calls)))).all()
        by_call = {}
        for call_id, state in handoffs:
            by_call.setdefault(call_id, []).append(state)
        for item in items:
            statuses = by_call.get(item["id"], ())
            item["handoff_status"] = "pending" if "pending" in statuses else "reviewed" if statuses else None
    return {"items": items, "page": page, "has_more": len(result) > per_page}


@router.get("/export")
async def export(db: DB, actor: Admin):
    rows = (await db.execute(scoped_calls(actor.organization_id).order_by(TelephoneCall.created_at.desc()).limit(1000))).all()
    output = StringIO(newline="")
    writer = csv.writer(output)
    columns = ["id", "masked_number", "agent", "direction", "language", "status", "started_at",
               "ended_at", "connected_seconds", "outcome", "estimated_inr"]
    writer.writerow(columns)
    for objects in rows:
        data = call_keys(*objects)
        values = [str(data[k]) if data[k] is not None else "" for k in columns]
        writer.writerow(["'" + value if value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")) else value for value in values])
    await audit(db, actor.organization_id, actor.user_id, "telephone_export")
    await db.commit()
    return Response(output.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="simulated-calls.csv"'})


@router.get("/calls/{identifier}")
async def detail(identifier: UUID, request: Request, db: DB, actor: CurrentUser):
    org = actor.organization_id
    item = (await db.execute(scoped_calls(org).where(TelephoneCall.id == identifier))).one_or_none()
    if not item:
        raise HTTPException(404, "Call not found")
    call, session, _, _ = item
    events = (await db.scalars(select(TelephoneEvent).where(TelephoneEvent.organization_id == org,
        TelephoneEvent.call_id == call.id).order_by(TelephoneEvent.occurred_at, TelephoneEvent.created_at).limit(250))).all()
    handoffs = (await db.scalars(select(TelephoneHandoff).where(TelephoneHandoff.organization_id == org,
                                                              TelephoneHandoff.call_id == call.id))).all()
    summary = call_keys(*item)
    if call.connected_at and not call.ended_at:
        summary["estimated_inr"] = str(quote(request.app.state.telephone.config, summary["connected_seconds"]).total)
    return summary | {"timeline": [{"event": item.event, "applied": item.applied, "at": item.occurred_at} for item in events],
        "handoffs": [{"id": item.id, "kind": item.kind, "state": item.state, "confirmed_at": item.confirmed_at} for item in handoffs],
        "provider_reference": session.provider_call_id if actor.role == "admin" else None,
        "usage": call.metrics, "actual_inr": "0",
        "transcripts_enabled": actor.role == "admin" and request.app.state.telephone.config.retain_transcripts}


@router.get("/calls/{identifier}/status")
async def call_status(identifier: UUID, db: DB, actor: CurrentUser):
    org = actor.organization_id
    result = (await db.execute(select(TelephoneCall.status, CallSession.provider_call_id).join(CallSession,
        (CallSession.id == TelephoneCall.session_id) & (CallSession.organization_id == TelephoneCall.organization_id))
        .where(TelephoneCall.organization_id == org, TelephoneCall.id == identifier))).one_or_none()
    if result is None:
        raise HTTPException(404, "Call not found")
    return {"status": result.status, "provider_reference": result.provider_call_id if actor.role == "admin" else None}


@router.get("/calls/{identifier}/transcript")
async def transcript(identifier: UUID, request: Request, db: DB, actor: Admin):
    org = actor.organization_id
    call = await row(db, TelephoneCall, org, identifier)
    if not call or not request.app.state.telephone.config.retain_transcripts:
        raise HTTPException(404, "Transcript unavailable")
    turns = (await db.scalars(select(TranscriptTurn).where(TranscriptTurn.organization_id == org,
             TranscriptTurn.session_id == call.session_id).order_by(TranscriptTurn.sequence).limit(150))).all()
    await audit(db, org, actor.user_id, "telephone_transcript_viewed", call.id)
    await db.commit()
    return [{"sequence": item.sequence, "speaker": item.speaker, "language": item.language, "text": item.content} for item in turns]


@router.post("/calls/{identifier}/event", dependencies=write)
async def simulate(identifier: UUID, data: SimulationEvent, request: Request, db: DB, actor: Admin):
    service, org = request.app.state.telephone, actor.organization_id
    call = await row(db, TelephoneCall, org, identifier, lock=True)
    if not call:
        raise HTTPException(404, "Call not found")
    if service.config.disabled and data.target not in {"completed", "cancelled"}:
        raise HTTPException(503, "Simulated calling is disabled")
    if data.target == "transferring" and not await db.scalar(select(TelephoneHandoff.id).where(
            TelephoneHandoff.organization_id == org, TelephoneHandoff.call_id == call.id,
            TelephoneHandoff.kind == "human_assistance_requested", TelephoneHandoff.state != "dismissed")):
        raise HTTPException(409, "Record a confirmed human assistance request before transfer")
    changed = await service.apply(db, call, data.target, "manual:" + data.key)
    if changed and call.status not in TERMINAL:
        call.due_at = call.expires_at
    if changed:
        if data.target in TERMINAL:
            session = await row(db, CallSession, org, call.session_id)
            if session.provider_call_id:
                await service.provider.end_call(session.provider_call_id)
        await audit(db, org, actor.user_id, "telephone_simulation_event", call.id)
    await db.commit()
    await service.publish(call)
    return {"applied": changed, "status": call.status}


@router.post("/calls/{identifier}/outcome", dependencies=write)
async def save_outcome(identifier: UUID, data: Outcome, request: Request, db: DB, actor: Admin):
    org = actor.organization_id
    call = await row(db, TelephoneCall, org, identifier, lock=True)
    if not call:
        raise HTTPException(404, "Call not found")
    if data.kind not in ACTIONS or (call.connected_at is None and data.kind != "do_not_contact"):
        raise HTTPException(409, "This outcome requires an answered conversation")
    if data.kind in {"do_not_contact", "wrong_number"} and not data.customer_confirmed:
        raise HTTPException(422, "Customer confirmation is required")
    await outcome(db, call, data.kind, data.customer_confirmed)
    if data.kind == "do_not_contact" and call.status not in TERMINAL:
        await request.app.state.telephone.apply(db, call, "completed" if call.connected_at else "cancelled", "opt-out")
    await audit(db, org, actor.user_id, "telephone_outcome_recorded", call.id)
    await db.commit()
    await request.app.state.telephone.publish(call)
    return {"outcome": call.outcome}


@router.post("/handoffs/{identifier}", dependencies=write)
async def update_handoff(identifier: UUID, data: HandoffUpdate, db: DB, actor: Admin):
    org = actor.organization_id
    item = await db.scalar(select(TelephoneHandoff).where(TelephoneHandoff.organization_id == org,
        TelephoneHandoff.id == identifier).with_for_update())
    if not item:
        raise HTTPException(404, "Handoff not found")
    if item.state != "pending" and item.state != data.state:
        raise HTTPException(409, "Handoff already reviewed")
    if item.state != data.state:
        item.state = data.state
        await audit(db, org, actor.user_id, "telephone_handoff_reviewed", item.call_id)
    await db.commit()
    return {"state": item.state}


@router.post("/plivo/{job_id}/{kind}")
async def inactive_plivo_webhook(job_id: UUID, kind: Literal["answer", "ring", "hangup"]):
    # Live ingress is disabled independently from the account credentials.
    raise HTTPException(404, "Live telephony is disabled")
