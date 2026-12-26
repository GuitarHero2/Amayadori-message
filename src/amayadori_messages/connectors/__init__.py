"""Abstract mail source connector protocol for future extensibility."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class FetchedRawMessage:
    provider_message_id: str
    thread_id: str
    raw_bytes: bytes
    gmail_labels: list[str] = field(default_factory=list)
    snippet_hint: str = ""
    internal_date_ms: int | None = None
    size_estimate: int = 0


@dataclass
class LabelUpdate:
    provider_message_id: str
    gmail_labels: list[str]


@dataclass
class IncrementalSyncResult:
    new_messages: list[FetchedRawMessage] = field(default_factory=list)
    label_updates: list[LabelUpdate] = field(default_factory=list)
    new_history_id: str | None = None
    history_expired: bool = False
    total_messages_estimate: int | None = None


@dataclass
class BackfillBatchResult:
    messages: list[FetchedRawMessage] = field(default_factory=list)
    next_page_token: str | None = None
    done: bool = False
    initial_history_id: str | None = None
    total_messages_estimate: int | None = None


class MailConnector(Protocol):
    provider: str

    def sync_incremental(
        self,
        *,
        account: dict,
        existing_ids: set[str],
    ) -> IncrementalSyncResult: ...

    def sync_backfill_batch(
        self,
        *,
        account: dict,
        existing_ids: set[str],
        batch_size: int,
    ) -> BackfillBatchResult: ...
