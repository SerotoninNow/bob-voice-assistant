"""One-time Google sign-in: uv run python -m assistant.google_login"""

from __future__ import annotations

from . import google_auth


def main() -> None:
    google_auth.login()
    print(f"Signed in. Token saved to {google_auth.token_path()}")


if __name__ == "__main__":
    main()
