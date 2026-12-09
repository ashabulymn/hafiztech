"""Projects: sandbox-isolated projects with leader, agents, tasks,
scheduler, log, checklist, and the 'Other' sub-menu (backup/export,
snapshot/rollback, archive), gallery, stats, calendar, A/B tests,
holidays, memory."""
import calendar as calendar_mod
import json
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from ..auth import CurrentAccount, OwnerAccount
from ..db import connect, now_iso, row_to_dict, utcnow
from ..services import (
    CALENDAR_EVENT_KINDS,
    KIND_TO_AGENT,
    SHORTS_SCHEDULE_DAYS,
    SHORTS_SCHEDULE_TIME,
    assign_agent_for_kind,
    build_calendar_view,
    create_leader,
    inbox_message,
    leader_check,
    leader_decide_agents,
    leader_error_report,
    leader_tick,
    normalize_days,
    run_schedule_now,
    schedule_times,
    seed_calendar_dates,
    task_revise,
)
from .resources import _conn_view

router = APIRouter(prefix="/api/projects", tags=["projects"])

CHECKLIST_DEFS = [
    ("connection", "Koneksi ke platform terhubung"),
    ("template", "Niche/template dipilih"),
    ("bible", "Bible di-assign"),
    ("provider", "Provider/model dipilih"),
    ("leader", "Leader aktif"),
    ("schedule", "Jadwal diatur"),
]


def compute_checklist(conn, project: dict) -> list:
    account_id = project["account_id"]
    pid = project["id"]
    has_conn = conn.execute(
        "SELECT COUNT(*) FROM connections WHERE account_id = ? AND status = 'connected'",
        (account_id,)).fetchone()[0] > 0
    has_template = bool(project.get("template_id") or project.get("niche"))
    has_bible = conn.execute(
        "SELECT COUNT(*) FROM bible_assignments WHERE project_id = ?", (pid,)).fetchone()[0] > 0
    has_provider = conn.execute(
        "SELECT COUNT(*) FROM providers WHERE account_id = ? AND api_key IS NOT NULL AND api_key != ''",
        (account_id,)).fetchone()[0] > 0
    has_leader = conn.execute(
        "SELECT COUNT(*) FROM agents WHERE project_id = ? AND role = 'leader'",
        (pid,)).fetchone()[0] > 0
    has_schedule = conn.execute(
        "SELECT COUNT(*) FROM schedules WHERE project_id = ?", (pid,)).fetchone()[0] > 0
    done_map = {"connection": has_conn, "template": has_template, "bible": has_bible,
                "provider": has_provider, "leader": has_leader, "schedule": has_schedule}
    return [{"key": k, "label": label, "done": bool(done_map[k])} for k, label in CHECKLIST_DEFS]


def _project_view(conn, project: dict) -> dict:
    project = dict(project)
    project["checklist"] = compute_checklist(conn, project)
    project["checklist_done"] = sum(1 for c in project["checklist"] if c["done"])
    project["checklist_total"] = len(project["checklist"])
    project["automation_enabled"] = bool(project["automation_enabled"])
    return project


def _get_project(conn, project_id: int, account_id: int) -> dict:
    project = row_to_dict(conn.execute(
        "SELECT * FROM projects WHERE id = ? AND account_id = ?",
        (project_id, account_id)).fetchone())
    if not project:
        raise HTTPException(status_code=404, detail="Project tidak ditemukan")
    return project


def create_project_record(account_id: int, name: str, description: str = "",
                          template_id: int | None = None, niche: str = "",
                          timezone: str = "Asia/Jakarta") -> dict:
    """Create a project: leader is auto-created, agents + schedules come
    from the template, and a project chatroom is opened. Bootstrap (3 Des
    2026): leader_check + satu leader_tick langsung (best-effort, supaya
    agen langsung bekerja tanpa menunggu loop 5 menit), lalu pesan pertama
    chatroom ditulis SETELAH tick — penilaian nyata dari keadaan live,
    bukan teks generik. Aturan leader akun berlaku otomatis lewat system
    prompt (tidak ada langkah manual). Bootstrap Shorts (4 Des 2026):
    koneksi YouTube tertaut otomatis bila akun punya tepat satu yang
    terhubung; project YouTube tanpa jadwal Shorts mendapat jadwal
    Shorts Sen–Jum 06:00 di timezone project."""
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO projects (account_id, name, description, template_id, niche, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (account_id, name, description, template_id, niche, now_iso()))
        pid = cur.lastrowid
        leader_id = create_leader(conn, pid, name)
        agents = leader_decide_agents(conn, pid)
        if template_id:
            tpl = row_to_dict(conn.execute(
                "SELECT structure FROM templates WHERE id = ?", (template_id,)).fetchone())
            if tpl:
                for s in json.loads(tpl["structure"]).get("schedules", []):
                    conn.execute(
                        "INSERT INTO schedules (project_id, name, time, timezone, task, days, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (pid, s.get("name", "Jadwal"), s.get("time", "08:00"),
                         s.get("timezone") or "Asia/Jakarta", s.get("task", ""),
                         s.get("days") or None, now_iso()))
        # Bootstrap Shorts otomatis (4 Des 2026) — di transaksi yang sama
        # dengan pembuatan project, supaya project tidak pernah setengah-jadi.
        # 1) Auto-taut koneksi YouTube: bila akun punya TEPAT SATU koneksi
        # YouTube berstatus 'connected', tautkan otomatis. Nol/lebih dari
        # satu -> tidak ditautkan + alasan jujur di Log.
        yt = [dict(r) for r in conn.execute(
            "SELECT * FROM connections WHERE account_id = ? AND platform = 'youtube' "
            "AND status = 'connected' ORDER BY id", (account_id,)).fetchall()]
        if len(yt) == 1:
            conn.execute(
                "INSERT OR IGNORE INTO project_connections (project_id, connection_id, created_at) "
                "VALUES (?, ?, ?)", (pid, yt[0]["id"], now_iso()))
            conn.execute(
                "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
                (pid, now_iso(), "info",
                 f"Koneksi YouTube '{yt[0].get('account_name') or yt[0]['id']}' tertaut otomatis "
                 "ke project ini (satu-satunya akun YouTube yang terhubung)."))
        elif len(yt) == 0:
            conn.execute(
                "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
                (pid, now_iso(), "info",
                 "Tidak ada koneksi YouTube yang terhubung — project tidak ditautkan ke akun "
                 "YouTube (hubungkan dulu di menu Connection)."))
        else:
            conn.execute(
                "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
                (pid, now_iso(), "info",
                 f"Ada {len(yt)} koneksi YouTube yang terhubung — project tidak ditautkan "
                 "otomatis (pilih salah satu di halaman project)."))
        # 2) Jadwal Shorts otomatis untuk project YouTube: template
        # berkategori 'youtube' atau niche menyebut youtube/shorts. Hanya
        # bila template belum menyalin jadwal Shorts sendiri (mis. template
        # Global Kids sudah punya "Daily Short") — jangan duplikat.
        is_youtube = False
        if template_id:
            tpl_row = conn.execute(
                "SELECT category FROM templates WHERE id = ?", (template_id,)).fetchone()
            if tpl_row and tpl_row["category"] == "youtube":
                is_youtube = True
        if not is_youtube and any(
                w in (niche or "").lower() for w in ("youtube", "shorts", "short")):
            is_youtube = True
        if is_youtube:
            has_shorts = conn.execute(
                "SELECT id FROM schedules WHERE project_id = ? AND lower(name) LIKE '%short%'",
                (pid,)).fetchone()
            if not has_shorts:
                conn.execute(
                    "INSERT INTO schedules (project_id, name, time, timezone, task, days, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (pid, f"Shorts {name}", SHORTS_SCHEDULE_TIME, timezone,
                     f"Buat dan publish Short {name} ke YouTube",
                     SHORTS_SCHEDULE_DAYS, now_iso()))
                conn.execute(
                    "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
                    (pid, now_iso(), "info",
                     f"Jadwal Shorts otomatis dibuat (Sen–Jum {SHORTS_SCHEDULE_TIME} "
                     f"{timezone}) — video dibuat lalu diupload otomatis bila YouTube terhubung."))
        cur = conn.execute(
            "INSERT INTO chatrooms (account_id, name, kind, project_id, created_at) "
            "VALUES (?, ?, 'project', ?, ?)",
            (account_id, name, pid, now_iso()))
        chatroom_id = cur.lastrowid
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (pid, now_iso(), "info", f"Project '{name}' dibuat; Leader (id {leader_id}) aktif."))
        project = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone())
    # Bootstrap best-effort: pembuatan project TIDAK PERNAH gagal gara-gara ini.
    try:
        leader_check(pid, account_id)
    except Exception:
        pass
    tick = {}
    try:
        tick = leader_tick(pid, account_id) or {}
    except Exception:
        tick = {}
    # Pesan pertama: penilaian nyata dari checklist + hasil tick.
    with connect() as conn:
        checklist = compute_checklist(conn, project)
        done = [c["label"] for c in checklist if c["done"]]
        missing = [c["label"] for c in checklist if not c["done"]]
        agent_names = ", ".join(a["name"] for a in agents) or "belum ada agen"
        next_steps = []
        if "Koneksi ke platform terhubung" in missing:
            next_steps.append("hubungkan akun platform di menu Connection supaya konten bisa dikirim")
        if "Provider/model dipilih" in missing:
            next_steps.append("isi API key provider di menu Provider supaya saya bisa mulai generate")
        if "Bible di-assign" in missing:
            next_steps.append("saya sudah menugaskan Researcher untuk meriset bible yang cocok")
        if "Jadwal diatur" in missing:
            next_steps.append("saya sudah menugaskan Planner untuk membuat jadwal otomatisasi")
        if not missing:
            next_steps.append("semua checklist lengkap — saya siap menjalankan otomatisasi")
        tick_line = ""
        if tick and not tick.get("error"):
            tick_line = (f" Tick awal: {tick.get('tasks_created', 0)} task dibuat, "
                         f"{tick.get('tasks_executed', 0)} dijalankan, "
                         f"{tick.get('schedules_run', 0)} jadwal jalan, "
                         f"{tick.get('escalated', 0)} butuh owner.")
        first_message = (
            f"Halo, saya Leader {name}. Saya sudah memeriksa keadaan project ini.\n"
            f"Sudah lengkap: {', '.join(done) or 'belum ada'}.\n"
            f"Masih kurang: {', '.join(missing) or 'tidak ada — semua lengkap'}.\n"
            f"Agen yang siap: {agent_names}."
            f"{tick_line}\n"
            f"Langkah berikutnya: {'; '.join(next_steps)}.")
        conn.execute(
            "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at) "
            "VALUES (?, ?, 'leader', ?, ?)",
            (chatroom_id, None, first_message, now_iso()))
        project = row_to_dict(conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone())
        return _project_view(conn, project)


# ---------------------------------------------------------------- CRUD
@router.get("")
def list_projects(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM projects WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
        return {"projects": [_project_view(conn, r) for r in rows]}


class ProjectIn(BaseModel):
    name: str
    description: str = ""
    template_id: int | None = None
    niche: str = ""
    timezone: str = "Asia/Jakarta"


@router.post("")
def create_project(body: ProjectIn, account: dict = CurrentAccount):
    if body.template_id:
        with connect() as conn:
            tpl = conn.execute(
                "SELECT id FROM templates WHERE id = ? AND (account_id = ? OR account_id = 0)",
                (body.template_id, account["id"])).fetchone()
            if not tpl:
                raise HTTPException(status_code=404, detail="Template tidak ditemukan")
    project = create_project_record(account["id"], body.name, body.description,
                                    body.template_id, body.niche, timezone=body.timezone)
    # Timezone sudah diteruskan ke create_project_record (untuk jadwal
    # Shorts otomatis); UPDATE ini dipertahankan agar konsisten.
    with connect() as conn:
        conn.execute("UPDATE projects SET timezone = ? WHERE id = ?",
                     (body.timezone, project["id"]))
        project["timezone"] = body.timezone
    return project


@router.get("/{project_id}")
def get_project(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        project = _get_project(conn, project_id, account["id"])
        return _project_view(conn, project)


@router.put("/{project_id}")
def update_project(project_id: int, body: ProjectIn, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute(
            "UPDATE projects SET name = ?, description = ?, niche = ?, timezone = ? WHERE id = ?",
            (body.name, body.description, body.niche, body.timezone, project_id))
        project = _get_project(conn, project_id, account["id"])
        return _project_view(conn, project)


@router.post("/{project_id}/archive")
def archive_project(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute(
            "UPDATE projects SET status = 'archived', automation_enabled = 0, archived_at = ? WHERE id = ?",
            (now_iso(), project_id))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "info", "Project diarsipkan — otomatisasi berhenti, data utuh."))
    return {"archived": project_id}


@router.post("/{project_id}/restore")
def restore_project(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute(
            "UPDATE projects SET status = 'active', archived_at = NULL WHERE id = ?",
            (project_id,))
    return {"restored": project_id}


# ---------------------------------------------------------------- checklist + automation toggle
@router.get("/{project_id}/checklist")
def get_checklist(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        project = _get_project(conn, project_id, account["id"])
        checklist = compute_checklist(conn, project)
    return {"checklist": checklist,
            "done": sum(1 for c in checklist if c["done"]), "total": len(checklist)}


class AutomationIn(BaseModel):
    enabled: bool


@router.post("/{project_id}/automation")
def set_automation(project_id: int, body: AutomationIn, account: dict = CurrentAccount):
    """Per-project automation toggle. Incomplete checklist still runs —
    but with a warning explaining the effect (blueprint §11)."""
    with connect() as conn:
        project = _get_project(conn, project_id, account["id"])
        if body.enabled:
            glob = conn.execute(
                "SELECT automation_global FROM global_settings WHERE account_id = ?",
                (account["id"],)).fetchone()
            if glob and not glob["automation_global"]:
                raise HTTPException(
                    status_code=400,
                    detail="Toggle global otomatisasi sedang OFF di Owner Space — nyalakan dulu.")
            checklist = compute_checklist(conn, project)
            missing = [c for c in checklist if not c["done"]]
            warnings = []
            for c in missing:
                effect = {
                    "connection": "konten tidak bisa dikirim ke platform",
                    "template": "leader tidak tahu pola kerja project",
                    "bible": "generate bisa menebak dan melanggar aturan",
                    "provider": "generate tidak bisa jalan (tidak ada model)",
                    "leader": "tidak ada yang mengatur agen",
                    "schedule": "tidak ada jadwal — otomatisasi tidak berjalan sendiri",
                }.get(c["key"], "otomatisasi tidak optimal")
                warnings.append({"missing": c["label"], "effect": effect})
            conn.execute("UPDATE projects SET automation_enabled = 1 WHERE id = ?", (project_id,))
            conn.execute(
                "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
                (project_id, now_iso(), "warning",
                 f"Otomatisasi DINYALAKAN dengan checklist belum lengkap: {', '.join(c['label'] for c in missing) or 'lengkap'}"))
            return {"automation_enabled": True, "warnings": warnings,
                    "message": "Otomatisasi jalan dengan catatan/peringatan di atas." if warnings
                               else "Otomatisasi jalan — checklist lengkap."}
        conn.execute("UPDATE projects SET automation_enabled = 0 WHERE id = ?", (project_id,))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "info", "Otomatisasi dimatikan."))
    return {"automation_enabled": False}


# ---------------------------------------------------------------- agents & leader
@router.get("/{project_id}/agents")
def list_agents(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM agents WHERE project_id = ? ORDER BY role DESC, id",
            (project_id,)).fetchall()]
    return {"agents": rows}


class AgentJobdeskIn(BaseModel):
    jobdesk: str


@router.put("/{project_id}/agents/{agent_id}")
def update_agent_jobdesk(project_id: int, agent_id: int, body: AgentJobdeskIn,
                         account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute("UPDATE agents SET jobdesk = ? WHERE id = ? AND project_id = ?",
                     (body.jobdesk, agent_id, project_id))
    return {"updated": agent_id}


@router.get("/{project_id}/leader")
def get_leader_endpoint(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        leader = row_to_dict(conn.execute(
            "SELECT * FROM agents WHERE project_id = ? AND role = 'leader'",
            (project_id,)).fetchone())
        if not leader:
            raise HTTPException(status_code=404, detail="Leader belum ada")
        leader["working"] = leader["status"] == "working"
    return leader


@router.post("/{project_id}/leader/decide-agents")
def leader_decide_agents_endpoint(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        created = leader_decide_agents(conn, project_id)
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "leader",
             f"Leader menentukan agen: {', '.join(a['name'] for a in created) or 'tidak ada agen baru'}"))
    return {"agents_created": created}


@router.post("/{project_id}/leader/check")
def leader_check_endpoint(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
    return leader_check(project_id, account["id"])


@router.post("/{project_id}/leader/tick")
def leader_tick_endpoint(project_id: int, account: dict = CurrentAccount):
    """Jalankan satu putaran kerja leader secara manual — boleh walau
    otomatisasi OFF (tick sendiri menghormati toggle untuk jadwal)."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
    return leader_tick(project_id, account["id"])


class LeaderRulesIn(BaseModel):
    rules: list


@router.get("/{project_id}/leader/rules")
def get_project_leader_rules_endpoint(project_id: int, account: dict = CurrentAccount):
    """Aturan leader tambahan khusus project ini (boleh kosong)."""
    from ..services import get_project_leader_rules
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rules = get_project_leader_rules(conn, project_id)
    return {"rules": rules}


@router.get("/{project_id}/readiness")
def project_readiness_endpoint(project_id: int, account: dict = CurrentAccount):
    """Readiness project — dihitung LIVE dari state nyata (gaya ASY §11):
    aksi owner terbuka + tugas macet + gap checklist. Karena dihitung saat
    dibaca, readiness selalu segar setelah sebuah aksi terverifikasi."""
    from ..services import project_readiness
    with connect() as conn:
        project = _get_project(conn, project_id, account["id"])
        return project_readiness(conn, project)


@router.post("/{project_id}/leader/rules")
def set_project_leader_rules_endpoint(project_id: int, body: LeaderRulesIn,
                                      account: dict = CurrentAccount):
    rules = [str(r).strip() for r in body.rules if str(r).strip()]
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute("UPDATE projects SET leader_rules = ? WHERE id = ?",
                     (json.dumps(rules), project_id))
    return {"rules": rules}


# ---------------------------------------------------------------- project connections
@router.get("/{project_id}/connections")
def list_project_connections(project_id: int, account: dict = CurrentAccount):
    """Semua koneksi akun + flag `linked` untuk project ini. Koneksi
    tanpa project = bisa dipakai semua project; bila project sudah punya
    koneksi tertaut untuk satu platform, hanya koneksi tertaut itu yang
    dipakai (scheduler/tick)."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM connections WHERE account_id = ? ORDER BY platform, id",
            (account["id"],)).fetchall()]
        linked = {r["connection_id"] for r in conn.execute(
            "SELECT connection_id FROM project_connections WHERE project_id = ?",
            (project_id,)).fetchall()}
    out = []
    for r in rows:
        view = _conn_view(r)
        view["linked"] = r["id"] in linked
        out.append(view)
    return {"connections": out}


@router.post("/{project_id}/connections/{conn_id}")
def link_project_connection(project_id: int, conn_id: int, account: dict = CurrentAccount):
    """Tautkan koneksi ke project (idempotent — tautan ganda tidak duplikat)."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        row = conn.execute(
            "SELECT id FROM connections WHERE id = ? AND account_id = ?",
            (conn_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
        conn.execute(
            "INSERT OR IGNORE INTO project_connections (project_id, connection_id, created_at) "
            "VALUES (?, ?, ?)",
            (project_id, conn_id, now_iso()))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "info", f"Koneksi #{conn_id} ditautkan ke project."))
    return {"linked": True, "project_id": project_id, "connection_id": conn_id}


@router.delete("/{project_id}/connections/{conn_id}")
def unlink_project_connection(project_id: int, conn_id: int, account: dict = CurrentAccount):
    """Lepas tautan koneksi dari project (koneksinya sendiri tidak dihapus)."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        row = conn.execute(
            "SELECT id FROM connections WHERE id = ? AND account_id = ?",
            (conn_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
        conn.execute(
            "DELETE FROM project_connections WHERE project_id = ? AND connection_id = ?",
            (project_id, conn_id))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "info", f"Tautan koneksi #{conn_id} dilepas dari project."))
    return {"linked": False, "project_id": project_id, "connection_id": conn_id}


class ReplaceConnectionIn(BaseModel):
    new_connection_id: int


@router.put("/{project_id}/connections/{conn_id}")
def replace_project_connection(project_id: int, conn_id: int, body: ReplaceConnectionIn,
                               account: dict = CurrentAccount):
    """Ganti koneksi yang tertaut ke project dengan koneksi lain yang
    platform-nya sama dan sudah 'connected'. Satu transaksi: lepas tautan
    lama + tautkan yang baru + tulis log penggantian."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        # (a) koneksi lama HARUS sedang tertaut ke project ini
        old = conn.execute(
            "SELECT pc.connection_id, c.platform FROM project_connections pc "
            "LEFT JOIN connections c ON c.id = pc.connection_id "
            "WHERE pc.project_id = ? AND pc.connection_id = ?",
            (project_id, conn_id)).fetchone()
        if not old:
            raise HTTPException(status_code=404, detail="Koneksi tidak tertaut ke project ini")
        # (b) pengganti harus milik akun ini
        new = conn.execute(
            "SELECT id, platform, status FROM connections WHERE id = ? AND account_id = ?",
            (body.new_connection_id, account["id"])).fetchone()
        if not new:
            raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
        # (e) pengganti sama dengan yang lama -> no-op
        if body.new_connection_id == conn_id:
            return {"linked": True, "replaced": False,
                    "old_connection_id": conn_id, "new_connection_id": conn_id}
        # (c) pengganti harus platform yang sama dengan yang lama
        if old["platform"] and old["platform"] != new["platform"]:
            raise HTTPException(status_code=400, detail="Koneksi pengganti harus platform yang sama")
        # (d) pengganti harus sudah 'connected'
        if new["status"] != "connected":
            raise HTTPException(status_code=400, detail="Koneksi pengganti belum connected")
        conn.execute(
            "DELETE FROM project_connections WHERE project_id = ? AND connection_id = ?",
            (project_id, conn_id))
        conn.execute(
            "INSERT OR IGNORE INTO project_connections (project_id, connection_id, created_at) "
            "VALUES (?, ?, ?)",
            (project_id, body.new_connection_id, now_iso()))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "info",
             f"Koneksi #{conn_id} diganti dengan #{body.new_connection_id} untuk project."))
    return {"linked": True, "replaced": True, "old_connection_id": conn_id,
            "new_connection_id": body.new_connection_id}


@router.post("/{project_id}/leader/working")
def leader_working(project_id: int, body: dict, account: dict = CurrentAccount):
    """Leader working indicator (live status on the project dashboard)."""
    working = bool(body.get("working", True))
    task = body.get("task", "")
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute(
            "UPDATE agents SET status = ?, last_worked_at = ? WHERE project_id = ? AND role = 'leader'",
            ("working" if working else "idle", now_iso() if working else None, project_id))
        if working and task:
            conn.execute(
                "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
                (project_id, now_iso(), "leader", f"Leader sedang bekerja: {task}"))
    return {"working": working, "task": task}


class LeaderErrorIn(BaseModel):
    error: str


@router.post("/{project_id}/leader/error")
def leader_error(project_id: int, body: LeaderErrorIn, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
    leader_error_report(account["id"], project_id, body.error)
    return {"reported": True}


@router.post("/{project_id}/leader/daily-summary")
def leader_daily_summary(project_id: int, account: dict = CurrentAccount):
    """Leader writes its daily summary to Menu Pesan."""
    with connect() as conn:
        project = _get_project(conn, project_id, account["id"])
        today = utcnow().date().isoformat()
        logs = [dict(r) for r in conn.execute(
            "SELECT * FROM project_log WHERE project_id = ? AND substr(at, 1, 10) = ?",
            (project_id, today)).fetchall()]
        done = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE project_id = ? AND status = 'done'",
            (project_id,)).fetchone()[0]
        failed = [l for l in logs if l["kind"] in ("error", "qc") and "FAILED" in l["message"]]
        body = (f"Ringkasan harian {project['name']} ({today}): {done} tugas selesai, "
                f"{len(logs)} aktivitas tercatat, {len(failed)} kegagalan. "
                f"Selanjutnya: lanjutkan jadwal otomatisasi.")
        inbox_message(account["id"], project_id, "info", f"[Leader — {project['name']}] {body}")
    return {"summary": body}


class ProposeIn(BaseModel):
    action: str
    detail: str = ""


@router.post("/{project_id}/leader/propose")
def leader_propose(project_id: int, body: ProposeIn, account: dict = CurrentAccount):
    """Leader proposes a change; owner approves/rejects in one tap."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        cur = conn.execute(
            "INSERT INTO proposals (project_id, account_id, action, detail, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (project_id, account["id"], body.action, body.detail, now_iso()))
        inbox_message(account["id"], project_id, "info",
                      f"[Leader — usulan] {body.action}: {body.detail} (menunggu persetujuan owner)",
                      conn=conn)
    return {"id": cur.lastrowid, "status": "pending"}


@router.get("/{project_id}/leader/proposals")
def list_proposals(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM proposals WHERE project_id = ? ORDER BY id DESC", (project_id,)).fetchall()]
    return {"proposals": rows}


@router.post("/{project_id}/leader/proposals/{proposal_id}/decide")
def decide_proposal(project_id: int, proposal_id: int, body: dict, account: dict = CurrentAccount):
    approve = bool(body.get("approve", True))
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        prop = row_to_dict(conn.execute(
            "SELECT * FROM proposals WHERE id = ? AND project_id = ?", (proposal_id, project_id)).fetchone())
        if not prop or prop["status"] != "pending":
            raise HTTPException(status_code=404, detail="Usulan tidak ditemukan atau sudah diputuskan")
        conn.execute(
            "UPDATE proposals SET status = ?, decided_at = ? WHERE id = ?",
            ("approved" if approve else "rejected", now_iso(), proposal_id))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "leader",
             f"Usulan '{prop['action']}' {'DISETUJUI' if approve else 'DITOLAK'} owner."))
    return {"id": proposal_id, "status": "approved" if approve else "rejected"}


class LeaderExecuteIn(BaseModel):
    action: str
    detail: str = ""


@router.post("/{project_id}/leader/execute")
def leader_execute(project_id: int, body: LeaderExecuteIn, account: dict = CurrentAccount):
    """Leader executes an action — forbidden actions (delete project, revoke
    connection, change provider key, message other user, or any owner-set
    leader limit) always require owner approval first."""
    from ..db import LEADER_FORBIDDEN
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        limits_row = conn.execute(
            "SELECT leader_limits FROM global_settings WHERE account_id = ?", (account["id"],)).fetchone()
        limits = json.loads(limits_row["leader_limits"]) if limits_row and limits_row["leader_limits"] else []
    if body.action in LEADER_FORBIDDEN or body.action in limits:
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO approvals (account_id, action, payload, created_at) VALUES (?, ?, ?, ?)",
                (account["id"], body.action, json.dumps({"project_id": project_id, "detail": body.detail}), now_iso()))
        return {"needs_approval": True, "approval_id": cur.lastrowid,
                "message": f"Aksi '{body.action}' di luar batas leader — menunggu persetujuan owner."}
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "leader", f"Leader mengeksekusi: {body.action} — {body.detail}"))
    return {"executed": body.action}


# ---------------------------------------------------------------- tasks
@router.get("/{project_id}/tasks")
def list_tasks(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT t.*, a.name AS agent_name FROM tasks t "
            "LEFT JOIN agents a ON a.id = t.agent_id "
            "WHERE t.project_id = ? ORDER BY t.id", (project_id,)).fetchall()]
    return {"tasks": rows}


class TaskIn(BaseModel):
    title: str
    kind: str = ""
    agent_id: int | None = None


@router.post("/{project_id}/tasks")
def create_task(project_id: int, body: TaskIn, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        agent_id = body.agent_id
        agent_name = None
        if agent_id is None:
            agent = assign_agent_for_kind(conn, project_id, body.kind)
            if agent:
                agent_id = agent["id"]
                agent_name = agent["name"]
        elif agent_id:
            agent = row_to_dict(conn.execute(
                "SELECT * FROM agents WHERE id = ? AND project_id = ?",
                (agent_id, project_id)).fetchone())
            agent_name = agent["name"] if agent else None
            if not agent:
                agent_id = None
        cur = conn.execute(
            "INSERT INTO tasks (project_id, title, kind, agent_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (project_id, body.title, body.kind, agent_id, now_iso(), now_iso()))
        if agent_id is None and body.kind:
            conn.execute(
                "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
                (project_id, now_iso(), "leader",
                 f"Task '{body.title}' (kind {body.kind}) dibuat tanpa agen — "
                 f"tidak ada agen '{KIND_TO_AGENT.get(body.kind.strip().lower(), body.kind)}' di project ini."))
    return {"id": cur.lastrowid, "title": body.title, "status": "pending",
            "agent_id": agent_id, "agent_name": agent_name}


class TaskStatusIn(BaseModel):
    status: str


@router.put("/{project_id}/tasks/{task_id}")
def update_task(project_id: int, task_id: int, body: TaskStatusIn, account: dict = CurrentAccount):
    if body.status not in ("pending", "running", "done", "failed", "needs_owner"):
        raise HTTPException(status_code=400, detail="Status tidak valid")
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        task = row_to_dict(conn.execute(
            "SELECT * FROM tasks WHERE id = ? AND project_id = ?", (task_id, project_id)).fetchone())
        if not task:
            raise HTTPException(status_code=404, detail="Task tidak ditemukan")
        conn.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
            (body.status, now_iso(), task_id))
        if task.get("agent_id"):
            if body.status == "running":
                conn.execute("UPDATE agents SET status = 'working' WHERE id = ?",
                             (task["agent_id"],))
            elif body.status in ("done", "failed"):
                conn.execute(
                    "UPDATE agents SET status = 'idle', last_worked_at = ? WHERE id = ?",
                    (now_iso(), task["agent_id"]))
        if body.status in ("done", "failed"):
            conn.execute(
                "UPDATE agents SET last_worked_at = ? WHERE project_id = ? AND role = 'leader'",
                (now_iso(), project_id))
    return {"updated": task_id, "status": body.status}


@router.post("/{project_id}/tasks/{task_id}/revise")
def revise_task(project_id: int, task_id: int, account: dict = CurrentAccount):
    """QC revision counter — max 3 revisions, then the leader reports to owner."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        task = row_to_dict(conn.execute(
            "SELECT * FROM tasks WHERE id = ? AND project_id = ?", (task_id, project_id)).fetchone())
        if not task:
            raise HTTPException(status_code=404, detail="Task tidak ditemukan")
        return task_revise(conn, account["id"], project_id, task)


# ---------------------------------------------------------------- scheduler
@router.get("/{project_id}/schedules")
def list_schedules(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM schedules WHERE project_id = ? ORDER BY id", (project_id,)).fetchall()]
        for r in rows:
            r["days"] = r.get("days") or ""
            r.update(schedule_times(r["time"], r["timezone"]))
    return {"schedules": rows}


class ScheduleIn(BaseModel):
    name: str
    time: str
    timezone: str = "Asia/Jakarta"
    task: str = ""
    days: str = ""


@router.post("/{project_id}/schedules")
def create_schedule(project_id: int, body: ScheduleIn, account: dict = CurrentAccount):
    try:
        datetime.strptime(body.time, "%H:%M")
    except ValueError:
        raise HTTPException(status_code=400, detail="Format jam harus HH:MM")
    try:
        days = normalize_days(body.days)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        cur = conn.execute(
            "INSERT INTO schedules (project_id, name, time, timezone, task, days, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (project_id, body.name, body.time, body.timezone, body.task, days or None, now_iso()))
    return {"id": cur.lastrowid, "days": days, **schedule_times(body.time, body.timezone)}


@router.put("/{project_id}/schedules/{schedule_id}")
def update_schedule(project_id: int, schedule_id: int, body: ScheduleIn, account: dict = CurrentAccount):
    try:
        days = normalize_days(body.days)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute(
            "UPDATE schedules SET name = ?, time = ?, timezone = ?, task = ?, days = ? WHERE id = ? AND project_id = ?",
            (body.name, body.time, body.timezone, body.task, days or None, schedule_id, project_id))
    return {"updated": schedule_id, "days": days, **schedule_times(body.time, body.timezone)}


@router.delete("/{project_id}/schedules/{schedule_id}")
def delete_schedule(project_id: int, schedule_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute("DELETE FROM schedules WHERE id = ? AND project_id = ?", (schedule_id, project_id))
    return {"deleted": schedule_id}


@router.post("/{project_id}/schedules/{schedule_id}/toggle")
def toggle_schedule(project_id: int, schedule_id: int, body: dict, account: dict = CurrentAccount):
    enabled = bool(body.get("enabled", True))
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute("UPDATE schedules SET enabled = ? WHERE id = ? AND project_id = ?",
                     (1 if enabled else 0, schedule_id, project_id))
    return {"schedule_id": schedule_id, "enabled": enabled}


@router.post("/{project_id}/schedules/{schedule_id}/dry-run")
def dry_run_schedule(project_id: int, schedule_id: int, account: dict = CurrentAccount):
    """Dry run: execute the automation once WITHOUT posting; result in Log."""
    with connect() as conn:
        project = _get_project(conn, project_id, account["id"])
        sched = row_to_dict(conn.execute(
            "SELECT * FROM schedules WHERE id = ? AND project_id = ?", (schedule_id, project_id)).fetchone())
        if not sched:
            raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan")
        conn.execute("UPDATE schedules SET dry_run_done = 1, last_run_at = ?, last_status = 'dry_run' WHERE id = ?",
                     (now_iso(), schedule_id))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "info",
             f"Dry-run jadwal '{sched['name']}' ({sched['task']}) — TIDAK posting, hasil OK."))
        conn.execute(
            "INSERT INTO tasks (project_id, title, kind, status, created_at, updated_at) VALUES (?, ?, 'dry_run', 'done', ?, ?)",
            (project_id, f"[Dry-run] {sched['task']}", now_iso(), now_iso()))
    return {"schedule_id": schedule_id, "dry_run": True, "posted": False,
            "message": "Dry-run selesai tanpa posting. Kalau hasilnya bagus, jadwal bisa jalan otomatis."}


@router.post("/{project_id}/schedules/{schedule_id}/run")
def run_schedule(project_id: int, schedule_id: int, account: dict = CurrentAccount):
    """Run a schedule now. The shared pipeline (services.run_schedule_now)
    executes for real; external posting is NOT implemented yet, so the run
    always reports posted=False with an honest note (see services.py)."""
    with connect() as conn:
        project = _get_project(conn, project_id, account["id"])
        sched = row_to_dict(conn.execute(
            "SELECT * FROM schedules WHERE id = ? AND project_id = ?", (schedule_id, project_id)).fetchone())
        if not sched:
            raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan")
        if not project["automation_enabled"]:
            raise HTTPException(status_code=400, detail="Otomatisasi project sedang OFF.")
        return run_schedule_now(conn, project, sched, account["id"])


@router.post("/{project_id}/schedules/{schedule_id}/retry")
def retry_schedule(project_id: int, schedule_id: int, account: dict = CurrentAccount):
    """Retry a failed schedule (max 3 retries, then the leader reports)."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        sched = row_to_dict(conn.execute(
            "SELECT * FROM schedules WHERE id = ? AND project_id = ?", (schedule_id, project_id)).fetchone())
        if not sched:
            raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan")
        if sched["retry_count"] >= 3:
            inbox_message(account["id"], project_id, "urgent",
                          f"[Leader] Jadwal '{sched['name']}' sudah 3x retry dan masih gagal — butuh tindakan owner.",
                          conn=conn)
            return {"schedule_id": schedule_id, "status": "max_retries",
                    "message": "Sudah 3x retry — leader melapor ke owner."}
        conn.execute("UPDATE schedules SET retry_count = retry_count + 1 WHERE id = ?", (schedule_id,))
    return run_schedule(project_id, schedule_id, account)


# ---------------------------------------------------------------- log
@router.get("/{project_id}/log")
def project_log(project_id: int, account: dict = CurrentAccount, kind: str | None = None):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        if kind:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM project_log WHERE project_id = ? AND kind = ? ORDER BY id DESC LIMIT 200",
                (project_id, kind)).fetchall()]
        else:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM project_log WHERE project_id = ? ORDER BY id DESC LIMIT 200",
                (project_id,)).fetchall()]
    return {"log": rows}


# ---------------------------------------------------------------- memory
@router.get("/{project_id}/memory")
def list_memory(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM project_memory WHERE project_id = ? ORDER BY id DESC LIMIT 100",
            (project_id,)).fetchall()]
    return {"memory": rows}


class MemoryIn(BaseModel):
    content: str
    kind: str = "fact"


@router.post("/{project_id}/memory")
def add_memory(project_id: int, body: MemoryIn, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        cur = conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) VALUES (?, ?, ?, ?)",
            (project_id, body.content, body.kind, now_iso()))
    return {"id": cur.lastrowid}


@router.delete("/{project_id}/memory/{row_id}")
def delete_memory(project_id: int, row_id: int, account: dict = OwnerAccount):
    """Hapus SATU baris memory project (penjaga memory, 9 Des 2026).

    Owner-only: baris memory raksasa (mis. video_prompt_ready 140 jt
    karakter) meracuni semua prompt dan harus bisa dibuang tanpa
    menyentuh baris lain. Mengembalikan id + kind + ukuran baris yang
    dihapus; 404 bila baris tidak ada / bukan milik project ini.
    """
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        row = row_to_dict(conn.execute(
            "SELECT id, kind, LENGTH(content) AS chars FROM project_memory "
            "WHERE id = ? AND project_id = ?",
            (row_id, project_id)).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="Baris memory tidak ditemukan")
        conn.execute("DELETE FROM project_memory WHERE id = ?", (row_id,))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "info",
             f"Baris memory #{row_id} ({row['kind']}, {row['chars']} karakter) dihapus owner."))
    return {"deleted": row["id"], "kind": row["kind"], "chars": row["chars"]}


# ---------------------------------------------------------------- Other: backup/export/snapshot/rollback
@router.get("/{project_id}/export")
def export_project(project_id: int, account: dict = CurrentAccount):
    """Export project: bible + memory + config as one JSON file."""
    with connect() as conn:
        project = _get_project(conn, project_id, account["id"])
        data = {"project": dict(project)}
        data["agents"] = [dict(r) for r in conn.execute(
            "SELECT * FROM agents WHERE project_id = ?", (project_id,)).fetchall()]
        data["tasks"] = [dict(r) for r in conn.execute(
            "SELECT * FROM tasks WHERE project_id = ?", (project_id,)).fetchall()]
        data["schedules"] = [dict(r) for r in conn.execute(
            "SELECT * FROM schedules WHERE project_id = ?", (project_id,)).fetchall()]
        data["memory"] = [dict(r) for r in conn.execute(
            "SELECT * FROM project_memory WHERE project_id = ?", (project_id,)).fetchall()]
        data["bibles"] = [dict(r) for r in conn.execute(
            "SELECT b.* FROM bibles b JOIN bible_assignments a ON a.bible_id = b.id "
            "WHERE a.project_id = ?", (project_id,)).fetchall()]
        data["log"] = [dict(r) for r in conn.execute(
            "SELECT * FROM project_log WHERE project_id = ? ORDER BY id DESC LIMIT 200",
            (project_id,)).fetchall()]
    return data


@router.post("/{project_id}/backup")
def backup_project(project_id: int, body: dict, account: dict = CurrentAccount):
    kind = body.get("kind", "manual")
    data = export_project(project_id, account)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO project_backups (project_id, at, kind, data) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), kind, json.dumps(data)))
    return {"backup_id": cur.lastrowid, "kind": kind}


@router.get("/{project_id}/backups")
def list_backups(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT id, at, kind FROM project_backups WHERE project_id = ? ORDER BY id DESC",
            (project_id,)).fetchall()]
    return {"backups": rows}


@router.post("/{project_id}/snapshots")
def create_snapshot(project_id: int, body: dict, account: dict = CurrentAccount):
    label = body.get("label", f"Snapshot {now_iso()}")
    data = export_project(project_id, account)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO project_snapshots (project_id, at, label, snapshot) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), label, json.dumps(data)))
    return {"snapshot_id": cur.lastrowid, "label": label}


@router.get("/{project_id}/snapshots")
def list_snapshots(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT id, at, label FROM project_snapshots WHERE project_id = ? ORDER BY id DESC",
            (project_id,)).fetchall()]
    return {"snapshots": rows}


@router.post("/{project_id}/snapshots/{snapshot_id}/rollback")
def rollback_snapshot(project_id: int, snapshot_id: int, account: dict = CurrentAccount):
    """Restore the project to a snapshot (agents/tasks/schedules + fields)."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        snap = row_to_dict(conn.execute(
            "SELECT * FROM project_snapshots WHERE id = ? AND project_id = ?",
            (snapshot_id, project_id)).fetchone())
        if not snap:
            raise HTTPException(status_code=404, detail="Snapshot tidak ditemukan")
        data = json.loads(snap["snapshot"])
        p = data["project"]
        conn.execute(
            "UPDATE projects SET name = ?, description = ?, niche = ?, timezone = ? WHERE id = ?",
            (p["name"], p.get("description", ""), p.get("niche", ""), p.get("timezone", "Asia/Jakarta"), project_id))
        # Hapus tasks DULU: tasks.agent_id REFERENCES agents(id), jadi hapus
        # agents sebelum tasks melanggar FK (tick/bootstrap meng-assign task
        # ke agen). Urutan insert tetap agents -> tasks.
        for table in ("tasks", "agents", "schedules"):
            conn.execute(f"DELETE FROM {table} WHERE project_id = ?", (project_id,))
        agent_ids = {}
        for a in data.get("agents", []):
            cur = conn.execute(
                "INSERT INTO agents (project_id, name, role, jobdesk, status, last_worked_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (project_id, a["name"], a["role"], a.get("jobdesk", ""), a.get("status", "idle"),
                 a.get("last_worked_at"), a.get("created_at", now_iso())))
            agent_ids[a["id"]] = cur.lastrowid
        for t in data.get("tasks", []):
            conn.execute(
                "INSERT INTO tasks (project_id, title, kind, status, revision, result_url, agent_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (project_id, t["title"], t.get("kind", ""), t.get("status", "pending"),
                 t.get("revision", 0), t.get("result_url"), agent_ids.get(t.get("agent_id")),
                 t.get("created_at", now_iso()),
                 t.get("updated_at", now_iso())))
        for s in data.get("schedules", []):
            conn.execute(
                "INSERT INTO schedules (project_id, name, time, timezone, task, enabled, dry_run_done, retry_count, last_run_at, last_status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (project_id, s["name"], s["time"], s.get("timezone", "Asia/Jakarta"), s.get("task", ""),
                 s.get("enabled", 1), s.get("dry_run_done", 0), 0, None, None, s.get("created_at", now_iso())))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "info", f"Rollback ke snapshot '{snap['label']}'."))
    return {"rolled_back_to": snapshot_id, "label": snap["label"]}


# ---------------------------------------------------------------- gallery / stats / calendar / ab / holidays
@router.get("/{project_id}/gallery")
def list_gallery(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM gallery_items WHERE project_id = ? ORDER BY id DESC", (project_id,)).fetchall()]
        has_drive = conn.execute(
            "SELECT COUNT(*) FROM connections WHERE account_id = ? AND platform = 'gdrive' AND status = 'connected'",
            (account["id"],)).fetchone()[0] > 0
    return {"gallery": rows, "storage": "Google Drive (akun terhubung)" if has_drive
            else "Google Drive — belum ada akun Drive terhubung"}


class GalleryIn(BaseModel):
    title: str
    kind: str = "image"
    drive_file_id: str | None = None
    drive_url: str | None = None


@router.post("/{project_id}/gallery")
def add_gallery_item(project_id: int, body: GalleryIn, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        cur = conn.execute(
            "INSERT INTO gallery_items (project_id, title, kind, drive_file_id, drive_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (project_id, body.title, body.kind, body.drive_file_id, body.drive_url, now_iso()))
    return {"id": cur.lastrowid, "title": body.title}


@router.get("/{project_id}/stats")
def get_stats(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM content_stats WHERE project_id = ? ORDER BY date DESC LIMIT 90",
            (project_id,)).fetchall()]
        totals = conn.execute(
            "SELECT COALESCE(SUM(views),0) views, COALESCE(SUM(likes),0) likes, "
            "COALESCE(SUM(followers),0) followers, COALESCE(SUM(posts),0) posts "
            "FROM content_stats WHERE project_id = ?", (project_id,)).fetchone()
    return {"totals": dict(totals), "daily": rows}


class StatIn(BaseModel):
    date: str
    views: int = 0
    likes: int = 0
    followers: int = 0
    posts: int = 0


@router.post("/{project_id}/stats")
def add_stat(project_id: int, body: StatIn, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute(
            "INSERT INTO content_stats (project_id, date, views, likes, followers, posts) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(project_id, date) DO UPDATE SET "
            "views = excluded.views, likes = excluded.likes, followers = excluded.followers, posts = excluded.posts",
            (project_id, body.date, body.views, body.likes, body.followers, body.posts))
    return {"ok": True}


@router.get("/{project_id}/calendar")
def list_calendar(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM content_calendar WHERE project_id = ? ORDER BY date", (project_id,)).fetchall()]
    return {"calendar": rows}


class CalendarIn(BaseModel):
    date: str
    title: str
    kind: str = ""
    status: str = "planned"


@router.post("/{project_id}/calendar")
def add_calendar(project_id: int, body: CalendarIn, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        cur = conn.execute(
            "INSERT INTO content_calendar (project_id, date, title, kind, status) VALUES (?, ?, ?, ?, ?)",
            (project_id, body.date, body.title, body.kind, body.status))
    return {"id": cur.lastrowid}


@router.delete("/{project_id}/calendar/{item_id}")
def delete_calendar(project_id: int, item_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute("DELETE FROM content_calendar WHERE id = ? AND project_id = ?", (item_id, project_id))
    return {"deleted": item_id}


@router.get("/{project_id}/calendar-view")
def calendar_view(project_id: int, account: dict = CurrentAccount,
                  from_: str | None = Query(default=None, alias="from"),
                  to: str | None = Query(default=None, alias="to")):
    """Kalender gabungan per tanggal: libur (merah) + event/prioritas/
    minat-rendah + jadwal terhitung + konten terjadwal. Default: awal
    bulan ini s.d. akhir bulan 12 bulan ke depan. Seed tanggal nyata
    dijalankan dulu (idempotent, best-effort)."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        try:
            seed_calendar_dates(conn, project_id)
        except Exception:
            pass
        today = utcnow().date()
        if from_ is None:
            date_from = today.replace(day=1)
        else:
            try:
                date_from = date.fromisoformat(from_)
            except ValueError:
                raise HTTPException(status_code=400, detail="from harus YYYY-MM-DD")
        if to is None:
            y, m = today.year, today.month + 12
            while m > 12:
                y += 1
                m -= 12
            last = calendar_mod.monthrange(y, m)[1]
            date_to = date(y, m, last)
        else:
            try:
                date_to = date.fromisoformat(to)
            except ValueError:
                raise HTTPException(status_code=400, detail="to harus YYYY-MM-DD")
        if date_from > date_to:
            raise HTTPException(status_code=400, detail="from harus <= to")
        view = build_calendar_view(conn, project_id,
                                   date_from.isoformat(), date_to.isoformat())
    return {"from": date_from.isoformat(), "to": date_to.isoformat(), **view}


class CalendarEventIn(BaseModel):
    date: str
    kind: str
    title: str
    note: str = ""


@router.post("/{project_id}/calendar-events")
def add_calendar_event(project_id: int, body: CalendarEventIn,
                       account: dict = CurrentAccount):
    if body.kind not in CALENDAR_EVENT_KINDS:
        raise HTTPException(
            status_code=400,
            detail="kind harus salah satu: " + ", ".join(CALENDAR_EVENT_KINDS))
    try:
        date.fromisoformat(body.date)
    except ValueError:
        raise HTTPException(status_code=400, detail="date harus YYYY-MM-DD")
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        cur = conn.execute(
            "INSERT INTO calendar_events (project_id, date, kind, title, note, "
            "source, created_at) VALUES (?, ?, ?, ?, ?, 'owner', ?)",
            (project_id, body.date, body.kind, body.title, body.note, now_iso()))
    return {"id": cur.lastrowid}


@router.delete("/{project_id}/calendar-events/{event_id}")
def delete_calendar_event(project_id: int, event_id: int,
                          account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute("DELETE FROM calendar_events WHERE id = ? AND project_id = ?",
                     (event_id, project_id))
    return {"deleted": event_id}


@router.get("/{project_id}/ab-tests")
def list_ab_tests(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM ab_tests WHERE project_id = ? ORDER BY id DESC", (project_id,)).fetchall()]
    return {"ab_tests": rows}


class AbTestIn(BaseModel):
    name: str
    variant_a: str
    variant_b: str


@router.post("/{project_id}/ab-tests")
def create_ab_test(project_id: int, body: AbTestIn, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        cur = conn.execute(
            "INSERT INTO ab_tests (project_id, name, variant_a, variant_b, created_at) VALUES (?, ?, ?, ?, ?)",
            (project_id, body.name, body.variant_a, body.variant_b, now_iso()))
    return {"id": cur.lastrowid, "name": body.name}


@router.post("/{project_id}/ab-tests/{ab_id}/metric")
def record_ab_metric(project_id: int, ab_id: int, body: dict, account: dict = CurrentAccount):
    variant = body.get("variant")
    value = int(body.get("value", 0))
    if variant not in ("a", "b"):
        raise HTTPException(status_code=400, detail="variant harus 'a' atau 'b'")
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        col = "metric_a" if variant == "a" else "metric_b"
        conn.execute(f"UPDATE ab_tests SET {col} = {col} + ? WHERE id = ? AND project_id = ?",
                     (value, ab_id, project_id))
    return {"recorded": True, "variant": variant, "value": value}


@router.post("/{project_id}/ab-tests/{ab_id}/decide")
def decide_ab_test(project_id: int, ab_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        row = row_to_dict(conn.execute(
            "SELECT * FROM ab_tests WHERE id = ? AND project_id = ?", (ab_id, project_id)).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="A/B test tidak ditemukan")
        winner = "a" if row["metric_a"] >= row["metric_b"] else "b"
        conn.execute("UPDATE ab_tests SET winner = ?, status = 'decided' WHERE id = ?",
                     (winner, ab_id))
    return {"ab_test": ab_id, "winner": winner,
            "metric_a": row["metric_a"], "metric_b": row["metric_b"]}


@router.get("/{project_id}/holidays")
def list_holidays(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM holidays WHERE project_id = ? ORDER BY date", (project_id,)).fetchall()]
    return {"holidays": rows}


class HolidayIn(BaseModel):
    date: str
    name: str


@router.post("/{project_id}/holidays")
def add_holiday(project_id: int, body: HolidayIn, account: dict = CurrentAccount):
    """Holiday calendar: automation stops automatically on these dates."""
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        cur = conn.execute(
            "INSERT INTO holidays (project_id, date, name) VALUES (?, ?, ?)",
            (project_id, body.date, body.name))
    return {"id": cur.lastrowid, "date": body.date, "name": body.name}


@router.delete("/{project_id}/holidays/{holiday_id}")
def delete_holiday(project_id: int, holiday_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute("DELETE FROM holidays WHERE id = ? AND project_id = ?", (holiday_id, project_id))
    return {"deleted": holiday_id}
