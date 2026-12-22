from collections import deque
from math import sqrt
from struct import Struct, unpack

FRAME_MS = 20
PCM_FRAME = {320: Struct("<160h"), 640: Struct("<320h")}


class ActivityDetector:
    """Adaptive energy gate with duration hysteresis, pre-roll and a speech-band check."""

    def __init__(self):
        self.noise = 0.003
        self.hot = 0
        self.quiet = 0
        self.frames = 0
        self.active = False
        self.voiced = False
        self.pre_roll: deque[bytes] = deque(maxlen=8)

    def push(self, frame: bytes, playing: bool) -> tuple[str | None, list[bytes]]:
        decoder = PCM_FRAME.get(len(frame))
        samples = decoder.unpack(frame) if decoder else unpack(f"<{len(frame) // 2}h", frame)
        mean = sum(samples) / len(samples)
        variance = sum(value * value for value in samples) / len(samples) - mean * mean
        rms = sqrt(max(0, variance)) / 32768
        voiced = False
        if rms >= max(0.023 if playing else 0.013, self.noise * 3.5):
            crossings = sum((a >= mean) != (b >= mean) for a, b in zip(samples, samples[1:])) / len(samples)
            voiced = 0.007 <= crossings <= 0.32
        self.voiced = voiced
        if not voiced and not self.active:
            self.noise = 0.97 * self.noise + 0.03 * min(rms, 0.035)
        if not self.active:
            self.pre_roll.append(frame)
            self.hot = self.hot + 1 if voiced else 0
            if self.hot >= (4 if playing else 3):
                self.active, self.frames, self.quiet = True, len(self.pre_roll), 0
                captured = list(self.pre_roll)
                self.pre_roll.clear()
                return "start", captured
            return None, []
        self.frames += 1
        self.quiet = 0 if voiced else self.quiet + 1
        if self.quiet >= 20 or self.frames >= 750:
            self.active, self.hot = False, 0
            return "end", [frame]
        return None, [frame]
