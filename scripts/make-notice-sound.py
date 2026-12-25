"""Makes the ring of a new job in the rider app (docs/adr/0037-phone-notices.md).

    python scripts/make-notice-sound.py          (needs numpy: pip install numpy)

Four times a quick rising run of bell notes, 6 seconds in all: long enough to notice on a bike, over well before the
offer is (45 seconds). It is written note by note here, so nobody else's recording is in the app. A phone keeps the
sound a channel was first made with: after a change, rename the channel too (`jobs_v1`, on the server and in the app).
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

RATE = 22050
OUT = Path(__file__).resolve().parent.parent / "mobile/rider/android/app/src/main/res/raw/new_job.wav"

A5, CIS6, E6, A6 = 880.0, 1108.73, 1318.51, 1760.0
#: One call: (seconds from its start, note, loudness). Small phone speakers are loudest between 1 and 3 kHz.
CALL = [(0.00, A5, 0.8), (0.12, CIS6, 0.85), (0.24, E6, 0.9), (0.36, A6, 1.0), (0.62, E6, 0.85), (0.74, A6, 1.0)]
CALLS, EVERY, LASTS = 4, 1.5, 6.0


def bell(pitch: float, seconds: float = 0.75) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    partials = [(1.0, 1.0, 5.5), (2.0, 0.45, 8.0), (3.0, 0.22, 11.0), (4.2, 0.10, 16.0)]
    tone = sum(level * np.exp(-fade * t) * np.sin(2 * np.pi * pitch * n * t) for n, level, fade in partials)
    return tone * np.minimum(1, t / 0.004)  # no click at the start


def main() -> None:
    sound = np.zeros(int(LASTS * RATE))
    for call in range(CALLS):
        for at, pitch, level in CALL:
            start = int((call * EVERY + at) * RATE)
            note = bell(pitch)[: len(sound) - start] * level
            sound[start : start + len(note)] += note
    fade = int(0.05 * RATE)
    sound[-fade:] *= np.linspace(1, 0, fade)
    sound = np.tanh(1.6 * sound / np.abs(sound).max())  # a little fuller, still clean
    samples = (sound / np.abs(sound).max() * 0.94 * 32767).astype("<i2")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(samples.tobytes())
    print(f"{OUT.name}: {len(samples) / RATE:.1f} s, {OUT.stat().st_size / 1024:.0f} KB")


if __name__ == "__main__":
    main()
