"""Mic check: show a live input level meter, to see how loud your voice arrives.

Run:  uv run python -m assistant.miccheck   (Ctrl-C to stop)
Talk at your normal volume. "speech" shows when the voice detector (Silero VAD,
the one hands-free mode uses) hears speech; its score is the last number.
VA_MIC_GAIN applies here too, so you can try a boost before using it.
"""

from __future__ import annotations

import collections

import numpy as np

from .mic import GAIN, MicStream, level_db
from .vad import SpeechDetector


def main() -> None:
    mic = MicStream()
    vad = SpeechDetector()
    room: collections.deque[float] = collections.deque(maxlen=50)
    print(f"Mic check (gain {GAIN}). Stay quiet for 2 s, then talk normally. Ctrl-C to stop.")
    try:
        while True:
            f = mic.get()
            db = level_db(f.astype(np.float32) / 32768.0)
            speech = vad.is_speech(f)
            room.append(db)
            floor = float(np.percentile(room, 20))
            bar = "#" * max(0, int((db + 70) / 2))
            mark = "speech" if speech else ""
            print(f"\r{db:6.1f} dBFS  room {floor:6.1f}  {bar:<35} {mark:<6} {vad.last_prob:.2f}", end="", flush=True)
    except KeyboardInterrupt:
        print()
    finally:
        mic.close()


if __name__ == "__main__":
    main()
