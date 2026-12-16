"""Google sign-in: where the credentials live, loading them, and the one-time login.

Credentials stay outside the repo, in ~/.config/bob/ (or VA_CONFIG_DIR):
client_secret.json (from Google Cloud) and google_token.json (written by login).
"""

from __future__ import annotations

import os
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/calendar.events",
]

CONFIG_DIR = Path.home() / ".config" / "bob"  # default; see config_dir()


class SignInNeeded(Exception):
    """The Google token is missing, expired or revoked: the user must sign in again."""


def config_dir() -> Path:
    # Read at call time so tests (and the user) can redirect it.
    override = os.environ.get("VA_CONFIG_DIR")
    return Path(override).expanduser() if override else CONFIG_DIR


def token_path() -> Path:
    return config_dir() / "google_token.json"


def client_secret_path() -> Path:
    return config_dir() / "client_secret.json"


def _save(creds: Credentials) -> None:
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600, exist_ok=True)
    path.chmod(0o600)  # tighten before the token goes in
    path.write_text(creds.to_json())


def credentials() -> Credentials:
    """Load the saved token, refreshing and re-saving it when it has expired."""
    path = token_path()
    if not path.exists():
        raise SignInNeeded("no Google token saved")
    try:
        creds = Credentials.from_authorized_user_file(str(path), SCOPES)
    except (ValueError, KeyError) as e:
        raise SignInNeeded("Google token file is unreadable") from e
    if creds.valid:
        return creds
    if not creds.refresh_token:
        raise SignInNeeded("Google token cannot be refreshed")
    try:
        creds.refresh(Request())
    except RefreshError as e:
        raise SignInNeeded("Google token expired or revoked") from e
    _save(creds)
    return creds


def login() -> None:
    """Open the browser for Google consent and save the token (mode 600)."""
    secret = client_secret_path()
    if not secret.exists():
        raise FileNotFoundError(f"Put your Google client_secret.json at {secret}")
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES)
    _save(flow.run_local_server(port=0))
