"""Text to speech: Piper, played through PipeWire/ALSA with aplay.

Sentences are queued and spoken in order on a background thread, so synthesis
and playback overlap with Claude still streaming the rest of the reply.
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
from pathlib import Path

import numpy as np
from piper_tts import PiperVoice

VOICES_DIR = Path(__file__).resolve().parent.parent / "voices"
DEFAULT_VOICE = "en_US-lessac-medium"

_END = object()  # marks the end of one reply


class Speaker:
    def __init__(self, voice: str | None = None) -> None:
        name = voice or os.environ.get("VA_VOICE", DEFAULT_VOICE)
        self.voice = PiperVoice.load(VOICES_DIR / f"{name}.onnx")
        self.sample_rate = self.voice.config.sample_rate
        self._q: queue.Queue = queue.Queue()
        self._idle = threading.Event()
        self._idle.set()
        threading.Thread(target=self._run, daemon=True).start()

    def say(self, sentence: str) -> None:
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
            if player is None:
                player = self._open_player()
            for chunk in self.voice.synthesize(item):
                try:
                    player.stdin.write(chunk.audio_int16_bytes)
                    player.stdin.flush()
                except BrokenPipeError:
                    player = None
                    break
