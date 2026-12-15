"""Microphone: record 16 kHz mono audio from the default PipeWire/ALSA source with arecord."""

from __future__ import annotations

import os
import queue
import subprocess
import threading

import numpy as np

SAMPLE_RATE = 16000  # what Whisper expects
MAX_SECONDS = 30     # safety stop if push-to-talk is left on
GAIN = float(os.environ.get("VA_MIC_GAIN", "1.0"))  # software boost for a quiet mic


def boost(samples: np.ndarray) -> np.ndarray:
    """Apply VA_MIC_GAIN to int16 samples, clipping instead of wrapping."""
    if GAIN == 1.0:
        return samples
    return np.clip(samples.astype(np.float32) * GAIN, -32768, 32767).astype(np.int16)


class Recorder:
    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._buf = bytearray()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._buf = bytearray()
        self._proc = subprocess.Popen(
            ["arecord", "-q", "-t", "raw", "-f", "S16_LE",
             "-r", str(SAMPLE_RATE), "-c", "1", "-d", str(MAX_SECONDS)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # it reports "Interrupted system call" when stopped
        )
        self._thread = threading.Thread(target=self._read, daemon=True)
        self._thread.start()

    def _read(self) -> None:
        assert self._proc and self._proc.stdout
        while chunk := self._proc.stdout.read(3200):  # 0.1 s
            self._buf.extend(chunk)

    def stop(self) -> np.ndarray:
        """Stop recording; return the audio as float32 samples in [-1, 1]."""
        if self._proc:
            self._proc.terminate()
            self._proc.wait()
        if self._thread:
            self._thread.join(timeout=2)
        self._proc = self._thread = None
        n = len(self._buf) // 2 * 2
        return boost(np.frombuffer(bytes(self._buf[:n]), dtype=np.int16)).astype(np.float32) / 32768.0


class MicStream:
    """Always-on mic for hands-free use: yields 80 ms int16 frames.

    While muted (the assistant is speaking or beeping) frames are dropped, so the
    assistant never hears itself.
    """

    FRAME = 1280  # 80 ms at 16 kHz

    def __init__(self) -> None:
        self._q: queue.Queue[np.ndarray] = queue.Queue()
        self.muted = False
        self._proc = subprocess.Popen(
            ["arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(SAMPLE_RATE), "-c", "1"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self._proc.stdout
        nbytes = self.FRAME * 2
        while data := self._proc.stdout.read(nbytes):
            if len(data) == nbytes and not self.muted:
                self._q.put(boost(np.frombuffer(data, dtype=np.int16)))

    def get(self, timeout: float | None = None) -> np.ndarray:
        return self._q.get(timeout=timeout)

    def mute(self) -> None:
        self.muted = True

    def unmute(self) -> None:
        """Drop anything queued, then listen again."""
        while not self._q.empty():
            self._q.get_nowait()
        self.muted = False

    def close(self) -> None:
        self._proc.terminate()


def to_float(frames: list[np.ndarray]) -> np.ndarray:
    if not frames:
        return np.zeros(0, np.float32)
    return np.concatenate(frames).astype(np.float32) / 32768.0


def level_db(audio: np.ndarray) -> float:
    """RMS level in dBFS, to tell silence from speech."""
    if audio.size == 0:
        return -120.0
    rms = float(np.sqrt(np.mean(audio**2)))
    return 20 * np.log10(max(rms, 1e-6))
