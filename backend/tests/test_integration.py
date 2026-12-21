import os
import secrets
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from redis import Redis
from sqlalchemy.engine import make_url

from app.config import Settings
from app.database import SCHEMA_REVISION, selector_loop_factory
from app.main import create_app
from app.provision import provision_runtime
from app.security import COOKIE, PASSWORD_HASHER, session_key

pytestmark = pytest.mark.integration
ORIGIN = "https://testserver"
ACCOUNT = "staff@example.com"


def native_dsn(value):
    return value.set(drivername="postgresql").render_as_string(hide_password=False)


@pytest.fixture(scope="module")
def services():
    migration_url = os.getenv("YA_TEST_MIGRATION_DATABASE_URL")
    redis_url = os.getenv("YA_TEST_REDIS_URL")
    if not migration_url or not redis_url:
        pytest.skip("Set YA_TEST_MIGRATION_DATABASE_URL and YA_TEST_REDIS_URL for real integration tests")
    tag = uuid4().hex[:14]
    namespace = f"test_{tag}"
    database = sql.Identifier(namespace)
    role = sql.Identifier(namespace)
    admin_url = make_url(migration_url)
    test_admin = admin_url.set(database=namespace)
    runtime = test_admin.set(username=namespace, password=secrets.token_hex(24))
    settings = Settings(database_url=runtime.render_as_string(hide_password=False),
                        migration_database_url=test_admin.render_as_string(hide_password=False),
                        redis_url=redis_url, environment="test", allowed_origins=[ORIGIN], trusted_hosts=["testserver"],
                        secure_cookie=True, redis_namespace=namespace, login_attempts=20)
    password = secrets.token_urlsafe(24)
    with psycopg.connect(native_dsn(admin_url), autocommit=True) as control:
        control.execute(sql.SQL("CREATE DATABASE {}").format(database))
        cache = Redis.from_url(redis_url)
        try:
            with pytest.MonkeyPatch.context() as env:
                env.setenv("YA_DATABASE_URL", settings.database_url.get_secret_value())
                env.setenv("YA_MIGRATION_DATABASE_URL", settings.migration_database_url.get_secret_value())
                env.setenv("YA_REDIS_URL", redis_url)
                config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
                # Import Alembic's environment with the same secure test settings as the app.
                env.setenv("YA_SECURE_COOKIE", "true")
                env.setenv("YA_ALLOWED_ORIGINS", '["https://testserver"]')
                command.upgrade(config, "head")
                command.check(config)
                command.downgrade(config, "base")
                command.upgrade(config, "head")
            provision_runtime(settings)
            provision_runtime(settings)
            org_a, org_b = uuid4(), uuid4()
            hashed = PASSWORD_HASHER.hash(password)
            with psycopg.connect(native_dsn(test_admin)) as db:
                for org, slug, title in ((org_a, "alpha", "Alpha Workspace"), (org_b, "beta", "Beta Workspace")):
                    db.execute("INSERT INTO organizations (id,slug,name) VALUES (%s,%s,%s)", (org, slug, title))
                    for email, role_name in ((ACCOUNT, "admin"), ("viewer@example.com", "viewer"),
                                             ("operator@example.com", "operator")):
                        db.execute("INSERT INTO users (id,organization_id,email,password_hash,role) VALUES (%s,%s,%s,%s,%s)",
                                   (uuid4(), org, email, hashed, role_name))
            yield settings, test_admin, runtime, org_a, org_b, password, cache
        finally:
            for key in cache.scan_iter(f"{namespace}:*"):
                cache.delete(key)
            cache.close()
            control.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(database))
            control.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(role))


@pytest.fixture
def client(services):
    with TestClient(create_app(services[0]), base_url=ORIGIN,
                    backend_options={"loop_factory": selector_loop_factory}) as client:
        yield client


def sign_in(client, password, organization="alpha", email=ACCOUNT):
    return client.post("/api/v1/auth/login", headers={"Origin": ORIGIN},
                       json={"organization": organization, "email": email, "password": password})


def test_readiness_migration_and_vector(services, client):
    _, admin, runtime, *_ = services
    assert client.get("/health/ready").json() == {"status": "ready", "checks": {"postgres": True, "redis": True}}
    with psycopg.connect(native_dsn(admin)) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (SCHEMA_REVISION,)
        assert db.execute("SELECT '[1,2]'::vector <-> '[1,2]'::vector").fetchone() == (0.0,)
        assert db.execute("SELECT count(*) FROM roles").fetchone() == (3,)
    with psycopg.connect(native_dsn(runtime)) as db:
        assert db.execute("SELECT count(*) FROM users").fetchone() == (0,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute("DELETE FROM audit_logs")


def test_authentication_csrf_and_logout(services, client):
    settings, _, _, _, _, password, cache = services
    blocked = client.post("/api/v1/auth/login", headers={"Origin": "https://foreign.example"},
                          json={"organization": "alpha", "email": ACCOUNT, "password": password})
    assert blocked.status_code == 403 and "Access-Control-Allow-Origin" not in blocked.headers
    assert sign_in(client, "incorrect").status_code == 401
    assert sign_in(client, password, "missing").status_code == 401
    login = sign_in(client, password)
    assert login.status_code == 200 and login.json() == {"organization": "Alpha Workspace", "role": "admin"}
    cookie = login.headers["set-cookie"]
    assert all(part in cookie for part in ("HttpOnly", "Secure", "SameSite=strict", "Path=/api"))
    raw = client.cookies[COOKIE]
    assert cache.ttl(session_key(settings.redis_namespace, raw)) > 0
    assert client.get("/api/v1/auth/me").status_code == 200
    assert client.post("/api/v1/auth/logout").status_code == 403
    assert client.post("/api/v1/auth/logout", headers={"Origin": ORIGIN}).status_code == 204
    assert client.get("/api/v1/auth/me", headers={"Cookie": f"{COOKIE}={raw}"}).status_code == 401


def test_roles_tenants_validation_and_audit(services, client):
    _, admin, runtime, org_a, org_b, password, _ = services
    headers = {"Origin": ORIGIN}
    assert client.get("/api/v1/agents").status_code == 401
    for role in ("viewer", "operator"):
        assert sign_in(client, password, email=f"{role}@example.com").json()["role"] == role
        assert client.get("/api/v1/agents").status_code == 200
        assert client.post("/api/v1/agents", headers=headers, json={"name": "Forbidden"}).status_code == 403
    assert sign_in(client, password).status_code == 200
    for bad in ({"name": " "}, {"name": "Agent", "language": "fr-FR"}, {"name": "Agent", "organization_id": str(org_b)}):
        response = client.post("/api/v1/agents", headers=headers, json=bad)
        assert response.status_code == 422 and response.json() == {"detail": "Invalid request data"}
    created = client.post("/api/v1/agents", headers=headers, json={"name": " Intake Agent "})
    assert created.status_code == 201 and created.json()["language"] == "te-IN"
    identifier = created.json()["id"]
    assert client.post("/api/v1/agents", headers=headers, json={"name": "intake agent"}).status_code == 409
    assert client.get(f"/api/v1/agents/{identifier}").status_code == 200
    assert client.get("/api/v1/dashboard").json()["agents"] == 1
    assert sign_in(client, password, "beta").status_code == 200
    assert client.get(f"/api/v1/agents/{identifier}").status_code == 404
    assert client.get("/api/v1/agents").json() == []
    assert client.get("/api/v1/dashboard").json()["agents"] == 0
    with psycopg.connect(native_dsn(runtime)) as db:
        db.execute("SELECT set_config('app.organization_id', %s, true)", (str(org_b),))
        assert not db.execute("SELECT id FROM agents WHERE id = %s", (identifier,)).fetchone()
        with pytest.raises(psycopg.errors.InsufficientPrivilege), db.transaction():
            db.execute("INSERT INTO agents (id,organization_id,name) VALUES (%s,%s,'Cross tenant')", (uuid4(), org_a))
        db.commit()
        assert db.execute("SELECT count(*) FROM agents").fetchone() == (0,)
        db.execute("SELECT set_config('app.organization_id', %s, true)", (str(org_a),))
        assert db.execute("SELECT count(*) FROM agents").fetchone() == (1,)
    with psycopg.connect(native_dsn(admin)) as db:
        events = db.execute("SELECT action FROM audit_logs WHERE organization_id = %s", (org_a,)).fetchall()
        assert events.count(("agent.create",)) == 1 and ("auth.login",) in events


def test_database_constraints(services):
    _, admin, _, org_a, org_b, *_ = services
    contact_id = uuid4()
    with psycopg.connect(native_dsn(admin)) as db:
        db.execute("INSERT INTO contacts (id,organization_id,display_name,phone_e164) VALUES (%s,%s,%s,%s)",
                   (contact_id, org_a, "Synthetic contact", "+12025550101"))
        with pytest.raises(psycopg.errors.UniqueViolation), db.transaction():
            db.execute("INSERT INTO contacts (id,organization_id,display_name,phone_e164) VALUES (%s,%s,%s,%s)",
                       (uuid4(), org_a, "Duplicate contact", "+12025550101"))
        with pytest.raises(psycopg.errors.ForeignKeyViolation), db.transaction():
            db.execute("INSERT INTO consent_records (id,organization_id,contact_id,purpose,decision,source,captured_at) "
                       "VALUES (%s,%s,%s,'followup','granted','test',now())", (uuid4(), org_b, contact_id))
        with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
            db.execute("INSERT INTO usage_records (id,organization_id,event_key,provider,unit,quantity,cost_inr) "
                       "VALUES (%s,%s,'negative','mock','seconds',-1,0)", (uuid4(), org_a))


def test_login_rate_limit_and_allowed_preflight(services):
    settings, *_, password, _ = services
    restricted = settings.model_copy(update={"login_attempts": 2, "redis_namespace": f"{settings.redis_namespace}:limit"})
    with TestClient(create_app(restricted), base_url=ORIGIN,
                    backend_options={"loop_factory": selector_loop_factory}) as client:
        preflight = client.options("/api/v1/auth/login", headers={"Origin": ORIGIN,
            "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"})
        assert preflight.headers["Access-Control-Allow-Origin"] == ORIGIN
        assert preflight.headers["Access-Control-Allow-Credentials"] == "true"
        assert sign_in(client, "incorrect").status_code == 401
        assert sign_in(client, "incorrect").status_code == 401
        limited = sign_in(client, password)
        assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0
