"""Tests for v0.2.0 security hardening: TOTP 2FA, AES-256-GCM AMENC1, audit log, API key expiry, immutable mode, regex guard, headers, body cap."""

from __future__ import annotations

import time
from email.message import EmailMessage
from pathlib import Path

from fastapi.testclient import TestClient

from amayadori_messages.config import Settings
from amayadori_messages.connectors import FetchedRawMessage
from amayadori_messages.main import create_app
from amayadori_messages.rules import validate_safe_regex
from amayadori_messages.security import (
    _totp_at,
    read_secret_file,
    redact_secrets,
    write_secret_file,
)


def _raw(subject: str, mid: str) -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = "Alice <alice@example.com>"
    m["To"] = "nozomi@gmail.com"
    m["Message-ID"] = mid
    m.set_content("Hello")
    return m.as_bytes()


def test_aes_gcm_amenc1_and_redaction(tmp_path: Path) -> None:
    p = tmp_path / "tok.json"
    write_secret_file(p, '{"token":"super-secret"}', backend="key", secrets_key="master-pass-123")
    raw = p.read_bytes()
    assert raw.startswith(b"AMENC1\n")
    assert b"super-secret" not in raw
    assert read_secret_file(p, secrets_key="master-pass-123") == '{"token":"super-secret"}'

    red = redact_secrets("Authorization: Bearer am_abcdef1234567890123456 and sk-1234567890abcdef")
    assert "abcdef1234567890" not in red and "sk-1234567890" not in red


def test_regex_safety_guard() -> None:
    assert validate_safe_regex(r"receipt\s+#\d+") == r"receipt\s+#\d+"
    for bad in (r"(a+)+$", r"(.*)*", "a" * 205):
        try:
            validate_safe_regex(bad)
            raise AssertionError(f"Expected ValueError for {bad}")
        except ValueError:
            pass


def test_v020_totp_audit_expiry_immutable_docs_and_headers(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=tmp_path / "data",
        admin_key="am_v020_admin_secret",
        sync_enabled=False,
        secrets_backend="key",
        secrets_key="test-aes-key",
        allow_delete=False,
        enable_docs=False,
    )
    app = create_app(cfg, enable_sync_loop=False)
    repo = app.state.repo
    acc = repo.ensure_account(email="nozomi@gmail.com")
    m1 = repo.ingest_raw_message(acc.id, FetchedRawMessage(provider_message_id="s1", thread_id="t1", raw_bytes=_raw("Hi", "<s1@x>")))

    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_v020_admin_secret"}

        # /docs, /redoc, /openapi.json hidden when enable_docs=False + baseline security headers present
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        h = client.get("/api/v1/health")
        assert h.headers["X-Content-Type-Options"] == "nosniff"
        assert h.headers["X-Frame-Options"] == "DENY"
        assert h.headers["Referrer-Policy"] == "no-referrer"

        # Same-origin iframe embedding must work for the HTML email reader (Firefox rejects DENY)
        html_preview = client.get(f"/api/v1/messages/{m1.message_id}/html", headers=hdr)
        assert html_preview.status_code == 200
        assert html_preview.headers["X-Frame-Options"] == "SAMEORIGIN"
        assert "frame-ancestors 'self'" in html_preview.headers["Content-Security-Policy"]

        # Immutable mode blocks local deletion
        assert client.delete(f"/api/v1/messages/{m1.message_id}", headers=hdr).status_code == 403
        assert client.post("/api/v1/messages/bulk-delete", headers=hdr, json={"message_ids": [m1.message_id]}).status_code == 403

        # ReDoS regex rejected on rule creation
        bad_rule = client.post(
            "/api/v1/rules",
            headers=hdr,
            json={"name": "Bad", "conditions": {"subject_regex": "(a+)+$"}, "actions": {"add_tags": ["x"]}},
        )
        assert bad_rule.status_code == 400

        # Expired API key rejected
        k = client.post("/api/v1/api-keys", headers=hdr, json={"name": "Temp", "role": "read", "expires_in_days": 7}).json()
        assert k["expires_at"] is not None
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {k['secret_key']}"}).status_code == 200
        with repo.db.connection() as conn:
            conn.execute("UPDATE api_keys SET expires_at = '2000-01-01T00:00:00+00:00' WHERE id = ?", (k["id"],))
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {k['secret_key']}"}).status_code == 401

        # Optional TOTP 2FA setup -> enable -> login requires code -> recovery code works
        reg = client.post(
            "/api/v1/auth/register",
            json={"username": "admin2fa", "password": "strongpassword1", "admin_key": "am_v020_admin_secret"},
        )
        assert reg.status_code == 201
        setup = client.post("/api/v1/auth/2fa/setup").json()
        code_now = _totp_at(setup["secret"], int(time.time() // 30))
        en = client.post("/api/v1/auth/2fa/enable", json={"code": code_now})
        assert en.status_code == 200 and len(en.json()["recovery_codes"]) == 8
        rec_code = en.json()["recovery_codes"][0]

        client.delete("/api/v1/auth/session")
        need_totp = client.post("/api/v1/auth/login", json={"username": "admin2fa", "password": "strongpassword1"})
        assert need_totp.status_code == 401 and need_totp.json()["detail"] == "totp_required"
        ok_rec = client.post(
            "/api/v1/auth/login",
            json={"username": "admin2fa", "password": "strongpassword1", "totp_code": rec_code},
        )
        assert ok_rec.status_code == 200
        # Audit log records events cleanly
        audit = client.get("/api/v1/admin/audit-log", headers=hdr).json()
        types = {e["event_type"] for e in audit}
        assert "auth.2fa_enabled" in types and "auth.login" in types and "api_key.created" in types
