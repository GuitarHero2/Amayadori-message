"""Tests for BIMI TXT parsing, root-domain extraction, brand catalog, SSRF guards, and image sniffing."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from amayadori_messages.brands import extract_root_domain, lookup_brand
from amayadori_messages.config import Settings
from amayadori_messages.logos import is_safe_public_https_url, parse_bimi_txt, sniff_image_type
from amayadori_messages.main import create_app


def test_root_domain_and_brand_lookup() -> None:
    assert extract_root_domain("noreply@email.rakuten-bank.co.jp") == "rakuten-bank.co.jp"
    assert extract_root_domain("billing@mail.talktalk.co.uk") == "talktalk.co.uk"
    assert extract_root_domain("alerts@paypal.com") == "paypal.com"

    for email, expected_name in [
        ("no-reply@email.apple.com", "Apple"),
        ("auto-confirm@amazon.co.jp", "Amazon"),
        ("info@mail.klarna.se", "Klarna"),
        ("notice@rakuten-bank.co.jp", "Rakuten Bank"),
        ("hello@stripe.com", "Stripe"),
        ("support@nordvpn.com", "NordVPN"),
        ("mail@amiami.com", "AmiAmi"),
        ("info@smbc.co.jp", "SMBC"),
    ]:
        _, entry = lookup_brand(email)
        assert entry is not None and entry.name == expected_name


def test_parse_bimi_txt() -> None:
    logo, vmc = parse_bimi_txt(
        'v=BIMI1; l=https://www.apple.com/bimi/v2/apple.svg; a=https://www.apple.com/bimi/v2/apple.pem;'
    )
    assert logo == "https://www.apple.com/bimi/v2/apple.svg"
    assert vmc is True

    logo_no_vmc, vmc2 = parse_bimi_txt("v=BIMI1; l=https://example.org/logo.svg;")
    assert logo_no_vmc == "https://example.org/logo.svg"
    assert vmc2 is False

    assert parse_bimi_txt("v=spf1 include:_spf.google.com ~all") == (None, False)
    assert parse_bimi_txt("v=BIMI1; l=http://insecure.example/logo.svg") == (None, False)


def test_ssrf_guard_and_image_sniffer() -> None:
    assert is_safe_public_https_url("http://apple.com/logo.svg") is False
    assert is_safe_public_https_url("https://127.0.0.1/logo.svg") is False
    assert is_safe_public_https_url("https://localhost/logo.svg") is False
    assert is_safe_public_https_url("https://192.168.1.1/logo.svg") is False

    assert sniff_image_type(b'<svg xmlns="http://www.w3.org/2000/svg"></svg>') == ("image/svg+xml", ".svg")
    assert sniff_image_type(b"<svg><script>alert(1)</script></svg>") is None
    assert sniff_image_type(b"<html><body>Not an image</body></html>") is None
    assert sniff_image_type(b"\x89PNG\r\n\x1a\n" + b"0" * 16) == ("image/png", ".png")


def test_logos_catalog_and_clear_endpoint(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path / "data", admin_key="am_test_logo_admin", sync_enabled=False, secrets_backend="file")
    app = create_app(cfg, enable_sync_loop=False)
    with TestClient(app, base_url="http://127.0.0.1:8770") as client:
        hdr = {"Authorization": "Bearer am_test_logo_admin"}
        assert client.get("/api/v1/logos/catalog").status_code == 401
        res = client.get("/api/v1/logos/catalog", headers=hdr)
        assert res.status_code == 200
        body = res.json()
        assert "apple.com" in body["brands"]
        assert "rakuten-bank.co.jp" in body["brands"]
        assert body["stats"]["bimi_cached"] == 0

        clr = client.post("/api/v1/logos/clear", headers=hdr)
        assert clr.status_code == 200
