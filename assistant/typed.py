"""Stage 1: type a prompt, hear B.O.B.'s reply.

Run:  uv run python -m assistant.typed
Options (environment): VA_MODEL (default claude-haiku-5-5), VA_VOICE, VA_SHOW_COST=1,
  VA_GUEST=1 (start in guest mode: email and calendar off)
Say "guest mode" / "guest mode off" to switch. A proposed calendar change is read
back; type yes to make it, anything else cancels it.
Type 'quit' or press Ctrl-D to stop.
"""

from __future__ import annotations

import asyncio

from .conversation import make_conversation, turn
from .tts import Speaker

__all__ = ["main", "turn"]


async def main() -> None:
    speaker = Speaker()
    async with make_conversation(speaker) as conv:
        guest = ", guest mode" if conv.state.guest else ""
        print(f"Voice assistant, stage 1 (model {conv.brain.model}{guest}). Type 'quit' to stop.")
        while True:
            try:
                text = (await asyncio.to_thread(input, "You: ")).strip()
            except EOFError:
                break
            if not text:
                continue
            if text.lower() in {"quit", "exit"}:
                break
            await conv.handle(text)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
