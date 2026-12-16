"""The conversation layer shared by typed, push-to-talk and hands-free modes.

It sends requests to the brain with the current time in front, and handles what
the model must not: a calendar change the model proposed (a Pending on the
ToolState) is read back by the app itself and made only after a plain yes.
Guest-mode commands are handled here too, without the brain.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime

from .actions import CANCEL_MESSAGE, confirm_question, execute, is_no, is_yes
from .brain import Brain
from .google_api import Google
from .sentences import SentenceSplitter
from .tools import UNREACHABLE_MESSAGE, ToolState

GUEST_ON_MESSAGE = "Guest mode on. Email and calendar are off."
GUEST_OFF_MESSAGE = "Guest mode off."
ERROR_MESSAGE = "Sorry, something went wrong. I didn't change anything."
_GUEST_ON = {"guest mode", "guest mode on"}
_GUEST_OFF = {"guest mode off", "exit guest mode"}
_LEADING_NAME = re.compile(r"^(?:b o b|bob)\s+")


def time_prefix(now: datetime) -> str:
    """The current local time in front of a request, e.g. "[Wed 16 Dec 2026, 14:05 EST] "."""
    if now.tzinfo is None:
        now = now.astimezone()
    return f"[{now:%a} {now.day} {now:%b %Y, %H:%M %Z}] "


def guest_command(text: str) -> bool | None:
    """True for a guest-mode-on command, False for off, None if it is neither."""
    words = " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    words = _LEADING_NAME.sub("", words)
    if words in _GUEST_ON:
        return True
    if words in _GUEST_OFF:
        return False
    return None


def _input_tokens(usage: dict | None) -> int:
    u = usage or {}
    return sum(u.get(k) or 0 for k in
               ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))


async def turn(brain: Brain, speaker, text: str) -> None:
    """Send one request to the brain and speak the reply sentence by sentence."""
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
              f"{_input_tokens(brain.last_usage)} input tokens; "
              f"est. ${brain.last_cost_usd or 0:.4f} at API prices]")
    await asyncio.to_thread(speaker.wait)


class Conversation:
    def __init__(self, brain: Brain, speaker, state: ToolState) -> None:
        self.brain = brain
        self.speaker = speaker
        self.state = state
        # When B.O.B. started talking in the last handle() (speaker.first_audio_at
        # of its first spoken part), for the hands-free timing line.
        self.started_talking_at: float | None = None

    @property
    def awaiting(self) -> bool:
        """A proposed change is waiting for yes or no."""
        return self.state.pending is not None

    def _mark(self) -> None:
        if self.started_talking_at is None:
            self.started_talking_at = getattr(self.speaker, "first_audio_at", None)

    async def _say(self, text: str) -> None:
        """Speak an app message (never sent to the brain) and wait until it is played."""
        print(f"B.O.B.: {text}")
        self.speaker.say(text)
        self.speaker.end_reply()
        await asyncio.to_thread(self.speaker.wait)
        self._mark()

    async def handle(self, text: str) -> bool:
        """Handle one request or answer. True means: listen for yes or no without the wake word."""
        self.started_talking_at = None
        pending = self.state.pending
        if pending is not None:
            self.state.pending = None
            if is_yes(text):
                try:
                    message = await asyncio.to_thread(execute, pending, self.state.google)
                except Exception:
                    message = UNREACHABLE_MESSAGE
                await self._say(message)
                return False
            await self._say(CANCEL_MESSAGE)
            if is_no(text):
                return False
            # Anything else is a new request.

        guest = guest_command(text)
        if guest is not None:
            self.state.guest = guest
            print(f"  (guest mode {'on' if guest else 'off'})")
            await self._say(GUEST_ON_MESSAGE if guest else GUEST_OFF_MESSAGE)
            return False

        try:
            await turn(self.brain, self.speaker, time_prefix(datetime.now().astimezone()) + text)
        except Exception:
            # A change proposed before the failure was never read back: drop it,
            # so a later "yes" can't make it.
            self.state.pending = None
            print()
            try:
                await self._say(ERROR_MESSAGE)
            except Exception:
                pass  # the speaker itself failed; the message is printed
            return False
        except BaseException:
            self.state.pending = None  # cancelled or Ctrl-C: never leave it set
            raise
        self._mark()
        if self.state.pending is not None:
            await self._say(confirm_question(self.state.pending))
            return True
        return False

    async def no_answer(self) -> None:
        """No answer came to a confirmation question: cancel the change."""
        self.state.pending = None
        await self._say(CANCEL_MESSAGE)


@asynccontextmanager
async def make_conversation(speaker, brain_model: str | None = None):
    """A Conversation with B.O.B.'s Google tools; VA_GUEST=1 starts in guest mode."""
    state = ToolState(google=Google(), guest=os.environ.get("VA_GUEST") == "1")
    async with Brain(model=brain_model, state=state) as brain:
        yield Conversation(brain, speaker, state)
