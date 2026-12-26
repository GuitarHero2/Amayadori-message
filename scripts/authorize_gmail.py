"""Add or re-authorize a Gmail account (strictly read-only gmail.readonly scope).

Usage:
    .\\.venv\\Scripts\\python.exe scripts\\authorize_gmail.py
    .\\.venv\\Scripts\\python.exe scripts\\authorize_gmail.py --credentials data\\secrets\\gmail_credentials.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from amayadori_messages.config import get_settings  # noqa: E402
from amayadori_messages.connectors.gmail import GMAIL_READONLY_SCOPES  # noqa: E402
from amayadori_messages.db import Database  # noqa: E402
from amayadori_messages.repository import MessageRepository  # noqa: E402
from amayadori_messages.security import read_secret_file, write_secret_file  # noqa: E402
from amayadori_messages.storage import BlobStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Authorize a Gmail account for read-only syncing.")
    parser.add_argument("--credentials", type=Path, default=None, help="Path to Google Desktop OAuth client JSON.")
    parser.add_argument("--display-name", type=str, default="", help="Friendly label for this account.")
    args = parser.parse_args()

    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    settings = get_settings()
    creds_path = (args.credentials or settings.resolve_path(settings.gmail_default_credentials_path)).resolve()
    if not creds_path.exists():
        print(f"OAuth credentials file not found: {creds_path}")
        return 1

    client_config = json.loads(read_secret_file(creds_path, secrets_key=settings.secrets_key))
    flow = InstalledAppFlow.from_client_config(client_config, GMAIL_READONLY_SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent")

    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    profile = service.users().getProfile(userId="me").execute()
    email = (profile.get("emailAddress") or "").strip().lower()
    if not email:
        print("Could not determine Gmail address from profile.")
        return 1

    safe_slug = "".join(ch if ch.isalnum() else "_" for ch in email).strip("_")
    token_path = settings.secrets_dir / f"gmail_token_{safe_slug}.json"
    write_secret_file(token_path, creds.to_json(), backend=settings.secrets_backend, secrets_key=settings.secrets_key)

    db = Database(settings.db_path)
    blobs = BlobStore(settings.raw_dir, settings.attachments_dir)
    repo = MessageRepository(db, blobs)
    acc = repo.ensure_account(
        email=email,
        provider="gmail",
        display_name=args.display_name or email.split("@", 1)[0],
        credentials_path=str(creds_path),
        token_path=str(token_path),
        enabled=True,
    )
    print(f"Authorized {acc.email} (messagesTotal={profile.get('messagesTotal')}).")
    print(f"Token saved securely to: {token_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
