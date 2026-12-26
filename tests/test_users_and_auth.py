"""Tests for scrypt user accounts, first-run bootstrap guard, brute-force throttle, session revocation, and scoped access."""

from __future__ import annotations

from email.message import EmailMessage
from pathlib import Path

from fastapi.testclient import TestClient

from amayadori_messages.config import Settings
from amayadori_messages.connectors import FetchedRawMessage
from amayadori_messages.main import create_app


def _raw(subject: str, mid: str) -> bytes:
    m = EmailMessage()
    m["Subject"] = subject
    m["From"] = "Alice <alice@example.com>"
    m["To"] = "nozomi@gmail.com"
    m["Message-ID"] = mid
    m.set_content("Hello")
    return m.as_bytes()


def test_user_accounts_bootstrap_crud_throttle_and_password_change(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=tmp_path / "data",
        admin_key="am_bootstrap_secret",
        sync_enabled=False,
        secrets_backend="file",
    )
    app = create_app(cfg, enable_sync_loop=False)
    repo = app.state.repo
    acc = repo.ensure_account(email="nozomi@gmail.com")
    m1 = repo.ingest_raw_message(acc.id, FetchedRawMessage(provider_message_id="u1", thread_id="t1", raw_bytes=_raw("Receipt", "<u1@x>")))
    repo.add_tags_to_message(m1.message_id, ["receipt"])
    repo.ingest_raw_message(acc.id, FetchedRawMessage(provider_message_id="u2", thread_id="t2", raw_bytes=_raw("Private", "<u2@x>")))

    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        # 1. Initially zero users -> registration open for bootstrap
        st = client.get("/api/v1/auth/status").json()
        assert st["has_users"] is False
        assert st["registration_open"] is True

        # Remote (non-loopback) first-run register without admin_key is blocked
        # (TestClient client host is 'testclient', which is non-loopback!)
        bad_remote = client.post(
            "/api/v1/auth/register",
            json={"username": "nozomi", "password": "strongpassword1", "display_name": "Nozomi"},
        )
        assert bad_remote.status_code == 403

        # Providing valid admin_key completes initial admin bootstrap
        reg = client.post(
            "/api/v1/auth/register",
            json={
                "username": "nozomi",
                "password": "strongpassword1",
                "display_name": "Nozomi",
                "admin_key": "am_bootstrap_secret",
            },
        )
        assert reg.status_code == 201
        assert reg.json()["role"] == "admin"
        assert reg.json()["auth_type"] == "user"
        assert reg.json()["username"] == "nozomi"

        # 2. Once an admin exists, registration is closed for unauthenticated users
        st2 = client.get("/api/v1/auth/status").json()
        assert st2["has_users"] is True
        assert st2["registration_open"] is False

        # Cannot delete or disable the last enabled admin
        users = client.get("/api/v1/users").json()
        assert len(users) == 1
        admin_id = users[0]["id"]
        assert client.delete(f"/api/v1/users/{admin_id}").status_code == 400
        assert client.patch(f"/api/v1/users/{admin_id}", json={"enabled": False}).status_code == 400

        # 3. Create a scoped read-only user as admin
        reader = client.post(
            "/api/v1/users",
            json={
                "username": "reader1",
                "password": "readerpassword1",
                "display_name": "Reader",
                "role": "read",
                "tag_scope": ["receipt"],
            },
        )
        assert reader.status_code == 201
        reader_id = reader.json()["id"]

        # Log out admin session -> verify session cookie revoked
        assert client.delete("/api/v1/auth/session").status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 401

        # Unauthenticated registration now forbidden
        assert client.post("/api/v1/auth/register", json={"username": "evil", "password": "evilpassword1"}).status_code == 403

        # 4. Scoped read-only user login sees only 'receipt' tag and cannot hit admin routes
        r_login = client.post("/api/v1/auth/login", json={"username": "reader1", "password": "readerpassword1"})
        assert r_login.status_code == 200
        assert r_login.json()["role"] == "read"
        msgs = client.get("/api/v1/messages").json()
        assert msgs["total"] == 1 and msgs["items"][0]["id"] == m1.message_id
        assert client.get("/api/v1/users").status_code == 403

        # 5. Change password updates hash & preserves current session
        cp = client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "readerpassword1", "new_password": "newreaderpassword2"},
        )
        assert cp.status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 200
        client.delete("/api/v1/auth/session")
        assert client.post("/api/v1/auth/login", json={"username": "reader1", "password": "readerpassword1"}).status_code == 401
        assert client.post("/api/v1/auth/login", json={"username": "reader1", "password": "newreaderpassword2"}).status_code == 200

        # 6. Brute-force throttle triggers 429 after 6 failures
        for _ in range(6):
            assert client.post("/api/v1/auth/login", json={"username": "throttle_user", "password": "wrong"}).status_code == 401
        assert client.post("/api/v1/auth/login", json={"username": "throttle_user", "password": "wrong"}).status_code == 429

        # Admin can delete reader account cleanly
        hdr = {"Authorization": "Bearer am_bootstrap_secret"}
        assert client.delete(f"/api/v1/users/{reader_id}", headers=hdr).status_code == 200
