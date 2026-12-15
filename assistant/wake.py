"""Wake word: openWakeWord with its ONNX backend (no tflite on Python 3.12)."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from openwakeword.model import Model

WAKE_DIR = Path(__file__).resolve().parent.parent / "models" / "wakeword"
DEFAULT_WAKEWORD = "hey_jarvis_v0.1"  # stock model; a custom phrase needs its own trained model
FRAME = 1280  # 80 ms at 16 kHz, what openWakeWord expects


class WakeWord:
    def __init__(self, name: str | None = None, threshold: float | None = None) -> None:
        self.name = name or os.environ.get("VA_WAKEWORD", DEFAULT_WAKEWORD)
        self.threshold = threshold or float(os.environ.get("VA_WAKE_THRESHOLD", "0.5"))
        self._model = Model(
            wakeword_models=[str(WAKE_DIR / f"{self.name}.onnx")],
            inference_framework="onnx",
            melspec_model_path=str(WAKE_DIR / "melspectrogram.onnx"),
            embedding_model_path=str(WAKE_DIR / "embedding_model.onnx"),
        )
        self.last_score = 0.0

    def heard(self, frame: np.ndarray) -> bool:
        """Feed one 80 ms int16 frame; True if the wake word was just spoken."""
        scores = self._model.predict(frame)
        self.last_score = max(scores.values())
        return self.last_score >= self.threshold

    def reset(self) -> None:
        """Clear buffered audio, e.g. after the assistant has spoken."""
        self._model.reset()
