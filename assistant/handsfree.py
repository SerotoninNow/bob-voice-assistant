"""Stage 3: hands-free. Say the wake word, then your request.

Flow: listen for the wake word -> "Yes, Serro?" -> record until you stop talking ->
transcribe -> Claude replies aloud -> a few seconds for a follow-up without the
wake word -> back to listening for the wake word. The mic is muted
while the assistant speaks, so it can't wake itself. Transcription starts during
the pause that ends a request, so the text is usually ready as soon as the pause is.
A calendar change Claude proposes is read back by B.O.B.; answer without the wake
word. A plain yes makes it; anything else, or saying nothing, cancels it.
Say "guest mode" / "guest mode off" to turn email and calendar off and on.

Run:  uv run python -m assistant.handsfree
Options (environment):
  VA_WAKEWORD (default hey_bobert), VA_WAKE_THRESHOLD (0.5; lower = more sensitive),
  VA_WAKE_REPLY (what B.O.B. says when woken, default "Yes, Serro?"; empty = beep),
  VA_MIC_GAIN (1.0; software boost, e.g. 2 or 3), VA_VAD_THRESHOLD (0.3; lower = more sensitive),
  VA_SPEECH_GATE_DB (3; speech must also be this much louder than the room),
  VA_END_SILENCE (1.2; seconds of quiet that end a request),
  VA_FOLLOWUP (default 1: after a reply, listen 5 s for a follow-up without the wake word;
    0 = off. Answers to a confirmation are always listened for),
  VA_GUEST=1 (start in guest mode: email and calendar off),
  VA_MODEL, VA_VOICE, VA_STT_MODEL, VA_SHOW_COST=1
Ctrl-C to stop.
"""

from __future__ import annotations

import asyncio
import collections
import concurrent.futures
import os
import queue
import signal
import threading
import time

import numpy as np

from .conversation import is_dismissal, make_conversation
from .mic import MicStream, level_db, to_float
from .stt import Transcriber
from .tts import Speaker
from .vad import SpeechDetector
from .wake import WakeWord

FRAME_S = 0.08
START_TIMEOUT = 6.0    # give up if no speech starts within this long
# This much quiet after speech ends the request. 0.9 s was tried and cut requests short
# without saving time: transcription (started at EARLY_STT) finishes around 1.6 s anyway.
END_SILENCE = float(os.environ.get("VA_END_SILENCE", "1.2"))
EARLY_STT = 0.4        # start transcribing after this much quiet; used if the pause lasts
MAX_REQUEST = 15.0     # hard cap on one request
FOLLOWUP_WINDOW = 5.0
GATE_DB = float(os.environ.get("VA_SPEECH_GATE_DB", "3"))
# Spoken when woken. "Serro" is spelled so Kokoro says seh-row ("Sero" comes out seer-oh).
WAKE_REPLY = os.environ.get("VA_WAKE_REPLY", "Yes, Serro?")

STOP = threading.Event()  # set on exit so waiting threads end


def record_request(mic: MicStream, vad: SpeechDetector, noise_db: float,
                   start_timeout: float, on_pause=None) -> tuple[np.ndarray, float, int]:
    """Record one spoken request, ending on a pause.

    Returns float32 audio (empty if none), the time speech ended (time.monotonic), and
    the number of the pause that ended it (0 if it didn't end on a pause).
    A frame counts as speech when Silero VAD says it sounds like speech AND it is
    GATE_DB louder than the room. The VAD catches quiet voices; the small loudness
    gate stops steady hum or hiss from passing as speech.
    on_pause(audio, n) is called once EARLY_STT into each pause, with the audio so far
    and a pause number, so transcription can start before the pause is long enough.
    """
    vad.reset()
    frames: list[np.ndarray] = []
    pre = collections.deque(maxlen=4)  # keep 0.3 s before speech starts
    started = False
    quiet = 0.0
    pauses = 0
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
                return np.zeros(0, np.float32), time.monotonic(), 0
            continue
        frames.append(f)
        was_quiet = quiet
        quiet = 0.0 if loud else quiet + FRAME_S
        if on_pause and was_quiet < EARLY_STT <= quiet:
            pauses += 1
            on_pause(to_float(frames), pauses)
        if quiet >= END_SILENCE or elapsed > MAX_REQUEST:
            break
    final_pause = pauses if quiet >= EARLY_STT else 0
    return to_float(frames), time.monotonic() - quiet, final_pause


def listen(mic: MicStream, vad: SpeechDetector, transcriber: Transcriber, noise_db: float,
           start_timeout: float) -> tuple[np.ndarray, str, float]:
    """Record a request and transcribe it, starting the transcription early in each pause.

    If you start talking again, that early result is thrown away (the next pause starts
    another), so the text is always for the whole request. Returns audio, text, and the
    time speech ended.
    """
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    early: dict[int, concurrent.futures.Future] = {}  # pause number -> transcription

    def on_pause(audio: np.ndarray, n: int) -> None:
        early[n] = pool.submit(transcriber.transcribe, audio)

    try:
        audio, speech_end, final_pause = record_request(mic, vad, noise_db, start_timeout, on_pause)
        if not audio.size:
            return audio, "", speech_end
        if final_pause in early:  # only quiet came after that early start: it covers everything said
            return audio, early[final_pause].result(), speech_end
        return audio, pool.submit(transcriber.transcribe, audio).result(), speech_end
    finally:
        pool.shutdown(wait=False)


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
    followup = os.environ.get("VA_FOLLOWUP", "1") != "0"
    print("Loading models...", flush=True)
    speaker = Speaker()
    transcriber = await asyncio.to_thread(Transcriber)
    wake = WakeWord()
    vad = SpeechDetector()
    mic = MicStream()
    wake_reply = speaker.prepare(WAKE_REPLY) if WAKE_REPLY.strip() else None
    noise: collections.deque[float] = collections.deque(maxlen=50)  # last 4 s of room level

    # Ctrl-C: let the listening threads return and leave the loop normally,
    # so the Claude session shuts down in order (it finishes a reply in progress).
    asyncio.get_running_loop().add_signal_handler(signal.SIGINT, STOP.set)

    async with make_conversation(speaker) as conv:
        phrase = wake.name.split("_v")[0].replace("_", " ")
        guest = " Guest mode is on." if conv.state.guest else ""
        print(f"Ready. Say \"{phrase}\", then your request.{guest} Ctrl-C to stop.")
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
                    if wake_reply:
                        await asyncio.to_thread(speaker.play, wake_reply)
                    else:
                        await asyncio.to_thread(speaker.beep)
                    mic.unmute()

                # Room level: a quiet percentile, so talking before the wake word
                # doesn't raise the bar for what counts as speech.
                noise_db = float(np.percentile(noise, 20)) if noise else -60.0
                timeout = FOLLOWUP_WINDOW if listen_without_wake else START_TIMEOUT
                audio, text, speech_end = await asyncio.to_thread(
                    listen, mic, vad, transcriber, noise_db, timeout)
                if STOP.is_set():
                    break
                # A follow-up (no wake word, no yes/no question pending) can end it all.
                was_followup = listen_without_wake and not conv.awaiting
                listen_without_wake = False
                mic.mute()

                if audio.size and show:
                    print(f"  [{audio.size / 16000:.1f} s, room {noise_db:.0f} dBFS, speech {level_db(audio):.0f} dBFS, "
                          f"text ready {time.monotonic() - speech_end:.2f} s after you stopped]")
                if text and was_followup and is_dismissal(text):
                    print(f"You said: {text}")
                    print("  (done; say the wake word when you need me)")
                elif text:
                    print(f"You said: {text}")
                    awaiting = await conv.handle(text)
                    if show and conv.started_talking_at:
                        print(f"  [B.O.B. started talking {conv.started_talking_at - speech_end:.2f} s after you stopped]")
                    listen_without_wake = awaiting or followup
                elif conv.awaiting:
                    print("(No answer.)")
                    await conv.no_answer()
                else:
                    print("(Didn't catch anything.)")

                if STOP.is_set():
                    break
                wake.reset()
                mic.unmute()
                if listen_without_wake:
                    print("  (listening for your answer...)" if conv.awaiting
                          else "  (listening for a follow-up...)")
        finally:
            STOP.set()
            mic.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
