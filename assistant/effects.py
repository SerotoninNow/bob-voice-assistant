"""Voice effects applied to synthesized speech before it plays.

robot(): a light robotic filter, made of three small effects mixed with the dry voice:
- ring modulation: multiplies the voice by a low sine wave, the classic "robot" sound
- a short comb delay: a metallic, slightly boxed-in resonance
- a mild bitcrush: fewer bits and a lower effective sample rate, a touch of digital grit
`amount` 0 = off, 1 = full effect. Around 0.3 to 0.5 keeps the voice clear.
"""

from __future__ import annotations

import os

import numpy as np

DEFAULT_AMOUNT = float(os.environ.get("VA_ROBOT", "0"))


def robot(audio: np.ndarray, sr: int, amount: float = DEFAULT_AMOUNT,
          ring_hz: float = 55.0) -> np.ndarray:
    """audio: float32 mono in [-1, 1]. Returns the processed audio, same length."""
    if amount <= 0 or audio.size == 0:
        return audio
    x = audio.astype(np.float32)
    t = np.arange(x.size, dtype=np.float32) / sr

    ring = x * np.sin(2 * np.pi * ring_hz * t)

    d = max(1, int(sr * 0.006))  # 6 ms comb
    comb = x.copy()
    comb[d:] += 0.6 * x[:-d]
    comb *= 0.7

    step = 2  # halve the effective sample rate (sample-and-hold)
    crush = np.repeat(x[::step], step)[: x.size]
    levels = 2 ** 9  # about 10-bit
    crush = np.round(crush * levels) / levels

    wet = 0.45 * ring + 0.35 * comb + 0.20 * crush
    out = (1 - amount) * x + amount * wet
    peak = float(np.max(np.abs(out))) or 1.0
    if peak > 0.98:
        out *= 0.98 / peak
    return out.astype(np.float32)
