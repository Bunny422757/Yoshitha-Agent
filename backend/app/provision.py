import psycopg
from psycopg import sql
from sqlalchemy.engine import make_url

from app.config import Settings


def provision_runtime(settings: Settings) -> None:
    if settings.migration_database_url is None:
        raise SystemExit("YA_MIGRATION_DATABASE_URL is required for provisioning")
    admin = make_url(settings.migration_database_url.get_secret_value())
    runtime = make_url(settings.database_url.get_secret_value())
    if not runtime.username or not runtime.password or runtime.username == admin.username:
        raise SystemExit("Configure a separate runtime database user and password")
    if (admin.host, admin.port, admin.database) != (runtime.host, runtime.port, runtime.database):
        raise SystemExit("Migration and runtime URLs must address the same database")

    role = sql.Identifier(runtime.username)
    # PostgreSQL utility statements require a literal here. psycopg quotes it safely.
    credential = sql.Literal(runtime.password)
    with psycopg.connect(admin.set(drivername="postgresql").render_as_string(hide_password=False)) as db:
        db.execute("SELECT pg_advisory_xact_lock(729840219)")
        existing = db.execute(
            "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb, rolreplication, rolinherit "
            "FROM pg_roles WHERE rolname = %s", (runtime.username,),
        ).fetchone()
        if existing is None:
            db.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD {}").format(role, credential))
        elif any(existing) or db.execute(
            "SELECT 1 FROM pg_auth_members WHERE member = (SELECT oid FROM pg_roles WHERE rolname = %s)",
            (runtime.username,),
        ).fetchone():
            raise SystemExit("The existing runtime role has elevated privileges or role memberships")
        else:
            db.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(role, credential))
        db.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(runtime.database), role))
        db.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role))
        db.execute(sql.SQL(
            "GRANT SELECT ON alembic_version, organizations, users, agents, contacts, call_sessions, appointments TO {}"
        ).format(role))
        db.execute(sql.SQL("GRANT UPDATE (password_hash, updated_at) ON users TO {}").format(role))
        db.execute(sql.SQL("GRANT INSERT ON agents, audit_logs TO {}").format(role))
        db.execute(sql.SQL("GRANT UPDATE (name, language, configuration, active, project_id, updated_at) ON agents TO {}").format(role))
        db.execute(sql.SQL("GRANT SELECT, INSERT ON lead_intakes TO {}").format(role))
        db.execute(sql.SQL("GRANT SELECT, INSERT ON campaigns TO {}").format(role))
        db.execute(sql.SQL("GRANT UPDATE (status, configuration, updated_at) ON campaigns TO {}").format(role))
        db.execute(sql.SQL(
            "GRANT SELECT, INSERT, UPDATE ON knowledge_sources, knowledge_documents, project_knowledge, "
            "property_facts, real_estate_projects TO {}"
        ).format(role))
        db.execute(sql.SQL("GRANT SELECT, INSERT, DELETE ON knowledge_chunks TO {}").format(role))
        db.execute(sql.SQL("GRANT SELECT, INSERT ON knowledge_reviews TO {}").format(role))
        db.execute(sql.SQL("GRANT INSERT ON retrieval_audits TO {}").format(role))
        db.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE ON call_jobs, call_sessions, telephone_calls, telephone_handoffs TO {}").format(role))
        db.execute(sql.SQL("GRANT SELECT, INSERT ON consent_records, suppression_entries, telephone_events, lead_outcomes, transcript_turns, usage_records TO {}").format(role))
        db.execute(sql.SQL("GRANT INSERT ON contacts TO {}").format(role))
        db.execute(sql.SQL("GRANT UPDATE (updated_at) ON contacts TO {}").format(role))


if __name__ == "__main__":
    try:
        provision_runtime(Settings())
    except psycopg.Error:
        raise SystemExit("Database role provisioning failed") from None
