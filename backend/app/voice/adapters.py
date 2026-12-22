import asyncio
import json
import ssl
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from math import isfinite, pi, sin
from struct import pack
from urllib.parse import urlencode

import httpx2
import truststore
from websockets.asyncio.client import connect as WebSocketConnect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from app.providers import (AudioFormat, ConfigurableSynthesis, Language, Message, MeteredLanguageModel,
                           ProviderUsage, StreamingRecognition, Transcript)
from app.voice.coforge import CoforgeChat
from app.voice.config import VoiceSettings
from app.voice.dialogue import BUDGET, LOCATION, PLAN_ACTIONS, WORDS
from app.voice.errors import ProviderFailure

MAX_OUTPUT_TOKENS = 24
TERM_HINTS = ["Yoshitha Infra", "యోషిత ఇన్‌ఫ్రా", "Hyderabad", "Vijayawada", "Sangareddy",
              "Vikarabad", "square yards", "site visit", "registration", "layout", "lakh",
              "చదరపు గజాలు", "సైట్ విజిట్", "రిజిస్ట్రేషన్", "ప్లాట్", "బడ్జెట్",
              "वर्ग गज", "साइट विज़िट", "रजिस्ट्री", "प्लॉट", "बजट"]


class connect(WebSocketConnect):
    # Never forward the account header to a redirected WebSocket.
    def process_redirect(self, exc):
        return exc


def sarvam_tls_context(config: VoiceSettings) -> ssl.SSLContext:
    context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if config.sarvam_ca_file:
        context.load_verify_locations(cafile=str(config.sarvam_ca_file))
    return context


def sarvam_failure(status=None, code=None):
    if type(status) is not int:
        status = None
    if status == 402 or code == "insufficient_quota_error":
        return ProviderFailure(reason="sarvam_quota")
    if status in {401, 403} or code in ("invalid_subscription_key", "invalid_api_key", "invalid_api_key_error"):
        return ProviderFailure(reason="sarvam_auth")
    if status == 429 or code in ("rate_limit_exceeded_error", "model_rate_limit_exceeded_error"):
        return ProviderFailure(reason="sarvam_rate")
    if status in {400, 404, 422} or code in ("invalid_request", "invalid_model"):
        return ProviderFailure(reason="sarvam_settings")
    return ProviderFailure(reason="sarvam_unavailable")


def check_status(response):
    if not response.is_success:
        raise sarvam_failure(response.status_code)


def json_object(raw):
    if not isinstance(raw, str) or len(raw) > 65536:
        raise ValueError("Invalid provider frame")
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("Invalid provider object")
    return result


class SimulatedSpeech:
    async def recognize(self, frames, audio, language=None):
        selected = language or "te-IN"
        line = {"te-IN": "హైదరాబాద్ దగ్గర నివాస స్థలం చూస్తున్నాను.",
                "hi-IN": "मुझे हैदराबाद के पास एक प्लॉट चाहिए।",
                "en-IN": "I’m looking for a residential plot near Hyderabad."}[selected]
        async for frame in frames:
            if frame:
                yield Transcript(line[:len(line) // 2], selected, False)
                break
        else:
            return
        async for _ in frames:
            pass
        yield Transcript(line, selected, True, 1.0)

    async def synthesize(self, text, language, audio, *, voice, pace):
        # A quiet patterned signal exercises actual browser playback without impersonating live speech.
        rate = audio.sample_rate
        count = rate // 25
        blocks = min(38, max(12, round(len(text) / (3 * pace))))
        base = 412 if voice == "simran_en_customer" else 336
        for index in range(blocks):
            frequency = base + (index // 4 % 4) * 32
            yield pack(f"<{count}h", *(int(2900 * sin(2 * pi * frequency * pos / rate)
                                           * sin(pi * pos / count) ** 2) for pos in range(count)))
            await asyncio.sleep(.023)

    async def generate(self, messages, language):
        utterance = next((item.text for item in reversed(messages) if item.role == "user"), "")
        if BUDGET.search(utterance):
            action = "location"
        elif LOCATION.search(utterance):
            action = "property" if "budget mentioned" in messages[0].text else "budget"
        elif any(word in utterance.lower() for word in ("visit", "साइट", "సైట్")):
            action = "visit"
        else:
            action = "property"
        assert action in PLAN_ACTIONS
        yield action[:3]
        await asyncio.sleep(.01)
        yield action[3:]


class Saaras:
    def __init__(self, config: VoiceSettings):
        self.config = config
        self.tls = sarvam_tls_context(config)

    async def recognize(self, frames: AsyncIterator[bytes], audio: AudioFormat,
                        language: Language | None = None) -> AsyncIterator[Transcript | ProviderUsage]:
        params = urlencode({"model": self.config.stt_model, "language_code": "auto",
                            "encoding": "linear16", "sample_rate": audio.sample_rate, "mode": "codemix",
                            "stream_type": "fast", "endpointing": "manual",
                            "keyterms": json.dumps(TERM_HINTS, ensure_ascii=False)})
        headers = {"api-subscription-key": self.config.key_for("stt")}
        try:
            async with connect(f"wss://api.sarvam.ai/speech-to-text-realtime/ws?{params}",
                               additional_headers=headers, open_timeout=self.config.provider_timeout_seconds,
                               close_timeout=0.4, max_size=65536, max_queue=8, proxy=None, ssl=self.tls) as socket:
                first = json_object(await asyncio.wait_for(socket.recv(), self.config.provider_timeout_seconds))
                if first.get("event") == "error":
                    raise sarvam_failure(first.get("status_code"), first.get("code"))
                if first.get("event") != "session.begin":
                    raise ProviderFailure(reason="sarvam_protocol")

                async def send():
                    await socket.send('{"event":"speech_start"}')
                    async for frame in frames:
                        await socket.send(frame)
                    await socket.send('{"event":"speech_end"}')
                    await socket.send('{"event":"end"}')

                sender = asyncio.create_task(send())
                events = aiter(socket)
                receiver = None
                try:
                    while True:
                        receiver = asyncio.create_task(anext(events))
                        await asyncio.wait((sender, receiver), return_when=asyncio.FIRST_COMPLETED)
                        if sender.done():
                            sender.result()
                        event = json_object(await asyncio.wait_for(receiver, self.config.provider_timeout_seconds))
                        name = event.get("event")
                        if name in ("transcript.partial", "transcript.final"):
                            if not isinstance(event.get("text"), str) or len(event["text"]) > 4000:
                                raise ValueError("Invalid transcript")
                            detected = event.get("language")
                            confidence = event.get("language_confidence") if detected in self.config.languages else None
                            if type(confidence) not in {float, int} or not 0 <= confidence <= 1:
                                confidence = None
                            if detected not in self.config.languages:
                                detected = language or "te-IN"
                            yield Transcript(event["text"], detected, name == "transcript.final", confidence)
                        elif name == "error" and event.get("is_fatal"):
                            raise sarvam_failure(event.get("status_code"), event.get("code"))
                        elif name == "session.end":
                            await sender
                            duration = event.get("audio_duration_s")
                            if type(duration) in {float, int} and isfinite(duration) and 0 <= duration <= 60:
                                yield ProviderUsage(audio_seconds=duration)
                            return
                finally:
                    tasks = [task for task in (sender, receiver) if task is not None]
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
        except InvalidStatus as error:
            raise sarvam_failure(error.response.status_code) from None
        except ConnectionClosed as error:
            close_code = error.rcvd.code if error.rcvd else None
            reason = {1003: "sarvam_rejected", 4000: "sarvam_settings"}.get(close_code, "sarvam_unavailable")
            raise ProviderFailure(reason=reason) from None
        except (ValueError, StopAsyncIteration):
            raise ProviderFailure(reason="sarvam_protocol") from None
        except (WebSocketException, OSError, TimeoutError):
            raise ProviderFailure(reason="sarvam_unavailable") from None


class Bulbul:
    def __init__(self, config: VoiceSettings, client: httpx2.AsyncClient):
        self.config, self.client = config, client

    async def synthesize(self, text: str, language: Language, audio: AudioFormat, *,
                         voice: str, pace: float) -> AsyncIterator[bytes]:
        payload = {"text": text, "language_code": language, "model": self.config.tts_model, "speaker": voice,
                   "pace": pace, "speech_sample_rate": audio.sample_rate, "output_audio_codec": "linear16",
                   "enable_preprocessing": True}
        if self.config.pronunciation_dictionary:
            payload["dict_id"] = self.config.pronunciation_dictionary
        if self.config.cache_standard_greetings and text in STANDARD_GREETINGS:
            payload["enable_cached_responses"] = True
        headers = {"api-subscription-key": self.config.key_for("tts")}
        try:
            async with self.client.stream("POST", "/text-to-speech/stream", headers=headers, json=payload) as response:
                check_status(response)
                if response.headers.get("content-type", "").split(";")[0] != "audio/pcm":
                    raise ProviderFailure(reason="sarvam_protocol")
                trailing = b""
                async for chunk in response.aiter_bytes():
                    data = trailing + chunk
                    size = len(data) & ~1
                    for offset in range(0, size, 3840):
                        yield data[offset:min(offset + 3840, size)]
                    trailing = data[size:]
                if trailing:
                    raise ProviderFailure(reason="sarvam_protocol")
        except httpx2.TransportError as error:
            raise ProviderFailure(isinstance(error, httpx2.ConnectError), reason="sarvam_unavailable") from None


STANDARD_GREETINGS = set(WORDS["greet"])


class SarvamChat:
    def __init__(self, config: VoiceSettings, client: httpx2.AsyncClient):
        self.config, self.client = config, client

    async def generate(self, messages: Sequence[Message], language: Language) -> AsyncIterator[str | ProviderUsage]:
        payload = {"model": self.config.llm_model, "stream": True, "temperature": 0,
                   "max_tokens": MAX_OUTPUT_TOKENS, "stream_options": {"include_usage": True},
                   "messages": [{"role": item.role, "content": item.text} for item in messages]}
        if self.config.llm_model in {"sarvam-105b", "qwen38-27b"}:
            payload["reasoning_effort"] = "none"
        headers = {"api-subscription-key": self.config.key_for("llm")}
        try:
            async with self.client.stream("POST", "/v2/chat/completions", json=payload, headers=headers) as response:
                check_status(response)
                if self.config.mode == "live" and response.headers.get("content-type", "").split(";")[0] != "text/event-stream":
                    raise ProviderFailure(reason="sarvam_protocol")
                usage_seen = False
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data:
                        continue
                    if data == "[DONE]":
                        return
                    item = json_object(data)
                    if "error" in item:
                        error = item["error"]
                        raise sarvam_failure(code=error.get("code") if isinstance(error, dict) else None)
                    if usage := item.get("usage"):
                        if usage_seen or not isinstance(usage, dict):
                            raise ValueError("Invalid chat usage")
                        data_usage = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
                        if any(type(value) is not int or not 0 <= value <= 1_000_000 for value in data_usage):
                            raise ValueError("Invalid chat token counts")
                        usage_seen = True
                        yield ProviderUsage(input_tokens=data_usage[0], output_tokens=data_usage[1])
                    for choice in item.get("choices", []):
                        delta = choice.get("delta", {})
                        if not isinstance(delta, dict):
                            raise ValueError("Invalid chat delta")
                        if isinstance(content := delta.get("content"), str) and content:
                            yield content
                raise ProviderFailure(reason="sarvam_protocol")
        except httpx2.TransportError as error:
            raise ProviderFailure(isinstance(error, httpx2.ConnectError), reason="sarvam_unavailable") from None
        except (ValueError, TypeError, AttributeError):
            raise ProviderFailure(reason="sarvam_protocol") from None


@dataclass(frozen=True)
class VoiceProviders:
    stt: StreamingRecognition
    tts: ConfigurableSynthesis
    llm: MeteredLanguageModel


def providers_for(config: VoiceSettings, client: httpx2.AsyncClient) -> VoiceProviders:
    simulated = SimulatedSpeech()
    if config.mode == "mock":
        return VoiceProviders(simulated, simulated, simulated)
    llm: MeteredLanguageModel = simulated
    if config.selected_llm == "coforge":
        llm = CoforgeChat(config, client)
    elif config.selected_llm == "sarvam":
        llm = SarvamChat(config, client)
    return VoiceProviders(Saaras(config), Bulbul(config, client), llm)
