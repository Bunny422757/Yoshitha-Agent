from decimal import Decimal

from sqlalchemy import func, select, text

from app.database import set_tenant
from app.models import Organization, UsageRecord
from app.security import audit

RESERVATION = "pilot_reservation"
PROVIDER = "sarvam_browser_pilot"


def pilot_event_prefix(config):
    return f"voice-pilot:{config.pilot_id}:"


async def pilot_workspace(db, actor, config):
    return actor.role == "admin" and await db.scalar(select(Organization.id).where(
        Organization.id == actor.organization_id, Organization.slug == config.pilot_workspace
    )) is not None


async def committed_budget(db, org, config):
    return await db.scalar(select(func.coalesce(func.sum(UsageRecord.cost_inr), 0)).where(
        UsageRecord.organization_id == org, UsageRecord.provider == PROVIDER, UsageRecord.unit == RESERVATION,
        UsageRecord.event_key.startswith(pilot_event_prefix(config), autoescape=True)
    ))


async def reserve_session(sessions, actor, config, identifier):
    """Spend the entire authorization up front, including failed or interrupted sessions."""
    async with sessions() as db:
        org = actor.organization_id
        await set_tenant(db, org)
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:pilot, 5))"),
                         {"pilot": f"{org}:{config.pilot_id}"})
        if not await pilot_workspace(db, actor, config):
            return False
        used = await committed_budget(db, org, config)
        if used + config.session_budget_inr > config.pilot_budget_inr:
            return False
        db.add(UsageRecord(organization_id=org, event_key=pilot_event_prefix(config) + identifier,
                           provider=PROVIDER, unit=RESERVATION, quantity=Decimal(1),
                           cost_inr=config.session_budget_inr))
        await audit(db, org, actor.user_id, "voice_pilot_reserved")
        await db.commit()
        return True
