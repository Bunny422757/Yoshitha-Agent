from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
    MetaData, Numeric, String, Text, UniqueConstraint, Uuid, func, text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    })


class Record:
    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Updated:
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TenantRecord(Record):
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"))


def tenant_unique() -> UniqueConstraint:
    return UniqueConstraint("organization_id", "id")


def tenant_fk(field: str, table: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(["organization_id", field], [f"{table}.organization_id", f"{table}.id"])


class Organization(Base, Record, Updated):
    __tablename__ = "organizations"
    slug: Mapped[str] = mapped_column(String(63), unique=True)
    name: Mapped[str] = mapped_column(String(120))


class Role(Base):
    __tablename__ = "roles"
    name: Mapped[str] = mapped_column(String(20), primary_key=True)
    __table_args__ = (CheckConstraint("name IN ('admin', 'operator', 'viewer')", name="known"),)


class User(Base, TenantRecord, Updated):
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(254))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(ForeignKey("roles.name"))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    __table_args__ = (
        tenant_unique(), UniqueConstraint("organization_id", "email"),
        CheckConstraint("email = lower(email)", name="normalized_email"),
    )


class Agent(Base, TenantRecord, Updated):
    __tablename__ = "agents"
    name: Mapped[str] = mapped_column(String(100))
    language: Mapped[str] = mapped_column(String(5), server_default="te-IN")
    configuration: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    project_id: Mapped[UUID | None] = mapped_column(Uuid)
    __table_args__ = (
        tenant_unique(), tenant_fk("project_id", "real_estate_projects"),
        Index("uq_agents_org_name_ci", "organization_id", func.lower(name), unique=True),
        CheckConstraint("length(btrim(name)) BETWEEN 2 AND 100", name="name_length"),
        CheckConstraint("language IN ('te-IN', 'hi-IN', 'en-IN')", name="language"),
    )


class Contact(Base, TenantRecord, Updated):
    __tablename__ = "contacts"
    display_name: Mapped[str] = mapped_column(String(120))
    phone_e164: Mapped[str] = mapped_column(String(16))
    synthetic_phone: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    __table_args__ = (
        tenant_unique(), UniqueConstraint("organization_id", "phone_e164"),
        CheckConstraint("phone_e164 ~ '^[+][1-9][0-9]{7,14}$'", name="phone_e164"),
    )


class ConsentRecord(Base, TenantRecord):
    __tablename__ = "consent_records"
    contact_id: Mapped[UUID] = mapped_column(Uuid)
    purpose: Mapped[str] = mapped_column(String(60))
    decision: Mapped[str] = mapped_column(String(12))
    source: Mapped[str] = mapped_column(String(100))
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        tenant_fk("contact_id", "contacts"),
        Index("ix_consent_contact_purpose_time", "organization_id", "contact_id", "purpose", "captured_at"),
        CheckConstraint("decision IN ('granted', 'revoked', 'denied')", name="decision"),
    )


class SuppressionEntry(Base, TenantRecord):
    __tablename__ = "suppression_entries"
    phone_e164: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(100))
    __table_args__ = (
        UniqueConstraint("organization_id", "phone_e164"),
        CheckConstraint("phone_e164 ~ '^[+][1-9][0-9]{7,14}$'", name="phone_e164"),
    )


class RealEstateProject(Base, TenantRecord, Updated):
    __tablename__ = "real_estate_projects"
    name: Mapped[str] = mapped_column(String(150))
    region: Mapped[str] = mapped_column(String(100))
    source_reference: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (tenant_unique(), UniqueConstraint("organization_id", "name"))


class Campaign(Base, TenantRecord, Updated):
    __tablename__ = "campaigns"
    agent_id: Mapped[UUID] = mapped_column(Uuid)
    name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), server_default="draft")
    configuration: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    __table_args__ = (
        tenant_unique(), tenant_fk("agent_id", "agents"),
        UniqueConstraint("organization_id", "name"),
        Index("ix_campaigns_org_agent", "organization_id", "agent_id"),
        CheckConstraint("status IN ('draft', 'scheduled', 'paused', 'completed', 'cancelled')", name="status"),
    )


class CallJob(Base, TenantRecord, Updated):
    __tablename__ = "call_jobs"
    campaign_id: Mapped[UUID | None] = mapped_column(Uuid)
    contact_id: Mapped[UUID] = mapped_column(Uuid)
    idempotency_key: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        tenant_unique(), tenant_fk("campaign_id", "campaigns"), tenant_fk("contact_id", "contacts"),
        UniqueConstraint("organization_id", "idempotency_key"),
        Index("ix_call_jobs_dispatch", "organization_id", "status", "scheduled_at"),
        Index("ix_call_jobs_org_campaign", "organization_id", "campaign_id"),
        Index("ix_call_jobs_org_contact", "organization_id", "contact_id"),
        CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')", name="status"),
    )


class CallSession(Base, TenantRecord, Updated):
    __tablename__ = "call_sessions"
    job_id: Mapped[UUID | None] = mapped_column(Uuid)
    contact_id: Mapped[UUID] = mapped_column(Uuid)
    provider: Mapped[str] = mapped_column(String(40))
    provider_call_id: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(16), server_default="started")
    connected_seconds: Mapped[int] = mapped_column(Integer, server_default="0")
    __table_args__ = (
        tenant_unique(), tenant_fk("job_id", "call_jobs"), tenant_fk("contact_id", "contacts"),
        UniqueConstraint("organization_id", "provider", "provider_call_id"),
        Index("ix_call_sessions_org_contact", "organization_id", "contact_id"),
        Index("ix_call_sessions_org_job", "organization_id", "job_id"),
        CheckConstraint("connected_seconds >= 0", name="duration"),
        CheckConstraint("status IN ('started', 'connected', 'ended', 'failed')", name="status"),
    )


class TranscriptTurn(Base, TenantRecord):
    __tablename__ = "transcript_turns"
    session_id: Mapped[UUID] = mapped_column(Uuid)
    sequence: Mapped[int] = mapped_column(Integer)
    speaker: Mapped[str] = mapped_column(String(12))
    language: Mapped[str | None] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    __table_args__ = (
        tenant_fk("session_id", "call_sessions"), UniqueConstraint("organization_id", "session_id", "sequence"),
        CheckConstraint("sequence >= 0", name="sequence"),
        CheckConstraint("speaker IN ('agent', 'customer', 'system')", name="speaker"),
    )


class LeadOutcome(Base, TenantRecord):
    __tablename__ = "lead_outcomes"
    contact_id: Mapped[UUID] = mapped_column(Uuid)
    session_id: Mapped[UUID | None] = mapped_column(Uuid)
    outcome: Mapped[str] = mapped_column(String(50))
    notes: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        tenant_fk("contact_id", "contacts"), tenant_fk("session_id", "call_sessions"),
        Index("ix_lead_outcomes_org_contact", "organization_id", "contact_id", "created_at"),
        Index("ix_lead_outcomes_org_session", "organization_id", "session_id"),
    )


class LeadIntake(Base, TenantRecord):
    __tablename__ = "lead_intakes"
    contact_id: Mapped[UUID] = mapped_column(Uuid)
    agent_id: Mapped[UUID] = mapped_column(Uuid)
    project_id: Mapped[UUID | None] = mapped_column(Uuid)
    job_id: Mapped[UUID | None] = mapped_column(Uuid)
    language: Mapped[str] = mapped_column(String(5))
    external_id: Mapped[str] = mapped_column(String(100))
    idempotency_key: Mapped[str] = mapped_column(String(80))
    request_digest: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(60))
    consent_reference: Mapped[str | None] = mapped_column(String(100))
    budget_inr: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    location: Mapped[str | None] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(28))
    __table_args__ = (
        tenant_fk("contact_id", "contacts"), tenant_fk("agent_id", "agents"),
        tenant_fk("project_id", "real_estate_projects"), tenant_fk("job_id", "call_jobs"),
        UniqueConstraint("organization_id", "idempotency_key"),
        UniqueConstraint("organization_id", "source", "external_id"),
        Index("ix_lead_intakes_org_time", "organization_id", "created_at", "id"),
        CheckConstraint("language IN ('te-IN','hi-IN','en-IN')", name="language"),
        CheckConstraint("budget_inr IS NULL OR budget_inr > 0", name="positive_budget"),
        CheckConstraint("status IN ('stored','queued','contact_suppressed','consent_required','outside_permitted_hours','call_pending','dispatch_unavailable')", name="status"),
        CheckConstraint("(status = 'queued') = (job_id IS NOT NULL)", name="queue_link"),
    )


class Appointment(Base, TenantRecord, Updated):
    __tablename__ = "appointments"
    contact_id: Mapped[UUID] = mapped_column(Uuid)
    project_id: Mapped[UUID] = mapped_column(Uuid)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), server_default="scheduled")
    __table_args__ = (
        tenant_fk("contact_id", "contacts"), tenant_fk("project_id", "real_estate_projects"),
        Index("ix_appointments_org_start", "organization_id", "starts_at"),
        Index("ix_appointments_org_contact", "organization_id", "contact_id"),
        Index("ix_appointments_org_project", "organization_id", "project_id"),
        CheckConstraint("ends_at > starts_at", name="time_order"),
        CheckConstraint("status IN ('scheduled', 'completed', 'cancelled')", name="status"),
    )


class KnowledgeDocument(Base, TenantRecord, Updated):
    __tablename__ = "knowledge_documents"
    project_id: Mapped[UUID | None] = mapped_column(Uuid)
    title: Mapped[str] = mapped_column(String(200))
    source_reference: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    embedding: Mapped[list[float] | None] = mapped_column(Vector())
    source_id: Mapped[UUID | None] = mapped_column(Uuid)
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    content_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), server_default="draft")
    processing: Mapped[str] = mapped_column(String(16), server_default="pending")
    error_note: Mapped[str | None] = mapped_column(String(200))
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    extracted: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    __table_args__ = (
        tenant_unique(), tenant_fk("source_id", "knowledge_sources"),
        tenant_fk("project_id", "real_estate_projects"),
        UniqueConstraint("organization_id", "source_id", "version"),
        UniqueConstraint("organization_id", "source_id", "content_hash"),
        Index("ix_knowledge_documents_org_status", "organization_id", "status"),
        CheckConstraint("status IN ('draft', 'pending_review', 'approved', 'rejected', 'archived')", name="status"),
        CheckConstraint("processing IN ('pending', 'ready', 'failed', 'needs_ocr', 'deleted')", name="processing"),
        CheckConstraint("version >= 1", name="version"),
        CheckConstraint("status <> 'approved' OR (processing = 'ready' AND verified_at IS NOT NULL AND source_id IS NOT NULL)", name="approved_evidence"),
        Index("ix_knowledge_documents_org_project", "organization_id", "project_id"),
        CheckConstraint("(embedding IS NULL) = (embedding_model IS NULL)", name="embedding_model"),
    )


class UsageRecord(Base, TenantRecord):
    __tablename__ = "usage_records"
    session_id: Mapped[UUID | None] = mapped_column(Uuid)
    event_key: Mapped[str] = mapped_column(String(120))
    provider: Mapped[str] = mapped_column(String(40))
    unit: Mapped[str] = mapped_column(String(24))
    quantity: Mapped[Decimal] = mapped_column(Numeric(16, 4))
    cost_inr: Mapped[Decimal] = mapped_column(Numeric(16, 6))
    __table_args__ = (
        tenant_fk("session_id", "call_sessions"), UniqueConstraint("organization_id", "event_key"),
        Index("ix_usage_records_org_time", "organization_id", "created_at"),
        Index("ix_usage_records_org_session", "organization_id", "session_id"),
        CheckConstraint("quantity >= 0 AND cost_inr >= 0", name="positive_amounts"),
    )


class AuditLog(Base, TenantRecord):
    __tablename__ = "audit_logs"
    actor_id: Mapped[UUID | None] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(String(64))
    subject_id: Mapped[UUID | None] = mapped_column(Uuid)
    __table_args__ = (
        tenant_fk("actor_id", "users"),
        Index("ix_audit_logs_org_time", "organization_id", "created_at"),
        Index("ix_audit_logs_org_actor", "organization_id", "actor_id"),
    )
