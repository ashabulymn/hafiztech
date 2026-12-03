"""Browser lokal (3 Des 2026): Chromium (Playwright) di dalam container
HAFIZTECH — panel browser di chatroom yang TERHUBUNG ke sistem.

Semua endpoint hanya untuk akun sendiri: profil, sesi, dan screenshot
diambil dari account_id pemanggil — akun lain tidak bisa mengaksesnya.
Screenshot dilayani sebagai file (bukan base64 di JSON), path tetap per
akun (anti traversal, pola media_store).

Simpan sesi (3 Des 2026): cookie sesi browser lokal bisa dipasang ke
Connection — HANYA atas perintah eksplisit user (tombol / perintah chat),
HANYA cookie domain platform yang dipilih, dan nilai cookie TIDAK PERNAH
masuk ke respons/log/chat (hanya platform + status + jumlah cookie).
"""
import asyncio
import os

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..auth import CurrentAccount
from ..browser_local import (
    BrowserNotAvailable,
    BrowserNotOpen,
    act,
    close_session,
    get_cookies,
    get_state,
    open_url,
    playwright_status,
    screenshot_path,
)
from ..db import PLATFORMS, connect, now_iso, row_to_dict
from ..routers.resources import (
    PLATFORM_METHODS,
    _conn_view,
    _verify_connection,
)

router = APIRouter(prefix="/api/browser", tags=["browser"])

# Domain cookie per platform — HANYA cookie domain ini yang diambil dari
# browser lokal (cookie platform lain tidak pernah ikut tersimpan).
PLATFORM_COOKIE_DOMAINS = {
    "youtube": ("youtube.com",),
    "gdrive": ("google.com",),
    "calendar": ("google.com",),
    "email": ("google.com",),
    "github": ("github.com",),
    "fb": ("facebook.com",),
    "ig": ("instagram.com",),
    "x": ("x.com", "twitter.com"),
    "pinterest": ("pinterest.com",),
    "thread": ("threads.net",),
    "tiktok": ("tiktok.com",),
    "shopee": ("shopee.co.id",),
}


class OpenIn(BaseModel):
    url: str


class ActIn(BaseModel):
    action: str
    selector: str | None = None
    text: str | None = None
    x: float | None = None
    y: float | None = None
    key: str | None = None
    delta: int | None = None


@router.get("/health")
async def browser_health(account: dict = CurrentAccount):
    """Playwright terpasang? Chromium terunduh? (tanpa meluncurkan browser)."""
    return playwright_status()


@router.post("/open")
async def browser_open(body: OpenIn, account: dict = CurrentAccount):
    try:
        return await open_url(account["id"], body.url)
    except BrowserNotAvailable as e:
        raise HTTPException(status_code=502, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        # Jangan biarkan error tak terduga jadi 500 kosong — sampaikan
        # pesannya supaya pengguna tahu apa yang gagal.
        raise HTTPException(status_code=502, detail=f"Browser error: {str(e)[:150]}")


@router.post("/act")
async def browser_act(body: ActIn, account: dict = CurrentAccount):
    try:
        return await act(account["id"], body.action, selector=body.selector,
                         text=body.text, x=body.x, y=body.y, key=body.key,
                         delta=body.delta)
    except BrowserNotOpen as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Browser error: {str(e)[:150]}")


@router.get("/state")
async def browser_state(account: dict = CurrentAccount):
    return await get_state(account["id"])


@router.get("/screenshot")
async def browser_screenshot(account: dict = CurrentAccount):
    path = screenshot_path(account["id"])
    if not os.path.isfile(path):
        raise HTTPException(
            status_code=404, detail="Belum ada screenshot — buka browser dulu")
    return FileResponse(path, media_type="image/png")


@router.post("/close")
async def browser_close(account: dict = CurrentAccount):
    return await close_session(account["id"])


class SaveCookiesIn(BaseModel):
    platform: str


async def save_session_cookies(account_id: int, platform: str) -> dict:
    """Ambil cookie sesi browser lokal untuk SATU platform, pasang ke
    Connection (perbarui baris cookie terakhir platform itu, atau buat
    baris baru bila belum ada), lalu jalankan probe verifikasi cookie
    yang sudah ada. Hanya jalan atas perintah eksplisit user.

    Nilai cookie TIDAK PERNAH masuk ke hasil — hanya platform, status
    verifikasi, dan jumlah cookie. Koneksi yang dibuat berstatus
    'unverified' dulu; 'connected' hanya bila probe berhasil (sama
    seperti verify_connection). Bila probe tidak bisa memastikan
    (gdrive/calendar/email/tiktok/shopee), status tetap 'unverified'
    dengan detail jujur — bukan 'connected' palsu."""
    label = dict(PLATFORMS).get(platform)
    if not label:
        raise ValueError(f"Platform tidak dikenal: {platform}")
    if "cookie" not in PLATFORM_METHODS.get(platform, []):
        raise ValueError(f"Platform {label} tidak mendukung metode cookie")
    cookies = await get_cookies(account_id,
                                list(PLATFORM_COOKIE_DOMAINS.get(platform, ())))
    if not cookies:
        raise ValueError(
            f"Tidak ada cookie {label} di browser lokal — login dulu ke "
            f"{label} di panel Browser Lokal, lalu simpan lagi")
    cookie_header = "; ".join(
        f"{c['name']}={c['value']}" for c in cookies)
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM connections WHERE account_id = ? AND platform = ? "
            "AND auth_method = 'cookie' ORDER BY id DESC LIMIT 1",
            (account_id, platform)).fetchone())
        if row:
            conn.execute(
                "UPDATE connections SET cookie = ?, status = 'unverified' "
                "WHERE id = ?",
                (cookie_header, row["id"]))
        else:
            cur = conn.execute(
                "INSERT INTO connections (account_id, platform, account_name, "
                "cookie, auth_method, status, expires_at, created_at) "
                "VALUES (?, ?, ?, ?, 'cookie', 'unverified', NULL, ?)",
                (account_id, platform, f"{label} (browser lokal)",
                 cookie_header, now_iso()))
            row = {"id": cur.lastrowid}
        row = row_to_dict(conn.execute(
            "SELECT * FROM connections WHERE id = ?", (row["id"],)).fetchone())
    # Probe verifikasi (I/O jaringan sinkron -> thread; TIDAK PERNAH
    # menandai 'connected' tanpa bukti).
    ok, detail, auth_failed = await asyncio.to_thread(_verify_connection, row)
    with connect() as conn:
        if ok:
            conn.execute("UPDATE connections SET status = 'connected' WHERE id = ?",
                         (row["id"],))
            row["status"] = "connected"
        elif auth_failed:
            conn.execute("UPDATE connections SET status = 'error' WHERE id = ?",
                         (row["id"],))
            row["status"] = "error"
    return {"platform": platform, "label": label,
            "connection_id": row["id"],
            "cookies_count": len(cookies), "verified": ok,
            "status": row["status"], "detail": detail,
            "connection": _conn_view(row)}


@router.post("/cookies/save")
async def browser_cookies_save(body: SaveCookiesIn,
                               account: dict = CurrentAccount):
    """Simpan sesi browser lokal ke Connection (perintah eksplisit user)."""
    try:
        return await save_session_cookies(account["id"], body.platform)
    except BrowserNotOpen as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Browser error: {str(e)[:150]}")
