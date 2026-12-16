"""Pending calendar changes: confirmation wording, yes/no detection, execution.

A change is only made by execute(), which the conversation layer calls after
is_yes() accepts the user's answer to confirm_question().
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from collections.abc import Mapping
from typing import Literal

from .google_api import Google, NotFound
from .google_auth import SignInNeeded

CANCEL_MESSAGE = "Okay, I didn't change anything."
NOT_FOUND = "I couldn't find that event."
MAX_TITLE = 80  # longest title read back; titles can come from other people's invites

_YES_WORD = r"(?:yes|yeah|yep|yup|sure|do it|go ahead|add it|move it|delete it|confirm|okay|ok|please do)"
# An optional "hey" and/or name in front, then one or two yes words, then an optional
# "please". The whole answer must match, so "yes but make it 4" is not a yes.
_YES = re.compile(
    r"(?:hey\W+)?(?:(?:bob|bobert|b\W*o\W*b)\W+)?"
    rf"{_YES_WORD}(?:\W+{_YES_WORD})?(?:\W+please)?\W*",
    re.IGNORECASE,
)
_NO = re.compile(r"(?:no|nope|cancel|don'?t|stop|never mind)(?:\W+please)?\W*", re.IGNORECASE)


@dataclass
class Pending:
    kind: Literal["add", "move", "delete"]
    title: str
    start: datetime | date
    end: datetime | date
    event_id: str | None = None  # Google's own id, without the account prefix
    location: str = ""
    calendar: str = ""  # the account whose calendar it changes ("school", "personal")


def sign_in_message(account: str | None) -> str:
    if account:
        return f"I need you to sign in to your {account} Google account again."
    return "I need you to sign in to Google again."


def is_yes(text: str) -> bool:
    return _YES.fullmatch(text.strip().replace("’", "'")) is not None


def is_no(text: str) -> bool:
    return _NO.fullmatch(text.strip().replace("’", "'")) is not None


def _parts(dt: datetime) -> tuple[str, str | None]:
    """Spoken time and its am/pm (None for noon and midnight)."""
    if dt.hour == 12 and dt.minute == 0:
        return "noon", None
    if dt.hour == 0 and dt.minute == 0:
        return "midnight", None
    h = dt.hour % 12 or 12
    num = f"{h}:{dt.minute:02d}" if dt.minute else str(h)
    return num, "am" if dt.hour < 12 else "pm"


def say_time(dt: datetime) -> str:
    num, ap = _parts(dt)
    return num if ap is None else f"{num} {ap}"


def _say_range(start: datetime, end: datetime) -> str:
    """Times on one day: "3 to 4 pm", "11 am to 1 pm"."""
    s_num, s_ap = _parts(start)
    e_num, e_ap = _parts(end)
    if s_ap is not None and s_ap == e_ap:
        return f"{s_num} to {e_num} {e_ap}"
    return f"{say_time(start)} to {say_time(end)}"


def _say_day(d: datetime | date) -> str:
    return f"{d:%A} {d.day} {d:%B}"


def say_when(start: datetime | date, end: datetime | date) -> str:
    """The spoken day(s) and time(s), naming the end day whenever it differs.

    All-day ends are exclusive, as Google stores them: 21 to 28 December is
    21 to 27 December, all day.
    """
    if not isinstance(start, datetime):
        last = end - timedelta(days=1) if not isinstance(end, datetime) else start
        if last <= start:
            return f"{_say_day(start)}, all day"
        return f"{_say_day(start)} to {_say_day(last)}, all day"
    if not isinstance(end, datetime):
        return f"{_say_day(start)}, {say_time(start)}"
    if end.date() != start.date():
        return f"{_say_day(start)} {say_time(start)} to {_say_day(end)} {say_time(end)}"
    return f"{_say_day(start)}, {_say_range(start, end)}"


def _title(t: str) -> str:
    t = " ".join(t.split())
    return t if len(t) <= MAX_TITLE else t[:MAX_TITLE].rstrip() + "..."


def _phrase(p: Pending, verb: str) -> str:
    when = say_when(p.start, p.end)
    where = ""
    if p.calendar:
        prep = {"add": "to", "move": "on", "delete": "from"}[p.kind]
        where = f" {prep} your {p.calendar} calendar"
    if p.kind == "move":
        return f"{verb} {_title(p.title)}{where} to {when}"
    return f"{verb} {_title(p.title)}{where}, {when}"


def confirm_question(p: Pending) -> str:
    verb = {"add": "Add", "move": "Move", "delete": "Delete"}[p.kind]
    return f"{_phrase(p, verb)}? Say yes to confirm."


def done_message(p: Pending) -> str:
    verb = {"add": "Added", "move": "Moved", "delete": "Deleted"}[p.kind]
    return f"{_phrase(p, verb)}."


CANCEL_NOTE = "[The user cancelled the proposed change; nothing was changed.]"


def done_note(p: Pending) -> str:
    """What the app did, for the brain's next request (its context still says "Not done yet")."""
    verb = {"add": "added", "move": "moved", "delete": "deleted"}[p.kind]
    ref = ""
    if p.event_id:
        ref = f" (event id {p.calendar}:{p.event_id})" if p.calendar else f" (event id {p.event_id})"
    # Brackets in an outside title must not look like the end of the app's note.
    return "[The app " + re.sub(r"[\[\]<>]", " ", f"{_phrase(p, verb)}{ref}") + ".]"


def failed_note(message: str) -> str:
    return f"[The change failed: {message}]"


def execute(p: Pending, accounts: Mapping[str, Google]) -> tuple[str, bool]:
    """Make the change on p.calendar's account. Returns what to say and whether it was made.

    For an add, the new event's id is stored on p.event_id.
    """
    google = accounts.get(p.calendar)
    if google is None:
        return NOT_FOUND, False
    try:
        if p.kind == "add":
            ev = google.add(p.title, p.start, p.end, p.location)
            p.event_id = getattr(ev, "id", None)
        elif p.kind == "move":
            google.move(p.event_id, p.start, p.end)
        else:
            google.delete(p.event_id)
    except NotFound:
        return NOT_FOUND, False
    except SignInNeeded as e:
        return sign_in_message(e.account or p.calendar), False
    return done_message(p), True
