"""Tambahan 7 (3 Des 2026): rombak Connection — PLATFORM_METHODS sebagai
satu-satunya sumber kebenaran + penolakan backend + alur Simpan &
Verifikasi. Alur modal TIDAK diuji lewat browser — cukup endpoint +
logika map-nya."""
import app.routers.resources as res
from conftest import second_user


class _FakeResp:
    def __init__(self, status_code, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.url = "https://www.youtube.com/"

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


def _methods(client, owner):
    r = client.get("/api/connections/platforms", headers=owner)
    assert r.status_code == 200
    return {p["key"]: p["methods"] for p in r.json()["platforms"]}


def test_platforms_methods_map(client, owner):
    m = _methods(client, owner)
    assert m["youtube"] == ["cookie", "oauth", "api"]
    assert m["gdrive"] == ["cookie", "oauth", "api"]
    assert m["calendar"] == ["cookie", "oauth", "api"]
    assert m["email"] == ["cookie", "oauth", "api"]
    assert m["github"] == ["cookie", "oauth", "api"]
    for key in ("fb", "ig", "x", "pinterest", "thread", "tiktok"):
        assert m[key] == ["cookie", "api"], key
    assert m["shopee"] == ["cookie"]  # API Shopee butuh partner_id +
    # partner_key + shop_id + signature — satu field kunci tidak mungkin
    # lolos verifikasi, jadi 'api' sengaja tidak ditawarkan.


def test_post_rejects_unsupported_method(client, owner):
    # oauth untuk tiktok: tidak ada di map
    r = client.post("/api/connections", json={
        "platform": "tiktok", "account_name": "akun", "auth_method": "oauth"},
        headers=owner)
    assert r.status_code == 400
    assert "belum tersedia" in r.json()["detail"]
    # api untuk shopee: tidak ditawarkan (butuh kredensial partner + signing)
    r = client.post("/api/connections", json={
        "platform": "shopee", "account_name": "shop", "api_key": "k",
        "auth_method": "api"}, headers=owner)
    assert r.status_code == 400
    assert "belum tersedia" in r.json()["detail"]
    # cookie untuk github: sekarang diizinkan (3 Des 2026)
    r = client.post("/api/connections", json={
        "platform": "github", "account_name": "gh", "cookie": "c",
        "auth_method": "cookie"}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "unverified"
    # browser tidak lagi ditawarkan di mana pun
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "yt", "auth_method": "browser"},
        headers=owner)
    assert r.status_code == 400


def test_save_verify_youtube_api_success_and_bad_key(client, owner, monkeypatch):
    # Akun sendiri (bukan owner): koneksi 'connected' yang dibuat di sini
    # tidak boleh mencemari tes lain yang mengasumsikan owner belum punya
    # koneksi YouTube (DB tes dipakai bersama satu sesi).
    u = second_user(client, owner, email="cp-api@test.id")
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {"items": [{"id": "dQw4w9WgXcQ"}]}))
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "YT OK",
        "api_key": "good-key", "auth_method": "api"}, headers=u)
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    assert r.json()["status"] == "unverified"
    r = client.post(f"/api/connections/{cid}/verify", headers=u)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"
    # key salah -> error jujur, status tidak connected
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(403, {"error": {"message": "bad key"}}))
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "YT Bad",
        "api_key": "bad-key", "auth_method": "api"}, headers=u)
    cid = r.json()["id"]
    r = client.post(f"/api/connections/{cid}/verify", headers=u)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "error"


def test_save_verify_youtube_cookie_success_and_invalid(client, owner, monkeypatch):
    # Akun sendiri (bukan owner) — alasan sama seperti tes api di atas.
    u = second_user(client, owner, email="cp-cookie@test.id")
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {}, text='{"isLoggedIn":true}'))
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "YT Cookie",
        "cookie": "SID=abc; HSID=def", "auth_method": "cookie"}, headers=u)
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    r = client.post(f"/api/connections/{cid}/verify", headers=u)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"
    # cookie mati -> error jujur
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {}, text='{"isLoggedIn":false}'))
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "YT Cookie Mati",
        "cookie": "SID=old", "auth_method": "cookie"}, headers=u)
    cid = r.json()["id"]
    r = client.post(f"/api/connections/{cid}/verify", headers=u)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "error"
