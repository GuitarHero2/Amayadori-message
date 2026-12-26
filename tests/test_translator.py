"""Tests for pluggable email translator providers, <think> stripping, caching, and API key masking."""

from __future__ import annotations

import json
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from amayadori_messages.config import Settings
from amayadori_messages.connectors import FetchedRawMessage
from amayadori_messages.main import create_app


class _DummyResp:
    def __init__(self, payload: dict, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return self._payload


def _raw_jp_email() -> bytes:
    m = EmailMessage()
    m["Subject"] = "ご注文の確認"
    m["From"] = "Shop <shop@example.jp>"
    m["To"] = "nozomi@gmail.com"
    m["Message-ID"] = "<jp1@example.jp>"
    m.set_content("いつもありがとうございます。")
    return m.as_bytes()


def test_translator_openai_compat_cache_and_masking(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path / "data", admin_key="am_tr_admin", sync_enabled=False, secrets_backend="file")
    app = create_app(cfg, enable_sync_loop=False)
    repo = app.state.repo
    acc = repo.ensure_account(email="nozomi@gmail.com")
    out = repo.ingest_raw_message(acc.id, FetchedRawMessage(provider_message_id="g1", thread_id="t1", raw_bytes=_raw_jp_email()))

    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_tr_admin"}
        save = client.put(
            "/api/v1/settings/translator",
            headers=hdr,
            json={
                "provider": "openai_compat",
                "base_url": "http://localhost:8888/v1",
                "model": "test-model",
                "api_key": "sk-secret-value",
            },
        )
        assert save.status_code == 200
        assert save.json()["has_api_key"] is True
        assert "sk-secret-value" not in save.text

        calls = {"n": 0}

        def fake_post(url, headers=None, json=None, timeout=None):
            calls["n"] += 1
            return _DummyResp({
                "choices": [{
                    "message": {
                        "content": '<think>thinking...</think>```json\n{"subject":"Order confirmation","body":"Thank you as always."}\n```'
                    }
                }]
            })

        with patch("amayadori_messages.translator.httpx.post", side_effect=fake_post):
            r1 = client.post(
                f"/api/v1/messages/{out.message_id}/translate",
                headers=hdr,
                json={"target_lang": "en"},
            )
            assert r1.status_code == 200
            d1 = r1.json()
            assert d1["cached"] is False
            assert d1["translated_subject"] == "Order confirmation"
            assert d1["translated_body"] == "Thank you as always."
            assert calls["n"] == 1

            # Second call hits SQLite cache without calling provider again
            r2 = client.post(
                f"/api/v1/messages/{out.message_id}/translate",
                headers=hdr,
                json={"target_lang": "en"},
            )
            assert r2.status_code == 200
            assert r2.json()["cached"] is True
            assert calls["n"] == 1


def test_translator_deepl_and_libretranslate(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path / "data", admin_key="am_tr_admin2", sync_enabled=False, secrets_backend="file")
    app = create_app(cfg, enable_sync_loop=False)
    repo = app.state.repo
    acc = repo.ensure_account(email="nozomi@gmail.com")
    out = repo.ingest_raw_message(acc.id, FetchedRawMessage(provider_message_id="g2", thread_id="t2", raw_bytes=_raw_jp_email()))

    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_tr_admin2"}
        client.put(
            "/api/v1/settings/translator",
            headers=hdr,
            json={"provider": "deepl", "api_key": "dummy-key:fx"},
        )
        seen_urls: list[str] = []

        def fake_deepl(url, headers=None, json=None, timeout=None):
            seen_urls.append(url)
            return _DummyResp({"translations": [{"text": "Confirmación"}, {"text": "Gracias."}]})

        with patch("amayadori_messages.translator.httpx.post", side_effect=fake_deepl):
            res = client.post(f"/api/v1/messages/{out.message_id}/translate", headers=hdr, json={"target_lang": "es"})
            assert res.status_code == 200
            assert "api-free.deepl.com" in seen_urls[0]
            assert res.json()["translated_subject"] == "Confirmación"

        client.put(
            "/api/v1/settings/translator",
            headers=hdr,
            json={"provider": "libretranslate", "base_url": "http://127.0.0.1:5000", "clear_api_key": True},
        )
        with patch("amayadori_messages.translator.httpx.post", return_value=_DummyResp({"translatedText": "Tack"})):
            res2 = client.post(f"/api/v1/messages/{out.message_id}/translate", headers=hdr, json={"target_lang": "sv"})
            assert res2.status_code == 200
            assert res2.json()["translated_body"] == "Tack"


def test_libretranslate_sidecar_status_and_uninstalled_guard(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=tmp_path / "data",
        project_root=tmp_path,
        admin_key="am_lt_admin",
        sync_enabled=False,
        secrets_backend="file",
        libretranslate_port=59999,
    )
    app = create_app(cfg, enable_sync_loop=False)
    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_lt_admin"}
        st = client.get("/api/v1/translator/libretranslate/status", headers=hdr)
        assert st.status_code == 200
        assert st.json()["installed"] is False
        assert st.json()["state"] == "not_installed"
        bad = client.post("/api/v1/translator/libretranslate/start", headers=hdr)
        assert bad.status_code == 400


def test_sync_timer_and_logo_cache_settings(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path / "data", admin_key="am_sync_admin", sync_enabled=False, secrets_backend="file")
    app = create_app(cfg, enable_sync_loop=False)
    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_sync_admin"}
        r = client.put("/api/v1/settings/sync", headers=hdr, json={"interval_seconds": 20})
        assert r.status_code == 200 and r.json()["interval_seconds"] == 20
        r_low = client.put("/api/v1/settings/sync", headers=hdr, json={"interval_seconds": 1})
        assert r_low.json()["interval_seconds"] == 10  # safely clamped

        # Logo local cache is ON by default and toggleable
        ls = client.get("/api/v1/settings/logos", headers=hdr)
        assert ls.status_code == 200 and ls.json()["cache_locally"] is True
        ls2 = client.put("/api/v1/settings/logos", headers=hdr, json={"cache_locally": False})
        assert ls2.status_code == 200 and ls2.json()["cache_locally"] is False


def test_in_place_html_translation_preserves_images_urls_and_target_script(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path / "data", admin_key="am_html_tr", sync_enabled=False, secrets_backend="file")
    app = create_app(cfg, enable_sync_loop=False)
    repo = app.state.repo
    acc = repo.ensure_account(email="nozomi@gmail.com")
    m = EmailMessage()
    m["Subject"] = "Hola"
    m["From"] = "shop@example.es"
    m["To"] = "nozomi@gmail.com"
    m["Message-ID"] = "<h1@example.es>"
    m.set_content("Hola mundo")
    m.add_alternative(
        "<html><body>"
        "<img src='https://cdn.example.com/logo.png' alt='Logo'>"
        "<p>Ver ahora</p>"
        "<p>ガチビルド委員会</p>"
        "<a href='https://www.twitch.tv/miradayoo'>https://www.twitch.tv/miradayoo</a>"
        "</body></html>",
        subtype="html",
    )
    out = repo.ingest_raw_message(acc.id, FetchedRawMessage(provider_message_id="gh1", thread_id="th1", raw_bytes=m.as_bytes()))

    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_html_tr"}
        client.put("/api/v1/settings/translator", headers=hdr, json={"provider": "nllb"})
        with patch(
            "amayadori_messages.translator.httpx.post",
            return_value=_DummyResp({"translations": ["今すぐ見る"]}),
        ) as mock_post:
            # First call WITH images blocked
            r_no_img = client.get(
                f"/api/v1/messages/{out.message_id}/html?allow_remote_images=false&translate_to=ja&translate_from=es",
                headers=hdr,
            )
            assert r_no_img.status_code == 200
            assert "今すぐ見る" in r_no_img.text
            assert "ガチビルド委員会" in r_no_img.text
            assert "cdn.example.com/logo.png" not in r_no_img.text
            # Only 'Ver ahora' should be sent (URL and already-Japanese text skipped!)
            assert mock_post.call_args.kwargs["json"]["texts"] == ["Ver ahora"]
            assert mock_post.call_args.kwargs["json"]["source"] == "es"

            # Second call WITH images allowed MUST keep images while reusing cached text map!
            r_with_img = client.get(
                f"/api/v1/messages/{out.message_id}/html?allow_remote_images=true&translate_to=ja&translate_from=es",
                headers=hdr,
            )
            assert r_with_img.status_code == 200
            assert "今すぐ見る" in r_with_img.text
            assert "cdn.example.com/logo.png" in r_with_img.text
            assert "https://www.twitch.tv/miradayoo" in r_with_img.text
            assert mock_post.call_count == 1  # served straight from text-node cache!


def test_nllb_status_endpoint(tmp_path: Path) -> None:
    cfg = Settings(
        data_dir=tmp_path / "data",
        project_root=tmp_path,
        admin_key="am_nllb_adm",
        sync_enabled=False,
        secrets_backend="file",
        nllb_port=59998,
    )
    app = create_app(cfg, enable_sync_loop=False)
    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_nllb_adm"}
        st = client.get("/api/v1/translator/nllb/status", headers=hdr)
        assert st.status_code == 200
        body = st.json()
        assert "600m-int8" in body["variants"]
        assert "1.3b-int8" in body["variants"]
        assert "directml_available" not in body

        bad = client.post(
            "/api/v1/translator/nllb/start",
            headers=hdr,
            json={"variant": "600m-int8", "device": "directml"},
        )
        assert bad.status_code == 422
