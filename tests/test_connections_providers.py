"""Connections + Providers + Router tests."""
from conftest import make_project


def test_platforms_list(client, owner):
    r = client.get("/api/connections/platforms", headers=owner)
    assert r.status_code == 200
    keys = [p["key"] for p in r.json()["platforms"]]
    for expected in ["fb", "ig", "x", "pinterest", "thread", "youtube",
                     "shopee", "tiktok", "github", "email", "gdrive", "calendar"]:
        assert expected in keys


def test_add_connection_api_requires_key(client, owner):
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "akun1", "auth_method": "api"},
        headers=owner)
    assert r.status_code == 400


def test_add_connection_and_masked_key(client, owner):
    # 2 Des 2026: status palsu dihapus — koneksi baru SELALU 'unverified'
    # sampai verifikasi nyata; tidak ada lagi tanggal kedaluwarsa karangan.
    # 3 Des 2026: platform memakai youtube (tiktok/api sudah tidak bisa
    # dibuat — metodenya tidak ada di PLATFORM_METHODS).
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "comfyhomeid_",
        "api_key": "secret-key-123456", "auth_method": "api"}, headers=owner)
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "unverified"
    assert data["health"] == "unverified"
    assert data["days_left"] is None
    assert data["api_key_masked"] == "secr****3456"
    assert "secret-key" not in str(data)
    return data["id"]


def test_delete_connection_needs_double_confirm(client, owner):
    cid = test_add_connection_and_masked_key(client, owner)
    r = client.delete(f"/api/connections/{cid}", headers=owner)
    assert r.json()["requires_double_confirm"] is True
    r = client.get("/api/connections", headers=owner)
    assert any(c["id"] == cid for c in r.json()["connections"])
    r = client.delete(f"/api/connections/{cid}?confirm=true", headers=owner)
    assert r.json()["deleted"] == cid
    r = client.get("/api/connections", headers=owner)
    assert all(c["id"] != cid for c in r.json()["connections"])


def test_reauth_and_open(client, owner, monkeypatch):
    import app.routers.resources as res

    class _FakeResp:
        def __init__(self, status_code, payload=None):
            self.status_code = status_code
            self._payload = payload or {}

        def json(self):
            return self._payload

        def raise_for_status(self):
            if self.status_code >= 400:
                raise res.httpx.HTTPStatusError("err", request=None,
                                                response=self)

    # Probe YouTube API key: video publik ditemukan -> terverifikasi.
    monkeypatch.setattr(res.httpx, "get",
                        lambda url, params=None, headers=None, timeout=None:
                        _FakeResp(200, {"items": [{"id": "dQw4w9WgXcQ"}]}))
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "DomangWorld",
        "api_key": "yt-key", "auth_method": "api"}, headers=owner)
    cid = r.json()["id"]
    assert r.json()["status"] == "unverified"
    r = client.post(f"/api/connections/{cid}/reauth", headers=owner)
    assert r.json()["status"] == "connected"
    assert r.json()["verified"] is True
    r = client.get(f"/api/connections/{cid}/open", headers=owner)
    assert "youtube.com" in r.json()["open_url"]
    assert r.json()["browser"] == "internal"


def test_reauth_no_probe_stays_unverified(client, owner):
    # Platform tanpa probe otomatis: reauth TIDAK BOLEH menandai connected.
    # 3 Des 2026: tiktok/api SUDAH punya probe (tambahan 5) — baris legacy
    # yang dipakai di sini adalah tiktok/oauth, metode yang tidak
    # ditawarkan untuk tiktok sehingga tidak ada cabang probe-nya di
    # _verify_connection. Baris disisipkan langsung ke DB (POST menolak
    # metode yang tidak ada di PLATFORM_METHODS).
    import sqlite3
    from app.config import settings
    account_id = client.get("/api/auth/me", headers=owner).json()["id"]
    conn = sqlite3.connect(settings.db_path)
    cur = conn.execute(
        "INSERT INTO connections (account_id, platform, account_name, api_key, "
        "auth_method, status, expires_at, created_at) "
        "VALUES (?, 'tiktok', 'akun2', 'k', 'oauth', 'unverified', NULL, ?)",
        (account_id, "2026-12-03T00:00:00+00:00"))
    cid = cur.lastrowid
    conn.commit()
    conn.close()
    r = client.post(f"/api/connections/{cid}/reauth", headers=owner)
    assert r.json()["status"] == "unverified"
    assert r.json()["verified"] is False
    assert "Belum ada verifikasi otomatis" in r.json()["detail"]


def test_provider_types_include_four(client, owner):
    r = client.get("/api/providers/types", headers=owner)
    types = [t["type"] for t in r.json()["types"]]
    assert types == ["openai", "gemini", "claude", "deepseek"]
    assert "muse2api" not in types  # muse2api is an OpenAI-compatible endpoint


def test_add_openai_provider_with_muse2api_url(client, owner):
    r = client.post("/api/providers", json={
        "type": "openai", "name": "muse2api",
        "base_url": "https://muse2api.masyamin.biz.id/v1",
        "api_key": "muse-key-123",
        "models": "gpt-4o, gpt-4o-mini"}, headers=owner)
    assert r.status_code == 200
    pid = r.json()["id"]
    assert r.json()["api_key_masked"] == "muse****-123"
    r = client.get(f"/api/providers/{pid}/models", headers=owner)
    models = [m["model"] for m in r.json()["models"]]
    # Only the typed models — no automatic defaults (blueprint §9, 2 Des 2026).
    assert models == ["gpt-4o", "gpt-4o-mini"]
    assert "dall-e-3" not in models and "sora" not in models
    return pid


def test_test_model_without_key_is_not_configured(client, owner):
    r = client.post("/api/providers", json={
        "type": "gemini", "name": "GeminiNoKey"}, headers=owner)
    pid = r.json()["id"]
    r = client.post(f"/api/providers/{pid}/test-model",
                    json={"model": "gemini-2.0-flash", "modality": "chat"}, headers=owner)
    assert r.json()["usable"] is False
    assert r.json()["reason"] == "not_configured"


def test_router_settings_and_pick(client, owner):
    pid = test_add_openai_provider_with_muse2api_url(client, owner)
    r = client.get(f"/api/providers/{pid}/models", headers=owner)
    chat_model = [m for m in r.json()["models"] if m["modality"] == "chat"][0]
    r = client.post("/api/providers/router/settings", json={
        "auto": True, "chat_model_id": chat_model["id"]}, headers=owner)
    assert r.json()["ok"] is True
    r = client.get("/api/providers/router/pick?modality=chat", headers=owner)
    assert r.json()["model"]["id"] == chat_model["id"]
    r = client.get("/api/providers/router/settings", headers=owner)
    assert r.json()["chat_model_id"] == chat_model["id"]


def test_router_failure_notifies_instead_of_silent_switch(client, owner):
    r = client.post("/api/providers/router/report-failure", json={
        "modality": "chat", "model": "gpt-4o", "error": "HTTP 429"}, headers=owner)
    assert r.json()["notified"] is True
    r = client.get("/api/inbox", headers=owner)
    assert any("gpt-4o" in m["body"] for m in r.json()["messages"])
