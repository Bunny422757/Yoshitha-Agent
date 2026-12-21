import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from math import pi, sin
from struct import pack
from urllib.parse import urlencode

import httpx2
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from app.providers import (AudioFormat, ConfigurableSynthesis, Language, Message, MeteredLanguageModel,
                           ProviderUsage, StreamingRecognition, Transcript)
from app.voice.coforge import CoforgeChat
from app.voice.config import VoiceSettings
from app.voice.dialogue import BUDGET, LOCATION, PLAN_ACTIONS, WORDS
from app.voice.errors import ProviderFailure

MAX_OUTPUT_TOKENS = 24
TERM_HINTS = ["Yoshitha Infra", "యోషిత ఇన్‌ఫ్రా", "Hyderabad", "Vijayawada", "Sangareddy",
              "Vikarabad", "square yards", "site visit", "registration", "layout", "lakh"]


def check_status(response):
    if not response.is_success:
        raise ProviderFailure(response.status_code in {408, 429} or response.status_code >= 500)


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

    async def recognize(self, frames: AsyncIterator[bytes], audio: AudioFormat,
                        language: Language | None = None) -> AsyncIterator[Transcript | ProviderUsage]:
        params = urlencode({"model": self.config.stt_model, "language_code": "auto",
                            "encoding": "linear16", "sample_rate": audio.sample_rate, "mode": "codemix",
                            "stream_type": "fast", "endpointing": "manual",
                            "keyterms": json.dumps(TERM_HINTS, ensure_ascii=False)})
        headers = {"api-subscription-key": self.config.stt_key.get_secret_value()}
        try:
            async with connect(f"wss://api.sarvam.ai/speech-to-text-realtime/ws?{params}",
                               additional_headers=headers, open_timeout=self.config.provider_timeout_seconds,
                               close_timeout=0.4, max_size=65536, max_queue=8, proxy=None) as socket:
                first = json.loads(await asyncio.wait_for(socket.recv(), self.config.provider_timeout_seconds))
                if first.get("event") != "session.begin":
                    raise ProviderFailure()

                async def send():
                    try:
                        await socket.send('{"event":"speech_start"}')
                        async for frame in frames:
                            await socket.send(frame)
                        await socket.send('{"event":"speech_end"}')
                        await socket.send('{"event":"end"}')
                    except Exception:
                        await socket.close()
                        raise

                sender = asyncio.create_task(send())
                try:
                    async for raw in socket:
                        event = json.loads(raw)
                        name = event.get("event")
                        if name in {"transcript.partial", "transcript.final"} and isinstance(event.get("text"), str):
                            detected = event.get("language")
                            if detected not in self.config.languages:
                                detected = language or "te-IN"
                                confidence = None
                            else:
                                confidence = event.get("language_confidence")
                            yield Transcript(event["text"], detected, name == "transcript.final",
                                             confidence if isinstance(confidence, (int, float)) else None)
                        elif name == "error" and event.get("is_fatal"):
                            raise ProviderFailure()
                        elif name == "session.end":
                            await sender
                            yield ProviderUsage(audio_seconds=float(event.get("audio_duration_s", 0)))
                            return
                    if sender.done():
                        await sender
                    raise ProviderFailure()
                finally:
                    sender.cancel()
                    await asyncio.gather(sender, return_exceptions=True)
        except (WebSocketException, OSError, ValueError, TimeoutError) as error:
            raise ProviderFailure() from error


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
        headers = {"api-subscription-key": self.config.tts_key.get_secret_value()}
        try:
            async with self.client.stream("POST", "/text-to-speech/stream", headers=headers, json=payload) as response:
                check_status(response)
                if response.headers.get("content-type", "").split(";")[0] != "audio/pcm":
                    raise ProviderFailure()
                trailing = b""
                async for chunk in response.aiter_bytes():
                    data = trailing + chunk
                    size = len(data) & ~1
                    for offset in range(0, size, 3840):
                        yield data[offset:min(offset + 3840, size)]
                    trailing = data[size:]
                if trailing:
                    raise ProviderFailure()
        except (httpx2.TransportError, ValueError) as error:
            raise ProviderFailure(isinstance(error, httpx2.ConnectError)) from error


STANDARD_GREETINGS = set(WORDS["greet"])


class SarvamChat:
    def __init__(self, config: VoiceSettings, client: httpx2.AsyncClient):
        self.config, self.client = config, client

    async def generate(self, messages: Sequence[Message], language: Language) -> AsyncIterator[str | ProviderUsage]:
        payload = {"model": self.config.llm_model, "stream": True, "temperature": 0,
                   "max_tokens": MAX_OUTPUT_TOKENS, "stream_options": {"include_usage": True},
                   "messages": [{"role": item.role, "content": item.text} for item in messages]}
        headers = {"api-subscription-key": self.config.llm_key.get_secret_value()}
        try:
            async with self.client.stream("POST", "/v2/chat/completions", json=payload, headers=headers) as response:
                check_status(response)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        return
                    item = json.loads(data)
                    if "error" in item:
                        raise ProviderFailure()
                    if usage := item.get("usage"):
                        yield ProviderUsage(input_tokens=int(usage["prompt_tokens"]),
                                            output_tokens=int(usage["completion_tokens"]))
                    for choice in item.get("choices", []):
                        if content := choice.get("delta", {}).get("content"):
                            yield content
                raise ProviderFailure()
        except (httpx2.TransportError, ValueError, KeyError) as error:
            raise ProviderFailure(isinstance(error, httpx2.ConnectError)) from error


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
