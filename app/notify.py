"""Notifikasi owner (6 Des 2026, perintah owner): pesan leader level
"urgent" diteruskan ke WhatsApp (GoWA) dan/atau email — bukan hanya
inbox di dalam aplikasi. Ini implementasi saran blueprint §15.2 yang
sudah disetujui 2 Des 2026.

Aturan keras:
- Forwarding TIDAK PERNAH melempar exception ke pemanggil: semua
  kegagalan ditangkap, dicatat di project_log, eksekusi lanjut.
- Forwarding TIDAK PERNAH jalan di dalam transaksi yang belum commit:
  inbox_message() dengan conn= hanya mengantre (notification_queue,
  satu transaksi dengan baris inbox-nya); antrean dikirim oleh
  flush_notification_queue() setelah commit (dipanggil di akhir
  leader_tick). Jalur conn=None (transaksi sendiri, sudah commit saat
  with connect() keluar) meneruskan langsung.
- Anti-spam: satu pesan urgent yang sama hanya dikirim sekali per
  24 jam per kanal (notification_log + body_hash), walau tick jalan
  tiap 5 menit. Dedup ini milik forwarding sendiri — jangan andalkan
  inbox_message_once.

Pengiriman WhatsApp memakai kontrak GoWA yang sudah terbukti di
rekap CF (penelusuran 13 Nov 2026): POST {base_url}/send/message,
HTTP Basic Auth, header X-Device-Id, body {"phone", "message"}.
Sukses: {"code": "SUCCESS", "results": {"message_id": ...}}.
"""
import base64
import hashlib
import smtplib
import time
from email.message import EmailMessage

import httpx

from .config import settings
from .db import connect, now_iso

DEFAULT_WHATSAPP_NUMBER = "6289655455661"
DEFAULT_GOWA_BASE_URL = "https://whatsapp.masyamin.biz.id"
DEDUP_WINDOW_HOURS = 24
QUEUE_MAX_AGE_HOURS = 24
WA_TIMEOUT = 20

SETTING_COLUMNS = (
    "forward_whatsapp", "forward_email", "notify_whatsapp_number",
    "gowa_base_url", "gowa_device_id", "gowa_username", "gowa_password",
)


def get_notification_settings(account_id: int) -> dict:
    """Setting notifikasi akun. Password TIDAK PERNAH dikembalikan —
    hanya boolean gowa_password_set."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if not row:
        return {"forward_whatsapp": False, "forward_email": False,
                "notify_whatsapp_number": DEFAULT_WHATSAPP_NUMBER,
                "gowa_base_url": DEFAULT_GOWA_BASE_URL,
                "gowa_device_id": "", "gowa_username": "",
                "gowa_password_set": False}
    d = dict(row)
    return {
        "forward_whatsapp": bool(d.get("forward_whatsapp")),
        "forward_email": bool(d.get("forward_email")),
        "notify_whatsapp_number": d.get("notify_whatsapp_number") or "",
        "gowa_base_url": d.get("gowa_base_url") or "",
        "gowa_device_id": d.get("gowa_device_id") or "",
        "gowa_username": d.get("gowa_username") or "",
        "gowa_password_set": bool(d.get("gowa_password")),
    }


def _get_full_settings(account_id: int) -> dict:
    """Setting lengkap termasuk password — HANYA untuk pengiriman
    internal, jangan pernah dikembalikan lewat API."""
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if not row:
        return {}
    d = dict(row)
    d["forward_whatsapp"] = bool(d.get("forward_whatsapp"))
    d["forward_email"] = bool(d.get("forward_email"))
    return d


def update_notification_settings(account_id: int, fields: dict) -> dict:
    """Simpan field yang diberikan (hanya kolom yang dikenal). Password
    kosong (None/'') berarti: jangan ubah yang sudah tersimpan."""
    updates = {}
    for col in SETTING_COLUMNS:
        if col not in fields:
            continue
        val = fields[col]
        if col in ("forward_whatsapp", "forward_email"):
            updates[col] = 1 if val else 0
        elif col == "gowa_password":
            if val:  # kosong = biarkan yang lama
                updates[col] = str(val)
        else:
            updates[col] = (str(val).strip() if val is not None else "")
    if not updates:
        return get_notification_settings(account_id)
    with connect() as conn:
        conn.execute(
            "UPDATE accounts SET " + ", ".join(f"{c} = ?" for c in updates)
            + " WHERE id = ?",
            (*updates.values(), account_id),
        )
    return get_notification_settings(account_id)


def _dedup_key(body: str) -> str:
    """Kunci stabil untuk dedup 24 jam (6 Des 2026, email juga nyampah):
    peringatan 'Koneksi X ... akan habis <jam>' memuat jam habis yang
    maju tiap refresh token — hash badan persis tidak pernah dedup,
    sehingga tiap tick (5 menit) mengirim email baru untuk koneksi yang
    sama. Yang stabil adalah nama platformnya; potong di situ."""
    if "akan habis" in (body or ""):
        return body.split(" (")[0]
    return body


def _body_hash(account_id: int, channel: str, body: str) -> str:
    return hashlib.sha256(
        f"{account_id}|{channel}|{_dedup_key(body)}".encode("utf-8")).hexdigest()


def _already_sent(account_id: int, channel: str, body: str) -> bool:
    h = _body_hash(account_id, channel, body)
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM notification_log WHERE account_id = ? AND channel = ? "
            "AND body_hash = ? AND sent_at >= datetime('now', ?)",
            (account_id, channel, h, f"-{DEDUP_WINDOW_HOURS} hours")).fetchone()
    return bool(row)


def _record_sent(account_id: int, channel: str, body: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO notification_log (account_id, channel, body_hash, sent_at) "
            "VALUES (?, ?, ?, ?)",
            (account_id, channel, _body_hash(account_id, channel, body), now_iso()),
        )


def _log_failure(project_id, detail: str) -> None:
    """Kegagalan forwarding tercatat di Log project — best-effort,
    tidak pernah melempar."""
    if not project_id:
        return
    try:
        with connect() as conn:
            conn.execute(
                "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
                (project_id, now_iso(), "notification",
                 f"Notifikasi owner gagal: {detail}"),
            )
    except Exception:
        pass


def send_whatsapp_message(cfg: dict, phone: str, message: str) -> tuple[bool, str]:
    """Kirim satu pesan WhatsApp via GoWA. cfg = setting lengkap
    (gowa_base_url/device_id/username/password). Mengembalikan
    (ok, detail) — tidak pernah melempar."""
    base = (cfg.get("gowa_base_url") or "").rstrip("/")
    device_id = cfg.get("gowa_device_id") or ""
    username = cfg.get("gowa_username") or ""
    password = cfg.get("gowa_password") or ""
    if not base or not device_id or not username or not password:
        return False, "GoWA belum dikonfigurasi"
    if not phone:
        return False, "Nomor WhatsApp belum diisi"
    try:
        resp = httpx.post(
            base + "/send/message",
            auth=httpx.BasicAuth(username, password),
            headers={"X-Device-Id": device_id},
            json={"phone": phone, "message": message},
            timeout=WA_TIMEOUT,
        )
    except Exception as e:
        return False, f"GoWA tidak terjangkau: {e}"
    if resp.status_code != 200:
        return False, f"GoWA HTTP {resp.status_code}: {(resp.text or '')[:200]}"
    try:
        data = resp.json()
    except Exception:
        return False, "GoWA mengembalikan jawaban bukan JSON"
    if isinstance(data, dict) and data.get("code") == "SUCCESS":
        mid = (data.get("results") or {}).get("message_id", "")
        return True, f"terkirim (message_id {mid})" if mid else "terkirim"
    return False, f"GoWA menolak: {str(data)[:200]}"


def send_email_notification(to_email: str, subject: str, body: str) -> tuple[bool, str]:
    """Kirim satu email via SMTP yang sudah ada (pola send_code_email
    di app/auth.py). Mengembalikan (ok, detail) — tidak pernah melempar."""
    if not settings.smtp_configured:
        return False, "SMTP belum dikonfigurasi"
    if not to_email:
        return False, "Email penerima belum diisi"
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from
    msg["To"] = to_email
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as s:
            if settings.smtp_use_tls:
                s.starttls()
            s.login(settings.smtp_user, settings.smtp_pass)
            s.send_message(msg)
        return True, "terkirim"
    except Exception as e:
        return False, f"SMTP gagal: {e}"


def _wa_text(body: str, link_url: str | None) -> str:
    text = "[HAFIZTECH] Butuh tindakan owner\n\n" + body.strip()
    if link_url:
        text += f"\n\n{link_url}"
    return text


def _email_subject(body: str) -> str:
    one_line = " ".join(body.strip().split())
    return "[HAFIZTECH] Butuh tindakan owner — " + (
        one_line[:80] + ("…" if len(one_line) > 80 else ""))


def forward_urgent(account_id: int, project_id, body: str,
                   link_url: str | None = None) -> dict:
    """Teruskan satu pesan urgent ke kanal yang aktif. TIDAK PERNAH
    melempar. Mengembalikan hasil per kanal, mis.
    {"whatsapp": {"sent": True, "detail": ...}, "email": {...}} —
    kanal yang tidak aktif/absen tidak ada di hasil."""
    results = {}
    try:
        cfg = _get_full_settings(account_id)
    except Exception as e:
        _log_failure(project_id, f"tidak bisa membaca setting notifikasi: {e}")
        return results
    if not cfg:
        return results
    # --- WhatsApp ---
    if cfg.get("forward_whatsapp"):
        if _already_sent(account_id, "whatsapp", body):
            results["whatsapp"] = {"sent": False, "detail": "sudah dikirim <24 jam — dedup"}
        else:
            phone = cfg.get("notify_whatsapp_number") or DEFAULT_WHATSAPP_NUMBER
            ok, detail = send_whatsapp_message(cfg, phone, _wa_text(body, link_url))
            results["whatsapp"] = {"sent": ok, "detail": detail}
            if ok:
                _record_sent(account_id, "whatsapp", body)
            else:
                _log_failure(project_id, f"WhatsApp: {detail}")
    # --- Email ---
    if cfg.get("forward_email"):
        if _already_sent(account_id, "email", body):
            results["email"] = {"sent": False, "detail": "sudah dikirim <24 jam — dedup"}
        else:
            to_email = cfg.get("email") or ""
            ok, detail = send_email_notification(
                to_email, _email_subject(body),
                _wa_text(body, link_url))
            results["email"] = {"sent": ok, "detail": detail}
            if ok:
                _record_sent(account_id, "email", body)
            else:
                _log_failure(project_id, f"Email: {detail}")
    return results


def queue_notification(account_id: int, project_id, body: str,
                       link_url: str | None = None, conn=None) -> None:
    """Antrekan forwarding urgent — dipakai inbox_message() saat dipanggil
    dengan conn= (di dalam transaksi pemanggil): baris antrean commit/
    rollback BERSAMA baris inbox-nya. Bila conn None, buka koneksi sendiri."""
    if conn is not None:
        conn.execute(
            "INSERT INTO notification_queue (account_id, project_id, body, link_url, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (account_id, project_id, body, link_url, now_iso()),
        )
        return
    with connect() as c:
        c.execute(
            "INSERT INTO notification_queue (account_id, project_id, body, link_url, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (account_id, project_id, body, link_url, now_iso()),
        )


def flush_notification_queue(limit: int = 20) -> dict:
    """Kirim antrean forwarding (dipanggil di akhir leader_tick, setelah
    semua transaksi tick commit). Baris yang terkirim dihapus; yang gagal
    dipertahankan untuk percobaan berikutnya (maks 24 jam) lalu dibuang.
    TIDAK PERNAH melempar."""
    out = {"sent": 0, "failed": 0, "dropped": 0}
    try:
        with connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM notification_queue ORDER BY id LIMIT ?",
                (limit,)).fetchall()]
    except Exception:
        return out
    for row in rows:
        try:
            results = forward_urgent(row["account_id"], row["project_id"],
                                     row["body"], row["link_url"])
        except Exception:
            results = {}
        sent_any = any(r.get("sent") for r in results.values())
        # Kanal yang aktif tapi gagal = gagal; tidak ada kanal aktif =
        # tidak ada yang bisa dikirim — buang (bukan antre selamanya).
        active_failed = any(
            (not r.get("sent")) and "dedup" not in str(r.get("detail", ""))
            for r in results.values())
        drop_stale = False
        try:
            with connect() as conn:
                if sent_any and not active_failed:
                    conn.execute("DELETE FROM notification_queue WHERE id = ?",
                                 (row["id"],))
                    # 6 Des 2026, pangkas spam Pesan: notifikasi yang
                    # sudah sampai lewat kanal aktif tidak perlu juga
                    # duduk di Pesan — hapus salinan inbox-nya (yang
                    # dibuat bersama antrean ini). Bila pengiriman
                    # gagal / tidak ada kanal aktif, salinan inbox
                    # tetap ada sebagai fallback.
                    conn.execute(
                        "DELETE FROM inbox_messages WHERE id = ("
                        "SELECT id FROM inbox_messages WHERE account_id = ? "
                        "AND project_id IS ? AND body = ? "
                        "ORDER BY id DESC LIMIT 1)",
                        (row["account_id"], row["project_id"], row["body"]))
                    out["sent"] += 1
                elif active_failed:
                    age_old = conn.execute(
                        "SELECT id FROM notification_queue WHERE id = ? "
                        "AND created_at < datetime('now', ?)",
                        (row["id"], f"-{QUEUE_MAX_AGE_HOURS} hours")).fetchone()
                    if age_old:
                        conn.execute("DELETE FROM notification_queue WHERE id = ?",
                                     (row["id"],))
                        out["dropped"] += 1
                        drop_stale = True
                    else:
                        out["failed"] += 1
                else:
                    # Tidak ada kanal aktif (atau hanya dedup): buang.
                    conn.execute("DELETE FROM notification_queue WHERE id = ?",
                                 (row["id"],))
                    out["dropped"] += 1
        except Exception:
            pass
        # Catatan kegagalan ditulis SETELAH transaksi hapus commit —
        # helper log membuka koneksi sendiri, tidak boleh dipanggil
        # selagi transaksi tulis masih terbuka (deadlock SQLite).
        if drop_stale:
            _log_failure(row["project_id"],
                         "Antrean notifikasi dibuang setelah 24 jam gagal terkirim.")
    return out


# Uji cepat manual (bukan tes otomatis): python -m app.notify
if __name__ == "__main__":
    import sys
    print("notify module OK; settings columns:", ", ".join(SETTING_COLUMNS))
    print("defaults:", DEFAULT_WHATSAPP_NUMBER, DEFAULT_GOWA_BASE_URL)
