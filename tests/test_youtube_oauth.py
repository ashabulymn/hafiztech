"""Koneksi YouTube via Google OAuth di menu Connection (2 Des 2026) +
status koneksi yang jujur: 'connected' hanya setelah verifikasi nyata.
Semua panggilan Google di-mock — tanpa jaringan."""
import urllib.parse

import app.routers.resources as res
from conftest import second_user


class _FakeResp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise res.httpx.HTTPStatusError("err", request=None, response=self)


def _enable_oauth(monkeypatch):
    monkeypatch.setattr(res.settings, "google_client_id", "test-client-id")
    monkeypatch.setattr(res.settings, "google_client_secret", "test-client-secret")
    monkeypatch.setattr(res.settings, "app_url", "https://hafiztech.masyamin.biz.id")


def _google_mocks(monkeypatch, channel_title="Domang's World"):
    def fake_post(url, data=None, headers=None, timeout=None):
        if "oauth2.googleapis.com/token" in url:
            return _FakeResp(200, {"access_token": "acc-1", "refresh_token": "ref-1",
                                   "expires_in": 3600})
        if "oauth2.googleapis.com/revoke" in url:
            return _FakeResp(200, {})
        raise AssertionError(f"POST tak terduga: {url}")

    def fake_get(url, params=None, headers=None, timeout=None):
        if "/channels" in url:
            return _FakeResp(200, {"items": [{"id": "UC123",
                                              "snippet": {"title": channel_title},
                                              "statistics": {"subscriberCount": "100",
                                                             "videoCount": "5"}}]})
        if "/videos" in url:
            return _FakeResp(200, {"items": [{"id": "VID12345678",
                                              "snippet": {"title": "S1E1 - Test",
                                                          "channelTitle": channel_title,
                                                          "publishedAt": "2026-12-01T12:00:00Z"},
                                              "status": {"privacyStatus": "public",
                                                         "uploadStatus": "processed"}}]})
        raise AssertionError(f"GET tak terduga: {url}")

    monkeypatch.setattr(res.httpx, "post", fake_post)
    monkeypatch.setattr(res.httpx, "get", fake_get)


def _start_and_callback(client, owner, monkeypatch):
    _enable_oauth(monkeypatch)
    _google_mocks(monkeypatch)
    r = client.get("/api/connections/youtube/oauth/start", headers=owner)
    assert r.status_code == 200, r.text
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(r.json()["auth_url"]).query)
    state = qs["state"][0]
    r = client.get("/api/connections/youtube/oauth/callback",
                   params={"code": "auth-code-1", "state": state},
                   follow_redirects=False)
    assert r.status_code == 302, r.text
    assert "youtube=connected" in r.headers["location"]
    rows = client.get("/api/connections", headers=owner).json()["connections"]
    yt = [c for c in rows if c["platform"] == "youtube" and c["auth_method"] == "oauth"]
    assert len(yt) == 1
    return yt[0]


def test_start_unconfigured_is_503(client, owner):
    r = client.get("/api/connections/youtube/oauth/start", headers=owner)
    assert r.status_code == 503
    assert "belum dikonfigurasi" in r.json()["detail"]


def test_start_returns_google_auth_url(client, owner, monkeypatch):
    _enable_oauth(monkeypatch)
    r = client.get("/api/connections/youtube/oauth/start", headers=owner)
    assert r.status_code == 200
    url = r.json()["auth_url"]
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert "youtube.readonly" in qs["scope"][0]
    assert "youtube.upload" in qs["scope"][0]
    assert qs["redirect_uri"][0].endswith("/api/connections/youtube/oauth/callback")
    assert qs["access_type"][0] == "offline"


def test_callback_bad_state_redirects_error(client, owner, monkeypatch):
    _enable_oauth(monkeypatch)
    r = client.get("/api/connections/youtube/oauth/callback",
                   params={"code": "x", "state": "tidak-ada"},
                   follow_redirects=False)
    assert r.status_code == 302
    assert "youtube=error" in r.headers["location"]
    assert "state_tidak_valid" in r.headers["location"]


def test_full_oauth_flow_stores_verified_connection(client, owner, monkeypatch):
    yt = _start_and_callback(client, owner, monkeypatch)
    assert yt["status"] == "connected"
    assert yt["account_name"] == "Domang's World"
    assert yt["external_id"] == "UC123"
    assert yt["external_name"] == "Domang's World"
    # Token tidak pernah bocor ke frontend.
    assert "access_token" not in yt and "refresh_token" not in yt
    assert "ref-1" not in str(yt) and "acc-1" not in str(yt)


def test_channel_and_check_video(client, owner, monkeypatch):
    yt = _start_and_callback(client, owner, monkeypatch)
    r = client.get(f"/api/connections/{yt['id']}/youtube/channel", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Domang's World"
    assert r.json()["subscribers"] == "100"
    r = client.get("/api/connections/youtube/check-video",
                   params={"video": "https://www.youtube.com/watch?v=VID12345678"},
                   headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["found"] is True
    assert r.json()["privacy_status"] == "public"
    assert r.json()["title"] == "S1E1 - Test"


def test_check_video_without_connection_is_404(client, owner, monkeypatch):
    # Akun kedua yang masih kosong — tanpa koneksi YouTube apa pun.
    _enable_oauth(monkeypatch)
    other = second_user(client, owner)
    r = client.get("/api/connections/youtube/check-video",
                   params={"video": "VID12345678"}, headers=other)
    assert r.status_code == 404


def test_refresh_renews_token_and_verifies_channel(client, owner, monkeypatch):
    yt = _start_and_callback(client, owner, monkeypatch)
    # Buat token kedaluwarsa: pemakaian berikutnya harus refresh dulu.
    from app.db import connect
    from datetime import datetime, timedelta
    past = (datetime.utcnow() - timedelta(hours=2)).isoformat()
    with connect() as conn:
        conn.execute("UPDATE connections SET expires_at = ? WHERE id = ?", (past, yt["id"]))
    r = client.post(f"/api/connections/{yt['id']}/youtube/refresh", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["refreshed"] is True
    assert r.json()["verified"] is True
    assert r.json()["channel"] == "Domang's World"


def test_verify_youtube_api_key(client, owner, monkeypatch):
    _google_mocks(monkeypatch)
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "YT Key",
        "api_key": "key-123", "auth_method": "api"}, headers=owner)
    cid = r.json()["id"]
    assert r.json()["status"] == "unverified"
    r = client.post(f"/api/connections/{cid}/verify", headers=owner)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"


def test_verify_rejected_key_marks_error(client, owner, monkeypatch):
    monkeypatch.setattr(res.httpx, "get",
                        lambda url, params=None, headers=None, timeout=None:
                        _FakeResp(403, {"error": {"message": "bad key"}}))
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "YT Bad",
        "api_key": "bad", "auth_method": "api"}, headers=owner)
    cid = r.json()["id"]
    r = client.post(f"/api/connections/{cid}/verify", headers=owner)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "error"


def test_platforms_count_only_verified(client, owner, monkeypatch):
    _google_mocks(monkeypatch)
    r = client.post("/api/connections", json={
        "platform": "github", "account_name": "gh1",
        "api_key": "tok", "auth_method": "api"}, headers=owner)
    assert r.json()["status"] == "unverified"
    r = client.get("/api/connections/platforms", headers=owner)
    gh = [p for p in r.json()["platforms"] if p["key"] == "github"][0]
    assert gh["connected"] == 0  # belum terverifikasi -> tidak dihitung


def test_other_account_cannot_use_youtube_connection(client, owner, monkeypatch):
    yt = _start_and_callback(client, owner, monkeypatch)
    other = second_user(client, owner)
    r = client.get(f"/api/connections/{yt['id']}/youtube/channel", headers=other)
    assert r.status_code == 404
    r = client.post(f"/api/connections/{yt['id']}/youtube/refresh", headers=other)
    assert r.status_code == 404
