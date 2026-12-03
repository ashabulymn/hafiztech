"""Browser lokal (3 Des 2026): Chromium Playwright di dalam container.

Semua tes API memakai driver Playwright PALSU (monkeypatch) — Chromium
tidak pernah diunduh di tes. Satu smoke test browser asli, SKIP kecuali
env HAFIZTECH_BROWSER_SMOKE=1.
"""
import os
import time

import pytest

from app import browser_local
from conftest import second_user

# PNG 1x1 transparan (isi screenshot palsu).
PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class FakeMouse:
    def __init__(self):
        self.clicks = []
        self.wheels = []

    async def click(self, x, y):
        self.clicks.append((x, y))

    async def wheel(self, dx, dy):
        self.wheels.append((dx, dy))


class FakeKeyboard:
    def __init__(self):
        self.typed = []
        self.pressed = []

    async def type(self, text):
        self.typed.append(text)

    async def press(self, key):
        self.pressed.append(key)


class FakePage:
    def __init__(self):
        self.url = "about:blank"
        self._title = ""
        self.mouse = FakeMouse()
        self.keyboard = FakeKeyboard()
        self.clicked = []
        self.filled = []
        self.navigated = []

    async def goto(self, url, wait_until="domcontentloaded", timeout=30000):
        self.url = url
        self._title = f"Title of {url}"
        self.navigated.append(url)
        return None

    async def title(self):
        return self._title

    async def screenshot(self, path=None):
        if path:
            with open(path, "wb") as f:
                f.write(PNG_1X1)
        return PNG_1X1

    async def click(self, selector, timeout=5000):
        self.clicked.append(selector)

    async def fill(self, selector, text, timeout=5000):
        self.filled.append((selector, text))

    async def go_back(self):
        self.navigated.append("back")

    async def go_forward(self):
        self.navigated.append("forward")

    async def reload(self):
        self.navigated.append("reload")

    async def close(self):
        pass


class FakeContext:
    def __init__(self, chromium):
        self.chromium = chromium
        self.page = FakePage()
        self.closed = False

    @property
    def pages(self):
        return [self.page]

    async def new_page(self):
        return self.page

    async def cookies(self, urls=None):
        return list(self.chromium.default_cookies)

    async def close(self):
        self.closed = True


class FakeChromium:
    def __init__(self):
        self.contexts = []
        self.last_user_data_dir = None
        self.last_kwargs = None
        # Cookie default: satu YouTube + satu GitHub (uji filter domain).
        self.default_cookies = [
            {"name": "SID", "value": "yt-secret-123",
             "domain": ".youtube.com", "path": "/"},
            {"name": "user_session", "value": "gh-secret-456",
             "domain": ".github.com", "path": "/"},
        ]

    async def launch_persistent_context(self, user_data_dir, **kwargs):
        self.last_user_data_dir = user_data_dir
        self.last_kwargs = kwargs
        ctx = FakeContext(self)
        self.contexts.append(ctx)
        return ctx


class FakePlaywright:
    def __init__(self):
        self.chromium = FakeChromium()

    async def stop(self):
        pass


@pytest.fixture()
def fake_browser(monkeypatch, tmp_path):
    """Driver palsu + direktori browser di tmp (profil/screenshot)."""
    monkeypatch.setenv("HAFIZTECH_BROWSER_DIR", str(tmp_path / "bdata"))
    fake = FakePlaywright()

    async def _start():
        return fake

    monkeypatch.setattr(browser_local, "_start_playwright", _start)
    browser_local._reset_for_tests()
    yield fake
    browser_local._reset_for_tests()


def _aid(client, headers):
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _room(client, owner, name="Browser Room"):
    r = client.post("/api/chatrooms", json={"name": name, "kind": "general"},
                    headers=owner)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_health_shape(client, owner):
    r = client.get("/api/browser/health", headers=owner)
    assert r.status_code == 200, r.text
    d = r.json()
    assert isinstance(d.get("available"), bool)
    if not d["available"]:
        assert d.get("reason")


def test_health_unavailable_when_no_chromium(client, owner, monkeypatch):
    monkeypatch.setattr(browser_local, "_find_chromium", lambda: None)
    r = client.get("/api/browser/health", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["available"] is False
    assert r.json().get("reason")


def test_open_returns_state_and_screenshot(client, owner, fake_browser):
    aid = _aid(client, owner)
    r = client.post("/api/browser/open", json={"url": "example.com"},
                    headers=owner)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["open"] is True
    assert d["url"] == "https://example.com"
    assert d["title"] == "Title of https://example.com"
    assert d["screenshot_url"] == "/api/browser/screenshot"
    assert d["shot_seq"] == 1
    assert d["viewport"] == {"width": 1280, "height": 800}
    # Profil persisten per akun (direktori berisi id akun).
    assert fake_browser.chromium.last_user_data_dir.endswith(str(aid))
    # Argumen keamanan: jalan sebagai root di container.
    assert "--no-sandbox" in fake_browser.chromium.last_kwargs["args"]
    r = client.get("/api/browser/screenshot", headers=owner)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/png"
    assert r.content == PNG_1X1
    r = client.get("/api/browser/state", headers=owner)
    assert r.json()["open"] is True
    assert r.json()["url"] == "https://example.com"


def test_open_rejects_bad_url(client, owner, fake_browser):
    for bad in ("ftp://example.com/x", "http://localhost:8000/",
                "http://127.0.0.1/secret", ""):
        r = client.post("/api/browser/open", json={"url": bad}, headers=owner)
        assert r.status_code == 400, (bad, r.text)


def test_act_click_coordinates_scaled(client, owner, fake_browser):
    client.post("/api/browser/open", json={"url": "https://example.com"},
                headers=owner)
    r = client.post("/api/browser/act",
                    json={"action": "click", "x": 0.5, "y": 0.25},
                    headers=owner)
    assert r.status_code == 200, r.text
    page = fake_browser.chromium.contexts[0].page
    assert page.mouse.clicks == [(640, 200)]  # 0.5*1280, 0.25*800
    r = client.post("/api/browser/act",
                    json={"action": "click", "selector": "#btn"},
                    headers=owner)
    assert r.status_code == 200, r.text
    assert page.clicked == ["#btn"]


def test_act_type_key_scroll_nav(client, owner, fake_browser):
    client.post("/api/browser/open", json={"url": "https://example.com"},
                headers=owner)
    page = fake_browser.chromium.contexts[0].page
    r = client.post("/api/browser/act",
                    json={"action": "type", "text": "domang"}, headers=owner)
    assert r.status_code == 200, r.text
    assert page.keyboard.typed == ["domang"]
    r = client.post("/api/browser/act",
                    json={"action": "key", "key": "Enter"}, headers=owner)
    assert r.status_code == 200, r.text
    assert page.keyboard.pressed == ["Enter"]
    r = client.post("/api/browser/act",
                    json={"action": "scroll", "delta": 300}, headers=owner)
    assert r.status_code == 200, r.text
    assert page.mouse.wheels == [(0, 300)]
    for action in ("back", "forward", "reload"):
        r = client.post("/api/browser/act", json={"action": action},
                        headers=owner)
        assert r.status_code == 200, (action, r.text)
    assert page.navigated[-3:] == ["back", "forward", "reload"]
    r = client.post("/api/browser/act", json={"action": "explode"},
                    headers=owner)
    assert r.status_code == 400


def test_act_requires_open_session(client, owner, fake_browser):
    r = client.post("/api/browser/act",
                    json={"action": "click", "x": 0.5, "y": 0.5},
                    headers=owner)
    assert r.status_code == 409


def test_close_and_state(client, owner, fake_browser):
    client.post("/api/browser/open", json={"url": "https://example.com"},
                headers=owner)
    r = client.post("/api/browser/close", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json() == {"closed": True}
    assert client.get("/api/browser/state", headers=owner).json()["open"] is False
    r = client.post("/api/browser/close", headers=owner)
    assert r.json() == {"closed": False}


def test_idle_timeout_closes_session(client, owner, fake_browser):
    aid = _aid(client, owner)
    client.post("/api/browser/open", json={"url": "https://example.com"},
                headers=owner)
    browser_local._sessions[aid].last_used = time.time() - 20 * 60
    r = client.get("/api/browser/state", headers=owner)
    assert r.json()["open"] is False
    assert fake_browser.chromium.contexts[0].closed is True


def test_account_isolation(client, owner, fake_browser):
    other = second_user(client, owner, "browser2@test.id")
    client.post("/api/browser/open", json={"url": "https://example.com"},
                headers=other)
    # Pemilik akun lain tidak melihat sesi / screenshot akun ini.
    assert client.get("/api/browser/state", headers=owner).json()["open"] is False
    r = client.get("/api/browser/screenshot", headers=owner)
    assert r.status_code == 404
    r = client.post("/api/browser/act",
                    json={"action": "click", "x": 0.5, "y": 0.5},
                    headers=owner)
    assert r.status_code == 409
    assert client.get("/api/browser/state", headers=other).json()["open"] is True


def test_chat_browser_command(client, owner, fake_browser):
    rid = _room(client, owner)
    r = client.post(f"/api/chatrooms/{rid}/messages",
                    json={"body": "browser: buka https://example.com"},
                    headers=owner)
    assert r.status_code == 200, r.text
    d = r.json()
    assert "Browser lokal membuka https://example.com" in d["reply"]
    assert "Title of https://example.com" in d["reply"]
    assert d.get("browser") is True
    atts = d.get("attachments") or []
    assert len(atts) == 1
    assert atts[0]["kind"] == "image"
    assert atts[0]["original_name"] == "browser-screenshot.png"
    # Lampiran tersimpan di pesan assistant — tampil inline di chat.
    msgs = client.get(f"/api/chatrooms/{rid}", headers=owner).json()["messages"]
    last = msgs[-1]
    assert last["role"] == "assistant"
    assert len(last["attachments"]) == 1


def test_chat_browser_command_without_buka(client, owner, fake_browser):
    rid = _room(client, owner, "Browser Room 2")
    r = client.post(f"/api/chatrooms/{rid}/messages",
                    json={"body": "browser: https://example.com"},
                    headers=owner)
    assert r.status_code == 200, r.text
    assert "Browser lokal membuka https://example.com" in r.json()["reply"]


def test_chat_browser_command_unavailable(client, owner, monkeypatch,
                                         tmp_path):
    monkeypatch.setenv("HAFIZTECH_BROWSER_DIR", str(tmp_path / "bdata"))

    async def _raise():
        raise browser_local.BrowserNotAvailable("Playwright belum terpasang")

    monkeypatch.setattr(browser_local, "_start_playwright", _raise)
    browser_local._reset_for_tests()
    rid = _room(client, owner, "Browser Room 3")
    r = client.post(f"/api/chatrooms/{rid}/messages",
                    json={"body": "browser: buka https://example.com"},
                    headers=owner)
    assert r.status_code == 200, r.text
    assert "belum tersedia" in r.json()["reply"]
    browser_local._reset_for_tests()


# ---------------------------------------------------------------- simpan sesi
import json as _json

import app.routers.browser as brow
from app.db import connect as _db_connect


@pytest.fixture()
def fake_verify(monkeypatch):
    """Probe verifikasi palsu — hasilnya bisa diubah per tes."""
    state = {"result": (True, "Cookie valid (palsu).", False)}

    def _verify(row):
        return state["result"]

    monkeypatch.setattr(brow, "_verify_connection", _verify)
    return state


def _cookie_conns(client, headers, platform=None):
    rows = client.get("/api/connections", headers=headers).json()["connections"]
    rows = [c for c in rows if c.get("auth_method") == "cookie"]
    if platform:
        rows = [c for c in rows if c["platform"] == platform]
    return rows


def _stored_cookie_text(platform):
    with _db_connect() as conn:
        row = conn.execute(
            "SELECT cookie FROM connections WHERE platform = ? "
            "AND auth_method = 'cookie' ORDER BY id DESC LIMIT 1",
            (platform,)).fetchone()
    return row["cookie"] if row else ""


def test_cookies_save_youtube_filters_domain(client, owner, fake_browser,
                                             fake_verify):
    client.post("/api/browser/open", json={"url": "https://youtube.com"},
                headers=owner)
    r = client.post("/api/browser/cookies/save", json={"platform": "youtube"},
                    headers=owner)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["platform"] == "youtube"
    assert d["verified"] is True
    assert d["status"] == "connected"
    assert d["cookies_count"] == 1  # hanya cookie YouTube, bukan GitHub
    assert d["detail"] == "Cookie valid (palsu)."
    # Nilai cookie TIDAK PERNAH ada di respons.
    assert "yt-secret-123" not in _json.dumps(d)
    assert "gh-secret-456" not in _json.dumps(d)
    # Yang tersimpan di DB: cookie YouTube saja.
    stored = _stored_cookie_text("youtube")
    assert "SID=yt-secret-123" in stored
    assert "user_session" not in stored
    rows = _cookie_conns(client, owner, "youtube")
    assert len(rows) >= 1
    assert rows[-1]["status"] == "connected"


def test_cookies_save_no_matching_cookies(client, owner, fake_browser,
                                          fake_verify):
    fake_browser.chromium.default_cookies = [
        {"name": "user_session", "value": "gh-secret-456",
         "domain": ".github.com", "path": "/"}]
    client.post("/api/browser/open", json={"url": "https://youtube.com"},
                headers=owner)
    r = client.post("/api/browser/cookies/save", json={"platform": "youtube"},
                    headers=owner)
    assert r.status_code == 400, r.text
    assert "Tidak ada cookie" in r.json()["detail"]


def test_cookies_save_requires_open_browser(client, owner, fake_browser,
                                            fake_verify):
    r = client.post("/api/browser/cookies/save", json={"platform": "youtube"},
                    headers=owner)
    assert r.status_code == 409


def test_cookies_save_unknown_platform(client, owner, fake_browser,
                                       fake_verify):
    client.post("/api/browser/open", json={"url": "https://example.com"},
                headers=owner)
    r = client.post("/api/browser/cookies/save", json={"platform": "narnia"},
                    headers=owner)
    assert r.status_code == 400, r.text


def test_cookies_save_verify_failed_sets_error(client, owner, fake_browser,
                                               fake_verify):
    fake_verify["result"] = (False, "Cookie tidak valid.", True)
    client.post("/api/browser/open", json={"url": "https://github.com"},
                headers=owner)
    r = client.post("/api/browser/cookies/save", json={"platform": "github"},
                    headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["verified"] is False
    assert r.json()["status"] == "error"
    assert "Cookie tidak valid." in r.json()["detail"]


def test_cookies_save_unconfirmed_stays_unverified(client, owner,
                                                   fake_browser, fake_verify):
    # Probe tidak bisa memastikan (kasus gdrive/calendar/email/tiktok/
    # shopee) — status tetap 'unverified', bukan 'connected' palsu.
    fake_verify["result"] = (False, "Tidak bisa memastikan status login.", False)
    fake_browser.chromium.default_cookies = [
        {"name": "SID", "value": "gg-secret-789",
         "domain": ".google.com", "path": "/"}]
    client.post("/api/browser/open", json={"url": "https://drive.google.com"},
                headers=owner)
    r = client.post("/api/browser/cookies/save", json={"platform": "gdrive"},
                    headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["verified"] is False
    assert r.json()["status"] == "unverified"
    assert "Tidak bisa memastikan" in r.json()["detail"]


def test_cookies_save_isolation(client, owner, fake_browser, fake_verify):
    before = _cookie_conns(client, owner, "youtube")
    other = second_user(client, owner, "browser3@test.id")
    client.post("/api/browser/open", json={"url": "https://youtube.com"},
                headers=other)
    r = client.post("/api/browser/cookies/save", json={"platform": "youtube"},
                    headers=other)
    assert r.status_code == 200, r.text
    # Owner tidak bisa memakai sesi akun lain, dan koneksi cookie owner
    # tidak bertambah karena simpanan akun lain.
    r = client.post("/api/browser/cookies/save", json={"platform": "youtube"},
                    headers=owner)
    assert r.status_code == 409
    assert _cookie_conns(client, owner, "youtube") == before


def test_no_command_no_cookie_storage(client, owner, fake_browser):
    before = len(_cookie_conns(client, owner))
    client.post("/api/browser/open", json={"url": "https://youtube.com"},
                headers=owner)
    client.post("/api/browser/act",
                json={"action": "click", "x": 0.5, "y": 0.5}, headers=owner)
    assert len(_cookie_conns(client, owner)) == before


def test_chat_save_session_command(client, owner, fake_browser, fake_verify):
    rid = _room(client, owner, "Browser Room 4")
    client.post("/api/browser/open", json={"url": "https://youtube.com"},
                headers=owner)
    r = client.post(f"/api/chatrooms/{rid}/messages",
                    json={"body": "browser: simpan sesi youtube"},
                    headers=owner)
    assert r.status_code == 200, r.text
    reply = r.json()["reply"]
    assert "YouTube" in reply
    assert "connected" in reply
    assert "1 cookie" in reply
    assert "yt-secret-123" not in reply
    assert "gh-secret-456" not in reply
    assert _cookie_conns(client, owner, "youtube")


@pytest.mark.skipif(os.environ.get("HAFIZTECH_BROWSER_SMOKE") != "1",
                    reason="Smoke browser asli hanya bila HAFIZTECH_BROWSER_SMOKE=1")
def test_real_browser_smoke(tmp_path, monkeypatch):
    """SATU smoke test browser asli — butuh Chromium terpasang
    (playwright install chromium). Di lingkungan tes biasa di-skip."""
    from fastapi.testclient import TestClient

    from app.main import app
    from conftest import login

    monkeypatch.setenv("HAFIZTECH_BROWSER_DIR", str(tmp_path / "real"))
    browser_local._reset_for_tests()
    with TestClient(app, timeout=90) as c:
        headers = {"Authorization": f"Bearer {login(c, 'owner@test.id')}"}
        r = c.post("/api/browser/open", json={"url": "https://example.com"},
                   headers=headers)
        if r.status_code == 502:
            pytest.skip(f"Chromium tidak tersedia di lingkungan tes: {r.text[:120]}")
        assert r.status_code == 200, r.text
        assert r.json()["open"] is True
        assert r.json()["title"]
        r = c.get("/api/browser/screenshot", headers=headers)
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/png"
        c.post("/api/browser/close", headers=headers)
    browser_local._reset_for_tests()


def test_normalize_url_double_scheme_collapsed():
    """Regresi 3 Des 2026: kolom URL terisi 'https://https://tiktok.com'
    saat pengguna mengetik ulang di HP — normalisasi harus meruntuhkan
    skema ganda, bukan melempar ke Page.goto (ERR_NAME_NOT_RESOLVED)."""
    assert browser_local._normalize_url(
        "https://https://tiktok.com") == "https://tiktok.com"
    assert browser_local._normalize_url(
        "http://https://tiktok.com") == "http://tiktok.com"
    assert browser_local._normalize_url(
        "https://https://https://example.com") == "https://example.com"


def test_normalize_url_single_slash_and_plain_host():
    assert browser_local._normalize_url(
        "https:/tiktok.com") == "https://tiktok.com"
    assert browser_local._normalize_url("tiktok.com") == "https://tiktok.com"
    assert browser_local._normalize_url(
        "https://tiktok.com") == "https://tiktok.com"
    assert browser_local._normalize_url(
        "  https://example.com/path?q=1  ") == "https://example.com/path?q=1"


def test_normalize_url_still_rejects_bad_hosts():
    with pytest.raises(ValueError):
        browser_local._normalize_url("")
    with pytest.raises(ValueError):
        browser_local._normalize_url("https://localhost/admin")
    with pytest.raises(ValueError):
        browser_local._normalize_url("ftp://example.com/x")
