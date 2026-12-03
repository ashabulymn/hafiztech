"""Tambahan 2+3 (3 Des 2026): OAuth Google generik (gdrive/calendar/email),
OAuth GitHub, probe verify baru (gdrive/calendar api, email SMTP, cookie
Google/GitHub). Semua panggilan jaringan di-mock — tanpa jaringan."""
import smtplib
import urllib.parse

import app.routers.resources as res
from conftest import second_user


class _FakeResp:
    def __init__(self, status_code, payload=None, text="", url="https://example.com/"):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.url = url

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise res.httpx.HTTPStatusError("err", request=None, response=self)


def _enable_google(monkeypatch):
    monkeypatch.setattr(res.settings, "google_client_id", "test-client-id")
    monkeypatch.setattr(res.settings, "google_client_secret", "test-client-secret")
    monkeypatch.setattr(res.settings, "app_url", "https://hafiztech.masyamin.biz.id")


def _enable_github(monkeypatch):
    monkeypatch.setattr(res.settings, "github_client_id", "test-gh-id")
    monkeypatch.setattr(res.settings, "github_client_secret", "test-gh-secret")
    monkeypatch.setattr(res.settings, "app_url", "https://hafiztech.masyamin.biz.id")


def _google_mocks(monkeypatch):
    def fake_post(url, data=None, headers=None, timeout=None, **kw):
        if "oauth2.googleapis.com/token" in url:
            return _FakeResp(200, {"access_token": "acc-1", "refresh_token": "ref-1",
                                   "expires_in": 3600})
        raise AssertionError(f"POST tak terduga: {url}")

    def fake_get(url, params=None, headers=None, timeout=None, **kw):
        if "/channels" in url:
            return _FakeResp(200, {"items": [{"id": "UC123",
                                              "snippet": {"title": "Domang's World"}}]})
        if "drive/v3/about" in url:
            return _FakeResp(200, {"user": {"displayName": "Yamin",
                                            "emailAddress": "ashabulymn@gmail.com"}})
        if "calendar/v3/users/me/calendarList" in url:
            return _FakeResp(200, {"items": [{"id": "ashabulymn@gmail.com",
                                              "summary": "Yamin", "primary": True}]})
        if "gmail/v1/users/me/profile" in url:
            return _FakeResp(200, {"emailAddress": "ashabulymn@gmail.com",
                                   "messagesTotal": 5})
        raise AssertionError(f"GET tak terduga: {url}")

    monkeypatch.setattr(res.httpx, "post", fake_post)
    monkeypatch.setattr(res.httpx, "get", fake_get)


def _google_start_and_callback(client, headers, monkeypatch, platform):
    _enable_google(monkeypatch)
    _google_mocks(monkeypatch)
    r = client.get("/api/connections/google/oauth/start",
                   params={"platform": platform}, headers=headers)
    assert r.status_code == 200, r.text
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(r.json()["auth_url"]).query)
    state = qs["state"][0]
    r = client.get("/api/connections/google/oauth/callback",
                   params={"code": "auth-code-1", "state": state},
                   follow_redirects=False)
    assert r.status_code == 302, r.text
    assert f"connection=connected&platform={platform}" in r.headers["location"]
    rows = client.get("/api/connections", headers=headers).json()["connections"]
    found = [c for c in rows if c["platform"] == platform and c["auth_method"] == "oauth"]
    assert len(found) == 1, rows
    return found[0]


def test_google_start_unconfigured_is_503(client, owner):
    r = client.get("/api/connections/google/oauth/start",
                   params={"platform": "gdrive"}, headers=owner)
    assert r.status_code == 503
    assert "belum dikonfigurasi" in r.json()["detail"]


def test_google_start_scopes_per_platform(client, owner, monkeypatch):
    _enable_google(monkeypatch)
    cases = {"gdrive": "drive.readonly", "calendar": "calendar.readonly",
             "email": "gmail.readonly", "youtube": "youtube.readonly"}
    for platform, scope_part in cases.items():
        r = client.get("/api/connections/google/oauth/start",
                       params={"platform": platform}, headers=owner)
        assert r.status_code == 200, r.text
        url = r.json()["auth_url"]
        assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        assert scope_part in qs["scope"][0], qs
        assert qs["redirect_uri"][0].endswith("/api/connections/google/oauth/callback")


def test_google_start_unknown_platform_400(client, owner, monkeypatch):
    _enable_google(monkeypatch)
    r = client.get("/api/connections/google/oauth/start",
                   params={"platform": "tiktok"}, headers=owner)
    assert r.status_code == 400


def test_google_callback_upserts_each_platform(client, owner, monkeypatch):
    for i, (platform, name) in enumerate(
            [("gdrive", "Yamin"), ("calendar", "Yamin"), ("email", "ashabulymn@gmail.com")]):
        u = second_user(client, owner, email=f"gg-{platform}@test.id")
        conn = _google_start_and_callback(client, u, monkeypatch, platform)
        assert conn["status"] == "connected"
        assert conn["external_name"] == name


def test_github_start_unconfigured_is_503(client, owner):
    r = client.get("/api/connections/github/oauth/start", headers=owner)
    assert r.status_code == 503
    assert "belum dikonfigurasi" in r.json()["detail"]


def test_github_start_returns_auth_url(client, owner, monkeypatch):
    _enable_github(monkeypatch)
    r = client.get("/api/connections/github/oauth/start", headers=owner)
    assert r.status_code == 200, r.text
    url = r.json()["auth_url"]
    assert url.startswith("https://github.com/login/oauth/authorize?")
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    assert qs["scope"][0] == "read:user"
    assert qs["redirect_uri"][0].endswith("/api/connections/github/oauth/callback")


def _github_callback(client, headers, monkeypatch):
    _enable_github(monkeypatch)

    def fake_post(url, data=None, headers=None, timeout=None, **kw):
        if "github.com/login/oauth/access_token" in url:
            return _FakeResp(200, {"access_token": "gh-acc-1", "token_type": "bearer"})
        raise AssertionError(f"POST tak terduga: {url}")

    def fake_get(url, params=None, headers=None, timeout=None, **kw):
        if url.rstrip("/").endswith("/user"):
            return _FakeResp(200, {"login": "ashabulymn", "id": 4242})
        raise AssertionError(f"GET tak terduga: {url}")

    monkeypatch.setattr(res.httpx, "post", fake_post)
    monkeypatch.setattr(res.httpx, "get", fake_get)
    r = client.get("/api/connections/github/oauth/start", headers=headers)
    assert r.status_code == 200, r.text
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(r.json()["auth_url"]).query)
    r = client.get("/api/connections/github/oauth/callback",
                   params={"code": "gh-code-1", "state": qs["state"][0]},
                   follow_redirects=False)
    assert r.status_code == 302, r.text
    assert "connection=connected&platform=github" in r.headers["location"]
    rows = client.get("/api/connections", headers=headers).json()["connections"]
    found = [c for c in rows if c["platform"] == "github" and c["auth_method"] == "oauth"]
    assert len(found) == 1, rows
    return found[0]


def test_github_callback_upserts_oauth_connection(client, owner, monkeypatch):
    u = second_user(client, owner, email="gh-cb@test.id")
    conn = _github_callback(client, u, monkeypatch)
    assert conn["status"] == "connected"
    assert conn["external_name"] == "ashabulymn"
    assert conn["external_id"] == "4242"
    assert conn["expires_at"] is None  # token GitHub tidak kedaluwarsa


def test_gdrive_api_key_valid_and_bad(client, owner, monkeypatch):
    u = second_user(client, owner, email="gd-api@test.id")
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {"files": []}))
    r = client.post("/api/connections", json={
        "platform": "gdrive", "account_name": "Drive OK",
        "api_key": "good-key", "auth_method": "api"}, headers=u)
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    r = client.post(f"/api/connections/{cid}/verify", headers=u)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"
    assert "hanya melihat data publik" in r.json()["detail"]
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(400, {"error": {"message": "bad key"}}))
    r = client.post("/api/connections", json={
        "platform": "gdrive", "account_name": "Drive Bad",
        "api_key": "bad-key", "auth_method": "api"}, headers=u)
    cid = r.json()["id"]
    r = client.post(f"/api/connections/{cid}/verify", headers=u)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "error"


def test_calendar_api_key_valid(client, owner, monkeypatch):
    u = second_user(client, owner, email="cal-api@test.id")
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {"items": []}))
    r = client.post("/api/connections", json={
        "platform": "calendar", "account_name": "Cal OK",
        "api_key": "good-key", "auth_method": "api"}, headers=u)
    cid = r.json()["id"]
    r = client.post(f"/api/connections/{cid}/verify", headers=u)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"


def test_github_oauth_probe_ok(client, owner, monkeypatch):
    u = second_user(client, owner, email="gh-probe@test.id")
    conn = _github_callback(client, u, monkeypatch)
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {"login": "ashabulymn", "id": 4242}))
    r = client.post(f"/api/connections/{conn['id']}/verify", headers=u)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"


def test_github_cookie_markers(client, owner, monkeypatch):
    u = second_user(client, owner, email="gh-cookie@test.id")

    def _make_cookie_conn():
        r = client.post("/api/connections", json={
            "platform": "github", "account_name": "GH Cookie",
            "cookie": "user_session=abc", "auth_method": "cookie"}, headers=u)
        assert r.status_code == 200, r.text
        return r.json()["id"]

    # Login: meta user-login berisi nama.
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {}, text='<meta name="user-login" content="octocat">'))
    r = client.post(f"/api/connections/{_make_cookie_conn()}/verify", headers=u)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"
    # Logout: meta user-login KOSONG.
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {}, text='<meta name="user-login" content="">'))
    r = client.post(f"/api/connections/{_make_cookie_conn()}/verify", headers=u)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "error"
    # Tanpa penanda sama sekali: jujur tidak bisa memastikan.
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {}, text="<html>kosong</html>"))
    r = client.post(f"/api/connections/{_make_cookie_conn()}/verify", headers=u)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "unverified"
    assert "Tidak bisa memastikan" in r.json()["detail"]


def test_google_cookie_redirect_is_logout_and_ambiguous(client, owner, monkeypatch):
    u = second_user(client, owner, email="gd-cookie@test.id")

    def _make_cookie_conn():
        r = client.post("/api/connections", json={
            "platform": "gdrive", "account_name": "Drive Cookie",
            "cookie": "SID=abc", "auth_method": "cookie"}, headers=u)
        assert r.status_code == 200, r.text
        return r.json()["id"]

    # Redirect ke accounts.google.com = logout (penanda andal).
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {}, text="<html>login</html>",
                  url="https://accounts.google.com/v3/signin/identifier"))
    r = client.post(f"/api/connections/{_make_cookie_conn()}/verify", headers=u)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "error"
    # Tetap di drive.google.com tapi tanpa penanda login positif:
    # jujur tidak bisa memastikan (bukan ditebak valid).
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, params=None, headers=None, timeout=None, **kw:
        _FakeResp(200, {}, text="<html>drive</html>",
                  url="https://drive.google.com/"))
    r = client.post(f"/api/connections/{_make_cookie_conn()}/verify", headers=u)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "unverified"
    assert "Tidak bisa memastikan" in r.json()["detail"]


class _FakeSMTP:
    """SMTP Gmail palsu: login sukses hanya untuk app password yang benar."""
    instances = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port
        _FakeSMTP.instances.append(self)

    def starttls(self):
        return None

    def login(self, user, password):
        if password != "good-app-pass":
            raise smtplib.SMTPAuthenticationError(535, b"Bad credentials")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_email_smtp_app_password(client, owner, monkeypatch):
    u = second_user(client, owner, email="mail-smtp@test.id")
    monkeypatch.setattr(smtplib, "SMTP", _FakeSMTP)

    def _make_conn(account_name, key):
        r = client.post("/api/connections", json={
            "platform": "email", "account_name": account_name,
            "api_key": key, "auth_method": "api"}, headers=u)
        assert r.status_code == 200, r.text
        return r.json()["id"]

    r = client.post(f"/api/connections/{_make_conn('user@gmail.com', 'good-app-pass')}/verify",
                    headers=u)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"
    assert "Login SMTP Gmail berhasil" in r.json()["detail"]
    r = client.post(f"/api/connections/{_make_conn('user@gmail.com', 'wrong-pass')}/verify",
                    headers=u)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "error"
    assert "Gmail menolak app password" in r.json()["detail"]
    # Bukan Gmail: ditolak jujur, status tidak berubah.
    r = client.post(f"/api/connections/{_make_conn('user@yahoo.com', 'good-app-pass')}/verify",
                    headers=u)
    assert r.json()["verified"] is False
    assert r.json()["status"] == "unverified"
    assert "hanya mendukung Gmail" in r.json()["detail"]


def test_google_oauth_probes_ok(client, owner, monkeypatch):
    # gdrive oauth: callback lalu verify dengan mock profil.
    u = second_user(client, owner, email="gd-oauth-probe@test.id")
    conn = _google_start_and_callback(client, u, monkeypatch, "gdrive")
    _google_mocks(monkeypatch)
    r = client.post(f"/api/connections/{conn['id']}/verify", headers=u)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"
    # email oauth: sama, profil Gmail.
    u2 = second_user(client, owner, email="mail-oauth-probe@test.id")
    conn2 = _google_start_and_callback(client, u2, monkeypatch, "email")
    _google_mocks(monkeypatch)
    r = client.post(f"/api/connections/{conn2['id']}/verify", headers=u2)
    assert r.json()["verified"] is True
    assert r.json()["status"] == "connected"
    assert "ashabulymn@gmail.com" in r.json()["detail"]
