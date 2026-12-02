"""Temporary direct login (TEMP_DIRECT_LOGIN) — owner email only."""
import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def _direct_login_settings(monkeypatch):
    monkeypatch.setattr(settings, "temp_direct_login", True)
    monkeypatch.setattr(settings, "owner_email", "owner@test.id")
    yield
    monkeypatch.setattr(settings, "temp_direct_login", False)
    monkeypatch.setattr(settings, "owner_email", "")


def test_direct_login_owner_ok(client):
    r = client.post("/api/auth/direct-login", json={"email": "owner@test.id"})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200, r.text
    assert r.json()["email"] == "owner@test.id"
    assert r.json()["is_owner"] is True


def test_direct_login_other_email_rejected(client):
    r = client.post("/api/auth/direct-login", json={"email": "stranger@test.id"})
    assert r.status_code == 403, r.text


def test_direct_login_flag_off(client, monkeypatch):
    monkeypatch.setattr(settings, "temp_direct_login", False)
    r = client.post("/api/auth/direct-login", json={"email": "owner@test.id"})
    assert r.status_code == 404, r.text


def test_direct_login_no_owner_email(client, monkeypatch):
    monkeypatch.setattr(settings, "owner_email", "")
    r = client.post("/api/auth/direct-login", json={"email": "owner@test.id"})
    assert r.status_code == 404, r.text


def test_auth_config_reports_direct_login(client):
    r = client.get("/api/auth/config")
    assert r.status_code == 200, r.text
    assert r.json()["direct_login_available"] is True
