"""Stage 2: push-to-talk on the PC.

Press Enter to start talking, Enter again to stop. Or type a message instead.
The mic is only open while you hold the turn, never while the assistant speaks,
so it can't hear its own voice.

Run:  uv run python -m assistant.ptt
Options (environment): VA_MODEL, VA_VOICE, VA_STT_MODEL (default small.en), VA_SHOW_COST=1,
  VA_GUEST=1 (start in guest mode: email and calendar off)
A proposed calendar change is read back; the next thing you say or type answers it
(a plain yes makes the change, anything else cancels it).
Type 'quit' or press Ctrl-D to stop.
"""

from __future__ import annotations

import asyncio
import os
import time

from .conversation import make_conversation
from .mic import Recorder, level_db
from .stt import Transcriber
from .tts import Speaker


async def main() -> None:
    print("Loading speech models...", flush=True)
    speaker = Speaker()
    transcriber = await asyncio.to_thread(Transcriber)
    recorder = Recorder()
    show = bool(os.environ.get("VA_SHOW_COST"))

    async with make_conversation(speaker) as conv:
        guest = ", guest mode" if conv.state.guest else ""
        print(f"Ready (brain {conv.brain.model}, speech-to-text {transcriber.model_name}{guest}).")
        print("Press Enter to talk, Enter again to stop. Or type a message. 'quit' to stop.")
        while True:
            try:
                prompt = "\n[Enter = answer yes or no] " if conv.awaiting else "\n[Enter = talk] "
                line = (await asyncio.to_thread(input, prompt)).strip()
            except EOFError:
                break
            if line.lower() in {"quit", "exit"}:
                break

            if line:
                text = line
            else:
                recorder.start()
                try:
                    await asyncio.to_thread(input, "Listening... press Enter to stop. ")
                except EOFError:
                    recorder.stop()
                    break
                audio = recorder.stop()
                t0 = time.monotonic()
                text = await asyncio.to_thread(transcriber.transcribe, audio)
                if show:
                    print(f"  [{audio.size / 16000:.1f} s of audio, level {level_db(audio):.0f} dBFS, "
                          f"transcribed in {time.monotonic() - t0:.2f} s]")
                if not text:
                    print("(Didn't catch anything.)")
                    continue
                print(f"You said: {text}")

            await conv.handle(text)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
