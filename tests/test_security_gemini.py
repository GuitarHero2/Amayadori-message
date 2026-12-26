"""Security regression tests covering Gemini review hardening items."""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from amayadori_messages.classifier import extract_headers_from_raw
from amayadori_messages.config import Settings
from amayadori_messages.connectors import FetchedRawMessage
from amayadori_messages.logos import SenderLogoService, is_safe_public_https_url, is_safe_svg
from amayadori_messages.main import create_app
from amayadori_messages.security import (
    SecretRedactingFilter,
    is_dangerous_attachment,
    sanitize_download_filename,
    sanitize_email_html,
)
from amayadori_messages.storage import BlobStore


def _dummy_raw(subject: str, body: str, mid: str) -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = "Sender <sender@example.com>"
    m["To"] = "nozomi@gmail.com"
    m["Message-ID"] = mid
    m.set_content(body)
    return m.as_bytes()


def test_attachment_filename_sanitization_and_danger_flags() -> None:
    assert sanitize_download_filename(r"..\..\evil.exe") == "evil.exe"
    assert sanitize_download_filename("CON.txt") == "_CON.txt"
    assert sanitize_download_filename("a\u202efdp.exe") == "afdp.exe"
    assert sanitize_download_filename("invoice.pdf.  ") == "invoice.pdf"
    assert is_dangerous_attachment("report.docm") is True
    assert is_dangerous_attachment("page.html") is True
    assert is_dangerous_attachment("notes.pdf") is False


def test_link_warnings_for_punycode_and_domain_mismatch() -> None:
    safe_html, _, _ = sanitize_email_html(
        '<a href="https://xn--pypal-4ve.example/login">PayPal</a> '
        '<a href="https://evil.example/x">paypal.com</a> '
        '<a href="https://www.amazon.com/gp">Amazon</a>',
        message_id="m1",
    )
    assert "data-risk=\"punycode\"" in safe_html
    assert "IDN: xn--pypal-4ve.example" in safe_html
    assert "⚠ evil.example" in safe_html
    assert safe_html.count("⚠") == 2


def test_auth_results_only_trusts_topmost_google_header() -> None:
    m = EmailMessage()
    m["From"] = "fake@bank.example"
    m["To"] = "nozomi@gmail.com"
    # Topmost header added by Gmail says FAIL; attacker injected a lower spoofed PASS header.
    m["Authentication-Results"] = "mx.google.com; dmarc=fail (p=REJECT) spf=fail dkim=fail"
    m.add_header("Authentication-Results", "evil.relay; dmarc=pass spf=pass dkim=pass")
    m.set_content("Urgent")
    hdrs = extract_headers_from_raw(m.as_bytes())
    assert "mx.google.com" in hdrs["auth_results"]
    assert "dmarc=fail" in hdrs["auth_results"]
    assert "evil.relay" not in hdrs["auth_results"]


def test_eml_gz_decompression_bomb_cap(tmp_path: Path) -> None:
    store = BlobStore(tmp_path / "raw", tmp_path / "att")
    target = store.raw_dir / "ab" / "cd" / "bomb.eml.gz"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(gzip.compress(b"A" * (2 * 1024 * 1024)))
    with pytest.raises(ValueError, match="maximum allowed decompressed size"):
        store.read_raw_eml("ab/cd/bomb.eml.gz", max_bytes=1024 * 1024)


def test_ssrf_deep_guards_and_svg_node_limit(tmp_path: Path) -> None:
    assert is_safe_public_https_url("https://127.0.0.1/logo.svg") is False
    assert is_safe_public_https_url("https://169.254.169.254/latest/meta-data") is False
    assert is_safe_public_https_url("https://100.64.0.1/logo.svg") is False
    assert is_safe_public_https_url("https://[::ffff:127.0.0.1]/logo.svg") is False
    assert is_safe_public_https_url("https://example.com:8443/logo.svg") is False
    assert is_safe_public_https_url("https://user:pass@example.com/logo.svg") is False

    # SVG node cap blocks DOM-flood SVGs while permitting small valid SVGs
    huge_svg = b"<svg xmlns='http://www.w3.org/2000/svg'>" + (b"<rect/>" * 1600) + b"</svg>"
    assert is_safe_svg(huge_svg) is False

    # Manual redirect hop blocks 302 -> private IP
    cfg = Settings(data_dir=tmp_path / "data", sync_enabled=False, secrets_backend="file")
    from amayadori_messages.db import Database
    svc = SenderLogoService(cfg, Database(cfg.db_path))
    with patch("amayadori_messages.logos.is_safe_public_https_url", side_effect=[True, False]):
        class _FakeStream:
            def __init__(self, status_code: int, headers: dict[str, str]):
                self.status_code = status_code
                self.headers = headers
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def iter_bytes(self):
                return iter([])

        with patch.object(httpx.Client, "stream", return_value=_FakeStream(302, {"location": "https://127.0.0.1/secret"})):
            assert svc._download_image("https://public.example/logo.svg") is None
    svc.shutdown()


def test_secret_redacting_log_filter() -> None:
    flt = SecretRedactingFilter()
    rec = logging.LogRecord(
        "test", logging.INFO, "f.py", 1,
        "GET /cb?code=secret123&token=tok999 Authorization: Bearer am_abcdef1234567890 Cookie: amayadori_session=xyz",
        (), None,
    )
    assert flt.filter(rec) is True
    out = rec.getMessage()
    assert "secret123" not in out and "tok999" not in out and "am_abcdef" not in out and "xyz" not in out


def test_end_to_end_gemini_hardening(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=tmp_path / "data",
        admin_key="am_gem_admin_key",
        sync_enabled=False,
        secrets_backend="key",
        secrets_key="master-key-xyz",
    )
    app = create_app(cfg, enable_sync_loop=False)
    repo = app.state.repo
    acc = repo.ensure_account(email="nozomi@gmail.com")

    m = EmailMessage()
    m["Subject"] = "Check link"
    m["From"] = "Alice <alice@example.com>"
    m["To"] = "nozomi@gmail.com"
    m["Message-ID"] = "<g1@x>"
    m.set_content("Visit https://evil.example/reset")
    m.add_attachment(b"<html>hi</html>", maintype="text", subtype="html", filename="a\u202efdp.html")
    out = repo.ingest_raw_message(acc.id, FetchedRawMessage(provider_message_id="gm1", thread_id="gt1", raw_bytes=m.as_bytes()))

    m_sens = repo.ingest_raw_message(
        acc.id,
        FetchedRawMessage(provider_message_id="gm2", thread_id="gt2", raw_bytes=_dummy_raw("2FA code", "Your verification code is 123456", "<g2@x>")),
    )

    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_gem_admin_key"}

        # PRAGMA secure_delete = ON is active
        with repo.db.connection() as conn:
            assert conn.execute("PRAGMA secure_delete;").fetchone()[0] == 1

        # COOP / CORP headers on API responses
        hr = client.get("/api/v1/health")
        assert hr.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert hr.headers["Cross-Origin-Resource-Policy"] == "same-origin"

        # Dangerous attachment served sanitized + X-Dangerous-Attachment
        detail = client.get(f"/api/v1/messages/{out.message_id}", headers=hdr).json()
        att_id = detail["attachments"][0]["id"]
        att_res = client.get(f"/api/v1/attachments/{att_id}", headers=hdr)
        assert att_res.status_code == 200
        assert att_res.headers["X-Dangerous-Attachment"] == "true"
        assert att_res.headers["Content-Disposition"].startswith("attachment;")
        assert "\u202e" not in att_res.headers["Content-Disposition"]

        # Read-only API key cannot access admin backup, delete, audit log, or translator settings
        rk = client.post("/api/v1/api-keys", headers=hdr, json={"name": "RO", "role": "read"}).json()
        ro_hdr = {"Authorization": f"Bearer {rk['secret_key']}"}
        assert client.post("/api/v1/admin/backup", headers=ro_hdr).status_code == 403
        assert client.delete(f"/api/v1/messages/{out.message_id}", headers=ro_hdr).status_code == 403
        assert client.get("/api/v1/admin/audit-log", headers=ro_hdr).status_code == 403
        assert client.put("/api/v1/settings/translator", headers=ro_hdr, json={"provider": "off"}).status_code == 403

        # MCP strip_urls + audit logging
        mcp_r = client.post(
            "/mcp",
            headers=ro_hdr,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_message", "arguments": {"message_id": out.message_id, "strip_urls": True}}},
        )
        assert mcp_r.status_code == 200
        raw_t = mcp_r.json()["result"]["content"][0]["text"]
        assert "[URL_REMOVED]" in raw_t and "evil.example" not in raw_t
        audit = client.get("/api/v1/admin/audit-log", headers=hdr).json()
        assert any(e["event_type"] == "mcp.tool_call" for e in audit)

        # Translator secrets_key AES-GCM round-trip + DeepL sensitive-email exclusion
        save = client.put("/api/v1/settings/translator", headers=hdr, json={"provider": "deepl", "api_key": "dp-test:fx"})
        assert save.status_code == 200 and save.json()["exclude_sensitive"] is True
        raw_cfg_bytes = (cfg.secrets_dir / "translator.json").read_bytes()
        assert raw_cfg_bytes.startswith(b"AMENC1\n")
        assert b"dp-test:fx" not in raw_cfg_bytes
        skip_res = client.post(f"/api/v1/messages/{m_sens.message_id}/translate", headers=hdr, json={"target_lang": "es"})
        assert skip_res.status_code == 400 and "sensitive" in skip_res.json()["detail"].lower()

        # OpenAI-compat strict indexed JSON HTML translation rejects injected HTML tags
        client.put("/api/v1/settings/translator", headers=hdr, json={"provider": "openai_compat", "base_url": "http://127.0.0.1:9999/v1"})

        class _FakeResp:
            def raise_for_status(self):
                return None
            def json(self):
                return {"choices": [{"message": {"content": '{"0": "<script>alert(1)</script>"}'}}]}

        with patch("amayadori_messages.translator.httpx.post", return_value=_FakeResp()):
            tr_html = app.state.translator.translate_html(
                message_id=out.message_id,
                safe_html="<p>Original text</p>",
                target_lang="ja",
            )
            assert "Original text" in tr_html and "alert(1)" not in tr_html

        # Encrypted backup + SHA-256 manifest
        bk = client.post("/api/v1/admin/backup?encrypt=true", headers=hdr)
        assert bk.status_code == 200
        bdata = bk.json()
        assert bdata["encrypted"] is True and bdata["filename"].endswith(".db.enc")
        enc_path = Path(bdata["path"])
        man_path = Path(bdata["manifest_path"])
        assert enc_path.read_bytes().startswith(b"AMENC1\n")
        manifest = json.loads(man_path.read_text(encoding="utf-8"))
        assert manifest["sha256"] == hashlib.sha256(enc_path.read_bytes()).hexdigest()
