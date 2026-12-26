"""Background sync coordinator: periodic history.list polling + gentle resumable backfill."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from amayadori_messages.connectors import MailConnector
from amayadori_messages.events import EventBroker
from amayadori_messages.repository import MessageRepository

logger = logging.getLogger("amayadori_messages.sync")


class SyncService:
    def __init__(
        self,
        *,
        repo: MessageRepository,
        connector: MailConnector,
        events: EventBroker,
        interval_seconds: int = 45,
        backfill_batch_size: int = 25,
        enabled: bool = True,
    ) -> None:
        self.repo = repo
        self.connector = connector
        self.events = events
        self.interval_seconds = max(10, interval_seconds)
        self.backfill_batch_size = max(1, min(backfill_batch_size, 100))
        self.enabled = enabled
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._wake_event = asyncio.Event()
        self.on_new_message_sender: Any = None

    def set_interval_seconds(self, seconds: int) -> int:
        clamped = max(10, min(int(seconds), 3600))
        self.interval_seconds = clamped
        self._wake_event.set()
        return clamped

    def notify_schedule_changed(self) -> None:
        self._wake_event.set()

    @property
    def is_running(self) -> bool:
        return self._lock.locked()

    def start(self) -> None:
        if not self.enabled or self._task is not None:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop(), name="amayadori-sync-loop")

    async def stop(self) -> None:
        self._running = False
        self._wake_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _loop(self) -> None:
        # Short initial delay so HTTP server answers health checks immediately.
        await asyncio.sleep(1.5)
        while self._running:
            next_wait = float(self.interval_seconds)
            try:
                now = datetime.now(timezone.utc)
                accounts = [a for a in self.repo.list_accounts() if a.enabled]
                if accounts:
                    waits: list[float] = []
                    for acc in accounts:
                        eff_interval = max(10, min(int(acc.sync_interval_seconds or self.interval_seconds), 3600))
                        due = True
                        remaining = float(eff_interval)
                        if acc.last_sync_at:
                            try:
                                last_dt = datetime.fromisoformat(acc.last_sync_at)
                                if last_dt.tzinfo is None:
                                    last_dt = last_dt.replace(tzinfo=timezone.utc)
                                elapsed = (now - last_dt).total_seconds()
                                remaining = eff_interval - elapsed
                                due = remaining <= 0.5
                            except ValueError:
                                due = True
                        if due:
                            await self.sync_account(acc.id, include_backfill=True)
                            waits.append(float(eff_interval))
                        else:
                            waits.append(max(2.0, remaining))
                    next_wait = min(waits) if waits else float(self.interval_seconds)
            except Exception as exc:
                logger.exception("Sync loop error: %s", exc)
            self._wake_event.clear()
            try:
                await asyncio.wait_for(self._wake_event.wait(), timeout=max(2.0, min(next_wait, 3600.0)))
            except TimeoutError:
                pass

    async def sync_all(self, *, include_backfill: bool = True) -> dict[str, Any]:
        results: list[dict[str, Any]] = []
        for acc in self.repo.list_accounts():
            if not acc.enabled:
                continue
            results.append(await self.sync_account(acc.id, include_backfill=include_backfill))
        return {"accounts": results}

    async def sync_account(self, account_id: str, *, include_backfill: bool = True) -> dict[str, Any]:
        async with self._lock:
            account = self.repo.get_account_raw(account_id)
            if not account:
                raise KeyError(account_id)

            email = account["email"]
            self.repo.update_account_sync_state(account_id, last_sync_status="syncing", last_error=None)
            self.events.publish("sync.started", {"account_id": account_id, "email": email})

            new_count = 0
            labels_updated = 0
            backfill_fetched = 0
            backfill_done = bool(account["backfill_done"])

            try:
                existing_ids = self.repo.get_existing_provider_ids(account_id)

                # 1. Incremental history.list sync if we already have a cursor
                if account.get("history_id"):
                    inc = await asyncio.to_thread(
                        self.connector.sync_incremental,
                        account=account,
                        existing_ids=existing_ids,
                    )
                    for fetched in inc.new_messages:
                        outcome = self.repo.ingest_raw_message(account_id, fetched)
                        if outcome.inserted:
                            new_count += 1
                            existing_ids.add(fetched.provider_message_id)
                            self.events.publish(
                                "message.created",
                                {
                                    "account_id": account_id,
                                    "message_id": outcome.message_id,
                                    "tags": outcome.applied_tags,
                                },
                            )
                            for ev_name in outcome.emitted_events:
                                self.events.publish(
                                    ev_name,
                                    {
                                        "account_id": account_id,
                                        "message_id": outcome.message_id,
                                        "tags": outcome.applied_tags,
                                    },
                                )
                    for upd in inc.label_updates:
                        if self.repo.update_gmail_labels(account_id, upd.provider_message_id, upd.gmail_labels):
                            labels_updated += 1
                            self.events.publish(
                                "message.labels_updated",
                                {"account_id": account_id, "provider_message_id": upd.provider_message_id},
                            )
                    if inc.history_expired:
                        # Reset backfill cursor to re-walk recent pages safely (existing rows are skipped).
                        self.repo.update_account_sync_state(
                            account_id,
                            history_id=inc.new_history_id,
                            backfill_page_token=None,
                            backfill_done=False,
                            total_messages_estimate=inc.total_messages_estimate,
                        )
                        backfill_done = False
                        account = self.repo.get_account_raw(account_id) or account
                    elif inc.new_history_id:
                        self.repo.update_account_sync_state(
                            account_id,
                            history_id=inc.new_history_id,
                            total_messages_estimate=inc.total_messages_estimate,
                        )

                # 2. Gentle newest-first resumable backfill tick
                if include_backfill and not backfill_done:
                    account = self.repo.get_account_raw(account_id) or account
                    batch = await asyncio.to_thread(
                        self.connector.sync_backfill_batch,
                        account=account,
                        existing_ids=existing_ids,
                        batch_size=self.backfill_batch_size,
                    )
                    for fetched in batch.messages:
                        outcome = self.repo.ingest_raw_message(account_id, fetched)
                        if outcome.inserted:
                            backfill_fetched += 1
                            existing_ids.add(fetched.provider_message_id)
                            self.events.publish(
                                "message.created",
                                {
                                    "account_id": account_id,
                                    "message_id": outcome.message_id,
                                    "tags": outcome.applied_tags,
                                    "backfill": True,
                                },
                            )
                            for ev_name in outcome.emitted_events:
                                self.events.publish(
                                    ev_name,
                                    {
                                        "account_id": account_id,
                                        "message_id": outcome.message_id,
                                        "tags": outcome.applied_tags,
                                    },
                                )
                    self.repo.update_account_sync_state(
                        account_id,
                        history_id=batch.initial_history_id if not account.get("history_id") else None,
                        backfill_page_token=batch.next_page_token,
                        backfill_done=batch.done,
                        total_messages_estimate=batch.total_messages_estimate,
                    )
                    backfill_done = batch.done

                self.repo.update_account_sync_state(
                    account_id,
                    last_sync_status="ok",
                    last_error=None,
                    touch_last_sync=True,
                )
                summary = {
                    "account_id": account_id,
                    "email": email,
                    "status": "ok",
                    "new_messages": new_count,
                    "backfill_messages": backfill_fetched,
                    "labels_updated": labels_updated,
                    "backfill_done": backfill_done,
                }
                self.events.publish("sync.completed", summary)
                return summary
            except Exception as exc:
                err_text = str(exc)
                logger.warning("Sync failed for %s: %s", email, err_text)
                self.repo.update_account_sync_state(
                    account_id,
                    last_sync_status="error",
                    last_error=err_text,
                    touch_last_sync=True,
                )
                self.events.publish("sync.error", {"account_id": account_id, "email": email, "error": err_text})
                return {
                    "account_id": account_id,
                    "email": email,
                    "status": "error",
                    "error": err_text,
                }
