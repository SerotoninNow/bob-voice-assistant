"""Text to speech: Kokoro (default) or Piper, with an optional robotic filter,
played through PipeWire/ALSA with aplay.

Sentences are queued and spoken in order on a background thread, so synthesis
and playback overlap with Claude still streaming the rest of the reply.

Settings (environment):
  VA_TTS    kokoro (default) or piper
  VA_VOICE  Kokoro: a voice name, a blend "a:0.6+b:0.4", optional "@speed"
            (default am_fenrir:0.6+am_onyx:0.4@1.38). Piper: a voice file name
            in voices/ (default en_US-lessac-medium).
  VA_ROBOT  robotic filter strength, 0 to 1 (default 0.45; 0 = off)
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

from .effects import robot

VOICES_DIR = Path(__file__).resolve().parent.parent / "voices"
KOKORO_DIR = VOICES_DIR / "kokoro"
KOKORO_MODEL = "kokoro-v1.0.onnx"
KOKORO_VOICES = "voices-v1.0.bin"

DEFAULT_ENGINE = "kokoro"
DEFAULT_KOKORO_VOICE = "am_fenrir:0.6+am_onyx:0.4@1.38"
DEFAULT_PIPER_VOICE = "en_US-lessac-medium"
DEFAULT_VOICE = DEFAULT_PIPER_VOICE  # the Piper voice setup_models fetches
DEFAULT_ROBOT = 0.45

_END = object()  # marks the end of one reply


def kokoro_voice(kokoro, spec: str):
    """Parse "a:0.6+b:0.4@0.92" into (voice style, speed, lang) for Kokoro.create."""
    names, _, speed = spec.partition("@")
    parts = [p.partition(":") for p in names.split("+")]
    if len(parts) == 1:
        style = parts[0][0]
    else:
        style = sum(kokoro.get_voice_style(n) * float(w) for n, _, w in parts)
    lang = "en-gb" if names.startswith("b") else "en-us"
    return style, float(speed or 1.0), lang


class _Kokoro:
    def __init__(self, spec: str) -> None:
        from kokoro_onnx import Kokoro
        self._k = Kokoro(str(KOKORO_DIR / KOKORO_MODEL), str(KOKORO_DIR / KOKORO_VOICES))
        self.style, self.speed, self.lang = kokoro_voice(self._k, spec)
        self.sample_rate = 24000
        self.synthesize("Ready.")  # the first call is slow; do it at startup

    def synthesize(self, text: str) -> np.ndarray:
        audio, self.sample_rate = self._k.create(
            text, voice=self.style, speed=self.speed, lang=self.lang)
        return audio.astype(np.float32)


class _Piper:
    def __init__(self, name: str) -> None:
        from piper_tts import PiperVoice
        self._v = PiperVoice.load(VOICES_DIR / f"{name}.onnx")
        self.sample_rate = self._v.config.sample_rate

    def synthesize(self, text: str) -> np.ndarray:
        chunks = [c.audio_float_array for c in self._v.synthesize(text)]
        return np.concatenate(chunks).astype(np.float32) if chunks else np.zeros(0, np.float32)


class Speaker:
    def __init__(self, voice: str | None = None, engine: str | None = None,
                 robot_amount: float | None = None) -> None:
        self.engine_name = (engine or os.environ.get("VA_TTS", DEFAULT_ENGINE)).lower()
        if self.engine_name == "kokoro":
            self.voice_name = voice or os.environ.get("VA_VOICE", DEFAULT_KOKORO_VOICE)
            self.engine = _Kokoro(self.voice_name)
        elif self.engine_name == "piper":
            self.voice_name = voice or os.environ.get("VA_VOICE", DEFAULT_PIPER_VOICE)
            self.engine = _Piper(self.voice_name)
        else:
            raise SystemExit(f"Unknown VA_TTS {self.engine_name!r}; use kokoro or piper")
        self.robot = (robot_amount if robot_amount is not None
                      else float(os.environ.get("VA_ROBOT", DEFAULT_ROBOT)))
        self.sample_rate = self.engine.sample_rate
        self._q: queue.Queue = queue.Queue()
        self._idle = threading.Event()
        self._idle.set()
        self.first_audio_at: float | None = None  # when the current reply's first audio started
        threading.Thread(target=self._run, daemon=True).start()

    def render(self, sentence: str) -> np.ndarray:
        """Synthesize one sentence with the filter applied (float32 mono)."""
        return robot(self.engine.synthesize(sentence), self.sample_rate, self.robot)

    def prepare(self, text: str) -> bytes:
        """Synthesize ahead of time, for a phrase played often (see play)."""
        return self._pcm(self.render(text))

    def play(self, pcm: bytes) -> None:
        """Play prepared audio now. Blocks until played."""
        self._open_player().communicate(pcm)

    @staticmethod
    def _pcm(audio: np.ndarray) -> bytes:
        return (np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes()

    def say(self, sentence: str) -> None:
        if self._idle.is_set():
            self.first_audio_at = None
        self._idle.clear()
        self._q.put(sentence)

    def end_reply(self) -> None:
        """Call after the last sentence of a reply; playback then closes."""
        self._q.put(_END)

    def wait(self) -> None:
        """Block until everything queued has finished playing."""
        self._idle.wait()

    def beep(self, freq: float = 880.0, seconds: float = 0.12) -> None:
        """Short tone to say "I'm listening". Blocks until played."""
        t = np.arange(int(self.sample_rate * seconds)) / self.sample_rate
        fade = np.minimum(1, np.minimum(t, seconds - t) / 0.01)
        tone = (0.3 * np.sin(2 * np.pi * freq * t) * fade * 32767).astype(np.int16)
        p = self._open_player()
        p.communicate(tone.tobytes())

    def _open_player(self) -> subprocess.Popen:
        return subprocess.Popen(
            ["aplay", "-q", "-t", "raw", "-f", "S16_LE",
             "-r", str(self.sample_rate), "-c", "1", "-"],
            stdin=subprocess.PIPE,
        )

    def _run(self) -> None:
        player: subprocess.Popen | None = None
        while True:
            item = self._q.get()
            if item is _END:
                if player:
                    player.stdin.close()
                    player.wait()  # returns when the audio has actually played
                    player = None
                if self._q.empty():
                    self._idle.set()
                continue
            pcm = self._pcm(self.render(item))
            if player is None:
                player = self._open_player()
                if self.first_audio_at is None:
                    self.first_audio_at = time.monotonic()
            try:
                player.stdin.write(pcm)
                player.stdin.flush()
            except BrokenPipeError:
                player = None
