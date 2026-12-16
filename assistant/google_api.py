"""Thin wrappers over the Google Calendar and Gmail APIs (read mail, edit events).

One Google object per account (google_auth.ACCOUNTS). Only each account's
primary calendar and read-only mail. Any expired or revoked sign-in surfaces as
SignInNeeded naming the account; a missing event or message as NotFound.
"""

from __future__ import annotations

import base64
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from html.parser import HTMLParser

from google.auth.exceptions import RefreshError
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from . import google_auth
from .google_auth import SignInNeeded

MAX_BODY = 1500


class NotFound(Exception):
    """The event or message does not exist (HTTP 404/410)."""


@dataclass
class Event:
    id: str
    title: str
    start: datetime | date
    end: datetime | date
    all_day: bool
    location: str = ""


@dataclass
class Mail:
    id: str
    sender: str
    subject: str
    date: str
    snippet: str


def _rfc3339(dt: datetime) -> str:
    # Naive datetimes are local time.
    return (dt.astimezone() if dt.tzinfo is None else dt).isoformat()


def _when(d: dict) -> tuple[datetime | date, bool]:
    if "dateTime" in d:
        dt = datetime.fromisoformat(d["dateTime"].replace("Z", "+00:00"))
        # Always this PC's local time (an offset-less string is local already), so
        # read-backs and listings never speak another zone's clock.
        return dt.astimezone(), False
    return date.fromisoformat(d["date"]), True


def _event(item: dict) -> Event:
    # A deleted event can come back as 200 with status "cancelled" and no times.
    if item.get("status") == "cancelled" or "start" not in item:
        raise NotFound(f"event {item.get('id', '?')} is cancelled or deleted")
    start, all_day = _when(item["start"])
    end, _ = _when(item.get("end") or item["start"])
    return Event(item["id"], item.get("summary", "(no title)"), start, end,
                 all_day, item.get("location", ""))


class _Text(HTMLParser):
    SKIP = {"script", "style", "head"}
    BREAKS = {"p", "div", "br", "tr", "td", "th", "li", "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.BREAKS:
            self.parts.append(" ")  # blocks must not run together
        if tag in self.SKIP:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in self.BREAKS:
            self.parts.append(" ")
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def _html_to_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    return " ".join("".join(p.parts).split())


def _decode(part: dict) -> str:
    data = part.get("body", {}).get("data", "")
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", "replace")


def _find(part: dict, mime: str) -> str | None:
    if part.get("mimeType") == mime and part.get("body", {}).get("data"):
        return _decode(part)
    for sub in part.get("parts", []):
        found = _find(sub, mime)
        if found is not None:
            return found
    return None


class Google:
    def __init__(self, account: str, credentials: Callable | None = None,
                 calendar_service=None, gmail_service=None):
        self.account = account
        # Looked up at call time, so a test can stand in for google_auth.credentials.
        self._credentials = credentials or (lambda: google_auth.credentials(account))
        self._calendar = calendar_service
        self._gmail = gmail_service

    # Services are built on first use, so importing this never needs a sign-in.
    def _cal(self):
        if self._calendar is None:
            self._calendar = build("calendar", "v3", credentials=self._credentials(),
                                   cache_discovery=False)
        return self._calendar

    def _mail(self):
        if self._gmail is None:
            self._gmail = build("gmail", "v1", credentials=self._credentials(),
                                cache_discovery=False)
        return self._gmail

    def _run(self, fn):
        """Call fn(), mapping Google failures onto our exceptions."""
        try:
            return fn()
        except SignInNeeded as e:
            self._forget_services()
            e.account = self.account
            raise
        except RefreshError as e:
            self._forget_services()
            raise SignInNeeded("Google sign-in expired or revoked", account=self.account) from e
        except HttpError as e:
            if e.resp.status == 401:
                self._forget_services()
                raise SignInNeeded("Google rejected the sign-in", account=self.account) from e
            if e.resp.status in (404, 410):
                raise NotFound(str(e)) from e
            raise

    def _forget_services(self) -> None:
        # Built with credentials that no longer work: build again on next use, so a
        # fresh google_login takes effect without restarting B.O.B.
        self._calendar = self._gmail = None

    def events(self, start: datetime, end: datetime) -> list[Event]:
        resp = self._run(lambda: self._cal().events().list(
            calendarId="primary", timeMin=_rfc3339(start), timeMax=_rfc3339(end),
            singleEvents=True, orderBy="startTime").execute())
        return [_event(i) for i in resp.get("items", [])]

    def add(self, title: str, start: datetime, end: datetime, location: str = "") -> Event:
        body = {"summary": title,
                "start": {"dateTime": _rfc3339(start)},
                "end": {"dateTime": _rfc3339(end)}}
        if location:
            body["location"] = location
        return _event(self._run(lambda: self._cal().events().insert(
            calendarId="primary", body=body).execute()))

    def move(self, event_id: str, start: datetime, end: datetime) -> Event:
        body = {"start": {"dateTime": _rfc3339(start)}, "end": {"dateTime": _rfc3339(end)}}
        return _event(self._run(lambda: self._cal().events().patch(
            calendarId="primary", eventId=event_id, body=body).execute()))

    def get(self, event_id: str) -> Event:
        return _event(self._run(lambda: self._cal().events().get(
            calendarId="primary", eventId=event_id).execute()))

    def delete(self, event_id: str) -> None:
        self._run(lambda: self._cal().events().delete(
            calendarId="primary", eventId=event_id).execute())

    def search(self, query: str, max: int = 5) -> list[Mail]:
        msgs = self._run(lambda: self._mail().users().messages())
        resp = self._run(lambda: msgs.list(userId="me", q=query, maxResults=max).execute())
        out = []
        for ref in resp.get("messages", []):
            m = self._run(lambda ref=ref: msgs.get(
                userId="me", id=ref["id"], format="metadata",
                metadataHeaders=["From", "Subject", "Date"]).execute())
            h = {x["name"].lower(): x["value"] for x in m.get("payload", {}).get("headers", [])}
            out.append(Mail(m.get("id", ref["id"]), h.get("from", ""), h.get("subject", ""),
                            h.get("date", ""), m.get("snippet", "")))
        return out

    def read(self, message_id: str) -> str:
        """Plain-text body (HTML stripped if that's all there is), at most 1,500 chars."""
        msgs = self._run(lambda: self._mail().users().messages())
        m = self._run(lambda: msgs.get(userId="me", id=message_id, format="full").execute())
        payload = m.get("payload", {})
        text = _find(payload, "text/plain")
        if text is None:
            html = _find(payload, "text/html")
            text = _html_to_text(html) if html is not None else ""
        return text[:MAX_BODY]
