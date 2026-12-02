"""Auth endpoints: email-code login + Google OAuth (graceful degradation)."""
import urllib.parse
from datetime import timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..auth import (
    REGISTRATION_MESSAGE,
    create_or_get_account,
    create_session,
    generate_code,
    get_current_account,
    is_email_allowed,
    log_activity,
    log_login,
    send_code_email,
)
from ..config import settings
from ..db import connect, now_iso, row_to_dict, utcnow

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RequestCodeIn(BaseModel):
    email: str


class VerifyCodeIn(BaseModel):
    email: str
    code: str


@router.get("/config")
def auth_config():
    return {
        "smtp_configured": settings.smtp_configured,
        "oauth_configured": settings.oauth_configured,
        "registration_contact": settings.registration_contact,
        "password_required": False,
        "direct_login_available": settings.temp_direct_login and bool(settings.owner_email),
    }


@router.post("/request-code")
def request_code(body: RequestCodeIn):
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Email tidak valid")
    code = generate_code()
    expires = (utcnow() + timedelta(minutes=settings.code_ttl_minutes)).isoformat()
    with connect() as conn:
        conn.execute(
            "INSERT INTO login_codes (email, code, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (email, code, expires, now_iso()),
        )
    sent = send_code_email(email, code)
    out = {
        "email": email,
        "smtp_configured": settings.smtp_configured,
        "sent": sent,
        "message": ("Kode dikirim ke email Anda." if sent
                    else "SMTP belum dikonfigurasi — kode tidak bisa dikirim. "
                         "Atur SMTP_HOST/SMTP_USER/SMTP_PASS terlebih dahulu."),
    }
    if settings.allow_dev_code:
        out["dev_code"] = code
    return out


@router.post("/verify-code")
def verify_code(body: VerifyCodeIn, request: Request):
    email = body.email.strip().lower()
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM login_codes WHERE email = ? AND code = ? AND used = 0 "
            "AND expires_at > ? ORDER BY id DESC LIMIT 1",
            (email, body.code.strip(), now_iso()),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=400, detail="Kode salah atau sudah kedaluwarsa")
        conn.execute("UPDATE login_codes SET used = 1 WHERE id = ?", (row["id"],))
    if not is_email_allowed(email):
        raise HTTPException(status_code=403, detail=REGISTRATION_MESSAGE)
    account = create_or_get_account(email)
    token = create_session(account["id"])
    log_login(account["id"], "email_code", request)
    log_activity(account["id"], "login", "Login via kode email")
    return {"token": token, "account": _public_account(account)}


def _public_account(account: dict) -> dict:
    return {"id": account["id"], "email": account["email"],
            "is_owner": bool(account["is_owner"]),
            "auto_accept": bool(account.get("auto_accept"))}


class DirectLoginIn(BaseModel):
    email: str


@router.post("/direct-login")
def direct_login(body: DirectLoginIn, request: Request):
    """TEMPORARY: direct login for the owner email only, without an email
    code. Active only while TEMP_DIRECT_LOGIN=1 and OWNER_EMAIL is set.
    Disable (remove the env var) once SMTP is configured."""
    if not settings.temp_direct_login or not settings.owner_email:
        raise HTTPException(status_code=404, detail="Tidak tersedia")
    email = body.email.strip().lower()
    if email != settings.owner_email or not is_email_allowed(email):
        raise HTTPException(status_code=403, detail=REGISTRATION_MESSAGE)
    account = create_or_get_account(email)
    token = create_session(account["id"])
    log_login(account["id"], "direct_login_temp", request)
    log_activity(account["id"], "login", "Login langsung sementara (tanpa kode email)")
    return {"token": token, "account": _public_account(account)}


@router.get("/me")
def me(account: dict = Depends(get_current_account)):
    return _public_account(account)


@router.post("/logout")
def logout(request: Request, account: dict = Depends(get_current_account)):
    auth = request.headers.get("authorization", "")
    token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
    if token:
        with connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    log_activity(account["id"], "logout", "Logout")
    return {"ok": True}


@router.post("/auto-accept")
def set_auto_accept(body: dict, account: dict = Depends(get_current_account)):
    """Keyword 'semua accept dan otomatis' toggles auto-accept for the account."""
    value = bool(body.get("auto_accept", True))
    with connect() as conn:
        conn.execute("UPDATE accounts SET auto_accept = ? WHERE id = ?",
                     (1 if value else 0, account["id"]))
    return {"auto_accept": value}


@router.get("/oauth/google")
def google_oauth_url():
    if not settings.oauth_configured:
        raise HTTPException(
            status_code=503,
            detail="Google OAuth belum dikonfigurasi — atur GOOGLE_CLIENT_ID dan GOOGLE_CLIENT_SECRET.",
        )
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.app_url.rstrip("/") + "/api/auth/oauth/google/callback",
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
        "prompt": "consent",
    }
    return {"auth_url": "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(params)}


@router.get("/oauth/google/callback")
async def google_oauth_callback(code: str, request: Request):
    if not settings.oauth_configured:
        raise HTTPException(status_code=503, detail="Google OAuth belum dikonfigurasi.")
    token_url = "https://oauth2.googleapis.com/token"
    data = {
        "code": code,
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "redirect_uri": settings.app_url.rstrip("/") + "/api/auth/oauth/google/callback",
        "grant_type": "authorization_code",
    }
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            tok = await client.post(token_url, data=data)
            tok.raise_for_status()
            access = tok.json().get("access_token")
            user = await client.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {access}"},
            )
            user.raise_for_status()
            email = user.json().get("email", "").lower()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"OAuth gagal: {e}")
    if not email:
        raise HTTPException(status_code=400, detail="Google tidak mengembalikan email.")
    if not is_email_allowed(email):
        raise HTTPException(status_code=403, detail=REGISTRATION_MESSAGE)
    account = create_or_get_account(email)
    token = create_session(account["id"])
    log_login(account["id"], "google_oauth", request)
    log_activity(account["id"], "login", "Login via Google OAuth")
    return {"token": token, "account": _public_account(account)}
