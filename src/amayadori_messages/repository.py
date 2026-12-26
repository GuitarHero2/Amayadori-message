"""Repository layer for accounts, messages, multilingual search, tags, rules, API keys, and reindexing."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from amayadori_messages.classifier import classify_message, extract_headers_from_raw
from amayadori_messages.connectors import FetchedRawMessage
from amayadori_messages.db import Database
from amayadori_messages.models import (
    AccountResponse,
    AddressItem,
    ApiKeyInfo,
    AttachmentInfo,
    AuditEventInfo,
    MessageDetail,
    MessageSummary,
    RuleActions,
    RuleConditions,
    RuleResponse,
    SessionInfo,
    TagSummary,
    ThreadResponse,
    UserInfo,
)
from amayadori_messages.rules import evaluate_rules, normalize_tag
from amayadori_messages.security import (
    generate_api_key,
    generate_recovery_codes,
    generate_session_token,
    has_remote_images,
    hash_api_key,
    hash_password,
    protect_secret_text,
    redact_secrets,
    unprotect_secret_text,
    verify_password,
    verify_totp_code,
)
from amayadori_messages.storage import BlobStore
from amayadori_messages.text import fold_text, parse_raw_email

_OPERATOR_RE = re.compile(r'([a-z]+):("[^"]+"|\S+)', re.I)
_TAG_COLORS = ["#8ab4ff", "#c4a7ff", "#f2c58a", "#8ce0c7", "#f29cb8", "#9ea6ff"]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_query(raw_query: str) -> tuple[dict[str, Any], list[str]]:
    """Extract structured operators (from:, tag:, label:, account:, lang:, has:, after:, before:) and free text terms."""
    ops: dict[str, Any] = {
        "from": [],
        "tag": [],
        "label": [],
        "account": [],
        "lang": [],
        "has_attachments": None,
        "after_ts": None,
        "before_ts": None,
    }
    remaining_parts: list[str] = []
    pos = 0
    text = (raw_query or "").strip()

    for m in _OPERATOR_RE.finditer(text):
        key = m.group(1).lower()
        val = m.group(2).strip().strip('"')
        if key in {"from", "tag", "label", "account", "lang"}:
            remaining_parts.append(text[pos : m.start()])
            pos = m.end()
            ops[key].append(val)
        elif key == "has" and val.lower() in {"attachment", "attachments"}:
            remaining_parts.append(text[pos : m.start()])
            pos = m.end()
            ops["has_attachments"] = True
        elif key in {"after", "before"}:
            try:
                dt = datetime.fromisoformat(val)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                remaining_parts.append(text[pos : m.start()])
                pos = m.end()
                ops[f"{key}_ts"] = int(dt.timestamp())
            except ValueError:
                pass
    remaining_parts.append(text[pos:])
    free_text = " ".join(p.strip() for p in remaining_parts if p.strip())

    # Split quoted phrases vs whitespace tokens cleanly
    terms = [t.strip('"') for t in re.findall(r'"[^"]+"|\S+', free_text) if t.strip('"')]
    return ops, terms


def _escape_fts_phrase(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@dataclass
class IngestOutcome:
    inserted: bool
    message_id: str
    applied_tags: list[str] = field(default_factory=list)
    emitted_events: list[str] = field(default_factory=list)


def _format_body_slice(text: str, max_chars: int | None) -> tuple[str, bool]:
    if max_chars is not None and max_chars > 0 and len(text) > max_chars:
        return text[:max_chars].rstrip() + "\n…[truncated]", True
    return text, False


class MessageRepository:
    def __init__(self, db: Database, blobs: BlobStore) -> None:
        self.db = db
        self.blobs = blobs
        self._stats_cache: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
        self._blob_lock = threading.Lock()

    def invalidate_stats(self) -> None:
        self._stats_cache.clear()

    def get_meta(self, key: str, default: str | None = None) -> str | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self.db.connection() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                (key, value),
            )

    # --- Accounts ---

    def ensure_account(
        self,
        *,
        email: str,
        provider: str = "gmail",
        display_name: str = "",
        credentials_path: str = "",
        token_path: str = "",
        enabled: bool = True,
    ) -> AccountResponse:
        email_l = email.strip().lower()
        now = utc_now_iso()
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE email = ?", (email_l,)).fetchone()
            if row:
                return self._row_to_account(conn, row)
            acc_id = uuid.uuid4().hex
            conn.execute(
                """
                INSERT INTO accounts (
                    id, provider, email, display_name, credentials_path, token_path,
                    enabled, backfill_done, last_sync_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'idle', ?)
                """,
                (acc_id, provider, email_l, display_name or email_l, credentials_path, token_path, int(enabled), now),
            )
            created = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
            return self._row_to_account(conn, created)

    def _row_to_account(self, conn: sqlite3.Connection, row: sqlite3.Row) -> AccountResponse:
        cnt = conn.execute("SELECT COUNT(*) FROM messages WHERE account_id = ?", (row["id"],)).fetchone()[0]
        return AccountResponse(
            id=row["id"],
            provider=row["provider"],
            email=row["email"],
            display_name=row["display_name"],
            enabled=bool(row["enabled"]),
            history_id=row["history_id"],
            backfill_done=bool(row["backfill_done"]),
            total_messages_estimate=row["total_messages_estimate"],
            sync_interval_seconds=row["sync_interval_seconds"],
            synced_count=cnt,
            last_sync_at=row["last_sync_at"],
            last_sync_status=row["last_sync_status"],
            last_error=row["last_error"],
            created_at=row["created_at"],
        )

    def list_accounts(self, scope_account_ids: list[str] | None = None) -> list[AccountResponse]:
        with self.db.connection() as conn:
            if scope_account_ids:
                placeholders = ",".join("?" for _ in scope_account_ids)
                rows = conn.execute(
                    f"SELECT * FROM accounts WHERE id IN ({placeholders}) ORDER BY created_at ASC",
                    tuple(scope_account_ids),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM accounts ORDER BY created_at ASC").fetchall()
            return [self._row_to_account(conn, r) for r in rows]

    def get_account_raw(self, account_id: str) -> dict[str, Any] | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            return dict(row) if row else None

    def get_account(self, account_id: str) -> AccountResponse | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            return self._row_to_account(conn, row) if row else None

    def update_account(
        self,
        account_id: str,
        *,
        display_name: str | None = None,
        enabled: bool | None = None,
        sync_interval_seconds: int | None = None,
        use_global_sync_interval: bool = False,
    ) -> AccountResponse | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if not row:
                return None
            new_name = row["display_name"] if display_name is None else display_name.strip()
            new_en = row["enabled"] if enabled is None else int(enabled)
            if use_global_sync_interval:
                new_interval = None
            elif sync_interval_seconds is not None:
                new_interval = max(10, min(int(sync_interval_seconds), 3600))
            else:
                new_interval = row["sync_interval_seconds"]
            conn.execute(
                "UPDATE accounts SET display_name = ?, enabled = ?, sync_interval_seconds = ? WHERE id = ?",
                (new_name, new_en, new_interval, account_id),
            )
            updated = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            return self._row_to_account(conn, updated)

    def update_account_credentials(
        self,
        account_id: str,
        *,
        credentials_path: str,
        token_path: str,
    ) -> AccountResponse | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if not row:
                return None
            conn.execute(
                """
                UPDATE accounts
                SET credentials_path = ?, token_path = ?, enabled = 1,
                    last_sync_status = 'idle', last_error = NULL
                WHERE id = ?
                """,
                (credentials_path, token_path, account_id),
            )
            updated = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            return self._row_to_account(conn, updated)

    def update_account_sync_state(
        self,
        account_id: str,
        *,
        history_id: str | None = None,
        backfill_page_token: Any = ...,
        backfill_done: bool | None = None,
        total_messages_estimate: int | None = None,
        last_sync_status: str | None = None,
        last_error: Any = ...,
        touch_last_sync: bool = False,
    ) -> None:
        fields: list[str] = []
        params: list[Any] = []
        if history_id is not None:
            fields.append("history_id = ?")
            params.append(history_id)
        if backfill_page_token is not ...:
            fields.append("backfill_page_token = ?")
            params.append(backfill_page_token)
        if backfill_done is not None:
            fields.append("backfill_done = ?")
            params.append(int(backfill_done))
        if total_messages_estimate is not None:
            fields.append("total_messages_estimate = ?")
            params.append(total_messages_estimate)
        if last_sync_status is not None:
            fields.append("last_sync_status = ?")
            params.append(last_sync_status)
        if last_error is not ...:
            fields.append("last_error = ?")
            params.append(last_error)
        if touch_last_sync:
            fields.append("last_sync_at = ?")
            params.append(utc_now_iso())
        if not fields:
            return
        params.append(account_id)
        with self.db.connection() as conn:
            conn.execute(f"UPDATE accounts SET {', '.join(fields)} WHERE id = ?", tuple(params))

    def get_existing_provider_ids(self, account_id: str) -> set[str]:
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT provider_message_id FROM messages WHERE account_id = ?
                UNION
                SELECT provider_message_id FROM deleted_messages WHERE account_id = ?
                """,
                (account_id, account_id),
            ).fetchall()
            return {r["provider_message_id"] for r in rows}

    def _load_sender_prefs(self, conn: sqlite3.Connection) -> tuple[set[str], dict[str, int]]:
        rows = conn.execute("SELECT sender_key, is_vip, sender_weight FROM sender_prefs").fetchall()
        vips = {r["sender_key"] for r in rows if r["is_vip"]}
        weights = {r["sender_key"]: int(r["sender_weight"] or 0) for r in rows}
        return vips, weights

    def _adjust_sender_weight(self, conn: sqlite3.Connection, from_email: str, delta: int) -> None:
        key = (from_email or "").strip().lower()
        if not key:
            return
        row = conn.execute("SELECT sender_weight FROM sender_prefs WHERE sender_key = ?", (key,)).fetchone()
        cur = int(row["sender_weight"] or 0) if row else 0
        nxt = max(-3, min(3, cur + delta))
        conn.execute(
            """
            INSERT INTO sender_prefs (sender_key, is_vip, sender_weight, updated_at)
            VALUES (?, 0, ?, ?)
            ON CONFLICT(sender_key) DO UPDATE SET sender_weight = excluded.sender_weight, updated_at = excluded.updated_at
            """,
            (key, nxt, utc_now_iso()),
        )

    # --- Ingest & label sync ---

    def _ensure_tag_row(self, conn: sqlite3.Connection, tag_name: str, color: str | None = None) -> str:
        norm = normalize_tag(tag_name)
        existing = conn.execute("SELECT name FROM tags WHERE name = ?", (norm,)).fetchone()
        if existing:
            if color:
                conn.execute("UPDATE tags SET color = ? WHERE name = ?", (color, norm))
            return norm
        picked_color = color or _TAG_COLORS[abs(hash(norm)) % len(_TAG_COLORS)]
        conn.execute(
            "INSERT INTO tags (name, color, created_at) VALUES (?, ?, ?)",
            (norm, picked_color, utc_now_iso()),
        )
        return norm

    def _load_rules_raw(self, conn: sqlite3.Connection) -> list[dict[str, Any]]:
        rows = conn.execute("SELECT * FROM rules ORDER BY priority ASC, name ASC").fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            out.append({
                "id": r["id"],
                "name": r["name"],
                "description": r["description"],
                "enabled": bool(r["enabled"]),
                "priority": r["priority"],
                "conditions": json.loads(r["conditions_json"]),
                "actions": json.loads(r["actions_json"]),
                "match_count": r["match_count"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            })
        return out

    def ingest_raw_message(self, account_id: str, fetched: FetchedRawMessage) -> IngestOutcome:
        with self._blob_lock:
            return self._ingest_raw_message_locked(account_id, fetched)

    def _ingest_raw_message_locked(self, account_id: str, fetched: FetchedRawMessage) -> IngestOutcome:
        raw_blob = self.blobs.save_raw_eml(fetched.raw_bytes)
        parsed = parse_raw_email(
            fetched.raw_bytes,
            snippet_hint=fetched.snippet_hint,
            internal_date_ms=fetched.internal_date_ms,
        )
        now = utc_now_iso()

        recipients_text = " ".join(
            f"{a['name']} {a['email']}" for a in (*parsed.to_addrs, *parsed.cc_addrs)
        )
        subject_folded = fold_text(parsed.subject)
        sender_folded = fold_text(parsed.sender_display)
        recipients_folded = fold_text(recipients_text)
        body_folded = fold_text(parsed.plain_body)
        has_att = any(not a.is_inline for a in parsed.attachments)

        saved_atts = [
            (att, self.blobs.save_attachment(att.data))
            for att in parsed.attachments
        ]

        with self.db.connection() as conn:
            acc = conn.execute("SELECT email FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if not acc:
                raise ValueError(f"Unknown account_id: {account_id}")
            account_email = acc["email"]

            tomb = conn.execute(
                "SELECT 1 FROM deleted_messages WHERE account_id = ? AND provider_message_id = ?",
                (account_id, fetched.provider_message_id),
            ).fetchone()
            if tomb:
                return IngestOutcome(inserted=False, message_id="")

            existing = conn.execute(
                "SELECT id FROM messages WHERE account_id = ? AND provider_message_id = ?",
                (account_id, fetched.provider_message_id),
            ).fetchone()
            if existing:
                # Keep Gmail labels fresh if already present (without clobbering manual overrides)
                labels_u = {str(l).upper() for l in fetched.gmail_labels}
                conn.execute(
                    """
                    UPDATE messages SET
                        gmail_labels_json = ?,
                        in_trash = ?,
                        in_draft = ?,
                        is_sent = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        json.dumps(fetched.gmail_labels),
                        int("TRASH" in labels_u),
                        int("DRAFT" in labels_u),
                        int("SENT" in labels_u),
                        now,
                        existing["id"],
                    ),
                )
                return IngestOutcome(inserted=False, message_id=existing["id"])

            vips, weights = self._load_sender_prefs(conn)
            from_l = (parsed.from_email or "").strip().lower()
            raw_hdrs = extract_headers_from_raw(fetched.raw_bytes)
            replied_to_sender = bool(
                from_l
                and conn.execute(
                    "SELECT 1 FROM messages WHERE account_id = ? AND is_sent = 1 AND recipients_folded LIKE ? LIMIT 1",
                    (account_id, f"%{from_l}%"),
                ).fetchone()
            )
            participated_in_thread = bool(
                conn.execute(
                    "SELECT 1 FROM messages WHERE account_id = ? AND thread_id = ? AND is_sent = 1 LIMIT 1",
                    (account_id, fetched.thread_id),
                ).fetchone()
            )
            is_reply_to_archived_thread = bool(
                (parsed.in_reply_to or parsed.references)
                and conn.execute(
                    "SELECT 1 FROM messages WHERE account_id = ? AND thread_id = ? AND in_inbox = 0 AND is_spam = 0 LIMIT 1",
                    (account_id, fetched.thread_id),
                ).fetchone()
            )
            cls = classify_message(
                account_email=account_email,
                from_email=parsed.from_email,
                from_name=parsed.from_name,
                to_emails=[a["email"] for a in parsed.to_addrs if a.get("email")],
                cc_emails=[a["email"] for a in parsed.cc_addrs if a.get("email")],
                subject=parsed.subject,
                plain_body=parsed.plain_body,
                html_body=parsed.html_body,
                gmail_labels=fetched.gmail_labels,
                attachment_filenames=[a.filename for a in parsed.attachments if not a.is_inline],
                in_reply_to=parsed.in_reply_to,
                references=parsed.references,
                headers=raw_hdrs,
                vip_senders=vips,
                sender_weight=weights.get(from_l, 0),
                replied_to_sender=replied_to_sender,
                participated_in_thread=participated_in_thread,
                is_reply_to_archived_thread=is_reply_to_archived_thread,
            )

            conn.execute(
                """
                INSERT OR IGNORE INTO raw_blobs (sha256, rel_path, byte_size, compressed_size, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (raw_blob.sha256, raw_blob.rel_path, raw_blob.byte_size, raw_blob.compressed_size, now),
            )

            msg_id = uuid.uuid4().hex
            cur = conn.execute(
                """
                INSERT INTO messages (
                    id, account_id, provider_message_id, thread_id, rfc_message_id,
                    in_reply_to, references_json, subject, subject_folded,
                    from_name, from_email, sender_display, sender_folded,
                    to_json, cc_json, recipients_folded, date_utc, date_ts,
                    snippet, plain_body, body_folded, markdown_body, html_body,
                    language, raw_sha256, content_sha256, has_attachments,
                    gmail_labels_json, in_inbox, is_starred, is_important, important_score,
                    is_purchase, is_spam, in_trash, in_draft, is_sent, category,
                    size_estimate, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    account_id,
                    fetched.provider_message_id,
                    fetched.thread_id,
                    parsed.rfc_message_id,
                    parsed.in_reply_to,
                    json.dumps(parsed.references),
                    parsed.subject,
                    subject_folded,
                    parsed.from_name,
                    parsed.from_email,
                    parsed.sender_display,
                    sender_folded,
                    json.dumps(parsed.to_addrs),
                    json.dumps(parsed.cc_addrs),
                    recipients_folded,
                    parsed.date_utc,
                    parsed.date_ts,
                    parsed.snippet,
                    parsed.plain_body,
                    body_folded,
                    parsed.markdown_body,
                    parsed.html_body,
                    parsed.language,
                    raw_blob.sha256,
                    parsed.content_sha256,
                    int(has_att),
                    json.dumps(fetched.gmail_labels),
                    int(cls.in_inbox),
                    int(cls.is_starred),
                    int(cls.is_important),
                    int(cls.important_score),
                    int(cls.is_purchase),
                    int(cls.is_spam),
                    int(cls.in_trash),
                    int(cls.in_draft),
                    int(cls.is_sent),
                    cls.category,
                    fetched.size_estimate or len(fetched.raw_bytes),
                    now,
                    now,
                ),
            )
            rowid = cur.lastrowid
            conn.execute(
                """
                INSERT INTO messages_fts (rowid, subject_folded, body_folded, sender_folded, recipients_folded)
                VALUES (?, ?, ?, ?, ?)
                """,
                (rowid, subject_folded, body_folded, sender_folded, recipients_folded),
            )

            for att, stored in saved_atts:
                conn.execute(
                    """
                    INSERT INTO attachments (
                        id, message_id, sha256, filename, content_type, byte_size,
                        content_id, is_inline, storage_rel_path, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uuid.uuid4().hex,
                        msg_id,
                        stored.sha256,
                        att.filename,
                        att.content_type,
                        stored.byte_size,
                        att.content_id,
                        int(att.is_inline),
                        stored.rel_path,
                        now,
                    ),
                )

            rules = self._load_rules_raw(conn)
            eval_results = evaluate_rules(
                rules,
                {
                    "account_email": account_email,
                    "from_email": parsed.from_email,
                    "sender_display": parsed.sender_display,
                    "sender_folded": sender_folded,
                    "recipients_folded": recipients_folded,
                    "subject": parsed.subject,
                    "subject_folded": subject_folded,
                    "plain_body": parsed.plain_body,
                    "body_folded": body_folded,
                    "gmail_labels": fetched.gmail_labels,
                    "language": parsed.language,
                    "has_attachments": has_att,
                },
            )
            applied_tags: list[str] = []
            emitted_events: list[str] = []
            for res in eval_results:
                conn.execute(
                    "UPDATE rules SET match_count = match_count + 1 WHERE id = ?",
                    (res.rule_id,),
                )
                for tag in res.tags:
                    norm = self._ensure_tag_row(conn, tag)
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO message_tags (message_id, tag_name, source, rule_id, created_at)
                        VALUES (?, ?, 'rule', ?, ?)
                        """,
                        (msg_id, norm, res.rule_id, now),
                    )
                    if norm not in applied_tags:
                        applied_tags.append(norm)
                if res.emit_event:
                    emitted_events.append(res.emit_event)

            self.invalidate_stats()
            return IngestOutcome(
                inserted=True,
                message_id=msg_id,
                applied_tags=applied_tags,
                emitted_events=emitted_events,
            )

    def update_gmail_labels(self, account_id: str, provider_message_id: str, gmail_labels: list[str]) -> bool:
        labels_u = {str(l).upper() for l in gmail_labels}
        with self.db.connection() as conn:
            cur = conn.execute(
                """
                UPDATE messages SET
                    gmail_labels_json = ?,
                    in_trash = ?,
                    in_draft = ?,
                    is_sent = ?,
                    in_inbox = CASE WHEN inbox_override IS NULL THEN ? ELSE in_inbox END,
                    is_spam = CASE WHEN spam_override IS NULL THEN ? ELSE is_spam END,
                    updated_at = ?
                WHERE account_id = ? AND provider_message_id = ?
                """,
                (
                    json.dumps(gmail_labels),
                    int("TRASH" in labels_u),
                    int("DRAFT" in labels_u),
                    int("SENT" in labels_u),
                    int("INBOX" in labels_u and "SPAM" not in labels_u and "TRASH" not in labels_u and "DRAFT" not in labels_u),
                    int("SPAM" in labels_u),
                    utc_now_iso(),
                    account_id,
                    provider_message_id,
                ),
            )
            if cur.rowcount > 0:
                self.invalidate_stats()
            return cur.rowcount > 0

    def reclassify_all(self, *, parse_raw_headers: bool = True) -> dict[str, int]:
        """Re-evaluate the 6 smart folders across the archive while honoring manual overrides."""
        counts = {"scanned": 0, "inbox": 0, "starred": 0, "important": 0, "purchases": 0, "spam": 0}
        with self.db.connection() as conn:
            vips, weights = self._load_sender_prefs(conn)
            sent_rows = conn.execute(
                "SELECT account_id, thread_id, recipients_folded, gmail_labels_json FROM messages WHERE gmail_labels_json LIKE '%\"SENT\"%'"
            ).fetchall()
            sent_threads: set[tuple[str, str]] = set()
            replied_map: dict[str, str] = {}
            for sr in sent_rows:
                sent_threads.add((sr["account_id"], sr["thread_id"]))
                replied_map[sr["account_id"]] = replied_map.get(sr["account_id"], "") + " " + (sr["recipients_folded"] or "")

            att_rows = conn.execute(
                "SELECT message_id, filename FROM attachments WHERE is_inline = 0"
            ).fetchall()
            att_map: dict[str, list[str]] = {}
            for ar in att_rows:
                att_map.setdefault(ar["message_id"], []).append(ar["filename"])

            rows = conn.execute(
                """
                SELECT m.id, m.account_id, a.email AS account_email, m.thread_id,
                       m.from_email, m.from_name, m.to_json, m.cc_json,
                       m.subject, m.plain_body, m.html_body, m.gmail_labels_json,
                       m.in_reply_to, m.references_json, m.in_inbox, m.inbox_override, m.is_starred,
                       m.important_override, m.spam_override, r.rel_path AS raw_rel_path
                FROM messages m
                JOIN accounts a ON a.id = m.account_id
                JOIN raw_blobs r ON r.sha256 = m.raw_sha256
                """
            ).fetchall()

            updates: list[tuple[Any, ...]] = []
            for r in rows:
                hdrs: dict[str, Any] = {}
                if parse_raw_headers:
                    try:
                        hdrs = extract_headers_from_raw(self.blobs.read_raw_eml(r["raw_rel_path"]))
                    except FileNotFoundError:
                        hdrs = {}
                to_emails = [a.get("email", "") for a in json.loads(r["to_json"] or "[]")]
                cc_emails = [a.get("email", "") for a in json.loads(r["cc_json"] or "[]")]
                from_l = (r["from_email"] or "").strip().lower()
                replied_blob = replied_map.get(r["account_id"], "")
                cls = classify_message(
                    account_email=r["account_email"],
                    from_email=r["from_email"],
                    from_name=r["from_name"],
                    to_emails=to_emails,
                    cc_emails=cc_emails,
                    subject=r["subject"],
                    plain_body=(r["plain_body"] or "")[:3000],
                    html_body=(r["html_body"] or "")[:40000],
                    gmail_labels=json.loads(r["gmail_labels_json"] or "[]"),
                    attachment_filenames=att_map.get(r["id"], []),
                    in_reply_to=r["in_reply_to"],
                    references=json.loads(r["references_json"] or "[]"),
                    headers=hdrs,
                    vip_senders=vips,
                    sender_weight=weights.get(from_l, 0),
                    replied_to_sender=bool(from_l and from_l in replied_blob),
                    participated_in_thread=((r["account_id"], r["thread_id"]) in sent_threads),
                    existing_is_starred=(bool(r["is_starred"]) if r["is_starred"] else None),
                    inbox_override=r["inbox_override"],
                    important_override=r["important_override"],
                    spam_override=r["spam_override"],
                )
                updates.append((
                    int(cls.in_inbox),
                    int(cls.is_starred),
                    int(cls.is_important),
                    int(cls.important_score),
                    int(cls.is_purchase),
                    int(cls.is_spam),
                    int(cls.in_trash),
                    int(cls.in_draft),
                    int(cls.is_sent),
                    cls.category,
                    r["id"],
                ))
                counts["scanned"] += 1
                if cls.in_inbox:
                    counts["inbox"] += 1
                if cls.is_starred:
                    counts["starred"] += 1
                if cls.is_important:
                    counts["important"] += 1
                if cls.is_purchase:
                    counts["purchases"] += 1
                if cls.is_spam:
                    counts["spam"] += 1

            conn.executemany(
                """
                UPDATE messages SET
                    in_inbox = ?, is_starred = ?, is_important = ?, important_score = ?,
                    is_purchase = ?, is_spam = ?, in_trash = ?, in_draft = ?, is_sent = ?,
                    category = ?
                WHERE id = ?
                """,
                updates,
            )
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('folders_classified_v2', '1')"
            )
        self.invalidate_stats()
        return counts

    def update_message_flags(
        self,
        message_id: str,
        *,
        in_inbox: bool | None = None,
        is_starred: bool | None = None,
        important_override: int | None = None,
        clear_important_override: bool = False,
        spam_override: int | None = None,
        clear_spam_override: bool = False,
    ) -> dict[str, Any] | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not row:
                return None
            sets: list[str] = ["updated_at = ?"]
            params: list[Any] = [utc_now_iso()]

            if in_inbox is not None:
                sets.append("in_inbox = ?")
                params.append(int(in_inbox))
                sets.append("inbox_override = ?")
                params.append(int(in_inbox))
            if is_starred is not None:
                sets.append("is_starred = ?")
                params.append(int(is_starred))
            if clear_important_override:
                sets.append("important_override = NULL")
            elif important_override is not None:
                val = 1 if important_override else 0
                sets.append("important_override = ?")
                params.append(val)
                sets.append("is_important = ?")
                params.append(val)
                self._adjust_sender_weight(conn, row["from_email"], 1 if val == 1 else -1)
            if clear_spam_override:
                sets.append("spam_override = NULL")
            elif spam_override is not None:
                val = 1 if spam_override else 0
                sets.append("spam_override = ?")
                params.append(val)
                sets.append("is_spam = ?")
                params.append(val)
                if val == 1:
                    sets.append("in_inbox = 0")
                    sets.append("is_starred = 0")

            params.append(message_id)
            conn.execute(f"UPDATE messages SET {', '.join(sets)} WHERE id = ?", tuple(params))
            updated = conn.execute(
                "SELECT id, in_inbox, is_starred, is_important, important_score, important_override, is_purchase, is_spam, spam_override FROM messages WHERE id = ?",
                (message_id,),
            ).fetchone()
            self.invalidate_stats()
            return {
                "id": updated["id"],
                "in_inbox": bool(updated["in_inbox"]),
                "is_starred": bool(updated["is_starred"]),
                "is_important": bool(updated["is_important"]),
                "important_score": int(updated["important_score"]),
                "important_override": updated["important_override"],
                "is_purchase": bool(updated["is_purchase"]),
                "is_spam": bool(updated["is_spam"]),
                "spam_override": updated["spam_override"],
            }

    def bulk_update_flags(
        self,
        *,
        message_ids: list[str] | None = None,
        thread_ids: list[str] | None = None,
        in_inbox: bool | None = None,
        is_starred: bool | None = None,
        important_override: int | None = None,
        spam_override: int | None = None,
    ) -> int:
        target_ids = self._resolve_target_ids(message_ids=message_ids, thread_ids=thread_ids)
        updated = 0
        for mid in target_ids:
            if self.update_message_flags(
                mid,
                in_inbox=in_inbox,
                is_starred=is_starred,
                important_override=important_override,
                spam_override=spam_override,
            ) is not None:
                updated += 1
        return updated

    def _resolve_target_ids(
        self,
        *,
        message_ids: list[str] | None = None,
        thread_ids: list[str] | None = None,
    ) -> list[str]:
        ids: set[str] = {m for m in (message_ids or []) if m}
        tids = [t for t in (thread_ids or []) if t]
        if tids:
            with self.db.connection() as conn:
                ph = ",".join("?" for _ in tids)
                rows = conn.execute(f"SELECT id FROM messages WHERE thread_id IN ({ph})", tuple(tids)).fetchall()
                ids.update(r["id"] for r in rows)
        return list(ids)

    def delete_messages(
        self,
        *,
        message_ids: list[str] | None = None,
        thread_ids: list[str] | None = None,
    ) -> dict[str, int]:
        """Permanently delete messages locally and record tombstones so Gmail sync never re-imports them."""
        target_ids = self._resolve_target_ids(message_ids=message_ids, thread_ids=thread_ids)
        if not target_ids:
            return {"deleted_messages": 0, "blobs_removed": 0}

        now = utc_now_iso()
        raw_paths_to_check: list[tuple[str, str]] = []
        att_paths_to_check: list[tuple[str, str]] = []

        with self._blob_lock, self.db.connection() as conn:
            ph = ",".join("?" for _ in target_ids)
            rows = conn.execute(
                f"SELECT rowid AS _rowid, id, account_id, provider_message_id, raw_sha256 FROM messages WHERE id IN ({ph})",
                tuple(target_ids),
            ).fetchall()
            if not rows:
                return {"deleted_messages": 0, "blobs_removed": 0}

            att_rows = conn.execute(
                f"SELECT DISTINCT sha256, storage_rel_path FROM attachments WHERE message_id IN ({ph})",
                tuple(target_ids),
            ).fetchall()
            att_paths_to_check = [(r["sha256"], r["storage_rel_path"]) for r in att_rows]

            raw_shas = sorted({r["raw_sha256"] for r in rows})
            if raw_shas:
                rph = ",".join("?" for _ in raw_shas)
                rb_rows = conn.execute(
                    f"SELECT sha256, rel_path FROM raw_blobs WHERE sha256 IN ({rph})",
                    tuple(raw_shas),
                ).fetchall()
                raw_paths_to_check = [(r["sha256"], r["rel_path"]) for r in rb_rows]

            conn.executemany(
                "INSERT OR REPLACE INTO deleted_messages (account_id, provider_message_id, deleted_at) VALUES (?, ?, ?)",
                [(r["account_id"], r["provider_message_id"], now) for r in rows],
            )
            conn.executemany("DELETE FROM messages_fts WHERE rowid = ?", [(r["_rowid"],) for r in rows])
            conn.executemany("DELETE FROM messages WHERE id = ?", [(r["id"],) for r in rows])

            blobs_removed = 0
            for sha, rel_path in raw_paths_to_check:
                still_used = conn.execute("SELECT 1 FROM messages WHERE raw_sha256 = ? LIMIT 1", (sha,)).fetchone()
                if not still_used:
                    conn.execute("DELETE FROM raw_blobs WHERE sha256 = ?", (sha,))
                    p = (self.blobs.raw_dir / rel_path).resolve()
                    if p.exists() and p.is_relative_to(self.blobs.raw_dir.resolve()):
                        try:
                            p.unlink()
                            blobs_removed += 1
                        except OSError:
                            pass

            for sha, rel_path in att_paths_to_check:
                still_used = conn.execute("SELECT 1 FROM attachments WHERE sha256 = ? LIMIT 1", (sha,)).fetchone()
                if not still_used:
                    p = self.blobs.attachment_path(rel_path)
                    if p.exists() and p.is_relative_to(self.blobs.attachments_dir.resolve()):
                        try:
                            p.unlink()
                            blobs_removed += 1
                        except OSError:
                            pass

        self.invalidate_stats()
        return {"deleted_messages": len(rows), "blobs_removed": blobs_removed}

    def create_backup(
        self,
        backups_dir: Path,
        *,
        encrypt: bool = False,
        backend: str = "dpapi",
        secrets_key: str = "",
    ) -> dict[str, Any]:
        """Create a consistent hot SQLite backup in WAL mode via VACUUM INTO with SHA-256 manifest."""
        import hashlib as _hashlib
        from amayadori_messages.security import protect_secret_bytes as _protect

        backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        dest = backups_dir / f"messages-{stamp}.db"
        suffix = 1
        while dest.exists() or dest.with_suffix(".db.enc").exists():
            dest = backups_dir / f"messages-{stamp}-{suffix}.db"
            suffix += 1
        with self.db.connection() as conn:
            conn.execute("VACUUM INTO ?", (str(dest),))

        raw_bytes = dest.read_bytes()
        sha_plain = _hashlib.sha256(raw_bytes).hexdigest()
        encrypted = False
        final_path = dest
        if encrypt:
            enc_bytes = _protect(raw_bytes, backend=backend, secrets_key=secrets_key)
            if enc_bytes is raw_bytes:
                raise ValueError("Encryption requested, but no DPAPI backend or AMAYADORI_MSG_SECRETS_KEY is configured.")
            enc_path = dest.with_suffix(".db.enc")
            enc_path.write_bytes(enc_bytes)
            dest.unlink()
            final_path = enc_path
            encrypted = True

        final_sha = _hashlib.sha256(final_path.read_bytes()).hexdigest() if encrypted else sha_plain
        created_at = utc_now_iso()
        manifest_path = backups_dir / f"{dest.stem}.manifest.json"
        manifest = {
            "filename": final_path.name,
            "encrypted": encrypted,
            "sha256": final_sha,
            "plaintext_sha256": sha_plain,
            "byte_size": final_path.stat().st_size,
            "created_at": created_at,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return {
            **manifest,
            "path": str(final_path),
            "manifest_path": str(manifest_path),
        }

    # --- Reindex from immutable raw store ---

    def reindex_all(self) -> dict[str, int]:
        """Rebuild parsed metadata, FTS5 index, and rule tags directly from immutable raw .eml.gz files."""
        reindexed = 0
        missing = 0
        with self.db.connection() as conn:
            conn.execute("DELETE FROM messages_fts")
            rows = conn.execute(
                """
                SELECT m.rowid AS _rowid, m.id, m.account_id, m.snippet, m.gmail_labels_json,
                       m.date_ts, r.rel_path AS raw_rel_path, a.email AS account_email
                FROM messages m
                JOIN raw_blobs r ON r.sha256 = m.raw_sha256
                JOIN accounts a ON a.id = m.account_id
                """
            ).fetchall()
            for row in rows:
                try:
                    raw_bytes = self.blobs.read_raw_eml(row["raw_rel_path"])
                except FileNotFoundError:
                    missing += 1
                    continue
                parsed = parse_raw_email(raw_bytes, internal_date_ms=row["date_ts"] * 1000)
                recipients_text = " ".join(f"{a['name']} {a['email']}" for a in (*parsed.to_addrs, *parsed.cc_addrs))
                subject_folded = fold_text(parsed.subject)
                sender_folded = fold_text(parsed.sender_display)
                recipients_folded = fold_text(recipients_text)
                body_folded = fold_text(parsed.plain_body)
                has_att = any(not a.is_inline for a in parsed.attachments)

                conn.execute(
                    """
                    UPDATE messages SET
                        rfc_message_id = ?, in_reply_to = ?, references_json = ?,
                        subject = ?, subject_folded = ?,
                        from_name = ?, from_email = ?, sender_display = ?, sender_folded = ?,
                        to_json = ?, cc_json = ?, recipients_folded = ?,
                        date_utc = ?, date_ts = ?, snippet = ?,
                        plain_body = ?, body_folded = ?, markdown_body = ?, html_body = ?,
                        language = ?, content_sha256 = ?, has_attachments = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        parsed.rfc_message_id,
                        parsed.in_reply_to,
                        json.dumps(parsed.references),
                        parsed.subject,
                        subject_folded,
                        parsed.from_name,
                        parsed.from_email,
                        parsed.sender_display,
                        sender_folded,
                        json.dumps(parsed.to_addrs),
                        json.dumps(parsed.cc_addrs),
                        recipients_folded,
                        parsed.date_utc,
                        parsed.date_ts,
                        parsed.snippet,
                        parsed.plain_body,
                        body_folded,
                        parsed.markdown_body,
                        parsed.html_body,
                        parsed.language,
                        parsed.content_sha256,
                        int(has_att),
                        utc_now_iso(),
                        row["id"],
                    ),
                )
                conn.execute(
                    """
                    INSERT INTO messages_fts (rowid, subject_folded, body_folded, sender_folded, recipients_folded)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (row["_rowid"], subject_folded, body_folded, sender_folded, recipients_folded),
                )
                reindexed += 1

        self.invalidate_stats()
        rule_stats = self.rerun_all_rules()
        return {"reindexed": reindexed, "missing_raw": missing, **rule_stats}

    # --- Search & retrieval ---

    def _scope_clauses(
        self,
        *,
        scope_account_ids: list[str] | None,
        scope_tags: list[str] | None,
    ) -> tuple[list[str], list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if scope_account_ids:
            ph = ",".join("?" for _ in scope_account_ids)
            clauses.append(f"m.account_id IN ({ph})")
            params.extend(scope_account_ids)
        if scope_tags:
            ph = ",".join("?" for _ in scope_tags)
            clauses.append(
                f"EXISTS (SELECT 1 FROM message_tags smt WHERE smt.message_id = m.id AND smt.tag_name IN ({ph}))"
            )
            params.extend(scope_tags)
        return clauses, params

    def _fetch_tags_map(self, conn: sqlite3.Connection, message_ids: list[str]) -> dict[str, list[str]]:
        if not message_ids:
            return {}
        ph = ",".join("?" for _ in message_ids)
        rows = conn.execute(
            f"SELECT message_id, tag_name FROM message_tags WHERE message_id IN ({ph}) ORDER BY tag_name ASC",
            tuple(message_ids),
        ).fetchall()
        out: dict[str, list[str]] = {mid: [] for mid in message_ids}
        for r in rows:
            out.setdefault(r["message_id"], []).append(r["tag_name"])
        return out

    def _fetch_attachments_map(self, conn: sqlite3.Connection, message_ids: list[str]) -> dict[str, list[AttachmentInfo]]:
        if not message_ids:
            return {}
        ph = ",".join("?" for _ in message_ids)
        rows = conn.execute(
            f"SELECT * FROM attachments WHERE message_id IN ({ph}) ORDER BY is_inline ASC, filename ASC",
            tuple(message_ids),
        ).fetchall()
        out: dict[str, list[AttachmentInfo]] = {mid: [] for mid in message_ids}
        for r in rows:
            out.setdefault(r["message_id"], []).append(
                AttachmentInfo(
                    id=r["id"],
                    filename=r["filename"],
                    content_type=r["content_type"],
                    byte_size=r["byte_size"],
                    sha256=r["sha256"],
                    content_id=r["content_id"],
                    is_inline=bool(r["is_inline"]),
                    download_url=f"/api/v1/attachments/{r['id']}",
                )
            )
        return out

    def search_messages(
        self,
        *,
        q: str | None = None,
        folder: str | None = None,
        category: str | None = None,
        account_id: str | None = None,
        tag: str | None = None,
        gmail_label: str | None = None,
        language: str | None = None,
        has_attachments: bool | None = None,
        after_ts: int | None = None,
        before_ts: int | None = None,
        exact_diacritics: bool = False,
        deduplicate: bool = True,
        group_by_thread: bool = False,
        include_body: bool = False,
        body_format: str = "markdown",
        max_chars: int = 1200,
        limit: int = 30,
        offset: int = 0,
        scope_account_ids: list[str] | None = None,
        scope_tags: list[str] | None = None,
    ) -> tuple[list[MessageSummary], int]:
        ops, terms = _parse_query(q or "")
        clauses, params = self._scope_clauses(
            scope_account_ids=scope_account_ids,
            scope_tags=scope_tags,
        )

        # Smart folder isolation (Spam is always hidden from the other 5 views)
        eff_folder = (folder or "").strip().lower()
        if eff_folder == "spam":
            clauses.append("m.is_spam = 1")
        elif eff_folder == "inbox":
            clauses.append("m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 AND m.in_inbox = 1")
        elif eff_folder == "starred":
            clauses.append("m.is_spam = 0 AND m.in_trash = 0 AND m.is_starred = 1")
        elif eff_folder == "important":
            clauses.append("m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 AND m.is_important = 1")
        elif eff_folder == "purchases":
            clauses.append("m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 AND m.is_purchase = 1")
        elif not gmail_label:
            clauses.append("m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0")

        eff_cat = (category or "").strip().lower()
        if eff_cat in {"primary", "promotions", "social", "updates"}:
            clauses.append("m.category = ?")
            params.append(eff_cat)

        if account_id:
            clauses.append("m.account_id = ?")
            params.append(account_id)
        for acc_filter in ops["account"]:
            clauses.append("LOWER(a.email) LIKE ? ESCAPE '\\'")
            params.append(f"%{_escape_like(acc_filter.lower())}%")

        for sender_filter in ops["from"]:
            if exact_diacritics:
                clauses.append("m.sender_display LIKE ? ESCAPE '\\'")
                params.append(f"%{_escape_like(sender_filter)}%")
            else:
                clauses.append("m.sender_folded LIKE ? ESCAPE '\\'")
                params.append(f"%{_escape_like(fold_text(sender_filter))}%")

        tags_filter = ([normalize_tag(tag)] if tag else []) + [normalize_tag(t) for t in ops["tag"]]
        for t in tags_filter:
            if t:
                clauses.append("EXISTS (SELECT 1 FROM message_tags mt WHERE mt.message_id = m.id AND mt.tag_name = ?)")
                params.append(t)

        labels_filter = ([gmail_label.upper()] if gmail_label else []) + [l.upper() for l in ops["label"]]
        for lbl in labels_filter:
            clauses.append("m.gmail_labels_json LIKE ? ESCAPE '\\'")
            params.append(f'%"{_escape_like(lbl)}"%')

        langs_filter = ([language.lower()] if language else []) + [l.lower() for l in ops["lang"]]
        if langs_filter:
            ph = ",".join("?" for _ in langs_filter)
            clauses.append(f"m.language IN ({ph})")
            params.extend(langs_filter)

        att_flag = has_attachments if has_attachments is not None else ops["has_attachments"]
        if att_flag is not None:
            clauses.append("m.has_attachments = ?")
            params.append(int(att_flag))

        eff_after = after_ts if after_ts is not None else ops["after_ts"]
        if eff_after is not None:
            clauses.append("m.date_ts >= ?")
            params.append(eff_after)

        eff_before = before_ts if before_ts is not None else ops["before_ts"]
        if eff_before is not None:
            clauses.append("m.date_ts <= ?")
            params.append(eff_before)

        fts_phrases: list[str] = []
        for term in terms:
            if exact_diacritics:
                like_pat = f"%{_escape_like(term)}%"
                clauses.append(
                    "(m.subject LIKE ? ESCAPE '\\' OR m.plain_body LIKE ? ESCAPE '\\' OR m.sender_display LIKE ? ESCAPE '\\')"
                )
                params.extend([like_pat, like_pat, like_pat])
            else:
                folded = fold_text(term)
                if not folded:
                    continue
                if len(folded) >= 3:
                    fts_phrases.append(_escape_fts_phrase(folded))
                else:
                    # SQLite FTS5 trigram cannot match 1-2 char terms (e.g. 雨, 請求, öl).
                    like_pat = f"%{_escape_like(folded)}%"
                    clauses.append(
                        "(m.subject_folded LIKE ? ESCAPE '\\' OR m.body_folded LIKE ? ESCAPE '\\' OR m.sender_folded LIKE ? ESCAPE '\\' OR m.recipients_folded LIKE ? ESCAPE '\\')"
                    )
                    params.extend([like_pat, like_pat, like_pat, like_pat])

        join_fts = ""
        if fts_phrases:
            join_fts = "JOIN messages_fts f ON f.rowid = m.rowid"
            clauses.append("messages_fts MATCH ?")
            params.append(" AND ".join(fts_phrases))

        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        base_from = f"FROM messages m JOIN accounts a ON a.id = m.account_id {join_fts} {where_sql}"

        summary_cols = (
            "m.id, m.account_id, a.email AS account_email, m.provider_message_id, m.thread_id, "
            "m.rfc_message_id, m.subject, m.from_name, m.from_email, m.sender_display, "
            "m.to_json, m.date_utc, m.date_ts, m.snippet, m.language, m.has_attachments, "
            "m.gmail_labels_json, m.in_inbox, m.is_starred, m.is_important, m.important_score, "
            "m.important_override, m.is_purchase, m.is_spam, m.spam_override, m.category"
        )
        if include_body and body_format != "none":
            summary_cols += ", m.markdown_body, m.plain_body"

        with self.db.connection() as conn:
            if group_by_thread:
                total = conn.execute(
                    f"SELECT COUNT(DISTINCT m.thread_id) {base_from}",
                    tuple(params),
                ).fetchone()[0]
                rows = conn.execute(
                    f"""
                    WITH ranked AS (
                        SELECT m.id,
                               m.date_ts,
                               COUNT(*) OVER (PARTITION BY m.account_id, m.thread_id) AS thread_count,
                               ROW_NUMBER() OVER (PARTITION BY m.account_id, m.thread_id ORDER BY m.date_ts DESC, m.id DESC) AS rn
                        {base_from}
                    ),
                    page AS (
                        SELECT id, thread_count, date_ts
                        FROM ranked
                        WHERE rn = 1
                        ORDER BY date_ts DESC
                        LIMIT ? OFFSET ?
                    )
                    SELECT {summary_cols}, page.thread_count
                    FROM page
                    JOIN messages m ON m.id = page.id
                    JOIN accounts a ON a.id = m.account_id
                    ORDER BY page.date_ts DESC
                    """,
                    (*params, limit, offset),
                ).fetchall()
            elif deduplicate:
                total = conn.execute(
                    f"SELECT COUNT(DISTINCT m.content_sha256) {base_from}",
                    tuple(params),
                ).fetchone()[0]
                rows = conn.execute(
                    f"""
                    WITH ranked AS (
                        SELECT m.id,
                               m.date_ts,
                               COUNT(*) OVER (PARTITION BY m.account_id, m.thread_id) AS thread_count,
                               ROW_NUMBER() OVER (PARTITION BY m.content_sha256 ORDER BY m.date_ts DESC, m.id DESC) AS rn
                        {base_from}
                    ),
                    page AS (
                        SELECT id, thread_count, date_ts
                        FROM ranked
                        WHERE rn = 1
                        ORDER BY date_ts DESC
                        LIMIT ? OFFSET ?
                    )
                    SELECT {summary_cols}, page.thread_count
                    FROM page
                    JOIN messages m ON m.id = page.id
                    JOIN accounts a ON a.id = m.account_id
                    ORDER BY page.date_ts DESC
                    """,
                    (*params, limit, offset),
                ).fetchall()
            else:
                total = conn.execute(
                    f"SELECT COUNT(*) {base_from}",
                    tuple(params),
                ).fetchone()[0]
                rows = conn.execute(
                    f"""
                    WITH page AS (
                        SELECT m.id, m.date_ts
                        {base_from}
                        ORDER BY m.date_ts DESC
                        LIMIT ? OFFSET ?
                    )
                    SELECT {summary_cols},
                           (SELECT COUNT(*) FROM messages m2 WHERE m2.thread_id = m.thread_id AND m2.account_id = m.account_id) AS thread_count
                    FROM page
                    JOIN messages m ON m.id = page.id
                    JOIN accounts a ON a.id = m.account_id
                    ORDER BY page.date_ts DESC
                    """,
                    (*params, limit, offset),
                ).fetchall()

            msg_ids = [r["id"] for r in rows]
            tags_map = self._fetch_tags_map(conn, msg_ids)

            items: list[MessageSummary] = []
            for r in rows:
                body_val: str | None = None
                truncated = False
                if include_body and body_format != "none":
                    raw_body = r["markdown_body"] if body_format == "markdown" else r["plain_body"]
                    body_val, truncated = _format_body_slice(raw_body, max_chars)
                items.append(
                    MessageSummary(
                        id=r["id"],
                        account_id=r["account_id"],
                        account_email=r["account_email"],
                        provider_message_id=r["provider_message_id"],
                        thread_id=r["thread_id"],
                        rfc_message_id=r["rfc_message_id"],
                        subject=r["subject"],
                        from_name=r["from_name"],
                        from_email=r["from_email"],
                        sender_display=r["sender_display"],
                        to=[AddressItem(**a) for a in json.loads(r["to_json"] or "[]")],
                        date_utc=r["date_utc"],
                        snippet=r["snippet"],
                        language=r["language"],
                        has_attachments=bool(r["has_attachments"]),
                        gmail_labels=json.loads(r["gmail_labels_json"] or "[]"),
                        tags=tags_map.get(r["id"], []),
                        in_inbox=bool(r["in_inbox"]),
                        is_starred=bool(r["is_starred"]),
                        is_important=bool(r["is_important"]),
                        important_score=int(r["important_score"] or 0),
                        important_override=r["important_override"],
                        is_purchase=bool(r["is_purchase"]),
                        is_spam=bool(r["is_spam"]),
                        spam_override=r["spam_override"],
                        category=r["category"] or "primary",
                        message_count=int(r["thread_count"] or 1),
                        body=body_val,
                        body_truncated=truncated,
                    )
                )
            return items, int(total)

    def _row_to_detail(
        self,
        row: sqlite3.Row,
        tags: list[str],
        attachments: list[AttachmentInfo],
        *,
        body_format: str = "markdown",
        max_chars: int | None = None,
    ) -> MessageDetail:
        if body_format == "none":
            body_text, truncated = "", False
        elif body_format == "plain":
            body_text, truncated = _format_body_slice(row["plain_body"], max_chars)
        else:
            body_text, truncated = _format_body_slice(row["markdown_body"] or row["plain_body"], max_chars)
        has_html = bool((row["html_body"] or "").strip())
        remote_imgs = has_remote_images(row["html_body"] or "") if has_html else False
        return MessageDetail(
            id=row["id"],
            account_id=row["account_id"],
            account_email=row["account_email"],
            provider_message_id=row["provider_message_id"],
            thread_id=row["thread_id"],
            rfc_message_id=row["rfc_message_id"],
            in_reply_to=row["in_reply_to"],
            references=json.loads(row["references_json"] or "[]"),
            subject=row["subject"],
            from_name=row["from_name"],
            from_email=row["from_email"],
            sender_display=row["sender_display"],
            to=[AddressItem(**a) for a in json.loads(row["to_json"] or "[]")],
            cc=[AddressItem(**a) for a in json.loads(row["cc_json"] or "[]")],
            date_utc=row["date_utc"],
            snippet=row["snippet"],
            body_format=body_format if body_format in {"markdown", "plain", "none"} else "markdown",
            body=body_text,
            body_truncated=truncated,
            has_html=has_html,
            has_remote_images=remote_imgs,
            language=row["language"],
            has_attachments=bool(row["has_attachments"]),
            attachments=attachments,
            gmail_labels=json.loads(row["gmail_labels_json"] or "[]"),
            tags=tags,
            in_inbox=bool(row["in_inbox"]),
            is_starred=bool(row["is_starred"]),
            is_important=bool(row["is_important"]),
            important_score=int(row["important_score"] or 0),
            important_override=row["important_override"],
            is_purchase=bool(row["is_purchase"]),
            is_spam=bool(row["is_spam"]),
            spam_override=row["spam_override"],
            category=row["category"] or "primary",
            raw_download_url=f"/api/v1/messages/{row['id']}/raw",
            html_preview_url=(f"/api/v1/messages/{row['id']}/html" if has_html else None),
            size_estimate=int(row["size_estimate"] or 0),
        )

    def get_message(
        self,
        message_id: str,
        *,
        body_format: str = "markdown",
        max_chars: int | None = None,
        scope_account_ids: list[str] | None = None,
        scope_tags: list[str] | None = None,
    ) -> MessageDetail | None:
        clauses, params = self._scope_clauses(scope_account_ids=scope_account_ids, scope_tags=scope_tags)
        clauses.append("m.id = ?")
        params.append(message_id)
        with self.db.connection() as conn:
            row = conn.execute(
                f"SELECT m.*, a.email AS account_email FROM messages m JOIN accounts a ON a.id = m.account_id WHERE {' AND '.join(clauses)}",
                tuple(params),
            ).fetchone()
            if not row:
                return None
            tags = self._fetch_tags_map(conn, [message_id]).get(message_id, [])
            atts = self._fetch_attachments_map(conn, [message_id]).get(message_id, [])
            return self._row_to_detail(row, tags, atts, body_format=body_format, max_chars=max_chars)

    def get_message_raw_access(
        self,
        message_id: str,
        *,
        scope_account_ids: list[str] | None = None,
        scope_tags: list[str] | None = None,
    ) -> dict[str, Any] | None:
        clauses, params = self._scope_clauses(scope_account_ids=scope_account_ids, scope_tags=scope_tags)
        clauses.append("m.id = ?")
        params.append(message_id)
        with self.db.connection() as conn:
            row = conn.execute(
                f"""
                SELECT m.id, m.subject, m.html_body, m.plain_body, r.rel_path AS raw_rel_path
                FROM messages m JOIN raw_blobs r ON r.sha256 = m.raw_sha256
                WHERE {' AND '.join(clauses)}
                """,
                tuple(params),
            ).fetchone()
            return dict(row) if row else None

    def get_thread(
        self,
        thread_id: str,
        *,
        body_format: str = "markdown",
        max_chars: int | None = None,
        scope_account_ids: list[str] | None = None,
        scope_tags: list[str] | None = None,
    ) -> ThreadResponse | None:
        clauses, params = self._scope_clauses(scope_account_ids=scope_account_ids, scope_tags=scope_tags)
        clauses.append("m.thread_id = ?")
        params.append(thread_id)
        with self.db.connection() as conn:
            rows = conn.execute(
                f"""
                SELECT m.*, a.email AS account_email
                FROM messages m JOIN accounts a ON a.id = m.account_id
                WHERE {' AND '.join(clauses)}
                ORDER BY m.date_ts ASC
                """,
                tuple(params),
            ).fetchall()
            if not rows:
                return None
            ids = [r["id"] for r in rows]
            tags_map = self._fetch_tags_map(conn, ids)
            atts_map = self._fetch_attachments_map(conn, ids)
            details = [
                self._row_to_detail(r, tags_map.get(r["id"], []), atts_map.get(r["id"], []), body_format=body_format, max_chars=max_chars)
                for r in rows
            ]
            participants = sorted({d.sender_display for d in details if d.sender_display})
            return ThreadResponse(
                thread_id=thread_id,
                subject=details[-1].subject,
                message_count=len(details),
                participants=participants,
                messages=details,
            )

    def get_attachment(
        self,
        attachment_id: str,
        *,
        scope_account_ids: list[str] | None = None,
        scope_tags: list[str] | None = None,
    ) -> dict[str, Any] | None:
        clauses, params = self._scope_clauses(scope_account_ids=scope_account_ids, scope_tags=scope_tags)
        clauses.append("att.id = ?")
        params.append(attachment_id)
        with self.db.connection() as conn:
            row = conn.execute(
                f"SELECT att.* FROM attachments att JOIN messages m ON m.id = att.message_id WHERE {' AND '.join(clauses)}",
                tuple(params),
            ).fetchone()
            return dict(row) if row else None

    def get_inline_attachment_by_cid(
        self,
        message_id: str,
        cid: str,
        *,
        scope_account_ids: list[str] | None = None,
        scope_tags: list[str] | None = None,
    ) -> dict[str, Any] | None:
        clauses, params = self._scope_clauses(scope_account_ids=scope_account_ids, scope_tags=scope_tags)
        clauses.extend(["att.message_id = ?", "att.content_id = ?"])
        params.extend([message_id, cid.strip("<>")])
        with self.db.connection() as conn:
            row = conn.execute(
                f"SELECT att.* FROM attachments att JOIN messages m ON m.id = att.message_id WHERE {' AND '.join(clauses)}",
                tuple(params),
            ).fetchone()
            return dict(row) if row else None

    # --- Tags ---

    def add_tags_to_message(self, message_id: str, tags: list[str], color: str | None = None) -> list[str]:
        now = utc_now_iso()
        with self.db.connection() as conn:
            exists = conn.execute("SELECT id FROM messages WHERE id = ?", (message_id,)).fetchone()
            if not exists:
                raise KeyError(message_id)
            for t in tags:
                norm = self._ensure_tag_row(conn, t, color=color)
                conn.execute(
                    """
                    INSERT OR REPLACE INTO message_tags (message_id, tag_name, source, rule_id, created_at)
                    VALUES (?, ?, 'manual', NULL, ?)
                    """,
                    (message_id, norm, now),
                )
            rows = conn.execute(
                "SELECT tag_name FROM message_tags WHERE message_id = ? ORDER BY tag_name ASC",
                (message_id,),
            ).fetchall()
            return [r["tag_name"] for r in rows]

    def remove_tag_from_message(self, message_id: str, tag_name: str) -> list[str]:
        norm = normalize_tag(tag_name)
        with self.db.connection() as conn:
            conn.execute(
                "DELETE FROM message_tags WHERE message_id = ? AND tag_name = ?",
                (message_id, norm),
            )
            rows = conn.execute(
                "SELECT tag_name FROM message_tags WHERE message_id = ? ORDER BY tag_name ASC",
                (message_id,),
            ).fetchall()
            return [r["tag_name"] for r in rows]

    def list_tags(
        self,
        *,
        scope_account_ids: list[str] | None = None,
        scope_tags: list[str] | None = None,
    ) -> list[TagSummary]:
        with self.db.connection() as conn:
            if scope_account_ids or scope_tags:
                clauses, params = self._scope_clauses(scope_account_ids=scope_account_ids, scope_tags=scope_tags)
                rows = conn.execute(
                    f"""
                    SELECT t.name, t.color, COUNT(DISTINCT mt.message_id) AS cnt
                    FROM tags t
                    JOIN message_tags mt ON mt.tag_name = t.name
                    JOIN messages m ON m.id = mt.message_id
                    WHERE {' AND '.join(clauses)}
                    GROUP BY t.name
                    ORDER BY cnt DESC, t.name ASC
                    """,
                    tuple(params),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT t.name, t.color, COUNT(mt.message_id) AS cnt
                    FROM tags t
                    LEFT JOIN message_tags mt ON mt.tag_name = t.name
                    GROUP BY t.name
                    ORDER BY cnt DESC, t.name ASC
                    """
                ).fetchall()
            return [TagSummary(name=r["name"], color=r["color"], count=int(r["cnt"] or 0)) for r in rows]

    # --- Rules ---

    def _row_to_rule(self, r: sqlite3.Row) -> RuleResponse:
        return RuleResponse(
            id=r["id"],
            name=r["name"],
            description=r["description"],
            enabled=bool(r["enabled"]),
            priority=int(r["priority"]),
            conditions=RuleConditions.model_validate(json.loads(r["conditions_json"])),
            actions=RuleActions.model_validate(json.loads(r["actions_json"])),
            match_count=int(r["match_count"]),
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def list_rules(self) -> list[RuleResponse]:
        with self.db.connection() as conn:
            rows = conn.execute("SELECT * FROM rules ORDER BY priority ASC, name ASC").fetchall()
            return [self._row_to_rule(r) for r in rows]

    def create_rule(
        self,
        *,
        name: str,
        description: str,
        enabled: bool,
        priority: int,
        conditions: RuleConditions,
        actions: RuleActions,
    ) -> RuleResponse:
        now = utc_now_iso()
        rid = uuid.uuid4().hex
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO rules (id, name, description, enabled, priority, conditions_json, actions_json, match_count, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    rid,
                    name.strip(),
                    description.strip(),
                    int(enabled),
                    priority,
                    conditions.model_dump_json(),
                    actions.model_dump_json(),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM rules WHERE id = ?", (rid,)).fetchone()
            return self._row_to_rule(row)

    def update_rule(
        self,
        rule_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        enabled: bool | None = None,
        priority: int | None = None,
        conditions: RuleConditions | None = None,
        actions: RuleActions | None = None,
    ) -> RuleResponse | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
            if not row:
                return None
            conn.execute(
                """
                UPDATE rules SET
                    name = ?, description = ?, enabled = ?, priority = ?,
                    conditions_json = ?, actions_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    row["name"] if name is None else name.strip(),
                    row["description"] if description is None else description.strip(),
                    row["enabled"] if enabled is None else int(enabled),
                    row["priority"] if priority is None else priority,
                    row["conditions_json"] if conditions is None else conditions.model_dump_json(),
                    row["actions_json"] if actions is None else actions.model_dump_json(),
                    utc_now_iso(),
                    rule_id,
                ),
            )
            updated = conn.execute("SELECT * FROM rules WHERE id = ?", (rule_id,)).fetchone()
            return self._row_to_rule(updated)

    def delete_rule(self, rule_id: str) -> bool:
        with self.db.connection() as conn:
            cur = conn.execute("DELETE FROM rules WHERE id = ?", (rule_id,))
            return cur.rowcount > 0

    def rerun_all_rules(self) -> dict[str, int]:
        """Re-apply all enabled rules across the entire archive (preserves manual tags)."""
        now = utc_now_iso()
        matched_pairs = 0
        with self.db.connection() as conn:
            conn.execute("DELETE FROM message_tags WHERE source = 'rule'")
            conn.execute("UPDATE rules SET match_count = 0")
            rules = self._load_rules_raw(conn)
            counts: dict[str, int] = {}
            rows = conn.execute(
                """
                SELECT m.id, a.email AS account_email, m.from_email, m.sender_display,
                       m.sender_folded, m.recipients_folded, m.subject, m.subject_folded,
                       m.plain_body, m.body_folded, m.gmail_labels_json, m.language, m.has_attachments
                FROM messages m JOIN accounts a ON a.id = m.account_id
                """
            ).fetchall()
            for r in rows:
                evals = evaluate_rules(
                    rules,
                    {
                        "account_email": r["account_email"],
                        "from_email": r["from_email"],
                        "sender_display": r["sender_display"],
                        "sender_folded": r["sender_folded"],
                        "recipients_folded": r["recipients_folded"],
                        "subject": r["subject"],
                        "subject_folded": r["subject_folded"],
                        "plain_body": r["plain_body"],
                        "body_folded": r["body_folded"],
                        "gmail_labels": json.loads(r["gmail_labels_json"] or "[]"),
                        "language": r["language"],
                        "has_attachments": bool(r["has_attachments"]),
                    },
                )
                for ev in evals:
                    counts[ev.rule_id] = counts.get(ev.rule_id, 0) + 1
                    matched_pairs += 1
                    for tag in ev.tags:
                        norm = self._ensure_tag_row(conn, tag)
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO message_tags (message_id, tag_name, source, rule_id, created_at)
                            VALUES (?, ?, 'rule', ?, ?)
                            """,
                            (r["id"], norm, ev.rule_id, now),
                        )
            for rid, cnt in counts.items():
                conn.execute("UPDATE rules SET match_count = ? WHERE id = ?", (cnt, rid))
            # Remove orphaned auto tags only if unused? Keep tags table intact so user colors stay.
            return {"messages_scanned": len(rows), "rule_matches": matched_pairs}

    # --- API Keys ---

    def create_api_key(
        self,
        *,
        name: str,
        role: str = "read",
        account_scope: list[str] | None = None,
        tag_scope: list[str] | None = None,
        expires_in_days: int | None = None,
    ) -> tuple[ApiKeyInfo, str]:
        secret, prefix, key_hash = generate_api_key()
        kid = uuid.uuid4().hex
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        expires_at = (now_dt + timedelta(days=expires_in_days)).isoformat() if expires_in_days else None
        acc_scope = [a.strip() for a in (account_scope or []) if a.strip()]
        t_scope = [normalize_tag(t) for t in (tag_scope or []) if normalize_tag(t)]
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO api_keys (id, name, key_prefix, key_hash, role, account_scope_json, tag_scope_json, enabled, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (kid, name.strip(), prefix, key_hash, role, json.dumps(acc_scope), json.dumps(t_scope), expires_at, now),
            )
            info = ApiKeyInfo(
                id=kid,
                name=name.strip(),
                key_prefix=prefix,
                role=role,
                account_scope=acc_scope,
                tag_scope=t_scope,
                enabled=True,
                expires_at=expires_at,
                last_used_at=None,
                created_at=now,
            )
            return info, secret

    def list_api_keys(self) -> list[ApiKeyInfo]:
        with self.db.connection() as conn:
            rows = conn.execute("SELECT * FROM api_keys ORDER BY created_at DESC").fetchall()
            return [
                ApiKeyInfo(
                    id=r["id"],
                    name=r["name"],
                    key_prefix=r["key_prefix"],
                    role=r["role"],
                    account_scope=json.loads(r["account_scope_json"] or "[]"),
                    tag_scope=json.loads(r["tag_scope_json"] or "[]"),
                    enabled=bool(r["enabled"]),
                    expires_at=r["expires_at"],
                    last_used_at=r["last_used_at"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    def lookup_api_key(self, plaintext_key: str) -> dict[str, Any] | None:
        digest = hash_api_key(plaintext_key)
        now = utc_now_iso()
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT * FROM api_keys WHERE key_hash = ? AND enabled = 1",
                (digest,),
            ).fetchone()
            if not row:
                return None
            if row["expires_at"] and row["expires_at"] < now:
                return None
            conn.execute(
                "UPDATE api_keys SET last_used_at = ? WHERE id = ?",
                (now, row["id"]),
            )
            return {
                "id": row["id"],
                "name": row["name"],
                "role": row["role"],
                "account_scope": json.loads(row["account_scope_json"] or "[]"),
                "tag_scope": json.loads(row["tag_scope_json"] or "[]"),
            }

    def revoke_api_key(self, key_id: str) -> bool:
        with self.db.connection() as conn:
            cur = conn.execute("DELETE FROM api_keys WHERE id = ?", (key_id,))
            return cur.rowcount > 0

    # --- User Accounts & Sessions ---

    def _row_to_user(self, r: sqlite3.Row) -> UserInfo:
        return UserInfo(
            id=r["id"],
            username=r["username"],
            display_name=r["display_name"],
            role="admin" if r["role"] == "admin" else "read",
            account_scope=json.loads(r["account_scope_json"] or "[]"),
            tag_scope=json.loads(r["tag_scope_json"] or "[]"),
            enabled=bool(r["enabled"]),
            totp_enabled=bool(r["totp_enabled"]),
            created_at=r["created_at"],
            last_login_at=r["last_login_at"],
        )

    def count_users(self) -> int:
        with self.db.connection() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])

    def list_users(self) -> list[UserInfo]:
        with self.db.connection() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at ASC").fetchall()
            return [self._row_to_user(r) for r in rows]

    def get_user(self, user_id: str) -> UserInfo | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(row) if row else None

    def create_user(
        self,
        *,
        username: str,
        password: str,
        display_name: str = "",
        role: str = "read",
        account_scope: list[str] | None = None,
        tag_scope: list[str] | None = None,
    ) -> UserInfo:
        uname = (username or "").strip()
        if not re.match(r"^[a-zA-Z0-9._-]{3,32}$", uname):
            raise ValueError("Username must be 3-32 characters (letters, digits, ., _, -).")
        if len(password or "") < 8:
            raise ValueError("Password must be at least 8 characters.")
        eff_role = "admin" if role == "admin" else "read"
        uid = uuid.uuid4().hex
        now = utc_now_iso()
        acc_scope = [a.strip() for a in (account_scope or []) if a.strip()]
        t_scope = [normalize_tag(t) for t in (tag_scope or []) if normalize_tag(t)]
        pw_hash = hash_password(password)
        with self.db.connection() as conn:
            exists = conn.execute("SELECT 1 FROM users WHERE username = ?", (uname,)).fetchone()
            if exists:
                raise FileExistsError("Username already exists.")
            conn.execute(
                """
                INSERT INTO users (
                    id, username, display_name, password_hash, role,
                    account_scope_json, tag_scope_json, enabled, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (
                    uid,
                    uname,
                    (display_name or uname).strip(),
                    pw_hash,
                    eff_role,
                    json.dumps(acc_scope),
                    json.dumps(t_scope),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            return self._row_to_user(row)

    def authenticate_user(self, username: str, password: str) -> UserInfo | None:
        uname = (username or "").strip()
        if not uname or not password:
            return None
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE username = ?", (uname,)).fetchone()
            if not row or not row["enabled"]:
                return None
            if not verify_password(password, row["password_hash"]):
                return None
            conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (utc_now_iso(), row["id"]))
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
            return self._row_to_user(updated)

    def update_user(
        self,
        user_id: str,
        *,
        display_name: str | None = None,
        role: str | None = None,
        enabled: bool | None = None,
        password: str | None = None,
        account_scope: list[str] | None = None,
        tag_scope: list[str] | None = None,
    ) -> UserInfo | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                return None
            new_role = row["role"] if role is None else ("admin" if role == "admin" else "read")
            new_enabled = bool(row["enabled"]) if enabled is None else bool(enabled)
            if row["role"] == "admin" and row["enabled"] and (new_role != "admin" or not new_enabled):
                other_admins = conn.execute(
                    "SELECT COUNT(*) FROM users WHERE role = 'admin' AND enabled = 1 AND id != ?",
                    (user_id,),
                ).fetchone()[0]
                if other_admins == 0:
                    raise ValueError("Cannot disable or demote the last enabled admin user.")
            new_name = row["display_name"] if display_name is None else display_name.strip()
            new_acc = row["account_scope_json"] if account_scope is None else json.dumps([a.strip() for a in account_scope if a.strip()])
            new_tags = row["tag_scope_json"] if tag_scope is None else json.dumps([normalize_tag(t) for t in tag_scope if normalize_tag(t)])
            new_pw = row["password_hash"] if not password else hash_password(password)
            conn.execute(
                """
                UPDATE users SET
                    display_name = ?, role = ?, enabled = ?, password_hash = ?,
                    account_scope_json = ?, tag_scope_json = ?
                WHERE id = ?
                """,
                (new_name, new_role, int(new_enabled), new_pw, new_acc, new_tags, user_id),
            )
            if not new_enabled or password:
                conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (user_id,))
            updated = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return self._row_to_user(updated)

    def delete_user(self, user_id: str) -> bool:
        with self.db.connection() as conn:
            row = conn.execute("SELECT role, enabled FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                return False
            if row["role"] == "admin" and row["enabled"]:
                other_admins = conn.execute(
                    "SELECT COUNT(*) FROM users WHERE role = 'admin' AND enabled = 1 AND id != ?",
                    (user_id,),
                ).fetchone()[0]
                if other_admins == 0:
                    raise ValueError("Cannot delete the last enabled admin user.")
            cur = conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            return cur.rowcount > 0

    def change_user_password(
        self,
        user_id: str,
        current_password: str,
        new_password: str,
        *,
        keep_token: str | None = None,
    ) -> bool:
        if len(new_password or "") < 8:
            raise ValueError("New password must be at least 8 characters.")
        with self.db.connection() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row or not verify_password(current_password, row["password_hash"]):
                return False
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(new_password), user_id))
            if keep_token:
                conn.execute(
                    "DELETE FROM user_sessions WHERE user_id = ? AND token_hash != ?",
                    (user_id, hash_api_key(keep_token)),
                )
            else:
                conn.execute("DELETE FROM user_sessions WHERE user_id = ?", (user_id,))
            return True

    def create_session(self, user_id: str, *, user_agent: str = "", ttl_days: int = 30) -> str:
        raw_token, digest = generate_session_token()
        now_dt = datetime.now(timezone.utc)
        exp_dt = now_dt + timedelta(days=ttl_days)
        with self.db.connection() as conn:
            conn.execute("DELETE FROM user_sessions WHERE expires_at < ?", (now_dt.isoformat(),))
            conn.execute(
                """
                INSERT INTO user_sessions (token_hash, user_id, user_agent, created_at, expires_at, last_seen_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (digest, user_id, (user_agent or "")[:240], now_dt.isoformat(), exp_dt.isoformat(), now_dt.isoformat()),
            )
        return raw_token

    def lookup_session(self, raw_token: str) -> dict[str, Any] | None:
        if not raw_token:
            return None
        digest = hash_api_key(raw_token)
        now = utc_now_iso()
        with self.db.connection() as conn:
            row = conn.execute(
                """
                SELECT s.token_hash, s.expires_at, u.id AS user_id, u.username, u.display_name,
                       u.role, u.account_scope_json, u.tag_scope_json, u.enabled, u.totp_enabled
                FROM user_sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ?
                """,
                (digest,),
            ).fetchone()
            if not row:
                return None
            if not row["enabled"] or row["expires_at"] < now:
                conn.execute("DELETE FROM user_sessions WHERE token_hash = ?", (digest,))
                return None
            conn.execute("UPDATE user_sessions SET last_seen_at = ? WHERE token_hash = ?", (now, digest))
            return {
                "user_id": row["user_id"],
                "username": row["username"],
                "display_name": row["display_name"],
                "role": row["role"],
                "totp_enabled": bool(row["totp_enabled"]),
                "account_scope": json.loads(row["account_scope_json"] or "[]"),
                "tag_scope": json.loads(row["tag_scope_json"] or "[]"),
            }

    def revoke_session(self, raw_token: str) -> bool:
        if not raw_token:
            return False
        with self.db.connection() as conn:
            cur = conn.execute("DELETE FROM user_sessions WHERE token_hash = ?", (hash_api_key(raw_token),))
            return cur.rowcount > 0

    def list_user_sessions(self, user_id: str, *, current_token: str | None = None) -> list[SessionInfo]:
        cur_hash = hash_api_key(current_token) if current_token else ""
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM user_sessions WHERE user_id = ? ORDER BY last_seen_at DESC",
                (user_id,),
            ).fetchall()
            return [
                SessionInfo(
                    token_prefix=r["token_hash"][:12],
                    user_agent=r["user_agent"],
                    created_at=r["created_at"],
                    expires_at=r["expires_at"],
                    last_seen_at=r["last_seen_at"],
                    is_current=(r["token_hash"] == cur_hash),
                )
                for r in rows
            ]

    def revoke_session_by_prefix(self, user_id: str, prefix: str) -> bool:
        if not prefix or len(prefix) < 6:
            return False
        with self.db.connection() as conn:
            cur = conn.execute(
                "DELETE FROM user_sessions WHERE user_id = ? AND token_hash LIKE ?",
                (user_id, f"{prefix}%"),
            )
            return cur.rowcount > 0

    # --- Optional TOTP 2FA ---

    def set_pending_totp_secret(self, user_id: str, secret: str, *, backend: str = "dpapi", secrets_key: str = "") -> None:
        stored = protect_secret_text(secret, backend=backend, secrets_key=secrets_key)
        with self.db.connection() as conn:
            conn.execute("UPDATE users SET totp_secret = ? WHERE id = ?", (stored, user_id))

    def enable_totp(self, user_id: str, code: str, *, secrets_key: str = "") -> list[str] | None:
        with self.db.connection() as conn:
            row = conn.execute("SELECT totp_secret FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row or not row["totp_secret"]:
                return None
            secret = unprotect_secret_text(row["totp_secret"], secrets_key=secrets_key)
            if not verify_totp_code(secret, code):
                return None
            plain_codes, hashes = generate_recovery_codes(8)
            conn.execute(
                "UPDATE users SET totp_enabled = 1, totp_recovery_hashes_json = ? WHERE id = ?",
                (json.dumps(hashes), user_id),
            )
            return plain_codes

    def verify_user_totp(self, user_id: str, code: str, *, secrets_key: str = "") -> bool:
        """Accept a valid 6-digit TOTP code OR consume a one-time recovery code."""
        clean = (code or "").strip().upper()
        if not clean:
            return False
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT totp_secret, totp_enabled, totp_recovery_hashes_json FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if not row or not row["totp_enabled"] or not row["totp_secret"]:
                return True
            secret = unprotect_secret_text(row["totp_secret"], secrets_key=secrets_key)
            if verify_totp_code(secret, clean):
                return True
            # Check one-time recovery codes
            digest = hash_api_key(clean)
            hashes: list[str] = json.loads(row["totp_recovery_hashes_json"] or "[]")
            if digest in hashes:
                hashes.remove(digest)
                conn.execute(
                    "UPDATE users SET totp_recovery_hashes_json = ? WHERE id = ?",
                    (json.dumps(hashes), user_id),
                )
                return True
            return False

    def disable_totp(self, user_id: str, password: str, code: str, *, secrets_key: str = "") -> bool:
        with self.db.connection() as conn:
            row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row or not verify_password(password, row["password_hash"]):
                return False
        if not self.verify_user_totp(user_id, code, secrets_key=secrets_key):
            return False
        with self.db.connection() as conn:
            conn.execute(
                "UPDATE users SET totp_enabled = 0, totp_secret = NULL, totp_recovery_hashes_json = '[]' WHERE id = ?",
                (user_id,),
            )
            return True

    # --- Security Audit Log (never stores email bodies, tokens, or passwords) ---

    def log_security_event(self, event_type: str, *, actor: str = "", client_ip: str = "", detail: str = "") -> None:
        safe_detail = redact_secrets(detail)[:240]
        with self.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO security_events (id, event_type, actor, client_ip, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (uuid.uuid4().hex, event_type[:64], actor[:80], client_ip[:64], safe_detail, utc_now_iso()),
            )
            # Keep audit table bounded to the latest 5,000 events
            conn.execute(
                """
                DELETE FROM security_events WHERE id NOT IN (
                    SELECT id FROM security_events ORDER BY created_at DESC LIMIT 5000
                )
                """
            )

    def list_security_events(self, *, limit: int = 80) -> list[AuditEventInfo]:
        lim = max(1, min(int(limit), 200))
        with self.db.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM security_events ORDER BY created_at DESC LIMIT ?",
                (lim,),
            ).fetchall()
            return [
                AuditEventInfo(
                    id=r["id"],
                    event_type=r["event_type"],
                    actor=r["actor"],
                    client_ip=r["client_ip"],
                    detail=r["detail"],
                    created_at=r["created_at"],
                )
                for r in rows
            ]

    # --- Stats ---

    def get_stats(
        self,
        *,
        scope_account_ids: list[str] | None = None,
        scope_tags: list[str] | None = None,
    ) -> dict[str, Any]:
        cache_key = (tuple(scope_account_ids or ()), tuple(scope_tags or ()))
        cached = self._stats_cache.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < 15.0:
            return cached[1]

        clauses, params = self._scope_clauses(scope_account_ids=scope_account_ids, scope_tags=scope_tags)
        where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self.db.connection() as conn:
            total_messages = conn.execute(f"SELECT COUNT(*) FROM messages m {where_sql}", tuple(params)).fetchone()[0]
            total_threads = conn.execute(f"SELECT COUNT(DISTINCT m.thread_id) FROM messages m {where_sql}", tuple(params)).fetchone()[0]
            total_attachments = conn.execute(
                f"SELECT COUNT(*) FROM attachments att JOIN messages m ON m.id = att.message_id {where_sql}",
                tuple(params),
            ).fetchone()[0]
            if scope_account_ids:
                ph = ",".join("?" for _ in scope_account_ids)
                total_accounts = conn.execute(f"SELECT COUNT(*) FROM accounts WHERE id IN ({ph})", tuple(scope_account_ids)).fetchone()[0]
            else:
                total_accounts = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
            total_rules = conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0]
            blob_totals = conn.execute(
                "SELECT COALESCE(SUM(byte_size), 0), COALESCE(SUM(compressed_size), 0) FROM raw_blobs"
            ).fetchone()
            lang_rows = conn.execute(
                f"SELECT m.language, COUNT(*) AS cnt FROM messages m {where_sql} GROUP BY m.language ORDER BY cnt DESC",
                tuple(params),
            ).fetchall()
            label_rows = conn.execute(f"SELECT m.gmail_labels_json FROM messages m {where_sql}", tuple(params)).fetchall()
            label_counts: dict[str, int] = {}
            for lr in label_rows:
                for lbl in json.loads(lr["gmail_labels_json"] or "[]"):
                    label_counts[lbl] = label_counts.get(lbl, 0) + 1
            sorted_labels = dict(sorted(label_counts.items(), key=lambda kv: kv[1], reverse=True))

            folder_row = conn.execute(
                f"""
                SELECT
                    SUM(CASE WHEN m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 THEN 1 ELSE 0 END) AS all_mail,
                    SUM(CASE WHEN m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 AND m.in_inbox = 1 THEN 1 ELSE 0 END) AS inbox,
                    SUM(CASE WHEN m.is_spam = 0 AND m.in_trash = 0 AND m.is_starred = 1 THEN 1 ELSE 0 END) AS starred,
                    SUM(CASE WHEN m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 AND m.is_important = 1 THEN 1 ELSE 0 END) AS important,
                    SUM(CASE WHEN m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 AND m.is_purchase = 1 THEN 1 ELSE 0 END) AS purchases,
                    SUM(CASE WHEN m.is_spam = 1 THEN 1 ELSE 0 END) AS spam,
                    SUM(CASE WHEN m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 AND m.in_inbox = 1 AND m.category = 'primary' THEN 1 ELSE 0 END) AS cat_primary,
                    SUM(CASE WHEN m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 AND m.in_inbox = 1 AND m.category = 'promotions' THEN 1 ELSE 0 END) AS cat_promotions,
                    SUM(CASE WHEN m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 AND m.in_inbox = 1 AND m.category = 'social' THEN 1 ELSE 0 END) AS cat_social,
                    SUM(CASE WHEN m.is_spam = 0 AND m.in_trash = 0 AND m.in_draft = 0 AND m.in_inbox = 1 AND m.category = 'updates' THEN 1 ELSE 0 END) AS cat_updates
                FROM messages m {where_sql}
                """,
                tuple(params),
            ).fetchone()
            folders = {
                "all_mail": int(folder_row["all_mail"] or 0),
                "inbox": int(folder_row["inbox"] or 0),
                "starred": int(folder_row["starred"] or 0),
                "important": int(folder_row["important"] or 0),
                "purchases": int(folder_row["purchases"] or 0),
                "spam": int(folder_row["spam"] or 0),
            }
            inbox_categories = {
                "primary": int(folder_row["cat_primary"] or 0),
                "promotions": int(folder_row["cat_promotions"] or 0),
                "social": int(folder_row["cat_social"] or 0),
                "updates": int(folder_row["cat_updates"] or 0),
            }

        top_tags = self.list_tags(scope_account_ids=scope_account_ids, scope_tags=scope_tags)
        result = {
            "total_messages": int(total_messages),
            "total_threads": int(total_threads),
            "total_accounts": int(total_accounts),
            "total_attachments": int(total_attachments),
            "total_tags": len(top_tags),
            "total_rules": int(total_rules),
            "raw_bytes_original": int(blob_totals[0] or 0),
            "raw_bytes_compressed": int(blob_totals[1] or 0),
            "languages": {r["language"]: int(r["cnt"]) for r in lang_rows},
            "gmail_labels": sorted_labels,
            "folders": folders,
            "inbox_categories": inbox_categories,
            "top_tags": top_tags[:20],
        }
        self._stats_cache[cache_key] = (time.monotonic(), result)
        return result
