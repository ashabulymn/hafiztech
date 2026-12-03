"""Tambahan 5 (3 Des 2026): API + Cookie untuk 7 platform sosial
(fb/ig/x/pinterest/thread/shopee/tiktok). Matriks verifikasi dua arah:
kredensial valid -> connected; tidak valid -> error/unverified + pesan
jujur. Semua HTTP di-mock — tanpa jaringan.

Penanda cookie dipakai dari riset HTML logged-out 3 Des 2026:
fb/ig/thread = USER_ID Meta ("0" = logout); x = link onboarding login /
avatar pbs.twimg.com; pinterest = "is_authenticated". Shopee + TikTok
TIDAK PUNYA penanda andal -> probe selalu jujur "tidak bisa memastikan".
"""
import pytest

import app.routers.resources as res
from conftest import second_user


class _FakeResp:
    def __init__(self, status_code, payload=None, text="", url="https://example.com/"):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.url = url
        self.content = (text or "").encode()

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise res.httpx.HTTPStatusError("err", request=None, response=self)


API_OK = {
    "fb": {"id": "1", "name": "Yamin"},
    "ig": {"id": "2", "username": "yamin"},
    "x": {"data": {"id": "3", "username": "yamin"}},
    "pinterest": {"username": "yamin"},
    "thread": {"id": "4", "username": "yamin"},
    "tiktok": {"data": {"user": {"open_id": "o1", "display_name": "Yamin"}}},
}

COOKIE_HTML = {
    "fb": {"in": '{"USER_ID":"12345","NAME":"Yamin"}',
           "out": '{"USER_ID":"0","NAME":""}',
           "none": "<html>kosong</html>"},
    "ig": {"in": '{"USER_ID":"67890"}',
           "out": '{"USER_ID":"0"}',
           "none": "<html>kosong</html>"},
    "thread": {"in": '{"USER_ID":"111"}',
               "out": '{"USER_ID":"0"}',
               "none": "<html>kosong</html>"},
    "x": {"in": '<img src="https://pbs.twimg.com/profile_images/abc.jpg">',
          "out": '<a href="/i/jf/onboarding/web?mode=login">Sign in</a>',
          "none": "<html>kosong</html>"},
    "pinterest": {"in": '"is_authenticated":true',
                  "out": '"is_authenticated":false',
                  "none": "<html>kosong</html>"},
    "shopee": {"in": "<html>beranda shopee</html>",
               "out": "<html>beranda shopee</html>",
               "none": "<html>beranda shopee</html>"},
    "tiktok": {"in": "<html>for you</html>",
               "out": "<html>for you</html>",
               "none": "<html>for you</html>"},
}

SOCIAL_PLATFORMS = ["fb", "ig", "x", "pinterest", "thread", "tiktok"]
COOKIE_VERIFIABLE = ["fb", "ig", "x", "pinterest", "thread"]


def _verify(client, headers, monkeypatch, platform, method, field, value, fake_get):
    monkeypatch.setattr(res.httpx, "get", fake_get)
    body = {"platform": platform, "account_name": f"{platform}-akun",
            "auth_method": method, field: value}
    r = client.post("/api/connections", json=body, headers=headers)
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    assert r.json()["status"] == "unverified"
    return client.post(f"/api/connections/{cid}/verify", headers=headers).json()


@pytest.mark.parametrize("platform", SOCIAL_PLATFORMS)
def test_social_api_valid_then_invalid(client, owner, monkeypatch, platform):
    u = second_user(client, owner, email=f"soc-api-{platform}@test.id")
    # Token valid -> connected.
    out = _verify(client, u, monkeypatch, platform, "api", "api_key", "good-token",
                  lambda url, params=None, headers=None, timeout=None, **kw:
                  _FakeResp(200, API_OK[platform]))
    assert out["verified"] is True, out
    assert out["status"] == "connected"
    # Token ditolak (401) -> error jujur, TIDAK PERNAH connected.
    out = _verify(client, u, monkeypatch, platform, "api", "api_key", "bad-token",
                  lambda url, params=None, headers=None, timeout=None, **kw:
                  _FakeResp(401, {"error": "invalid token"}))
    assert out["verified"] is False, out
    assert out["status"] == "error"
    assert "menolak token" in out["detail"]


@pytest.mark.parametrize("platform", COOKIE_VERIFIABLE)
def test_social_cookie_markers(client, owner, monkeypatch, platform):
    u = second_user(client, owner, email=f"soc-ck-{platform}@test.id")
    html = COOKIE_HTML[platform]
    # Cookie login -> connected.
    out = _verify(client, u, monkeypatch, platform, "cookie", "cookie", "SID=abc",
                  lambda url, params=None, headers=None, timeout=None, **kw:
                  _FakeResp(200, {}, text=html["in"]))
    assert out["verified"] is True, out
    assert out["status"] == "connected"
    # Cookie logout -> error jujur.
    out = _verify(client, u, monkeypatch, platform, "cookie", "cookie", "SID=old",
                  lambda url, params=None, headers=None, timeout=None, **kw:
                  _FakeResp(200, {}, text=html["out"]))
    assert out["verified"] is False, out
    assert out["status"] == "error"
    # Tanpa penanda login -> jujur tidak bisa memastikan, status tetap unverified.
    out = _verify(client, u, monkeypatch, platform, "cookie", "cookie", "SID=???",
                  lambda url, params=None, headers=None, timeout=None, **kw:
                  _FakeResp(200, {}, text=html["none"]))
    assert out["verified"] is False, out
    assert out["status"] == "unverified"
    assert "Tidak bisa memastikan" in out["detail"]


@pytest.mark.parametrize("platform", ["shopee", "tiktok"])
def test_social_cookie_cannot_be_verified(client, owner, monkeypatch, platform):
    # Shopee + TikTok tidak punya penanda login yang andal di HTML-nya:
    # probe memanggil halaman nyata, tapi hasilnya SELALU "tidak bisa
    # memastikan" — bukan ditebak valid atau ditebak mati.
    u = second_user(client, owner, email=f"soc-ck-{platform}@test.id")
    html = COOKIE_HTML[platform]
    for case in ("in", "out"):
        out = _verify(client, u, monkeypatch, platform, "cookie", "cookie", "SID=abc",
                      lambda url, params=None, headers=None, timeout=None, **kw:
                      _FakeResp(200, {}, text=html[case]))
        assert out["verified"] is False, out
        assert out["status"] == "unverified"
        assert "Tidak bisa memastikan" in out["detail"]
