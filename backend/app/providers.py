from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol
from uuid import UUID

Language = Literal["te-IN", "hi-IN", "en-IN"]


@dataclass(frozen=True)
class AudioFormat:
    encoding: Literal["pcm_s16le", "mulaw"]
    sample_rate: int


@dataclass(frozen=True)
class Transcript:
    text: str
    language: Language
    final: bool
    confidence: float | None = None


@dataclass(frozen=True)
class Message:
    role: Literal["system", "user", "assistant"]
    text: str


@dataclass(frozen=True)
class ProviderUsage:
    audio_seconds: float = 0
    input_tokens: int = 0
    output_tokens: int = 0


class StreamingRecognition(Protocol):
    def recognize(self, frames: AsyncIterator[bytes], audio: AudioFormat,
                  language: Language | None = None) -> AsyncIterator[Transcript | ProviderUsage]: ...


class ConfigurableSynthesis(Protocol):
    def synthesize(self, text: str, language: Language, audio: AudioFormat, *,
                   voice: str, pace: float) -> AsyncIterator[bytes]: ...


class MeteredLanguageModel(Protocol):
    def generate(self, messages: Sequence[Message], language: Language) -> AsyncIterator[str | ProviderUsage]: ...


class SpeechRecognition(Protocol):
    def recognize(self, frames: AsyncIterator[bytes], audio: AudioFormat,
                  language: Language | None = None) -> AsyncIterator[Transcript]: ...


class SpeechSynthesis(Protocol):
    def synthesize(self, text: str, language: Language, audio: AudioFormat) -> AsyncIterator[bytes]: ...


class LanguageModel(Protocol):
    def generate(self, messages: Sequence[Message], language: Language) -> AsyncIterator[str]: ...


@dataclass(frozen=True)
class CallReceipt:
    reference: str
    simulated: bool


class Telephony(Protocol):
    async def request_call(self, destination: str, job_id: UUID) -> CallReceipt: ...
    async def end_call(self, reference: str) -> None: ...


MOCK_TEXT = {
    "te-IN": "నమస్కారం. ఇది పరీక్ష కోసం రూపొందించిన సందేశం.",
    "hi-IN": "नमस्ते। यह परीक्षण के लिए बनाया गया संदेश है।",
    "en-IN": "Hello. This is a test message.",
}


class MockSpeechRecognition:
    async def recognize(self, frames: AsyncIterator[bytes], audio: AudioFormat,
                        language: Language | None = None) -> AsyncIterator[Transcript]:
        selected = language or "te-IN"
        async for frame in frames:
            if frame:
                yield Transcript(MOCK_TEXT[selected], selected, False)
                break
        else:
            return
        async for _ in frames:
            pass
        yield Transcript(MOCK_TEXT[selected], selected, True)


class MockSpeechSynthesis:
    async def synthesize(self, text: str, language: Language, audio: AudioFormat) -> AsyncIterator[bytes]:
        if audio.sample_rate not in {8000, 16000, 24000}:
            raise ValueError("Unsupported mock audio rate")
        if text:
            sample = b"\xff" if audio.encoding == "mulaw" else b"\x00\x00"
            yield sample * (audio.sample_rate // 10)


@dataclass(frozen=True)
class MockLanguageModel:
    model: str

    async def generate(self, messages: Sequence[Message], language: Language) -> AsyncIterator[str]:
        yield MOCK_TEXT[language]


class MockTelephony:
    async def request_call(self, destination: str, job_id: UUID) -> CallReceipt:
        return CallReceipt(reference=f"mock-{job_id}", simulated=True)

    async def end_call(self, reference: str) -> None:
        if not reference.startswith("mock-"):
            raise ValueError("Invalid simulated reference")


@dataclass(frozen=True)
class Providers:
    stt: SpeechRecognition
    tts: SpeechSynthesis
    llm: LanguageModel
    telephony: Telephony


def mock_providers(model: str) -> Providers:
    return Providers(MockSpeechRecognition(), MockSpeechSynthesis(), MockLanguageModel(model), MockTelephony())
