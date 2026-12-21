from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, Numeric, String, UniqueConstraint, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, TenantRecord, Updated, tenant_fk, tenant_unique
from app.telephony.lifecycle import STATES


class TelephoneCall(Base, TenantRecord, Updated):
    __tablename__ = "telephone_calls"
    job_id: Mapped[UUID] = mapped_column(Uuid)
    session_id: Mapped[UUID] = mapped_column(Uuid)
    contact_id: Mapped[UUID] = mapped_column(Uuid)
    agent_id: Mapped[UUID] = mapped_column(Uuid)
    actor_id: Mapped[UUID] = mapped_column(Uuid)
    status: Mapped[str] = mapped_column(String(16))
    direction: Mapped[str] = mapped_column(String(8))
    language: Mapped[str] = mapped_column(String(5))
    category: Mapped[str] = mapped_column(String(12))
    scenario: Mapped[str] = mapped_column(String(16))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure: Mapped[str | None] = mapped_column(String(80))
    outcome: Mapped[str | None] = mapped_column(String(50))
    cost_inr: Mapped[Decimal] = mapped_column(Numeric(16, 6), server_default="0")
    reserve_inr: Mapped[Decimal] = mapped_column(Numeric(16, 6), server_default="0")
    billed_seconds: Mapped[int] = mapped_column(Integer, server_default="0")
    metrics: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    __table_args__ = (
        tenant_unique(), tenant_fk("job_id", "call_jobs"), tenant_fk("session_id", "call_sessions"),
        tenant_fk("agent_id", "agents"), tenant_fk("contact_id", "contacts"), tenant_fk("actor_id", "users"),
        UniqueConstraint("organization_id", "job_id"), UniqueConstraint("organization_id", "session_id"),
        CheckConstraint(f"status IN {STATES!r}", name="status"),
        CheckConstraint("direction IN ('inbound', 'outbound') AND category IN ('service', 'promotional')", name="scope"),
        CheckConstraint("billed_seconds >= 0 AND cost_inr >= 0 AND reserve_inr >= 0", name="usage"),
        Index("ix_telephone_calls_due", "organization_id", "due_at"),
        Index("ix_telephone_calls_org_created", "organization_id", "created_at"),
        Index("uq_telephone_calls_active_contact", "organization_id", "contact_id", unique=True,
              postgresql_where=text("ended_at IS NULL")),
    )


class TelephoneEvent(Base, TenantRecord):
    __tablename__ = "telephone_events"
    call_id: Mapped[UUID] = mapped_column(Uuid)
    event_key: Mapped[str] = mapped_column(String(100))
    event: Mapped[str] = mapped_column(String(32))
    applied: Mapped[bool]
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        tenant_fk("call_id", "telephone_calls"), UniqueConstraint("organization_id", "call_id", "event_key"),
        Index("ix_telephone_events_timeline", "organization_id", "call_id", "created_at"),
    )


class TelephoneHandoff(Base, TenantRecord, Updated):
    __tablename__ = "telephone_handoffs"
    call_id: Mapped[UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(String(30))
    state: Mapped[str] = mapped_column(String(12), server_default="pending")
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        tenant_fk("call_id", "telephone_calls"), UniqueConstraint("organization_id", "call_id", "kind"),
        CheckConstraint("state IN ('pending', 'acknowledged', 'dismissed')", name="state"),
        CheckConstraint("kind IN ('callback_requested', 'site_visit_requested', 'human_assistance_requested')", name="kind"),
    )
