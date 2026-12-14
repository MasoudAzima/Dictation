from pathlib import Path
import re

from fastapi.testclient import TestClient
import pytest

from app import db


@pytest.fixture
def studio(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from serve_test import create_app
    with TestClient(create_app()) as client:
        yield client


def test_studio_serves_local_assets_without_embedded_keys(studio):
    page = studio.get("/")
    assert page.status_code == 200
    assert 'lang="fa" dir="rtl"' in page.text
    assert "تحلیل گران فارس" in page.text
    assert 'value="en"' in page.text
    assert not re.search(r"sk_stt_[A-Za-z0-9_-]{20,}", page.text)
    assert page.headers["Cache-Control"] == "no-store"
    assert "connect-src 'self'" in page.headers["Content-Security-Policy"]
    for path in ("/assets/studio.css", "/assets/studio.js", "/assets/fonts/Vazirmatn.woff2"):
        response = studio.get(path)
        assert response.status_code == 200
        assert response.headers["Cache-Control"] == "no-store"
    assert studio.get("/assets/../server/.env").status_code == 404


def test_session_rejects_cross_origin_and_missing_header(studio):
    assert studio.post("/test/session").status_code == 403
    assert studio.post("/test/session", headers={"X-Studio-Test": "1", "Origin": "https://outside.invalid"}).status_code == 403
    assert studio.post("/test/session", headers={"X-Studio-Test": "1", "Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_studio_key_authenticates_and_is_revoked_on_shutdown(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from serve_test import create_app
    with TestClient(create_app()) as client:
        response = client.post("/test/session", headers={"X-Studio-Test": "1", "Origin": "http://testserver"})
        assert response.status_code == 200
        key = response.json()["key"]
        stored = db.find_active_key(db.hash_key(key))
        assert stored and stored["key_hash"] != key
        assert client.get("/v1/health").status_code == 200
        rejected = client.post("/v1/transcribe", files={"file": ("empty.wav", b"")}, headers={"Authorization": f"Bearer {key}"})
        assert rejected.status_code == 400  # Authenticated, then empty-file check.
    assert db.find_active_key(db.hash_key(key)) is None


def test_studio_rejects_untrusted_hosts(studio):
    assert studio.get("/", headers={"Host": "outside.invalid"}).status_code == 400


def test_studio_allows_explicitly_trusted_lan_host(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    from serve_test import create_app
    with TestClient(create_app(allowed_hosts=["192.0.2.10"])) as client:
        assert client.get("/", headers={"Host": "192.0.2.10"}).status_code == 200
        assert client.get("/", headers={"Host": "198.51.100.9"}).status_code == 400
        # Note: auto key issuance still requires a loopback client (checked
        # via request.client.host in the route; TestClient always reports
        # "testclient", so it cannot exercise the LAN rejection here).
