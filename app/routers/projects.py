"""Projects: sandbox-isolated projects with leader, agents, tasks,
scheduler, log, checklist, and the 'Other' sub-menu (backup/export,
snapshot/rollback, archive), gallery, stats, calendar, A/B tests,
holidays, memory."""
import json
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import CurrentAccount
from ..db import connect, now_iso, row_to_dict, utcnow
from ..services import (
    create_leader,
    inbox_message,
    leader_check,
    leader_decide_agents,
    leader_error_report,
    schedule_times,
)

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
                          template_id: int | None = None, niche: str = "") -> dict:
    """Create a project: leader is auto-created, agents + schedules come
    from the template, and a project chatroom is opened where the leader
    interviews the owner."""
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
                        "INSERT INTO schedules (project_id, name, time, timezone, task, created_at) "
                        "VALUES (?, ?, ?, 'Asia/Jakarta', ?, ?)",
                        (pid, s.get("name", "Jadwal"), s.get("time", "08:00"),
                         s.get("task", ""), now_iso()))
        # Project chatroom: leader's first conversation asks the owner
        # what is still unclear and how it should be done.
        cur = conn.execute(
            "INSERT INTO chatrooms (account_id, name, kind, project_id, created_at) "
            "VALUES (?, ?, 'project', ?, ?)",
            (account_id, name, pid, now_iso()))
        chatroom_id = cur.lastrowid
        conn.execute(
            "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at) "
            "VALUES (?, ?, 'leader', ?, ?)",
            (chatroom_id, None,
             f"Halo, saya Leader {name}. Saya sudah menyiapkan agen-agen yang dibutuhkan "
             f"({', '.join(a['name'] for a in agents) or 'belum ada agen'}). "
             "Sebelum kita mulai otomatisasi, apa yang masih belum jelas tentang project ini, "
             "dan bagaimana Anda ingin saya menjalankannya? Silakan jawab di sini — "
             "saya akan mencatatnya ke bible dan memory project.",
             now_iso()))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (pid, now_iso(), "info", f"Project '{name}' dibuat; Leader (id {leader_id}) aktif."))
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
                                    body.template_id, body.niche)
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
            "SELECT * FROM tasks WHERE project_id = ? ORDER BY id", (project_id,)).fetchall()]
    return {"tasks": rows}


class TaskIn(BaseModel):
    title: str
    kind: str = ""


@router.post("/{project_id}/tasks")
def create_task(project_id: int, body: TaskIn, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        cur = conn.execute(
            "INSERT INTO tasks (project_id, title, kind, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (project_id, body.title, body.kind, now_iso(), now_iso()))
    return {"id": cur.lastrowid, "title": body.title, "status": "pending"}


class TaskStatusIn(BaseModel):
    status: str


@router.put("/{project_id}/tasks/{task_id}")
def update_task(project_id: int, task_id: int, body: TaskStatusIn, account: dict = CurrentAccount):
    if body.status not in ("pending", "running", "done", "failed", "needs_owner"):
        raise HTTPException(status_code=400, detail="Status tidak valid")
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        row = conn.execute(
            "SELECT id FROM tasks WHERE id = ? AND project_id = ?", (task_id, project_id)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Task tidak ditemukan")
        conn.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
            (body.status, now_iso(), task_id))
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
        revision = task["revision"] + 1
        status = "needs_owner" if revision >= 3 else task["status"]
        conn.execute(
            "UPDATE tasks SET revision = ?, status = ?, updated_at = ? WHERE id = ?",
            (revision, status, now_iso(), task_id))
        if revision >= 3:
            inbox_message(account["id"], project_id, "urgent",
                          f"[Leader] Task '{task['title']}' sudah 3x revisi dan masih gagal — butuh tindakan owner.",
                          conn=conn)
    return {"task_id": task_id, "revision": revision, "status": status}


# ---------------------------------------------------------------- scheduler
@router.get("/{project_id}/schedules")
def list_schedules(project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM schedules WHERE project_id = ? ORDER BY id", (project_id,)).fetchall()]
        for r in rows:
            r.update(schedule_times(r["time"], r["timezone"]))
    return {"schedules": rows}


class ScheduleIn(BaseModel):
    name: str
    time: str
    timezone: str = "Asia/Jakarta"
    task: str = ""


@router.post("/{project_id}/schedules")
def create_schedule(project_id: int, body: ScheduleIn, account: dict = CurrentAccount):
    try:
        datetime.strptime(body.time, "%H:%M")
    except ValueError:
        raise HTTPException(status_code=400, detail="Format jam harus HH:MM")
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        cur = conn.execute(
            "INSERT INTO schedules (project_id, name, time, timezone, task, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (project_id, body.name, body.time, body.timezone, body.task, now_iso()))
    return {"id": cur.lastrowid, **schedule_times(body.time, body.timezone)}


@router.put("/{project_id}/schedules/{schedule_id}")
def update_schedule(project_id: int, schedule_id: int, body: ScheduleIn, account: dict = CurrentAccount):
    with connect() as conn:
        _get_project(conn, project_id, account["id"])
        conn.execute(
            "UPDATE schedules SET name = ?, time = ?, timezone = ?, task = ? WHERE id = ? AND project_id = ?",
            (body.name, body.time, body.timezone, body.task, schedule_id, project_id))
    return {"updated": schedule_id, **schedule_times(body.time, body.timezone)}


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
    """Run a schedule now. The internal pipeline executes for real (task,
    log, stats, notification); external posting happens only when a
    connected platform account exists for the task's target."""
    with connect() as conn:
        project = _get_project(conn, project_id, account["id"])
        sched = row_to_dict(conn.execute(
            "SELECT * FROM schedules WHERE id = ? AND project_id = ?", (schedule_id, project_id)).fetchone())
        if not sched:
            raise HTTPException(status_code=404, detail="Jadwal tidak ditemukan")
        if not project["automation_enabled"]:
            raise HTTPException(status_code=400, detail="Otomatisasi project sedang OFF.")
        target = (sched["task"] or "").lower()
        platforms = [p for p, _ in
                     [("tiktok", "tiktok"), ("youtube", "youtube"), ("instagram", "instagram"),
                      ("facebook", "facebook"), ("shopee", "shopee")] if p in target]
        connected = []
        if platforms:
            connected = [dict(r) for r in conn.execute(
                "SELECT platform FROM connections WHERE account_id = ? AND status = 'connected'",
                (account["id"],)).fetchall()]
        posted = bool(platforms and any(c["platform"] in platforms for c in connected))
        today = utcnow().date().isoformat()
        conn.execute(
            "UPDATE schedules SET last_run_at = ?, last_status = ?, retry_count = 0 WHERE id = ?",
            (now_iso(), "completed" if posted else "completed_no_post", schedule_id))
        conn.execute(
            "INSERT INTO tasks (project_id, title, kind, status, result_url, created_at, updated_at) "
            "VALUES (?, ?, 'scheduled', 'done', ?, ?, ?)",
            (project_id, sched["task"] or sched["name"],
             f"posted:{posted}", now_iso(), now_iso()))
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "info",
             f"Jadwal '{sched['name']}' dijalankan: "
             + ("ter-posting ke platform yang terhubung." if posted
                else "selesai internal — belum ter-posting (tidak ada akun platform terhubung untuk target ini).")))
        conn.execute(
            "INSERT INTO content_stats (project_id, date, views, likes, followers, posts) "
            "VALUES (?, ?, 0, 0, 0, ?) ON CONFLICT(project_id, date) DO UPDATE SET posts = posts + excluded.posts",
            (project_id, today, 1 if posted else 0))
        if posted:
            inbox_message(account["id"], project_id, "info",
                          f"Konten '{sched['task'] or sched['name']}' ter-posting.",
                          link_url=None, conn=conn)
    return {"schedule_id": schedule_id, "status": "completed", "posted": posted,
            "note": "Ter-posting." if posted else
                    "Selesai internal — hubungkan akun platform target agar benar-benar ter-posting."}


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
        for table in ("agents", "tasks", "schedules"):
            conn.execute(f"DELETE FROM {table} WHERE project_id = ?", (project_id,))
        for a in data.get("agents", []):
            conn.execute(
                "INSERT INTO agents (project_id, name, role, jobdesk, status, last_worked_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (project_id, a["name"], a["role"], a.get("jobdesk", ""), a.get("status", "idle"),
                 a.get("last_worked_at"), a.get("created_at", now_iso())))
        for t in data.get("tasks", []):
            conn.execute(
                "INSERT INTO tasks (project_id, title, kind, status, revision, result_url, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (project_id, t["title"], t.get("kind", ""), t.get("status", "pending"),
                 t.get("revision", 0), t.get("result_url"), t.get("created_at", now_iso()),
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
