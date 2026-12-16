"""Stage 3: hands-free. Say the wake word, then your request.

Flow: listen for the wake word -> beep -> record until you stop talking ->
transcribe -> Claude replies aloud -> back to listening. The mic is muted
while the assistant beeps or speaks, so it can't wake itself.

Run:  uv run python -m assistant.handsfree
Options (environment):
  VA_WAKEWORD (default hey_jarvis_v0.1), VA_WAKE_THRESHOLD (0.5; lower = more sensitive),
  VA_MIC_GAIN (1.0; software boost, e.g. 2 or 3), VA_VAD_THRESHOLD (0.3; lower = more sensitive),
  VA_SPEECH_GATE_DB (3; speech must also be this much louder than the room),
  VA_FOLLOWUP=1  after a reply, listen a few seconds for a follow-up without the wake word,
  VA_MODEL, VA_VOICE, VA_STT_MODEL, VA_SHOW_COST=1
Ctrl-C to stop.
"""

from __future__ import annotations

import asyncio
import collections
import os
import queue
import signal
import threading
import time

import numpy as np

from .brain import Brain
from .mic import MicStream, level_db, to_float
from .stt import Transcriber
from .tts import Speaker
from .typed import turn
from .vad import SpeechDetector
from .wake import WakeWord

FRAME_S = 0.08
START_TIMEOUT = 6.0    # give up if no speech starts within this long
END_SILENCE = 1.2      # this much quiet after speech ends the request
MAX_REQUEST = 15.0     # hard cap on one request
FOLLOWUP_WINDOW = 5.0
GATE_DB = float(os.environ.get("VA_SPEECH_GATE_DB", "3"))

STOP = threading.Event()  # set on exit so waiting threads end


def record_request(mic: MicStream, vad: SpeechDetector, noise_db: float,
                   start_timeout: float) -> np.ndarray:
    """Record one spoken request, ending on a pause. Returns float32 audio (empty if none).

    A frame counts as speech when Silero VAD says it sounds like speech AND it is
    GATE_DB louder than the room. The VAD catches quiet voices; the small loudness
    gate stops steady hum or hiss from passing as speech.
    """
    vad.reset()
    frames: list[np.ndarray] = []
    pre = collections.deque(maxlen=4)  # keep 0.3 s before speech starts
    started = False
    quiet = 0.0
    elapsed = 0.0  # seconds of audio received
    t0 = time.monotonic()
    while not STOP.is_set():
        try:
            f = mic.get(timeout=0.5)
        except queue.Empty:
            # No audio arriving at all (mic stalled): don't wait forever.
            if time.monotonic() - t0 > MAX_REQUEST + START_TIMEOUT:
                break
            continue
        elapsed += FRAME_S
        loud = vad.is_speech(f) and level_db(f.astype(np.float32) / 32768.0) > noise_db + GATE_DB
        if not started:
            pre.append(f)
            if loud:
                started = True
                frames.extend(pre)
            elif elapsed > start_timeout:
                return np.zeros(0, np.float32)
            continue
        frames.append(f)
        quiet = 0.0 if loud else quiet + FRAME_S
        if quiet >= END_SILENCE or elapsed > MAX_REQUEST:
            return to_float(frames)
    return to_float(frames)


NEAR_MISS = 0.1  # with VA_SHOW_COST, report wake scores this high that didn't trigger


def wait_for_wake(mic: MicStream, wake: WakeWord, noise: collections.deque, show: bool = False) -> None:
    peak = 0.0  # highest score in the current run of frames above NEAR_MISS
    while not STOP.is_set():
        try:
            f = mic.get(timeout=0.5)
        except queue.Empty:
            continue
        noise.append(level_db(f.astype(np.float32) / 32768.0))
        if wake.heard(f):
            return
        if wake.last_score >= NEAR_MISS:
            peak = max(peak, wake.last_score)
        elif peak:
            if show:
                print(f"  [near miss: wake score {peak:.2f}, needs {wake.threshold:.2f}]", flush=True)
            peak = 0.0


async def main() -> None:
    show = bool(os.environ.get("VA_SHOW_COST"))
    followup = bool(os.environ.get("VA_FOLLOWUP"))
    print("Loading models...", flush=True)
    speaker = Speaker()
    transcriber = await asyncio.to_thread(Transcriber)
    wake = WakeWord()
    vad = SpeechDetector()
    mic = MicStream()
    noise: collections.deque[float] = collections.deque(maxlen=50)  # last 4 s of room level

    # Ctrl-C: let the listening threads return and leave the loop normally,
    # so the Claude session shuts down in order (it finishes a reply in progress).
    asyncio.get_running_loop().add_signal_handler(signal.SIGINT, STOP.set)

    async with Brain() as brain:
        phrase = wake.name.split("_v")[0].replace("_", " ")
        print(f"Ready. Say \"{phrase}\", then your request. Ctrl-C to stop.")
        try:
            listen_without_wake = False
            while True:
                if not listen_without_wake:
                    await asyncio.to_thread(wait_for_wake, mic, wake, noise, show)
                    if STOP.is_set():
                        break
                    if show:
                        print(f"  [wake score {wake.last_score:.2f}]")
                    mic.mute()
                    await asyncio.to_thread(speaker.beep)
                    mic.unmute()

                # Room level: a quiet percentile, so talking before the wake word
                # doesn't raise the bar for what counts as speech.
                noise_db = float(np.percentile(noise, 20)) if noise else -60.0
                timeout = FOLLOWUP_WINDOW if listen_without_wake else START_TIMEOUT
                audio = await asyncio.to_thread(record_request, mic, vad, noise_db, timeout)
                if STOP.is_set():
                    break
                listen_without_wake = False
                mic.mute()

                text = ""
                if audio.size:
                    t0 = time.monotonic()
                    text = await asyncio.to_thread(transcriber.transcribe, audio)
                    if show:
                        print(f"  [{audio.size / 16000:.1f} s, room {noise_db:.0f} dBFS, speech {level_db(audio):.0f} dBFS, "
                              f"transcribed in {time.monotonic() - t0:.2f} s]")
                if text:
                    print(f"You said: {text}")
                    await turn(brain, speaker, text)
                    listen_without_wake = followup
                else:
                    print("(Didn't catch anything.)")

                if STOP.is_set():
                    break
                wake.reset()
                mic.unmute()
                if listen_without_wake:
                    print("  (listening for a follow-up...)")
        finally:
            STOP.set()
            mic.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
