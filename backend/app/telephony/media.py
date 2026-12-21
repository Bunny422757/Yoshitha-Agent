from base64 import b64decode, b64encode
from binascii import Error as Base64Error
import json
from time import perf_counter

import numpy as np

from app.voice.engine import SessionExit

ENCODING = "audio/x-mulaw"
RATE = 8000


def decode_sample(encoded):
    value = ~encoded & 255
    magnitude = (((value & 15) << 3) + 132) << ((value >> 4) & 7)
    return 132 - magnitude if value & 128 else magnitude - 132


MU_TABLE = np.array([decode_sample(index) for index in range(256)], dtype="<i2")


def encode_sample(value):
    sign = 128 if value < 0 else 0
    sample = min(abs(value), 32635) + 132
    exponent = min(7, sample.bit_length() - 8)
    return ~(sign | exponent << 4 | (sample >> (exponent + 3) & 15)) & 255


MU_ENCODER = np.fromiter((encode_sample(sample) for sample in range(-32768, 32768)), dtype="uint8", count=65536)


def from_mulaw(chunk, rate):
    samples = MU_TABLE[np.frombuffer(chunk, dtype="uint8")]
    if rate == RATE:
        return samples.tobytes()
    result = np.empty(samples.size * 2, dtype="<i2")
    result[::2] = samples
    result[1:-1:2] = (samples[:-1].astype("int32") + samples[1:]) // 2
    result[-1] = samples[-1]
    return result.tobytes()


class PhoneCodec:
    def __init__(self, source_rate):
        self.factor = source_rate // RATE
        if self.factor * RATE != source_rate:
            raise ValueError("Telephone synthesis rate must be an integer multiple of 8 kHz")
        self.reset()

    def reset(self):
        self.tail = np.empty(0, dtype="int32")

    def downsample(self, pcm):
        if len(pcm) % 2:
            raise SessionExit("Invalid synthesis frame", 1011)
        data = np.concatenate((self.tail, np.frombuffer(pcm, dtype="<i2").astype("int32")))
        count = data.size // self.factor * self.factor
        self.tail = data[count:]
        output = data[:count].reshape((-1, self.factor)).sum(axis=1) // self.factor
        return MU_ENCODER[output + 32768].tobytes()


def unpack_message(message):
    if message["type"] == "websocket.disconnect":
        return {"event": "stop"}
    data = message.get("text", "")
    if not data or len(data) > 4096:
        raise SessionExit("Invalid telephone message size", 1009)
    try:
        result = json.loads(data)
    except (ValueError, RecursionError):
        raise SessionExit("Invalid telephone message", 1003) from None
    if not isinstance(result, dict):
        raise SessionExit("Invalid telephone message", 1003)
    return result


def stream_start(data, reference):
    payload = data.get("start")
    if data.get("event") != "start" or not isinstance(payload, dict) or payload.get("callId") != reference:
        raise SessionExit("Telephone call identifier mismatch", 1008)
    identifier, media = payload.get("streamId"), payload.get("mediaFormat")
    if (not isinstance(identifier, str) or not 1 <= len(identifier) <= 96 or
            media != {"encoding": ENCODING, "sampleRate": RATE} or payload.get("tracks") != ["inbound"]):
        raise SessionExit("Expected an inbound 8 kHz G.711 stream", 1003)
    return identifier


class TelephoneTransport:
    """Translate provider frames and playback acknowledgments into VoiceSession messages."""

    def __init__(self, websocket, stream, input_rate, output_rate, *, is_simulated, observe=None):
        self.ws, self.stream, self.input_rate = websocket, stream, input_rate
        self.is_simulated, self.observe = is_simulated, observe
        self.codec = PhoneCodec(output_rate)
        self.last_sequence = -1
        self.epoch = 0
        self.playback = None
        self.buffer = bytearray()
        self.audio_written_at = None
        self.speech_at = None
        self.loud_at = None
        self.response_ms, self.interruption_ms, self.decode_ms = [], [], []

    async def receive(self):
        while len(self.buffer) < 160:
            raw = await self.ws.receive()
            if raw["type"] == "websocket.disconnect":
                return raw
            data = unpack_message(raw)
            kind = data.get("event")
            if kind == "media":
                self.accept_media(data)
            elif kind == "playedStream" and data.get("streamId") == self.stream and data.get("name") == self.playback and self.playback:
                self.playback = None
                return self.control("played", generation=self.epoch)
            elif kind == "stop" and data.get("streamId", self.stream) == self.stream:
                return self.control("end")
            elif kind == "control" and self.is_simulated and isinstance(data.get("control"), dict):
                if data["control"].get("type") not in {"mock_turn", "ping", "end"}:
                    raise SessionExit("Unsupported mock control", 1003)
                return {"type": "websocket.receive", "text": json.dumps(data["control"])}
            elif kind not in {"dtmf", "clearedAudio", "playedStream"}:
                raise SessionExit("Unsupported telephone event", 1003)
        return self.pop_frame()

    def accept_media(self, data):
        if data.get("streamId") != self.stream:
            raise SessionExit("Telephone stream identifier mismatch", 1008)
        media, sequence = data.get("media"), data.get("sequenceNumber")
        if not isinstance(media, dict) or media.get("track") != "inbound":
            raise SessionExit("Invalid telephone media track", 1003)
        number = str(sequence)
        if not number.isascii() or not number.isdigit() or len(number) > 12:
            raise SessionExit("Invalid telephone sequence", 1003)
        if int(sequence) <= self.last_sequence:
            return
        encoded = media.get("payload")
        if not isinstance(encoded, str) or not 0 < len(encoded) <= 860:
            raise SessionExit("Invalid telephone payload", 1003)
        try:
            frame = b64decode(encoded, validate=True)
        except (Base64Error, ValueError):
            raise SessionExit("Invalid telephone encoding", 1003) from None
        if not 0 < len(frame) <= 640 or len(self.buffer) + len(frame) > 800:
            raise SessionExit("Invalid telephone frame length", 1003)
        self.last_sequence = int(sequence)
        self.buffer.extend(frame)

    def pop_frame(self):
        frame = bytes(self.buffer[:160])
        del self.buffer[:160]
        measured = perf_counter()
        pcm = from_mulaw(frame, self.input_rate)
        if np.max(np.abs(np.frombuffer(pcm, dtype="<i2").astype("int32"))) >= 900:
            if self.loud_at is None:
                self.loud_at = measured
        else:
            self.loud_at = None
        if len(self.decode_ms) < 1000:
            self.decode_ms.append((perf_counter() - measured) * 1000)
        return {"type": "websocket.receive", "bytes": pcm}

    def control(self, kind, **extra):
        return {"type": "websocket.receive", "text": json.dumps({"type": kind, **extra})}

    async def send_json(self, data):
        event, epoch = data["type"], data.get("generation", self.epoch)
        if event in {"interrupt", "clear"}:
            self.epoch = epoch
            self.playback = None
            self.codec.reset()
            await self.ws.send_json({"event": "clearAudio", "streamId": self.stream})
            if self.loud_at is not None and event == "interrupt":
                self.interruption_ms.append((perf_counter() - self.loud_at) * 1000)
        if event == "speech_end":
            self.speech_at = perf_counter()
            self.audio_written_at = None
        if event == "reply_end":
            self.epoch = epoch
            self.playback = f"turn-{epoch}"
            await self.ws.send_json({"event": "checkpoint", "streamId": self.stream, "name": self.playback})
        elif self.is_simulated:
            await self.ws.send_json({"event": "voice", "data": data})
        if self.observe:
            await self.observe(data)

    async def send_bytes(self, frame):
        epoch, pcm = int.from_bytes(frame[:4], "little"), frame[4:]
        if epoch < self.epoch:
            return
        self.epoch = epoch
        if payload := self.codec.downsample(pcm):
            await self.ws.send_json({"event": "playAudio", "media": {"contentType": ENCODING, "sampleRate": RATE,
                                                                    "payload": b64encode(payload).decode("ascii")}})
            if self.speech_at is not None and self.audio_written_at is None:
                self.audio_written_at = perf_counter()
                self.response_ms.append((self.audio_written_at - self.speech_at) * 1000)
