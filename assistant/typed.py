"""Stage 1: type a prompt, hear Claude's reply.

Run:  uv run python -m assistant.typed
Options (environment): VA_MODEL (default claude-haiku-5-5), VA_VOICE, VA_SHOW_COST=1
Type 'quit' or press Ctrl-D to stop.
"""

from __future__ import annotations

import asyncio
import os
import time

from .brain import Brain
from .sentences import SentenceSplitter
from .tts import Speaker


async def turn(brain: Brain, speaker: Speaker, text: str) -> None:
    splitter = SentenceSplitter()
    t0 = time.monotonic()
    first = None
    print("Claude: ", end="", flush=True)
    async for delta in brain.ask(text):
        print(delta, end="", flush=True)
        for sentence in splitter.feed(delta):
            if first is None:
                first = time.monotonic() - t0
            speaker.say(sentence)
    for sentence in splitter.flush():
        if first is None:
            first = time.monotonic() - t0
        speaker.say(sentence)
    speaker.end_reply()
    print()
    if os.environ.get("VA_SHOW_COST"):
        print(f"  [first sentence queued after {first or 0:.2f} s; "
              f"est. ${brain.last_cost_usd or 0:.4f} at API prices]")
    await asyncio.to_thread(speaker.wait)


async def main() -> None:
    speaker = Speaker()
    async with Brain() as brain:
        print(f"Voice assistant, stage 1 (model {brain.model}). Type 'quit' to stop.")
        while True:
            try:
                text = (await asyncio.to_thread(input, "You: ")).strip()
            except EOFError:
                break
            if not text:
                continue
            if text.lower() in {"quit", "exit"}:
                break
            await turn(brain, speaker, text)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
