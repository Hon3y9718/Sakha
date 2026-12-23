"""Writes the generated voice fixtures (everything except phrase.wav) into this folder."""

import math
import random
import struct
import wave
from pathlib import Path

RATE = 16000
FRAME_SAMPLES = RATE * 20 // 1000


def write(path: Path, samples: list[int]) -> None:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def main() -> None:
    here = Path(__file__).parent
    write(here / "silence.wav", [0] * RATE)
    burst = [round(8000 * math.sin(2 * math.pi * 440 * i / RATE)) for i in range(RATE // 2)]
    write(here / "tone.wav", burst)
    rng = random.Random(1234)
    write(here / "noise.wav", [rng.randint(-1500, 1500) for _ in range(RATE)])
    # Frame n holds the value n in every sample, so a test can tell which frames got through.
    write(here / "markers.wav", [n for n in range(1, 101) for _ in range(FRAME_SAMPLES)])


if __name__ == "__main__":
    main()
