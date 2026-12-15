"""Voice activity detection: Silero VAD (the copy that ships with openWakeWord).

Tells speech from background by how it sounds, not how loud it is, so a quiet
voice over a humming PC or a noisy mic input still counts as speech.
"""

from __future__ import annotations

import os

import numpy as np
from openwakeword.vad import VAD

from .wake import WAKE_DIR

THRESHOLD = float(os.environ.get("VA_VAD_THRESHOLD", "0.3"))  # lower = more sensitive


class SpeechDetector:
    def __init__(self, threshold: float = THRESHOLD) -> None:
        self.threshold = threshold
        self._vad = VAD(model_path=str(WAKE_DIR / "silero_vad.onnx"))
        self.last_prob = 0.0

    def is_speech(self, frame: np.ndarray) -> bool:
        """frame: 80 ms of int16 audio at 16 kHz."""
        self.last_prob = float(self._vad.predict(frame, frame_size=640))
        return self.last_prob >= self.threshold

    def reset(self) -> None:
        self._vad.reset_states()
