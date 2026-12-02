"""Koneksi YouTube via API Key + Cookie (2 Des 2026, perintah akhi):
metode login hanya API Key dan Cookie; OAuth diparkir.
Semua panggilan YouTube di-mock — tanpa jaringan."""
import app.routers.resources as res


class _FakeResp:
    def __init__(self, status_code=200, payload=None, text="", url="https://www.youtube.com/"):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.url = url

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise res.httpx.HTTPStatusError("err", request=None, response=self)


def _add(client, headers, method, **kw):
    body = {"platform": "youtube", "account_name": "DomangWorld",
            "auth_method": method, **kw}
    r = client.post("/api/connections", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_add_cookie_requires_cookie_value(client, owner):
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "X", "auth_method": "cookie"},
        headers=owner)
    assert r.status_code == 400
    assert "Cookie wajib" in r.json()["detail"]


def test_add_cookie_connection_masked_and_unverified(client, owner):
    cid = _add(client, owner, "cookie", cookie="VISITOR=abc; SID=rahasia-123")
    r = client.get("/api/connections", headers=owner)
    row = [c for c in r.json()["connections"] if c["id"] == cid][0]
    assert row["status"] == "unverified"
    assert row["health"] == "unverified"
    assert "rahasia-123" not in str(row)
    assert "SID=rahasia" not in str(row)
    assert row["cookie_masked"].startswith("VISI")


def test_verify_cookie_logged_in(client, owner, monkeypatch):
    cid = _add(client, owner, "cookie", cookie="SID=valid")
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, follow_redirects=None:
        _FakeResp(200, text='<html>"isLoggedIn":true</html>'))
    r = client.post(f"/api/connections/{cid}/verify", headers=owner)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"
    assert "login terdeteksi" in r.json()["detail"]


def test_verify_cookie_logged_out_marks_error(client, owner, monkeypatch):
    cid = _add(client, owner, "cookie", cookie="SID=kadaluwarsa")
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, follow_redirects=None:
        _FakeResp(200, text='<html>"isLoggedIn":false</html>'))
    r = client.post(f"/api/connections/{cid}/verify", headers=owner)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "error"
    assert "sudah logout" in r.json()["detail"]


def test_verify_cookie_consent_stays_unverified(client, owner, monkeypatch):
    cid = _add(client, owner, "cookie", cookie="SID=x")
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, follow_redirects=None:
        _FakeResp(200, text='<html>consent</html>',
                  url="https://consent.youtube.com/"))
    r = client.post(f"/api/connections/{cid}/verify", headers=owner)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "unverified"
    assert "persetujuan" in r.json()["detail"]


def _verify_cookie_ok(client, owner, monkeypatch):
    cid = _add(client, owner, "cookie", cookie="SID=valid")
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, follow_redirects=None:
        _FakeResp(200, text='<html>"isLoggedIn":true</html>'))
    r = client.post(f"/api/connections/{cid}/verify", headers=owner)
    assert r.json()["verified"] is True
    return cid


def test_check_video_via_cookie_private(client, owner, monkeypatch):
    _verify_cookie_ok(client, owner, monkeypatch)

    def fake_post(url, params=None, headers=None, json=None, timeout=None):
        assert "youtubei/v1/player" in url
        assert headers.get("Cookie") == "SID=valid"
        return _FakeResp(200, {"playabilityStatus": {"status": "OK"},
                               "videoDetails": {"title": "S1E1 Private",
                                                "author": "Domang's World",
                                                "isPrivate": True,
                                                "isUnlisted": False}})

    monkeypatch.setattr(res.httpx, "post", fake_post)
    r = client.get("/api/connections/youtube/check-video",
                   params={"video": "VID12345678"}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["found"] is True
    assert r.json()["privacy_status"] == "private"
    assert r.json()["title"] == "S1E1 Private"


def test_check_video_via_cookie_login_required(client, owner, monkeypatch):
    _verify_cookie_ok(client, owner, monkeypatch)
    monkeypatch.setattr(
        res.httpx, "post",
        lambda url, params=None, headers=None, json=None, timeout=None:
        _FakeResp(200, {"playabilityStatus": {"status": "LOGIN_REQUIRED",
                                              "reason": "Sign in to confirm"}}))
    r = client.get("/api/connections/youtube/check-video",
                   params={"video": "VID12345678"}, headers=owner)
    assert r.json()["found"] is False
    assert "butuh login" in r.json()["reason"]


def test_check_video_api_key_private_note(client, owner, monkeypatch):
    # Akun segar: tanpa koneksi cookie lama yang akan didahulukan check-video.
    from conftest import second_user
    other = second_user(client, owner)
    cid = _add(client, other, "api", api_key="key-123")
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, follow_redirects=None:
        _FakeResp(200, {"items": [{"id": "dQw4w9WgXcQ"}]})
        if "/videos" in url and params.get("id") == "dQw4w9WgXcQ"
        else _FakeResp(200, {"items": []}))
    r = client.post(f"/api/connections/{cid}/verify", headers=other)
    assert r.json()["verified"] is True
    r = client.get("/api/connections/youtube/check-video",
                   params={"video": "VID12345678"}, headers=other)
    assert r.json()["found"] is False
    assert "Cookie" in (r.json().get("note") or "")
