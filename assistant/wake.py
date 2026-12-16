"""Wake word: openWakeWord with its ONNX backend (no tflite on Python 3.12)."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from openwakeword.model import Model

ROOT = Path(__file__).resolve().parent.parent
WAKE_DIR = ROOT / "models" / "wakeword"  # downloaded: feature models, VAD, stock wake words
CUSTOM_DIR = ROOT / "wakewords"  # our own trained models, kept in git
DEFAULT_WAKEWORD = "hey_bobert"  # trained 2026-12-16; stock alternative: hey_jarvis_v0.1
FRAME = 1280  # 80 ms at 16 kHz, what openWakeWord expects


def model_path(name: str) -> Path:
    """A trained model in wakewords/ wins over a downloaded one of the same name."""
    custom = CUSTOM_DIR / f"{name}.onnx"
    return custom if custom.exists() else WAKE_DIR / f"{name}.onnx"


class WakeWord:
    def __init__(self, name: str | None = None, threshold: float | None = None) -> None:
        self.name = name or os.environ.get("VA_WAKEWORD", DEFAULT_WAKEWORD)
        self.threshold = threshold or float(os.environ.get("VA_WAKE_THRESHOLD", "0.5"))
        self._model = Model(
            wakeword_models=[str(model_path(self.name))],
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
