"""One-time Google sign-in: uv run python -m assistant.google_login"""

from __future__ import annotations

from . import google_auth


def main() -> None:
    try:
        google_auth.login()
    except FileNotFoundError:
        raise SystemExit(f"No Google client secret found. Put your client_secret.json at "
                         f"{google_auth.client_secret_path()} (see README, Google), then run this again.")
    print(f"Signed in. Token saved to {google_auth.token_path()}")


if __name__ == "__main__":
    main()
