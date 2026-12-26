"""Official Gmail API connector (strictly gmail.readonly) with history.list & polite pacing."""

from __future__ import annotations

import base64
import json
import logging
import random
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from amayadori_messages.connectors import (
    BackfillBatchResult,
    FetchedRawMessage,
    IncrementalSyncResult,
    LabelUpdate,
)
from amayadori_messages.security import read_secret_file, write_secret_file

logger = logging.getLogger("amayadori_messages.gmail")

GMAIL_READONLY_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

# Current documented Gmail API quota unit costs
_COST_HISTORY_LIST = 2
_COST_MESSAGES_LIST = 5
_COST_MESSAGES_GET_MINIMAL = 20
_COST_MESSAGES_GET_RAW = 60
_COST_PROFILE = 1

T = TypeVar("T")


class UnitRateLimiter:
    """Thread-safe token-bucket rate limiter keeping Gmail calls politely under quota."""

    def __init__(self, max_units_per_min: int = 4800) -> None:
        self.capacity = float(max(max_units_per_min, 120))
        self.refill_per_sec = self.capacity / 60.0
        self._tokens = self.capacity
        self._last = time.monotonic()
        self._lock = threading.Lock()

    def consume(self, units: int) -> None:
        need = float(max(units, 1))
        while True:
            with self._lock:
                now = time.monotonic()
                elapsed = max(0.0, now - self._last)
                self._last = now
                self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_per_sec)
                if self._tokens >= need:
                    self._tokens -= need
                    return
                wait_sec = (need - self._tokens) / self.refill_per_sec
            time.sleep(min(wait_sec, 5.0))


def _is_retryable_http_error(exc: Exception) -> bool:
    status = getattr(getattr(exc, "resp", None), "status", None)
    if status in {429, 500, 502, 503, 504}:
        return True
    if status == 403:
        content = str(getattr(exc, "content", "") or exc).lower()
        return any(k in content for k in ("ratelimitexceeded", "userratelimitexceeded", "quota"))
    return False


def _http_status(exc: Exception) -> int | None:
    return getattr(getattr(exc, "resp", None), "status", None)


class GmailConnector:
    provider = "gmail"

    def __init__(
        self,
        *,
        secrets_backend: str = "dpapi",
        secrets_key: str = "",
        max_units_per_min: int = 4800,
        service_factory: Callable[[dict[str, Any]], Any] | None = None,
    ) -> None:
        self.secrets_backend = secrets_backend
        self.secrets_key = secrets_key
        self.max_units_per_min = max_units_per_min
        self._service_factory = service_factory
        self._limiters: dict[str, UnitRateLimiter] = {}

    def _limiter(self, account_id: str) -> UnitRateLimiter:
        lim = self._limiters.get(account_id)
        if lim is None:
            lim = UnitRateLimiter(self.max_units_per_min)
            self._limiters[account_id] = lim
        return lim

    def _call(self, account_id: str, units: int, fn: Callable[[], T], max_attempts: int = 5) -> T:
        limiter = self._limiter(account_id)
        delay = 1.0
        for attempt in range(1, max_attempts + 1):
            limiter.consume(units)
            try:
                return fn()
            except Exception as exc:
                if attempt >= max_attempts or not _is_retryable_http_error(exc):
                    raise
                sleep_for = delay + random.uniform(0.0, 0.5)
                logger.warning("Gmail API rate/transient error (attempt %d/%d), sleeping %.1fs: %s", attempt, max_attempts, sleep_for, exc)
                time.sleep(sleep_for)
                delay = min(delay * 2.0, 32.0)
        raise RuntimeError("Unreachable")

    def _build_service(self, account: dict[str, Any]) -> Any:
        if self._service_factory is not None:
            return self._service_factory(account)

        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        token_path = Path(account["token_path"])
        if not token_path.exists():
            raise FileNotFoundError(f"Gmail token file missing: {token_path}")

        token_data = json.loads(read_secret_file(token_path, secrets_key=self.secrets_key))
        creds = Credentials.from_authorized_user_info(token_data, GMAIL_READONLY_SCOPES)
        if not creds.valid and creds.refresh_token:
            creds.refresh(Request())
            write_secret_file(token_path, creds.to_json(), backend=self.secrets_backend, secrets_key=self.secrets_key)
        return build("gmail", "v1", credentials=creds, cache_discovery=False)

    def get_profile(self, account: dict[str, Any]) -> dict[str, Any]:
        service = self._build_service(account)
        return self._call(
            account["id"],
            _COST_PROFILE,
            lambda: service.users().getProfile(userId="me").execute(),
        )

    def _fetch_raw_message(self, service: Any, account_id: str, msg_id: str) -> FetchedRawMessage | None:
        try:
            msg = self._call(
                account_id,
                _COST_MESSAGES_GET_RAW,
                lambda: service.users().messages().get(userId="me", id=msg_id, format="raw").execute(),
            )
        except Exception as exc:
            if _http_status(exc) == 404:
                # Message was permanently deleted between listing and fetching.
                return None
            raise
        raw_b64 = msg.get("raw") or ""
        if not raw_b64:
            return None
        raw_bytes = base64.urlsafe_b64decode(raw_b64 + "=" * (-len(raw_b64) % 4))
        internal_ms = msg.get("internalDate")
        try:
            internal_int = int(internal_ms) if internal_ms is not None else None
        except (TypeError, ValueError):
            internal_int = None
        return FetchedRawMessage(
            provider_message_id=msg["id"],
            thread_id=msg.get("threadId") or msg["id"],
            raw_bytes=raw_bytes,
            gmail_labels=list(msg.get("labelIds") or []),
            snippet_hint=msg.get("snippet") or "",
            internal_date_ms=internal_int,
            size_estimate=int(msg.get("sizeEstimate") or len(raw_bytes)),
        )

    def sync_incremental(
        self,
        *,
        account: dict[str, Any],
        existing_ids: set[str],
    ) -> IncrementalSyncResult:
        service = self._build_service(account)
        account_id = account["id"]
        start_history_id = account.get("history_id")

        if not start_history_id:
            profile = self._call(account_id, _COST_PROFILE, lambda: service.users().getProfile(userId="me").execute())
            return IncrementalSyncResult(
                new_history_id=str(profile.get("historyId") or ""),
                total_messages_estimate=profile.get("messagesTotal"),
            )

        page_token: str | None = None
        added_ids: list[str] = []
        label_changed_ids: set[str] = set()
        latest_history_id = str(start_history_id)

        try:
            while True:
                def _list_history(pt: str | None = page_token) -> dict[str, Any]:
                    kwargs: dict[str, Any] = {
                        "userId": "me",
                        "startHistoryId": str(start_history_id),
                        "historyTypes": ["messageAdded", "labelAdded", "labelRemoved"],
                    }
                    if pt:
                        kwargs["pageToken"] = pt
                    return service.users().history().list(**kwargs).execute()

                resp = self._call(account_id, _COST_HISTORY_LIST, _list_history)
                if resp.get("historyId"):
                    latest_history_id = str(resp["historyId"])
                for entry in resp.get("history") or []:
                    for item in entry.get("messagesAdded") or []:
                        mid = (item.get("message") or {}).get("id")
                        if mid and mid not in added_ids:
                            added_ids.append(mid)
                    for item in entry.get("labelsAdded") or []:
                        mid = (item.get("message") or {}).get("id")
                        if mid:
                            label_changed_ids.add(mid)
                    for item in entry.get("labelsRemoved") or []:
                        mid = (item.get("message") or {}).get("id")
                        if mid:
                            label_changed_ids.add(mid)
                page_token = resp.get("nextPageToken")
                if not page_token:
                    break
        except Exception as exc:
            if _http_status(exc) == 404:
                # History cursor expired (>~7-30 days offline); refresh profile and fallback.
                profile = self._call(account_id, _COST_PROFILE, lambda: service.users().getProfile(userId="me").execute())
                return IncrementalSyncResult(
                    new_history_id=str(profile.get("historyId") or ""),
                    history_expired=True,
                    total_messages_estimate=profile.get("messagesTotal"),
                )
            raise

        new_messages: list[FetchedRawMessage] = []
        for mid in added_ids:
            if mid in existing_ids:
                label_changed_ids.add(mid)
                continue
            fetched = self._fetch_raw_message(service, account_id, mid)
            if fetched is not None:
                new_messages.append(fetched)
                label_changed_ids.discard(mid)

        label_updates: list[LabelUpdate] = []
        for mid in sorted(label_changed_ids):
            if mid not in existing_ids:
                continue
            try:
                meta = self._call(
                    account_id,
                    _COST_MESSAGES_GET_MINIMAL,
                    lambda m=mid: service.users().messages().get(userId="me", id=m, format="minimal").execute(),
                )
                label_updates.append(
                    LabelUpdate(
                        provider_message_id=mid,
                        gmail_labels=list(meta.get("labelIds") or []),
                    )
                )
            except Exception as exc:
                if _http_status(exc) == 404:
                    continue
                raise

        return IncrementalSyncResult(
            new_messages=new_messages,
            label_updates=label_updates,
            new_history_id=latest_history_id,
        )

    def sync_backfill_batch(
        self,
        *,
        account: dict[str, Any],
        existing_ids: set[str],
        batch_size: int = 25,
    ) -> BackfillBatchResult:
        service = self._build_service(account)
        account_id = account["id"]

        initial_history_id: str | None = None
        total_est: int | None = account.get("total_messages_estimate")
        if not account.get("history_id"):
            profile = self._call(account_id, _COST_PROFILE, lambda: service.users().getProfile(userId="me").execute())
            initial_history_id = str(profile.get("historyId") or "") or None
            total_est = profile.get("messagesTotal")

        def _list_page() -> dict[str, Any]:
            kwargs: dict[str, Any] = {
                "userId": "me",
                "maxResults": max(1, min(batch_size, 100)),
                "includeSpamTrash": False,
            }
            if account.get("backfill_page_token"):
                kwargs["pageToken"] = account["backfill_page_token"]
            return service.users().messages().list(**kwargs).execute()

        listed = self._call(account_id, _COST_MESSAGES_LIST, _list_page)
        refs = listed.get("messages") or []
        next_page_token = listed.get("nextPageToken")

        messages: list[FetchedRawMessage] = []
        for ref in refs:
            mid = ref.get("id")
            if not mid or mid in existing_ids:
                continue
            fetched = self._fetch_raw_message(service, account_id, mid)
            if fetched is not None:
                messages.append(fetched)

        return BackfillBatchResult(
            messages=messages,
            next_page_token=next_page_token,
            done=(next_page_token is None),
            initial_history_id=initial_history_id,
            total_messages_estimate=total_est,
        )
