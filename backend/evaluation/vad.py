"""Measure CPU time per synthetic PCM frame and compare detector decisions."""

import argparse
import json
import random
import runpy
from math import pi, sin
from pathlib import Path
from statistics import median
from struct import pack
from time import process_time_ns

from app.voice.audio import ActivityDetector


def cases(rate):
    count = rate // 50
    rng = random.Random(20)
    frames = [(bytes(count * 2), False)] * 30
    for quiet, playing in ((False, False), (True, True), (False, True)):
        for amplitude in (990, 1500, 3750, 8000):
            for index in range(25):
                samples = [round(amplitude * sin(2 * pi * (180 + index) * sample / rate) +
                                 rng.randint(-180, 180) + 35) for sample in range(count)]
                frames.append((pack(f"<{count}h", *samples), playing))
            for _ in range(23):
                samples = [rng.randint(-500, 500) if quiet else 0 for _ in range(count)]
                frames.append((pack(f"<{count}h", *samples), playing))
    return frames


def trace(detector_type, frames):
    detector = detector_type()
    return [(detector.push(frame, playing), detector.voiced) for frame, playing in frames]


def timed(detector_type, frames):
    samples = []
    for _ in range(7):
        detector = detector_type()
        clock = process_time_ns()
        for frame, playing in frames:
            detector.push(frame, playing)
        samples.append((process_time_ns() - clock) / len(frames) / 1000)
    return round(median(samples), 2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, help="Trusted pre-change audio.py from this repository")
    options = parser.parse_args()
    reference = runpy.run_path(str(options.baseline))["ActivityDetector"] if options.baseline else None
    for rate in (8000, 16000):
        frames = cases(rate)
        result = {"input_hz": rate, "frames": len(frames), "current_cpu_microseconds_per_frame": timed(ActivityDetector, frames)}
        if reference:
            result["decisions_match"] = trace(reference, frames) == trace(ActivityDetector, frames)
            result["baseline_cpu_microseconds_per_frame"] = timed(reference, frames)
            if not result["decisions_match"]:
                raise SystemExit(f"VAD decisions changed for the {rate} Hz fixture")
        print(json.dumps(result))


if __name__ == "__main__":
    main()
