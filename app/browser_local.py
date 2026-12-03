"""Browser lokal HAFIZTECH (3 Des 2026).

Chromium (Playwright) yang jalan DI DALAM container HAFIZTECH sendiri —
bukan Firefox eksternal. Satu sesi per akun, profil PERSISTEN per akun
(login/cookie selamat dari redeploy karena profil tinggal di volume
/app/data), browser dibuka malas (lazy) saat pertama dipakai.

Aturan keselamatan:
- Browser TIDAK login, TIDAK submit pembayaran, TIDAK mengirim pesan
  sendiri — semua tindakan itu butuh perintah eksplisit owner di chat
  atau klik langsung di panel browser.
- Password/kode TIDAK PERNAH dikirim ke model; sesi browser hanya bisa
  diakses pemilik akunnya (profil akun lain tidak bisa dibuka).
- Host localhost / IP privat tidak boleh dibuka (SSRF guard, sama
  seperti browser/fetch).

Catatan arsitektur: endpoint memakai Async Playwright — Playwright sync
API tidak boleh jalan di thread event loop uvicorn, jadi semua fungsi di
sini async dan router memanggilnya langsung (tanpa to_thread).
"""
import asyncio
import glob
import ipaddress
import os
import re
import time
import urllib.parse

from .config import settings

VIEWPORT_WIDTH = 1280
VIEWPORT_HEIGHT = 800
IDLE_TIMEOUT_SECONDS = 15 * 60
NAVIGATION_TIMEOUT_MS = 30_000

BROWSER_ARGS = [
    "--no-sandbox",          # Chromium jalan sebagai root di container
    "--disable-dev-shm-usage",  # /dev/shm container kecil — pakai /tmp
    "--disable-gpu",
]


class BrowserNotAvailable(Exception):
    """Playwright/Chromium belum terpasang di container ini."""


class BrowserNotOpen(Exception):
    """Belum ada sesi browser aktif untuk akun ini."""


def browser_data_dir() -> str:
    """Lokasi data browser — dihitung tiap panggilan supaya tes bisa
    mengarahkan lewat env HAFIZTECH_BROWSER_DIR."""
    env = os.environ.get("HAFIZTECH_BROWSER_DIR", "").strip()
    if env:
        return env
    db_path = os.path.abspath(settings.db_path)
    return os.path.join(os.path.dirname(db_path), "browser_profiles")


def profile_dir(account_id: int) -> str:
    return os.path.join(browser_data_dir(), str(int(account_id)))


def screenshot_path(account_id: int) -> str:
    """Path tetap per akun — tidak ada input user di path (anti traversal)."""
    return os.path.join(browser_data_dir(), "shots", str(int(account_id)),
                        "latest.png")


def _find_chromium() -> str | None:
    """Cari binary Chromium hasil `playwright install chromium`."""
    base = os.environ.get(
        "PLAYWRIGHT_BROWSERS_PATH",
        os.path.expanduser("~/.cache/ms-playwright"))
    hits = sorted(glob.glob(os.path.join(
        base, "chromium-*/chrome-linux/chrome")))
    return hits[-1] if hits else None


def playwright_status() -> dict:
    """Cek ketersediaan tanpa meluncurkan browser (murah, untuk /health)."""
    try:
        import playwright  # noqa: F401
        from importlib.metadata import version as pkg_version
        pw_version = pkg_version("playwright")
    except Exception as e:
        return {"available": False,
                "reason": f"Playwright belum terpasang di container ({e})"}
    exe = _find_chromium()
    if not exe:
        return {"available": False, "playwright_version": pw_version,
                "reason": "Chromium belum terunduh — jalankan "
                          "'playwright install chromium' saat build image"}
    return {"available": True, "playwright_version": pw_version,
            "chromium_path": exe}


def _normalize_url(raw: str) -> str:
    url = (raw or "").strip()
    if not url:
        raise ValueError("URL kosong")
    # "https:/x" (satu slash, sering dari ketik/paste di HP) -> "https://x".
    # Harus sebelum cek "://" di bawah — kalau tidak, hasilnya malah
    # "https://https:/x".
    url = re.sub(r"(?i)^(https?:)/([^/])", r"\1//\2", url)
    if "://" not in url:
        url = "https://" + url
    # Skema ganda ("https://https://x", "http://https://x") — terjadi di
    # lapangan 3 Des 2026: kolom URL terisi dua skema saat pengguna
    # mengetik ulang di HP, lalu Page.goto gagal ERR_NAME_NOT_RESOLVED
    # (host yang di-resolve jadi "https"). Runtuhkan ke satu skema.
    while True:
        m = re.match(r"(?i)^(https?://)(https?://)(.*)$", url)
        if not m:
            break
        url = m.group(1) + m.group(3)
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL harus http(s) dengan host yang valid")
    host = parsed.hostname.lower()
    if host in ("localhost",):
        raise ValueError("Host localhost tidak diizinkan")
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        addr = None  # hostname biasa — biarkan browser me-resolve
    if addr is not None and (addr.is_private or addr.is_loopback
                             or addr.is_reserved or addr.is_link_local):
        raise ValueError("Host IP privat tidak diizinkan")
    return url


class _Session:
    def __init__(self, context, page, account_id: int):
        self.context = context
        self.page = page
        self.account_id = int(account_id)
        self.last_used = time.time()
        self.shot_seq = 0

    def touch(self):
        self.last_used = time.time()

    @property
    def idle_seconds(self) -> float:
        return time.time() - self.last_used


_sessions: dict[int, _Session] = {}
_locks: dict[int, asyncio.Lock] = {}
_pw = None


def _lock_for(account_id: int) -> asyncio.Lock:
    lock = _locks.get(int(account_id))
    if lock is None:
        lock = asyncio.Lock()
        _locks[int(account_id)] = lock
    return lock


async def _start_playwright():
    """Mulai (dan cache) instance async_playwright. Bisa di-monkeypatch
    di tes dengan driver palsu."""
    global _pw
    if _pw is not None:
        return _pw
    try:
        from playwright.async_api import async_playwright
    except ImportError as e:
        raise BrowserNotAvailable(
            f"Playwright belum terpasang di container ({e})")
    _pw = await async_playwright().start()
    return _pw


def _reset_for_tests():
    """Hanya untuk tes: buang sesi + instance playwright yang di-cache."""
    global _pw
    _sessions.clear()
    _locks.clear()
    _pw = None


async def _launch(account_id: int) -> _Session:
    pw = await _start_playwright()
    prof = profile_dir(account_id)
    os.makedirs(prof, exist_ok=True)
    try:
        context = await pw.chromium.launch_persistent_context(
            prof, headless=True,
            viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT},
            args=BROWSER_ARGS)
    except Exception:
        # Profil dari container sebelumnya yang mati mendadak bisa
        # meninggalkan lock (SingletonLock) — buang lock-nya, coba sekali lagi.
        for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            try:
                os.remove(os.path.join(prof, name))
            except OSError:
                pass
        context = await pw.chromium.launch_persistent_context(
            prof, headless=True,
            viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT},
            args=BROWSER_ARGS)
    pages = context.pages
    page = pages[0] if pages else await context.new_page()
    session = _Session(context, page, account_id)
    _sessions[int(account_id)] = session
    return session


async def _close_session(session: _Session):
    _sessions.pop(session.account_id, None)
    try:
        await session.context.close()
    except Exception:
        pass


async def _get_session(account_id: int, create: bool = False) -> _Session | None:
    session = _sessions.get(int(account_id))
    if session is not None:
        if session.idle_seconds > IDLE_TIMEOUT_SECONDS:
            await _close_session(session)
            session = None
        else:
            session.touch()
            return session
    if not create:
        return None
    return await _launch(account_id)


async def _take_shot(session: _Session) -> None:
    path = screenshot_path(session.account_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    await session.page.screenshot(path=path)
    session.shot_seq += 1


async def _state_of(session: _Session) -> dict:
    return {
        "open": True,
        "url": session.page.url,
        "title": await session.page.title(),
        "screenshot_url": "/api/browser/screenshot",
        "shot_seq": session.shot_seq,
        "viewport": {"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT},
    }


async def get_state(account_id: int) -> dict:
    """State sesi + tutup otomatis bila idle > 15 menit."""
    async with _lock_for(account_id):
        session = await _get_session(account_id)
        if session is None:
            return {"open": False, "url": None, "title": None,
                    "screenshot_url": None, "shot_seq": 0}
        return await _state_of(session)


async def open_url(account_id: int, raw_url: str) -> dict:
    """Navigasi (buka malas bila belum ada sesi) + screenshot."""
    url = _normalize_url(raw_url)
    async with _lock_for(account_id):
        session = await _get_session(account_id, create=True)
        if session is None:
            raise BrowserNotAvailable(
                "Playwright/Chromium belum tersedia di container ini")
        try:
            await session.page.goto(url, wait_until="domcontentloaded",
                                    timeout=NAVIGATION_TIMEOUT_MS)
        except Exception as e:
            raise RuntimeError(f"Gagal membuka {url}: {str(e)[:150]}")
        await _take_shot(session)
        return await _state_of(session)


async def act(account_id: int, action: str, selector: str | None = None,
              text: str | None = None, x: float | None = None,
              y: float | None = None, key: str | None = None,
              delta: int | None = None) -> dict:
    """Satu aksi di halaman aktif + screenshot sesudahnya.

    click: pakai selector, atau koordinat relatif (x, y 0..1 dari ukuran
    screenshot tampil — dikali viewport 1280x800).
    type: ketik text (ke selector bila ada, kalau tidak ke elemen fokus).
    key: tekan tombol keyboard (mis. Enter, Tab, Escape).
    scroll: gulir vertikal sejauh delta piksel (default 600).
    back / forward / reload: navigasi history.
    """
    async with _lock_for(account_id):
        session = await _get_session(account_id)
        if session is None:
            raise BrowserNotOpen(
                "Browser belum dibuka — buka dulu lewat Go / perintah 'browser:'")
        page = session.page
        if action == "click":
            if selector:
                await page.click(selector, timeout=5000)
            elif x is not None and y is not None:
                await page.mouse.click(int(float(x) * VIEWPORT_WIDTH),
                                       int(float(y) * VIEWPORT_HEIGHT))
            else:
                raise ValueError("click butuh selector atau koordinat x/y")
        elif action == "type":
            if not text:
                raise ValueError("type butuh teks")
            if selector:
                await page.fill(selector, text, timeout=5000)
            else:
                await page.keyboard.type(text)
        elif action == "key":
            if not key:
                raise ValueError("key butuh nama tombol (mis. Enter)")
            await page.keyboard.press(key)
        elif action == "scroll":
            await page.mouse.wheel(0, int(delta or 600))
        elif action == "back":
            await page.go_back()
        elif action == "forward":
            await page.go_forward()
        elif action == "reload":
            await page.reload()
        else:
            raise ValueError(f"Aksi tidak dikenal: {action}")
        await _take_shot(session)
        return await _state_of(session)


async def close_session(account_id: int) -> dict:
    """Tutup sesi browser akun ini (profil tetap tersimpan di disk)."""
    async with _lock_for(account_id):
        session = _sessions.get(int(account_id))
        if session is None:
            return {"closed": False}
        await _close_session(session)
        return {"closed": True}


def _domain_matches(cookie_domain: str, wanted: tuple[str, ...]) -> bool:
    d = (cookie_domain or "").lower().lstrip(".")
    return any(d == w or d.endswith("." + w) for w in wanted)


async def get_cookies(account_id: int,
                      domains: list[str] | None = None) -> list[dict]:
    """Cookie dari context browser akun ini, opsional difilter domain.
    Dipakai untuk menyimpan sesi ke Connection — HANYA cookie domain yang
    diminta yang dikembalikan; cookie domain lain tidak pernah keluar
    dari fungsi ini. Nilai cookie adalah rahasia: pemanggil TIDAK BOLEH
    menampilkannya ke chat/log/respons (hanya jumlah + status)."""
    async with _lock_for(account_id):
        session = await _get_session(account_id)
        if session is None:
            raise BrowserNotOpen(
                "Browser belum dibuka — buka dulu lewat Go / perintah 'browser:'")
        cookies = await session.context.cookies()
        if domains:
            wanted = tuple(d.lower() for d in domains)
            cookies = [c for c in cookies
                       if _domain_matches(c.get("domain", ""), wanted)]
        return cookies
