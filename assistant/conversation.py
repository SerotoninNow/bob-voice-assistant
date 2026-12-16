"""The conversation layer shared by typed, push-to-talk and hands-free modes.

It sends requests to the brain with the current time in front, and handles what
the model must not: a calendar change the model proposed (a Pending on the
ToolState) is read back by the app itself and made only after a plain yes.
The brain is told what became of that change with its next request. Guest-mode
commands are handled here too, without the brain; turning guest mode on starts a
fresh brain session so earlier emails and events are forgotten.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime

from .actions import (CANCEL_MESSAGE, CANCEL_NOTE, confirm_question, done_note, execute,
                      failed_note, is_no, is_yes)
from .brain import Brain
from .google_api import Google
from .google_auth import ACCOUNTS
from .sentences import SentenceSplitter
from .tools import UNREACHABLE_MESSAGE, ToolState

GUEST_ON_MESSAGE = "Guest mode on. Email and calendar are off."
GUEST_OFF_MESSAGE = "Guest mode off."
ERROR_MESSAGE = "Sorry, something went wrong. I didn't change anything."
DROPPED_NOTE = "[The proposed change was dropped after an error; nothing was changed.]"
# Matched on lower-case words with punctuation removed ("B.O.B." becomes "b o b"):
# an optional "hey" and name, an optional "please", the command, an optional "please".
_LEAD = r"(?:hey )?(?:(?:b o b|bob|bobert) )?(?:please )?"
_GUEST_ON = re.compile(
    _LEAD + r"(?:(?:(?:turn on|switch to|switch on|enable) )?guest mode(?: on)?|turn guest mode on)(?: please)?")
_GUEST_OFF = re.compile(
    _LEAD + r"(?:guest mode off|(?:turn off|switch off|disable|exit|leave) guest mode|turn guest mode off)"
    r"(?: please)?")


# Ending a follow-up: "thanks", "all set", "okay, that's all, thanks Bob" and the like.
# Matched on lower-case words with punctuation removed, so "thanks, and what about
# Friday" (more after it) is still a request.
_FILLER = r"(?:(?:ok|okay|cool|great|perfect|awesome|alright|all right|no|nope|nah) )?"
_DONE = (r"(?:thanks|thank you|thank you very much|thanks a lot|thanks so much|thank you so much"
         r"|(?:i m |i am |we re )?all set|i m good|i am good|that s all|that s it"
         r"|that s everything|nothing else|never mind)")
_DISMISS = re.compile(_FILLER + _DONE + r"(?: " + _DONE + r")?(?: (?:b o b|bob|bobert))?")


def is_dismissal(text: str) -> bool:
    """True when the user is done ("thanks", "all set"), so a follow-up gets no reply."""
    words = " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    return bool(words) and _DISMISS.fullmatch(words) is not None


def time_prefix(now: datetime) -> str:
    """The current local time in front of a request, e.g. "[Wed 16 Dec 2026, 14:05 EST] "."""
    if now.tzinfo is None:
        now = now.astimezone()
    return f"[{now:%a} {now.day} {now:%b %Y, %H:%M %Z}] "


def guest_command(text: str) -> bool | None:
    """True for a guest-mode-on command, False for off, None if it is neither."""
    words = " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    if _GUEST_ON.fullmatch(words):
        return True
    if _GUEST_OFF.fullmatch(words):
        return False
    return None


_BREAK = re.compile(r"\s*[,.;:!?-]+\s*(?:(?:and then|and|then)\s+)?|\s+(?:and then|and|then)\s+", re.I)


def split_guest(text: str) -> tuple[bool | None, str]:
    """A guest command at the start of the text, and the request after it.

    "Guest mode off, what's on my calendar" gives (False, "what's on my calendar").
    The command must be followed by punctuation, "and" or "then", so "guest mode
    is it on" stays one request. A whole-text command gives (on/off, "").
    """
    whole = guest_command(text)
    if whole is not None:
        return whole, ""
    words = list(re.finditer(r"[\w']+", text))
    for k in range(len(words) - 1, 0, -1):  # longest command first
        head = text[:words[k - 1].end()]
        command = guest_command(head)
        if command is None:
            continue
        gap = _BREAK.match(text, words[k - 1].end())
        if gap and text[gap.end():].strip():
            return command, text[gap.end():].strip()
    return None, text


def _input_tokens(usage: dict | None) -> int:
    u = usage or {}
    return sum(u.get(k) or 0 for k in
               ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))


async def turn(brain: Brain, speaker, text: str, mute=None) -> None:
    """Send one request to the brain and speak the reply sentence by sentence.

    Once mute() is true (a calendar change was proposed), the rest of the reply is
    neither printed nor spoken: the app's own read-back is the only thing said about it.
    """
    splitter = SentenceSplitter()
    t0 = time.monotonic()
    first = None
    muted = False

    def say(sentences):
        nonlocal first
        for sentence in sentences:
            if first is None:
                first = time.monotonic() - t0
            speaker.say(sentence)

    print("Claude: ", end="", flush=True)
    async for delta in brain.ask(text):
        if muted:
            continue
        if mute is not None and mute():
            muted = True
            say(splitter.flush())  # said before the proposal, so it may be spoken
            continue
        print(delta, end="", flush=True)
        say(splitter.feed(delta))
    if not muted:
        say(splitter.flush())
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
        # What became of the last proposed change, told to the brain with the next
        # request (its own context still says "Not done yet").
        self.note: str | None = None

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
                    message, ok = await asyncio.to_thread(execute, pending, self.state.accounts)
                except Exception:
                    message, ok = UNREACHABLE_MESSAGE, False
                self.note = done_note(pending) if ok else failed_note(message)
                await self._say(message)
                return False
            self.note = CANCEL_NOTE
            await self._say(CANCEL_MESSAGE)
            if is_no(text):
                return False
            # Anything else is a new request.

        guest, rest = split_guest(text)
        if guest is not None:
            self.state.guest = guest
            print(f"  (guest mode {'on' if guest else 'off'})")
            if guest:
                # Forget earlier emails and events: a guest must not be able to ask
                # about them. Same ToolState, so the tools stay blocked.
                self.note = None
                try:
                    await self.brain.reset()
                except Exception:
                    print("  (could not restart the brain session)")
            await self._say(GUEST_ON_MESSAGE if guest else GUEST_OFF_MESSAGE)
            if rest:
                return await self.handle(rest)
            return False

        note, self.note = self.note, None
        prompt = time_prefix(datetime.now().astimezone()) + (f"{note} " if note else "") + text
        try:
            await turn(self.brain, self.speaker, prompt,
                       mute=lambda: self.state.pending is not None)
        except Exception:
            # A change proposed before the failure was never read back: drop it,
            # so a later "yes" can't make it.
            if self.state.pending is not None:
                self.note = DROPPED_NOTE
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
        self.note = CANCEL_NOTE
        await self._say(CANCEL_MESSAGE)


@asynccontextmanager
async def make_conversation(speaker, brain_model: str | None = None):
    """A Conversation with B.O.B.'s Google tools (one Google per account); VA_GUEST=1
    starts in guest mode."""
    state = ToolState(accounts={name: Google(name) for name in ACCOUNTS},
                      guest=os.environ.get("VA_GUEST") == "1")
    async with Brain(model=brain_model, state=state) as brain:
        yield Conversation(brain, speaker, state)
