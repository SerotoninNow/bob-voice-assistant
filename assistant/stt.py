"""Speech to text: faster-whisper on the CPU."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"
DEFAULT_MODEL = "small.en"  # "base.en" is faster and a bit less accurate


class Transcriber:
    def __init__(self, model: str | None = None) -> None:
        self.model_name = model or os.environ.get("VA_STT_MODEL", DEFAULT_MODEL)
        self._model = WhisperModel(
            self.model_name, device="cpu", compute_type="int8",
            download_root=str(MODELS_DIR),
        )

    def transcribe(self, audio: np.ndarray) -> str:
        """Audio: float32 mono at 16 kHz. Returns the text, or '' if nothing was said."""
        if audio.size < 16000 * 0.3:  # under 0.3 s: nothing useful
            return ""
        segments, _ = self._model.transcribe(
            audio,
            language="en",
            beam_size=1,          # faster; plenty for short commands
            vad_filter=True,      # drop silence, which also stops "Thank you." hallucinations
            condition_on_previous_text=False,
        )
        return " ".join(s.text.strip() for s in segments).strip()
