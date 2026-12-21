import asyncio
import json
import logging
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.main import create_app
from app.observability import SafeJsonFormatter
from app.providers import AudioFormat, Message, mock_providers
from app.security import PASSWORD_HASHER, session_key, verify_password


def test_settings_reject_insecure_options(monkeypatch):
    values = {"database_url": "postgresql+psycopg://127.0.0.1/yoshitha", "redis_url": "redis://127.0.0.1"}
    monkeypatch.setenv("YA_LIVE_CALLING_ENABLED", "false")
    assert Settings(**values).live_calling_enabled is False
    for override in (
        {"database_url": "sqlite:///local.db"}, {"live_calling_enabled": True},
        {"allowed_origins": ["*"]}, {"allowed_origins": ["https://admin.example/path"]},
        {"trusted_hosts": ["*"]}, {"environment": "production", "secure_cookie": False},
        {"secure_cookie": False, "allowed_origins": ["http://admin.example"]},
        {"telephony_provider": "plivo"},
    ):
        with pytest.raises(ValidationError):
            Settings(**(values | override))


def test_password_hash_and_safe_logging():
    value = "synthetic password for unit tests"
    hashed = PASSWORD_HASHER.hash(value)
    assert hashed.startswith("$argon2id$") and hashed != PASSWORD_HASHER.hash(value)
    assert verify_password(hashed, value)
    assert not verify_password(hashed, "wrong")
    assert not verify_password("invalid hash", value)
    assert value not in session_key("test", value)
    record = logging.LogRecord("test", logging.INFO, "", 0, "secret=%s", (value,), None)
    record.event = "request"
    record.route = "/api/v1/agents/{agent_id}"
    output = SafeJsonFormatter().format(record)
    assert value not in output and json.loads(output)["route"] == record.route


def test_liveness_and_unavailable_dependency_readiness():
    settings = Settings(database_url="postgresql+psycopg://127.0.0.1:1/yoshitha",
                        redis_url="redis://127.0.0.1:1", trusted_hosts=["testserver"])
    with TestClient(create_app(settings)) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")
        assert live.status_code == 200 and live.json() == {"status": "live"}
        assert ready.status_code == 503
        assert ready.json() == {"status": "unavailable", "checks": {"postgres": False, "redis": False}}
        assert client.get("/api/v1/dashboard").status_code == 401
        assert live.headers["Cache-Control"] == "no-store"
        assert client.get("/health/live", headers={"Host": "untrusted.example"}).status_code == 400


def test_mock_provider_streams_and_receipt():
    async def check():
        providers = mock_providers("synthetic-model")
        encoding = AudioFormat("pcm_s16le", 8000)

        async def frames():
            yield b""
            yield b"\0\0"

        turns = [turn async for turn in providers.stt.recognize(frames(), encoding)]
        assert [turn.final for turn in turns] == [False, True]
        assert turns[-1].language == "te-IN"
        for language in ("hi-IN", "en-IN", "te-IN"):
            response = [part async for part in providers.llm.generate([Message("user", "test")], language)]
            assert response and "test" != response[0]
            chunks = [chunk async for chunk in providers.tts.synthesize(response[0], language, encoding)]
            assert chunks == [bytes(1600)]
        job = uuid4()
        receipt = await providers.telephony.request_call("simulation-only", job)
        assert receipt.simulated and receipt.reference == f"mock-{job}"

    asyncio.run(check())
