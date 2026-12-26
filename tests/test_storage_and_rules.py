"""Tests for immutable raw .eml.gz archiving, SHA-256 attachment dedup, rules, and full reindex."""

from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

from amayadori_messages.connectors import FetchedRawMessage
from amayadori_messages.db import Database
from amayadori_messages.models import RuleActions, RuleConditions
from amayadori_messages.repository import MessageRepository
from amayadori_messages.storage import BlobStore


def _make_email_with_attachment(mid: str, subject: str, sender: str, payload: bytes, filename: str = "receipt.pdf") -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = sender
    m["To"] = "nozomi@gmail.com"
    m["Message-ID"] = f"<{mid}@test>"
    m["Date"] = "Fri, 25 Dec 2026 08:00:00 +0000"
    m.set_content("See attached receipt.")
    m.add_attachment(payload, maintype="application", subtype="pdf", filename=filename)
    return m.as_bytes()


def test_dedup_attachments_rules_and_reindex(tmp_path: Path) -> None:
    db = Database(tmp_path / "messages.db")
    blobs = BlobStore(tmp_path / "raw", tmp_path / "att")
    repo = MessageRepository(db, blobs)
    acc = repo.ensure_account(email="nozomi@gmail.com")

    shared_pdf = b"%PDF-1.4 same-bytes-everywhere"
    raw1 = _make_email_with_attachment("r1", "Order #101", "Shop <billing@stripe.com>", shared_pdf)
    raw2 = _make_email_with_attachment("r2", "Order #102", "Shop <billing@stripe.com>", shared_pdf, "copy.pdf")

    out1 = repo.ingest_raw_message(acc.id, FetchedRawMessage(provider_message_id="g1", thread_id="t1", raw_bytes=raw1))
    out2 = repo.ingest_raw_message(acc.id, FetchedRawMessage(provider_message_id="g2", thread_id="t2", raw_bytes=raw2))
    assert out1.inserted and out2.inserted

    # Repeated attachment bytes should exist as exactly one blob file on disk
    att_files = [p for p in (tmp_path / "att").rglob("*") if p.is_file()]
    assert len(att_files) == 1

    # Add a manual tag and a rule, then run rules retroactively
    repo.add_tags_to_message(out1.message_id, ["keep-me"])
    repo.create_rule(
        name="Stripe receipts",
        description="",
        enabled=True,
        priority=10,
        conditions=RuleConditions(from_domains=["stripe.com"], has_attachments=True),
        actions=RuleActions(add_tags=["receipt", "finance"], emit_event="rule.receipt"),
    )
    res = repo.rerun_all_rules()
    assert res["messages_scanned"] == 2
    assert res["rule_matches"] == 2

    m1 = repo.get_message(out1.message_id)
    assert m1 is not None
    assert set(m1.tags) == {"keep-me", "receipt", "finance"}

    # Wipe FTS table and corrupt subject in DB, then verify reindex rebuilds cleanly from raw .eml.gz
    with db.connection() as conn:
        conn.execute("DELETE FROM messages_fts")
        conn.execute("UPDATE messages SET subject = 'CORRUPTED' WHERE id = ?", (out1.message_id,))
    reindex_stats = repo.reindex_all()
    assert reindex_stats["reindexed"] == 2
    assert reindex_stats["missing_raw"] == 0

    rebuilt = repo.get_message(out1.message_id)
    assert rebuilt is not None
    assert rebuilt.subject == "Order #101"
    assert "keep-me" in rebuilt.tags and "receipt" in rebuilt.tags

    items, total = repo.search_messages(q="Order tag:receipt")
    assert total == 2
