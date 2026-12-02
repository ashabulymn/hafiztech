"""Owner Space: overview, Action Center, onboarding, global toggle,
user management + send-message, login/activity logs, system change log,
leader limits (global, in Action Center)."""
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import OwnerAccount, log_activity, require_owner
from ..db import LEADER_FORBIDDEN, connect, now_iso, row_to_dict, utcnow
from ..services import (
    DEFAULT_LEADER_RULES,
    get_account_leader_rules,
    inbox_message,
    project_readiness,
)

router = APIRouter(prefix="/api/owner", tags=["owner"])


def _project_progress(conn, project: dict) -> dict:
    from ..routers.projects import compute_checklist
    checklist = compute_checklist(conn, project)
    done = sum(1 for c in checklist if c["done"])
    readiness = project_readiness(conn, project)
    return {
        "id": project["id"], "name": project["name"],
        "status": project["status"],
        "automation_enabled": bool(project["automation_enabled"]),
        "progress": round(100 * done / max(len(checklist), 1)),
        "missing": [c["label"] for c in checklist if not c["done"]],
        "updated_at": project["created_at"],
        "readiness_score": readiness["score"],
        "ready": readiness["ready"],
    }


@router.get("/overview")
def overview(account: dict = Depends(require_owner)):
    with connect() as conn:
        projects = [dict(r) for r in conn.execute(
            "SELECT * FROM projects WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
        agents = conn.execute(
            "SELECT COUNT(*) FROM agents a JOIN projects p ON p.id = a.project_id "
            "WHERE p.account_id = ? AND a.status = 'active'", (account["id"],)).fetchone()[0]
        tasks_done = conn.execute(
            "SELECT COUNT(*) FROM tasks t JOIN projects p ON p.id = t.project_id "
            "WHERE p.account_id = ? AND t.status = 'done'", (account["id"],)).fetchone()[0]
        jobs = conn.execute(
            "SELECT COUNT(*) FROM schedules s JOIN projects p ON p.id = s.project_id "
            "WHERE p.account_id = ? AND s.enabled = 1", (account["id"],)).fetchone()[0]
        unread = conn.execute(
            "SELECT COUNT(*) FROM inbox_messages WHERE account_id = ? AND read_at IS NULL",
            (account["id"],)).fetchone()[0]
        stats = conn.execute(
            "SELECT COALESCE(SUM(views),0) views, COALESCE(SUM(likes),0) likes, "
            "COALESCE(SUM(posts),0) posts FROM content_stats cs "
            "JOIN projects p ON p.id = cs.project_id WHERE p.account_id = ?",
            (account["id"],)).fetchone()
        recent_posts = [dict(r) for r in conn.execute(
            "SELECT m.* FROM inbox_messages m WHERE m.account_id = ? "
            "AND m.body LIKE '%ter-posting%' ORDER BY m.id DESC LIMIT 5",
            (account["id"],)).fetchall()]
        project_views = [_project_progress(conn, p) for p in projects]
    return {
        "total_projects": len(projects),
        "active_agents": agents,
        "tasks_completed": tasks_done,
        "scheduled_jobs": jobs,
        "unread_messages": unread,
        "total_views": stats["views"], "total_likes": stats["likes"], "total_posts": stats["posts"],
        "projects": project_views,
        "recent_posts": recent_posts,
    }


# ---------------------------------------------------------------- action center
def _computed_actions(conn, account_id: int) -> list:
    actions = []
    # KOREKSI 3 Des 2026: aksi conn- hanya muncul bila token SUDAH
    # kedaluwarsa. Sebelumnya ambang "+3 hari" membuat aksi YouTube OAuth
    # (token habis tiap jam, di-refresh otomatis oleh tick) muncul TERUS
    # dan langsung muncul lagi sesudah resolve "VERIFIED" — persis keluhan
    # owner. Peringatan "segera habis" tetap ada di health Connection;
    # Action Center hanya berisi yang benar-benar butuh owner.
    expiring = conn.execute(
        "SELECT id, platform, account_name, expires_at FROM connections "
        "WHERE account_id = ? AND expires_at IS NOT NULL "
        "AND datetime(expires_at) <= datetime('now')",
        (account_id,)).fetchall()
    for e in expiring:
        actions.append({
            "id": f"conn-{e['id']}", "title": f"Koneksi {e['platform']} ({e['account_name']}) sudah kedaluwarsa {e['expires_at']}",
            "why": "Otomatisasi bisa gagal bila koneksi habis.",
            "project_id": None, "risk": "Otomatisasi berhenti",
            "steps": "Buka Connection > pilih platform > Reauth.",
            "deadline": e["expires_at"], "verify_method": "connection_active",
            "verify_ref": e["id"], "status": "open", "source": "computed",
        })
    failed = conn.execute(
        "SELECT s.id, s.name, s.project_id FROM schedules s JOIN projects p ON p.id = s.project_id "
        "WHERE p.account_id = ? AND s.last_status = 'failed'", (account_id,)).fetchall()
    for f in failed:
        actions.append({
            "id": f"sched-{f['id']}", "title": f"Jadwal '{f['name']}' gagal terakhir kali",
            "why": "Konten tidak terkirim sesuai jadwal.",
            "project_id": f["project_id"], "risk": "Konten tertunda",
            "steps": "Buka project > Scheduler > jalankan ulang / dry-run.",
            "deadline": None, "verify_method": "schedule_ok",
            "verify_ref": f["id"], "status": "open", "source": "computed",
        })
    conflicts = conn.execute(
        "SELECT r.id, r.bible_id, b.name FROM bible_rules r JOIN bibles b ON b.id = r.bible_id "
        "WHERE b.account_id = ? AND r.status = 'conflicted'", (account_id,)).fetchall()
    for c in conflicts:
        actions.append({
            "id": f"conflict-{c['id']}", "title": f"Aturan bible '{c['name']}' bertentangan",
            "why": "Aturan baru bertentangan dengan aturan lama — owner harus memilih mana yang menang.",
            "project_id": None, "risk": "Bible tidak konsisten",
            "steps": "Buka Bible > pilih aturan yang menang.",
            "deadline": None, "verify_method": "bible_no_conflict",
            "verify_ref": c["bible_id"], "status": "open", "source": "computed",
        })
    no_key = conn.execute(
        "SELECT id, name FROM providers WHERE account_id = ? AND (api_key IS NULL OR api_key = '')",
        (account_id,)).fetchall()
    for p in no_key:
        actions.append({
            "id": f"prov-{p['id']}", "title": f"Provider '{p['name']}' belum punya kunci",
            "why": "Model tidak bisa dipakai tanpa kunci.",
            "project_id": None, "risk": "Generate gagal",
            "steps": "Buka Provider > isi API key.",
            "deadline": None, "verify_method": "provider_key_set",
            "verify_ref": p["id"], "status": "open", "source": "computed",
        })
    return actions


def _not_expired(exp) -> bool:
    """True bila expires_at kosong atau masih di masa depan. Dipakai
    verifikasi koneksi — status 'connected' saja tidak cukup."""
    if not exp:
        return True
    try:
        dt = datetime.fromisoformat(str(exp))
    except Exception:
        return str(exp) >= now_iso()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt > utcnow()


def _verify(conn, method: str, ref, account_id: int) -> tuple:
    """Verifikasi dengan tes sungguhan terhadap state nyata. Mengembalikan
    (lolos, alasan): alasan jujur dipakai pesan NEEDS_ATTENTION. Bila
    method butuh ref tapi ref kosong (baris lama tanpa verify_ref),
    verifikasi GAGAL — jangan pernah memverifikasi ID yang salah."""
    if method == "connection_active":
        if not ref:
            return False, "tidak ada referensi verifikasi"
        row = conn.execute(
            "SELECT status, expires_at FROM connections WHERE id = ? AND account_id = ?",
            (ref, account_id)).fetchone()
        if not row:
            return False, "koneksi tidak ditemukan"
        if row["status"] != "connected":
            return False, f"koneksi berstatus {row['status']}"
        if not _not_expired(row["expires_at"]):
            return False, f"koneksi sudah kedaluwarsa ({row['expires_at']})"
        return True, "koneksi aktif dan belum kedaluwarsa"
    if method == "schedule_ok":
        if not ref:
            return False, "tidak ada referensi verifikasi"
        row = conn.execute(
            "SELECT last_status FROM schedules WHERE id = ?", (ref,)).fetchone()
        if not row:
            return False, "jadwal tidak ditemukan"
        return (row["last_status"] != "failed",
                "jadwal terakhir gagal" if row["last_status"] == "failed" else "jadwal OK")
    if method == "bible_no_conflict":
        if not ref:
            return False, "tidak ada referensi verifikasi"
        n = conn.execute(
            "SELECT COUNT(*) FROM bible_rules WHERE bible_id = ? AND status = 'conflicted'",
            (ref,)).fetchone()[0]
        return n == 0, (f"masih ada {n} aturan bertentangan" if n else "tidak ada konflik")
    if method == "provider_key_set":
        if not ref:
            return False, "tidak ada referensi verifikasi"
        row = conn.execute(
            "SELECT api_key FROM providers WHERE id = ? AND account_id = ?",
            (ref, account_id)).fetchone()
        if not row:
            return False, "provider tidak ditemukan"
        return bool(row["api_key"]), ("belum ada API key" if not row["api_key"] else "API key terisi")
    if method == "custom":
        return True, "verifikasi manual owner"
    return False, f"metode verifikasi tidak dikenal: {method}"


@router.get("/action-center")
def action_center(account: dict = Depends(require_owner)):
    with connect() as conn:
        stored = [dict(r) for r in conn.execute(
            "SELECT * FROM action_items WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
        for s in stored:
            s["source"] = "stored"
        actionable = [s for s in stored if s["status"] in ("open", "needs_attention")]
        verified = [s for s in stored if s["status"] == "verified"]
        items = _computed_actions(conn, account["id"]) + actionable
    return {"items": items, "verified": verified}


class ActionItemIn(BaseModel):
    title: str
    why: str = ""
    project_id: int | None = None
    risk: str = ""
    steps: str = ""
    deadline: str | None = None
    verify_method: str = "custom"
    verify_ref: str | None = None


@router.post("/action-center")
def create_action_item(body: ActionItemIn, account: dict = Depends(require_owner)):
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO action_items (account_id, title, why, project_id, risk, steps, deadline, verify_method, verify_ref, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)",
            (account["id"], body.title, body.why, body.project_id, body.risk,
             body.steps, body.deadline, body.verify_method, body.verify_ref, now_iso()),
        )
        log_activity(account["id"], "action_center_create",
                     f"Action dibuat: {body.title}", conn=conn)
        return {"id": cur.lastrowid, "status": "open"}


@router.delete("/action-center/{item_id}")
def cancel_action_item(item_id: int, account: dict = Depends(require_owner)):
    """Batalkan item STORED (owner). Item terhitung tidak bisa dihapus —
    mereka turunan dari kondisi; cara menghilangkannya adalah memperbaiki
    kondisi penyebabnya."""
    with connect() as conn:
        item = row_to_dict(conn.execute(
            "SELECT * FROM action_items WHERE id = ? AND account_id = ?",
            (item_id, account["id"])).fetchone())
        if not item:
            raise HTTPException(status_code=404, detail="Action item tidak ditemukan")
        if item["status"] in ("verified", "cancelled"):
            return {"id": item_id, "status": item["status"],
                    "message": f"Item sudah {item['status']}."}
        conn.execute(
            "UPDATE action_items SET status = 'cancelled', decided_at = ? WHERE id = ?",
            (now_iso(), item_id),
        )
        log_activity(account["id"], "action_center_cancel",
                     f"Action dibatalkan: {item['title']}", conn=conn)
    return {"id": item_id, "status": "cancelled"}


@router.post("/action-center/{item_id}/complete")
def complete_action_item(item_id: int, account: dict = Depends(require_owner)):
    """Mark complete -> AUTO-RETEST dengan verify method sungguhan (gaya
    ASY §11). Lolos -> VERIFIED + activity log; gagal -> NEEDS_ATTENTION +
    alasan jujur, item tetap terbuka. Ref yang dipakai adalah verify_ref
    item — bukan project_id atau id item."""
    with connect() as conn:
        item = row_to_dict(conn.execute(
            "SELECT * FROM action_items WHERE id = ? AND account_id = ?",
            (item_id, account["id"])).fetchone())
        if not item:
            raise HTTPException(status_code=404, detail="Action item tidak ditemukan")
        if item["status"] in ("verified", "cancelled"):
            return {"id": item_id, "status": item["status"],
                    "message": f"Item sudah {item['status']}."}
        ok, detail = _verify(conn, item["verify_method"],
                             item.get("verify_ref"), account["id"])
        status = "verified" if ok else "needs_attention"
        conn.execute(
            "UPDATE action_items SET status = ?, decided_at = ? WHERE id = ?",
            (status, now_iso(), item_id),
        )
        if ok:
            log_activity(account["id"], "action_center_verified",
                         f"Action terverifikasi: {item['title']} ({detail})", conn=conn)
    return {"id": item_id, "status": status, "detail": detail,
            "message": "VERIFIED — lolos retest." if ok else
                       f"NEEDS_ATTENTION — {detail}, item tetap terbuka."}


@router.post("/action-center/{item_id}/resolve")
def resolve_computed_action(item_id: str, account: dict = Depends(require_owner)):
    """Resolve a computed action by re-running its verification. Untuk
    conn-: bila koneksi OAuth kedaluwarsa, coba refresh token dulu, baru
    verifikasi ulang. Refresh gagal -> needs_attention + alasan jujur,
    aksi tetap terbuka."""
    kind, _, ref = item_id.partition("-")
    method = {"conn": "connection_active", "sched": "schedule_ok",
              "conflict": "bible_no_conflict", "prov": "provider_key_set"}.get(kind)
    if not method or not ref:
        raise HTTPException(status_code=404, detail="Action tidak ditemukan")
    try:
        ref_int = int(ref)
    except ValueError:
        raise HTTPException(status_code=404, detail="Action tidak ditemukan")
    if kind == "conflict":
        # KOREKSI 3 Des 2026: id item conflict-{rule_id} membawa ID ATURAN,
        # sedangkan verifikasi bible_no_conflict butuh ID BIBLE
        # (verify_ref di _computed_actions). Resolve lama memakai rule_id
        # sebagai bible_id — di DB segar kebetulan sama (keduanya 1) sehingga
        # tes lolos, tapi begitu ada bible/aturan lain, resolve memverifikasi
        # bible yang salah dan mengembalikan 'verified' palsu.
        with connect() as conn:
            row = conn.execute(
                "SELECT bible_id FROM bible_rules WHERE id = ?", (ref_int,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Action tidak ditemukan")
        ref_int = row[0]
    detail = ""
    if kind == "conn":
        with connect() as conn:
            row = row_to_dict(conn.execute(
                "SELECT * FROM connections WHERE id = ? AND account_id = ?",
                (ref_int, account["id"])).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
        if row.get("auth_method") == "oauth" and not _not_expired(row.get("expires_at")):
            try:
                from .resources import _youtube_refresh_tokens  # local import: avoid cycle
                _youtube_refresh_tokens(row)
                detail = "Token di-refresh, lalu diverifikasi ulang. "
            except Exception as e:
                return {"id": item_id, "verified": False, "status": "needs_attention",
                        "detail": f"Refresh token gagal: {getattr(e, 'detail', str(e))} — aksi tetap terbuka."}
    with connect() as conn:
        ok, reason = _verify(conn, method, ref_int, account["id"])
    if ok:
        with connect() as conn:
            log_activity(account["id"], "action_center_verified",
                         f"Computed action terverifikasi: {item_id}", conn=conn)
    return {"id": item_id, "verified": ok,
            "status": "verified" if ok else "needs_attention",
            "detail": detail + reason}


# ---------------------------------------------------------------- onboarding
ONBOARDING_STEPS = [
    ("setup_workspace", "Setup workspace", "Akun owner aktif."),
    ("connect_provider", "Connect first provider", "Minimal satu provider dengan kunci."),
    ("connect_platform", "Connect first platform", "Minimal satu koneksi platform."),
    ("create_project", "Create first project", "Minimal satu project dibuat."),
    ("assign_bible", "Assign bible to project", "Minimal satu bible di-assign ke project."),
    ("create_leader", "Leader active", "Leader otomatis dibuat saat project dibuat."),
    ("enable_automation", "Enable automation", "Minimal satu project dengan otomatisasi aktif."),
    ("test_model", "Test a model", "Minimal satu model lolos test."),
    ("invite_user", "Invite a user", "Undang email lain (opsional, bisa manual)."),
]


def _compute_onboarding(conn, account_id: int) -> list:
    def count(sql, *args):
        return conn.execute(sql, args).fetchone()[0]
    checks = {
        "setup_workspace": True,
        "connect_provider": count(
            "SELECT COUNT(*) FROM providers WHERE account_id = ? AND api_key IS NOT NULL AND api_key != ''",
            account_id) > 0,
        "connect_platform": count(
            "SELECT COUNT(*) FROM connections WHERE account_id = ?", account_id) > 0,
        "create_project": count(
            "SELECT COUNT(*) FROM projects WHERE account_id = ?", account_id) > 0,
        "assign_bible": count(
            "SELECT COUNT(*) FROM bible_assignments a JOIN bibles b ON b.id = a.bible_id "
            "WHERE b.account_id = ?", account_id) > 0,
        "create_leader": count(
            "SELECT COUNT(*) FROM agents a JOIN projects p ON p.id = a.project_id "
            "WHERE p.account_id = ? AND a.role = 'leader'", account_id) > 0,
        "enable_automation": count(
            "SELECT COUNT(*) FROM projects WHERE account_id = ? AND automation_enabled = 1",
            account_id) > 0,
        "test_model": count(
            "SELECT COUNT(*) FROM provider_models pm JOIN providers p ON p.id = pm.provider_id "
            "WHERE p.account_id = ? AND pm.last_test_ok = 1", account_id) > 0,
        "invite_user": count(
            "SELECT COUNT(*) FROM invites WHERE invited_by = ?", account_id) > 0,
    }
    manual = {r["step"]: bool(r["done"]) for r in conn.execute(
        "SELECT step, done FROM onboarding_state WHERE account_id = ?", (account_id,)).fetchall()}
    out = []
    for key, label, hint in ONBOARDING_STEPS:
        done = bool(checks.get(key)) or manual.get(key, False)
        out.append({"step": key, "label": label, "hint": hint,
                    "done": done, "manual": manual.get(key, False)})
    return out


@router.get("/onboarding")
def onboarding(account: dict = Depends(require_owner)):
    with connect() as conn:
        steps = _compute_onboarding(conn, account["id"])
    done = sum(1 for s in steps if s["done"])
    return {"steps": steps, "done": done, "total": len(steps)}


@router.post("/onboarding/{step}/done")
def onboarding_manual_done(step: str, account: dict = Depends(require_owner)):
    if step not in [s[0] for s in ONBOARDING_STEPS]:
        raise HTTPException(status_code=404, detail="Langkah tidak dikenal")
    with connect() as conn:
        conn.execute(
            "INSERT INTO onboarding_state (account_id, step, done, manual, updated_at) "
            "VALUES (?, ?, 1, 1, ?) ON CONFLICT(account_id, step) DO UPDATE SET done = 1, manual = 1, updated_at = excluded.updated_at",
            (account["id"], step, now_iso()),
        )
    return {"step": step, "done": True, "manual": True}


# ---------------------------------------------------------------- global toggle
@router.get("/global-toggle")
def get_global_toggle(account: dict = Depends(require_owner)):
    with connect() as conn:
        row = conn.execute(
            "SELECT automation_global FROM global_settings WHERE account_id = ?",
            (account["id"],)).fetchone()
    return {"automation_global": bool(row["automation_global"]) if row else True}


class GlobalToggleIn(BaseModel):
    enabled: bool
    confirm: bool = False


@router.post("/global-toggle")
def set_global_toggle(body: GlobalToggleIn, account: dict = Depends(require_owner)):
    """Global automation toggle — Owner Space only, DOUBLE confirmation."""
    if not body.confirm:
        return {"requires_double_confirm": True,
                "message": "Toggle global otomatisasi memerlukan konfirmasi ganda. Kirim lagi dengan confirm=true."}
    with connect() as conn:
        conn.execute(
            "INSERT INTO global_settings (account_id, automation_global, leader_limits) "
            "VALUES (?, ?, '[]') ON CONFLICT(account_id) DO UPDATE SET automation_global = excluded.automation_global",
            (account["id"], 1 if body.enabled else 0),
        )
        log_activity(account["id"], "global_toggle",
                     f"Global automation {'ON' if body.enabled else 'OFF'} (double-confirmed)",
                     conn=conn)
    return {"automation_global": body.enabled}


# ---------------------------------------------------------------- leader rules
class LeaderRulesIn(BaseModel):
    rules: list


@router.get("/leader-rules")
def get_leader_rules(account: dict = Depends(require_owner)):
    """Aturan tetap leader untuk akun ini. Bila belum ada yang disimpan,
    yang berlaku adalah aturan default (perintah owner 3 Des 2026)."""
    with connect() as conn:
        rules = get_account_leader_rules(conn, account["id"])
        row = conn.execute(
            "SELECT leader_rules FROM global_settings WHERE account_id = ?",
            (account["id"],)).fetchone()
    custom = bool(row and row["leader_rules"])
    return {"rules": rules, "custom": custom, "default": DEFAULT_LEADER_RULES}


@router.post("/leader-rules")
def set_leader_rules(body: LeaderRulesIn, account: dict = Depends(require_owner)):
    rules = [str(r).strip() for r in body.rules if str(r).strip()]
    with connect() as conn:
        conn.execute(
            "INSERT INTO global_settings (account_id, automation_global, leader_limits, leader_rules) "
            "VALUES (?, 1, '[]', ?) ON CONFLICT(account_id) DO UPDATE SET leader_rules = excluded.leader_rules",
            (account["id"], json.dumps(rules)),
        )
    return {"rules": rules}
@router.get("/leader-limits")
def get_leader_limits(account: dict = Depends(require_owner)):
    import json
    with connect() as conn:
        row = conn.execute(
            "SELECT leader_limits FROM global_settings WHERE account_id = ?",
            (account["id"],)).fetchone()
    limits = json.loads(row["leader_limits"]) if row and row["leader_limits"] else []
    return {"limits": limits, "forbidden_default": LEADER_FORBIDDEN}


class LeaderLimitsIn(BaseModel):
    limits: list


@router.post("/leader-limits")
def set_leader_limits(body: LeaderLimitsIn, account: dict = Depends(require_owner)):
    import json
    allowed = set(LEADER_FORBIDDEN) | {"delete_bible", "change_schedule", "spend_budget"}
    bad = [x for x in body.limits if x not in allowed]
    if bad:
        raise HTTPException(status_code=400, detail=f"Batas tidak dikenal: {bad}")
    with connect() as conn:
        conn.execute(
            "INSERT INTO global_settings (account_id, automation_global, leader_limits) "
            "VALUES (?, 1, ?) ON CONFLICT(account_id) DO UPDATE SET leader_limits = excluded.leader_limits",
            (account["id"], json.dumps(body.limits)),
        )
    return {"limits": body.limits}


# ---------------------------------------------------------------- users
@router.get("/users")
def list_users(account: dict = Depends(require_owner)):
    with connect() as conn:
        users = [dict(r) for r in conn.execute(
            "SELECT id, email, is_owner, created_at, last_login_at FROM accounts ORDER BY id"
        ).fetchall()]
        invites = [dict(r) for r in conn.execute(
            "SELECT * FROM invites ORDER BY id DESC").fetchall()]
    return {"users": users, "invites": invites}


class InviteIn(BaseModel):
    email: str


@router.post("/users/invite")
def invite_user(body: InviteIn, account: dict = Depends(require_owner)):
    email = body.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Email tidak valid")
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO invites (email, invited_by, created_at) VALUES (?, ?, ?)",
            (email, account["id"], now_iso()),
        )
        log_activity(account["id"], "invite_user", f"Invite {email}", conn=conn)
    return {"invited": email}


class SendMessageIn(BaseModel):
    body: str
    link_url: str | None = None
    button_label: str | None = None


@router.post("/users/{user_id}/message")
def send_message_to_user(user_id: int, body: SendMessageIn, account: dict = Depends(require_owner)):
    """Owner sends a message to a user: highlighted + popup until 'sudah'."""
    with connect() as conn:
        target = row_to_dict(conn.execute(
            "SELECT * FROM accounts WHERE id = ?", (user_id,)).fetchone())
        if not target:
            raise HTTPException(status_code=404, detail="User tidak ditemukan")
        cur = conn.execute(
            "INSERT INTO owner_messages (from_account_id, to_account_id, body, link_url, button_label, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (account["id"], user_id, body.body, body.link_url, body.button_label, now_iso()),
        )
        log_activity(account["id"], "send_user_message", f"Pesan ke {target['email']}", conn=conn)
    return {"id": cur.lastrowid, "to": target["email"]}


@router.get("/users/{user_id}/login-history")
def user_login_history(user_id: int, account: dict = Depends(require_owner)):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM login_history WHERE account_id = ? ORDER BY id DESC LIMIT 50",
            (user_id,)).fetchall()]
    return {"login_history": rows}


@router.get("/activity-log")
def activity_log(account: dict = Depends(require_owner)):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT al.*, a.email FROM activity_log al JOIN accounts a ON a.id = al.account_id "
            "ORDER BY al.id DESC LIMIT 100").fetchall()]
    return {"activity_log": rows}


@router.get("/login-log")
def login_log(account: dict = Depends(require_owner)):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT lh.*, a.email FROM login_history lh JOIN accounts a ON a.id = lh.account_id "
            "ORDER BY lh.id DESC LIMIT 100").fetchall()]
    return {"login_log": rows}


@router.get("/system-changes")
def system_changes(account: dict = Depends(require_owner)):
    """Log of changes made via the owner-only 'root' chatroom."""
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT sc.*, a.email FROM system_changes sc JOIN accounts a ON a.id = sc.account_id "
            "ORDER BY sc.id DESC LIMIT 100").fetchall()]
    return {"system_changes": rows}
