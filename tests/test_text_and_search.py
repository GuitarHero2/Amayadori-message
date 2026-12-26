"""Unit tests for multilingual search (ES/EN/SV/JA), diacritic folding, and HTML->Markdown parsing."""

from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

from amayadori_messages.connectors import FetchedRawMessage
from amayadori_messages.db import Database
from amayadori_messages.repository import MessageRepository
from amayadori_messages.storage import BlobStore
from amayadori_messages.text import fold_text, parse_raw_email


def _make_raw(
    *,
    subject: str,
    body: str,
    sender: str = "Sender <sender@example.com>",
    to: str = "nozomi@example.com",
    msg_id: str = "<1@example.com>",
    html_body: str | None = None,
) -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = sender
    m["To"] = to
    m["Message-ID"] = msg_id
    m["Date"] = "Fri, 25 Dec 2026 09:00:00 +0000"
    m.set_content(body)
    if html_body:
        m.add_alternative(html_body, subtype="html")
    return m.as_bytes()


def test_fold_text_spanish_swedish_japanese() -> None:
    assert fold_text("Mañana en Málaga") == "manana en malaga"
    assert fold_text("Malmö & Göteborg får") == "malmo & goteborg far"
    assert fold_text("東京駅の請求書") == "東京駅の請求書"


def test_multilingual_search_and_short_kanji_fallback(tmp_path: Path) -> None:
    db = Database(tmp_path / "messages.db")
    blobs = BlobStore(tmp_path / "raw", tmp_path / "att")
    repo = MessageRepository(db, blobs)
    acc = repo.ensure_account(email="me@gmail.com")

    samples = [
        ("m1", "t1", "Reunión de mañana", "Confirmación del envío a Málaga.", "ana@ejemplo.es", ["INBOX"]),
        ("m2", "t2", "Kvitto från Malmö", "Tack för ditt köp. Får vi skicka faktura?", "shop@butik.se", ["INBOX"]),
        ("m3", "t3", "Far och son", "Gamla brev från Göteborg.", "far@butik.se", ["INBOX"]),
        ("m4", "t4", "請求書のお知らせ", "今月の雨宿りサービスの請求です。東京駅オフィスより。", "billing@amayadori.jp", ["INBOX", "IMPORTANT"]),
        ("m5", "t5", "Weekly update", "Here is your English summary.", "news@example.com", ["CATEGORY_UPDATES"]),
    ]
    for mid, tid, subj, body, sender, labels in samples:
        repo.ingest_raw_message(
            acc.id,
            FetchedRawMessage(
                provider_message_id=mid,
                thread_id=tid,
                raw_bytes=_make_raw(subject=subj, body=body, sender=sender, msg_id=f"<{mid}@x>"),
                gmail_labels=labels,
            ),
        )

    # Spanish accent-insensitive
    items, total = repo.search_messages(q="manana malaga")
    assert total == 1 and items[0].provider_message_id == "m1"

    # Swedish accent-insensitive vs exact diacritics
    items, total = repo.search_messages(q="malmo")
    assert total == 1 and items[0].provider_message_id == "m2"

    items_fold, total_fold = repo.search_messages(q="far", exact_diacritics=False)
    assert total_fold == 2  # matches both "får" and "Far"

    items_exact, total_exact = repo.search_messages(q="får", exact_diacritics=True)
    assert total_exact == 1 and items_exact[0].provider_message_id == "m2"

    # Japanese 3+ char trigram AND 1-2 char kanji fallback
    items_jp3, total_jp3 = repo.search_messages(q="請求書")
    assert total_jp3 == 1 and items_jp3[0].provider_message_id == "m4"

    items_jp2, total_jp2 = repo.search_messages(q="請求")
    assert total_jp2 == 1 and items_jp2[0].provider_message_id == "m4"

    items_jp1, total_jp1 = repo.search_messages(q="雨")
    assert total_jp1 == 1 and items_jp1[0].provider_message_id == "m4"

    # Structured operators
    items_lang, total_lang = repo.search_messages(q="lang:ja label:IMPORTANT")
    assert total_lang == 1 and items_lang[0].provider_message_id == "m4"

    # Punctuation never crashes FTS5
    items_punct, _ = repo.search_messages(q='hello "(world)" @test-123')
    assert isinstance(items_punct, list)


def test_parse_html_fallback_to_markdown() -> None:
    raw = _make_raw(
        subject="HTML only stub",
        body="Please use an email client supporting HTML email.",
        html_body="<html><body><style>.x{color:red}</style><h2>Invoice</h2><p>View <a href='https://example.com/inv'>receipt</a></p></body></html>",
    )
    parsed = parse_raw_email(raw)
    assert "Invoice" in parsed.markdown_body
    assert "[receipt](https://example.com/inv)" in parsed.markdown_body
    assert "color:red" not in parsed.markdown_body


def test_make_snippet_unescapes_html_entities() -> None:
    from amayadori_messages.text import make_snippet

    assert make_snippet("Don&#39;t miss &amp; &quot;save&quot;!") == 'Don\'t miss & "save"!'
