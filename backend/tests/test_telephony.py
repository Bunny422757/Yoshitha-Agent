import asyncio
import json
from base64 import b64encode
from datetime import datetime, timezone
from decimal import Decimal
from hmac import digest
from uuid import uuid4

import httpx2
import pytest

from app.telephony.config import TelephonySettings
from app.telephony.lifecycle import quote, permitted, valid_transition
from app.telephony.media import TelephoneTransport, PhoneCodec, decode_sample, from_mulaw, stream_start
from app.telephony.providers import MockTelephonyProvider, PlivoTelephonyProvider, ProviderError, verified_callback, stream_xml
from app.voice.engine import SessionExit


def test_lifecycle_and_billing_pulses():
    assert valid_transition("queued", "initiated")
    assert valid_transition("initiated", "answered")
    assert not valid_transition("answered", "ringing")
    assert not valid_transition("completed", "answered")
    assert not valid_transition("busy", "ringing")
    settings = TelephonySettings(phone_inr_per_minute=Decimal("0.6"), pulse_seconds=30,
        media_inr_per_minute=0, infrastructure_inr_per_minute=0, connection_fee_inr=Decimal("0.125"))
    assert quote(settings, 31, Decimal(".015")).total == Decimal("0.740000")
    assert quote(settings, 31).billed_seconds == 60
    assert quote(settings, 0).total == 0
    at = datetime(2026, 1, 1, 3, 30, tzinfo=timezone.utc)
    assert permitted(at, 9, 18) and not permitted(at, 10, 18)
    with pytest.raises(ValueError):
        TelephonySettings(provider="plivo", live_enabled=True)


def test_mock_provider_and_plivo_http_contract():
    async def run():
        mock = MockTelephonyProvider()
        with pytest.raises(ProviderError):
            await mock.request_call("+12025550201", uuid4())
        job, receipt = uuid4(), uuid4()
        assert (await mock.request_call("+12025550100", job)).reference == f"mock-{job}"
        observed = []
        def reply(request):
            observed.append(request)
            payload = json.loads(request.content or b"{}")
            if request.method == "POST":
                assert request.url.host == "api.plivo.com"
                assert payload["from"] == "12025550101" and payload["to"] == "12025550102"
                assert payload["answer_url"].endswith(f"/{job}/answer")
                return httpx2.Response(201, json={"request_uuid": str(receipt)})
            return httpx2.Response(204)
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(reply)) as client:
            disabled = PlivoTelephonyProvider(client, "MOCKACCOUNT", "fixture-only", "+12025550101", "https://call.test")
            with pytest.raises(ProviderError):
                await disabled.request_call("+12025550102", job)
            assert not observed
            enabled = PlivoTelephonyProvider(client, "MOCKACCOUNT", "fixture-only", "+12025550101", "https://call.test", enabled=True)
            assert (await enabled.request_call("+12025550102", job)).reference == str(receipt)
            await enabled.end_call(str(receipt))
            assert len(observed) == 2
    asyncio.run(run())
    assert "audio/x-mulaw;rate=8000" in stream_xml("wss://call.test/media/abc", 30)


def test_webhook_signature_and_replay():
    class Cache:
        used = set()
        async def set(self, key, value, **settings):
            if key in self.used:
                return None
            self.used.add(key)
            return True
    async def run():
        cache = Cache()
        url = "https://example.test/callback?account=qa"
        nonce, token = "nonce123", "fixture-key"
        signature = b64encode(digest(token.encode(), f"{url}.CallStatusringingCallUUIDsynthetic.{nonce}".encode(), "sha256")).decode()
        headers = {"x-plivo-signature-v3": signature, "x-plivo-signature-v3-nonce": nonce}
        fields = b"CallStatus=ringing&CallUUID=synthetic"
        with pytest.raises(ProviderError, match="authentication"):
            await verified_callback(headers, b"CallStatus=completed&CallUUID=synthetic", url, "qa", token, cache, "test")
        assert await verified_callback(headers, fields, url, "qa", token, cache, "test") == {"CallUUID": "synthetic", "CallStatus": "ringing"}
        with pytest.raises(ProviderError, match="already accepted"):
            await verified_callback(headers, fields, url, "qa", token, cache, "test")
    asyncio.run(run())


def test_plivo_media_codec_bounds_and_interruptions():
    class Socket:
        def __init__(self, frames):
            self.frames, self.sent = iter(frames), []
        async def receive(self):
            return next(self.frames)
        async def send_json(self, data):
            self.sent.append(data)
    silence = bytes([255]) * 160
    assert decode_sample(255) == 0
    assert from_mulaw(silence, 16000) == b"\0" * 640
    assert PhoneCodec(24000).downsample(b"\0" * 960) == silence
    assert stream_start({"event":"start", "start":{"callId":"mock-id", "streamId":"s", "tracks":["inbound"],
        "mediaFormat":{"encoding":"audio/x-mulaw","sampleRate":8000}}}, "mock-id") == "s"
    def wire(seq, stream="s"):
        return {"type":"websocket.receive", "text":json.dumps({"event":"media", "streamId":stream,
            "sequenceNumber":seq, "media":{"track":"inbound", "payload":b64encode(silence).decode()}})}
    async def run():
        socket = Socket([wire(2), wire(1), wire(2), wire(3), wire(4,"foreign")])
        bridge = TelephoneTransport(socket, "s", 16000, 24000, is_simulated=True)
        assert len((await bridge.receive())["bytes"]) == 640
        assert len((await bridge.receive())["bytes"]) == 640 and bridge.last_sequence == 3
        with pytest.raises(SessionExit, match="identifier"):
            await bridge.receive()
        await bridge.send_bytes((1).to_bytes(4, "little") + b"\0" * 960)
        await bridge.send_json({"type":"interrupt", "generation":2})
        await bridge.send_bytes((1).to_bytes(4, "little") + b"\0" * 960)
        assert [item["event"] for item in socket.sent] == ["playAudio", "clearAudio", "voice"]
    asyncio.run(run())
