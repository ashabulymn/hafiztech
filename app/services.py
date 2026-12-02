"""Services: wrapper (bible+memory injection), QC auto-fix, leader, router.

The wrapper is the heart of HAFIZTECH (blueprint §1, §7): every generation
gets the project's bible rules + relevant project memory injected, so the
model does not guess on anything already determined.
"""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

from .db import AGENT_CATALOG, LEADER_FORBIDDEN, connect, now_iso, row_to_dict

MAX_REVISIONS = 3  # blueprint §15.27


# ---------------------------------------------------------------- wrapper
def assigned_bibles(conn, project_id: int):
    rows = conn.execute(
        "SELECT b.* FROM bibles b JOIN bible_assignments a ON a.bible_id = b.id "
        "WHERE a.project_id = ?",
        (project_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def active_rules(conn, bible_id: int):
    rows = conn.execute(
        "SELECT * FROM bible_rules WHERE bible_id = ? AND status = 'active' "
        "ORDER BY id",
        (bible_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def project_memory(conn, project_id: int, limit: int = 20):
    rows = conn.execute(
        "SELECT * FROM project_memory WHERE project_id = ? "
        "ORDER BY id DESC LIMIT ?",
        (project_id, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def build_prompt(project_id: int, task: str, user_prompt: str) -> dict:
    """Compose the generation prompt: bible rules + memory + user request."""
    with connect() as conn:
        project = row_to_dict(
            conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        )
        if not project:
            raise ValueError("project not found")
        rules, memories, sources = [], [], []
        for bible in assigned_bibles(conn, project_id):
            for rule in active_rules(conn, bible["id"]):
                rules.append(f"- [{bible['name']}] {rule['text']}")
                sources.append({"type": "bible_rule", "bible": bible["name"], "rule_id": rule["id"]})
        for mem in project_memory(conn, project_id):
            memories.append(f"- {mem['content']}")
            sources.append({"type": "memory", "memory_id": mem["id"]})
    header = (
        "You are generating content for project '{name}'. Follow these RULES exactly. "
        "Do NOT guess and do NOT take your own initiative on anything already determined below. "
        "If a rule conflicts with the request, the rule wins."
    ).format(name=project["name"])
    parts = [header]
    if rules:
        parts.append("BIBLE RULES (must be obeyed):\n" + "\n".join(rules))
    if memories:
        parts.append("PROJECT MEMORY (relevant facts/examples):\n" + "\n".join(memories))
    parts.append(f"TASK: {task}\nREQUEST: {user_prompt}")
    return {
        "project_id": project_id,
        "prompt": "\n\n".join(parts),
        "rules_applied": len(rules),
        "memories_applied": len(memories),
        "sources": sources,
    }


def qc_check(project_id: int, draft: str, revision: int = 0) -> dict:
    """QC agent: check a draft against bible rules.

    A rule may carry must_contain / must_not_contain phrases. Violations
    trigger an automatic fix with a firmer prompt; the revision number is
    always visible (blueprint §7). Max 3 revisions, then the leader reports.
    """
    violations = []
    with connect() as conn:
        for bible in assigned_bibles(conn, project_id):
            for rule in active_rules(conn, bible["id"]):
                if rule.get("must_not_contain"):
                    for phrase in json.loads(rule["must_not_contain"]):
                        if phrase.lower() in draft.lower():
                            violations.append(
                                {"rule_id": rule["id"], "bible": bible["name"],
                                 "rule": rule["text"], "problem": f"contains forbidden: '{phrase}'"})
                if rule.get("must_contain"):
                    for phrase in json.loads(rule["must_contain"]):
                        if phrase.lower() not in draft.lower():
                            violations.append(
                                {"rule_id": rule["id"], "bible": bible["name"],
                                 "rule": rule["text"], "problem": f"missing required: '{phrase}'"})
    passed = not violations
    result = {
        "project_id": project_id,
        "revision": revision,
        "passed": passed,
        "violations": violations,
    }
    if not passed and revision < MAX_REVISIONS:
        firmer = (
            "STRICT CORRECTION (revision {n}): the previous output violated these rules: {rules}. "
            "Regenerate and obey EVERY rule exactly. Do not guess."
        ).format(n=revision + 1, rules="; ".join(v["rule"] for v in violations))
        result["auto_fix"] = {"revision": revision + 1, "firmer_prompt": firmer,
                              "status": "auto-fixed, awaiting new draft"}
    elif not passed:
        result["auto_fix"] = {"revision": revision,
                              "status": "max revisions reached — leader must report to owner"}
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "qc",
             f"QC revision {revision}: {'PASSED' if passed else 'FAILED — ' + str(len(violations)) + ' violation(s)'}"),
        )
    return result


def learn_rule(account_id: int, bible_id: int, text: str, source: str,
               must_contain=None, must_not_contain=None) -> dict:
    """Auto-learn a rule from a request/revision into the bible timeline.

    Rules enter automatically with a timeline entry (blueprint §7) so the
    owner can revise easily. A conflicting new rule is flagged, not applied
    silently: it is stored with status 'conflicted' for the owner to decide.
    """
    with connect() as conn:
        bible = row_to_dict(
            conn.execute("SELECT * FROM bibles WHERE id = ? AND account_id = ?",
                         (bible_id, account_id)).fetchone()
        )
        if not bible:
            raise ValueError("bible not found")
        existing = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_rules WHERE bible_id = ? AND status = 'active'",
            (bible_id,)).fetchall()]
        conflict_with = None
        for r in existing:
            if r["text"].strip().lower() == text.strip().lower():
                conflict_with = r["id"]
                break
        status = "conflicted" if conflict_with else "active"
        cur = conn.execute(
            "INSERT INTO bible_rules (bible_id, text, source, status, conflict_with, "
            "must_contain, must_not_contain, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (bible_id, text, source, status, conflict_with,
             json.dumps(must_contain) if must_contain else None,
             json.dumps(must_not_contain) if must_not_contain else None, now_iso()),
        )
        rule_id = cur.lastrowid
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bible_id, now_iso(),
             "conflict" if conflict_with else "rule_learned",
             f"Rule #{rule_id}: {text}" + (f" (conflicts with rule #{conflict_with})" if conflict_with else ""),
             source),
        )
        return {"rule_id": rule_id, "status": status, "conflict_with": conflict_with}


# ---------------------------------------------------------------- leader
def get_leader(conn, project_id: int):
    return row_to_dict(conn.execute(
        "SELECT * FROM agents WHERE project_id = ? AND role = 'leader' ORDER BY id LIMIT 1",
        (project_id,)).fetchone())


def create_leader(conn, project_id: int, project_name: str):
    """Auto-create the project leader (blueprint §11)."""
    cur = conn.execute(
        "INSERT INTO agents (project_id, name, role, jobdesk, status, created_at) "
        "VALUES (?, ?, 'leader', ?, 'active', ?)",
        (project_id, f"Leader — {project_name}",
         "Mengatur semua agen, mengecek dan me-review pekerjaan secara aktif, "
         "menentukan agen yang dibutuhkan, mengeksekusi agen, dan bertanggung jawab atas project. "
         "Tidak menunggu perintah owner. Melapor ke owner bila ada error atau hal yang tidak bisa diselesaikan sendiri.",
         now_iso()),
    )
    return cur.lastrowid


def leader_decide_agents(conn, project_id: int) -> list:
    """Leader picks the agents it needs from the catalog, based on the
    project's template/niche. Returns the created agent rows."""
    project = row_to_dict(conn.execute(
        "SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
    names = []
    if project and project.get("template_id"):
        tpl = row_to_dict(conn.execute(
            "SELECT structure FROM templates WHERE id = ?", (project["template_id"],)).fetchone())
        if tpl:
            names = json.loads(tpl["structure"]).get("agents", [])
    if not names:
        names = ["Researcher", "Script Writer", "Video Creator", "QC Agent", "Publisher"]
    created = []
    for name in names:
        if name not in AGENT_CATALOG:
            continue
        existing = conn.execute(
            "SELECT id FROM agents WHERE project_id = ? AND name = ? AND role = 'agent'",
            (project_id, name)).fetchone()
        if existing:
            continue
        cur = conn.execute(
            "INSERT INTO agents (project_id, name, role, jobdesk, status, created_at) "
            "VALUES (?, ?, 'agent', ?, 'idle', ?)",
            (project_id, name, AGENT_CATALOG[name], now_iso()),
        )
        created.append({"id": cur.lastrowid, "name": name, "jobdesk": AGENT_CATALOG[name]})
    return created


def leader_check(project_id: int, account_id: int) -> dict:
    """Leader proactively checks the project: checklist, expiring
    connections, schedules, failures. Findings become inbox messages and
    proposals; nothing is hidden from the owner."""
    from .routers.projects import compute_checklist  # local import: avoid cycle
    findings, proposals = [], []
    with connect() as conn:
        project = row_to_dict(conn.execute(
            "SELECT * FROM projects WHERE id = ? AND account_id = ?",
            (project_id, account_id)).fetchone())
        if not project:
            raise ValueError("project not found")
        checklist = compute_checklist(conn, project)
        missing = [c["key"] for c in checklist if not c["done"]]
        if missing:
            findings.append({"kind": "checklist", "detail": f"Checklist belum lengkap: {', '.join(missing)}"})
        expiring = conn.execute(
            "SELECT platform, account_name, expires_at FROM connections "
            "WHERE account_id = ? AND expires_at IS NOT NULL "
            "AND date(expires_at) <= date('now', '+3 days')",
            (account_id,)).fetchall()
        for e in expiring:
            findings.append({"kind": "connection_expiring",
                             "detail": f"Koneksi {e['platform']} ({e['account_name']}) akan habis {e['expires_at']}"})
        failed = conn.execute(
            "SELECT name, last_status FROM schedules WHERE project_id = ? AND last_status = 'failed'",
            (project_id,)).fetchall()
        for f in failed:
            findings.append({"kind": "schedule_failed", "detail": f"Jadwal '{f['name']}' gagal terakhir kali"})
            proposals.append({"action": "retry_schedule", "detail": f"Coba lagi jadwal '{f['name']}'"})
        if not checklist[4]["done"]:
            proposals.append({"action": "create_leader", "detail": "Leader belum ada — buat leader otomatis"})
    for f in findings:
        inbox_message(account_id, project_id, "urgent" if f["kind"] in ("connection_expiring", "schedule_failed") else "info",
                      f"[Leader — {project['name']}] {f['detail']}")
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "leader",
             f"Leader check: {len(findings)} temuan, {len(proposals)} usulan"),
        )
    return {"project_id": project_id, "findings": findings, "proposals": proposals}


def inbox_message(account_id: int, project_id, level: str, body: str, link_url: str = None, conn=None):
    """conn may be passed when already inside a transaction."""
    if conn is not None:
        cur = conn.execute(
            "INSERT INTO inbox_messages (account_id, project_id, level, body, link_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (account_id, project_id, level, body, link_url, now_iso()),
        )
        return cur.lastrowid
    with connect() as c:
        cur = c.execute(
            "INSERT INTO inbox_messages (account_id, project_id, level, body, link_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (account_id, project_id, level, body, link_url, now_iso()),
        )
        return cur.lastrowid


def leader_error_report(account_id: int, project_id: int, error: str):
    """Leader is active on errors: CAPTCHA etc. it cannot resolve alone
    becomes a message to the owner (blueprint §11)."""
    with connect() as conn:
        project = row_to_dict(conn.execute(
            "SELECT name FROM projects WHERE id = ?", (project_id,)).fetchone())
    inbox_message(account_id, project_id, "urgent",
                  f"[Leader — {project['name'] if project else project_id}] Error: {error}. "
                  "Leader tidak bisa menyelesaikan sendiri — butuh tindakan owner.")
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "error", f"Leader report: {error}"),
        )


# ---------------------------------------------------------------- router
def router_pick(account_id: int, modality: str) -> dict:
    """Router: auto-select the model for a modality, honouring the user's
    override. On failure the caller is notified (never silent fallback)."""
    with connect() as conn:
        settings_row = row_to_dict(conn.execute(
            "SELECT * FROM router_settings WHERE account_id = ?", (account_id,)).fetchone())
        model = None
        if settings_row:
            col = {"chat": "chat_model_id", "image": "image_model_id", "video": "video_model_id"}.get(modality)
            mid = settings_row.get(col) if col else None
            if mid:
                model = row_to_dict(conn.execute(
                    "SELECT pm.*, p.type AS provider_type, p.name AS provider_name, p.base_url "
                    "FROM provider_models pm JOIN providers p ON p.id = pm.provider_id "
                    "WHERE pm.id = ? AND p.account_id = ?", (mid, account_id)).fetchone())
        if not model:
            model = row_to_dict(conn.execute(
                "SELECT pm.*, p.type AS provider_type, p.name AS provider_name, p.base_url "
                "FROM provider_models pm JOIN providers p ON p.id = pm.provider_id "
                "WHERE p.account_id = ? AND pm.modality = ? AND pm.enabled = 1 "
                "ORDER BY pm.id LIMIT 1", (account_id, modality)).fetchone())
        return {"modality": modality, "auto": bool(settings_row["auto"]) if settings_row else True,
                "model": model,
                "notice": None if model else "No model configured for this modality — set one in Provider."}


# ---------------------------------------------------------------- time
def to_wib(dt: datetime) -> datetime:
    return dt.astimezone(ZoneInfo("Asia/Jakarta"))


def schedule_times(time_hhmm: str, tz_name: str) -> dict:
    """Return a schedule time in its own timezone plus the WIB comparison
    (blueprint §16.12)."""
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("Asia/Jakarta")
        tz_name = "Asia/Jakarta"
    h, m = (int(x) for x in time_hhmm.split(":"))
    today = datetime.now(tz).replace(hour=h, minute=m, second=0, microsecond=0)
    wib = today.astimezone(ZoneInfo("Asia/Jakarta"))
    return {"time": time_hhmm, "timezone": tz_name,
            "wib": wib.strftime("%H:%M"), "wib_label": "WIB"}
