"""SQLite database initialization and WAL-mode connection management."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL DEFAULT 'gmail',
    email TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL DEFAULT '',
    credentials_path TEXT NOT NULL DEFAULT '',
    token_path TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    history_id TEXT,
    backfill_page_token TEXT,
    backfill_done INTEGER NOT NULL DEFAULT 0,
    total_messages_estimate INTEGER,
    sync_interval_seconds INTEGER,
    last_sync_at TEXT,
    last_sync_status TEXT NOT NULL DEFAULT 'idle',
    last_error TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS raw_blobs (
    sha256 TEXT PRIMARY KEY,
    rel_path TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    compressed_size INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    provider_message_id TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    rfc_message_id TEXT,
    in_reply_to TEXT,
    references_json TEXT NOT NULL DEFAULT '[]',
    subject TEXT NOT NULL DEFAULT '',
    subject_folded TEXT NOT NULL DEFAULT '',
    from_name TEXT NOT NULL DEFAULT '',
    from_email TEXT NOT NULL DEFAULT '',
    sender_display TEXT NOT NULL DEFAULT '',
    sender_folded TEXT NOT NULL DEFAULT '',
    to_json TEXT NOT NULL DEFAULT '[]',
    cc_json TEXT NOT NULL DEFAULT '[]',
    recipients_folded TEXT NOT NULL DEFAULT '',
    date_utc TEXT NOT NULL,
    date_ts INTEGER NOT NULL,
    snippet TEXT NOT NULL DEFAULT '',
    plain_body TEXT NOT NULL DEFAULT '',
    body_folded TEXT NOT NULL DEFAULT '',
    markdown_body TEXT NOT NULL DEFAULT '',
    html_body TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'unknown',
    raw_sha256 TEXT NOT NULL REFERENCES raw_blobs(sha256),
    content_sha256 TEXT NOT NULL,
    has_attachments INTEGER NOT NULL DEFAULT 0,
    gmail_labels_json TEXT NOT NULL DEFAULT '[]',
    in_inbox INTEGER NOT NULL DEFAULT 1,
    inbox_override INTEGER,
    is_starred INTEGER NOT NULL DEFAULT 0,
    is_important INTEGER NOT NULL DEFAULT 0,
    important_score INTEGER NOT NULL DEFAULT 0,
    important_override INTEGER,
    is_purchase INTEGER NOT NULL DEFAULT 0,
    is_spam INTEGER NOT NULL DEFAULT 0,
    spam_override INTEGER,
    in_trash INTEGER NOT NULL DEFAULT 0,
    in_draft INTEGER NOT NULL DEFAULT 0,
    is_sent INTEGER NOT NULL DEFAULT 0,
    category TEXT NOT NULL DEFAULT 'primary',
    size_estimate INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(account_id, provider_message_id)
);

CREATE INDEX IF NOT EXISTS idx_messages_date_ts ON messages(date_ts DESC);
CREATE INDEX IF NOT EXISTS idx_messages_thread_id ON messages(thread_id, date_ts ASC);
CREATE INDEX IF NOT EXISTS idx_messages_account_date ON messages(account_id, date_ts DESC);
CREATE INDEX IF NOT EXISTS idx_messages_account_thread_date ON messages(account_id, thread_id, date_ts DESC, id);
CREATE INDEX IF NOT EXISTS idx_messages_feed_cover ON messages(date_ts DESC, account_id, thread_id, id, content_sha256, has_attachments, language, gmail_labels_json);
CREATE INDEX IF NOT EXISTS idx_messages_rfc_id ON messages(rfc_message_id);
CREATE INDEX IF NOT EXISTS idx_messages_content_sha ON messages(content_sha256);
CREATE INDEX IF NOT EXISTS idx_messages_from_email ON messages(from_email);
CREATE INDEX IF NOT EXISTS idx_messages_lang ON messages(language);

CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    subject_folded,
    body_folded,
    sender_folded,
    recipients_folded,
    tokenize='trigram'
);

CREATE TABLE IF NOT EXISTS attachments (
    id TEXT PRIMARY KEY,
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    sha256 TEXT NOT NULL,
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    content_id TEXT,
    is_inline INTEGER NOT NULL DEFAULT 0,
    storage_rel_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_attachments_message ON attachments(message_id);
CREATE INDEX IF NOT EXISTS idx_attachments_sha ON attachments(sha256);

CREATE TABLE IF NOT EXISTS tags (
    name TEXT PRIMARY KEY,
    color TEXT NOT NULL DEFAULT '#9ea6ff',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS message_tags (
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    tag_name TEXT NOT NULL REFERENCES tags(name) ON DELETE CASCADE,
    source TEXT NOT NULL DEFAULT 'manual',
    rule_id TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (message_id, tag_name)
);

CREATE INDEX IF NOT EXISTS idx_message_tags_tag ON message_tags(tag_name);

CREATE TABLE IF NOT EXISTS rules (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    priority INTEGER NOT NULL DEFAULT 100,
    conditions_json TEXT NOT NULL,
    actions_json TEXT NOT NULL,
    match_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS api_keys (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    key_prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL DEFAULT 'read',
    account_scope_json TEXT NOT NULL DEFAULT '[]',
    tag_scope_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    expires_at TEXT,
    last_used_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sender_logos (
    domain TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'none',
    has_vmc INTEGER NOT NULL DEFAULT 0,
    content_type TEXT,
    rel_path TEXT,
    logo_url TEXT,
    byte_size INTEGER NOT NULL DEFAULT 0,
    fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS message_translations (
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    target_lang TEXT NOT NULL,
    provider TEXT NOT NULL,
    translated_subject TEXT NOT NULL DEFAULT '',
    translated_body TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (message_id, target_lang, provider)
);

CREATE TABLE IF NOT EXISTS deleted_messages (
    account_id TEXT NOT NULL,
    provider_message_id TEXT NOT NULL,
    deleted_at TEXT NOT NULL,
    PRIMARY KEY (account_id, provider_message_id)
);

CREATE TABLE IF NOT EXISTS sender_prefs (
    sender_key TEXT PRIMARY KEY,
    is_vip INTEGER NOT NULL DEFAULT 0,
    sender_weight INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'read',
    account_scope_json TEXT NOT NULL DEFAULT '[]',
    tag_scope_json TEXT NOT NULL DEFAULT '[]',
    enabled INTEGER NOT NULL DEFAULT 1,
    totp_secret TEXT,
    totp_enabled INTEGER NOT NULL DEFAULT 0,
    totp_recovery_hashes_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS user_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    user_agent TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id);

CREATE TABLE IF NOT EXISTS security_events (
    id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    actor TEXT NOT NULL DEFAULT '',
    client_ip TEXT NOT NULL DEFAULT '',
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_security_events_created ON security_events(created_at DESC);
"""


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA secure_delete=ON;")
    conn.execute("PRAGMA busy_timeout=10000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA cache_size=-65536;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA mmap_size=268435456;")
    return conn


class Database:
    """Thin SQLite manager with WAL mode and schema bootstrapping."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.init_schema()

    def init_schema(self) -> None:
        with self.connection() as conn:
            conn.executescript(SCHEMA_SQL)
            _ensure_column(conn, "accounts", "sync_interval_seconds", "INTEGER")
            _ensure_column(conn, "messages", "in_inbox", "INTEGER NOT NULL DEFAULT 1")
            _ensure_column(conn, "messages", "inbox_override", "INTEGER")
            _ensure_column(conn, "messages", "is_starred", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "messages", "is_important", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "messages", "important_score", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "messages", "important_override", "INTEGER")
            _ensure_column(conn, "messages", "is_purchase", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "messages", "is_spam", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "messages", "spam_override", "INTEGER")
            _ensure_column(conn, "messages", "in_trash", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "messages", "in_draft", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "messages", "is_sent", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "messages", "category", "TEXT NOT NULL DEFAULT 'primary'")
            _ensure_column(conn, "api_keys", "expires_at", "TEXT")
            _ensure_column(conn, "users", "totp_secret", "TEXT")
            _ensure_column(conn, "users", "totp_enabled", "INTEGER NOT NULL DEFAULT 0")
            _ensure_column(conn, "users", "totp_recovery_hashes_json", "TEXT NOT NULL DEFAULT '[]'")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_folders ON messages(is_spam, in_trash, in_draft, in_inbox, is_starred, is_important, is_purchase, date_ts DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_category ON messages(is_spam, in_trash, in_draft, in_inbox, category, date_ts DESC)"
            )
            conn.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', '2')"
            )
            conn.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('schema_version', '2')"
            )

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        conn = connect(self.db_path)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
