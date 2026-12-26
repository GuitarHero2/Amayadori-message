"""In-app & client-friendly Gmail OAuth2 loopback manager (strictly gmail.readonly)."""

from __future__ import annotations

import json
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from amayadori_messages.config import Settings
from amayadori_messages.connectors.gmail import GMAIL_READONLY_SCOPES
from amayadori_messages.repository import MessageRepository
from amayadori_messages.security import constant_time_equals, read_secret_file, write_secret_file

_STATE_TTL_SECONDS = 600


@dataclass
class PendingOAuth:
    state: str
    code_verifier: str | None
    redirect_uri: str
    credentials_path: Path
    display_name: str
    expected_account_id: str | None
    expires_at: float


class GmailOAuthManager:
    """Tracks short-lived PKCE/CSRF OAuth flows started via /api/v1/accounts/oauth/gmail/start."""

    def __init__(self, settings: Settings, repo: MessageRepository) -> None:
        self.settings = settings
        self.repo = repo
        self._pending: dict[str, PendingOAuth] = {}
        self._lock = threading.Lock()

    def _prune_expired(self) -> None:
        now = time.monotonic()
        expired = [k for k, v in self._pending.items() if v.expires_at <= now]
        for k in expired:
            self._pending.pop(k, None)

    def resolve_credentials_path(self, account_id: str | None = None) -> Path:
        if account_id:
            acc = self.repo.get_account_raw(account_id)
            if acc and acc.get("credentials_path"):
                p = Path(acc["credentials_path"])
                if p.exists():
                    return p
        default_p = self.settings.resolve_path(self.settings.gmail_default_credentials_path)
        if default_p.exists():
            return default_p
        raise FileNotFoundError(
            f"OAuth credentials file not found at {default_p}. Place your Google Desktop OAuth JSON there first."
        )

    def build_redirect_uri(self, request_scheme: str, request_hostname: str | None, request_port: int | None) -> str:
        # Restrict callback redirect strictly to loopback hosts so Desktop OAuth always matches cleanly.
        host = (request_hostname or "").lower()
        if host in {"127.0.0.1", "localhost"}:
            port = request_port or self.settings.port
            scheme = "https" if request_scheme == "https" else "http"
            return f"{scheme}://{host}:{port}/api/v1/accounts/oauth/gmail/callback"
        return f"http://127.0.0.1:{self.settings.port}/api/v1/accounts/oauth/gmail/callback"

    def start_flow(
        self,
        *,
        redirect_uri: str,
        display_name: str = "",
        account_id: str | None = None,
    ) -> dict[str, Any]:
        from google_auth_oauthlib.flow import Flow

        creds_path = self.resolve_credentials_path(account_id)
        client_config = json.loads(read_secret_file(creds_path, secrets_key=self.settings.secrets_key))
        state = secrets.token_urlsafe(32)

        flow = Flow.from_client_config(
            client_config,
            scopes=GMAIL_READONLY_SCOPES,
            redirect_uri=redirect_uri,
            autogenerate_code_verifier=True,
        )
        auth_url, _ = flow.authorization_url(
            access_type="offline",
            prompt="consent",
            state=state,
            include_granted_scopes="false",
        )

        with self._lock:
            self._prune_expired()
            self._pending[state] = PendingOAuth(
                state=state,
                code_verifier=getattr(flow, "code_verifier", None),
                redirect_uri=redirect_uri,
                credentials_path=creds_path,
                display_name=display_name.strip(),
                expected_account_id=account_id,
                expires_at=time.monotonic() + _STATE_TTL_SECONDS,
            )

        return {
            "auth_url": auth_url,
            "state": state,
            "redirect_uri": redirect_uri,
            "expires_in": _STATE_TTL_SECONDS,
        }

    def pop_pending(self, state: str) -> PendingOAuth | None:
        with self._lock:
            self._prune_expired()
            matched_key = None
            for k in self._pending:
                if constant_time_equals(k, state or ""):
                    matched_key = k
                    break
            return self._pending.pop(matched_key, None) if matched_key is not None else None

    def complete_flow(self, *, state: str, code: str) -> dict[str, Any]:
        from google_auth_oauthlib.flow import Flow
        from googleapiclient.discovery import build

        pending = self.pop_pending(state)
        if pending is None:
            raise ValueError("Invalid or expired OAuth session. Please start authorization again from Settings.")

        client_config = json.loads(read_secret_file(pending.credentials_path, secrets_key=self.settings.secrets_key))
        flow = Flow.from_client_config(
            client_config,
            scopes=GMAIL_READONLY_SCOPES,
            redirect_uri=pending.redirect_uri,
            code_verifier=pending.code_verifier,
            autogenerate_code_verifier=False,
        )
        flow.fetch_token(code=code)
        creds = flow.credentials

        service = build("gmail", "v1", credentials=creds, cache_discovery=False)
        profile = service.users().getProfile(userId="me").execute()
        email = (profile.get("emailAddress") or "").strip().lower()
        if not email:
            raise RuntimeError("Google did not return an email address for the authorized account.")

        # Reuse existing token path when re-authorizing an already registered account.
        existing_by_email = None
        for acc in self.repo.list_accounts():
            if acc.email.lower() == email:
                existing_by_email = self.repo.get_account_raw(acc.id)
                break

        if pending.expected_account_id:
            expected_acc = self.repo.get_account_raw(pending.expected_account_id)
            if expected_acc and expected_acc["email"].lower() != email:
                raise ValueError(
                    f"Signed in as {email}, expected {expected_acc['email']}. Please select the matching Google account."
                )

        if existing_by_email and existing_by_email.get("token_path"):
            token_path = Path(existing_by_email["token_path"])
        else:
            safe_slug = "".join(ch if ch.isalnum() else "_" for ch in email).strip("_")
            token_path = self.settings.secrets_dir / f"gmail_token_{safe_slug}.json"

        write_secret_file(
            token_path,
            creds.to_json(),
            backend=self.settings.secrets_backend,
            secrets_key=self.settings.secrets_key,
        )

        if existing_by_email:
            updated = self.repo.update_account_credentials(
                existing_by_email["id"],
                credentials_path=str(pending.credentials_path),
                token_path=str(token_path),
            )
            acc_id = updated.id if updated else existing_by_email["id"]
            reauthorized = True
        else:
            created = self.repo.ensure_account(
                email=email,
                provider="gmail",
                display_name=pending.display_name or email.split("@", 1)[0],
                credentials_path=str(pending.credentials_path),
                token_path=str(token_path),
                enabled=True,
            )
            acc_id = created.id
            reauthorized = False

        return {
            "account_id": acc_id,
            "email": email,
            "reauthorized": reauthorized,
            "messages_total": profile.get("messagesTotal"),
        }
