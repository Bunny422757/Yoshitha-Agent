from datetime import datetime
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKeyConstraint, Index, Integer, String, Text, UniqueConstraint, Uuid, func, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models import Base, TenantRecord, Updated, tenant_fk, tenant_unique


class KnowledgeSource(Base, TenantRecord, Updated):
    __tablename__ = "knowledge_sources"
    kind: Mapped[str] = mapped_column(String(12))
    locator: Mapped[str] = mapped_column(String(600))
    label: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        tenant_unique(), UniqueConstraint("organization_id", "kind", "locator"),
        CheckConstraint("kind IN ('website', 'upload')", name="kind"),
    )


class ProjectKnowledge(Base, TenantRecord, Updated):
    __tablename__ = "project_knowledge"
    project_id: Mapped[UUID] = mapped_column(Uuid)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    aliases: Mapped[list[str]] = mapped_column(ARRAY(String(150)))
    attributes: Mapped[dict] = mapped_column(JSONB)
    __table_args__ = (
        tenant_fk("project_id", "real_estate_projects"), tenant_fk("document_id", "knowledge_documents"),
        UniqueConstraint("organization_id", "project_id"),
    )


class KnowledgeChunk(Base, TenantRecord):
    __tablename__ = "knowledge_chunks"
    document_id: Mapped[UUID] = mapped_column(Uuid)
    position: Mapped[int] = mapped_column(Integer)
    heading: Mapped[str] = mapped_column(String(200))
    topic: Mapped[str] = mapped_column(String(24))
    excerpt: Mapped[str] = mapped_column(Text)
    terms: Mapped[list[str]] = mapped_column(ARRAY(Text))
    content_hash: Mapped[str] = mapped_column(String(64))
    customer_safe: Mapped[bool] = mapped_column(Boolean)
    embedding_model: Mapped[str | None] = mapped_column(String(100))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(384))
    __table_args__ = (
        ForeignKeyConstraint(["organization_id", "document_id"],
                             ["knowledge_documents.organization_id", "knowledge_documents.id"], ondelete="CASCADE"),
        UniqueConstraint("organization_id", "document_id", "position"),
        Index("ix_knowledge_chunks_terms", "terms", postgresql_using="gin"),
        Index("ix_knowledge_chunks_org_model_hash", "organization_id", "embedding_model", "content_hash"),
        CheckConstraint("position >= 0 AND length(excerpt) > 0", name="position_excerpt"),
        CheckConstraint("(embedding IS NULL) = (embedding_model IS NULL)", name="embedding_model"),
    )


class PropertyFact(Base, TenantRecord, Updated):
    __tablename__ = "property_facts"
    project_id: Mapped[UUID] = mapped_column(Uuid)
    document_id: Mapped[UUID] = mapped_column(Uuid)
    kind: Mapped[str] = mapped_column(String(24))
    value: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(16), server_default="draft")
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        tenant_fk("project_id", "real_estate_projects"), tenant_fk("document_id", "knowledge_documents"),
        Index("ix_property_facts_scope", "organization_id", "project_id", "kind", "status"),
        CheckConstraint("kind IN ('price', 'availability', 'dimensions', 'payments', 'offer', 'project_status', 'appointment', 'approval')", name="kind"),
        CheckConstraint("status IN ('draft', 'pending_review', 'approved', 'rejected', 'archived')", name="status"),
        CheckConstraint("valid_until > valid_from", name="validity"),
        CheckConstraint("status <> 'approved' OR verified_at IS NOT NULL", name="verified_approval"),
    )


class KnowledgeReview(Base, TenantRecord):
    __tablename__ = "knowledge_reviews"
    actor_id: Mapped[UUID] = mapped_column(Uuid)
    entity: Mapped[str] = mapped_column(String(18))
    entity_id: Mapped[UUID] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(String(300))
    __table_args__ = (tenant_fk("actor_id", "users"), Index("ix_knowledge_reviews_entity", "organization_id", "entity", "entity_id"))


class RetrievalAudit(Base, TenantRecord):
    __tablename__ = "retrieval_audits"
    actor_id: Mapped[UUID] = mapped_column(Uuid)
    project_id: Mapped[UUID | None] = mapped_column(Uuid)
    outcome: Mapped[str] = mapped_column(String(24))
    preview: Mapped[bool] = mapped_column(Boolean)
    latency_ms: Mapped[int] = mapped_column(Integer)
    evidence_ids: Mapped[list] = mapped_column(JSONB)
    __table_args__ = (
        tenant_fk("actor_id", "users"), tenant_fk("project_id", "real_estate_projects"),
        Index("ix_retrieval_audits_org_time", "organization_id", "created_at"),
        CheckConstraint("latency_ms >= 0", name="latency"),
    )
