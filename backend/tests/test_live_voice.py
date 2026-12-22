import asyncio
import ssl
from collections import Counter
from contextlib import aclosing, asynccontextmanager
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest

from app.providers import AudioFormat, Message, ProviderUsage, Transcript
from app.voice.adapters import Bulbul, Saaras, SarvamChat, SimulatedSpeech, VoiceProviders, sarvam_tls_context
from app.voice.config import VoiceSettings
from app.voice.dialogue import Dialogue
from app.voice.engine import Start, Utterance, VoiceSession
from app.voice.errors import ProviderFailure
from app.voice.normalization import for_synthesis
from app.voice.usage import Usage


def live_config(**options):
    defaults = dict(mode="live", sarvam_key="offline-fixture", stt_inr_per_minute="0.55",
                    tts_inr_per_thousand="2", llm_provider="mock", coforge_enabled=False)
    return VoiceSettings(_env_file=None, **(defaults | options))


@pytest.mark.parametrize("rate,language", [(8000, "hi-IN"), (16000, "te-IN"), (16000, "en-IN")])
def test_saaras_streams_partial_before_end_of_input(monkeypatch, rate, language):
    async def exercise():
        sent = []
        audio_sent, partial_seen, sent_end = asyncio.Event(), asyncio.Event(), asyncio.Event()
        pcm = bytes(rate // 25)

        class Socket:
            async def recv(self):
                return '{"event":"session.begin"}'

            async def send(self, value):
                sent.append(value)
                if value == pcm:
                    audio_sent.set()
                if value == '{"event":"end"}':
                    sent_end.set()

            async def __aiter__(self):
                await audio_sent.wait()
                yield '{"event":"transcript.partial","text":"Plot"}'
                await sent_end.wait()
                yield ('{"event":"transcript.final","text":"Plot budget",'
                       f'"language":"{language}","language_confidence":0.94}}')
                yield '{"event":"session.end","audio_duration_s":0.02}'

        @asynccontextmanager
        async def fake_socket(url, **kwargs):
            query = parse_qs(urlsplit(url).query)
            assert query["sample_rate"] == [str(rate)]
            assert query["mode"] == ["codemix"] and query["language_code"] == ["auto"]
            assert query["encoding"] == ["linear16"]
            assert kwargs["additional_headers"]["api-subscription-key"] == "stt-fixture"
            assert kwargs["ssl"].check_hostname
            yield Socket()

        async def frames():
            yield pcm
            await partial_seen.wait()

        monkeypatch.setattr("app.voice.adapters.connect", fake_socket)
        stt = Saaras(live_config(stt_key="stt-fixture", provider_timeout_seconds=0.2))
        async with aclosing(stt.recognize(frames(), AudioFormat("pcm_s16le", rate), "te-IN")) as stream:
            assert await anext(stream) == Transcript("Plot", "te-IN", False)
            partial_seen.set()
            assert await anext(stream) == Transcript("Plot budget", language, True, 0.94)
            assert await anext(stream) == ProviderUsage(audio_seconds=0.02)
            with pytest.raises(StopAsyncIteration):
                await anext(stream)
        assert sent == ['{"event":"speech_start"}', pcm, '{"event":"speech_end"}', '{"event":"end"}']

    asyncio.run(exercise())


@pytest.mark.parametrize("status,reason", [(401, "sarvam_auth"), (402, "sarvam_quota"), (429, "sarvam_rate")])
def test_non_retryable_sarvam_errors_hide_provider_response(status, reason):
    async def exercise():
        requests = Counter()
        config = live_config(retries=2, llm_provider="sarvam", llm_input_inr_per_million=10,
                             llm_output_inr_per_million=25)

        async def handler(request):
            requests[request.url.path] += 1
            return httpx2.Response(status, json={"error": "private provider diagnostics"})

        async with httpx2.AsyncClient(base_url="https://fixture.invalid", transport=httpx2.MockTransport(handler)) as http:
            mock = SimulatedSpeech()
            tts, llm = Bulbul(config, http), SarvamChat(config, http)
            voice = VoiceSession(None, config, VoiceProviders(mock, tts, llm),
                                 Start(type="start", language="te-IN", voice=next(iter(config.voices))))
            with pytest.raises(ProviderFailure) as failure:
                await voice.plan("te-IN")
            assert failure.value.reason == reason and "private" not in str(failure.value)
            with pytest.raises(ProviderFailure) as failure:
                async for _ in voice.stream_with_retry("tts", lambda: tts.synthesize(
                    "Synthetic", "te-IN", AudioFormat("pcm_s16le", 8000), voice=voice.voice, pace=1), lambda: None):
                    pytest.fail("Unexpected playback")
            assert failure.value.reason == reason
            assert voice.usage.retried == 0 and voice.usage.failed == 2
        assert requests == {"/v2/chat/completions": 1, "/text-to-speech/stream": 1}

    asyncio.run(exercise())


def test_live_pcm_alignment_and_cancellation_close_stream():
    class PCM(httpx2.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            yield b"\x01"
            yield b"\x02\x03\x04"
            await asyncio.Event().wait()

        async def aclose(self):
            self.closed = True

    async def exercise():
        pcm = PCM()
        settings = live_config()

        async def handler(request):
            assert request.headers["api-subscription-key"] == "offline-fixture"
            return httpx2.Response(200, headers={"content-type": "audio/pcm"}, stream=pcm)

        async with httpx2.AsyncClient(base_url="https://fixture.invalid", transport=httpx2.MockTransport(handler)) as http:
            mock, tts = SimulatedSpeech(), Bulbul(settings, http)
            voice = VoiceSession(None, settings, VoiceProviders(mock, tts, mock),
                                 Start(type="start", language="hi-IN", voice=next(iter(settings.voices))))
            async with aclosing(voice.stream_with_retry("tts", lambda: tts.synthesize(
                "Synthetic", "hi-IN", AudioFormat("pcm_s16le", 8000), voice=voice.voice, pace=0.98), lambda: None)) as stream:
                assert await asyncio.wait_for(anext(stream), timeout=1) == b"\x01\x02\x03\x04"
            assert pcm.closed and voice.usage.cancelled["tts"] == 1

    asyncio.run(exercise())


def test_live_chat_sse_usage_and_decimal_telemetry():
    async def exercise():
        cfg = live_config(llm_provider="sarvam", llm_input_inr_per_million=10,
                          llm_output_inr_per_million=25, infra_inr_per_minute="0.1")

        async def handler(request):
            import json

            body = json.loads(request.content)
            assert body["messages"][-1]["content"] == "ప్లాట్ budget"
            assert body["model"] == "sarvam-105b-conversations" and "reasoning_effort" not in body
            return httpx2.Response(200, headers={"content-type": "text/event-stream"},
                                   text='data:\n\ndata: {"choices":[{"delta":{"content":"budget"}}]}\n\n'
                                        'data: {"choices":[{"delta":{"content":"/alternate"}}]}\n\n'
                                        'data: {"usage":{"prompt_tokens":26,"completion_tokens":5}}\n\n'
                                        'data: [DONE]\n')

        async with httpx2.AsyncClient(base_url="https://fixture.invalid", transport=httpx2.MockTransport(handler)) as http:
            items = [item async for item in SarvamChat(cfg, http).generate([Message("user", "ప్లాట్ budget")], "te-IN")]
            assert items == ["budget", "/alternate", ProviderUsage(input_tokens=26, output_tokens=5)]
        usage = Usage(cfg)
        usage.reserve("stt", charge_ms=1000)
        usage.reserve("stt", milliseconds=20, charge_ms=0)
        usage.reserve("tts", characters=100)
        stats = usage.snapshot(elapsed_seconds=60)
        assert stats["stt_submitted_seconds"] == 0.02
        assert stats["stt_provider_seconds"] is None and stats["actual_inr"] is None
        assert Decimal(stats["estimated_browser_operating_per_minute_inr"]) == Decimal("0.309167")

    asyncio.run(exercise())


def test_live_pilot_configuration_and_pronunciation():
    with pytest.raises(ValueError, match="authorized pilot"):
        live_config().validate_pilot("local")
    pilot = live_config(pilot_workspace="synthetic-workspace", pilot_id="offline-run", pilot_budget_inr="10")
    pilot.validate_pilot("local")
    with pytest.raises(ValueError, match="local workspace"):
        pilot.validate_pilot("production")
    with pytest.raises(ValueError, match="Coforge is disabled"):
        live_config(coforge_enabled=True).validate_pilot("local")
    sample = "Green Valley 267 sq. yds, ₹24,50,000.50, 12/07/2027."
    assert for_synthesis(sample, "te-IN") == "Green Valley 267 చదరపు గజాలు, 24,50,000.50 రూపాయలు, 12/07/2027."
    assert for_synthesis(sample, "hi-IN") == "Green Valley 267 वर्ग गज, 24,50,000.50 रुपये, 12/07/2027."
    assert for_synthesis(sample, "en-IN") == sample


def test_romanized_switches_and_no_repeat_ai_introduction():
    dialogue = Dialogue(None, ("te-IN", "hi-IN", "en-IN"))
    assert dialogue.ingest(Transcript("Hindi mein boliye", "en-IN", True, 0.2)) == "switch"
    assert dialogue.ingest(Transcript("Telugu lo matladandi", "en-IN", True, 0.2)) == "switch"
    assert dialogue.language == "te-IN"
    assert dialogue.ingest(Transcript("hello", "en-IN", True, 0.98)) == "offer_help"
    assert dialogue.render("offer_help") != dialogue.render("greet")


def test_live_recognition_backpressure_discards_turn_and_recovers():
    class Capture:
        events = []

        async def send_json(self, message):
            self.events.append(message)

    async def exercise():
        mock = SimulatedSpeech()
        cfg = live_config()
        socket = Capture()
        session = VoiceSession(socket, cfg, VoiceProviders(mock, mock, mock),
                               Start(type="start", language="te-IN", voice=next(iter(cfg.voices))))
        frames = asyncio.Queue(maxsize=1)
        frames.put_nowait(b"queued PCM")
        task = asyncio.create_task(asyncio.sleep(10))
        session.utterance = Utterance(0, frames, task)
        assert not await session.queue_audio(b"would exceed the limit")
        with pytest.raises(asyncio.CancelledError):
            await task
        assert session.utterance is None and not session.finished.done()
        assert session.state == "waiting"
        assert [event["type"] for event in socket.events] == ["clear", "state", "notice", "state", "usage"]

    asyncio.run(exercise())


def test_sarvam_tls_checks_certificates_and_rejects_a_bad_ca_file(tmp_path):
    config = live_config()
    context = sarvam_tls_context(config)
    assert context.check_hostname and context.verify_mode is ssl.CERT_REQUIRED

    invalid_ca = tmp_path / "invalid.pem"
    invalid_ca.write_text("Invalid certificate", encoding="utf-8")
    with pytest.raises(ssl.SSLError):
        Saaras(live_config(sarvam_ca_file=invalid_ca))


def test_sarvam_chat_stream_auth_error_is_non_retryable():
    async def exercise():
        cfg = live_config(llm_provider="sarvam", llm_input_inr_per_million=10, llm_output_inr_per_million=25)

        async def handler(request):
            return httpx2.Response(200, headers={"content-type": "text/event-stream"},
                                   text='data: {"error":{"code":"invalid_api_key_error"}}\n\n')

        async with httpx2.AsyncClient(base_url="https://fixture.invalid", transport=httpx2.MockTransport(handler)) as http:
            with pytest.raises(ProviderFailure) as failure:
                async for _ in SarvamChat(cfg, http).generate([Message("user", "Synthetic")], "en-IN"):
                    pytest.fail("Authentication failure must not produce a reply")
        assert failure.value.reason == "sarvam_auth" and not failure.value.retryable

    asyncio.run(exercise())
