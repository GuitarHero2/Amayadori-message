"""Tests for configuration hardening: secrets backend validation, auto docs, dev-only CORS origins."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from amayadori_messages.config import DEV_CORS_ORIGINS, Settings, is_loopback_host
from amayadori_messages.main import create_app


def _settings(tmp_path: Path, **kwargs) -> Settings:
    base = {"data_dir": tmp_path / "data", "sync_enabled": False, "secrets_backend": "file"}
    base.update(kwargs)
    return Settings(_env_file=None, **base)


def test_key_backend_without_secrets_key_refuses_to_start(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="SECRETS_KEY"):
        _settings(tmp_path, secrets_backend="key", secrets_key="")
    with pytest.raises(ValidationError, match="SECRETS_KEY"):
        _settings(tmp_path, secrets_backend="aes")
    assert _settings(tmp_path, secrets_backend="KEY", secrets_key="pw").secrets_backend == "key"


def test_unknown_secrets_backend_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="SECRETS_BACKEND"):
        _settings(tmp_path, secrets_backend="plain")


def test_plaintext_secrets_detection(tmp_path: Path) -> None:
    assert _settings(tmp_path, secrets_backend="file").secrets_stored_in_plaintext
    assert not _settings(tmp_path, secrets_backend="key", secrets_key="pw").secrets_stored_in_plaintext


def test_is_loopback_host() -> None:
    for host in ("127.0.0.1", "127.0.0.2", "localhost", "::1", "[::1]"):
        assert is_loopback_host(host), host
    for host in ("0.0.0.0", "::", "192.168.1.10", "mail.example.com", ""):
        assert not is_loopback_host(host), host


def test_docs_auto_enabled_only_on_loopback_without_proxy(tmp_path: Path) -> None:
    assert _settings(tmp_path, host="127.0.0.1").docs_enabled
    assert not _settings(tmp_path, host="0.0.0.0").docs_enabled
    assert not _settings(tmp_path, host="127.0.0.1", trusted_proxies=["127.0.0.1"]).docs_enabled
    assert _settings(tmp_path, host="0.0.0.0", enable_docs=True).docs_enabled
    assert not _settings(tmp_path, host="127.0.0.1", enable_docs=False).docs_enabled


def test_docs_hidden_when_bound_publicly(tmp_path: Path) -> None:
    cfg = _settings(tmp_path, host="0.0.0.0", trusted_hosts=["testserver"])
    app = create_app(cfg, enable_sync_loop=False)
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_vite_origins_only_in_dev_mode(tmp_path: Path) -> None:
    prod = _settings(tmp_path)
    assert not any(o in prod.effective_cors_origins for o in DEV_CORS_ORIGINS)
    dev = _settings(tmp_path, dev_mode=True)
    assert all(o in dev.effective_cors_origins for o in DEV_CORS_ORIGINS)

    app = create_app(prod, enable_sync_loop=False)
    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        resp = client.options(
            "/api/v1/health",
            headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
        )
        assert resp.headers.get("access-control-allow-origin") != "http://localhost:5173"
