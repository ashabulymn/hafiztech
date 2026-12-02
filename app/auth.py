"""Auth: email-code login + Google OAuth (graceful when unconfigured).

- Invite-only: the first account ever created becomes the owner.
  After that, an email must be invited (or already be an account).
- Unlisted email after a correct code sees the registration-contact message.
- No password anywhere (blueprint §3).
- Multi-tenant: every request resolves to one account; routers filter by it.
"""
import secrets
import smtplib
from datetime import timedelta
from email.message import EmailMessage

from fastapi import Depends, HTTPException, Request

from .config import settings
from .db import connect, now_iso, row_to_dict, utcnow

REGISTRATION_MESSAGE = (
    "Silahkan registrasi dulu ke " + settings.registration_contact
)


def mask_secret(value: str | None) -> str | None:
    if not value:
        return None
    if len(value) <= 8:
        return "****"
    return value[:4] + "****" + value[-4:]


def generate_code() -> str:
    return f"{secrets.randbelow(900000) + 100000}"


def send_code_email(email: str, code: str) -> bool:
    """Send the login code. Returns False when SMTP is not configured."""
    if not settings.smtp_configured:
        return False
    msg = EmailMessage()
    msg["Subject"] = "Kode login HAFIZTECH"
    msg["From"] = settings.smtp_from
    msg["To"] = email
    msg.set_content(
        f"Kode login HAFIZTECH Anda: {code}\n\nKode berlaku 10 menit. "
        "Jangan bagikan kode ini ke siapa pun."
    )
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as s:
            if settings.smtp_use_tls:
                s.starttls()
            s.login(settings.smtp_user, settings.smtp_pass)
            s.send_message(msg)
        return True
    except Exception:
        return False


def get_account_by_email(email: str):
    with connect() as conn:
        return row_to_dict(
            conn.execute(
                "SELECT * FROM accounts WHERE email = ?", (email.lower(),)
            ).fetchone()
        )


def is_email_allowed(email: str) -> bool:
    """Owner, existing account, or invited email may log in."""
    email = email.lower()
    with connect() as conn:
        n_accounts = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        if n_accounts == 0:
            return True  # bootstrap: first account becomes owner
        if settings.owner_email and email == settings.owner_email:
            return True
        if conn.execute(
            "SELECT 1 FROM accounts WHERE email = ?", (email,)
        ).fetchone():
            return True
        if conn.execute(
            "SELECT 1 FROM invites WHERE email = ?", (email,)
        ).fetchone():
            return True
    return False


def create_or_get_account(email: str):
    email = email.lower()
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM accounts WHERE email = ?", (email,)
        ).fetchone()
        if row:
            return dict(row)
        n_accounts = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
        is_owner = 1 if n_accounts == 0 else 0
        if settings.owner_email and email == settings.owner_email:
            is_owner = 1
        cur = conn.execute(
            "INSERT INTO accounts (email, is_owner, created_at) VALUES (?, ?, ?)",
            (email, is_owner, now_iso()),
        )
        account_id = cur.lastrowid
        conn.execute(
            "INSERT OR IGNORE INTO global_settings (account_id, automation_global, leader_limits) "
            "VALUES (?, 1, '[]')",
            (account_id,),
        )
        conn.execute(
            "INSERT INTO invites (email, invited_by, created_at, used_at) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(email) DO UPDATE SET used_at = excluded.used_at",
            (email, account_id, now_iso(), now_iso()),
        )
        row = conn.execute(
            "SELECT * FROM accounts WHERE id = ?", (account_id,)
        ).fetchone()
        return dict(row)


def create_session(account_id: int) -> str:
    token = secrets.token_urlsafe(32)
    expires = (utcnow() + timedelta(days=settings.session_ttl_days)).isoformat()
    with connect() as conn:
        conn.execute(
            "INSERT INTO sessions (token, account_id, created_at, expires_at) "
            "VALUES (?, ?, ?, ?)",
            (token, account_id, now_iso(), expires),
        )
    return token


def log_activity(account_id: int, action: str, detail: str = "", conn=None):
    """conn may be passed when already inside a transaction (avoids a
    second connection deadlocking on the first's uncommitted write)."""
    if conn is not None:
        conn.execute(
            "INSERT INTO activity_log (account_id, at, action, detail) VALUES (?, ?, ?, ?)",
            (account_id, now_iso(), action, detail),
        )
        return
    with connect() as c:
        c.execute(
            "INSERT INTO activity_log (account_id, at, action, detail) VALUES (?, ?, ?, ?)",
            (account_id, now_iso(), action, detail),
        )


def log_login(account_id: int, method: str, request: Request, conn=None):
    if conn is not None:
        _log_login_inner(conn, account_id, method, request)
        return
    with connect() as c:
        _log_login_inner(c, account_id, method, request)


def _log_login_inner(conn, account_id: int, method: str, request: Request):
    conn.execute(
        "INSERT INTO login_history (account_id, at, method, ip, user_agent) "
        "VALUES (?, ?, ?, ?, ?)",
        (account_id, now_iso(), method,
         request.client.host if request.client else None,
         request.headers.get("user-agent", "")),
    )
    conn.execute(
        "UPDATE accounts SET last_login_at = ? WHERE id = ?",
        (now_iso(), account_id),
    )


def get_current_account(request: Request):
    auth = request.headers.get("authorization", "")
    token = None
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
    if not token:
        token = request.headers.get("x-session-token")
    if not token:
        raise HTTPException(status_code=401, detail="Login required")
    with connect() as conn:
        row = conn.execute(
            "SELECT a.* FROM sessions s JOIN accounts a ON a.id = s.account_id "
            "WHERE s.token = ? AND s.expires_at > ?",
            (token, now_iso()),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=401, detail="Session expired or invalid")
    return dict(row)


def require_owner(account: dict = Depends(get_current_account)):
    if not account.get("is_owner"):
        raise HTTPException(status_code=403, detail="Owner only")
    return account


CurrentAccount = Depends(get_current_account)
OwnerAccount = Depends(require_owner)
