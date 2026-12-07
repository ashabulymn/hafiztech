"""Connections, Providers (+Router), Bibles, Templates, Skills & Tools."""
import json
import re
import secrets
import subprocess
import sys
import urllib.parse
from datetime import datetime, timedelta

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from ..auth import CurrentAccount, mask_secret
from ..config import settings
from ..db import PLATFORMS, PROVIDER_TYPES, connect, now_iso, row_to_dict, utcnow
from ..services import build_prompt, learn_rule, qc_check, router_pick

router = APIRouter(prefix="/api", tags=["resources"])

PLATFORM_URLS = {
    "fb": "https://www.facebook.com", "ig": "https://www.instagram.com",
    "x": "https://x.com", "pinterest": "https://www.pinterest.com",
    "thread": "https://www.threads.net", "youtube": "https://studio.youtube.com",
    "shopee": "https://shopee.co.id", "tiktok": "https://www.tiktok.com",
    "github": "https://github.com", "email": "https://mail.google.com",
    "gdrive": "https://drive.google.com", "calendar": "https://calendar.google.com",
}

# Metode koneksi yang BENAR-BENAR terverifikasi per platform (3 Des 2026)
# — SATU-SATUNYA sumber kebenaran untuk UI modal +Add New Connection dan
# untuk penolakan POST /api/connections. Setiap metode di sini WAJIB punya
# cabang nyata di _verify_connection (bukan stub): kredensial valid ->
# 'connected', tidak valid -> 'error'/tetap 'unverified' + pesan jujur.
# Metode 'browser' tidak lagi ditawarkan di UI mana pun. OAuth hanya
# untuk platform Google (client Google yang sama) + GitHub (client GitHub
# sendiri). API Shopee TIDAK ditawarkan: Shopee Open API butuh
# partner_id + partner_key + shop_id + access_token + signature HMAC —
# satu field kunci tidak mungkin lolos verifikasi, jadi menawarkannya
# berarti berbohong; cookie Shopee pun tidak punya penanda login yang
# andal di HTML-nya (lihat _verify_connection).
PLATFORM_METHODS = {
    "youtube": ["cookie", "oauth", "api"],
    "gdrive": ["cookie", "oauth", "api"],
    "calendar": ["cookie", "oauth", "api"],
    "email": ["cookie", "oauth", "api"],  # 'api' di sini = App Password SMTP Gmail
    "github": ["cookie", "oauth", "api"],
    "fb": ["cookie", "api"],
    "ig": ["cookie", "api"],
    "x": ["cookie", "api"],
    "pinterest": ["cookie", "api"],
    "thread": ["cookie", "api"],
    "tiktok": ["cookie", "api"],
    "shopee": ["cookie"],
}


def _days_left(expires_at):
    if not expires_at:
        return None
    try:
        d = datetime.fromisoformat(expires_at)
        return (d.date() - utcnow().date()).days
    except Exception:
        return None


def _conn_view(row: dict) -> dict:
    row = dict(row)
    row["api_key_masked"] = mask_secret(row.pop("api_key", None))
    row["cookie_masked"] = mask_secret(row.pop("cookie", None))
    # Token OAuth tidak pernah dikirim ke frontend.
    row.pop("access_token", None)
    row.pop("refresh_token", None)
    row["days_left"] = _days_left(row.get("expires_at"))
    # Health jujur (2 Des 2026): 'ok' hanya untuk status 'connected' yang
    # terverifikasi; 'unverified' bukan rusak — hanya belum terbukti bisa dipakai.
    status = row.get("status")
    if status == "connected":
        dl = row["days_left"]
        row["health"] = ("expiring" if dl is not None and 0 <= dl <= 3
                         else ("expired" if dl is not None and dl < 0 else "ok"))
    elif status == "unverified":
        row["health"] = "unverified"
    elif status in ("error", "expired"):
        row["health"] = "expired"
    else:
        row["health"] = "unknown"
    return row


# ---------------------------------------------------------------- connections
@router.get("/connections/platforms")
def list_platforms(account: dict = CurrentAccount):
    # Hitung HANYA yang statusnya 'connected' terverifikasi (2 Des 2026:
    # angka palsu dari koneksi yang belum terverifikasi dihapus).
    with connect() as conn:
        counts = {r["platform"]: r["n"] for r in conn.execute(
            "SELECT platform, COUNT(*) n FROM connections WHERE account_id = ? AND status = 'connected' GROUP BY platform",
            (account["id"],)).fetchall()}
    return {"platforms": [
        {"key": key, "label": label, "connected": counts.get(key, 0),
         "open_url": PLATFORM_URLS.get(key, ""),
         "methods": PLATFORM_METHODS.get(key, [])}
        for key, label in PLATFORMS]}


@router.get("/connections")
def list_connections(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM connections WHERE account_id = ? ORDER BY platform, id",
            (account["id"],)).fetchall()]
    return {"connections": [_conn_view(r) for r in rows]}


class ConnectionIn(BaseModel):
    platform: str
    account_name: str
    api_key: str | None = None
    cookie: str | None = None
    auth_method: str = "api"


@router.post("/connections")
def add_connection(body: ConnectionIn, account: dict = CurrentAccount):
    """Add account: (1) login in internal browser, (2) write + submit API
    (fields: account name + API), atau (3) tempel Cookie sesi browser.
    Status awal SELALU 'unverified' — 'connected' hanya diberikan setelah
    verifikasi nyata (2 Des 2026: status palsu dihapus). Tidak ada lagi
    tanggal kedaluwarsa 90 hari karangan."""
    if body.platform not in [p[0] for p in PLATFORMS]:
        raise HTTPException(status_code=400, detail="Platform tidak dikenal")
    # Backend menegakkan kejujuran walau UI dilewati: hanya metode yang
    # ada di PLATFORM_METHODS yang boleh dibuat untuk platform itu.
    allowed = PLATFORM_METHODS.get(body.platform, [])
    if body.auth_method not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"Metode {body.auth_method} belum tersedia untuk platform {body.platform}")
    if body.auth_method == "api" and not body.api_key:
        raise HTTPException(status_code=400, detail="API key wajib diisi untuk cara submit API")
    if body.auth_method == "cookie" and not body.cookie:
        raise HTTPException(status_code=400, detail="Cookie wajib ditempel untuk cara Cookie")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO connections (account_id, platform, account_name, api_key, cookie, auth_method, status, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'unverified', NULL, ?)",
            (account["id"], body.platform, body.account_name, body.api_key,
             body.cookie, body.auth_method, now_iso()),
        )
        row = row_to_dict(conn.execute(
            "SELECT * FROM connections WHERE id = ?", (cur.lastrowid,)).fetchone())
    return _conn_view(row)


YOUTUBE_PROBE_VIDEO_ID = "dQw4w9WgXcQ"  # video publik — hanya untuk cek validitas API key


GOOGLE_API_BASES = {
    "gdrive": "https://www.googleapis.com/drive/v3",
    "calendar": "https://www.googleapis.com/calendar/v3",
    "email": "https://gmail.googleapis.com/gmail/v1",
}
GOOGLE_LABELS = {"youtube": "YouTube", "gdrive": "Drive",
                 "calendar": "Kalender", "email": "Gmail"}
GOOGLE_PROFILE_PATHS = {"gdrive": "/about", "calendar": "/users/me/calendarList",
                        "email": "/users/me/profile"}
GOOGLE_PROFILE_PARAMS = {"gdrive": {"fields": "user"}, "calendar": {}, "email": {}}
GOOGLE_KEY_PROBE_PATHS = {"gdrive": "/files", "calendar": "/users/me/calendarList"}
GOOGLE_KEY_PROBE_PARAMS = {"gdrive": {"pageSize": 1}, "calendar": {}}
GOOGLE_COOKIE_URLS = {"gdrive": "https://drive.google.com/",
                      "calendar": "https://calendar.google.com/",
                      "email": "https://mail.google.com/"}

SOCIAL_LABELS = {"fb": "Facebook", "ig": "Instagram", "x": "X",
                 "pinterest": "Pinterest", "thread": "Threads",
                 "tiktok": "TikTok", "shopee": "Shopee"}
SOCIAL_API = {
    # (url, params, jalur nama di JSON respons)
    "fb": ("https://graph.facebook.com/me", {"fields": "id,name"}, ("name",)),
    "ig": ("https://graph.instagram.com/me", {"fields": "id,username"}, ("username",)),
    "x": ("https://api.twitter.com/2/users/me", {}, ("data", "username")),
    "pinterest": ("https://api.pinterest.com/v5/user_account", {}, ("username",)),
    "thread": ("https://graph.threads.net/v1.0/me", {"fields": "id,username"}, ("username",)),
    "tiktok": ("https://open.tiktokapis.com/v2/user/info/",
               {"fields": "open_id,display_name"}, ("data", "user", "display_name")),
}
SOCIAL_COOKIE_URLS = {
    "fb": "https://www.facebook.com/", "ig": "https://www.instagram.com/",
    "x": "https://x.com/", "pinterest": "https://www.pinterest.com/",
    "thread": "https://www.threads.net/", "shopee": "https://shopee.co.id/",
    "tiktok": "https://www.tiktok.com/",
}
_COOKIE_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def _google_profile_name(platform: str, data: dict) -> str:
    """Nama akun dari respons profil Google per platform."""
    if platform == "gdrive":
        user = data.get("user") or {}
        return user.get("displayName") or user.get("emailAddress") or ""
    if platform == "calendar":
        items = data.get("items") or []
        primary = next((i for i in items if i.get("primary")),
                       items[0] if items else None)
        return (primary or {}).get("summary") or (primary or {}).get("id") \
            or f"{len(items)} kalender"
    if platform == "email":
        return data.get("emailAddress") or ""
    return ""


def _verify_smtp_gmail(row: dict):
    """Probe 'api' untuk email: login SMTP Gmail dengan app password.
    Password TIDAK PERNAH masuk ke pesan/log."""
    import smtplib
    addr = (row.get("account_name") or "").strip()
    if not addr.lower().endswith("@gmail.com"):
        return False, "SMTP hanya mendukung Gmail untuk saat ini.", False
    try:
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=20) as server:
            server.starttls()
            server.login(addr, row["api_key"])
        return True, "Login SMTP Gmail berhasil.", False
    except smtplib.SMTPAuthenticationError:
        return False, "Gmail menolak app password (periksa kembali).", True
    except Exception as e:
        return False, f"Gagal menghubungi SMTP Gmail: {e}", False


def _verify_google_cookie(platform: str, cookie: str):
    """Probe cookie layanan Google. Pengguna logout DIARAHKAN ke
    accounts.google.com (diverifikasi 3 Des 2026 dari curl) — itu penanda
    logout yang andal. Tidak ada penanda login positif yang bisa dipin
    dari HTML, jadi cookie yang tidak mengarah ke halaman login dilaporkan
    JUJUR sebagai tidak bisa dipastikan, bukan ditebak valid."""
    resp = httpx.get(GOOGLE_COOKIE_URLS[platform],
                     headers={"Cookie": cookie, "User-Agent": _COOKIE_UA},
                     timeout=20, follow_redirects=True)
    if "accounts.google.com" in str(getattr(resp, "url", "")):
        return False, "Cookie tidak valid / sudah logout — tempel cookie baru.", True
    return False, (f"Tidak bisa memastikan status login dari jawaban "
                    f"{GOOGLE_LABELS[platform]}."), False


def _verify_github_cookie(cookie: str):
    """Probe cookie GitHub. Halaman utama memuat
    <meta name="user-login" content="..."> — content KOSONG = logout
    (diverifikasi 3 Des 2026 dari HTML logged-out), berisi nama = login."""
    resp = httpx.get("https://github.com/",
                     headers={"Cookie": cookie, "User-Agent": _COOKIE_UA},
                     timeout=20, follow_redirects=True)
    html = resp.text or ""
    m = re.search(r'name="user-login" content="([^"]*)"', html)
    if m:
        if m.group(1):
            return True, f"Cookie GitHub valid — login terdeteksi (akun {m.group(1)}).", False
        return False, "Cookie tidak valid / sudah logout — tempel cookie baru.", True
    return False, "Tidak bisa memastikan status login dari jawaban GitHub.", False


def _verify_social_api(platform: str, api_key: str):
    """Probe 'api' platform sosial: GET endpoint /me user platform itu
    dengan token. Token ditolak (400/401/403) -> auth_failed."""
    url, params, name_path = SOCIAL_API[platform]
    resp = httpx.get(url, params=params,
                     headers={"Authorization": f"Bearer {api_key}"}, timeout=20)
    if resp.status_code in (400, 401, 403):
        extra = ""
        if platform == "x" and resp.status_code == 403:
            extra = " — token aplikasi tidak cukup, butuh token pengguna OAuth 2.0."
        return False, (f"{SOCIAL_LABELS[platform]} menolak token "
                       f"(HTTP {resp.status_code}).{extra}"), True
    resp.raise_for_status()
    data = resp.json()
    if platform == "tiktok":
        err = data.get("error") or {}
        if err:
            return False, (f"TikTok menolak token "
                           f"({err.get('message') or err.get('code') or 'token tidak valid'})."), True
    name = data
    for key in name_path:
        name = (name or {}).get(key) if isinstance(name, dict) else None
    return True, f"Token {SOCIAL_LABELS[platform]} valid (akun {name or ''}).", False


def _verify_social_cookie(platform: str, cookie: str):
    """Probe cookie platform sosial — verified HANYA bila ada penanda login
    NYATA dari struktur halaman itu (diriset 3 Des 2026 dari HTML
    logged-out masing-masing):
    - fb/ig/thread (infra Meta): CurrentUserInitialData USER_ID "0" =
      logout; USER_ID angka lain = login.
    - x: link onboarding login = logout; pbs.twimg.com/profile_images
      (avatar pengguna) = login.
    - pinterest: "is_authenticated":true/false di data awal halaman.
    - shopee/tiktok: TIDAK ADA penanda andal (Shopee tidak punya flag
      isLogin; TikTok hanya config A/B tanpa flag viewer) — probe tetap
      memanggil halaman nyata, tapi hasilnya SELALU "tidak bisa
      memastikan", bukan tebak-tebakan."""
    label = SOCIAL_LABELS[platform]
    if platform in ("shopee", "tiktok"):
        httpx.get(SOCIAL_COOKIE_URLS[platform],
                  headers={"Cookie": cookie, "User-Agent": _COOKIE_UA},
                  timeout=20, follow_redirects=True)
        return False, f"Tidak bisa memastikan status login dari jawaban {label}.", False
    resp = httpx.get(SOCIAL_COOKIE_URLS[platform],
                     headers={"Cookie": cookie, "User-Agent": _COOKIE_UA},
                     timeout=20, follow_redirects=True)
    html = resp.text or ""
    if platform in ("fb", "ig", "thread"):
        if '"USER_ID":"0"' in html:
            return False, "Cookie tidak valid / sudah logout — tempel cookie baru.", True
        if re.search(r'"USER_ID":"[1-9][0-9]*"', html):
            return True, f"Cookie {label} valid — login terdeteksi.", False
        return False, f"Tidak bisa memastikan status login dari jawaban {label}.", False
    if platform == "x":
        if "/i/jf/onboarding/web?mode=login" in html:
            return False, "Cookie tidak valid / sudah logout — tempel cookie baru.", True
        if "pbs.twimg.com/profile_images" in html:
            return True, f"Cookie {label} valid — login terdeteksi.", False
        return False, f"Tidak bisa memastikan status login dari jawaban {label}.", False
    if platform == "pinterest":
        if '"is_authenticated":true' in html:
            return True, f"Cookie {label} valid — login terdeteksi.", False
        if '"is_authenticated":false' in html:
            return False, "Cookie tidak valid / sudah logout — tempel cookie baru.", True
        return False, f"Tidak bisa memastikan status login dari jawaban {label}.", False
    return False, f"Tidak bisa memastikan status login dari jawaban {label}.", False


def _verify_connection(row: dict):
    """Uji nyata apakah koneksi bisa dipakai.
    Kembalikan (ok, detail, auth_failed). Platform tanpa probe otomatis
    -> (False, penjelasan jujur, False) dan status TIDAK diubah."""
    platform, method = row.get("platform"), row.get("auth_method")
    try:
        if platform == "youtube" and method == "oauth":
            data = _youtube_get(row, "/channels", {"part": "snippet", "mine": "true"})
            items = data.get("items") or []
            if items:
                title = (items[0].get("snippet") or {}).get("title") or ""
                return True, f"Channel {title} terjangkau.", False
            return False, "Channel tidak ditemukan.", True
        if platform == "youtube" and method == "api" and row.get("api_key"):
            resp = httpx.get(YOUTUBE_API_BASE + "/videos",
                             params={"part": "id", "id": YOUTUBE_PROBE_VIDEO_ID,
                                     "key": row["api_key"]},
                             timeout=20)
            if resp.status_code in (400, 401, 403):
                return False, f"YouTube API menolak key (HTTP {resp.status_code}).", True
            resp.raise_for_status()
            return True, "API key YouTube valid.", False
        if platform == "github" and method == "api" and row.get("api_key"):
            resp = httpx.get("https://api.github.com/user",
                             headers={"Authorization": f"Bearer {row['api_key']}",
                                      "Accept": "application/vnd.github+json"},
                             timeout=20)
            if resp.status_code in (401, 403):
                return False, f"GitHub menolak token (HTTP {resp.status_code}).", True
            resp.raise_for_status()
            login = resp.json().get("login") or ""
            return True, f"Token GitHub valid (akun {login}).", False
        if platform == "youtube" and method == "cookie" and row.get("cookie"):
            # Probe login: halaman utama YouTube menandai isLoggedIn true
            # hanya bila cookie sesi masih berlaku.
            resp = httpx.get("https://www.youtube.com/",
                             headers={"Cookie": row["cookie"],
                                      "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"},
                             timeout=20, follow_redirects=True)
            html = resp.text or ""
            if '"isLoggedIn":true' in html:
                return True, "Cookie YouTube valid — login terdeteksi.", False
            if '"isLoggedIn":false' in html:
                return False, "Cookie tidak valid / sudah logout — tempel cookie baru.", True
            if "consent.youtube.com" in str(getattr(resp, "url", "")):
                return False, "YouTube meminta halaman persetujuan — coba lagi nanti.", False
            return False, "Tidak bisa memastikan status login dari jawaban YouTube.", False
        # Google OAuth (gdrive/calendar/email): probe profil dengan Bearer
        # access token — pola yang sama seperti _youtube_get (refresh
        # otomatis bila token tinggal <5 menit).
        if platform in ("gdrive", "calendar", "email") and method == "oauth":
            data = _google_api_get(row, GOOGLE_API_BASES[platform],
                                   GOOGLE_PROFILE_PATHS[platform],
                                   GOOGLE_PROFILE_PARAMS[platform])
            name = _google_profile_name(platform, data)
            return True, f"{GOOGLE_LABELS[platform]} terjangkau ({name}).", False
        # GitHub OAuth: probe /user dengan access token (sama seperti api).
        if platform == "github" and method == "oauth" and row.get("access_token"):
            resp = httpx.get("https://api.github.com/user",
                             headers={"Authorization": f"Bearer {row['access_token']}",
                                      "Accept": "application/vnd.github+json"},
                             timeout=20)
            if resp.status_code in (401, 403):
                return False, f"GitHub menolak token (HTTP {resp.status_code}).", True
            resp.raise_for_status()
            login = resp.json().get("login") or ""
            return True, f"Token GitHub (OAuth) valid (akun {login}).", False
        # Google API key (gdrive/calendar): probe dengan ?key= — key hanya
        # melihat data publik, dan detailnya berkata jujur soal itu.
        if platform in ("gdrive", "calendar") and method == "api" and row.get("api_key"):
            resp = httpx.get(GOOGLE_API_BASES[platform] + GOOGLE_KEY_PROBE_PATHS[platform],
                             params={"key": row["api_key"],
                                     **GOOGLE_KEY_PROBE_PARAMS[platform]},
                             timeout=20)
            if resp.status_code in (400, 401, 403):
                return False, (f"{GOOGLE_LABELS[platform]} API menolak key "
                               f"(HTTP {resp.status_code}) — key hanya melihat data publik, "
                               f"bukan file akun."), True
            resp.raise_for_status()
            return True, (f"API key {GOOGLE_LABELS[platform]} valid — "
                          f"key hanya melihat data publik."), False
        # Email 'api' = App Password SMTP Gmail (Gmail API tidak menerima
        # API key untuk mailbox — users.getProfile wajib OAuth).
        if platform == "email" and method == "api" and row.get("api_key"):
            return _verify_smtp_gmail(row)
        # Cookie layanan Google (gdrive/calendar/email).
        if platform in ("gdrive", "calendar", "email") and method == "cookie" and row.get("cookie"):
            return _verify_google_cookie(platform, row["cookie"])
        # Cookie GitHub.
        if platform == "github" and method == "cookie" and row.get("cookie"):
            return _verify_github_cookie(row["cookie"])
        # API token platform sosial (fb/ig/x/pinterest/thread/tiktok).
        if platform in SOCIAL_API and method == "api" and row.get("api_key"):
            return _verify_social_api(platform, row["api_key"])
        # Cookie platform sosial (fb/ig/x/pinterest/thread/shopee/tiktok).
        if platform in SOCIAL_COOKIE_URLS and method == "cookie" and row.get("cookie"):
            return _verify_social_cookie(platform, row["cookie"])
    except HTTPException as e:
        # _google_api_get / _youtube_get melempar HTTPException dengan
        # detail "… menjawab HTTP 401/403" — token yang ditolak = auth_failed.
        detail = str(e.detail)
        return False, detail, ("HTTP 401" in detail or "HTTP 403" in detail)
    except httpx.HTTPStatusError as e:
        return False, f"Platform menjawab HTTP {e.response.status_code}.", \
            e.response.status_code in (401, 403)
    except Exception as e:
        return False, f"Gagal menghubungi platform: {e}", False
    return False, (f"Belum ada verifikasi otomatis untuk {platform} ({method}) — "
                   "status tetap belum terverifikasi."), False


@router.post("/connections/{conn_id}/verify")
def verify_connection(conn_id: int, account: dict = CurrentAccount):
    """Uji nyata koneksi; 'connected' hanya bila probe berhasil."""
    row = _get_conn(conn_id, account)
    ok, detail, auth_failed = _verify_connection(row)
    with connect() as conn:
        if ok:
            conn.execute("UPDATE connections SET status = 'connected' WHERE id = ?", (conn_id,))
            row["status"] = "connected"
        elif auth_failed:
            conn.execute("UPDATE connections SET status = 'error' WHERE id = ?", (conn_id,))
            row["status"] = "error"
    return {**_conn_view(row), "verified": ok, "detail": detail}


@router.post("/connections/{conn_id}/reauth")
def reauth_connection(conn_id: int, account: dict = CurrentAccount):
    """Reauth: perbarui token (OAuth) lalu verifikasi nyata. TIDAK PERNAH
    menandai 'connected' tanpa bukti (2 Des 2026)."""
    row = _get_conn(conn_id, account)
    if row.get("platform") == "youtube" and row.get("auth_method") == "oauth":
        new = _youtube_refresh_tokens(row)
        data = _youtube_get(new, "/channels", {"part": "snippet", "mine": "true"})
        items = data.get("items") or []
        if not items:
            with connect() as conn:
                conn.execute("UPDATE connections SET status = 'error' WHERE id = ?", (conn_id,))
            raise HTTPException(status_code=400, detail="Channel tidak ditemukan setelah refresh.")
        with connect() as conn:
            conn.execute("UPDATE connections SET status = 'connected' WHERE id = ?", (conn_id,))
        return {**_conn_view({**new, "status": "connected"}), "verified": True,
                "detail": "Token diperbarui dan channel terjangkau."}
    ok, detail, auth_failed = _verify_connection(row)
    with connect() as conn:
        if ok:
            conn.execute("UPDATE connections SET status = 'connected' WHERE id = ?", (conn_id,))
            row["status"] = "connected"
        elif auth_failed:
            conn.execute("UPDATE connections SET status = 'error' WHERE id = ?", (conn_id,))
            row["status"] = "error"
    return {**_conn_view(row), "verified": ok, "detail": detail}


@router.delete("/connections/{conn_id}")
def delete_connection(conn_id: int, confirm: bool = False, account: dict = CurrentAccount):
    """Delete account — DOUBLE confirmation required."""
    if not confirm:
        return {"requires_double_confirm": True,
                "message": "Hapus akun memerlukan konfirmasi ganda. Kirim lagi dengan confirm=true."}
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM connections WHERE id = ? AND account_id = ?",
            (conn_id, account["id"])).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
        # Koneksi OAuth: cabut token di provider (best-effort, kegagalan
        # diabaikan). GitHub: DELETE /applications/{client_id}/token
        # (Basic auth client_id:client_secret); Google: revoke endpoint.
        if row.get("auth_method") == "oauth":
            try:
                if row.get("platform") == "github" and row.get("access_token") \
                        and settings.github_oauth_configured:
                    httpx.request(
                        "DELETE",
                        "https://api.github.com/applications/"
                        f"{settings.github_client_id}/token",
                        auth=(settings.github_client_id, settings.github_client_secret),
                        json={"access_token": row["access_token"]}, timeout=10)
                elif row.get("refresh_token"):
                    httpx.post("https://oauth2.googleapis.com/revoke",
                               data={"token": row["refresh_token"]}, timeout=10)
            except Exception:
                pass
        conn.execute("DELETE FROM connections WHERE id = ?", (conn_id,))
    return {"deleted": conn_id}


@router.get("/connections/{conn_id}/open")
def open_connection(conn_id: int, account: dict = CurrentAccount):
    """'Open account' button: open the platform in the internal browser."""
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM connections WHERE id = ? AND account_id = ?",
            (conn_id, account["id"])).fetchone())
    if not row:
        raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
    return {"platform": row["platform"], "account_name": row["account_name"],
            "open_url": PLATFORM_URLS.get(row["platform"], ""),
            "browser": "internal"}


# ---------------------------------------------------------------- YouTube OAuth
# Koneksi YouTube via Google OAuth (2 Des 2026, perintah akhi): hubungkan
# sekali di menu Connection, token tersimpan per akun — nanti tinggal klik
# Reauth bila kedaluwarsa. Memakai OAuth client Google yang sama dengan login
# (GOOGLE_CLIENT_ID/SECRET), tapi redirect URI + scope berbeda.
YOUTUBE_SCOPES = (
    "openid email profile "
    "https://www.googleapis.com/auth/youtube.readonly "
    "https://www.googleapis.com/auth/youtube.upload"
)
YOUTUBE_TOKEN_URL = "https://oauth2.googleapis.com/token"
YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"


def _youtube_redirect_uri() -> str:
    return settings.app_url.rstrip("/") + "/api/connections/youtube/oauth/callback"


def _get_conn(conn_id: int, account: dict) -> dict:
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM connections WHERE id = ? AND account_id = ?",
            (conn_id, account["id"])).fetchone())
    if not row:
        raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
    return row


def _youtube_oauth_conn(row: dict) -> dict:
    if row.get("platform") != "youtube" or row.get("auth_method") != "oauth":
        raise HTTPException(status_code=400, detail="Koneksi ini bukan YouTube OAuth.")
    return row


def _google_refresh_tokens(row: dict) -> dict:
    """Tukar refresh_token -> access_token baru; simpan ke DB. Dipakai
    semua koneksi OAuth Google (youtube/gdrive/calendar/email)."""
    platform = row.get("platform") or "youtube"
    if not row.get("refresh_token"):
        if platform == "youtube":
            detail = ("Koneksi YouTube ini tidak punya refresh token — hubungkan ulang "
                      "lewat tombol Hubungkan YouTube.")
        else:
            detail = (f"Koneksi {GOOGLE_LABELS.get(platform, platform)} ini tidak punya "
                      f"refresh token — hubungkan ulang lewat OAuth.")
        raise HTTPException(status_code=400, detail=detail)
    try:
        resp = httpx.post(YOUTUBE_TOKEN_URL, data={
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "refresh_token": row["refresh_token"],
            "grant_type": "refresh_token",
        }, timeout=20)
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"Refresh token {GOOGLE_LABELS.get(platform, platform)} gagal: {e}")
    access = data.get("access_token")
    if not access:
        raise HTTPException(status_code=400, detail="Google tidak mengembalikan access token baru.")
    expires_at = (utcnow() + timedelta(seconds=int(data.get("expires_in") or 3600))).isoformat()
    with connect() as conn:
        conn.execute("UPDATE connections SET access_token = ?, expires_at = ? WHERE id = ?",
                     (access, expires_at, row["id"]))
    return {**row, "access_token": access, "expires_at": expires_at}


# Nama lama tetap bisa diimpor (owner.py + services.py mengimpornya).
_youtube_refresh_tokens = _google_refresh_tokens


def _google_valid_row(row: dict) -> dict:
    """Access token masih berlaku? Bila tinggal <5 menit, refresh dulu."""
    exp = row.get("expires_at")
    try:
        left = (datetime.fromisoformat(exp) - utcnow()).total_seconds() if exp else 0
    except Exception:
        left = 0
    if left < 300:
        return _google_refresh_tokens(row)
    return row


_youtube_valid_row = _google_valid_row


def _youtube_get(row: dict, path: str, params: dict) -> dict:
    """GET ke YouTube Data API v3 dengan token yang masih berlaku."""
    row = _youtube_valid_row(row)
    try:
        resp = httpx.get(YOUTUBE_API_BASE + path, params=params,
                         headers={"Authorization": f"Bearer {row['access_token']}"},
                         timeout=20)
        resp.raise_for_status()
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=400, detail=f"YouTube API menjawab HTTP {e.response.status_code}")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Gagal menghubungi YouTube API: {e}")


def _google_api_get(row: dict, base_url: str, path: str, params: dict) -> dict:
    """GET ke Google API apa pun dengan token yang masih berlaku
    (pola _youtube_get, digeneralisasi untuk Drive/Calendar/Gmail)."""
    row = _google_valid_row(row)
    label = GOOGLE_LABELS.get(row.get("platform"), "Google")
    try:
        resp = httpx.get(base_url + path, params=params,
                         headers={"Authorization": f"Bearer {row['access_token']}"},
                         timeout=20)
        resp.raise_for_status()
        return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=400, detail=f"{label} API menjawab HTTP {e.response.status_code}")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Gagal menghubungi {label} API: {e}")


def _youtube_get_key(api_key: str, path: str, params: dict) -> dict:
    """GET ke YouTube Data API v3 dengan API key (tanpa OAuth)."""
    try:
        resp = httpx.get(YOUTUBE_API_BASE + path, params={**params, "key": api_key}, timeout=20)
        if resp.status_code in (400, 401, 403):
            raise HTTPException(status_code=400,
                                detail=f"YouTube API menolak key (HTTP {resp.status_code}).")
        resp.raise_for_status()
        return resp.json()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Gagal menghubungi YouTube API: {e}")


# Key publik client WEB YouTube sendiri (dipakai halaman youtube.com) —
# hanya untuk endpoint Innertube player lewat cookie; bila Google memutarnya,
# panggilan gagal jujur dan metode API key tetap jalan.
YOUTUBE_WEB_KEY = "AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11qcW8"


def _youtube_player_with_cookie(cookie: str, video_id: str) -> dict:
    """Cek video sebagai pemilik lewat cookie (endpoint Innertube player)."""
    try:
        resp = httpx.post(
            "https://www.youtube.com/youtubei/v1/player",
            params={"key": YOUTUBE_WEB_KEY},
            headers={"Cookie": cookie, "Content-Type": "application/json",
                     "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                     "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"},
            json={"context": {"client": {"clientName": "WEB",
                                         "clientVersion": "2.20250626.00.00"}},
                  "videoId": video_id},
            timeout=20)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Gagal memeriksa video lewat cookie: {e}")


def _extract_video_id(text: str):
    """Terima ID mentah, URL watch, youtu.be, atau /shorts/."""
    text = (text or "").strip()
    if not text:
        return None
    for pat in (r"[?&]v=([A-Za-z0-9_-]{11})", r"youtu\.be/([A-Za-z0-9_-]{11})",
                r"/shorts/([A-Za-z0-9_-]{11})"):
        m = re.search(pat, text)
        if m:
            return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", text):
        return text
    return None


@router.get("/connections/youtube/oauth/start")
def youtube_oauth_start(account: dict = CurrentAccount):
    """Langkah 1: kembalikan URL persetujuan Google (state terikat ke akun)."""
    if not settings.oauth_configured:
        raise HTTPException(
            status_code=503,
            detail="Google OAuth belum dikonfigurasi — atur GOOGLE_CLIENT_ID dan GOOGLE_CLIENT_SECRET di server.")
    state = secrets.token_urlsafe(32)
    with connect() as conn:
        conn.execute("DELETE FROM oauth_states WHERE account_id = ? AND platform = 'youtube'",
                     (account["id"],))
        conn.execute(
            "INSERT INTO oauth_states (state, account_id, platform, created_at) VALUES (?, ?, 'youtube', ?)",
            (state, account["id"], now_iso()))
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": _youtube_redirect_uri(),
        "response_type": "code",
        "scope": YOUTUBE_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return {"auth_url": "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)}


@router.get("/connections/youtube/oauth/callback")
def youtube_oauth_callback(code: str = None, state: str = None, error: str = None):
    """Langkah 2 (tanpa auth — Google yang me-redirect browser): tukar code
    -> token, ambil info channel, simpan koneksi, redirect ke aplikasi."""
    base = settings.app_url.rstrip("/")

    def fail(reason: str):
        return RedirectResponse(base + "/?youtube=error&reason=" + urllib.parse.quote(reason),
                                status_code=302)

    if error:
        return fail("akses_ditolak")
    if not code or not state:
        return fail("parameter_tidak_lengkap")
    with connect() as conn:
        st = row_to_dict(conn.execute(
            "SELECT * FROM oauth_states WHERE state = ? AND platform = 'youtube'",
            (state,)).fetchone())
        if not st:
            return fail("state_tidak_valid")
        conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
    try:
        age = (utcnow() - datetime.fromisoformat(st["created_at"])).total_seconds()
    except Exception:
        age = 99999
    if age > 900:
        return fail("state_kedaluwarsa")
    try:
        resp = httpx.post(YOUTUBE_TOKEN_URL, data={
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "redirect_uri": _youtube_redirect_uri(),
            "grant_type": "authorization_code",
        }, timeout=20)
        resp.raise_for_status()
        tok = resp.json()
        access, refresh = tok.get("access_token"), tok.get("refresh_token")
        if not access:
            return fail("token_kosong")
        ch = httpx.get(YOUTUBE_API_BASE + "/channels",
                       params={"part": "snippet", "mine": "true"},
                       headers={"Authorization": f"Bearer {access}"}, timeout=20)
        ch.raise_for_status()
        items = ch.json().get("items") or []
        if not items:
            return fail("channel_tidak_ditemukan")
        channel = items[0]
        channel_id = channel["id"]
        channel_title = (channel.get("snippet") or {}).get("title") or channel_id
    except Exception:
        return fail("oauth_gagal")
    expires_at = (utcnow() + timedelta(seconds=int(tok.get("expires_in") or 3600))).isoformat()
    with connect() as conn:
        existing = row_to_dict(conn.execute(
            "SELECT id, refresh_token FROM connections WHERE account_id = ? AND platform = 'youtube' "
            "AND auth_method = 'oauth'", (st["account_id"],)).fetchone())
        refresh = refresh or (existing or {}).get("refresh_token")
        if existing:
            conn.execute(
                "UPDATE connections SET account_name = ?, access_token = ?, refresh_token = ?, "
                "external_id = ?, external_name = ?, scopes = ?, status = 'connected', expires_at = ? WHERE id = ?",
                (channel_title, access, refresh, channel_id, channel_title,
                 YOUTUBE_SCOPES, expires_at, existing["id"]))
        else:
            conn.execute(
                "INSERT INTO connections (account_id, platform, account_name, api_key, auth_method, status, "
                "expires_at, created_at, access_token, refresh_token, external_id, external_name, scopes) "
                "VALUES (?, 'youtube', ?, NULL, 'oauth', 'connected', ?, ?, ?, ?, ?, ?, ?)",
                (st["account_id"], channel_title, expires_at, now_iso(), access, refresh,
                 channel_id, channel_title, YOUTUBE_SCOPES))
    return RedirectResponse(base + "/?youtube=connected", status_code=302)


# ---------------------------------------------------------------- Google OAuth (generik)
# Alur YouTube lama (endpoint /youtube/oauth/* di atas) DIPERTAHANKAN
# apa adanya — koneksi YouTube live id 5 + refresh-nya tidak disentuh.
# Alur generik ini melayani gdrive/calendar/email (dan youtube bila
# dipanggil dengan platform=youtube). Redirect URI generik
# /api/connections/google/oauth/callback HARUS didaftarkan di Google
# Cloud Console pada client "hafiztech" (LANGKAH PARENT — sampai
# terdaftar Google menolak dengan redirect_uri_mismatch).
GOOGLE_SCOPES = {
    "youtube": YOUTUBE_SCOPES,
    "gdrive": ("openid email profile "
               "https://www.googleapis.com/auth/drive.readonly"),
    "calendar": ("openid email profile "
                 "https://www.googleapis.com/auth/calendar.readonly"),
    "email": ("openid email profile "
              "https://www.googleapis.com/auth/gmail.readonly"),
}


def _google_redirect_uri() -> str:
    return settings.app_url.rstrip("/") + "/api/connections/google/oauth/callback"


@router.get("/connections/google/oauth/start")
def google_oauth_start(platform: str = "youtube", account: dict = CurrentAccount):
    """Langkah 1 (generik): URL persetujuan Google untuk platform Google
    apa pun (youtube/gdrive/calendar/email)."""
    if platform not in GOOGLE_SCOPES:
        raise HTTPException(status_code=400, detail="Platform Google tidak dikenal")
    if not settings.oauth_configured:
        raise HTTPException(
            status_code=503,
            detail="Google OAuth belum dikonfigurasi — atur GOOGLE_CLIENT_ID dan GOOGLE_CLIENT_SECRET di server.")
    state = secrets.token_urlsafe(32)
    with connect() as conn:
        conn.execute("DELETE FROM oauth_states WHERE account_id = ? AND platform = ?",
                     (account["id"], platform))
        conn.execute(
            "INSERT INTO oauth_states (state, account_id, platform, created_at) VALUES (?, ?, ?, ?)",
            (state, account["id"], platform, now_iso()))
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": _google_redirect_uri(),
        "response_type": "code",
        "scope": GOOGLE_SCOPES[platform],
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return {"auth_url": "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)}


def _google_oauth_profile(platform: str, access: str) -> tuple[str, str]:
    """Ambil profil sesuai platform -> (external_id, external_name)."""
    if platform == "youtube":
        ch = httpx.get(YOUTUBE_API_BASE + "/channels",
                       params={"part": "snippet", "mine": "true"},
                       headers={"Authorization": f"Bearer {access}"}, timeout=20)
        ch.raise_for_status()
        items = ch.json().get("items") or []
        if not items:
            raise ValueError("channel_tidak_ditemukan")
        channel = items[0]
        return channel["id"], (channel.get("snippet") or {}).get("title") or channel["id"]
    # Token baru saja didapat — jangan refresh: beri expires_at 1 jam ke depan.
    row = {"platform": platform, "access_token": access,
           "expires_at": (utcnow() + timedelta(hours=1)).isoformat()}
    data = _google_api_get(row, GOOGLE_API_BASES[platform],
                           GOOGLE_PROFILE_PATHS[platform],
                           GOOGLE_PROFILE_PARAMS[platform])
    if platform == "gdrive":
        user = data.get("user") or {}
        email = user.get("emailAddress") or ""
        return email, user.get("displayName") or email
    if platform == "calendar":
        items = data.get("items") or []
        primary = next((i for i in items if i.get("primary")),
                       items[0] if items else None)
        if not primary:
            raise ValueError("calendar_tidak_ditemukan")
        return primary.get("id") or "", primary.get("summary") or primary.get("id") or ""
    email = data.get("emailAddress") or ""
    if not email:
        raise ValueError("email_tidak_ditemukan")
    return email, email


@router.get("/connections/google/oauth/callback")
def google_oauth_callback(code: str = None, state: str = None, error: str = None):
    """Langkah 2 (generik, tanpa auth — Google yang me-redirect browser):
    tukar code -> token, ambil profil platform, simpan koneksi."""
    base = settings.app_url.rstrip("/")

    def fail(reason: str, platform: str = ""):
        loc = base + "/?connection=error&reason=" + urllib.parse.quote(reason)
        if platform:
            loc += "&platform=" + urllib.parse.quote(platform)
        return RedirectResponse(loc, status_code=302)

    if error:
        return fail("akses_ditolak")
    if not code or not state:
        return fail("parameter_tidak_lengkap")
    with connect() as conn:
        st = row_to_dict(conn.execute(
            "SELECT * FROM oauth_states WHERE state = ?", (state,)).fetchone())
        if not st:
            return fail("state_tidak_valid")
        conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
    platform = st.get("platform") or "youtube"
    if platform not in GOOGLE_SCOPES:
        return fail("platform_tidak_dikenal", platform)
    try:
        age = (utcnow() - datetime.fromisoformat(st["created_at"])).total_seconds()
    except Exception:
        age = 99999
    if age > 900:
        return fail("state_kedaluwarsa", platform)
    try:
        resp = httpx.post(YOUTUBE_TOKEN_URL, data={
            "code": code,
            "client_id": settings.google_client_id,
            "client_secret": settings.google_client_secret,
            "redirect_uri": _google_redirect_uri(),
            "grant_type": "authorization_code",
        }, timeout=20)
        resp.raise_for_status()
        tok = resp.json()
        access, refresh = tok.get("access_token"), tok.get("refresh_token")
        if not access:
            return fail("token_kosong", platform)
        external_id, external_name = _google_oauth_profile(platform, access)
    except ValueError as e:
        return fail(str(e) or "oauth_gagal", platform)
    except Exception:
        return fail("oauth_gagal", platform)
    expires_at = (utcnow() + timedelta(seconds=int(tok.get("expires_in") or 3600))).isoformat()
    with connect() as conn:
        existing = row_to_dict(conn.execute(
            "SELECT id, refresh_token FROM connections WHERE account_id = ? AND platform = ? "
            "AND auth_method = 'oauth'", (st["account_id"], platform)).fetchone())
        refresh = refresh or (existing or {}).get("refresh_token")
        if existing:
            conn.execute(
                "UPDATE connections SET account_name = ?, access_token = ?, refresh_token = ?, "
                "external_id = ?, external_name = ?, scopes = ?, status = 'connected', expires_at = ? WHERE id = ?",
                (external_name, access, refresh, external_id, external_name,
                 GOOGLE_SCOPES[platform], expires_at, existing["id"]))
        else:
            conn.execute(
                "INSERT INTO connections (account_id, platform, account_name, api_key, auth_method, status, "
                "expires_at, created_at, access_token, refresh_token, external_id, external_name, scopes) "
                "VALUES (?, ?, ?, NULL, 'oauth', 'connected', ?, ?, ?, ?, ?, ?, ?)",
                (st["account_id"], platform, external_name, expires_at, now_iso(), access, refresh,
                 external_id, external_name, GOOGLE_SCOPES[platform]))
    return RedirectResponse(base + "/?connection=connected&platform=" + urllib.parse.quote(platform),
                            status_code=302)


# ---------------------------------------------------------------- GitHub OAuth
# OAuth GitHub memakai client GitHub OAuth App SENDIRI (bukan Google).
# Pembuatan OAuth App di akun owner + pengisian GITHUB_CLIENT_ID/SECRET
# di Dokploy adalah LANGKAH PARENT (browser). Scope minimal: read:user.
# Token GitHub tidak kedaluwarsa (expires_at NULL, tanpa refresh token).
GITHUB_TOKEN_URL = "https://github.com/login/oauth/access_token"
GITHUB_API_BASE = "https://api.github.com"
GITHUB_SCOPES = "read:user"


def _github_redirect_uri() -> str:
    return settings.app_url.rstrip("/") + "/api/connections/github/oauth/callback"


@router.get("/connections/github/oauth/start")
def github_oauth_start(account: dict = CurrentAccount):
    """Langkah 1: URL persetujuan GitHub (scope minimal read:user)."""
    if not settings.github_oauth_configured:
        raise HTTPException(
            status_code=503,
            detail="GitHub OAuth belum dikonfigurasi — buat GitHub OAuth App lalu atur GITHUB_CLIENT_ID dan GITHUB_CLIENT_SECRET di server.")
    state = secrets.token_urlsafe(32)
    with connect() as conn:
        conn.execute("DELETE FROM oauth_states WHERE account_id = ? AND platform = 'github'",
                     (account["id"],))
        conn.execute(
            "INSERT INTO oauth_states (state, account_id, platform, created_at) VALUES (?, ?, 'github', ?)",
            (state, account["id"], now_iso()))
    params = {
        "client_id": settings.github_client_id,
        "redirect_uri": _github_redirect_uri(),
        "scope": GITHUB_SCOPES,
        "state": state,
    }
    return {"auth_url": "https://github.com/login/oauth/authorize?" + urllib.parse.urlencode(params)}


@router.get("/connections/github/oauth/callback")
def github_oauth_callback(code: str = None, state: str = None, error: str = None):
    """Langkah 2 (tanpa auth — GitHub yang me-redirect browser): tukar code
    -> token, ambil /user, simpan koneksi."""
    base = settings.app_url.rstrip("/")

    def fail(reason: str):
        return RedirectResponse(base + "/?connection=error&reason=" + urllib.parse.quote(reason)
                                + "&platform=github", status_code=302)

    if error:
        return fail("akses_ditolak")
    if not code or not state:
        return fail("parameter_tidak_lengkap")
    with connect() as conn:
        st = row_to_dict(conn.execute(
            "SELECT * FROM oauth_states WHERE state = ? AND platform = 'github'",
            (state,)).fetchone())
        if not st:
            return fail("state_tidak_valid")
        conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
    try:
        age = (utcnow() - datetime.fromisoformat(st["created_at"])).total_seconds()
    except Exception:
        age = 99999
    if age > 900:
        return fail("state_kedaluwarsa")
    try:
        resp = httpx.post(GITHUB_TOKEN_URL, data={
            "client_id": settings.github_client_id,
            "client_secret": settings.github_client_secret,
            "code": code,
            "redirect_uri": _github_redirect_uri(),
        }, headers={"Accept": "application/json"}, timeout=20)
        resp.raise_for_status()
        tok = resp.json()
        access = tok.get("access_token")
        if not access:
            return fail("token_kosong")
        me = httpx.get(GITHUB_API_BASE + "/user",
                       headers={"Authorization": f"Bearer {access}",
                                "Accept": "application/vnd.github+json"}, timeout=20)
        me.raise_for_status()
        user = me.json()
        login = user.get("login") or ""
        if not login:
            return fail("profil_kosong")
    except Exception:
        return fail("oauth_gagal")
    with connect() as conn:
        existing = row_to_dict(conn.execute(
            "SELECT id FROM connections WHERE account_id = ? AND platform = 'github' "
            "AND auth_method = 'oauth'", (st["account_id"],)).fetchone())
        if existing:
            conn.execute(
                "UPDATE connections SET account_name = ?, access_token = ?, "
                "external_id = ?, external_name = ?, scopes = ?, status = 'connected', "
                "expires_at = NULL WHERE id = ?",
                (login, access, str(user.get("id") or ""), login, GITHUB_SCOPES, existing["id"]))
        else:
            conn.execute(
                "INSERT INTO connections (account_id, platform, account_name, api_key, auth_method, status, "
                "expires_at, created_at, access_token, refresh_token, external_id, external_name, scopes) "
                "VALUES (?, 'github', ?, NULL, 'oauth', 'connected', NULL, ?, ?, NULL, ?, ?, ?)",
                (st["account_id"], login, now_iso(), access,
                 str(user.get("id") or ""), login, GITHUB_SCOPES))
    return RedirectResponse(base + "/?connection=connected&platform=github", status_code=302)


@router.post("/connections/{conn_id}/youtube/refresh")
def youtube_refresh(conn_id: int, account: dict = CurrentAccount):
    """Reauth YouTube: perbarui access token + pastikan channel terjangkau.
    'connected' hanya bila keduanya berhasil."""
    row = _youtube_oauth_conn(_get_conn(conn_id, account))
    new = _youtube_refresh_tokens(row)
    data = _youtube_get(new, "/channels", {"part": "snippet", "mine": "true"})
    items = data.get("items") or []
    if not items:
        with connect() as conn:
            conn.execute("UPDATE connections SET status = 'error' WHERE id = ?", (conn_id,))
        raise HTTPException(status_code=400, detail="Channel tidak ditemukan setelah refresh.")
    with connect() as conn:
        conn.execute("UPDATE connections SET status = 'connected' WHERE id = ?", (conn_id,))
    title = (items[0].get("snippet") or {}).get("title")
    return {"refreshed": True, "verified": True, "channel": title, "expires_at": new["expires_at"]}


@router.get("/connections/{conn_id}/youtube/channel")
def youtube_channel(conn_id: int, account: dict = CurrentAccount):
    """Info channel YouTube yang terhubung (judul, subscriber, jumlah video)."""
    row = _youtube_oauth_conn(_get_conn(conn_id, account))
    data = _youtube_get(row, "/channels", {"part": "snippet,statistics", "mine": "true"})
    items = data.get("items") or []
    if not items:
        raise HTTPException(status_code=400, detail="Channel tidak ditemukan.")
    ch = items[0]
    sn, st = ch.get("snippet") or {}, ch.get("statistics") or {}
    return {"channel_id": ch["id"], "title": sn.get("title"),
            "subscribers": st.get("subscriberCount"), "videos": st.get("videoCount")}


@router.get("/connections/youtube/check-video")
def youtube_check_video(video: str, account: dict = CurrentAccount):
    """Cek status publish sebuah video (ID atau URL): judul + publik/tidak publik/pribadi.
    Metode koneksi menentukan jalurnya: OAuth -> Data API (token), API key ->
    Data API (key, hanya video Publik/Tidak publik), Cookie -> Innertube player
    (sebagai pemilik, bisa video Pribadi)."""
    vid = _extract_video_id(video)
    if not vid:
        raise HTTPException(status_code=400, detail="ID atau URL video YouTube tidak dikenali.")
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM connections WHERE account_id = ? AND platform = 'youtube' "
            "AND status = 'connected' ORDER BY id DESC",
            (account["id"],)).fetchall()]
    row = (next((r for r in rows if r.get("auth_method") == "oauth"), None)
           or next((r for r in rows if r.get("auth_method") == "cookie"), None)
           or (rows[0] if rows else None))
    if not row:
        raise HTTPException(status_code=404, detail="Belum ada koneksi YouTube terverifikasi.")
    method = row.get("auth_method")
    if method == "cookie":
        data = _youtube_player_with_cookie(row["cookie"], vid)
        ps = data.get("playabilityStatus") or {}
        vd = data.get("videoDetails") or {}
        pstatus = ps.get("status")
        if pstatus == "OK":
            if vd.get("isPrivate") is True:
                priv = "private"
            elif vd.get("isUnlisted") is True:
                priv = "unlisted"
            elif vd.get("isPrivate") is False and vd.get("isUnlisted") is False:
                priv = "public"
            else:
                priv = "tidak diketahui"
            return {"video_id": vid, "found": True, "title": vd.get("title"),
                    "channel_title": vd.get("author"),
                    "privacy_status": priv, "published_at": None,
                    "upload_status": None}
        if pstatus == "LOGIN_REQUIRED":
            return {"video_id": vid, "found": False,
                    "reason": "butuh login — cookie tidak berlaku untuk video ini"}
        return {"video_id": vid, "found": False,
                "reason": ps.get("reason") or "video tidak bisa diputar"}
    if method == "api":
        data = _youtube_get_key(row["api_key"], "/videos", {"part": "snippet,status", "id": vid})
    else:
        data = _youtube_get(row, "/videos", {"part": "snippet,status", "id": vid})
    items = data.get("items") or []
    if not items:
        note = ("Video tidak ditemukan — bila ini video Pribadi, API key tidak bisa "
                "melihatnya; pakai metode Cookie.") if method == "api" else None
        return {"video_id": vid, "found": False, **({"note": note} if note else {})}
    v = items[0]
    sn, st = v.get("snippet") or {}, v.get("status") or {}
    return {"video_id": vid, "found": True, "title": sn.get("title"),
            "channel_title": sn.get("channelTitle"),
            "privacy_status": st.get("privacyStatus"),
            "published_at": sn.get("publishedAt"),
            "upload_status": st.get("uploadStatus")}


YOUTUBE_THUMBNAIL_MAX_BYTES = 2_000_000  # batas YouTube untuk thumbnail kustom
YOUTUBE_THUMBNAIL_TYPES = {"image/png", "image/jpeg"}


@router.post("/connections/youtube/thumbnail")
def youtube_set_thumbnail(
    video_id: str = Form(...),
    conn_id: int | None = Form(None),
    file: UploadFile = File(...),
    account: dict = CurrentAccount,
):
    """Pasang thumbnail kustom pada video YouTube milik channel yang terhubung
    (thumbnails.set, 50 unit kuota, httpx saja seperti videos.insert).
    Hanya thumbnail yang berubah — judul, deskripsi, dan status video TIDAK
    disentuh. Sesudah set, snippet video dibaca ulang sebagai verifikasi dan
    thumbnail baru dikembalikan. conn_id boleh kosong: bila hanya ada satu
    koneksi YouTube OAuth yang connected, koneksi itu yang dipakai."""
    vid = _extract_video_id(video_id)
    if not vid:
        raise HTTPException(status_code=400, detail="ID atau URL video YouTube tidak dikenali.")
    with connect() as conn:
        if conn_id is not None:
            row = row_to_dict(conn.execute(
                "SELECT * FROM connections WHERE id = ? AND account_id = ?",
                (conn_id, account["id"])).fetchone())
            if not row:
                raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
        else:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM connections WHERE account_id = ? AND platform = 'youtube' "
                "AND auth_method = 'oauth' AND status = 'connected' ORDER BY id",
                (account["id"],)).fetchall()]
            row = rows[0] if rows else None
            if not row:
                raise HTTPException(
                    status_code=404,
                    detail="Belum ada koneksi YouTube OAuth terverifikasi.")
    row = _youtube_oauth_conn(row)
    content_type = (file.content_type or "").lower()
    if content_type not in YOUTUBE_THUMBNAIL_TYPES:
        raise HTTPException(status_code=400, detail="Thumbnail harus PNG atau JPEG.")
    image = file.file.read()
    if not image:
        raise HTTPException(status_code=400, detail="File thumbnail kosong.")
    if len(image) > YOUTUBE_THUMBNAIL_MAX_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"Thumbnail {len(image)} byte — batas YouTube 2 MB.")
    row = _google_valid_row(row)
    try:
        resp = httpx.post(
            "https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
            params={"videoId": vid, "part": "snippet"},
            headers={"Authorization": f"Bearer {row['access_token']}",
                     "Content-Type": content_type},
            content=image, timeout=60)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Gagal menghubungi YouTube API: {e}")
    if resp.status_code != 200:
        detail = f"YouTube menolak pemasangan thumbnail (HTTP {resp.status_code})"
        try:
            err = (resp.json() or {}).get("error", {}).get("message")
            if err:
                detail += ": " + str(err)[:200]
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=detail)
    verify = _youtube_get(row, "/videos", {"part": "snippet,status", "id": vid})
    items = verify.get("items") or []
    if not items:
        raise HTTPException(
            status_code=400,
            detail="Thumbnail terkirim tapi video tidak bisa dibaca ulang.")
    sn, st = items[0].get("snippet") or {}, items[0].get("status") or {}
    return {"video_id": vid, "set": True,
            "title": sn.get("title"), "privacy_status": st.get("privacyStatus"),
            "thumbnails": {k: v.get("url")
                           for k, v in (sn.get("thumbnails") or {}).items()}}


@router.get("/connections/{conn_id}/open")
def open_connection(conn_id: int, account: dict = CurrentAccount):
    """'Open account' button: open the platform in the internal browser."""
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM connections WHERE id = ? AND account_id = ?",
            (conn_id, account["id"])).fetchone())
    if not row:
        raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
    return {"platform": row["platform"], "account_name": row["account_name"],
            "open_url": PLATFORM_URLS.get(row["platform"], ""),
            "browser": "internal"}


# ---------------------------------------------------------------- providers
@router.get("/providers/types")
def provider_types():
    return {"types": [
        {"type": k, "label": v["label"], "base_url": v["base_url"],
         "models": [{"model": m, "modality": mod} for m, mod in v["models"]]}
        for k, v in PROVIDER_TYPES.items()]}


@router.get("/providers")
def list_providers(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM providers WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
        for r in rows:
            r["api_key_masked"] = mask_secret(r.pop("api_key", None))
            r["models"] = [dict(m) for m in conn.execute(
                "SELECT * FROM provider_models WHERE provider_id = ? ORDER BY id", (r["id"],)).fetchall()]
    return {"providers": rows}


class ProviderIn(BaseModel):
    type: str
    name: str
    base_url: str | None = None
    api_key: str | None = None
    auth_type: str = "api_key"
    # Extra models at creation: comma-separated string ("a, b") or list.
    # Added on top of the type's defaults, duplicates skipped.
    models: str | list[str] | None = None
    models_modality: str = "chat"


def parse_models(value: str | list[str] | None) -> list[str]:
    """Split comma-separated models (or a list) into clean unique names."""
    if value is None:
        return []
    items = value.split(",") if isinstance(value, str) else value
    out: list[str] = []
    for item in items:
        name = str(item).strip()
        if name and name not in out:
            out.append(name)
    return out


@router.post("/providers")
def add_provider(body: ProviderIn, account: dict = CurrentAccount):
    """Add provider. type=openai with a custom base_url covers muse2api
    (OpenAI-compatible endpoint) — muse2api is not a separate provider type."""
    if body.type not in PROVIDER_TYPES:
        raise HTTPException(status_code=400, detail="Tipe provider tidak dikenal")
    if body.models_modality not in ("chat", "image", "video"):
        raise HTTPException(status_code=400, detail="Modality tidak dikenal")
    extra_models = parse_models(body.models)
    base_url = (body.base_url or PROVIDER_TYPES[body.type]["base_url"]).rstrip("/")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO providers (account_id, type, name, base_url, api_key, auth_type, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (account["id"], body.type, body.name, base_url, body.api_key, body.auth_type, now_iso()),
        )
        pid = cur.lastrowid
        # NO automatic models (blueprint §9 amendment 2 Des 2026): a new
        # provider starts with zero models — only the models the user typed
        # in the Models field (comma-separated) are registered.
        existing: set[str] = set()
        added = 0
        for model in extra_models:
            if model in existing:
                continue
            conn.execute(
                "INSERT INTO provider_models (provider_id, model, modality) VALUES (?, ?, ?)",
                (pid, model, body.models_modality))
            existing.add(model)
            added += 1
        row = row_to_dict(conn.execute("SELECT * FROM providers WHERE id = ?", (pid,)).fetchone())
    row["api_key_masked"] = mask_secret(row.pop("api_key", None))
    row["models_added"] = added
    return row


@router.put("/providers/{provider_id}")
def update_provider(provider_id: int, body: ProviderIn, account: dict = CurrentAccount):
    """Edit provider. Blank api_key keeps the stored key; blank base_url
    keeps the stored URL (it is NOT reset to the type default)."""
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        base_url = (body.base_url or row["base_url"]
                    or PROVIDER_TYPES[body.type]["base_url"]).rstrip("/")
        api_key = body.api_key if body.api_key else row["api_key"]
        conn.execute(
            "UPDATE providers SET name = ?, base_url = ?, api_key = ?, auth_type = ? WHERE id = ?",
            (body.name or row["name"], base_url, api_key,
             body.auth_type or row["auth_type"], provider_id))
    return {"updated": provider_id}


@router.delete("/providers/{provider_id}")
def delete_provider(provider_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        conn.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
    return {"deleted": provider_id}


@router.get("/providers/{provider_id}/models")
def list_provider_models(provider_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        prov = conn.execute(
            "SELECT id FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone()
        if not prov:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM provider_models WHERE provider_id = ? ORDER BY id", (provider_id,)).fetchall()]
    return {"models": rows}


class ModelIn(BaseModel):
    model: str
    modality: str = "chat"


@router.post("/providers/{provider_id}/models")
def add_provider_model(provider_id: int, body: ModelIn, account: dict = CurrentAccount):
    with connect() as conn:
        prov = conn.execute(
            "SELECT id FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone()
        if not prov:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        cur = conn.execute(
            "INSERT INTO provider_models (provider_id, model, modality) VALUES (?, ?, ?)",
            (provider_id, body.model, body.modality))
    return {"id": cur.lastrowid, "model": body.model, "modality": body.modality}


@router.delete("/providers/{provider_id}/models/{model_id}")
def delete_provider_model(provider_id: int, model_id: int, account: dict = CurrentAccount):
    """Delete one model from a provider (2 Des 2026: model tidak bisa
    dihapus sama sekali — baris tes gpt-4o nyangkut di provider akhi)."""
    with connect() as conn:
        prov = conn.execute(
            "SELECT id FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone()
        if not prov:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        cur = conn.execute(
            "DELETE FROM provider_models WHERE id = ? AND provider_id = ?",
            (model_id, provider_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Model tidak ditemukan")
    return {"deleted": model_id}


def _extract_model_ids(payload) -> list[str]:
    """Collect model ids from a provider /models response.

    OpenAI-style: {"data": [{"id": "..."}]}. Gemini-style:
    {"models": [{"name": "models/..."}]}. Anything else: best effort.
    """
    ids: list[str] = []
    if not isinstance(payload, dict):
        return ids
    for key in ("data", "models"):
        items = payload.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    v = item.get("id") or item.get("name")
                    if isinstance(v, str) and v:
                        ids.append(v.split("/")[-1])
                elif isinstance(item, str) and item:
                    ids.append(item.split("/")[-1])
    return ids


@router.post("/providers/{provider_id}/test-model")
def test_provider_model(provider_id: int, body: ModelIn, account: dict = CurrentAccount):
    """Really test a model: probe the provider's /models list with the
    stored key and check THIS model is in it. No key -> honest
    'not_configured'. A model name that is not registered is still
    testable (no 404) — registration only controls last_test_* recording."""
    with connect() as conn:
        prov = row_to_dict(conn.execute(
            "SELECT * FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone())
        if not prov:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        if not prov.get("api_key"):
            return {"model": body.model, "usable": False, "reason": "not_configured",
                    "message": "API key belum diisi — isi API Key provider dulu, lalu Test."}
        model_row = row_to_dict(conn.execute(
            "SELECT * FROM provider_models WHERE provider_id = ? AND model = ?",
            (provider_id, body.model)).fetchone())
        url = prov["base_url"].rstrip("/") + "/models"
        headers = {"Authorization": f"Bearer {prov['api_key']}"}
        if prov["type"] == "gemini":
            url = prov["base_url"].rstrip("/") + "/models?key=" + prov["api_key"]
            headers = {}
        ok, reason, detail = False, "probe_failed", ""
        try:
            resp = httpx.get(url, headers=headers, timeout=10)
            if resp.status_code != 200:
                detail = f"HTTP {resp.status_code}"
            else:
                try:
                    listed = _extract_model_ids(resp.json())
                except Exception:
                    listed = []
                detail = f"HTTP 200, {len(listed)} model di provider"
                if body.model in listed:
                    ok, reason = True, "ok"
                else:
                    reason = "model_not_found"
                    detail += f" — {body.model} tidak ada di daftar"
        except Exception as e:
            detail = str(e)[:200]
        if model_row:
            conn.execute(
                "UPDATE provider_models SET last_test_at = ?, last_test_ok = ? WHERE id = ?",
                (now_iso(), 1 if ok else 0, model_row["id"]))
    return {"model": body.model, "usable": ok, "reason": reason, "detail": detail}


@router.get("/providers/router/settings")
def get_router_settings(account: dict = CurrentAccount):
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM router_settings WHERE account_id = ?", (account["id"],)).fetchone())
    return row or {"auto": True, "chat_model_id": None, "image_model_id": None, "video_model_id": None}


class RouterSettingsIn(BaseModel):
    auto: bool = True
    chat_model_id: int | None = None
    image_model_id: int | None = None
    video_model_id: int | None = None


@router.post("/providers/router/settings")
def set_router_settings(body: RouterSettingsIn, account: dict = CurrentAccount):
    with connect() as conn:
        conn.execute(
            "INSERT INTO router_settings (account_id, auto, chat_model_id, image_model_id, video_model_id, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(account_id) DO UPDATE SET "
            "auto = excluded.auto, chat_model_id = excluded.chat_model_id, "
            "image_model_id = excluded.image_model_id, video_model_id = excluded.video_model_id, "
            "updated_at = excluded.updated_at",
            (account["id"], 1 if body.auto else 0, body.chat_model_id,
             body.image_model_id, body.video_model_id, now_iso()),
        )
    return {"ok": True}


@router.get("/providers/router/pick")
def router_pick_endpoint(modality: str = "chat", account: dict = CurrentAccount):
    return router_pick(account["id"], modality)


class RouterFailureIn(BaseModel):
    modality: str
    model: str
    error: str


@router.post("/providers/router/report-failure")
def router_report_failure(body: RouterFailureIn, account: dict = CurrentAccount):
    """Router failure -> NOTIFICATION so the user can change the model
    (never a silent automatic switch)."""
    from ..services import inbox_message
    inbox_message(account["id"], None, "urgent",
                  f"Router: model '{body.model}' ({body.modality}) gagal — {body.error}. "
                  "Silakan ubah model di Provider.")
    return {"notified": True,
            "message": "Notifikasi dikirim — silakan ubah model di Provider."}

# ---------------------------------------------------------------- bibles
@router.get("/bibles")
def list_bibles(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM bibles WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
        for r in rows:
            r["rules"] = conn.execute(
                "SELECT COUNT(*) FROM bible_rules WHERE bible_id = ? AND status = 'active'",
                (r["id"],)).fetchone()[0]
            r["conflicts"] = conn.execute(
                "SELECT COUNT(*) FROM bible_rules WHERE bible_id = ? AND status = 'conflicted'",
                (r["id"],)).fetchone()[0]
            r["projects"] = [dict(x) for x in conn.execute(
                "SELECT p.id, p.name FROM projects p JOIN bible_assignments a ON a.project_id = p.id "
                "WHERE a.bible_id = ?", (r["id"],)).fetchall()]
    return {"bibles": rows}


class BibleIn(BaseModel):
    name: str
    kind: str = "character"
    description: str = ""


@router.post("/bibles")
def create_bible(body: BibleIn, account: dict = CurrentAccount):
    if body.kind not in ("character", "world"):
        raise HTTPException(status_code=400, detail="kind harus 'character' atau 'world'")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO bibles (account_id, name, kind, description, created_at) VALUES (?, ?, ?, ?, ?)",
            (account["id"], body.name, body.kind, body.description, now_iso()),
        )
        bid = cur.lastrowid
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bid, now_iso(), "created", f"Bible '{body.name}' dibuat ({body.kind}).", "manual"),
        )
    return {"id": bid, "name": body.name, "kind": body.kind}


@router.get("/bibles/{bible_id}")
def get_bible(bible_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        bible = row_to_dict(conn.execute(
            "SELECT * FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone())
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        bible["rules"] = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_rules WHERE bible_id = ? ORDER BY id", (bible_id,)).fetchall()]
        bible["timeline"] = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_timeline WHERE bible_id = ? ORDER BY id DESC LIMIT 50", (bible_id,)).fetchall()]
    return bible


@router.put("/bibles/{bible_id}")
def update_bible(bible_id: int, body: BibleIn, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        conn.execute("UPDATE bibles SET name = ?, kind = ?, description = ? WHERE id = ?",
                     (body.name, body.kind, body.description, bible_id))
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bible_id, now_iso(), "edited", f"Bible diubah: {body.name}.", "manual"))
    return {"updated": bible_id}


@router.delete("/bibles/{bible_id}")
def delete_bible(bible_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        conn.execute("DELETE FROM bibles WHERE id = ?", (bible_id,))
    return {"deleted": bible_id}


class RuleIn(BaseModel):
    text: str
    source: str = "manual"
    must_contain: list | None = None
    must_not_contain: list | None = None


@router.post("/bibles/{bible_id}/rules")
def add_bible_rule(bible_id: int, body: RuleIn, account: dict = CurrentAccount):
    try:
        return learn_rule(account["id"], bible_id, body.text, body.source,
                          body.must_contain, body.must_not_contain)
    except ValueError:
        raise HTTPException(status_code=404, detail="Bible tidak ditemukan")


@router.post("/bibles/{bible_id}/learn")
def learn_bible_rule(bible_id: int, body: RuleIn, account: dict = CurrentAccount):
    """Auto-learn entry point: a rule learned from a request/revision."""
    return add_bible_rule(bible_id, body, account)


@router.post("/bibles/{bible_id}/rules/{rule_id}/resolve")
def resolve_rule_conflict(bible_id: int, rule_id: int, body: dict, account: dict = CurrentAccount):
    """Owner decides a conflict: keep 'new' (the learned rule wins) or 'old'."""
    keep = body.get("keep", "new")
    if keep not in ("new", "old"):
        raise HTTPException(status_code=400, detail="keep harus 'new' atau 'old'")
    with connect() as conn:
        bible = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        rule = row_to_dict(conn.execute(
            "SELECT * FROM bible_rules WHERE id = ? AND bible_id = ?", (rule_id, bible_id)).fetchone())
        if not rule or rule["status"] != "conflicted":
            raise HTTPException(status_code=404, detail="Aturan konflik tidak ditemukan")
        if keep == "new":
            conn.execute("UPDATE bible_rules SET status = 'active' WHERE id = ?", (rule_id,))
            if rule.get("conflict_with"):
                conn.execute("UPDATE bible_rules SET status = 'superseded' WHERE id = ?",
                             (rule["conflict_with"],))
            detail = f"Konflik diselesaikan: aturan baru #{rule_id} menang."
        else:
            conn.execute("UPDATE bible_rules SET status = 'superseded' WHERE id = ?", (rule_id,))
            detail = f"Konflik diselesaikan: aturan lama #{rule['conflict_with']} dipertahankan."
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bible_id, now_iso(), "conflict_resolved", detail, "owner"))
    return {"resolved": rule_id, "keep": keep}


@router.delete("/bibles/{bible_id}/rules/{rule_id}")
def delete_bible_rule(bible_id: int, rule_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        bible = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        conn.execute("DELETE FROM bible_rules WHERE id = ? AND bible_id = ?", (rule_id, bible_id))
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bible_id, now_iso(), "rule_deleted", f"Aturan #{rule_id} dihapus.", "owner"))
    return {"deleted": rule_id}


@router.get("/bibles/{bible_id}/timeline")
def bible_timeline(bible_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        bible = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_timeline WHERE bible_id = ? ORDER BY id DESC LIMIT 100",
            (bible_id,)).fetchall()]
    return {"timeline": rows}


@router.get("/bibles/{bible_id}/versions")
def bible_versions(bible_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        bible = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_versions WHERE bible_id = ? ORDER BY version DESC",
            (bible_id,)).fetchall()]
    return {"versions": rows}


@router.post("/bibles/{bible_id}/versions")
def snapshot_bible_version(bible_id: int, account: dict = CurrentAccount):
    """Snapshot the current bible as a new version (old versions kept)."""
    with connect() as conn:
        bible = row_to_dict(conn.execute(
            "SELECT * FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone())
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        rules = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_rules WHERE bible_id = ?", (bible_id,)).fetchall()]
        new_version = bible["version"] + 1
        conn.execute(
            "INSERT INTO bible_versions (bible_id, version, snapshot, created_at) VALUES (?, ?, ?, ?)",
            (bible_id, new_version, json.dumps({"name": bible["name"], "kind": bible["kind"], "rules": rules}), now_iso()))
        conn.execute("UPDATE bibles SET version = ? WHERE id = ?", (new_version, bible_id))
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bible_id, now_iso(), "version", f"Versi {new_version} disimpan.", "owner"))
    return {"bible_id": bible_id, "version": new_version}


class AssignIn(BaseModel):
    project_id: int


@router.post("/bibles/{bible_id}/assign")
def assign_bible(bible_id: int, body: AssignIn, account: dict = CurrentAccount):
    with connect() as conn:
        bible = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        project = conn.execute(
            "SELECT id FROM projects WHERE id = ? AND account_id = ?", (body.project_id, account["id"])).fetchone()
        if not bible or not project:
            raise HTTPException(status_code=404, detail="Bible atau project tidak ditemukan")
        conn.execute(
            "INSERT OR IGNORE INTO bible_assignments (bible_id, project_id) VALUES (?, ?)",
            (bible_id, body.project_id))
    return {"assigned": True, "bible_id": bible_id, "project_id": body.project_id}


@router.delete("/bibles/{bible_id}/assign/{project_id}")
def unassign_bible(bible_id: int, project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        conn.execute("DELETE FROM bible_assignments WHERE bible_id = ? AND project_id = ?",
                     (bible_id, project_id))
    return {"unassigned": True}


class DuplicateBibleIn(BaseModel):
    name: str
    tweaks: str = ""


@router.post("/bibles/{bible_id}/duplicate")
def duplicate_bible(bible_id: int, body: DuplicateBibleIn, account: dict = CurrentAccount):
    """Duplicate a bible (e.g. via chatroom: 'salin Domang, ganti warna topi')."""
    with connect() as conn:
        bible = row_to_dict(conn.execute(
            "SELECT * FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone())
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        cur = conn.execute(
            "INSERT INTO bibles (account_id, name, kind, description, created_at) VALUES (?, ?, ?, ?, ?)",
            (account["id"], body.name, bible["kind"],
             (bible.get("description") or "") + (f" | Duplikat dari {bible['name']}: {body.tweaks}" if body.tweaks else ""),
             now_iso()))
        new_id = cur.lastrowid
        rules = conn.execute(
            "SELECT text, source, must_contain, must_not_contain FROM bible_rules "
            "WHERE bible_id = ? AND status = 'active'", (bible_id,)).fetchall()
        for r in rules:
            conn.execute(
                "INSERT INTO bible_rules (bible_id, text, source, status, must_contain, must_not_contain, created_at) "
                "VALUES (?, ?, ?, 'active', ?, ?, ?)",
                (new_id, r["text"], "duplicate", r["must_contain"], r["must_not_contain"], now_iso()))
        if body.tweaks:
            conn.execute(
                "INSERT INTO bible_rules (bible_id, text, source, status, created_at) VALUES (?, ?, ?, 'active', ?)",
                (new_id, body.tweaks, "duplicate-tweak", now_iso()))
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (new_id, now_iso(), "created", f"Duplikat dari bible '{bible['name']}'.", "duplicate"))
    return {"id": new_id, "name": body.name, "from_bible": bible_id}


# ---------------------------------------------------------------- wrapper
class BuildPromptIn(BaseModel):
    project_id: int
    task: str
    prompt: str


@router.post("/wrapper/build-prompt")
def wrapper_build_prompt(body: BuildPromptIn, account: dict = CurrentAccount):
    with connect() as conn:
        project = conn.execute(
            "SELECT id FROM projects WHERE id = ? AND account_id = ?",
            (body.project_id, account["id"])).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Project tidak ditemukan")
    return build_prompt(body.project_id, body.task, body.prompt)


class QcIn(BaseModel):
    project_id: int
    draft: str
    revision: int = 0


@router.post("/wrapper/qc")
def wrapper_qc(body: QcIn, account: dict = CurrentAccount):
    with connect() as conn:
        project = conn.execute(
            "SELECT id FROM projects WHERE id = ? AND account_id = ?",
            (body.project_id, account["id"])).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Project tidak ditemukan")
    return qc_check(body.project_id, body.draft, body.revision)


# ---------------------------------------------------------------- templates
@router.get("/templates")
def list_templates(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM templates WHERE account_id = ? OR account_id = 0 ORDER BY id",
            (account["id"],)).fetchall()]
        for r in rows:
            r["structure"] = json.loads(r["structure"])
    return {"templates": rows}


@router.get("/templates/{template_id}")
def get_template(template_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM templates WHERE id = ? AND (account_id = ? OR account_id = 0)",
            (template_id, account["id"])).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="Template tidak ditemukan")
        row["structure"] = json.loads(row["structure"])
    return row


class CreateProjectFromTemplateIn(BaseModel):
    name: str
    description: str = ""


@router.post("/templates/{template_id}/create-project")
def create_project_from_template(template_id: int, body: CreateProjectFromTemplateIn,
                                 account: dict = CurrentAccount):
    from ..routers.projects import create_project_record
    with connect() as conn:
        tpl = row_to_dict(conn.execute(
            "SELECT * FROM templates WHERE id = ? AND (account_id = ? OR account_id = 0)",
            (template_id, account["id"])).fetchone())
        if not tpl:
            raise HTTPException(status_code=404, detail="Template tidak ditemukan")
    project = create_project_record(
        account["id"], body.name, body.description,
        template_id=template_id,
        niche=json.loads(tpl["structure"]).get("niche", ""))
    return project


class LearnTemplateIn(BaseModel):
    project_id: int
    name: str
    category: str
    notes: str = ""


@router.post("/templates/learn-from-project")
def learn_template_from_project(body: LearnTemplateIn, account: dict = CurrentAccount):
    """Build a template from an automation-ready project — via chatroom
    discussion, so nothing is missed. The project must be automation-ready
    (checklist mostly complete)."""
    from ..routers.projects import compute_checklist
    with connect() as conn:
        project = row_to_dict(conn.execute(
            "SELECT * FROM projects WHERE id = ? AND account_id = ?",
            (body.project_id, account["id"])).fetchone())
        if not project:
            raise HTTPException(status_code=404, detail="Project tidak ditemukan")
        checklist = compute_checklist(conn, project)
        done = sum(1 for c in checklist if c["done"])
        if done < 4:
            raise HTTPException(
                status_code=400,
                detail=f"Project belum siap otomatisasi (checklist {done}/{len(checklist)}). "
                       "Template hanya dibuat dari project yang sudah siap otomatisasi.")
        agents = [r["name"] for r in conn.execute(
            "SELECT name FROM agents WHERE project_id = ? AND role = 'agent'", (body.project_id,)).fetchall()]
        tasks = [r["title"] for r in conn.execute(
            "SELECT title FROM tasks WHERE project_id = ?", (body.project_id,)).fetchall()]
        schedules = [dict(r) for r in conn.execute(
            "SELECT name, time, task FROM schedules WHERE project_id = ?", (body.project_id,)).fetchall()]
        structure = {"agents": agents, "tasks": tasks, "schedules": schedules,
                     "niche": project.get("niche", ""), "learned_from": project["name"],
                     "notes": body.notes}
        cur = conn.execute(
            "INSERT INTO templates (account_id, name, category, description, structure, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'learned', ?)",
            (account["id"], body.name, body.category,
             f"Dipelajari dari project '{project['name']}' lewat chatroom. {body.notes}",
             json.dumps(structure), now_iso()))
    return {"id": cur.lastrowid, "name": body.name, "source": "learned",
            "checklist": f"{done}/{len(checklist)}"}


@router.delete("/templates/{template_id}")
def delete_template(template_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM templates WHERE id = ? AND account_id = ?",
            (template_id, account["id"])).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="Template tidak ditemukan atau template bawaan")
        conn.execute("DELETE FROM templates WHERE id = ?", (template_id,))
    return {"deleted": template_id}


# ---------------------------------------------------------------- skills & tools
@router.get("/skills")
def list_skills(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM skills WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
        for r in rows:
            r["steps"] = json.loads(r["steps"])
    return {"skills": rows}


class SkillIn(BaseModel):
    name: str
    description: str = ""
    steps: list = []


@router.post("/skills")
def create_skill(body: SkillIn, account: dict = CurrentAccount):
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO skills (account_id, name, description, steps, created_at) VALUES (?, ?, ?, ?, ?)",
            (account["id"], body.name, body.description, json.dumps(body.steps), now_iso()))
    return {"id": cur.lastrowid, "name": body.name}


@router.put("/skills/{skill_id}")
def update_skill(skill_id: int, body: SkillIn, account: dict = CurrentAccount):
    """Perbarui skill milik akun sendiri (name/description/steps).
    Dipakai untuk memperkaya steps skill yang sudah ada TANPA mengubah
    id-nya (jangan hapus + buat ulang). 404 bila bukan milik akun."""
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM skills WHERE id = ? AND account_id = ?", (skill_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Skill tidak ditemukan")
        conn.execute(
            "UPDATE skills SET name = ?, description = ?, steps = ? WHERE id = ?",
            (body.name, body.description, json.dumps(body.steps), skill_id))
    return {"id": skill_id, "name": body.name}


@router.delete("/skills/{skill_id}")
def delete_skill(skill_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM skills WHERE id = ? AND account_id = ?", (skill_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Skill tidak ditemukan")
        conn.execute("DELETE FROM skills WHERE id = ?", (skill_id,))
    return {"deleted": skill_id}


@router.get("/tools")
def list_tools(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM tools WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
    return {"tools": rows}


def _run_version_cmd(cmd: list, timeout: int = 10) -> tuple[bool, str | None, str]:
    """Jalankan perintah --version singkat. Kembalikan
    (ditemukan, versi, detail). Jujur: tidak ditemukan = available False."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return False, None, f"perintah '{cmd[0]}' tidak ditemukan di container"
    except subprocess.TimeoutExpired:
        return False, None, f"perintah '{cmd[0]}' timeout setelah {timeout} dtk"
    except Exception as e:
        return False, None, f"gagal menjalankan '{cmd[0]}': {e}"
    out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    first = out.split("\n")[0].strip() if out else ""
    if proc.returncode != 0:
        return False, None, f"'{cmd[0]}' keluar dengan kode {proc.returncode}: {first[:200]}"
    return True, (first or None), first


@router.get("/tools/{tool_id}/check")
def check_tool(tool_id: int, account: dict = CurrentAccount):
    """Cek JUJUR apakah biner tool ini benar-benar ada di container.
    ffmpeg -> ffmpeg -version; Whisper -> import faster_whisper;
    Remotion -> node --version (Node adalah runtime Remotion);
    Blender -> blender --version (tidak terpasang = jawaban benar);
    muse-video / Muse-Canvas -> layanan remote, tidak bisa dicek lokal
    (available=false untuk cek lokal, JANGAN klaim available).
    Tool tidak ditemukan / milik akun lain -> 404."""
    with connect() as conn:
        tool = row_to_dict(conn.execute(
            "SELECT * FROM tools WHERE id = ? AND account_id = ?",
            (tool_id, account["id"])).fetchone())
    if not tool:
        raise HTTPException(status_code=404, detail="Tool tidak ditemukan")
    name = (tool.get("name") or "").strip().lower()
    base = {"tool_id": tool["id"], "name": tool.get("name")}
    if name in ("muse-video", "muse-canvas"):
        return {**base, "available": False, "version": None,
                "detail": "layanan remote — tidak bisa dicek lokal (tidak ada biner lokal)"}
    if name == "ffmpeg":
        ok, version, detail = _run_version_cmd(["ffmpeg", "-version"])
        return {**base, "available": ok, "version": version, "detail": detail}
    if name == "whisper":
        cmd = [sys.executable, "-c",
               "import faster_whisper, importlib.metadata as m; "
               "print(getattr(faster_whisper, '__version__', '') or m.version('faster-whisper'))"]
        ok, version, detail = _run_version_cmd(cmd)
        return {**base, "available": ok, "version": version,
                "detail": (f"faster-whisper {detail}" if ok else detail)}
    if name == "remotion":
        ok, version, detail = _run_version_cmd(["node", "--version"])
        if not ok:
            return {**base, "available": ok, "version": version, "detail": detail}
        # Render nyata 1 frame KaraokeShort (bukan sekadar Node ada):
        # proyek + font kanon + Chrome harus benar-benar jalan.
        from ..karaoke import check_remotion_render
        rok, rdetail = check_remotion_render()
        return {**base, "available": rok, "version": version,
                "detail": (f"Node.js {detail} — {rdetail}" if rok else rdetail)}
    if name == "blender":
        ok, version, detail = _run_version_cmd(["blender", "--version"])
        return {**base, "available": ok, "version": version, "detail": detail}
    if "piper" in name:
        # TTS (Piper) — provider TES 5 Des 2026: biner harus ada DAN
        # sintesis 1 baris contoh harus benar-benar jalan (bukan sekadar
        # --version). Cabang ini SEBELUM cabang "tts" generik di bawah
        # karena nama "TTS (Piper)" juga mengandung "tts".
        ok, version, detail = _run_version_cmd(["piper", "--version"])
        if not ok:
            return {**base, "available": False, "version": None, "detail": detail}
        from ..vo import check_piper_synthesis
        rok, rdetail = check_piper_synthesis()
        return {**base, "available": rok, "version": version, "detail": rdetail}
    if "tts" in name:
        # TTS (Shortwave): tidak ada provider TTS di container (biner
        # /opt/hatch/bin/tts x86-64 tidak jalan di host ARM64; belum ada
        # endpoint HTTP Shortwave / model TTS muse2api). available=False
        # yang jujur sampai ada jalur yang bekerja.
        return {**base, "available": False, "version": None,
                "detail": "tidak ada provider TTS di container — biner tts "
                          "(Shortwave, x86-64) tidak bisa jalan di host ARM64; "
                          "belum ada endpoint HTTP Shortwave atau model TTS "
                          "di muse2api"}
    return {**base, "available": False, "version": None,
            "detail": "tidak ada pemeriksa lokal untuk tool ini"}


class ToolIn(BaseModel):
    name: str
    kind: str = "other"
    detail: str = ""
    # Status JUJUR (4 Des 2026): 'available' default (perilaku lama);
    # 'unavailable' untuk tool yang record-nya ada tapi jalurnya belum
    # bekerja (mis. TTS Shortwave) — jangan klaim available.
    status: str = "available"


@router.post("/tools")
def create_tool(body: ToolIn, account: dict = CurrentAccount):
    if body.status not in ("available", "unavailable"):
        raise HTTPException(
            status_code=400,
            detail="status harus 'available' atau 'unavailable'")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO tools (account_id, name, kind, status, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (account["id"], body.name, body.kind, body.status, body.detail, now_iso()))
    return {"id": cur.lastrowid, "name": body.name}


@router.delete("/tools/{tool_id}")
def delete_tool(tool_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM tools WHERE id = ? AND account_id = ?", (tool_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Tool tidak ditemukan")
        conn.execute("DELETE FROM tools WHERE id = ?", (tool_id,))
    return {"deleted": tool_id}


def _assess_source_risk(source_url: str) -> tuple[str, bool]:
    """Risk disclosure for a skill/tool install link. Returns (note, reachable).
    The system never refuses on its own — it states the risk/problem and
    waits for the user's order."""
    import urllib.parse
    notes = []
    try:
        parsed = urllib.parse.urlparse(source_url)
    except Exception:
        return ("URL tidak bisa diparse.", False)
    if parsed.scheme == "http":
        notes.append("URL memakai http (tidak terenkripsi).")
    if not parsed.netloc:
        notes.append("URL tidak memiliki host yang valid.")
        return ("; ".join(notes), False)
    host = parsed.netloc.split(":")[0]
    if host.replace(".", "").isdigit():
        notes.append("Host adalah alamat IP langsung, bukan domain.")
    if any(w in source_url.lower() for w in ("free-money", "crack", "keygen", "nulled")):
        notes.append("URL mengandung kata yang sering dipakai situs berisiko.")
    reachable = True
    try:
        resp = httpx.head(source_url, timeout=8, follow_redirects=True)
        if resp.status_code >= 400:
            notes.append(f"Sumber mengembalikan HTTP {resp.status_code} (tidak dapat diakses).")
            reachable = False
    except Exception as e:
        notes.append(f"Sumber tidak dapat dijangkau: {e}")
        reachable = False
    if not notes:
        notes.append("Tidak ada risiko terdeteksi dari pemeriksaan dasar.")
    return ("; ".join(notes), reachable)


class InstallIn(BaseModel):
    name: str
    source_url: str
    proceed: bool = False


@router.post("/skills/install")
def install_skill(body: InstallIn, account: dict = CurrentAccount):
    """Install skill/tool via chatroom link. Risk is disclosed; if the source
    cannot be installed the problem is stated. Execution follows the user's
    order — there is no system refusal."""
    risk_note, reachable = _assess_source_risk(body.source_url)
    if not body.proceed:
        return {
            "status": "awaiting_user_order",
            "name": body.name, "source_url": body.source_url,
            "risk_note": risk_note, "reachable": reachable,
            "message": "Risiko di atas disampaikan. Kirim lagi dengan proceed=true untuk memasang, "
                       "atau batalkan — keputusan ada di tangan user.",
        }
    if not reachable:
        with connect() as conn:
            conn.execute(
                "INSERT INTO skill_installs (account_id, name, source_url, risk_note, status, installed_at) "
                "VALUES (?, ?, ?, ?, 'failed', ?)",
                (account["id"], body.name, body.source_url, risk_note, now_iso()))
        return {"status": "cannot_install", "name": body.name,
                "problem": risk_note,
                "message": "Tidak dapat diinstal — masalahnya seperti di atas. Perintah selanjutnya terserah user."}
    with connect() as conn:
        conn.execute(
            "INSERT INTO skill_installs (account_id, name, source_url, risk_note, status, installed_at) "
            "VALUES (?, ?, ?, ?, 'installed', ?)",
            (account["id"], body.name, body.source_url, risk_note, now_iso()))
        conn.execute(
            "INSERT INTO skills (account_id, name, description, steps, source_url, created_at) "
            "VALUES (?, ?, ?, '[]', ?, ?)",
            (account["id"], body.name, f"Dipelajari dari {body.source_url}.", body.source_url, now_iso()))
    return {"status": "installed", "name": body.name, "risk_note": risk_note}


@router.get("/skills/installs")
def list_installs(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM skill_installs WHERE account_id = ? ORDER BY id DESC",
            (account["id"],)).fetchall()]
    return {"installs": rows}
