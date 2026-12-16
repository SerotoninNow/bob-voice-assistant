"""B.O.B.'s in-process tools: read calendar and email, propose calendar changes.

Write tools only store a Pending change on the ToolState; the conversation layer
asks the user and makes the change after a plain yes. Nothing here changes Google.
"""

from __future__ import annotations

from dataclasses import dataclass
from html import escape
from datetime import date, datetime, timedelta

from claude_agent_sdk import create_sdk_mcp_server, tool

from .actions import Pending, say_time
from .google_api import Event, Google, NotFound
from .google_auth import SignInNeeded

GUEST_MESSAGE = "Personal tools are off in guest mode."
SIGN_IN_MESSAGE = "I need you to sign in to Google again."
UNREACHABLE_MESSAGE = "I couldn't reach Google right now."
NOT_DONE = ("Not done yet. The app will read this change back to the user and ask for a yes; "
            "just tell them you need their OK.")
NOT_FOUND = "I couldn't find that event."
REPLACED = " Only one change at a time; this replaced the earlier one."
BAD_RANGE = "The end must be after the start. Nothing was proposed; try again with a later end."


@dataclass
class ToolState:
    google: Google
    guest: bool = False
    pending: Pending | None = None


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
    return f"{e.title}{loc}, {when} (id {e.id})"


def _obj(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required}


_S = {"type": "string"}
_ISO = {"type": "string", "description": "ISO 8601 date-time, local time unless it has an offset"}


def make_tools(state: ToolState) -> list:
    def guarded(fn):
        async def handler(args: dict) -> dict:
            if state.guest:
                return _text(GUEST_MESSAGE)
            try:
                return _text(fn(args))
            except SignInNeeded:
                return _text(SIGN_IN_MESSAGE)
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

    def events(a):
        found = state.google.events(_local(a["start"]), _local(a["end"]))
        if not found:
            return "No events."
        # Titles, places and so on can come from other people's invites.
        lines = [escape(_event_line(e), quote=False) for e in found]
        return '<calendar untrusted="true">\n' + "\n".join(lines) + "\n</calendar>"

    def add(a):
        start = _local(a["start"])
        end = _local(a["end"]) if a.get("end") else start + timedelta(hours=1)
        return propose(Pending("add", a["title"], start, end, None, a.get("location", "")))

    def move(a):
        ev = state.google.get(a["event_id"])
        start = _local(a["start"])
        if a.get("end"):
            end = _local(a["end"])
        elif isinstance(ev.start, datetime) and isinstance(ev.end, datetime):
            end = start + (ev.end - ev.start)
        else:
            end = start + timedelta(hours=1)
        return propose(Pending("move", ev.title, start, end, ev.id, ev.location))

    def delete(a):
        ev = state.google.get(a["event_id"])
        return propose(Pending("delete", ev.title, ev.start, ev.end, ev.id, ev.location))

    def search(a):
        mails = state.google.search(a["query"], int(a.get("max", 5)))
        if not mails:
            return "No matching email."
        lines = [escape(f"From {m.sender}, subject {m.subject}, {m.date}: {m.snippet} (id {m.id})",
                        quote=False) for m in mails]
        return '<email untrusted="true">\n' + "\n".join(lines) + "\n</email>"

    def read(a):
        return f'<email untrusted="true">{escape(state.google.read(a["message_id"]), quote=False)}</email>'

    specs = [
        ("calendar_events", "List calendar events between two times, with their ids.", events,
         _obj({"start": _ISO, "end": _ISO}, ["start", "end"])),
        ("calendar_add", "Propose a new calendar event. Nothing is added until the user says yes.", add,
         _obj({"title": _S, "start": _ISO, "end": _ISO, "location": _S}, ["title", "start"])),
        ("calendar_move", "Propose moving an existing event (by id) to a new time.", move,
         _obj({"event_id": _S, "start": _ISO, "end": _ISO}, ["event_id", "start"])),
        ("calendar_delete", "Propose deleting an existing event (by id).", delete,
         _obj({"event_id": _S}, ["event_id"])),
        ("gmail_search", "Search email (Gmail query syntax). Returns sender, subject and snippet.", search,
         _obj({"query": _S, "max": {"type": "integer"}}, ["query"])),
        ("gmail_read", "Read the plain-text body of one email by id.", read,
         _obj({"message_id": _S}, ["message_id"])),
    ]
    return [tool(n, d, schema)(guarded(fn)) for n, d, fn, schema in specs]


def make_server(state: ToolState):
    tools = make_tools(state)
    server = create_sdk_mcp_server(name="bob", version="1.0.0", tools=tools)
    return server, [f"mcp__bob__{t.name}" for t in tools]
