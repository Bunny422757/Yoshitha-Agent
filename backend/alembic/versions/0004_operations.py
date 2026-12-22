"""Agent policies and durable lead intake receipts."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004_operations"
down_revision = "0003_telephony"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("campaigns", sa.Column("configuration", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.add_column("agents", sa.Column("configuration", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.add_column("agents", sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False))
    op.add_column("agents", sa.Column("project_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(None, "agents", "real_estate_projects",
                          ["organization_id", "project_id"], ["organization_id", "id"])
    op.create_table(
        "lead_intakes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid()),
        sa.Column("job_id", sa.Uuid()),
        sa.Column("language", sa.String(5), nullable=False),
        sa.Column("external_id", sa.String(100), nullable=False),
        sa.Column("idempotency_key", sa.String(80), nullable=False),
        sa.Column("request_digest", sa.String(64), nullable=False),
        sa.Column("source", sa.String(60), nullable=False),
        sa.Column("consent_reference", sa.String(100)),
        sa.Column("budget_inr", sa.Numeric(14, 2)),
        sa.Column("location", sa.String(120)),
        sa.Column("status", sa.String(28), nullable=False),
        *[sa.ForeignKeyConstraint(["organization_id", field], [f"{table}.organization_id", f"{table}.id"])
          for field, table in (("contact_id", "contacts"), ("agent_id", "agents"),
                               ("project_id", "real_estate_projects"), ("job_id", "call_jobs"))],
        sa.UniqueConstraint("organization_id", "idempotency_key"),
        sa.UniqueConstraint("organization_id", "source", "external_id"),
        sa.CheckConstraint("language IN ('te-IN','hi-IN','en-IN')", name="language"),
        sa.CheckConstraint("budget_inr IS NULL OR budget_inr > 0", name="positive_budget"),
        sa.CheckConstraint("status IN ('stored','queued','contact_suppressed','consent_required','outside_permitted_hours','call_pending','dispatch_unavailable')", name="status"),
        sa.CheckConstraint("(status = 'queued') = (job_id IS NOT NULL)", name="queue_link"),
    )
    op.create_index("ix_lead_intakes_org_time", "lead_intakes", ["organization_id", "created_at", "id"])
    op.execute("ALTER TABLE lead_intakes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE lead_intakes FORCE ROW LEVEL SECURITY")
    predicate = "organization_id = NULLIF(current_setting('app.organization_id', true), '')::uuid"
    op.execute(f"CREATE POLICY tenant_scope ON lead_intakes USING ({predicate}) WITH CHECK ({predicate})")


def downgrade():
    op.drop_table("lead_intakes")
    op.drop_constraint("fk_agents_organization_id_project_id_real_estate_projects", "agents", type_="foreignkey")
    op.drop_column("agents", "project_id")
    op.drop_column("agents", "active")
    op.drop_column("agents", "configuration")
    op.drop_column("campaigns", "configuration")
