"""Tests for SVG XML allowlist, translator cache keying, inbox_override, Host/Origin guards, MCP Unicode sanitization, and WAL backups."""

from __future__ import annotations

import json
import sqlite3
from email.message import EmailMessage
from pathlib import Path

from fastapi.testclient import TestClient

from amayadori_messages.config import Settings
from amayadori_messages.connectors import FetchedRawMessage
from amayadori_messages.logos import is_safe_svg
from amayadori_messages.main import create_app
from amayadori_messages.translator import TranslatorConfig, _cache_provider_key


def _raw_msg(subject: str, body: str, msg_id: str) -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = "Alice <alice@example.com>"
    m["To"] = "nozomi@gmail.com"
    m["Message-ID"] = msg_id
    m.set_content(body)
    return m.as_bytes()


def test_svg_xml_allowlist_allows_internal_fragments_and_blocks_attacks() -> None:
    good_svg = (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">'
        b'<defs><linearGradient id="grad1"><stop offset="0%" stop-color="#fff"/></linearGradient>'
        b'<clipPath id="clip"><circle cx="50" cy="50" r="40"/></clipPath>'
        b'<path id="shape" d="M10 10 H90 V90 H10 Z"/></defs>'
        b'<g clip-path="url(#clip)"><rect width="100" height="100" fill="url(#grad1)"/>'
        b'<use href="#shape"/></g></svg>'
    )
    assert is_safe_svg(good_svg) is True

    # Rejects namespaced script, mixed-case ForeignObject, onload, external href/url, and DTD/ENTITY
    assert is_safe_svg(b'<svg xmlns:svg="http://www.w3.org/2000/svg"><svg:script>alert(1)</svg:script></svg>') is False
    assert is_safe_svg(b'<svg><ForeignObject width="10" height="10"/></svg>') is False
    assert is_safe_svg(b'<svg onload="alert(1)"><circle r="5"/></svg>') is False
    assert is_safe_svg(b'<svg><use href="https://evil.example/a.svg#x"/></svg>') is False
    assert is_safe_svg(b'<svg><rect fill="url(https://evil.example/g.svg#g)"/></svg>') is False
    assert is_safe_svg(b'<!DOCTYPE svg [<!ENTITY xxe "boom">]><svg><text>&xxe;</text></svg>') is False


def test_translator_cache_key_normalizes_model_and_version() -> None:
    k_600 = _cache_provider_key(TranslatorConfig(provider="nllb", model="600m-int8"), src="es", mode="nodes")
    k_13b = _cache_provider_key(TranslatorConfig(provider="nllb", model="1.3b-int8"), src="es", mode="nodes")
    assert k_600 != k_13b
    assert k_600.endswith(":v1")

    k_deepl = _cache_provider_key(TranslatorConfig(provider="deepl", model=""), src="auto", mode="msg")
    assert k_deepl == "deepl:default:msg:auto:v1"

    k_path = _cache_provider_key(TranslatorConfig(provider="openai_compat", model=r"C:\models\qwen2.5-7b"), src="ja", mode="msg")
    assert "c:" not in k_path and "\\" not in k_path and "qwen2.5-7b" in k_path


def test_host_origin_mcp_unicode_inbox_override_and_hot_backup(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path / "data", admin_key="am_sec_adm", sync_enabled=False, secrets_backend="file")
    app = create_app(cfg, enable_sync_loop=False)
    repo = app.state.repo
    acc = repo.ensure_account(email="nozomi@gmail.com")

    # Include zero-width, Unicode Tag (U+E0041), bidi override (U+202E), AND Japanese ideographic space (U+3000)
    sneaky_body = "Hello\u200b\U000e0041\u202eWorld　テスト"
    out = repo.ingest_raw_message(
        acc.id,
        FetchedRawMessage(
            provider_message_id="p1",
            thread_id="t1",
            raw_bytes=_raw_msg("Inbox msg", sneaky_body, "<p1@example.com>"),
            gmail_labels=["INBOX"],
        ),
    )

    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_sec_adm"}

        # TrustedHostMiddleware blocks DNS rebinding Host header
        bad_host = client.get("/api/v1/health", headers={"Host": "evil.example"})
        assert bad_host.status_code == 400
        assert client.get("/api/v1/health", headers={"Host": "localhost:8770"}).status_code == 200

        # Cookie write blocked on cross-site Sec-Fetch-Site / mismatched Origin, Bearer unaffected
        s = client.post("/api/v1/auth/session", json={"api_key": "am_sec_adm"})
        assert s.status_code == 200
        blocked_sfs = client.post(
            "/api/v1/rules/rerun",
            headers={"Sec-Fetch-Site": "cross-site"},
        )
        assert blocked_sfs.status_code == 403
        blocked_orig = client.post(
            "/api/v1/rules/rerun",
            headers={"Origin": "https://attacker.example"},
        )
        assert blocked_orig.status_code == 403
        assert client.post("/api/v1/rules/rerun", headers=hdr).status_code == 200

        # MCP strips invisible injection chars while preserving Japanese U+3000 & adds untrusted notice
        mcp_res = client.post(
            "/mcp",
            headers=hdr,
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_message", "arguments": {"message_id": out.message_id}}},
        )
        assert mcp_res.status_code == 200
        raw_text = mcp_res.json()["result"]["content"][0]["text"]
        lines = raw_text.splitlines()
        assert lines[0].startswith("<<<EMAIL_DATA_") and lines[-1].startswith("<<<END_EMAIL_DATA_")
        parsed = json.loads("\n".join(lines[1:-1]))
        assert "_security_notice" in parsed
        body_text = parsed["data"]["body"]
        assert "\u200b" not in body_text and "\U000e0041" not in body_text and "\u202e" not in body_text
        assert "World\u3000テスト" in body_text

        # inbox_override survives both update_gmail_labels and reclassify_all
        assert client.patch(f"/api/v1/messages/{out.message_id}/flags", headers=hdr, json={"in_inbox": False}).status_code == 200
        repo.update_gmail_labels(acc.id, "p1", ["INBOX"])
        repo.reclassify_all(parse_raw_headers=False)
        assert repo.get_message(out.message_id).in_inbox is False

        # Hot WAL backup via VACUUM INTO creates unique non-existing files
        b1 = client.post("/api/v1/admin/backup", headers=hdr)
        b2 = client.post("/api/v1/admin/backup", headers=hdr)
        assert b1.status_code == 200 and b2.status_code == 200
        assert b1.json()["filename"] != b2.json()["filename"]
        p1 = Path(b1.json()["path"])
        assert p1.exists() and p1.stat().st_size > 0
        con = sqlite3.connect(p1)
        assert con.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1
        con.close()
