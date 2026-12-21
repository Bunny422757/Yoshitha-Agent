"""foundation schema"""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


revision = '0001_foundation'
down_revision = None
branch_labels = None
depends_on = None

TENANT_TABLES = (
    'agents', 'appointments', 'audit_logs', 'call_jobs', 'call_sessions', 'campaigns',
    'consent_records', 'contacts', 'knowledge_documents', 'lead_outcomes',
    'real_estate_projects', 'suppression_entries', 'transcript_turns', 'usage_records', 'users',
)


def upgrade() -> None:
    op.execute('CREATE EXTENSION IF NOT EXISTS vector')
    op.create_table('organizations',
    sa.Column('slug', sa.String(length=63), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_organizations')),
    sa.UniqueConstraint('slug', name=op.f('uq_organizations_slug'))
    )
    op.create_table('roles',
    sa.Column('name', sa.String(length=20), nullable=False),
    sa.CheckConstraint("name IN ('admin', 'operator', 'viewer')", name=op.f('ck_roles_known')),
    sa.PrimaryKeyConstraint('name', name=op.f('pk_roles'))
    )
    op.create_table('agents',
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('language', sa.String(length=5), server_default='te-IN', nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("language IN ('te-IN', 'hi-IN', 'en-IN')", name=op.f('ck_agents_language')),
    sa.CheckConstraint('length(btrim(name)) BETWEEN 2 AND 100', name=op.f('ck_agents_name_length')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_agents_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_agents')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_agents_organization_id_id'))
    )
    op.create_index('uq_agents_org_name_ci', 'agents', ['organization_id', sa.literal_column('lower(name)')], unique=True)
    op.create_table('contacts',
    sa.Column('display_name', sa.String(length=120), nullable=False),
    sa.Column('phone_e164', sa.String(length=16), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("phone_e164 ~ '^[+][1-9][0-9]{7,14}$'", name=op.f('ck_contacts_phone_e164')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_contacts_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_contacts')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_contacts_organization_id_id')),
    sa.UniqueConstraint('organization_id', 'phone_e164', name=op.f('uq_contacts_organization_id_phone_e164'))
    )
    op.create_table('real_estate_projects',
    sa.Column('name', sa.String(length=150), nullable=False),
    sa.Column('region', sa.String(length=100), nullable=False),
    sa.Column('source_reference', sa.Text(), nullable=True),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_real_estate_projects_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_real_estate_projects')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_real_estate_projects_organization_id_id')),
    sa.UniqueConstraint('organization_id', 'name', name=op.f('uq_real_estate_projects_organization_id_name'))
    )
    op.create_table('suppression_entries',
    sa.Column('phone_e164', sa.String(length=16), nullable=False),
    sa.Column('reason', sa.String(length=100), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("phone_e164 ~ '^[+][1-9][0-9]{7,14}$'", name=op.f('ck_suppression_entries_phone_e164')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_suppression_entries_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_suppression_entries')),
    sa.UniqueConstraint('organization_id', 'phone_e164', name=op.f('uq_suppression_entries_organization_id_phone_e164'))
    )
    op.create_table('users',
    sa.Column('email', sa.String(length=254), nullable=False),
    sa.Column('password_hash', sa.Text(), nullable=False),
    sa.Column('role', sa.String(length=20), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('email = lower(email)', name=op.f('ck_users_normalized_email')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_users_organization_id_organizations')),
    sa.ForeignKeyConstraint(['role'], ['roles.name'], name=op.f('fk_users_role_roles')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_users')),
    sa.UniqueConstraint('organization_id', 'email', name=op.f('uq_users_organization_id_email')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_users_organization_id_id'))
    )
    op.create_table('appointments',
    sa.Column('contact_id', sa.Uuid(), nullable=False),
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('ends_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('status', sa.String(length=16), server_default='scheduled', nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('scheduled', 'completed', 'cancelled')", name=op.f('ck_appointments_status')),
    sa.CheckConstraint('ends_at > starts_at', name=op.f('ck_appointments_time_order')),
    sa.ForeignKeyConstraint(['organization_id', 'contact_id'], ['contacts.organization_id', 'contacts.id'], name=op.f('fk_appointments_organization_id_contact_id_contacts')),
    sa.ForeignKeyConstraint(['organization_id', 'project_id'], ['real_estate_projects.organization_id', 'real_estate_projects.id'], name=op.f('fk_appointments_organization_id_project_id_real_estate_projects')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_appointments_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_appointments'))
    )
    op.create_index('ix_appointments_org_contact', 'appointments', ['organization_id', 'contact_id'], unique=False)
    op.create_index('ix_appointments_org_project', 'appointments', ['organization_id', 'project_id'], unique=False)
    op.create_index('ix_appointments_org_start', 'appointments', ['organization_id', 'starts_at'], unique=False)
    op.create_table('audit_logs',
    sa.Column('actor_id', sa.Uuid(), nullable=True),
    sa.Column('action', sa.String(length=64), nullable=False),
    sa.Column('subject_id', sa.Uuid(), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'actor_id'], ['users.organization_id', 'users.id'], name=op.f('fk_audit_logs_organization_id_actor_id_users')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_audit_logs_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_audit_logs'))
    )
    op.create_index('ix_audit_logs_org_actor', 'audit_logs', ['organization_id', 'actor_id'], unique=False)
    op.create_index('ix_audit_logs_org_time', 'audit_logs', ['organization_id', 'created_at'], unique=False)
    op.create_table('campaigns',
    sa.Column('agent_id', sa.Uuid(), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('status', sa.String(length=16), server_default='draft', nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('draft', 'scheduled', 'paused', 'completed', 'cancelled')", name=op.f('ck_campaigns_status')),
    sa.ForeignKeyConstraint(['organization_id', 'agent_id'], ['agents.organization_id', 'agents.id'], name=op.f('fk_campaigns_organization_id_agent_id_agents')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_campaigns_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_campaigns')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_campaigns_organization_id_id')),
    sa.UniqueConstraint('organization_id', 'name', name=op.f('uq_campaigns_organization_id_name'))
    )
    op.create_index('ix_campaigns_org_agent', 'campaigns', ['organization_id', 'agent_id'], unique=False)
    op.create_table('consent_records',
    sa.Column('contact_id', sa.Uuid(), nullable=False),
    sa.Column('purpose', sa.String(length=60), nullable=False),
    sa.Column('decision', sa.String(length=12), nullable=False),
    sa.Column('source', sa.String(length=100), nullable=False),
    sa.Column('captured_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("decision IN ('granted', 'revoked', 'denied')", name=op.f('ck_consent_records_decision')),
    sa.ForeignKeyConstraint(['organization_id', 'contact_id'], ['contacts.organization_id', 'contacts.id'], name=op.f('fk_consent_records_organization_id_contact_id_contacts')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_consent_records_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_consent_records'))
    )
    op.create_index('ix_consent_contact_purpose_time', 'consent_records', ['organization_id', 'contact_id', 'purpose', 'captured_at'], unique=False)
    op.create_table('knowledge_documents',
    sa.Column('project_id', sa.Uuid(), nullable=True),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('source_reference', sa.Text(), nullable=False),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('embedding_model', sa.String(length=100), nullable=True),
    sa.Column('embedding', Vector(), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('(embedding IS NULL) = (embedding_model IS NULL)', name=op.f('ck_knowledge_documents_embedding_model')),
    sa.ForeignKeyConstraint(['organization_id', 'project_id'], ['real_estate_projects.organization_id', 'real_estate_projects.id'], name=op.f('fk_knowledge_documents_organization_id_project_id_real_estate_projects')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_knowledge_documents_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_knowledge_documents'))
    )
    op.create_index('ix_knowledge_documents_org_project', 'knowledge_documents', ['organization_id', 'project_id'], unique=False)
    op.create_table('call_jobs',
    sa.Column('campaign_id', sa.Uuid(), nullable=False),
    sa.Column('contact_id', sa.Uuid(), nullable=False),
    sa.Column('idempotency_key', sa.String(length=100), nullable=False),
    sa.Column('status', sa.String(length=16), server_default='queued', nullable=False),
    sa.Column('scheduled_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')", name=op.f('ck_call_jobs_status')),
    sa.ForeignKeyConstraint(['organization_id', 'campaign_id'], ['campaigns.organization_id', 'campaigns.id'], name=op.f('fk_call_jobs_organization_id_campaign_id_campaigns')),
    sa.ForeignKeyConstraint(['organization_id', 'contact_id'], ['contacts.organization_id', 'contacts.id'], name=op.f('fk_call_jobs_organization_id_contact_id_contacts')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_call_jobs_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_call_jobs')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_call_jobs_organization_id_id')),
    sa.UniqueConstraint('organization_id', 'idempotency_key', name=op.f('uq_call_jobs_organization_id_idempotency_key'))
    )
    op.create_index('ix_call_jobs_dispatch', 'call_jobs', ['organization_id', 'status', 'scheduled_at'], unique=False)
    op.create_index('ix_call_jobs_org_campaign', 'call_jobs', ['organization_id', 'campaign_id'], unique=False)
    op.create_index('ix_call_jobs_org_contact', 'call_jobs', ['organization_id', 'contact_id'], unique=False)
    op.create_table('call_sessions',
    sa.Column('job_id', sa.Uuid(), nullable=True),
    sa.Column('contact_id', sa.Uuid(), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=False),
    sa.Column('provider_call_id', sa.String(length=120), nullable=True),
    sa.Column('status', sa.String(length=16), server_default='started', nullable=False),
    sa.Column('connected_seconds', sa.Integer(), server_default='0', nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('started', 'connected', 'ended', 'failed')", name=op.f('ck_call_sessions_status')),
    sa.CheckConstraint('connected_seconds >= 0', name=op.f('ck_call_sessions_duration')),
    sa.ForeignKeyConstraint(['organization_id', 'contact_id'], ['contacts.organization_id', 'contacts.id'], name=op.f('fk_call_sessions_organization_id_contact_id_contacts')),
    sa.ForeignKeyConstraint(['organization_id', 'job_id'], ['call_jobs.organization_id', 'call_jobs.id'], name=op.f('fk_call_sessions_organization_id_job_id_call_jobs')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_call_sessions_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_call_sessions')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_call_sessions_organization_id_id')),
    sa.UniqueConstraint('organization_id', 'provider', 'provider_call_id', name=op.f('uq_call_sessions_organization_id_provider_provider_call_id'))
    )
    op.create_index('ix_call_sessions_org_contact', 'call_sessions', ['organization_id', 'contact_id'], unique=False)
    op.create_index('ix_call_sessions_org_job', 'call_sessions', ['organization_id', 'job_id'], unique=False)
    op.create_table('lead_outcomes',
    sa.Column('contact_id', sa.Uuid(), nullable=False),
    sa.Column('session_id', sa.Uuid(), nullable=True),
    sa.Column('outcome', sa.String(length=50), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'contact_id'], ['contacts.organization_id', 'contacts.id'], name=op.f('fk_lead_outcomes_organization_id_contact_id_contacts')),
    sa.ForeignKeyConstraint(['organization_id', 'session_id'], ['call_sessions.organization_id', 'call_sessions.id'], name=op.f('fk_lead_outcomes_organization_id_session_id_call_sessions')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_lead_outcomes_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_lead_outcomes'))
    )
    op.create_index('ix_lead_outcomes_org_contact', 'lead_outcomes', ['organization_id', 'contact_id', 'created_at'], unique=False)
    op.create_index('ix_lead_outcomes_org_session', 'lead_outcomes', ['organization_id', 'session_id'], unique=False)
    op.create_table('transcript_turns',
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('sequence', sa.Integer(), nullable=False),
    sa.Column('speaker', sa.String(length=12), nullable=False),
    sa.Column('language', sa.String(length=16), nullable=True),
    sa.Column('content', sa.Text(), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("speaker IN ('agent', 'customer', 'system')", name=op.f('ck_transcript_turns_speaker')),
    sa.CheckConstraint('sequence >= 0', name=op.f('ck_transcript_turns_sequence')),
    sa.ForeignKeyConstraint(['organization_id', 'session_id'], ['call_sessions.organization_id', 'call_sessions.id'], name=op.f('fk_transcript_turns_organization_id_session_id_call_sessions')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_transcript_turns_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_transcript_turns')),
    sa.UniqueConstraint('organization_id', 'session_id', 'sequence', name=op.f('uq_transcript_turns_organization_id_session_id_sequence'))
    )
    op.create_table('usage_records',
    sa.Column('session_id', sa.Uuid(), nullable=True),
    sa.Column('event_key', sa.String(length=120), nullable=False),
    sa.Column('provider', sa.String(length=40), nullable=False),
    sa.Column('unit', sa.String(length=24), nullable=False),
    sa.Column('quantity', sa.Numeric(precision=16, scale=4), nullable=False),
    sa.Column('cost_inr', sa.Numeric(precision=16, scale=6), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('quantity >= 0 AND cost_inr >= 0', name=op.f('ck_usage_records_positive_amounts')),
    sa.ForeignKeyConstraint(['organization_id', 'session_id'], ['call_sessions.organization_id', 'call_sessions.id'], name=op.f('fk_usage_records_organization_id_session_id_call_sessions')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_usage_records_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_usage_records')),
    sa.UniqueConstraint('organization_id', 'event_key', name=op.f('uq_usage_records_organization_id_event_key'))
    )
    op.create_index('ix_usage_records_org_session', 'usage_records', ['organization_id', 'session_id'], unique=False)
    op.create_index('ix_usage_records_org_time', 'usage_records', ['organization_id', 'created_at'], unique=False)
    op.bulk_insert(sa.table('roles', sa.column('name', sa.String())), [
        {'name': 'admin'}, {'name': 'operator'}, {'name': 'viewer'},
    ])
    for table in TENANT_TABLES:
        op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY')
        op.execute(
            f'CREATE POLICY tenant_scope ON {table} '
            "USING (organization_id = NULLIF(current_setting('app.organization_id', true), '')::uuid)"
        )


def downgrade() -> None:
    # Dropping each table removes its policy. Preserve the shared vector extension.
    op.drop_index('ix_usage_records_org_time', table_name='usage_records')
    op.drop_index('ix_usage_records_org_session', table_name='usage_records')
    op.drop_table('usage_records')
    op.drop_table('transcript_turns')
    op.drop_index('ix_lead_outcomes_org_session', table_name='lead_outcomes')
    op.drop_index('ix_lead_outcomes_org_contact', table_name='lead_outcomes')
    op.drop_table('lead_outcomes')
    op.drop_index('ix_call_sessions_org_job', table_name='call_sessions')
    op.drop_index('ix_call_sessions_org_contact', table_name='call_sessions')
    op.drop_table('call_sessions')
    op.drop_index('ix_call_jobs_org_contact', table_name='call_jobs')
    op.drop_index('ix_call_jobs_org_campaign', table_name='call_jobs')
    op.drop_index('ix_call_jobs_dispatch', table_name='call_jobs')
    op.drop_table('call_jobs')
    op.drop_index('ix_knowledge_documents_org_project', table_name='knowledge_documents')
    op.drop_table('knowledge_documents')
    op.drop_index('ix_consent_contact_purpose_time', table_name='consent_records')
    op.drop_table('consent_records')
    op.drop_index('ix_campaigns_org_agent', table_name='campaigns')
    op.drop_table('campaigns')
    op.drop_index('ix_audit_logs_org_time', table_name='audit_logs')
    op.drop_index('ix_audit_logs_org_actor', table_name='audit_logs')
    op.drop_table('audit_logs')
    op.drop_index('ix_appointments_org_start', table_name='appointments')
    op.drop_index('ix_appointments_org_project', table_name='appointments')
    op.drop_index('ix_appointments_org_contact', table_name='appointments')
    op.drop_table('appointments')
    op.drop_table('users')
    op.drop_table('suppression_entries')
    op.drop_table('real_estate_projects')
    op.drop_table('contacts')
    op.drop_index('uq_agents_org_name_ci', table_name='agents')
    op.drop_table('agents')
    op.drop_table('roles')
    op.drop_table('organizations')
