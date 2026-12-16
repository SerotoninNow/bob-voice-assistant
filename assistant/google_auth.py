"""Google sign-in: the accounts, where their credentials live, loading them, and login.

Two accounts, defined here and nowhere else: school (email and calendar) and
personal (calendar only). Credentials stay outside the repo, in ~/.config/bob/
(or VA_CONFIG_DIR): client_secret.json (from Google Cloud, shared by both) and
one token per account, google_token_<account>.json (written by login, mode 600).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

GMAIL_READONLY = "https://www.googleapis.com/auth/gmail.readonly"
CALENDAR_EVENTS = "https://www.googleapis.com/auth/calendar.events"


@dataclass(frozen=True)
class Account:
    name: str
    scopes: list[str]

    @property
    def email(self) -> bool:
        return GMAIL_READONLY in self.scopes


ACCOUNTS: dict[str, Account] = {
    "school": Account("school", [GMAIL_READONLY, CALENDAR_EVENTS]),
    "personal": Account("personal", [CALENDAR_EVENTS]),
}
DEFAULT_CALENDAR = "personal"  # where new events go; VA_DEFAULT_CALENDAR overrides

CONFIG_DIR = Path.home() / ".config" / "bob"  # default; see config_dir()


class SignInNeeded(Exception):
    """An account's Google token is missing, expired or revoked: sign in again."""

    def __init__(self, *args, account: str | None = None):
        super().__init__(*args)
        self.account = account


def config_dir() -> Path:
    # Read at call time so tests (and the user) can redirect it.
    override = os.environ.get("VA_CONFIG_DIR")
    return Path(override).expanduser() if override else CONFIG_DIR


def token_path(account: str) -> Path:
    return config_dir() / f"google_token_{ACCOUNTS[account].name}.json"


def client_secret_path() -> Path:
    return config_dir() / "client_secret.json"


def _save(account: str, creds: Credentials) -> None:
    path = token_path(account)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)  # tighten before the token goes in
    path.write_text(creds.to_json())


def credentials(account: str) -> Credentials:
    """Load an account's saved token, refreshing and re-saving it when it has expired."""
    path = token_path(account)
    if not path.exists():
        raise SignInNeeded("no Google token saved", account=account)
    try:
        creds = Credentials.from_authorized_user_file(str(path), ACCOUNTS[account].scopes)
    except (ValueError, KeyError) as e:
        raise SignInNeeded("Google token file is unreadable", account=account) from e
    if creds.valid:
        return creds
    if not creds.refresh_token:
        raise SignInNeeded("Google token cannot be refreshed", account=account)
    try:
        creds.refresh(Request())
    except RefreshError as e:
        raise SignInNeeded("Google token expired or revoked", account=account) from e
    _save(account, creds)
    return creds


def login(account: str) -> None:
    """Open the browser for Google consent for one account and save its token (mode 600).

    Asks only for that account's scopes. The account chooser is always shown, so
    the browser's current Google account isn't picked silently.
    """
    scopes = ACCOUNTS[account].scopes  # KeyError for an unknown account
    secret = client_secret_path()
    if not secret.exists():
        raise FileNotFoundError(f"Put your Google client_secret.json at {secret}")
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), scopes)
    _save(account, flow.run_local_server(port=0, prompt="select_account consent"))
