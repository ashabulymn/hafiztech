"""POST /api/connections/youtube/thumbnail — pasang thumbnail kustom
(thumbnails.set) lewat koneksi YouTube OAuth HAFIZTECH (8 Des 2026).
Semua panggilan Google di-mock — tanpa jaringan."""
import sqlite3
from datetime import datetime, timedelta, timezone

import app.routers.resources as res
from app.config import settings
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


def _account_id(client, owner):
    return client.get("/api/auth/me", headers=owner).json()["id"]


def _insert_yt_oauth(client, owner):
    future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    conn = sqlite3.connect(settings.db_path)
    cur = conn.execute(
        "INSERT INTO connections (account_id, platform, account_name, auth_method, "
        "status, expires_at, access_token, refresh_token, created_at) "
        "VALUES (?, 'youtube', 'Domang', 'oauth', 'connected', ?, 'acc-1', 'ref-1', ?)",
        (_account_id(client, owner), future,
         datetime.now(timezone.utc).isoformat()))
    cid = cur.lastrowid
    conn.commit()
    conn.close()
    return cid


def _mocks(monkeypatch, upload_status=200):
    calls = {}

    def fake_post(url, data=None, headers=None, timeout=None, params=None,
                  content=None, **kw):
        if "upload/youtube/v3/thumbnails/set" in url:
            calls["upload"] = {"url": url, "params": params, "headers": headers,
                               "content": content}
            if upload_status != 200:
                return _FakeResp(upload_status, {"error": {"message": "forbidden"}})
            return _FakeResp(200, {"items": [{"snippet": {"thumbnails": {
                "default": {"url": "https://i.ytimg.com/vi/VID12345678/default.jpg"},
                "medium": {"url": "https://i.ytimg.com/vi/VID12345678/mqdefault.jpg"},
                "high": {"url": "https://i.ytimg.com/vi/VID12345678/hqdefault.jpg"},
                "maxres": {"url": "https://i.ytimg.com/vi/VID12345678/maxresdefault.jpg"},
            }}}]})
        raise AssertionError(f"POST tak terduga: {url}")

    def fake_get(url, params=None, headers=None, timeout=None, **kw):
        if "/videos" in url:
            return _FakeResp(200, {"items": [{"id": "VID12345678",
                                              "snippet": {
                                                  "title": "The Red Balloon | Domang Learns the Color Red",
                                                  "channelTitle": "Domang's World",
                                                  "publishedAt": "2026-12-03T12:00:00Z",
                                                  "thumbnails": {
                                                      "default": {"url": "https://i.ytimg.com/vi/VID12345678/default.jpg"},
                                                      "maxres": {"url": "https://i.ytimg.com/vi/VID12345678/maxresdefault.jpg"},
                                                  }},
                                              "status": {"privacyStatus": "public",
                                                         "uploadStatus": "processed"}}]})
        raise AssertionError(f"GET tak terduga: {url}")

    monkeypatch.setattr(res.httpx, "post", fake_post)
    monkeypatch.setattr(res.httpx, "get", fake_get)
    return calls


def test_set_thumbnail_success(client, owner, monkeypatch):
    cid = _insert_yt_oauth(client, owner)
    calls = _mocks(monkeypatch)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    r = client.post("/api/connections/youtube/thumbnail",
                    data={"video_id": "VID12345678", "conn_id": str(cid)},
                    files={"file": ("thumb.png", png, "image/png")},
                    headers=owner)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["set"] is True
    assert body["video_id"] == "VID12345678"
    assert body["title"] == "The Red Balloon | Domang Learns the Color Red"
    assert body["privacy_status"] == "public"
    assert body["thumbnails"]["maxres"].endswith("maxresdefault.jpg")
    up = calls["upload"]
    assert up["params"]["videoId"] == "VID12345678"
    assert up["headers"]["Authorization"] == "Bearer acc-1"
    assert up["headers"]["Content-Type"] == "image/png"
    assert up["content"] == png


def test_set_thumbnail_auto_picks_single_oauth(client, owner, monkeypatch):
    _insert_yt_oauth(client, owner)
    _mocks(monkeypatch)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 10
    r = client.post("/api/connections/youtube/thumbnail",
                    data={"video_id": "VID12345678"},
                    files={"file": ("thumb.png", png, "image/png")},
                    headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["set"] is True


def test_set_thumbnail_rejects_non_image(client, owner, monkeypatch):
    _insert_yt_oauth(client, owner)
    _mocks(monkeypatch)
    r = client.post("/api/connections/youtube/thumbnail",
                    data={"video_id": "VID12345678"},
                    files={"file": ("thumb.txt", b"hello", "text/plain")},
                    headers=owner)
    assert r.status_code == 400
    assert "PNG atau JPEG" in r.json()["detail"]


def test_set_thumbnail_rejects_oversized(client, owner, monkeypatch):
    _insert_yt_oauth(client, owner)
    _mocks(monkeypatch)
    big = b"\x89PNG\r\n\x1a\n" + b"\x00" * 2_000_000
    r = client.post("/api/connections/youtube/thumbnail",
                    data={"video_id": "VID12345678"},
                    files={"file": ("thumb.png", big, "image/png")},
                    headers=owner)
    assert r.status_code == 400
    assert "2 MB" in r.json()["detail"]


def test_set_thumbnail_no_connection(client, owner, monkeypatch):
    # Akun kedua tidak punya koneksi apa pun (DB sesi dipakai bersama tes lain).
    # second_user adalah helper biasa di conftest, bukan fixture.
    other = second_user(client, owner, email="thumb-no-conn@test.id")
    _mocks(monkeypatch)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 10
    r = client.post("/api/connections/youtube/thumbnail",
                    data={"video_id": "VID12345678"},
                    files={"file": ("thumb.png", png, "image/png")},
                    headers=other)
    assert r.status_code == 404


def test_set_thumbnail_youtube_error(client, owner, monkeypatch):
    _insert_yt_oauth(client, owner)
    _mocks(monkeypatch, upload_status=403)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 10
    r = client.post("/api/connections/youtube/thumbnail",
                    data={"video_id": "VID12345678"},
                    files={"file": ("thumb.png", png, "image/png")},
                    headers=owner)
    assert r.status_code == 400
    assert "forbidden" in r.json()["detail"]
