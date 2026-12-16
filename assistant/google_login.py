"""One-time Google sign-in per account: uv run python -m assistant.google_login school
(or personal)."""

from __future__ import annotations

import sys

from . import google_auth


def _usage() -> str:
    names = " or ".join(google_auth.ACCOUNTS)
    return (f"Which Google account? Accounts: {', '.join(google_auth.ACCOUNTS)}.\n"
            f"Run: uv run python -m assistant.google_login {names}")


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in google_auth.ACCOUNTS:
        unknown = f"Unknown account {args[0]!r}. " if len(args) == 1 else ""
        raise SystemExit(unknown + _usage())
    account = args[0]
    try:
        google_auth.login(account)
    except FileNotFoundError:
        raise SystemExit(f"No Google client secret found. Put your client_secret.json at "
                         f"{google_auth.client_secret_path()} (see README, Google), then run this again.")
    print(f"Signed in ({account}). Token saved to {google_auth.token_path(account)}")


if __name__ == "__main__":
    main()
