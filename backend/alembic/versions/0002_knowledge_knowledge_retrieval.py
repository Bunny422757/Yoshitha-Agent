"""knowledge retrieval"""
from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = '0002_knowledge'
down_revision = '0001_foundation'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('knowledge_sources',
    sa.Column('kind', sa.String(length=12), nullable=False),
    sa.Column('locator', sa.String(length=600), nullable=False),
    sa.Column('label', sa.String(length=200), nullable=False),
    sa.Column('active', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('website', 'upload')", name=op.f('ck_knowledge_sources_kind')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_knowledge_sources_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_knowledge_sources')),
    sa.UniqueConstraint('organization_id', 'id', name=op.f('uq_knowledge_sources_organization_id_id')),
    sa.UniqueConstraint('organization_id', 'kind', 'locator', name=op.f('uq_knowledge_sources_organization_id_kind_locator'))
    )
    op.create_table('knowledge_reviews',
    sa.Column('actor_id', sa.Uuid(), nullable=False),
    sa.Column('entity', sa.String(length=18), nullable=False),
    sa.Column('entity_id', sa.Uuid(), nullable=False),
    sa.Column('action', sa.String(length=24), nullable=False),
    sa.Column('reason', sa.String(length=300), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'actor_id'], ['users.organization_id', 'users.id'], name=op.f('fk_knowledge_reviews_organization_id_actor_id_users')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_knowledge_reviews_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_knowledge_reviews'))
    )
    op.create_index('ix_knowledge_reviews_entity', 'knowledge_reviews', ['organization_id', 'entity', 'entity_id'], unique=False)
    op.create_table('retrieval_audits',
    sa.Column('actor_id', sa.Uuid(), nullable=False),
    sa.Column('project_id', sa.Uuid(), nullable=True),
    sa.Column('outcome', sa.String(length=24), nullable=False),
    sa.Column('preview', sa.Boolean(), nullable=False),
    sa.Column('latency_ms', sa.Integer(), nullable=False),
    sa.Column('evidence_ids', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('latency_ms >= 0', name=op.f('ck_retrieval_audits_latency')),
    sa.ForeignKeyConstraint(['organization_id', 'actor_id'], ['users.organization_id', 'users.id'], name=op.f('fk_retrieval_audits_organization_id_actor_id_users')),
    sa.ForeignKeyConstraint(['organization_id', 'project_id'], ['real_estate_projects.organization_id', 'real_estate_projects.id'], name=op.f('fk_retrieval_audits_organization_id_project_id_real_estate_projects')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_retrieval_audits_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_retrieval_audits'))
    )
    op.create_index('ix_retrieval_audits_org_time', 'retrieval_audits', ['organization_id', 'created_at'], unique=False)
    op.add_column('knowledge_documents', sa.Column('source_id', sa.Uuid(), nullable=True))
    op.add_column('knowledge_documents', sa.Column('version', sa.Integer(), server_default='1', nullable=False))
    op.add_column('knowledge_documents', sa.Column('content_hash', sa.String(length=64), nullable=True))
    op.add_column('knowledge_documents', sa.Column('status', sa.String(length=16), server_default='draft', nullable=False))
    op.add_column('knowledge_documents', sa.Column('processing', sa.String(length=16), server_default='pending', nullable=False))
    op.add_column('knowledge_documents', sa.Column('error_note', sa.String(length=200), nullable=True))
    op.add_column('knowledge_documents', sa.Column('retrieved_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False))
    op.create_index('ix_knowledge_documents_org_status', 'knowledge_documents', ['organization_id', 'status'], unique=False)
    op.create_unique_constraint(op.f('uq_knowledge_documents_organization_id_id'), 'knowledge_documents', ['organization_id', 'id'])
    op.create_unique_constraint(op.f('uq_knowledge_documents_organization_id_source_id_content_hash'), 'knowledge_documents', ['organization_id', 'source_id', 'content_hash'])
    op.create_unique_constraint(op.f('uq_knowledge_documents_organization_id_source_id_version'), 'knowledge_documents', ['organization_id', 'source_id', 'version'])
    op.create_foreign_key(op.f('fk_knowledge_documents_organization_id_source_id_knowledge_sources'), 'knowledge_documents', 'knowledge_sources', ['organization_id', 'source_id'], ['organization_id', 'id'])
    op.add_column('knowledge_documents', sa.Column('extracted', postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False))
    op.create_check_constraint(op.f('ck_knowledge_documents_status'), 'knowledge_documents', "status IN ('draft', 'pending_review', 'approved', 'rejected', 'archived')")
    op.create_check_constraint(op.f('ck_knowledge_documents_processing'), 'knowledge_documents', "processing IN ('pending', 'ready', 'failed', 'needs_ocr', 'deleted')")
    op.create_check_constraint(op.f('ck_knowledge_documents_version'), 'knowledge_documents', 'version >= 1')
    op.create_check_constraint(op.f('ck_knowledge_documents_approved_evidence'), 'knowledge_documents',
                               "status <> 'approved' OR (processing = 'ready' AND verified_at IS NOT NULL AND source_id IS NOT NULL)")
    op.create_table('knowledge_chunks',
    sa.Column('document_id', sa.Uuid(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('heading', sa.String(length=200), nullable=False),
    sa.Column('topic', sa.String(length=24), nullable=False),
    sa.Column('excerpt', sa.Text(), nullable=False),
    sa.Column('terms', postgresql.ARRAY(sa.Text()), nullable=False),
    sa.Column('content_hash', sa.String(length=64), nullable=False),
    sa.Column('customer_safe', sa.Boolean(), nullable=False),
    sa.Column('embedding_model', sa.String(length=100), nullable=True),
    sa.Column('embedding', Vector(384), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('(embedding IS NULL) = (embedding_model IS NULL)', name=op.f('ck_knowledge_chunks_embedding_model')),
    sa.CheckConstraint('position >= 0 AND length(excerpt) > 0', name=op.f('ck_knowledge_chunks_position_excerpt')),
    sa.ForeignKeyConstraint(['organization_id', 'document_id'], ['knowledge_documents.organization_id', 'knowledge_documents.id'], name=op.f('fk_knowledge_chunks_organization_id_document_id_knowledge_documents'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_knowledge_chunks_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_knowledge_chunks')),
    sa.UniqueConstraint('organization_id', 'document_id', 'position', name=op.f('uq_knowledge_chunks_organization_id_document_id_position'))
    )
    op.create_index('ix_knowledge_chunks_org_model_hash', 'knowledge_chunks', ['organization_id', 'embedding_model', 'content_hash'], unique=False)
    op.create_index('ix_knowledge_chunks_terms', 'knowledge_chunks', ['terms'], unique=False, postgresql_using='gin')
    op.create_table('project_knowledge',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('document_id', sa.Uuid(), nullable=False),
    sa.Column('aliases', postgresql.ARRAY(sa.String(length=150)), nullable=False),
    sa.Column('attributes', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['organization_id', 'document_id'], ['knowledge_documents.organization_id', 'knowledge_documents.id'], name=op.f('fk_project_knowledge_organization_id_document_id_knowledge_documents')),
    sa.ForeignKeyConstraint(['organization_id', 'project_id'], ['real_estate_projects.organization_id', 'real_estate_projects.id'], name=op.f('fk_project_knowledge_organization_id_project_id_real_estate_projects')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_project_knowledge_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_project_knowledge')),
    sa.UniqueConstraint('organization_id', 'project_id', name=op.f('uq_project_knowledge_organization_id_project_id'))
    )
    op.create_table('property_facts',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('document_id', sa.Uuid(), nullable=False),
    sa.Column('kind', sa.String(length=24), nullable=False),
    sa.Column('value', sa.String(length=300), nullable=False),
    sa.Column('status', sa.String(length=16), server_default='draft', nullable=False),
    sa.Column('valid_from', sa.DateTime(timezone=True), nullable=False),
    sa.Column('valid_until', sa.DateTime(timezone=True), nullable=False),
    sa.Column('verified_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('organization_id', sa.Uuid(), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('price', 'availability', 'dimensions', 'payments', 'offer', 'project_status', 'appointment', 'approval')", name=op.f('ck_property_facts_kind')),
    sa.CheckConstraint("status <> 'approved' OR verified_at IS NOT NULL", name=op.f('ck_property_facts_verified_approval')),
    sa.CheckConstraint("status IN ('draft', 'pending_review', 'approved', 'rejected', 'archived')", name=op.f('ck_property_facts_status')),
    sa.CheckConstraint('valid_until > valid_from', name=op.f('ck_property_facts_validity')),
    sa.ForeignKeyConstraint(['organization_id', 'document_id'], ['knowledge_documents.organization_id', 'knowledge_documents.id'], name=op.f('fk_property_facts_organization_id_document_id_knowledge_documents')),
    sa.ForeignKeyConstraint(['organization_id', 'project_id'], ['real_estate_projects.organization_id', 'real_estate_projects.id'], name=op.f('fk_property_facts_organization_id_project_id_real_estate_projects')),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('fk_property_facts_organization_id_organizations')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_property_facts'))
    )
    op.create_index('ix_property_facts_scope', 'property_facts', ['organization_id', 'project_id', 'kind', 'status'], unique=False)
    for table in ('knowledge_sources', 'knowledge_chunks', 'project_knowledge', 'property_facts',
                  'knowledge_reviews', 'retrieval_audits'):
        op.execute(f'ALTER TABLE {table} ENABLE ROW LEVEL SECURITY')
        op.execute(f'ALTER TABLE {table} FORCE ROW LEVEL SECURITY')
        predicate = "organization_id = NULLIF(current_setting('app.organization_id', true), '')::uuid"
        op.execute(f'CREATE POLICY tenant_scope ON {table} USING ({predicate}) WITH CHECK ({predicate})')


def downgrade() -> None:
    op.drop_index('ix_property_facts_scope', table_name='property_facts')
    op.drop_table('property_facts')
    op.drop_table('project_knowledge')
    op.drop_index('ix_knowledge_chunks_terms', table_name='knowledge_chunks', postgresql_using='gin')
    op.drop_index('ix_knowledge_chunks_org_model_hash', table_name='knowledge_chunks')
    op.drop_table('knowledge_chunks')
    op.drop_index('ix_retrieval_audits_org_time', table_name='retrieval_audits')
    op.drop_table('retrieval_audits')
    op.drop_index('ix_knowledge_reviews_entity', table_name='knowledge_reviews')
    op.drop_table('knowledge_reviews')
    op.drop_constraint(op.f('ck_knowledge_documents_approved_evidence'), 'knowledge_documents', type_='check')
    op.drop_constraint(op.f('ck_knowledge_documents_version'), 'knowledge_documents', type_='check')
    op.drop_constraint(op.f('ck_knowledge_documents_processing'), 'knowledge_documents', type_='check')
    op.drop_constraint(op.f('ck_knowledge_documents_status'), 'knowledge_documents', type_='check')
    op.drop_column('knowledge_documents', 'extracted')
    op.drop_constraint(op.f('fk_knowledge_documents_organization_id_source_id_knowledge_sources'), 'knowledge_documents', type_='foreignkey')
    op.drop_constraint(op.f('uq_knowledge_documents_organization_id_source_id_version'), 'knowledge_documents', type_='unique')
    op.drop_constraint(op.f('uq_knowledge_documents_organization_id_source_id_content_hash'), 'knowledge_documents', type_='unique')
    op.drop_constraint(op.f('uq_knowledge_documents_organization_id_id'), 'knowledge_documents', type_='unique')
    op.drop_index('ix_knowledge_documents_org_status', table_name='knowledge_documents')
    op.drop_column('knowledge_documents', 'retrieved_at')
    op.drop_column('knowledge_documents', 'error_note')
    op.drop_column('knowledge_documents', 'processing')
    op.drop_column('knowledge_documents', 'status')
    op.drop_column('knowledge_documents', 'content_hash')
    op.drop_column('knowledge_documents', 'version')
    op.drop_column('knowledge_documents', 'source_id')
    op.drop_table('knowledge_sources')
