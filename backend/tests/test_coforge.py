import asyncio
import json
from decimal import Decimal

import httpx2
import pytest
from pydantic import ValidationError

from app.providers import Message, ProviderUsage, Transcript
from app.voice.adapters import SarvamChat, SimulatedSpeech, VoiceProviders, providers_for
from app.voice.coforge import CoforgeChat
from app.voice.config import VoiceSettings
from app.voice.engine import Start, VoiceSession
from app.voice.errors import ProviderFailure
from app.voice.usage import Usage

URL = "https://gateway.example.test/tenant/completions"
MODEL_ID = "coforge-fixture-model-42"
KEY = "offline-fixture-key"
MESSAGES = [Message("system", "Give one short answer."), Message("user", "తెలుగులో ప్లాట్ వివరాలు చెప్పండి"),
            Message("assistant", "ఏ ప్రాంతం కావాలి?"), Message("user", "Hyderabad का plot, please.")]


def config(**overrides):
    return VoiceSettings(**({
        "mode": "live", "llm_provider": "coforge", "coforge_enabled": True, "stt_key": "test-stt", "tts_key": "test-tts",
        "coforge_url": URL, "coforge_key": KEY, "coforge_model": MODEL_ID,
        "coforge_text_pointer": "/choices/0/message/content",
        "coforge_input_tokens_pointer": "/usage/prompt_tokens", "coforge_output_tokens_pointer": "/usage/completion_tokens",
        "stt_inr_per_minute": Decimal(".50"), "tts_inr_per_thousand": Decimal("2"),
        "llm_input_inr_per_million": Decimal("10"), "llm_output_inr_per_million": Decimal("20"),
    } | overrides))


async def generate(handler, settings=None):
    async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
        adapter = CoforgeChat(settings or config(), client)
        return [event async for event in adapter.generate(MESSAGES, "te-IN")]


def test_coforge_json_success_uses_exact_model_and_preserves_chat_history():
    reply = "నమస్కారం। Hyderabad में किस area में plot चाहिए?"

    def handler(request):
        assert request.method == "POST" and str(request.url) == URL
        assert request.headers["X-API-KEY"] == KEY
        assert "authorization" not in request.headers
        assert request.headers["content-type"] == "application/json"
        assert request.headers["accept"] == "application/json"
        assert json.loads(request.content) == {
            "model": MODEL_ID, "messages": [{"role": item.role, "content": item.text} for item in MESSAGES],
            "max_tokens": 1000, "temperature": 0.8, "top_p": 0.9,
        }
        return httpx2.Response(200, json={"choices": [{"message": {"content": reply}}],
                                          "usage": {"prompt_tokens": 80, "completion_tokens": 11}})

    settings = config(coforge_message_mode="chat", coforge_temperature=.8, coforge_top_p=.9, coforge_max_tokens=1000)
    assert asyncio.run(generate(handler, settings)) == [reply, ProviderUsage(input_tokens=80, output_tokens=11)]


def test_coforge_user_only_serializes_instructions_and_supports_explicit_response_mapping():
    def handler(request):
        body = json.loads(request.content)
        assert set(body) == {"model", "messages", "max_completion_tokens"}
        assert body["messages"][0]["role"] == "user" and len(body["messages"]) == 1
        wrapped = json.loads(body["messages"][0]["content"])
        assert wrapped["instructions"] == [MESSAGES[0].text]
        assert wrapped["response_language"] == "te-IN"
        assert wrapped["conversation"] == [{"role": item.role, "content": item.text} for item in MESSAGES[1:]]
        return httpx2.Response(200, json={"result/voice": {"say~text": "plot चाहिए"},
                                          "accounting": {"input": 0, "output": 3}})

    settings = config(coforge_token_limit_field="max_completion_tokens", coforge_text_pointer="/result~1voice/say~0text",
                      coforge_input_tokens_pointer="/accounting/input", coforge_output_tokens_pointer="/accounting/output")
    assert asyncio.run(generate(handler, settings)) == ["plot चाहिए", ProviderUsage(input_tokens=0, output_tokens=3)]


@pytest.mark.parametrize(("status", "reason"), [(401, "coforge_auth"), (403, "coforge_auth"),
                                                 (404, "coforge_request"), (422, "coforge_request"),
                                                 (307, "coforge_protocol")])
def test_coforge_rejects_credentials_unknown_models_parameters_and_redirects(status, reason):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx2.Response(status, headers={"Location": "https://redirect.example.test/secret"},
                               json={"error": f"untrusted body containing {KEY}"})

    with pytest.raises(ProviderFailure) as failure:
        asyncio.run(generate(handler))
    assert failure.value.reason == reason and not failure.value.retryable and not failure.value.local_fallback
    assert KEY not in str(failure.value) and calls == [URL]


@pytest.mark.parametrize(("delay", "allowed"), [("0", True), ("15", False), ("invalid", True)])
def test_coforge_rate_limited_retry_after_is_bounded(delay, allowed):
    with pytest.raises(ProviderFailure) as failure:
        asyncio.run(generate(lambda _: httpx2.Response(429, headers={"Retry-After": delay})))
    assert failure.value.retryable == allowed and failure.value.local_fallback
    assert failure.value.reason == "coforge_rate_limit"


@pytest.mark.parametrize(("media_type", "content", "reason"), [
    ("application/json", b"broken", "coforge_schema"),
    ("application/json", b'{"choices":[{"message":{"content":null}}]}', "coforge_schema"),
    ("application/json", b'{"data":"unexpected shape"}', "coforge_schema"),
    ("application/json", b" " * (256 * 1024 + 1), "coforge_schema"),
    ("text/html", b"login required", "coforge_schema"),
    ("text/event-stream", b"data: fixture\n\n", "coforge_streaming"),
])
def test_coforge_malformed_responses_and_unverified_streaming_fail_closed(media_type, content, reason):
    with pytest.raises(ProviderFailure) as failure:
        asyncio.run(generate(lambda _: httpx2.Response(200, headers={"Content-Type": media_type}, content=content)))
    assert failure.value.reason == reason and not failure.value.retryable and not failure.value.local_fallback


@pytest.mark.parametrize("usage", [None, {"prompt_tokens": -3, "completion_tokens": 7},
                                         {"prompt_tokens": 4, "completion_tokens": True}, {"prompt_tokens": 3}])
def test_coforge_missing_or_invalid_usage_is_never_fabricated(usage):
    response = {"choices": [{"message": {"content": "verify"}}], "usage": usage}
    assert asyncio.run(generate(lambda _: httpx2.Response(200, json=response))) == ["verify"]


def test_coforge_deadline_closes_incomplete_request_without_retrying_an_ambiguous_post():
    cancelled = False

    async def handler(_):
        nonlocal cancelled
        try:
            await asyncio.Event().wait()
        finally:
            cancelled = True

    with pytest.raises(ProviderFailure) as failure:
        asyncio.run(generate(handler, config(coforge_timeout_seconds=.1)))
    assert cancelled and failure.value.reason == "coforge_timeout"
    assert not failure.value.retryable and failure.value.local_fallback


def test_coforge_cancellation_propagates_to_http_request():
    async def exercise():
        started = asyncio.Event()
        cancelled = asyncio.Event()

        async def handler(_):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        task = asyncio.create_task(generate(handler))
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert cancelled.is_set()

    asyncio.run(exercise())


def test_coforge_does_not_forward_gateway_cookies_between_requests():
    def handler(request):
        assert "cookie" not in request.headers
        return httpx2.Response(200, headers={"Set-Cookie": "session=fixture; Path=/; Secure"},
                               json={"choices": [{"message": {"content": "verify"}}]})

    async def exercise():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            adapter = CoforgeChat(config(), client)
            for _ in range(2):
                assert [event async for event in adapter.generate(MESSAGES, "te-IN")] == ["verify"]

    asyncio.run(exercise())


def test_provider_selection_requires_explicit_opt_in_and_preserves_mock_and_sarvam(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "coforge")
    monkeypatch.setenv("COFORGE_MODEL", MODEL_ID)
    assert VoiceSettings(mode="mock").selected_llm == "mock"
    async def exercise():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: pytest.fail("Unexpected HTTP request"))) as client:
            assert isinstance(providers_for(VoiceSettings(mode="mock"), client).llm, SimulatedSpeech)
            assert isinstance(providers_for(config(llm_provider=None), client).llm, SimulatedSpeech)
            assert isinstance(providers_for(config(coforge_enabled=False), client).llm, SimulatedSpeech)
            assert isinstance(providers_for(config(), client).llm, CoforgeChat)
            sarvam = config(llm_provider="sarvam", coforge_enabled=False, llm_key="test")
            assert isinstance(providers_for(sarvam, client).llm, SarvamChat)

    asyncio.run(exercise())


@pytest.mark.parametrize("selector", ["mock", "coforge"])
def test_disabled_coforge_needs_no_credentials_with_live_speech(selector):
    settings = VoiceSettings(_env_file=None, mode="live", llm_provider=selector, coforge_enabled=False,
                             stt_key="test-stt", tts_key="test-tts", stt_inr_per_minute=Decimal("0.50"),
                             tts_inr_per_thousand=Decimal("2"))
    usage = Usage(settings)
    assert settings.selected_llm == "mock"
    usage.reserve("stt", milliseconds=60_000)
    usage.reserve("llm", input_bound=1000, output_bound=50)
    assert usage.snapshot()["rates_configured"] and usage.estimated == Decimal("0.50")

    async def exercise():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: pytest.fail("Unexpected HTTP request"))) as client:
            provider = providers_for(settings, client).llm
            pieces = [chunk async for chunk in provider.generate([Message("user", "I want a plot")], "en-IN")]
            assert "".join(pieces) == "property"

    asyncio.run(exercise())


@pytest.mark.parametrize("override", [
    {"coforge_model": ""}, {"coforge_model": " fixture-id"}, {"coforge_key": "REPLACE_WITH_KEY"},
    {"coforge_url": "http://example.test/api"}, {"coforge_url": "https://example.test/a?key=secret"},
    {"coforge_text_pointer": "choices[0]"}, {"coforge_text_pointer": None},
    {"coforge_output_tokens_pointer": None}, {"coforge_temperature": 8}, {"coforge_top_p": 0},
    {"coforge_max_tokens": 2000},
])
def test_coforge_config_rejects_missing_contract_and_invalid_parameters(override):
    with pytest.raises(ValidationError):
        config(**override)


@pytest.mark.parametrize(("statuses", "expected_attempts", "fallback"), [
    ([429, 200], 2, False), ([429, 429], 2, True), ([503], 1, True), ([401], 1, False),
])
def test_voice_engine_retries_or_falls_back_locally_without_cross_provider_requests(statuses, expected_attempts, fallback):
    class CaptureSocket:
        def __init__(self):
            self.events = []

        async def send_json(self, event):
            self.events.append(event)

        async def send_bytes(self, _):
            pass

    calls = []

    def handler(request):
        assert str(request.url) == URL
        calls.append(request)
        return httpx2.Response(statuses[len(calls) - 1], headers={"Retry-After": "0"},
                               json={"choices": [{"message": {"content": "location"}}],
                                     "usage": {"prompt_tokens": 12, "completion_tokens": 2}})

    async def exercise():
        settings, socket, simulated = config(), CaptureSocket(), SimulatedSpeech()
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            providers = VoiceProviders(simulated, simulated, CoforgeChat(settings, client))
            voice = VoiceSession(socket, settings, providers, Start(type="start", language="en-IN", voice="Standard"))
            voice.dialogue.ingest(Transcript("I am interested in plots", "en-IN", True))
            await voice.respond(0, None)
        notices = [item["message"] for item in socket.events if item["type"] == "notice"]
        speech = [item["text"] for item in socket.events if item["type"] == "transcript"]
        assert len(calls) == expected_attempts == voice.usage.requests["llm"]
        assert voice.usage.retried == expected_attempts - 1
        if fallback:
            assert len(speech) == 1 and "verified details" in speech[0] and "local follow-up" in notices[0]
        elif statuses[-1] == 200:
            assert len(speech) == 1 and "Which area" in speech[0] and not notices
            assert (voice.usage.input_tokens, voice.usage.output_tokens) == (12, 2)
            assert any(event["type"] == "timings" and isinstance(event["llm_ms"], int) for event in socket.events)
        else:
            assert not speech and "credentials" in notices[0]

    asyncio.run(exercise())
