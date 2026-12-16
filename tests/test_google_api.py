"""Tests for the Google sign-in and API wrappers. Never touches the network."""

from __future__ import annotations

import base64
import json
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from google.auth.exceptions import RefreshError
from googleapiclient.errors import HttpError

from assistant import google_auth
from assistant.google_api import Google, NotFound


class Call:
    """One fake API request: .execute() returns the canned result or raises."""

    def __init__(self, result=None, error=None):
        self.result, self.error = result, error

    def execute(self):
        if self.error:
            raise self.error
        return self.result


class FakeResource:
    """Records every method call as (name, kwargs); answers from `results`."""

    def __init__(self, calls, results, path=""):
        self._calls, self._results, self._path = calls, results, path

    def __getattr__(self, name):
        path = f"{self._path}.{name}".lstrip(".")
        if name in ("events", "users", "messages"):
            return lambda: FakeResource(self._calls, self._results, path)
        def method(**kwargs):
            self._calls.append((path, kwargs))
            r = self._results.get(path)
            if isinstance(r, list):  # several gets in a row
                r = r.pop(0)
            return Call(error=r) if isinstance(r, Exception) else Call(result=r)
        return method


def make(results):
    calls = []
    res = FakeResource(calls, results)
    google = Google("school", credentials=lambda: None, calendar_service=res, gmail_service=SimpleNamespace(
        users=lambda: SimpleNamespace(messages=lambda: FakeResource(calls, results, "messages"))))
    return google, calls


def http_error(status):
    return HttpError(SimpleNamespace(status=status, reason="x"), b"{}")


TIMED = {
    "id": "e1", "summary": "Dentist", "location": "Main St",
    "start": {"dateTime": "2026-12-18T15:00:00-05:00"},
    "end": {"dateTime": "2026-12-18T16:00:00-05:00"},
}
ALL_DAY = {"id": "e2", "summary": "Holiday",
           "start": {"date": "2026-12-18"}, "end": {"date": "2026-12-19"}}


def test_events_parses_timed_and_all_day():
    g, _ = make({"events.list": {"items": [TIMED, ALL_DAY]}})
    timed, allday = g.events(datetime(2026, 12, 18, tzinfo=timezone.utc),
                             datetime(2026, 12, 19, tzinfo=timezone.utc))
    assert timed.start.tzinfo is not None and timed.all_day is False
    assert timed.title == "Dentist" and timed.location == "Main St"
    assert allday.all_day is True and allday.start == date(2026, 12, 18)
    assert allday.end == date(2026, 12, 19) and allday.location == ""


def test_events_requests_primary_singleEvents_ordered():
    g, calls = make({"events.list": {"items": []}})
    g.events(datetime(2026, 12, 18, 9, tzinfo=timezone.utc),
             datetime(2026, 12, 18, 17, tzinfo=timezone.utc))
    path, kw = calls[0]
    assert path == "events.list"
    assert kw["calendarId"] == "primary"
    assert kw["singleEvents"] is True and kw["orderBy"] == "startTime"
    assert kw["timeMin"] == "2026-12-18T09:00:00+00:00"
    assert kw["timeMax"] == "2026-12-18T17:00:00+00:00"


def test_events_naive_datetimes_are_local():
    g, calls = make({"events.list": {"items": []}})
    g.events(datetime(2026, 12, 18, 9), datetime(2026, 12, 18, 17))
    assert calls[0][1]["timeMin"] == datetime(2026, 12, 18, 9).astimezone().isoformat()


def test_add_sends_title_times_location():
    g, calls = make({"events.insert": TIMED})
    ev = g.add("Dentist", datetime(2026, 12, 18, 15, tzinfo=timezone.utc),
               datetime(2026, 12, 18, 16, tzinfo=timezone.utc), location="Main St")
    path, kw = calls[0]
    assert path == "events.insert" and kw["calendarId"] == "primary"
    assert kw["body"]["summary"] == "Dentist"
    assert kw["body"]["location"] == "Main St"
    assert kw["body"]["start"]["dateTime"] == "2026-12-18T15:00:00+00:00"
    assert kw["body"]["end"]["dateTime"] == "2026-12-18T16:00:00+00:00"
    assert ev.id == "e1"


def test_move_patches_only_times():
    g, calls = make({"events.patch": TIMED})
    g.move("e1", datetime(2026, 12, 18, 16, tzinfo=timezone.utc),
           datetime(2026, 12, 18, 17, tzinfo=timezone.utc))
    path, kw = calls[0]
    assert path == "events.patch" and kw["eventId"] == "e1"
    assert set(kw["body"]) == {"start", "end"}


def test_delete_404_raises_NotFound():
    g, _ = make({"events.delete": http_error(404)})
    with pytest.raises(NotFound):
        g.delete("nope")


def test_get_410_raises_NotFound():
    g, _ = make({"events.get": http_error(410)})
    with pytest.raises(NotFound):
        g.get("gone")


def test_refresh_error_from_api_raises_SignInNeeded():
    def bad():
        raise RefreshError("revoked")
    g = Google("personal", credentials=bad, calendar_service=None, gmail_service=None)
    with pytest.raises(google_auth.SignInNeeded) as exc:
        g.events(datetime.now(timezone.utc), datetime.now(timezone.utc))
    assert exc.value.account == "personal"


def test_missing_token_inside_google_names_its_account():
    def creds():
        raise google_auth.SignInNeeded("no Google token saved")
    with pytest.raises(google_auth.SignInNeeded) as exc:
        Google("school", credentials=creds).events(datetime.now(timezone.utc), datetime.now(timezone.utc))
    assert exc.value.account == "school"


def test_401_names_the_google_objects_account():
    g = Google("school", credentials=lambda: None,
               calendar_service=FakeResource([], {"events.list": http_error(401)}))
    with pytest.raises(google_auth.SignInNeeded) as exc:
        g.events(datetime.now(timezone.utc), datetime.now(timezone.utc))
    assert exc.value.account == "school"


def test_default_credentials_are_the_accounts_own(cfg, monkeypatch):
    seen = []
    monkeypatch.setattr(google_auth, "credentials", lambda account: seen.append(account))
    monkeypatch.setattr("assistant.google_api.build",
                        lambda *a, **k: FakeResource([], {"events.list": {"items": []}}))
    now = datetime.now(timezone.utc)
    Google("personal").events(now, now)
    assert seen == ["personal"]


def test_search_returns_sender_subject_snippet():
    meta = {"id": "m1", "snippet": "Hello there",
            "payload": {"headers": [{"name": "From", "value": "Ann <a@x.com>"},
                                    {"name": "Subject", "value": "Hi"},
                                    {"name": "Date", "value": "Wed, 16 Dec 2026 10:00:00 -0500"}]}}
    g, calls = make({"messages.list": {"messages": [{"id": "m1"}]}, "messages.get": meta})
    mails = g.search("from:ann")
    assert calls[0][1]["q"] == "from:ann" and calls[0][1]["maxResults"] == 5
    assert calls[0][1]["userId"] == "me"
    assert calls[1][1]["format"] == "metadata" and calls[1][1]["id"] == "m1"
    m = mails[0]
    assert (m.id, m.sender, m.subject, m.snippet) == ("m1", "Ann <a@x.com>", "Hi", "Hello there")
    assert "2026" in m.date


def test_search_no_results():
    g, _ = make({"messages.list": {"resultSizeEstimate": 0}})
    assert g.search("zzz") == []


def b64(text):
    return base64.urlsafe_b64encode(text.encode()).decode()


def test_read_prefers_text_plain_and_trims():
    msg = {"payload": {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/html", "body": {"data": b64("<p>HTML</p>")}},
        {"mimeType": "text/plain", "body": {"data": b64("a" * 3000)}}]}}
    g, calls = make({"messages.get": msg})
    out = g.read("m1")
    assert len(out) <= 1500 and out.startswith("aaa")
    assert calls[0][1]["format"] == "full"


def test_read_html_only_is_stripped_to_text():
    msg = {"payload": {"mimeType": "text/html", "body": {"data": b64("<p>Hi <b>Sero</b></p>")}}}
    g, _ = make({"messages.get": msg})
    assert g.read("m1") == "Hi Sero"


def test_read_html_drops_script_and_style():
    msg = {"payload": {"mimeType": "text/html", "body": {
        "data": b64("<style>p{}</style><script>evil()</script><p>Hi</p>")}}}
    g, _ = make({"messages.get": msg})
    assert g.read("m1") == "Hi"


def test_read_404_raises_NotFound():
    g, _ = make({"messages.get": http_error(404)})
    with pytest.raises(NotFound):
        g.read("m1")


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("VA_CONFIG_DIR", str(tmp_path))
    return tmp_path


def test_missing_token_raises_SignInNeeded(cfg):
    with pytest.raises(google_auth.SignInNeeded) as exc:
        google_auth.credentials("personal")
    assert exc.value.account == "personal"


def _token(scopes):
    return json.dumps({
        "token": "old", "refresh_token": "r", "client_id": "c", "client_secret": "s",
        "token_uri": "https://oauth2.googleapis.com/token",
        "scopes": scopes, "expiry": "2020-01-01T00:00:00Z"})


def test_refresh_error_raises_SignInNeeded(cfg, monkeypatch):
    (cfg / "google_token_school.json").write_text(_token(google_auth.ACCOUNTS["school"].scopes))
    def boom(self, request):
        raise RefreshError("revoked")
    monkeypatch.setattr("google.oauth2.credentials.Credentials.refresh", boom)
    with pytest.raises(google_auth.SignInNeeded) as exc:
        google_auth.credentials("school")
    assert exc.value.account == "school"


def test_valid_token_refreshed_and_saved_mode_600(cfg, monkeypatch):
    path = cfg / "google_token_personal.json"
    path.write_text(_token(google_auth.ACCOUNTS["personal"].scopes))
    def ok(self, request):
        self.token = "new"
    monkeypatch.setattr("google.oauth2.credentials.Credentials.refresh", ok)
    creds = google_auth.credentials("personal")
    assert creds.token == "new"
    assert json.loads(path.read_text())["token"] == "new"
    assert path.stat().st_mode & 0o777 == 0o600


GMAIL = "https://www.googleapis.com/auth/gmail.readonly"
CAL = "https://www.googleapis.com/auth/calendar.events"


def test_accounts_and_scopes_exact():
    assert list(google_auth.ACCOUNTS) == ["school", "personal"]
    assert google_auth.ACCOUNTS["school"].scopes == [GMAIL, CAL]
    assert google_auth.ACCOUNTS["personal"].scopes == [CAL]  # never email
    assert google_auth.ACCOUNTS["school"].email is True
    assert google_auth.ACCOUNTS["personal"].email is False


def test_token_file_per_account(cfg):
    assert google_auth.token_path("school") == cfg / "google_token_school.json"
    assert google_auth.token_path("personal") == cfg / "google_token_personal.json"
    assert google_auth.client_secret_path() == cfg / "client_secret.json"


def test_one_accounts_token_does_not_sign_in_the_other(cfg):
    (cfg / "google_token_school.json").write_text(_token(google_auth.ACCOUNTS["school"].scopes))
    with pytest.raises(google_auth.SignInNeeded):
        google_auth.credentials("personal")


class FakeFlow:
    made = []

    def __init__(self, scopes):
        self.scopes = scopes
        self.kwargs = None

    @classmethod
    def from_client_secrets_file(cls, path, scopes):
        flow = cls(list(scopes))
        cls.made.append(flow)
        return flow

    def run_local_server(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(to_json=lambda: json.dumps({"token": "t", "scopes": self.scopes}))


@pytest.mark.parametrize("account,scopes", [("school", [GMAIL, CAL]), ("personal", [CAL])])
def test_login_requests_only_that_accounts_scopes(cfg, monkeypatch, account, scopes):
    (cfg / "client_secret.json").write_text("{}")
    FakeFlow.made = []
    monkeypatch.setattr(google_auth, "InstalledAppFlow", FakeFlow)
    google_auth.login(account)
    assert FakeFlow.made[0].scopes == scopes
    path = cfg / f"google_token_{account}.json"
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_text())["scopes"] == scopes
    other = "personal" if account == "school" else "school"
    assert not (cfg / f"google_token_{other}.json").exists()


def test_login_unknown_account_raises(cfg):
    with pytest.raises(KeyError):
        google_auth.login("work")


@pytest.mark.parametrize("html", [
    "<p>Hi</p><p>there</p>", "<div>Hi</div><div>there</div>", "Hi<br>there",
    "<table><tr><td>Hi</td><td>there</td></tr></table>", "<ul><li>Hi</li><li>there</li></ul>",
    "<h1>Hi</h1><h2>there</h2>"])
def test_read_html_blocks_do_not_run_together(html):
    msg = {"payload": {"mimeType": "text/html", "body": {"data": b64(html)}}}
    g, _ = make({"messages.get": msg})
    assert g.read("m1") == "Hi there"


def test_get_cancelled_event_raises_NotFound():
    g, _ = make({"events.get": {"id": "e1", "status": "cancelled"}})
    with pytest.raises(NotFound):
        g.get("e1")


def test_move_event_without_start_raises_NotFound():
    g, _ = make({"events.patch": {"id": "e1", "status": "cancelled"}})
    with pytest.raises(NotFound):
        g.move("e1", datetime(2026, 12, 18, 16, tzinfo=timezone.utc),
               datetime(2026, 12, 18, 17, tzinfo=timezone.utc))


@pytest.fixture
def new_york(monkeypatch):
    import time
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_timed_events_convert_to_local_time(new_york):
    item = {**TIMED, "start": {"dateTime": "2026-12-18T15:00:00+09:00"},
            "end": {"dateTime": "2026-12-18T16:00:00+09:00"}}
    g, _ = make({"events.get": item})
    ev = g.get("e1")
    assert (ev.start.hour, ev.start.day) == (1, 18)  # 06:00 UTC is 01:00 in New York
    assert ev.start.utcoffset() == datetime(2026, 12, 18).astimezone().utcoffset()


def _fresh_build_setup(monkeypatch, first_error):
    """build() hands out a service per credentials; the first one fails with first_error."""
    creds_made = []

    def credentials():
        creds_made.append(f"creds{len(creds_made) + 1}")
        return creds_made[-1]

    built = []

    def fake_build(name, version, credentials, cache_discovery):
        built.append(credentials)
        result = first_error if credentials == "creds1" else {"items": []}
        return FakeResource([], {"events.list": result})

    monkeypatch.setattr("assistant.google_api.build", fake_build)
    return Google("school", credentials=credentials), built


@pytest.mark.parametrize("error", [RefreshError("revoked"), http_error(401)])
def test_after_sign_in_lapses_next_call_uses_fresh_credentials(monkeypatch, error):
    g, built = _fresh_build_setup(monkeypatch, error)
    now = datetime.now(timezone.utc)
    with pytest.raises(google_auth.SignInNeeded):
        g.events(now, now)
    # The user re-runs google_login; the running app picks up the new token.
    assert g.events(now, now) == []
    assert built == ["creds1", "creds2"]


def test_google_login_without_client_secret_says_where_to_put_it(cfg, capsys):
    from assistant import google_login
    with pytest.raises(SystemExit) as exc:
        google_login.main(["school"])
    assert exc.value.code != 0
    msg = str(exc.value.code)
    assert str(google_auth.client_secret_path()) in msg and "Traceback" not in msg


@pytest.mark.parametrize("argv", [[], ["work"], ["school", "personal"]])
def test_google_login_without_a_known_account_lists_the_names(cfg, argv):
    from assistant import google_login
    with pytest.raises(SystemExit) as exc:
        google_login.main(argv)
    msg = str(exc.value.code)
    assert exc.value.code != 0
    assert "school" in msg and "personal" in msg and "Traceback" not in msg
    assert list(cfg.iterdir()) == []


def test_google_login_signs_in_the_named_account(cfg, monkeypatch, capsys):
    from assistant import google_login
    seen = []
    monkeypatch.setattr(google_auth, "login", seen.append)
    google_login.main(["personal"])
    assert seen == ["personal"]
    assert "google_token_personal.json" in capsys.readouterr().out
