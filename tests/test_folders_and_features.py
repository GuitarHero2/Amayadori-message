"""Tests for the 6-folder classifier, flags/overrides, deletion tombstones, per-account sync schedule, and HTML nonce resize."""

from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

from fastapi.testclient import TestClient

from amayadori_messages.classifier import classify_message
from amayadori_messages.config import Settings
from amayadori_messages.connectors import FetchedRawMessage
from amayadori_messages.main import create_app


def _make_raw(
    *,
    subject: str,
    sender: str,
    to: str = "nozomi@gmail.com",
    body: str = "Hello world",
    html: str | None = None,
    headers: dict[str, str] | None = None,
    msg_id: str = "<m1@example.com>",
    attachment: tuple[str, bytes, str] | None = None,
) -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = sender
    m["To"] = to
    m["Message-ID"] = msg_id
    for k, v in (headers or {}).items():
        m[k] = v
    m.set_content(body)
    if html:
        m.add_alternative(html, subtype="html")
    if attachment:
        fname, data, mime = attachment
        maintype, subtype = mime.split("/", 1)
        m.add_attachment(data, maintype=maintype, subtype=subtype, filename=fname)
    return m.as_bytes()


def test_classifier_rules_and_edge_cases() -> None:
    # 1. Isolated spf=fail MUST NOT be flagged as spam
    isolated_spf = classify_message(
        account_email="me@gmail.com",
        from_email="friend@example.com",
        from_name="Friend",
        to_emails=["me@gmail.com"],
        cc_emails=[],
        subject="Fwd: photos",
        plain_body="Sending these along.",
        html_body="",
        gmail_labels=["INBOX"],
        attachment_filenames=[],
        headers={"auth_results": "spf=fail dkim=pass dmarc=pass", "has_message_id": True},
    )
    assert isolated_spf.is_spam is False
    assert isolated_spf.in_inbox is True
    assert isolated_spf.is_important is True  # +2 direct to <=5, +1 conversational = 3

    # 2. Combined DMARC fail (reject) -> Spam, hidden from Inbox/Important/Purchases
    dmarc_fail = classify_message(
        account_email="me@gmail.com",
        from_email="spoof@bad.com",
        from_name="PayPal Security",
        to_emails=["me@gmail.com"],
        cc_emails=[],
        subject="Your order #12345 verification code",
        plain_body="Verify now",
        html_body="",
        gmail_labels=["INBOX"],
        attachment_filenames=[],
        headers={"auth_results": "dmarc=fail (p=reject) spf=fail dkim=fail", "reply_to": "scammer@gmail.com"},
    )
    assert dmarc_fail.is_spam is True
    assert dmarc_fail.in_inbox is False
    assert dmarc_fail.is_important is False
    assert dmarc_fail.is_purchase is False

    # 3. Purchase via Schema.org JSON-LD (even with List-Unsubscribe + promo words!)
    schema_purchase = classify_message(
        account_email="me@gmail.com",
        from_email="receipts@shop.com",
        from_name="Shop",
        to_emails=["me@gmail.com"],
        cc_emails=[],
        subject="Order confirmed - 20% off coupon inside",
        plain_body="Thanks for buying!",
        html_body='<script type="application/ld+json">{"@context":"http://schema.org","@type":"Order"}</script>',
        gmail_labels=["INBOX"],
        attachment_filenames=[],
        headers={"list_unsubscribe": True},
    )
    assert schema_purchase.is_purchase is True
    assert schema_purchase.is_important is False  # Purchases alone does NOT trigger Important!

    # 4. Promo email with List-Unsubscribe + % off rejected by Layer 3 anti-promo filter
    promo = classify_message(
        account_email="me@gmail.com",
        from_email="promo@store.com",
        from_name="Store",
        to_emails=["me@gmail.com"],
        cc_emails=[],
        subject="Flash sale! 40% off your order today",
        plain_body="Save €20 today with coupon SAVE20. Shop now!",
        html_body="",
        gmail_labels=["INBOX"],
        attachment_filenames=[],
        headers={"list_unsubscribe": True},
    )
    assert promo.is_purchase is False

    # 5. Purchase with intent + concrete amount + PDF receipt
    receipt = classify_message(
        account_email="me@gmail.com",
        from_email="billing@example.es",
        from_name="Billing",
        to_emails=["me@gmail.com"],
        cc_emails=[],
        subject="Tu factura #AB-9021",
        plain_body="Adjuntamos tu comprobante de pago por 29,99 €.",
        html_body="",
        gmail_labels=["INBOX"],
        attachment_filenames=["factura-9021.pdf"],
        headers={"list_unsubscribe": False},
    )
    assert receipt.is_purchase is True

    # 6. Sent email to others stays out of Inbox; self-sent stays IN Inbox
    sent_out = classify_message(
        account_email="me@gmail.com",
        from_email="me@gmail.com",
        from_name="Me",
        to_emails=["bob@example.com"],
        cc_emails=[],
        subject="Hi Bob",
        plain_body="Hello",
        html_body="",
        gmail_labels=["SENT"],
        attachment_filenames=[],
    )
    assert sent_out.in_inbox is False
    self_sent = classify_message(
        account_email="me@gmail.com",
        from_email="me@gmail.com",
        from_name="Me",
        to_emails=["me@gmail.com"],
        cc_emails=[],
        subject="Note to self",
        plain_body="Remember milk",
        html_body="",
        gmail_labels=["SENT"],
        attachment_filenames=[],
    )
    assert self_sent.in_inbox is True


def test_folders_flags_deletion_tombstone_and_account_sync(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path / "data", admin_key="am_feat_adm", sync_enabled=False, secrets_backend="file")
    app = create_app(cfg, enable_sync_loop=False)
    repo = app.state.repo
    acc = repo.ensure_account(email="nozomi@gmail.com")

    m_inbox = repo.ingest_raw_message(
        acc.id,
        FetchedRawMessage(
            provider_message_id="p_inbox",
            thread_id="t_inbox",
            raw_bytes=_make_raw(
                subject="Coffee tomorrow?",
                sender="Alice <alice@friend.org>",
                html="<p>Are we meeting tomorrow?</p>",
                msg_id="<a1@friend.org>",
            ),
            gmail_labels=["INBOX"],
        ),
    )
    m_buy = repo.ingest_raw_message(
        acc.id,
        FetchedRawMessage(
            provider_message_id="p_buy",
            thread_id="t_buy",
            raw_bytes=_make_raw(
                subject="Order confirmation #987654",
                sender="Amazon <order@amazon.com>",
                body="Thank you for your order. Total: $42.50",
                msg_id="<b1@amazon.com>",
            ),
            gmail_labels=["INBOX"],
        ),
    )
    m_spam = repo.ingest_raw_message(
        acc.id,
        FetchedRawMessage(
            provider_message_id="p_spam",
            thread_id="t_spam",
            raw_bytes=_make_raw(
                subject="Win a prize",
                sender="Spammer <x@spam.invalid>",
                body="Spam",
                msg_id="<s1@spam.invalid>",
            ),
            gmail_labels=["SPAM"],
        ),
    )

    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_feat_adm"}

        # Stats expose all 6 folder counts (spam excluded from all_mail & inbox)
        st = client.get("/api/v1/stats", headers=hdr).json()
        assert st["folders"]["all_mail"] == 2
        assert st["folders"]["inbox"] == 2
        assert st["folders"]["purchases"] == 1
        assert st["folders"]["spam"] == 1
        assert st["folders"]["starred"] == 0
        assert st["inbox_categories"]["primary"] == 1
        assert st["inbox_categories"]["updates"] == 1

        # Category filtering inside Inbox
        prim_items = client.get("/api/v1/messages?folder=inbox&category=primary", headers=hdr).json()["items"]
        assert [i["id"] for i in prim_items] == [m_inbox.message_id]
        upd_items = client.get("/api/v1/messages?folder=inbox&category=updates", headers=hdr).json()["items"]
        assert [i["id"] for i in upd_items] == [m_buy.message_id]

        # Folder queries isolate spam strictly
        all_items = client.get("/api/v1/messages?folder=all_mail", headers=hdr).json()["items"]
        assert {i["id"] for i in all_items} == {m_inbox.message_id, m_buy.message_id}
        spam_items = client.get("/api/v1/messages?folder=spam", headers=hdr).json()["items"]
        assert [i["id"] for i in spam_items] == [m_spam.message_id]
        buy_items = client.get("/api/v1/messages?folder=purchases", headers=hdr).json()["items"]
        assert [i["id"] for i in buy_items] == [m_buy.message_id]

        # Star & Archive flags
        client.patch(f"/api/v1/messages/{m_inbox.message_id}/flags", headers=hdr, json={"is_starred": True, "in_inbox": False})
        assert len(client.get("/api/v1/messages?folder=starred", headers=hdr).json()["items"]) == 1
        assert len(client.get("/api/v1/messages?folder=inbox", headers=hdr).json()["items"]) == 1
        assert len(client.get("/api/v1/messages?folder=all_mail", headers=hdr).json()["items"]) == 2

        # HTML preview includes CSP nonce + ResizeObserver height reporter
        html_resp = client.get(f"/api/v1/messages/{m_inbox.message_id}/html", headers=hdr)
        assert html_resp.status_code == 200
        assert "script-src 'nonce-" in html_resp.headers["Content-Security-Policy"]
        assert "amayadori-frame-height" in html_resp.text
        assert "__amayadori_root" in html_resp.text

        # Per-account sync schedule clamping + reset to global
        acc_p = client.patch(f"/api/v1/accounts/{acc.id}", headers=hdr, json={"sync_interval_seconds": 3})
        assert acc_p.status_code == 200 and acc_p.json()["sync_interval_seconds"] == 10
        acc_p2 = client.patch(f"/api/v1/accounts/{acc.id}", headers=hdr, json={"sync_interval_seconds": 120})
        assert acc_p2.json()["sync_interval_seconds"] == 120
        acc_p3 = client.patch(f"/api/v1/accounts/{acc.id}", headers=hdr, json={"use_global_sync_interval": True})
        assert acc_p3.json()["sync_interval_seconds"] is None

        # Delete message locally + verify tombstone prevents re-import
        del_r = client.delete(f"/api/v1/messages/{m_buy.message_id}", headers=hdr)
        assert del_r.status_code == 200 and del_r.json()["deleted_messages"] == 1
        assert "p_buy" in repo.get_existing_provider_ids(acc.id)
        reingest = repo.ingest_raw_message(
            acc.id,
            FetchedRawMessage(
                provider_message_id="p_buy",
                thread_id="t_buy",
                raw_bytes=_make_raw(subject="Order confirmation #987654", sender="Amazon <order@amazon.com>", msg_id="<b1@amazon.com>"),
                gmail_labels=["INBOX"],
            ),
        )
        assert reingest.inserted is False

        # Bulk delete remaining messages
        bdel = client.post("/api/v1/messages/bulk-delete", headers=hdr, json={"message_ids": [m_inbox.message_id, m_spam.message_id]})
        assert bdel.status_code == 200 and bdel.json()["deleted_messages"] == 2
        assert client.get("/api/v1/stats", headers=hdr).json()["total_messages"] == 0
