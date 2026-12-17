"""B.O.B.'s in-process tools: read calendar and email, propose calendar changes.

Write tools only store a Pending change on the ToolState; the conversation layer
asks the user and makes the change after a plain yes. Nothing here changes Google.

There is one Google object per account (google_auth.ACCOUNTS). Listings merge the
accounts' calendars and tag each line with its calendar; event ids given to the
model carry their account ("personal:abc123"), so move and delete reach the right
one. Email uses the account with email access (school).
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from html import escape
from datetime import date, datetime, time, timedelta

from claude_agent_sdk import create_sdk_mcp_server, tool

from .actions import NOT_FOUND, Pending, say_time, sign_in_message
from .google_api import Event, Google, NotFound
from .google_auth import ACCOUNTS, DEFAULT_CALENDAR, SignInNeeded
from .weather import MAX_PLACE, WeatherError
from .weather import forecast as _forecast

GUEST_MESSAGE = "Personal tools are off in guest mode."
UNREACHABLE_MESSAGE = "I couldn't reach Google right now."
NO_EMAIL_MESSAGE = "Email isn't set up."
WEATHER_UNREACHABLE = "I couldn't get the weather right now."
NO_PLACE_MESSAGE = "No place was given and no home place is set. Ask the user which place."
NOT_DONE = ("Not done yet. The app will read this change back to the user and ask for a yes. "
            "Say nothing more in this reply.")
REPLACED = " Only one change at a time; this replaced the earlier one."
BAD_RANGE = "The end must be after the start. Nothing was proposed; try again with a later end."


@dataclass
class ToolState:
    accounts: dict[str, Google] = field(default_factory=dict)  # account name -> its Google
    guest: bool = False
    pending: Pending | None = None
    weather: Callable[[str], str] = _forecast  # place -> forecast text (Open-Meteo)


def default_calendar() -> str:
    """Where new events go: VA_DEFAULT_CALENDAR, else personal (read at call time)."""
    return os.environ.get("VA_DEFAULT_CALENDAR", "").strip().lower() or DEFAULT_CALENDAR


class _UnknownCalendar(Exception):
    pass


def _text(s: str) -> dict:
    return {"content": [{"type": "text", "text": s}]}


def _local(s: str) -> datetime:
    """Parse ISO 8601; naive values are local time, aware ones convert to local."""
    dt = datetime.fromisoformat(s)
    return dt.astimezone().replace(tzinfo=None) if dt.tzinfo else dt


def _event_line(e: Event) -> str:
    if e.all_day:
        when = f"{e.start:%a %d %b}, all day"
    else:
        s, en = e.start, e.end
        if isinstance(en, datetime) and en.date() == s.date():
            when = f"{s:%a %d %b}, {say_time(s)} to {say_time(en)}"
        else:
            when = f"{s:%a %d %b}, {say_time(s)}"
    loc = f" at {e.location}" if e.location else ""
    return f"{e.title}{loc}, {when}"


def _sort_key(e: Event) -> datetime:
    """Naive local time, so all-day dates and timed events from both accounts compare."""
    s = e.start
    if not isinstance(s, datetime):
        return datetime.combine(s, time())
    return s.astimezone().replace(tzinfo=None) if s.tzinfo else s


def _obj(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required}


_S = {"type": "string"}
_ISO = {"type": "string", "description": "ISO 8601 date-time, local time unless it has an offset"}


def make_tools(state: ToolState) -> list:
    names = " and ".join(state.accounts) or "none"

    def guarded(fn):
        async def handler(args: dict) -> dict:
            if state.guest:
                return _text(GUEST_MESSAGE)
            try:
                return _text(fn(args))
            except _UnknownCalendar as e:
                return _text(f"There is no calendar called {escape(str(e), quote=False)!r}. "
                             f"The calendars are {names}. Nothing was done.")
            except SignInNeeded as e:
                return _text(sign_in_message(e.account))
            except NotFound:
                return _text(NOT_FOUND)
            except (KeyError, ValueError):
                return _text("I couldn't understand that time or request.")
            except Exception:
                return _text(UNREACHABLE_MESSAGE)
        return handler

    def propose(p: Pending) -> str:
        # Delete reads back the event as Google has it; add and move must make sense.
        if p.kind != "delete" and p.end <= p.start:
            return BAD_RANGE
        replaced = state.pending is not None
        state.pending = p
        return NOT_DONE + (REPLACED if replaced else "")

    def calendar(name: str) -> str:
        name = name.strip().lower()
        if name not in state.accounts:
            raise _UnknownCalendar(name)
        return name

    def event(prefixed: str) -> tuple[str, Event]:
        """The account and event for an id like "personal:abc123"."""
        account, sep, eid = prefixed.partition(":")
        if not sep or not eid or account not in state.accounts:
            raise NotFound(prefixed)
        return account, state.accounts[account].get(eid)

    def events(a):
        start, end = _local(a["start"]), _local(a["end"])
        chosen = [calendar(a["calendar"])] if a.get("calendar") is not None else list(state.accounts)
        found, read, lapsed = [], [], []
        for account in chosen:
            try:
                found += [(account, e) for e in state.accounts[account].events(start, end)]
                read.append(account)
            except SignInNeeded:
                lapsed.append(account)  # leave its events out, list the others
        notes = " ".join(sign_in_message(n) for n in lapsed)
        if not found:
            where = " or ".join(f"your {n}" for n in read)
            empty = f"No events on {where} calendar." if lapsed and read else ("" if lapsed else "No events.")
            return " ".join(x for x in (empty, notes) if x)
        found.sort(key=lambda ae: _sort_key(ae[1]))
        # Titles, places and so on can come from other people's invites.
        lines = [escape(f"[{n} calendar] {_event_line(e)} (id {n}:{e.id})", quote=False)
                 for n, e in found]
        listing = '<calendar untrusted="true">\n' + "\n".join(lines) + "\n</calendar>"
        return listing + (f"\n{notes}" if notes else "")

    def add(a):
        cal = calendar(a["calendar"] if a.get("calendar") is not None else default_calendar())
        start = _local(a["start"])
        end = _local(a["end"]) if a.get("end") else start + timedelta(hours=1)
        return propose(Pending("add", a["title"], start, end, None, a.get("location", ""), cal))

    def move(a):
        account, ev = event(a["event_id"])
        start = _local(a["start"])
        if a.get("end"):
            end = _local(a["end"])
        elif isinstance(ev.start, datetime) and isinstance(ev.end, datetime):
            end = start + (ev.end - ev.start)
        else:
            end = start + timedelta(hours=1)
        return propose(Pending("move", ev.title, start, end, ev.id, ev.location, account))

    def delete(a):
        account, ev = event(a["event_id"])
        return propose(Pending("delete", ev.title, ev.start, ev.end, ev.id, ev.location, account))

    def mail() -> Google | None:
        for name, g in state.accounts.items():
            if name in ACCOUNTS and ACCOUNTS[name].email:
                return g
        return None

    def search(a):
        g = mail()
        if g is None:
            return NO_EMAIL_MESSAGE
        mails = g.search(a["query"], int(a.get("max", 5)))
        if not mails:
            return "No matching email."
        lines = [escape(f"From {m.sender}, subject {m.subject}, {m.date}: {m.snippet} (id {m.id})",
                        quote=False) for m in mails]
        return '<email untrusted="true">\n' + "\n".join(lines) + "\n</email>"

    def read(a):
        g = mail()
        if g is None:
            return NO_EMAIL_MESSAGE
        return f'<email untrusted="true">{escape(g.read(a["message_id"]), quote=False)}</email>'

    cal_arg = {"type": "string", "description": f"One calendar: {names}"}
    specs = [
        ("calendar_events", "List events between two times on all calendars (or one), with their ids.",
         events, _obj({"start": _ISO, "end": _ISO, "calendar": cal_arg}, ["start", "end"])),
        ("calendar_add", f"Propose a new event, on the {default_calendar()} calendar unless another is "
         "given. Nothing is added until the user says yes.", add,
         _obj({"title": _S, "start": _ISO, "end": _ISO, "location": _S, "calendar": cal_arg},
              ["title", "start"])),
        ("calendar_move", "Propose moving an existing event (by its full id) to a new time.", move,
         _obj({"event_id": _S, "start": _ISO, "end": _ISO}, ["event_id", "start"])),
        ("calendar_delete", "Propose deleting an existing event (by its full id).", delete,
         _obj({"event_id": _S}, ["event_id"])),
        ("gmail_search", "Search email (Gmail query syntax). Returns sender, subject and snippet.", search,
         _obj({"query": _S, "max": {"type": "integer"}}, ["query"])),
        ("gmail_read", "Read the plain-text body of one email by id.", read,
         _obj({"message_id": _S}, ["message_id"])),
    ]
    # Weather isn't personal: it works in guest mode too, and talks only to Open-Meteo.
    async def weather(args: dict) -> dict:
        place = (args.get("place") or "").strip() or os.environ.get("VA_HOME_PLACE", "").strip()
        if not place:
            return _text(NO_PLACE_MESSAGE)
        place = place[:MAX_PLACE]
        try:
            text = await asyncio.to_thread(state.weather, place)
        except WeatherError as e:
            if str(e) == "not found":
                return _text(f"I couldn't find a place called {escape(place, quote=False)!r}.")
            return _text(WEATHER_UNREACHABLE)
        except Exception:
            return _text(WEATHER_UNREACHABLE)
        return _text(f'<weather untrusted="true">{escape(text, quote=False)}</weather>')

    weather_tool = tool("weather", "Current weather and a 7-day forecast (°F, mph) for a place; "
                        "leave place empty for the user's home.", _obj({"place": _S}, []))(weather)
    return [tool(n, d, schema)(guarded(fn)) for n, d, fn, schema in specs] + [weather_tool]


def make_server(state: ToolState):
    tools = make_tools(state)
    server = create_sdk_mcp_server(name="bob", version="1.0.0", tools=tools)
    return server, [f"mcp__bob__{t.name}" for t in tools]
