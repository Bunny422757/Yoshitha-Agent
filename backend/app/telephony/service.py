import asyncio
from datetime import timedelta
from decimal import Decimal
from math import ceil
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.agent_configuration import agent_configuration
from app.database import set_tenant
from app.models import (Agent, CallJob, CallSession, Campaign, ConsentRecord, Contact, LeadOutcome, Organization,
                        SuppressionEntry, UsageRecord, User)
from app.security import audit
from app.telephony.lifecycle import HANDOFF, INDIA, PURPOSE, TERMINAL, now, permitted, quote, valid_transition
from app.telephony.models import TelephoneCall, TelephoneEvent, TelephoneHandoff
from app.telephony.providers import MockTelephonyProvider, ProviderError, SYNTHETIC
from app.telephony.queue import CallQueue, UNLOCK


async def row(db, model, org, identifier, *, lock=False):
    statement = select(model).where(model.organization_id == org, model.id == identifier)
    return await db.scalar(statement.with_for_update() if lock else statement)


async def event(db, call, kind, key, applied=True, occurred_at=None):
    db.add(TelephoneEvent(organization_id=call.organization_id, call_id=call.id, event=kind, event_key=key,
                          occurred_at=occurred_at or now(), applied=applied))


async def eligible(db, org, contact, category, direction, config, at, *, scheduled_at=None):
    if not contact or not contact.synthetic_phone or not SYNTHETIC.fullmatch(contact.phone_e164):
        return "contact_not_simulated"
    if await is_suppressed(db, org, contact.phone_e164):
        return "contact_suppressed"
    if direction == "inbound":
        return None
    if not permitted(scheduled_at or at, config.permitted_start, config.permitted_end):
        return "outside_permitted_hours"
    if not await current_consent(db, org, contact.id, category, at):
        return "consent_required"
    return None


async def is_suppressed(db, org, number):
    return bool(await db.scalar(select(SuppressionEntry.id).where(SuppressionEntry.organization_id == org,
                                                                  SuppressionEntry.phone_e164 == number)))


async def current_consent(db, org, contact_id, category, at):
    consent = await db.scalar(select(ConsentRecord).where(ConsentRecord.organization_id == org,
        ConsentRecord.contact_id == contact_id, ConsentRecord.purpose == PURPOSE[category],
        ConsentRecord.captured_at <= at, ConsentRecord.source != "")
        .order_by(ConsentRecord.captured_at.desc(), (ConsentRecord.decision == "granted"), ConsentRecord.id).limit(1))
    if not consent or consent.decision != "granted" or (consent.expires_at is not None and consent.expires_at <= at):
        return None
    return consent


async def seed_fixtures(db, org, amount):
    for suffix in range(amount):
        phone = f"+120255501{suffix:02}"
        item = await db.scalar(insert(Contact).values(organization_id=org, display_name=f"Synthetic contact {suffix+1:02}",
            phone_e164=phone, synthetic_phone=True).on_conflict_do_nothing(
                index_elements=["organization_id", "phone_e164"]).returning(Contact.id))
        if item:
            db.add(ConsentRecord(organization_id=org, contact_id=item, purpose=PURPOSE["service"], decision="granted",
                                 source="synthetic_playground", captured_at=now(), expires_at=now() + timedelta(days=365)))


async def outcome(db, call, kind, confirmed):
    if kind in HANDOFF and not confirmed:
        raise HTTPException(422, "Customer confirmation is required to record a handoff")
    org = call.organization_id
    if kind == "do_not_contact":
        contact = await row(db, Contact, org, call.contact_id, lock=True)
        await db.execute(insert(SuppressionEntry).values(organization_id=org, phone_e164=contact.phone_e164,
            reason="telephone_opt_out").on_conflict_do_nothing(index_elements=["organization_id", "phone_e164"]))
    existing = await db.scalar(select(LeadOutcome.id).where(LeadOutcome.organization_id == org,
        LeadOutcome.session_id == call.session_id, LeadOutcome.outcome == kind).limit(1))
    if not existing:
        db.add(LeadOutcome(organization_id=org, contact_id=call.contact_id, session_id=call.session_id, outcome=kind))
        await event(db, call, kind, "outcome:" + kind)
    call.outcome = kind
    if kind in HANDOFF:
        await db.execute(insert(TelephoneHandoff).values(organization_id=org, call_id=call.id, kind=kind,
            confirmed_at=now()).on_conflict_do_nothing(index_elements=["organization_id", "call_id", "kind"]))


class TelephoneService:
    def __init__(self, sessions, redis, namespace, config, logger):
        self.sessions, self.config, self.logger = sessions, config, logger
        self.queue = CallQueue(redis, namespace, config)
        self.provider = MockTelephonyProvider()

    async def create(self, db, actor, data, *, campaign_id=None, scheduled_at=None):
        org = actor.organization_id
        if self.config.disabled:
            raise HTTPException(503, "Simulated calling is disabled")
        # Serialize idempotency, active-contact and monetary reservations within the organization.
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:org, 4))"), {"org": str(org)})
        previous = await db.scalar(select(TelephoneCall).join(CallJob, (CallJob.id == TelephoneCall.job_id) &
            (CallJob.organization_id == TelephoneCall.organization_id)).where(TelephoneCall.organization_id == org,
            CallJob.idempotency_key == data.key))
        if previous:
            if (previous.contact_id, previous.agent_id, previous.language, previous.direction, previous.category, previous.scenario) != (
                    data.contact_id, data.agent_id, data.language, data.direction, data.category, data.scenario):
                raise HTTPException(409, "Idempotency key already belongs to a different request")
            return previous
        contact = await row(db, Contact, org, data.contact_id, lock=True)
        agent = await row(db, Agent, org, data.agent_id)
        if not contact or not agent or not agent.active:
            raise HTTPException(404, "Agent or synthetic contact not found")
        profile = agent_configuration(agent)
        if data.language != "auto" and data.language not in profile.supported_languages:
            raise HTTPException(422, "The agent does not support the requested language")
        at = now()
        scheduled_at = max(at, scheduled_at) if scheduled_at else at
        reason = await eligible(db, org, contact, data.category, data.direction, self.config, at, scheduled_at=scheduled_at)
        if reason:
            raise HTTPException(409, reason)
        if await db.scalar(select(TelephoneCall.id).where(TelephoneCall.organization_id == org,
            TelephoneCall.contact_id == contact.id, TelephoneCall.ended_at.is_(None)).limit(1)):
            raise HTTPException(409, "A call for this contact is already active")
        reserve = quote(self.config, self.config.call_seconds, self.config.voice_reserve_inr).total
        midnight = at.astimezone(INDIA).replace(hour=0, minute=0, second=0, microsecond=0)
        admitted = await db.scalar(select(func.coalesce(func.sum(TelephoneCall.cost_inr + TelephoneCall.reserve_inr), 0))
            .where(TelephoneCall.organization_id == org, (TelephoneCall.created_at >= midnight) | TelephoneCall.ended_at.is_(None)))
        if admitted + reserve > self.config.daily_budget_inr:
            raise HTTPException(409, "Simulated daily spending limit reached")
        job = CallJob(organization_id=org, contact_id=contact.id, idempotency_key=data.key,
                      status="queued", scheduled_at=scheduled_at, campaign_id=campaign_id)
        db.add(job)
        await db.flush()
        session = CallSession(organization_id=org, job_id=job.id, contact_id=contact.id, provider="mock",
                              status="started", connected_seconds=0)
        db.add(session)
        await db.flush()
        call = TelephoneCall(organization_id=org, job_id=job.id, session_id=session.id, contact_id=contact.id,
            agent_id=agent.id, actor_id=actor.user_id, status="queued", language=data.language, direction=data.direction,
            scenario=data.scenario, category=data.category, due_at=scheduled_at,
            expires_at=scheduled_at+timedelta(seconds=self.config.queue_seconds),
            reserve_inr=reserve)
        db.add(call)
        await db.flush()
        await event(db, call, "created", "created")
        await event(db, call, "queued", "queued")
        await audit(db, org, actor.user_id, "telephone_queued", call.id)
        return call

    async def apply(self, db, call, target, key, *, metrics=None, reason=None):
        org = call.organization_id
        if await db.scalar(select(TelephoneEvent.id).where(TelephoneEvent.organization_id == org,
            TelephoneEvent.call_id == call.id, TelephoneEvent.event_key == key)):
            return False
        permitted_transition = valid_transition(call.status, target)
        await event(db, call, target, key, permitted_transition)
        if not permitted_transition:
            return False
        point = now()
        call.status = target
        if target in {"initiated", "connected", *TERMINAL}:
            session = await row(db, CallSession, org, call.session_id)
            job = await row(db, CallJob, org, call.job_id)
        if target == "initiated":
            job.status = "running"
            call.started_at = point
            call.expires_at = point + timedelta(seconds=self.config.call_seconds)
        elif target == "connected":
            session.status = "connected"
            call.connected_at = point
        if target in TERMINAL:
            call.ended_at, call.due_at, call.failure = point, None, reason
            job.status = "failed" if target == "failed" else "cancelled" if target == "cancelled" else "succeeded"
            session.status = "failed" if target == "failed" else "ended"
            if metrics:
                call.metrics = metrics
            duration = max(0, ceil((point - call.connected_at).total_seconds())) if call.connected_at else 0
            session.connected_seconds = duration
            speech = min(self.config.voice_reserve_inr, Decimal(str(call.metrics.get("estimated_inr", 0))))
            estimate = quote(self.config, duration, speech)
            call.metrics = call.metrics | {"estimated_breakdown_inr": {
                "telephony": str(estimate.phone), "media": str(estimate.media), "infrastructure": str(estimate.infrastructure),
                "provider_fee": str(estimate.charges), "speech": str(estimate.speech),
            }}
            call.billed_seconds, call.cost_inr, call.reserve_inr = estimate.billed_seconds, estimate.total, Decimal()
            for key_name, quantity, cost in (
                ("connected_seconds", duration, Decimal()), ("billed_seconds", estimate.billed_seconds, estimate.phone),
                ("stream_seconds", duration, estimate.media), ("infrastructure_seconds", duration, estimate.infrastructure),
                ("provider_fee", int(bool(duration)), estimate.charges), ("speech_bundle", int(bool(speech)), estimate.speech),
                ("stt_seconds", call.metrics.get("stt_submitted_seconds", 0), Decimal()),
                ("tts_characters", call.metrics.get("tts_submitted_characters", 0), Decimal()),
                ("llm_input_tokens", call.metrics.get("llm_input_tokens") or 0, Decimal()),
                ("llm_output_tokens", call.metrics.get("llm_output_tokens") or 0, Decimal()),
            ):
                db.add(UsageRecord(organization_id=org, session_id=session.id, event_key=f"mock:{session.id}:{key_name}",
                                   provider="mock_estimate", unit=key_name, quantity=Decimal(str(quantity)), cost_inr=cost))
            if target in {"busy", "unanswered", "failed"} and not call.outcome:
                await outcome(db, call, target, True)
        return True

    async def publish(self, call):
        try:
            if call.status in TERMINAL:
                await self.queue.release(call.organization_id, call.id)
            await self.queue.schedule(call.organization_id, call.id, call.due_at)
        except RedisError:
            # The PostgreSQL due time remains recoverable after Redis returns.
            self.logger.warning("telephone_queue_deferred")

    async def advance(self, org, identifier):
        async with self.sessions() as db:
            await set_tenant(db, org)
            call = await row(db, TelephoneCall, org, identifier, lock=True)
            if not call or not call.due_at:
                return
            at = now()
            if call.due_at > at:
                await self.publish(call)
                return
            campaign_state = None
            if call.status == "queued":
                campaign_state = await db.scalar(select(Campaign.status).join(CallJob,
                    (CallJob.campaign_id == Campaign.id) & (CallJob.organization_id == Campaign.organization_id))
                    .where(Campaign.organization_id == org, CallJob.id == call.job_id).with_for_update(read=True, of=Campaign))
            if campaign_state == "cancelled":
                await self.apply(db, call, "cancelled", "worker:campaign-stopped")
            elif campaign_state == "paused" and not self.config.disabled:
                call.due_at = at + timedelta(seconds=5)
                call.expires_at = max(call.expires_at, call.due_at + timedelta(seconds=self.config.queue_seconds))
            elif self.config.disabled or at >= call.expires_at:
                state = "completed" if call.connected_at else "failed"
                await self.apply(db, call, state, "worker:deadline", reason="disabled" if self.config.disabled else
                                 "queue_timeout" if call.status == "queued" else "session_timeout")
            elif call.status == "queued":
                contact = await row(db, Contact, org, call.contact_id, lock=True)
                actor = await row(db, User, org, call.actor_id)
                agent = await row(db, Agent, org, call.agent_id)
                why = await eligible(db, org, contact, call.category, call.direction, self.config, at)
                if why or not actor or not actor.active or actor.role != "admin":
                    await self.apply(db, call, "failed", "worker:eligibility", reason=why or "administrator_revoked")
                elif not agent or not agent.active:
                    await self.apply(db, call, "failed", "worker:agent", reason="agent_inactive")
                elif not await self.queue.reserve(org, identifier, call.direction):
                    call.due_at = min(call.expires_at, at + timedelta(seconds=1))
                else:
                    try:
                        async with asyncio.timeout(3):
                            received = await self.provider.request_call(contact.phone_e164, call.job_id)
                    except (ProviderError, TimeoutError):
                        await self.apply(db, call, "failed", "worker:provider", reason="provider_dispatch_failed")
                    else:
                        session = await row(db, CallSession, org, call.session_id)
                        session.provider_call_id = received.reference
                        await self.apply(db, call, "initiated", "worker:initiated")
                        call.due_at = min(call.expires_at, at + timedelta(seconds=.35))
            elif call.status == "initiated":
                await self.apply(db, call, "ringing", "worker:ringing")
                call.due_at = call.expires_at if call.scenario == "manual" else min(call.expires_at, at + timedelta(seconds=2))
            elif call.status == "ringing" and call.scenario != "manual":
                state = {"busy": "busy", "unanswered": "unanswered", "rejected": "rejected", "answered": "answered"}[call.scenario]
                await self.apply(db, call, state, "worker:" + state)
                if state == "answered":
                    call.due_at = call.expires_at
            else:
                call.due_at = call.expires_at
            await db.commit()
        await self.publish(call)

    async def repair(self, restore_counters=False):
        # Cross-tenant work discovers organizations only. All call queries use a separate scoped transaction.
        async with self.sessions() as db:
            orgs = (await db.scalars(select(Organization.id))).all()
        for org in orgs:
            async with self.sessions() as db:
                await set_tenant(db, org)
                point = now()
                scheduled = (await db.execute(select(TelephoneCall.id, TelephoneCall.due_at)
                    .where(TelephoneCall.organization_id == org, TelephoneCall.due_at <= point + timedelta(seconds=2))
                    .order_by(TelephoneCall.due_at).limit(400))).all()
                tracked = (await db.execute(select(TelephoneCall.id, TelephoneCall.started_at, TelephoneCall.expires_at,
                     TelephoneCall.ended_at, TelephoneCall.direction).where(TelephoneCall.organization_id == org,
                     TelephoneCall.started_at >= point - timedelta(hours=1)))).all() if restore_counters else ()
            active, attempts = {}, {}
            for identifier, started, expires, ended, direction in tracked:
                identifier = self.queue.member(org, identifier)
                if ended is None and expires > point:
                    active[identifier] = (expires + timedelta(seconds=20)).timestamp() * 1000
                if direction == "outbound":
                    attempts[identifier] = started.timestamp() * 1000
            async with self.queue.redis.pipeline(transaction=True) as batch:
                for cache_key, values in zip(self.queue.keys(org), (active, active, attempts, attempts, {}), strict=True):
                    if values:
                        batch.zadd(cache_key, values, nx=True).expire(cache_key, 3601)
                if scheduled:
                    batch.zadd(self.queue.pending,
                        {self.queue.member(org, identifier): due.timestamp() * 1000 for identifier, due in scheduled}, nx=True)
                await batch.execute()

    async def dispatch(self, org, identifier):
        try:
            await self.advance(org, identifier)
        except (RedisError, SQLAlchemyError, TimeoutError):
            self.logger.warning("telephone_dispatch_deferred")

    async def worker(self):
        active = set()
        try:
            await self.run_queue(active)
        finally:
            for task in active:
                task.cancel()
            await asyncio.gather(*active, return_exceptions=True)

    async def run_queue(self, active):
        repair_at = 0.0
        leader_key = self.queue.base + ":repair"
        while True:
            try:
                restored = await self.queue.redis.exists(self.queue.base + ":restored")
                if not restored or monotonic() >= repair_at:
                    repair_at = monotonic() + 4
                    holder = uuid4().hex
                    if await self.queue.redis.set(leader_key, holder, ex=30, nx=True):
                        try:
                            await self.repair(restore_counters=not restored)
                            await self.queue.redis.set(self.queue.base + ":restored", "1")
                        finally:
                            await self.queue.redis.eval(UNLOCK, 1, leader_key, holder)
                    elif not restored:
                        await asyncio.sleep(.12)
                        continue
                if len(active) >= self.config.worker_slots:
                    await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
                    continue
                item = await self.queue.pop()
                if item:
                    task = asyncio.create_task(self.dispatch(*item))
                    active.add(task)
                    task.add_done_callback(active.discard)
                else:
                    await asyncio.sleep(.12)
            except (RedisError, SQLAlchemyError, TimeoutError):
                self.logger.warning("telephone_worker_waiting")
                await asyncio.sleep(1)
