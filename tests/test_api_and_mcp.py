"""End-to-end API, scoped key security, HTML sanitizer, and MCP JSON-RPC tests."""

from __future__ import annotations

import json
from email.message import EmailMessage
from pathlib import Path

from fastapi.testclient import TestClient

from amayadori_messages.config import Settings
from amayadori_messages.connectors import FetchedRawMessage
from amayadori_messages.main import create_app


def _make_html_raw(subject: str, body: str, html_body: str, mid: str) -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = "News <news@example.com>"
    m["To"] = "nozomi@gmail.com"
    m["Message-ID"] = f"<{mid}@example.com>"
    m.set_content(body)
    m.add_alternative(html_body, subtype="html")
    return m.as_bytes()


def test_api_scopes_sanitizer_and_mcp(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=tmp_path / "data",
        admin_key="am_test_admin_secret",
        sync_enabled=False,
        secrets_backend="file",
    )
    app = create_app(cfg, enable_sync_loop=False)
    repo = app.state.repo

    acc = repo.ensure_account(email="nozomi@gmail.com")
    out_receipt = repo.ingest_raw_message(
        acc.id,
        FetchedRawMessage(
            provider_message_id="g1",
            thread_id="t1",
            raw_bytes=_make_html_raw(
                "Receipt #1",
                "Total: 1200 JPY " + ("x" * 600),
                "<html><head><style>.btn{background-color:#123456;}@import url('https://evil.example/x.css');</style></head><body><script>alert(1)</script><p class='btn'>Safe text</p><img src='https://tracker.evil/pixel.png' onerror='alert(2)'></body></html>",
                "m1",
            ),
        ),
    )
    repo.add_tags_to_message(out_receipt.message_id, ["receipt"])

    out_private = repo.ingest_raw_message(
        acc.id,
        FetchedRawMessage(
            provider_message_id="g2",
            thread_id="t2",
            raw_bytes=_make_html_raw("Private Note", "Secret body", "<p>Secret</p>", "m2"),
        ),
    )

    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        # Unauthenticated rejected
        assert client.get("/api/v1/messages").status_code == 401
        assert client.get("/api/v1/health").status_code == 200

        admin_hdr = {"Authorization": "Bearer am_test_admin_secret"}

        # Create a read-only API key scoped strictly to tag 'receipt'
        r_key = client.post(
            "/api/v1/api-keys",
            headers=admin_hdr,
            json={"name": "LLM receipts only", "role": "read", "tag_scope": ["receipt"]},
        )
        assert r_key.status_code == 201
        scoped_secret = r_key.json()["secret_key"]
        scoped_hdr = {"Authorization": f"Bearer {scoped_secret}"}

        # Scoped key sees only 'receipt', NOT private note, and cannot access admin routes
        lst = client.get("/api/v1/messages", headers=scoped_hdr)
        assert lst.status_code == 200
        assert lst.json()["total"] == 1
        assert lst.json()["items"][0]["id"] == out_receipt.message_id

        assert client.get(f"/api/v1/messages/{out_private.message_id}", headers=scoped_hdr).status_code == 404
        assert client.post("/api/v1/api-keys", headers=scoped_hdr, json={"name": "x"}).status_code == 403

        # HTML sanitizer preserves safe CSS, strips scripts/imports/onerror, and blocks remote tracking images by default
        detail_res = client.get(f"/api/v1/messages/{out_receipt.message_id}", headers=admin_hdr)
        assert detail_res.json()["has_html"] is True
        assert detail_res.json()["has_remote_images"] is True

        html_res = client.get(f"/api/v1/messages/{out_receipt.message_id}/html", headers=admin_hdr)
        assert html_res.status_code == 200
        assert "alert(1)" not in html_res.text
        assert "<script>" not in html_res.text.lower()
        assert "script-src 'nonce-" in html_res.headers["Content-Security-Policy"]
        assert "@import" not in html_res.text.lower()
        assert "background-color:#123456" in html_res.text.replace(" ", "")
        assert "onerror" not in html_res.text.lower()
        assert "tracker.evil" not in html_res.text
        assert html_res.headers["X-Blocked-Remote-Images"] == "1"
        assert "Safe text" in html_res.text

        # MCP JSON-RPC respects the exact same scoped key & max_chars truncation
        mcp_list = client.post("/mcp", headers=scoped_hdr, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert mcp_list.status_code == 200
        tool_names = [t["name"] for t in mcp_list.json()["result"]["tools"]]
        assert "search_messages" in tool_names and "get_message" in tool_names

        mcp_search = client.post(
            "/mcp",
            headers=scoped_hdr,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "search_messages", "arguments": {"query": "", "include_body": True, "max_chars": 120}},
            },
        )
        raw_mcp_text = mcp_search.json()["result"]["content"][0]["text"]
        assert raw_mcp_text.startswith("<<<EMAIL_DATA_")
        lines = raw_mcp_text.splitlines()
        payload = json.loads("\n".join(lines[1:-1]))
        assert "_security_notice" in payload
        assert payload["boundary"] in lines[0] and payload["boundary"] in lines[-1]
        assert payload["data"]["total"] == 1
        assert payload["data"]["items"][0]["body_truncated"] is True
        assert payload["data"]["items"][0]["id"] == out_receipt.message_id


def test_in_app_oauth_endpoints_auth_and_state_guard(tmp_path: Path) -> None:
    creds_path = tmp_path / "data" / "secrets" / "gmail_credentials.json"
    creds_path.parent.mkdir(parents=True, exist_ok=True)
    creds_path.write_text(
        json.dumps(
            {
                "installed": {
                    "client_id": "12345.apps.googleusercontent.com",
                    "project_id": "test-proj",
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "client_secret": "dummy-secret",
                    "redirect_uris": ["http://localhost"],
                }
            }
        ),
        encoding="utf-8",
    )
    cfg = Settings(
        data_dir=tmp_path / "data",
        admin_key="am_test_admin_secret",
        sync_enabled=False,
        secrets_backend="file",
        gmail_default_credentials_path=creds_path,
    )
    app = create_app(cfg, enable_sync_loop=False)
    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        # Unauthenticated cannot start OAuth
        assert client.post("/api/v1/accounts/oauth/gmail/start").status_code == 401
        # Admin gets valid Google OAuth URL with PKCE + loopback redirect
        res = client.post(
            "/api/v1/accounts/oauth/gmail/start",
            headers={"Authorization": "Bearer am_test_admin_secret"},
        )
        assert res.status_code == 200
        body = res.json()
        assert "accounts.google.com" in body["auth_url"]
        assert "gmail.readonly" in body["auth_url"]
        assert "code_challenge=" in body["auth_url"]
        assert body["redirect_uri"].endswith("/api/v1/accounts/oauth/gmail/callback")
        # Forged/unknown state is rejected cleanly on callback
        bad = client.get("/api/v1/accounts/oauth/gmail/callback?code=abc&state=forged")
        assert bad.status_code == 400
        assert "expired" in bad.text.lower() or "invalid" in bad.text.lower()
        # Cancel error cleanly clears state and renders friendly page
        cancelled = client.get(f"/api/v1/accounts/oauth/gmail/callback?error=access_denied&state={body['state']}")
        assert cancelled.status_code == 400
        assert "cancelled" in cancelled.text.lower()
