"""Services: wrapper (bible+memory injection), QC auto-fix, leader, router.

The wrapper is the heart of HAFIZTECH (blueprint §1, §7): every generation
gets the project's bible rules + relevant project memory injected, so the
model does not guess on anything already determined.
"""
import json
import os
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from .db import AGENT_CATALOG, LEADER_FORBIDDEN, connect, now_iso, row_to_dict, utcnow

from . import longform as lf_mod
from . import notify as notify_mod

MAX_REVISIONS = 3  # blueprint §15.27

# Penjaga memory (9 Des 2026, perintah owner "Bersihkan"): satu baris
# memory video_prompt_ready pernah berisi prompt lengkap dan BERLIPAT GANDA
# tiap generate (35 jt → 70 jt → 140 jt karakter) — endpoint memory
# project 1 mengembalikan ~290 MB dan semua panggilan provider timeout
# (HTTP 500/502), mematikan rantai Shorts + long-form 7–8 Des. Baris yang
# lebih besar dari ambang ini TIDAK PERNAH disertakan dalam prompt apa pun,
# dan total bagian memory dalam satu prompt juga dibatasi ambang yang sama.
MEMORY_MAX_CHARS_PER_ROW = 200_000
MEMORY_MAX_TOTAL_CHARS = 200_000

# Aturan standar Shorts (perintah owner 4 Des 2026): QC Shorts maks 1x
# revisi — kalau masih gagal, dipakai draft terbaik dan rantai lanjut
# (tanpa needs_owner). QC non-Shorts tetap MAX_REVISIONS (3x).
SHORTS_QC_MAX_REVISIONS = 1


def _is_shorts_task(task: dict) -> bool:
    """True bila task adalah task Shorts (judul mengandung 'shorts',
    case-insensitive) — mencakup rantai jadwal ('QC Shorts ...') maupun
    task test manual ('Shorts S1E1 ...')."""
    return "shorts" in (task.get("title") or "").lower()


def _qc_max_revisions(task: dict) -> int:
    """Batas revisi QC per task: 1x untuk Shorts, 3x untuk yang lain."""
    return SHORTS_QC_MAX_REVISIONS if _is_shorts_task(task) else MAX_REVISIONS

# Aturan tetap leader (perintah owner 3 Des 2026): leader aktif memeriksa
# dan mengatur semua konfigurasi project, menugaskan agen, dan memastikan
# otomatisasi berjalan. Berlaku setiap saat; owner bisa mengubahnya lewat
# GET/POST /api/owner/leader-rules (aturan akun) + /leader/rules (project).
DEFAULT_LEADER_RULES = [
    "Leader aktif memeriksa project setiap saat: konfigurasi (koneksi, provider/model, niche, bible), waktu/timezone, dan jadwal.",
    "Leader memeriksa masalah konten (tugas gagal, revisi QC, jadwal gagal) dan menanganinya sampai selesai atau melapor ke owner.",
    "Setiap pekerjaan leader tugaskan ke agen yang tepat berdasarkan jobdesk; agen mengerjakan otomatis sesuai tugasnya.",
    "Agen menandai tugas selesai/gagal dengan jujur; tugas gagal di-retry maksimal 3x, setelah itu leader melapor ke owner.",
    "Leader tidak pernah melakukan aksi terlarang (hapus project, cabut koneksi, ubah kunci provider, kirim pesan ke user lain) tanpa persetujuan owner.",
    "Semua keputusan dan alasan leader dicatat di Log project dan disampaikan ke owner lewat Menu Pesan bila penting.",
    "Tugas project yang berjalan harus selalu diperbarui sehingga minimal 3 hari ke depan sudah ada/terjadwal.",
    # Aturan 8 (perintah owner 4 Des 2026, 13:16 WIB — pelajaran S1E1):
    # judul/deskripsi video HARUS layak publik dan aman untuk channel anak.
    # Gate wajib sebelum publish ditegakkan di KODE (_publish_ready_video
    # + check_publish_gate), bukan hanya di prompt — janji leader di chat
    # (13:10 WIB) bukan aturan sampai ada di sini.
    "Judul dan deskripsi video harus layak publik dan aman untuk channel anak — sesuai isi konten, bukan catatan proses (dilarang: 'revisi QC', 'Revision', 'belum produksi/render/upload', 'Berikut naskah'); judul maks 100 karakter; untuk channel Kids berbahasa Inggris. Sebelum publish, Leader WAJIB memeriksa judul + deskripsi — tidak boleh ada teks internal QC/riset/produksi yang lolos.",
]

# Kode hari (Inggris, 3 huruf) untuk jadwal mingguan.
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

# Task kind -> agen yang mengerjakannya (berdasarkan jobdesk katalog).
KIND_TO_AGENT = {
    "research": "Researcher",
    "product": "Product Researcher",
    "plan": "Planner",
    "script": "Script Writer",
    "content": "Script Writer",
    "video": "Video Creator",
    "voice": "Voice Agent",
    # 5 Des 2026 — long-form: rakitan episode (concat + mux VO + karaoke).
    "assemble": "Video Creator",
    "qc": "QC Agent",
    "publish": "Publisher",
    "trend": "Trend Watcher",
    "analyse": "Analyst",
    "analyze": "Analyst",
    "engage": "Engagement Agent",
    "quran": "Quran Researcher",
    "karaoke": "Karaoke Editor",
    "cover": "Cover Designer",
    "curate": "Curator",
    "newsletter": "Writer",
    "send": "Sender",
    "lead": "Lead Capturer",
    "followup": "Follow-up Agent",
    "price": "Price Watcher",
    "competitor": "Competitor Analyst",
    "report": "Reporter",
    "design": "Product Designer",
    "marketing": "Marketer",
}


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


def memory_for_prompt(conn, project_id: int, limit: int = 20):
    """Baris memory yang aman disertakan dalam prompt model.

    Penjaga (9 Des 2026): baris dengan isi lebih besar dari
    MEMORY_MAX_CHARS_PER_ROW dilewati sepenuhnya, dan total isi memory
    dalam satu prompt dibatasi MEMORY_MAX_TOTAL_CHARS (baris terbaru
    didahulukan; sisanya dilewati). Mengembalikan (kept, skipped) —
    skipped berisi {"id", "kind", "chars", "reason"} untuk observabilitas.
    """
    kept, skipped, total = [], [], 0
    for mem in project_memory(conn, project_id, limit=limit):
        chars = len(mem.get("content") or "")
        if chars > MEMORY_MAX_CHARS_PER_ROW:
            skipped.append({"id": mem["id"], "kind": mem.get("kind"),
                            "chars": chars, "reason": "row_too_large"})
            continue
        if total + chars > MEMORY_MAX_TOTAL_CHARS:
            skipped.append({"id": mem["id"], "kind": mem.get("kind"),
                            "chars": chars, "reason": "total_budget"})
            continue
        kept.append(mem)
        total += chars
    return kept, skipped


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
        mem_rows, mem_skipped = memory_for_prompt(conn, project_id)
        for mem in mem_rows:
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
        "memories_skipped": mem_skipped,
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
            "Regenerate and obey EVERY rule exactly. Do not guess. "
            "Output ONLY the corrected draft — no revision header, no notes about the revision, "
            "no 'Berikut revisi' or similar preamble. If the original draft starts with a "
            "'Judul:' line, KEEP that line unchanged as the first line."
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
        # Planner wajib ada di set default: gap task kind "plan" (tentukan
        # niche/template, buat jadwal) ditugaskan ke Planner — tanpa ini
        # task plan selalu tak-terassign dan tidak pernah dieksekusi tick.
        names = ["Researcher", "Script Writer", "Video Creator", "QC Agent",
                 "Publisher", "Planner"]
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


def _compute_findings(conn, project: dict, account_id: int) -> tuple:
    """Temuan + usulan + checklist yang belum lengkap — tanpa efek samping
    (tidak mengirim inbox, tidak menulis log). Dipakai leader_check dan
    leader_tick. Koneksi yang diperiksa adalah koneksi EFEKTIF project
    (tertaut, atau tak-tertaut bila project belum punya tautan)."""
    from .routers.projects import compute_checklist  # local import: avoid cycle
    findings, proposals = [], []
    checklist = compute_checklist(conn, project)
    missing = [c["key"] for c in checklist if not c["done"]]
    if missing:
        findings.append({"kind": "checklist", "detail": f"Checklist belum lengkap: {', '.join(missing)}"})
    effective = project_connections_for(conn, project["id"], account_id)
    today = utcnow().date()
    for e in effective:
        exp = e.get("expires_at")
        if exp:
            try:
                left = (datetime.fromisoformat(exp).date() - today).days
            except Exception:
                left = None
            if left is not None and left <= 3:
                findings.append({"kind": "connection_expiring",
                                 "detail": f"Koneksi {e['platform']} ({e['account_name']}) akan habis {exp}"})
        if e.get("status") == "error":
            findings.append({"kind": "connection_error",
                             "detail": f"Koneksi {e['platform']} ({e['account_name']}) berstatus error"})
    # Platform yang sudah ditautkan tapi tidak ada koneksi efektifnya yang
    # terhubung — project itu tidak bisa posting ke platform tersebut.
    linked_platforms = {r["platform"] for r in conn.execute(
        "SELECT DISTINCT c.platform FROM project_connections pc "
        "JOIN connections c ON c.id = pc.connection_id WHERE pc.project_id = ?",
        (project["id"],)).fetchall()}
    for plat in sorted(linked_platforms):
        if not any(c["platform"] == plat and c.get("status") == "connected" for c in effective):
            findings.append({"kind": "connection_effective",
                             "detail": f"Platform {plat} sudah ditautkan ke project ini tapi tidak ada koneksi {plat} yang terhubung — posting ke {plat} tidak bisa jalan"})
    failed = conn.execute(
        "SELECT name, last_status FROM schedules WHERE project_id = ? AND last_status = 'failed'",
        (project["id"],)).fetchall()
    for f in failed:
        findings.append({"kind": "schedule_failed", "detail": f"Jadwal '{f['name']}' gagal terakhir kali"})
        proposals.append({"action": "retry_schedule", "detail": f"Coba lagi jadwal '{f['name']}'"})
    if not checklist[4]["done"]:
        proposals.append({"action": "create_leader", "detail": "Leader belum ada — buat leader otomatis"})
    return findings, proposals, missing


def _finding_dedup_prefix(project_name: str, finding: dict) -> str | None:
    """Awalan stabil untuk dedup temuan (6 Des 2026, pangkas spam Pesan):
    detail connection_expiring memuat jam habis yang berubah tiap refresh
    token, jadi pencocokan badan persis tidak pernah dedup — yang stabil
    adalah nama platformnya."""
    if finding["kind"] == "connection_expiring":
        platform = finding["detail"].split(" (")[0].removeprefix("Koneksi ")
        return f"[Leader — {project_name}] Koneksi {platform}"
    return None


def leader_check(project_id: int, account_id: int) -> dict:
    """Leader proactively checks the project: checklist, expiring
    connections, schedules, failures. Findings become inbox messages and
    proposals; nothing is hidden from the owner."""
    with connect() as conn:
        project = row_to_dict(conn.execute(
            "SELECT * FROM projects WHERE id = ? AND account_id = ?",
            (project_id, account_id)).fetchone())
        if not project:
            raise ValueError("project not found")
        findings, proposals, _missing = _compute_findings(conn, project, account_id)
    for f in findings:
        # 6 Des 2026, pangkas spam Pesan: temuan yang sama cukup sekali
        # sehari (dedup 24 jam; awalan stabil via _finding_dedup_prefix).
        inbox_message_once(account_id, project_id, "urgent" if f["kind"] in ("connection_expiring", "connection_error", "connection_effective", "schedule_failed") else "info",
                           f"[Leader — {project['name']}] {f['detail']}",
                           dedup_prefix=_finding_dedup_prefix(project['name'], f))
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), "leader",
             f"Leader check: {len(findings)} temuan, {len(proposals)} usulan"),
        )
    return {"project_id": project_id, "findings": findings, "proposals": proposals}


def inbox_message(account_id: int, project_id, level: str, body: str, link_url: str = None, conn=None):
    """conn may be passed when already inside a transaction.

    Notifikasi owner (6 Des 2026): pesan level "urgent" diteruskan ke
    WhatsApp/email (modul app.notify). Dua jalur, supaya forwarding
    TIDAK PERNAH jalan di dalam transaksi yang belum commit:
    - conn=None: transaksi sendiri — baris commit saat `with connect()`
      keluar, lalu forward langsung (try/except, tidak pernah melempar).
    - conn diberikan: baris inbox + antrean forwarding ditulis dalam
      transaksi pemanggil yang SAMA (commit/rollback bersama); antrean
      dikirim oleh flush_notification_queue() di akhir leader_tick.
    """
    if conn is not None:
        cur = conn.execute(
            "INSERT INTO inbox_messages (account_id, project_id, level, body, link_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (account_id, project_id, level, body, link_url, now_iso()),
        )
        if level == "urgent":
            notify_mod.queue_notification(account_id, project_id, body, link_url, conn=conn)
        return cur.lastrowid
    # conn=None — jalur tanpa transaksi (6 Des 2026, pangkas spam Pesan):
    # pesan urgent diteruskan DULU ke kanal aktif (WhatsApp/email). Bila
    # sudah sampai lewat kanal (terkirim, atau sudah dikirim <24 jam —
    # dedup notify), JANGAN tulis ke Pesan — itu duplikat yang memenuhi
    # inbox. Bila tidak ada kanal aktif / semua gagal, tulis ke Pesan
    # sebagai fallback supaya peringatan tidak hilang.
    if level == "urgent":
        try:
            results = notify_mod.forward_urgent(account_id, project_id, body, link_url)
        except Exception:
            results = {}
        delivered = bool(results) and not any(
            (not r.get("sent")) and "dedup" not in str(r.get("detail", ""))
            for r in results.values())
        if delivered:
            return None
    with connect() as c:
        cur = c.execute(
            "INSERT INTO inbox_messages (account_id, project_id, level, body, link_url, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (account_id, project_id, level, body, link_url, now_iso()),
        )
        msg_id = cur.lastrowid
    return msg_id


def inbox_message_once(account_id: int, project_id, level: str, body: str,
                       window_hours: int = 24, link_url: str = None,
                       dedup_prefix: str | None = None):
    """Kirim inbox hanya bila belum ada pesan yang sama dalam jendela waktu
    — supaya tick yang jalan tiap 5 menit tidak membanjiri Menu Pesan
    dengan pemberitahuan yang sama berulang-ulang. Bila dedup_prefix
    diberikan, yang dicek adalah pesan berawalan itu (6 Des 2026, pangkas
    spam Pesan): perlu untuk temuan yang detailnya berubah tiap tick,
    mis. 'Koneksi youtube ... akan habis <waktu>' — waktunya maju tiap
    refresh token, jadi pencocokan badan persis tidak pernah dedup."""
    with connect() as conn:
        if dedup_prefix:
            row = conn.execute(
                "SELECT id FROM inbox_messages WHERE account_id = ? AND project_id IS ? "
                "AND level = ? AND body LIKE ? AND created_at >= datetime('now', ?)",
                (account_id, project_id, level, dedup_prefix + "%",
                 f"-{window_hours} hours")).fetchone()
        else:
            row = conn.execute(
                "SELECT id FROM inbox_messages WHERE account_id = ? AND project_id IS ? "
                "AND level = ? AND body = ? AND created_at >= datetime('now', ?)",
                (account_id, project_id, level, body, f"-{window_hours} hours")).fetchone()
        if row:
            return None
    return inbox_message(account_id, project_id, level, body, link_url)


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


def assign_agent_for_kind(conn, project_id: int, kind: str):
    """Cari agen project yang cocok untuk kind task. Mengembalikan baris
    agen atau None bila project tidak punya agen yang cocok."""
    if not kind:
        return None
    name = KIND_TO_AGENT.get(kind.strip().lower())
    if not name:
        lowered = kind.strip().lower()
        for key in sorted(KIND_TO_AGENT, key=len, reverse=True):
            if key in lowered:
                name = KIND_TO_AGENT[key]
                break
    if not name:
        return None
    return row_to_dict(conn.execute(
        "SELECT * FROM agents WHERE project_id = ? AND name = ? AND role = 'agent'",
        (project_id, name)).fetchone())


def task_revise(conn, account_id: int, project_id: int, task: dict, reason: str | None = None) -> dict:
    """Semantik revisi task (dipakai endpoint /revise dan tick): revisi
    +1; pada revisi ke-3 status jadi needs_owner + leader melapor urgent.
    Bila reason diberikan (alasan gagal sebenarnya dari eksekusi terakhir),
    alasan itu ikut ditulis di pesan eskalasi — bukan kalimat umum.
    Eskalasi urgent HANYA sekali, tepat saat revision == MAX_REVISIONS
    (10 Des 2026): revision naik tepat 1 tiap panggilan, jadi == 3 pasti
    kena tepat sekali; percobaan ulang sesudahnya (rev 4, 5, ...) tidak
    mengirim pesan urgent baru — kalau tidak, retry tiap 15 menit
    membanjiri owner dengan email urgent yang sama isunya tapi beda
    alasan, dan dedup body-hash 24 jam tidak menangkapnya."""
    revision = task["revision"] + 1
    status = "needs_owner" if revision >= MAX_REVISIONS else task["status"]
    conn.execute(
        "UPDATE tasks SET revision = ?, status = ?, updated_at = ? WHERE id = ?",
        (revision, status, now_iso(), task["id"]))
    if revision == MAX_REVISIONS:
        detail = (f"[Leader] Task '{task['title']}' sudah 3x revisi dan masih gagal"
                  + (f" — alasan terakhir: {reason}" if reason else "")
                  + " — butuh tindakan owner.")
        inbox_message(account_id, project_id, "urgent", detail, conn=conn)
    return {"task_id": task["id"], "revision": revision, "status": status}


def run_schedule_now(conn, project: dict, sched: dict, account_id: int) -> dict:
    """Jalankan satu jadwal (dipakai endpoint /run dan leader tick).
    `conn` adalah koneksi terbuka milik pemanggil. Pipeline internal jalan
    nyata (task, log, statistik). POSTING EKSTERNAL BELUM DIIMPLEMENTASIKAN
    untuk jadwal BUKAN long-form: fungsi ini TIDAK PERNAH mengunggah apa
    pun ke platform mana pun, jadi `posted` SELALU False — berapa pun
    koneksi yang terhubung. Koneksi yang efektif hanya dipakai untuk
    menjelaskan alasan di `note` (akun mana yang terhubung, platform mana
    yang belum punya akun). Bila suatu hari upload nyata dibangun, ubah
    fungsi ini DAN tesnya — jangan hanya membalik flag.
    PENGECUALIAN (5 Des 2026): jadwal long-form yang flag-nya aktif
    (HAFIZTECH_LONGFORM_ENABLED=1) TIDAK menempuh jalur lama ini — ia
    membuat rantai long-form (riset -> naskah -> QC -> VO -> video per
    scene -> rakitan -> publish) yang akhirnya mengunggah ke YouTube
    lewat eksekutor publish. Bila flag mati, jalur lama tetap dipakai
    (posted=False)."""
    if _is_longform_schedule(conn, project, sched, account_id):
        if lf_mod.longform_enabled():
            return _run_longform_schedule(conn, project, sched, account_id)
        _leader_log(project["id"],
                    f"Jadwal long-form '{sched['name']}' dijalankan dengan "
                    f"jalur lama (HAFIZTECH_LONGFORM_ENABLED belum aktif) — "
                    f"tidak ada upload; aktifkan flag sebelum run Selasa 8 Des 19:00 WIB.")
    target = (sched["task"] or "").lower()
    platforms = [p for p in ("tiktok", "youtube", "instagram", "facebook", "shopee")
                 if p in target]
    connected = []
    if platforms:
        effective = project_connections_for(conn, project["id"], account_id)
        connected = [c for c in effective if c.get("status") == "connected"]
    posted = False
    if not platforms:
        note = "Selesai internal — belum ter-posting (tugas tidak menyebut platform target)."
    else:
        have = [c for c in connected if c["platform"] in platforms]
        if have:
            names = ", ".join(
                f"{c['platform']} ({c.get('account_name') or 'tanpa nama'})" for c in have)
            note = ("Selesai internal — belum ter-posting (upload ke platform belum "
                    "diimplementasikan; akun terhubung: " + names + ", tapi tidak ada "
                    "pengiriman yang dilakukan).")
        else:
            missing = [p for p in platforms if not any(c["platform"] == p for c in connected)]
            note = ("Selesai internal — belum ter-posting (tidak ada akun "
                    + ", ".join(missing) + " yang terhubung untuk project ini).")
    today = utcnow().date().isoformat()
    conn.execute(
        "UPDATE schedules SET last_run_at = ?, last_status = ?, retry_count = 0 WHERE id = ?",
        (now_iso(), "completed_no_post", sched["id"]))
    conn.execute(
        "INSERT INTO tasks (project_id, title, kind, status, result_url, created_at, updated_at) "
        "VALUES (?, ?, 'scheduled', 'done', ?, ?, ?)",
        (project["id"], sched["task"] or sched["name"],
         "posted:False", now_iso(), now_iso()))
    conn.execute(
        "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
        (project["id"], now_iso(), "info",
         f"Jadwal '{sched['name']}' dijalankan: {note}"))
    conn.execute(
        "INSERT INTO content_stats (project_id, date, views, likes, followers, posts) "
        "VALUES (?, ?, 0, 0, 0, 0) ON CONFLICT(project_id, date) DO UPDATE SET posts = posts + excluded.posts",
        (project["id"], today))
    return {"schedule_id": sched["id"], "status": "completed", "posted": False, "note": note}


def _leader_log(project_id: int, message: str, kind: str = "leader"):
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), kind, message))


def _leader_log_once(project_id: int, message: str, kind: str = "leader",
                     window_hours: int = 24):
    """Tulis log hanya bila belum ada baris yang sama dalam jendela waktu
    — supaya tick tiap 5 menit tidak mengulang baris yang sama."""
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM project_log WHERE project_id = ? AND kind = ? AND message = ? "
            "AND at >= datetime('now', ?)",
            (project_id, kind, message, f"-{window_hours} hours")).fetchone()
        if row:
            return
        conn.execute(
            "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
            (project_id, now_iso(), kind, message))


def _call_chat_model(account_id: int, system: str, user_text: str, timeout: int = 90):
    """Panggil model chat yang dikonfigurasi (cerminan _leader_model_reply
    di routers/prompts — ditulis di services agar tidak ada import cycle).
    Mengembalikan (teks, catatan): teks None bila model tidak bisa menjawab,
    catatan menjelaskan kenapa secara jujur. Bisa di-monkeypatch di tes."""
    picked = router_pick(account_id, "chat")
    model = picked.get("model")
    if not model:
        return None, "belum ada model chat yang terdaftar di Provider"
    if model.get("provider_type") not in ("openai", "deepseek"):
        return None, (f"provider '{model.get('provider_name')}' bertipe "
                      f"{model.get('provider_type')} — belum didukung untuk chat")
    with connect() as conn:
        prov = row_to_dict(conn.execute(
            "SELECT api_key, base_url FROM providers WHERE id = ? AND account_id = ?",
            (model["provider_id"], account_id)).fetchone())
    if not prov or not prov.get("api_key"):
        return None, f"provider '{model.get('provider_name')}' belum punya API key"
    base_url = (prov.get("base_url") or model.get("base_url") or "").rstrip("/")
    try:
        resp = httpx.post(
            base_url + "/chat/completions",
            headers={"Authorization": f"Bearer {prov['api_key']}"},
            json={"model": model["model"],
                  "messages": [{"role": "system", "content": system},
                               {"role": "user", "content": user_text}],
                  "temperature": 0.7},
            timeout=timeout)
        if resp.status_code != 200:
            return None, f"provider menjawab HTTP {resp.status_code}"
        content = ((resp.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        content = content.strip()
        if not content:
            return None, "provider mengembalikan jawaban kosong"
        # 5 Des 2026 — bukti live: model berulang kali mengembalikan
        # kalimat error ini SEBAGAI jawaban ("Sorry, I ran into a
        # problem..."), lalu kalimat itu tersimpan sebagai draft
        # (agent_result) dan dieksekusi berkali-kali tanpa hasil. Itu
        # bukan draft — perlakukan sebagai kegagalan model supaya tidak
        # mencemari memory.
        if content.startswith("Sorry, I ran into a problem"):
            return None, ("provider mengembalikan pesan error, bukan draft: "
                          "'Sorry, I ran into a problem while responding. "
                          "Please try again.'")
        return content[:4000], None
    except Exception as e:
        return None, f"gagal menghubungi provider: {str(e)[:120]}"


def _lf_validate_batch(draft, start, end, need_title):
    """Validasi satu batch scene long-form: HARUS berisi tepat
    (end-start+1) scene JSON yang valid; scene dinomori ulang ke rentang
    batch (parse_scenes menomori ulang dari 1). Batch pertama WAJIB
    membawa baris 'Judul:'. Kembalikan (scenes, judul_line) atau
    (None, None)."""
    scenes = lf_mod.parse_scenes(draft or "")
    if len(scenes) < end - start + 1:
        return None, None
    scenes = scenes[:end - start + 1]
    for i, s in enumerate(scenes):
        s["n"] = start + i
    title = None
    if need_title:
        m = re.search(r"^Judul:\s*(.+?)\s*$", draft, re.MULTILINE)
        title = m.group(0).strip() if m else None
        if not title:
            return None, None
    return scenes, title


def _lf_run_batches(account_id, make_system, user_prompt, project_id):
    """Jalankan semua batch scene long-form (LONGFORM_SCENES_PER_CALL
    scene per panggilan — model TERBUKTI gagal pada 12 scene sekaligus,
    5 Des 2026). make_system(start, end, first, fix) -> system prompt
    lengkap untuk panggilan itu. Kembalikan (scenes, title_line, error,
    transient): scenes = daftar lengkap (maks LONGFORM_MAX_SCENES)
    bila semua batch lolos; error = alasan jujur bila ada batch gagal
    (menyebut rentang batch); transient True bila model tidak menjawab
    sama sekali (coba lagi tick berikut tanpa naik revisi)."""
    all_scenes: list[dict] = []
    title_line = None
    for start, end in lf_mod.batch_ranges():
        first = start == 1
        # Batch 2+ diberi konteks scene sebelumnya supaya cerita
        # bersambung (bukan mulai ulang / mengulang adegan).
        batch_prompt = user_prompt
        if all_scenes:
            batch_prompt = (user_prompt + "\n\nScene yang sudah ditulis "
                            "sebelumnya (lanjutkan ceritanya, jangan ulangi):\n"
                            + json.dumps({"scenes": all_scenes},
                                         ensure_ascii=False))
        system = make_system(start, end, first, fix=False)
        draft, note = _call_chat_model(account_id, system, batch_prompt)
        if draft is None:
            return None, None, f"tidak bisa jalan: {note}", True
        scenes, title = _lf_validate_batch(draft, start, end, first)
        if scenes is None:
            fix_system = make_system(start, end, first, fix=True)
            draft2, _note2 = _call_chat_model(account_id, fix_system, batch_prompt)
            if draft2 is not None:
                scenes, title = _lf_validate_batch(draft2, start, end, first)
            if scenes is None:
                return None, None, (
                    f"batch scene {start}–{end} gagal: model tidak mengembalikan "
                    f"{end - start + 1} scene JSON yang valid (setelah 1x perbaikan)"), False
        all_scenes.extend(scenes)
        if first:
            title_line = title
        _leader_log(project_id,
                    f"Naskah long-form: batch scene {start}–{end} selesai "
                    f"({len(scenes)} scene valid).")
    return all_scenes, title_line, None, False


def execute_agent_task(task: dict, account_id: int) -> dict:
    """Agen mengerjakan satu task. Tidak pernah menandai selesai tanpa
    hasil nyata. Mengembalikan {"executed": bool, "reason": str}."""
    project_id = task["project_id"]
    kind = (task.get("kind") or "").strip().lower()
    if not leader_allowed(account_id, kind):
        _leader_log(project_id,
                    f"Task '{task['title']}' (kind {kind}) di luar batas leader — tidak dijalankan.")
        return {"executed": False, "reason": "forbidden"}
    with connect() as conn:
        project = row_to_dict(conn.execute(
            "SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
        agent = None
        if task.get("agent_id"):
            agent = row_to_dict(conn.execute(
                "SELECT * FROM agents WHERE id = ?", (task["agent_id"],)).fetchone())
    if not project:
        return {"executed": False, "reason": "project tidak ditemukan"}
    agent_name = agent["name"] if agent else "agen"
    jobdesk = agent.get("jobdesk") if agent else ""

    def _set_status(conn, agent_id, status, worked):
        if worked:
            conn.execute("UPDATE agents SET status = ?, last_worked_at = ? WHERE id = ?",
                         (status, now_iso(), agent_id))
        else:
            conn.execute("UPDATE agents SET status = ? WHERE id = ?", (status, agent_id))

    def _finish(status, note="", worked=True):
        with connect() as conn:
            conn.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                         (status, now_iso(), task["id"]))
            if agent:
                _set_status(conn, agent["id"], "idle", worked)
        if note:
            _leader_log(project_id, f"Task '{task['title']}' ({agent_name}): {note}")
        return status

    def _park():
        """Kembalikan task ke 'pending' tanpa menandai selesai/gagal dan
        tanpa menulis Log — untuk kondisi MENUNGGU (video belum jadi /
        belum ada koneksi). _finish dengan note akan membanjiri Log bila
        dipanggil tiap tick; pesan sekali-per-24-jam ditulis terpisah
        lewat _leader_log_once oleh pemanggil. Tanpa ini task tertahan di
        status 'running' dan tidak pernah dieksekusi lagi (tick hanya
        mengambil task 'pending')."""
        with connect() as conn:
            conn.execute("UPDATE tasks SET status = 'pending', updated_at = ? WHERE id = ?",
                         (now_iso(), task["id"]))
            if agent:
                _set_status(conn, agent["id"], "idle", False)

    with connect() as conn:
        conn.execute("UPDATE tasks SET status = 'running', updated_at = ? WHERE id = ?",
                     (now_iso(), task["id"]))
        if agent:
            _set_status(conn, agent["id"], "working", False)

    if kind in ("research", "plan", "script", "content"):
        built = build_prompt(project_id, f"Kerjakan task: {task['title']}", task["title"])
        # Judul eksplisit di baris pertama draft (perintah owner 4 Des 2026):
        # judul yang terposting diambil dari baris "Judul:" — tanpa baris
        # ini, judul diambil dari baris pertama draft mentah (cacat S1E1:
        # judul terposting adalah catatan revisi QC). Kids -> Inggris.
        _niche = (project.get("niche") or "").lower()
        _kids = ("kids" in _niche) or ("anak" in _niche)
        _title_rule = (
            "Draft HARUS diawali baris 'Judul: <judul video>' — judul video yang layak publik, "
            "maks 100 karakter, sesuai isi konten (bukan catatan proses seperti 'revisi QC' atau "
            "'Berikut naskah'). "
            + ("Untuk project Kids ini, baris Judul dan isi naskah berbahasa Inggris. "
               if _kids else "")
            + "Baris berikutnya adalah isi naskah.")
        # Naskah long-form (5 Des 2026): BUKAN teks bebas — harus daftar
        # scene JSON yang bisa dipecah jadi task video per scene. Baris
        # 'Judul:' tetap di baris pertama (dipakai saat publish), lalu
        # SATU blok ```json dengan {"scenes": [...]}.
        # PERBAIKAN executor 5 Des 2026 (task 19 macet 19:00-21:00 WIB):
        # instruksi lama "Jawab dalam Bahasa Indonesia" BERTENTANGAN dengan
        # tuntutan output JSON — model menulis prosa Indonesia (atau hanya
        # baris Judul) sehingga parse_scenes gagal tiap tick tanpa eskalasi.
        # Untuk naskah long-form, instruksi bahasa itu TIDAK berlaku: draft
        # = HANYA baris Judul + SATU blok json (narasi scene tetap Inggris).
        # PERBAIKAN 5 Des 2026 (23:32 WIB): model TERBUKTI gagal pada
        # output panjang — 5 scene (2.265 karakter) OK, 12 scene sekaligus
        # hanya mengembalikan baris Judul. Naskah long-form dibuat per
        # BATCH (LONGFORM_SCENES_PER_CALL scene per panggilan) lalu
        # digabung jadi satu daftar scene; jangan pernah minta 12 scene
        # dalam satu panggilan model. Baris 'Judul:' hanya di batch
        # pertama; batch berikutnya tidak menulis Judul lagi.
        _is_lf_script = kind == "script" and lf_mod.is_longform_task(task)

        def _make_batch_system(start, end, first, fix=False):
            """System prompt lengkap untuk satu batch scene long-form.
            fix=True = perintah korektif (repair 1x) bila batch gagal."""
            count = end - start + 1
            if fix:
                return (
                    "Kamu adalah agen Script Writer. Tulis ulang batch naskah "
                    f"long-form scene {start}–{end}. Keluarkan HANYA "
                    + ("baris 'Judul: <judul video>' lalu " if first else "")
                    + f"SATU blok ```json {{\"scenes\": [...]}} — tepat {count} scene, "
                    f"nomor {start} sampai {end}, tiap scene {{\"n\": nomor, "
                    f"\"prompt\": deskripsi visual (bahasa Inggris), \"narration\": "
                    f"kalimat yang dibacakan (bahasa Inggris), \"speaker\": nama "
                    f"karakter, \"duration_s\": perkiraan detik}}. Tanpa kalimat "
                    f"pembuka/penutup, tanpa penjelasan, tanpa prosa.")
            rule = (
                f"INI NASKAH LONG-FORM batch scene {start}–{end}: "
                + ("sesudah baris 'Judul:', " if first else "")
                + f"keluarkan SATU blok ```json dengan {{\"scenes\": [...]}} — tiap scene "
                f"{{\"n\": nomor, \"prompt\": prompt video untuk scene itu (deskripsi "
                f"visual lengkap, bahasa Inggris), \"narration\": kalimat narasi yang "
                f"dibacakan (bahasa Inggris), \"speaker\": nama karakter sesuai bible "
                f"project, \"duration_s\": perkiraan durasi detik}}. Nomor scene HARUS "
                f"{start} sampai {end} — tepat {count} scene dalam panggilan ini, "
                f"tidak kurang, tidak lebih. Jangan menulis teks lain di luar "
                + ("baris Judul dan blok json. " if first else "blok json. ")
                + "Contoh bentuk (SATU scene saja): ```json\n{\"scenes\": [{\"n\": "
                + str(start)
                + ", \"prompt\": \"Domang the young elephant holds a red balloon in "
                  "Sunny Meadow, soft 3D animation, front view\", \"narration\": \"Look, "
                  "a red balloon!\", \"speaker\": \"Domang\", \"duration_s\": 10}]}\n```")
            base = (
                f"Kamu adalah agen '{agent_name}' di project '{project['name']}'. {jobdesk} "
                "Kerjakan tugas berikut dengan mengikuti semua aturan bible yang tercantum. "
                + (_lang_rule if first else
                   "Keluarkan HANYA SATU blok ```json — tanpa baris 'Judul:', tanpa "
                   "kalimat pembuka/penutup, tanpa penjelasan, tanpa prosa di luar "
                   "blok json. Jujur, dan jangan mengklaim hal yang tidak kamu kerjakan. "))
            return base + (_title_rule if first else "") + rule
        # Label baris non-ucapan (5 Des 2026, perbaikan tugas VO): arahan
        # visual/metadata HARUS berlabel supaya tidak dibacakan sebagai
        # narasi (parser VO membuang baris berlabel). Berlaku untuk naskah
        # Shorts (teks bebas) — BUKAN long-form (visual sudah di field
        # "prompt" tiap scene).
        _vo_label_rule = ""
        if kind in ("script", "content") and not _is_lf_script:
            _vo_label_rule = (
                "Semua yang BUKAN ucapan — arahan visual, spesifikasi karakter, "
                "metadata format/lokasi/pemain/kata yang dipelajari, teks layar, "
                "catatan kontinuitas — HARUS ditulis dengan prefix label "
                "('Visual:', 'Format:', 'Location:', 'Cast:', 'On-screen text:', "
                "'Continuity:'); baris berlabel TIDAK dibacakan sebagai narasi. "
                "Narasi/dialog ditulis HANYA sebagai kalimat yang diucapkan "
                "(dialog dengan prefix nama karakter). JANGAN menulis arahan "
                "visual sebagai prosa tanpa label.")
        if _is_lf_script:
            # Naskah long-form per BATCH (5 Des 2026, 23:32 WIB): tiap
            # batch meminta LONGFORM_SCENES_PER_CALL scene, lalu digabung
            # jadi SATU daftar scene dan disimpan sebagai SATU agent_result
            # (batch perantara TIDAK disimpan — QC membaca agent_result
            # terbaru, jadi menyimpan batch parsial akan membuat QC hanya
            # melihat scene terakhir).
            _lang_rule = (
                "Keluarkan HANYA baris 'Judul:' dan SATU blok ```json — tanpa "
                "kalimat pembuka/penutup, tanpa penjelasan, tanpa prosa di luar "
                "blok json. Jujur, dan jangan mengklaim hal yang tidak kamu kerjakan. ")
            scenes, title_line, err, transient = _lf_run_batches(
                account_id, _make_batch_system, built["prompt"], project_id)
            if transient:
                _finish("pending", err, worked=False)
                return {"executed": False, "reason": err}
            if err:
                with connect() as conn:
                    rev = task_revise(conn, account_id, project_id, task, err)
                    if agent:
                        _set_status(conn, agent["id"], "idle", False)
                _leader_log(project_id,
                            f"Task '{task['title']}' (Script Writer): naskah long-form "
                            f"tidak berisi daftar scene JSON yang valid — {err} "
                            f"(percobaan ke-{rev['revision']} dari {MAX_REVISIONS}, "
                            f"status: {rev['status']}).")
                return {"executed": False, "reason": err}
            merged = (title_line + "\n\n```json\n"
                      + json.dumps({"scenes": scenes}, ensure_ascii=False)
                      + "\n```\n")
            if len(lf_mod.parse_scenes(merged)) != len(scenes):
                _finish("pending",
                        "naskah long-form gabungan gagal divalidasi ulang — "
                        "menunggu naskah baru", worked=False)
                return {"executed": False, "reason": "naskah gabungan tidak valid"}
            with connect() as conn:
                conn.execute(
                    "INSERT INTO project_memory (project_id, content, kind, created_at) "
                    "VALUES (?, ?, 'agent_result', ?)",
                    (project_id, merged, now_iso()))
            _finish("done",
                    f"selesai — naskah long-form {len(scenes)} scene tersimpan di memory")
            return {"executed": True, "reason": "done"}
        _lang_rule = (
            "Jawab dalam Bahasa Indonesia, jujur, dan jangan mengklaim hal yang "
            "tidak kamu kerjakan. ")
        system = (f"Kamu adalah agen '{agent_name}' di project '{project['name']}'. {jobdesk} "
                  "Kerjakan tugas berikut dengan mengikuti semua aturan bible yang tercantum. "
                  + _lang_rule + _title_rule + _vo_label_rule)
        draft, note = _call_chat_model(account_id, system, built["prompt"])
        if draft is None:
            if "belum ada model chat" in (note or ""):
                # Pesan level project (bukan per task) supaya dedupe
                # menggabungkannya — satu project tanpa model cukup satu
                # pemberitahuan, bukan satu per task.
                inbox_message_once(account_id, project_id, "urgent",
                    f"[Leader — {project['name']}] Tidak ada model chat — atur di Provider "
                    "supaya agen bisa bekerja.")
            _finish("pending", f"tidak bisa jalan: {note}", worked=False)
            return {"executed": False, "reason": note or "model tidak tersedia"}
        with connect() as conn:
            conn.execute(
                "INSERT INTO project_memory (project_id, content, kind, created_at) "
                "VALUES (?, ?, 'agent_result', ?)",
                (project_id, draft, now_iso()))
        _finish("done", f"selesai — draft tersimpan di memory ({draft[:200]})")
        return {"executed": True, "reason": "done"}

    if kind == "qc":
        with connect() as conn:
            draft_row = conn.execute(
                "SELECT * FROM project_memory WHERE project_id = ? AND kind = 'agent_result' "
                "ORDER BY id DESC LIMIT 1", (project_id,)).fetchone()
        if not draft_row:
            _finish("pending", "tidak ada draft untuk QC — menunggu agen lain menghasilkan draft",
                    worked=False)
            return {"executed": False, "reason": "tidak ada draft"}
        draft = draft_row["content"]
        result = qc_check(project_id, draft, revision=task.get("revision", 0))
        if result["passed"]:
            if lf_mod.is_longform_task(task):
                # QC long-form lolos -> wujudkan scene jadi task video +
                # rakitan (scene datang dari draft yang lolos QC).
                ok, reason = _materialize_longform_scenes(
                    project_id, task, draft, account_id)
                if not ok:
                    _finish("pending", reason, worked=False)
                    return {"executed": False, "reason": reason}
            _finish("done", "QC lolos — tidak ada pelanggaran")
            return {"executed": True, "reason": "qc passed"}
        max_rev = _qc_max_revisions(task)
        if task.get("revision", 0) >= max_rev:
            if _is_shorts_task(task):
                # Aturan Shorts (perintah owner 4 Des 2026): 1x revisi
                # sudah dipakai dan masih gagal — pakai draft terbaik,
                # rantai lanjut ke video/publish (tanpa needs_owner).
                _finish("done", "QC tidak lolos penuh — dipakai draft terbaik")
                _leader_log(project_id,
                            f"Task '{task['title']}' QC tidak lolos penuh setelah 1x revisi "
                            "— dipakai draft terbaik, rantai lanjut.")
                inbox_message(account_id, project_id, "info",
                              f"[Leader] Task '{task['title']}' QC tidak lolos penuh "
                              "setelah 1x revisi — dipakai draft terbaik, rantai lanjut "
                              "ke video/publish.")
                return {"executed": True, "reason": "qc best-effort"}
            with connect() as conn:
                conn.execute("UPDATE tasks SET status = 'needs_owner', updated_at = ? WHERE id = ?",
                             (now_iso(), task["id"]))
                if agent:
                    _set_status(conn, agent["id"], "idle", True)
            viol = "; ".join(v.get("problem", "") for v in result["violations"][:2])
            inbox_message(account_id, project_id, "urgent",
                          f"[Leader] Task '{task['title']}' gagal QC 3x — butuh tindakan owner."
                          + (f" Pelanggaran: {viol}." if viol else ""))
            _leader_log(project_id, f"Task '{task['title']}' gagal QC setelah 3x revisi — needs_owner")
            return {"executed": False, "reason": "max revisions"}
        firmer = (result.get("auto_fix") or {}).get("firmer_prompt", "")
        # Perbaikan draft juga harus menjaga label baris non-ucapan
        # (5 Des 2026, perbaikan tugas VO) — kecuali naskah long-form,
        # yang visualnya sudah di field "prompt" tiap scene.
        _vo_label_fix = ""
        if not lf_mod.is_longform_task(task):
            _vo_label_fix = (
                " Arahan visual/metadata HARUS memakai prefix label ('Visual:', "
                "'Format:', 'Location:', 'Cast:', 'On-screen text:', "
                "'Continuity:') — baris berlabel tidak dibacakan sebagai narasi; "
                "jangan tulis arahan visual sebagai prosa tanpa label.")
        system = (f"Kamu adalah agen '{agent_name}' di project '{project['name']}'. {jobdesk} "
                  "Perbaiki draft berikut sampai lolos semua aturan bible. "
                  "Keluarkan HANYA draft yang sudah diperbaiki, TANPA header atau catatan revisi di atasnya "
                  "(tanpa 'Berikut revisi', tanpa 'Revision'), dan PERTAHANKAN baris 'Judul:' dari draft asal "
                  "sebagai baris pertama bila ada." + _vo_label_fix)
        fixed, note = _call_chat_model(account_id, system, firmer + "\n\nDRAFT:\n" + draft)
        if fixed is None:
            _finish("pending", f"auto-fix gagal: {note}", worked=False)
            return {"executed": False, "reason": note or "model tidak tersedia"}
        with connect() as conn:
            conn.execute(
                "INSERT INTO project_memory (project_id, content, kind, created_at) "
                "VALUES (?, ?, 'agent_result', ?)",
                (project_id, fixed, now_iso()))
            conn.execute("UPDATE tasks SET revision = revision + 1 WHERE id = ?",
                         (task["id"],))
        result2 = qc_check(project_id, fixed, revision=task.get("revision", 0) + 1)
        if result2["passed"]:
            if lf_mod.is_longform_task(task):
                ok, reason = _materialize_longform_scenes(
                    project_id, task, fixed, account_id)
                if not ok:
                    _finish("pending", reason, worked=False)
                    return {"executed": False, "reason": reason}
            _finish("done", "QC lolos setelah auto-fix")
            return {"executed": True, "reason": "qc passed after fix"}
        if _is_shorts_task(task) and task.get("revision", 0) + 1 >= SHORTS_QC_MAX_REVISIONS:
            # 1x revisi Shorts sudah dipakai dan masih gagal — pakai draft
            # terbaik, rantai lanjut (tanpa needs_owner).
            _finish("done", "QC tidak lolos penuh — dipakai draft terbaik")
            _leader_log(project_id,
                        f"Task '{task['title']}' QC tidak lolos penuh setelah 1x revisi "
                        "— dipakai draft terbaik, rantai lanjut.")
            inbox_message(account_id, project_id, "info",
                          f"[Leader] Task '{task['title']}' QC tidak lolos penuh "
                          "setelah 1x revisi — dipakai draft terbaik, rantai lanjut "
                          "ke video/publish.")
            return {"executed": True, "reason": "qc best-effort"}
        _finish("pending",
                f"QC masih gagal setelah auto-fix — {len(result2['violations'])} pelanggaran",
                worked=False)
        return {"executed": False, "reason": "qc masih gagal"}

    if kind == "voice":
        # Langkah VO Shorts (4 Des 2026, perintah owner 14:29 WIB):
        # narasi dari draft naskah -> per baris speaker -> sintesis
        # dengan voice ID TERKUNCI (app/vo.py). Hari ini TIDAK ADA
        # provider TTS di container — bila sintesis tidak bisa, task
        # tetap SELESAI dengan skrip VO tersimpan (memory 'vo_script' +
        # file .md) + inbox yang menyebut persis apa yang kurang; rantai
        # LANJUT ke video/publish TANPA karaoke. JANGAN PERNAH memblokir
        # publish karena VO, dan JANGAN memakai nada placeholder.
        from pathlib import Path

        from . import vo as vo_mod
        from .media_store import attachment_path, chat_uploads_dir, store_bytes
        if lf_mod.is_longform_task(task):
            # --- VO long-form (5 Des 2026) ---
            # Narasi per scene dari memory 'lf_scenes' (bukan draft teks
            # bebas). Skrip + file VO memakai namespace long-form
            # (lf_vo_script / lf_vo_file / vo-longform-YYYY-MM-DD.mp3)
            # supaya tidak tertukar dengan Shorts di hari yang sama.
            # Tanpa provider TTS: task tetap SELESAI dengan skrip VO
            # tersimpan; rantai lanjut tanpa karaoke (pola Shorts).
            run_date = lf_mod.longform_date(task) or utcnow().date().isoformat()
            lf_scenes = _latest_lf_scenes(project_id, run_date)
            if not lf_scenes:
                _finish("pending", "tidak ada scene long-form untuk VO — menunggu QC lolos",
                        worked=False)
                return {"executed": False, "reason": "tidak ada scene long-form"}
            lines = [{"speaker": s["speaker"], "text": s["narration"]}
                     for s in lf_scenes.get("scenes") or []]
            usable, missing = [], []
            for i, line in enumerate(lines, start=1):
                try:
                    voice_id = vo_mod.voice_for_speaker(line["speaker"])
                except ValueError as e:
                    missing.append(f"scene {i} ({line['speaker']}): {e}")
                    continue
                usable.append({**line, "voice_id": voice_id,
                               "speed": vo_mod.speed_for_speaker(line["speaker"])})
            if missing:
                _leader_log(project_id,
                            f"Task '{task['title']}': baris VO yang tidak bisa disuarakan: "
                            + "; ".join(missing))
            if not usable:
                _finish("done", "semua baris VO long-form tidak bisa disuarakan — lihat Log")
                return {"executed": True, "reason": "tidak ada baris VO yang valid"}
            uploads = Path(chat_uploads_dir())
            uploads.mkdir(parents=True, exist_ok=True)
            line_files: list[Path] = []
            try:
                for line in usable:
                    tmp = uploads / f"vo-line-{uuid.uuid4().hex}.mp3"
                    vo_mod.synthesize_vo_line(line["text"], line["voice_id"],
                                              line["speed"], tmp)
                    line_files.append(tmp)
            except vo_mod.NoTTSProviderError as e:
                for p in line_files:
                    p.unlink(missing_ok=True)
                md = lf_mod.build_lf_vo_script_md(usable, run_date, project["name"])
                att = store_bytes(md.encode("utf-8"),
                                  lf_mod.lf_vo_script_filename(run_date))
                vo_script_path = attachment_path(att["stored_name"])
                with connect() as conn:
                    conn.execute(
                        "INSERT INTO project_memory (project_id, content, kind, created_at) "
                        "VALUES (?, ?, 'lf_vo_script', ?)",
                        (project_id, json.dumps({
                            "date": run_date, "path": vo_script_path,
                            "lines": [{"speaker": l["speaker"], "voice_id": l["voice_id"],
                                       "speed": l["speed"], "text": l["text"]}
                                      for l in usable],
                            "missing": missing}), now_iso()))
                # 5 Des 2026 — alasan jujur per provider: bila saklar Piper
                # aktif tapi sintesis gagal, sebut alasannya (bukan klaim
                # "tidak ada provider"); bila shortwave (default), teks
                # lama dipertahankan persis.
                reason = (f"sintesis Piper gagal — {e}"
                          if vo_mod.vo_provider() == "piper"
                          else "tidak ada provider TTS di container")
                note = (f"VO long-form belum bisa disintesis — {reason}; "
                        f"skrip VO tersimpan ({att['original_name']}, {len(usable)} baris)")
                _leader_log(project_id,
                            f"Task '{task['title']}': {note}. "
                            f"Audio bisa dibuat di luar lalu dipasang sebagai "
                            f"{lf_mod.lf_vo_audio_filename(run_date)} di chatroom project.")
                inbox_message_once(account_id, project_id, "info",
                                 f"[Leader — {project['name']}] VO Long-form {run_date} belum bisa "
                                 f"disintesis — {reason}. "
                                 f"Skrip VO tersimpan ({att['original_name']}, {len(usable)} baris) — "
                                 "buat audionya di luar lalu lampirkan "
                                 f"{lf_mod.lf_vo_audio_filename(run_date)} ke chatroom project ini.",
                                 dedup_prefix=f"[Leader — {project['name']}] VO Long-form "
                                             f"{run_date} belum bisa disintesis")
                _finish("done", note + " — rantai lanjut tanpa karaoke")
                return {"executed": True, "reason": "vo_tanpa_provider",
                        "vo_script": vo_script_path}
            final_path = uploads / f"vo-longform-{run_date}-{uuid.uuid4().hex}.mp3"
            vo_mod.concatenate_mp3(line_files, final_path)
            for p in line_files:
                p.unlink(missing_ok=True)
            ok, mean, detail = vo_mod.verify_audibility(final_path)
            if not ok:
                final_path.unlink(missing_ok=True)
                _finish("failed", f"VO long-form hasil sintesis tidak lolos audibilitas ({detail})")
                return {"executed": False,
                        "reason": f"VO tidak lolos audibilitas: {detail}"}
            duration = vo_mod.measure_duration(final_path)
            with connect() as conn:
                conn.execute(
                    "INSERT INTO project_memory (project_id, content, kind, created_at) "
                    "VALUES (?, ?, 'lf_vo_file', ?)",
                    (project_id, json.dumps({
                        "date": run_date, "path": str(final_path),
                        "duration": duration, "lines": len(usable),
                        "mean_db": mean}), now_iso()))
            _finish("done",
                    f"VO long-form selesai — {len(usable)} baris, {duration}s, mean {mean} dB")
            return {"executed": True, "reason": "vo_ready",
                    "vo_file": str(final_path)}
        with connect() as conn:
            draft_row = conn.execute(
                "SELECT * FROM project_memory WHERE project_id = ? AND kind = 'agent_result' "
                "ORDER BY id DESC LIMIT 1", (project_id,)).fetchone()
        if not draft_row:
            _finish("pending", "tidak ada draft naskah untuk VO — menunggu Script Writer",
                    worked=False)
            return {"executed": False, "reason": "tidak ada draft"}
        lines, warnings = vo_mod.parse_script_lines(draft_row["content"])
        if not lines:
            _finish("done", "tidak ada baris narasi yang bisa di-VO-kan dari draft")
            return {"executed": True, "reason": "tidak ada baris VO"}
        run_date = utcnow().date().isoformat()
        usable, missing = [], []
        for i, line in enumerate(lines, start=1):
            try:
                voice_id = vo_mod.voice_for_speaker(line["speaker"])
            except ValueError as e:
                missing.append(f"baris {i} ({line['speaker']}): {e}")
                continue
            usable.append({**line, "voice_id": voice_id,
                           "speed": vo_mod.speed_for_speaker(line["speaker"])})
        if missing:
            _leader_log(project_id,
                        f"Task '{task['title']}': baris VO yang tidak bisa disuarakan: "
                        + "; ".join(missing))
        if not usable:
            _finish("done", "semua baris VO tidak bisa disuarakan — lihat Log")
            return {"executed": True, "reason": "tidak ada baris VO yang valid"}
        uploads = Path(chat_uploads_dir())
        uploads.mkdir(parents=True, exist_ok=True)
        line_files: list[Path] = []
        try:
            for line in usable:
                tmp = uploads / f"vo-line-{uuid.uuid4().hex}.mp3"
                vo_mod.synthesize_vo_line(line["text"], line["voice_id"],
                                          line["speed"], tmp)
                line_files.append(tmp)
        except vo_mod.NoTTSProviderError as e:
            for p in line_files:
                p.unlink(missing_ok=True)
            md = vo_mod.build_vo_script_md(usable, run_date, project["name"])
            att = store_bytes(md.encode("utf-8"),
                              vo_mod.vo_script_filename(run_date))
            vo_script_path = attachment_path(att["stored_name"])
            with connect() as conn:
                conn.execute(
                    "INSERT INTO project_memory (project_id, content, kind, created_at) "
                    "VALUES (?, ?, 'vo_script', ?)",
                    (project_id, json.dumps({
                        "date": run_date, "path": vo_script_path,
                        "lines": [{"speaker": l["speaker"], "voice_id": l["voice_id"],
                                   "speed": l["speed"], "text": l["text"]}
                                  for l in usable],
                        "warnings": warnings, "missing": missing}), now_iso()))
            # 5 Des 2026 — alasan jujur per provider (lihat handler
            # long-form di atas): saklar Piper aktif tapi sintesis gagal
            # -> sebut alasannya; shortwave (default) -> teks lama persis.
            reason = (f"sintesis Piper gagal — {e}"
                      if vo_mod.vo_provider() == "piper"
                      else "tidak ada provider TTS di container")
            note = (f"VO belum bisa disintesis — {reason}; "
                    f"skrip VO tersimpan ({att['original_name']}, {len(usable)} baris)")
            _leader_log(project_id,
                        f"Task '{task['title']}': {note}. Yang kurang: endpoint HTTP "
                        "Shortwave ATAU model TTS di muse2api — keduanya belum tersedia. "
                        f"Audio bisa dibuat di luar lalu dipasang sebagai vo-{run_date}.mp3 "
                        "di chatroom project.")
            inbox_message_once(account_id, project_id, "info",
                             f"[Leader — {project['name']}] VO Short {run_date} belum bisa "
                             f"disintesis — {reason}. "
                             f"Skrip VO tersimpan ({att['original_name']}, {len(usable)} baris) — "
                             "buat audionya di luar lalu lampirkan "
                             f"vo-{run_date}.mp3 ke chatroom project ini.",
                             dedup_prefix=f"[Leader — {project['name']}] VO Short "
                                         f"{run_date} belum bisa disintesis")
            _finish("done", note + " — rantai lanjut tanpa karaoke")
            return {"executed": True, "reason": "vo_tanpa_provider",
                    "vo_script": vo_script_path}
        final_path = uploads / f"vo-{run_date}-{uuid.uuid4().hex}.mp3"
        vo_mod.concatenate_mp3(line_files, final_path)
        for p in line_files:
            p.unlink(missing_ok=True)
        ok, mean, detail = vo_mod.verify_audibility(final_path)
        if not ok:
            final_path.unlink(missing_ok=True)
            _finish("failed", f"VO hasil sintesis tidak lolos audibilitas ({detail})")
            return {"executed": False,
                    "reason": f"VO tidak lolos audibilitas: {detail}"}
        duration = vo_mod.measure_duration(final_path)
        with connect() as conn:
            conn.execute(
                "INSERT INTO project_memory (project_id, content, kind, created_at) "
                "VALUES (?, ?, 'vo_file', ?)",
                (project_id, json.dumps({
                    "date": run_date, "path": str(final_path),
                    "duration": duration, "lines": len(usable),
                    "mean_db": mean}), now_iso()))
        _finish("done",
                f"VO selesai — {len(usable)} baris, {duration}s, mean {mean} dB")
        return {"executed": True, "reason": "vo_ready",
                "vo_file": str(final_path)}

    if kind == "video":
        # Jalur Shorts otomatis (4 Des 2026): task video membuat media job
        # lewat jalur yang sama dengan chatroom — poller yang
        # menyelesaikan; tick TIDAK PERNAH blokir menunggu video selesai.
        job = _latest_video_job_for_task(task["id"])
        if lf_mod.is_longform_scene_task(task):
            # --- Video satu scene long-form (5 Des 2026) ---
            # Prompt scene diambil dari memory 'lf_scenes' (bukan dari
            # build_prompt). Job video dibuat 16:9 LANDSCAPE. Bila job
            # selesai, klip diperiksa QC rakitan (durasi/stream/hitam/
            # beku — lihat app/longform.check_clip); klip yang gagal
            # keras DIBUANG dan job ditandai gagal supaya dibuat job baru
            # (maks 3x, lalu needs_owner). Klip lolos dicatat di memory
            # 'lf_scene_video' (bukan 'video_file' Shorts) dan TIDAK
            # dibuatkan task publish — publish hanya dibuat task rakitan
            # setelah SEMUA scene jadi.
            run_date = lf_mod.longform_date(task) or utcnow().date().isoformat()
            n = lf_mod.scene_number(task)
            lf_scenes = _latest_lf_scenes(project_id, run_date)
            scene = next((s for s in (lf_scenes or {}).get("scenes") or []
                          if s["n"] == n), None)
            if scene is None:
                _finish("pending",
                        f"scene {n} tidak ditemukan di memory lf_scenes — menunggu QC lolos",
                        worked=False)
                return {"executed": False, "reason": "scene tidak ditemukan"}
            if job and job.get("status") in ("pending", "running"):
                _park()
                return {"executed": True, "reason": "video_masih_dibuat",
                        "job_id": job["id"]}
            if job and job.get("status") == "done":
                path = _video_file_for_job(job)
                if not path:
                    _finish("failed", "video scene selesai tapi file-nya tidak ditemukan di disk — coba lagi")
                    return {"executed": False, "reason": "video file hilang"}
                qc = lf_mod.check_clip(path)
                if qc["hard_fail"]:
                    with connect() as conn:
                        conn.execute(
                            "UPDATE media_jobs SET status = 'failed', error = ?, updated_at = ? "
                            "WHERE id = ?",
                            (f"QC rakitan: {qc['reason']}", now_iso(), job["id"]))
                    _leader_log(project_id,
                                f"Scene {n} long-form {run_date} DIBUANG dari rakitan: "
                                f"{qc['reason']} (klip {path}) — job baru akan dibuat.")
                    job = {**job, "status": "failed",
                           "error": f"QC rakitan: {qc['reason']}"}
                else:
                    for w in qc["warnings"]:
                        _leader_log(project_id,
                                    f"Scene {n} long-form {run_date}: peringatan QC rakitan: {w}.")
                    with connect() as conn:
                        conn.execute(
                            "INSERT INTO project_memory (project_id, content, kind, created_at) "
                            "VALUES (?, ?, 'lf_scene_video', ?)",
                            (project_id, json.dumps({
                                "date": run_date, "scene": n, "task_id": task["id"],
                                "job_id": job["id"], "path": path,
                                "duration": qc["duration"]}), now_iso()))
                    _finish("done", f"video scene {n} selesai — QC rakitan lolos ({path})")
                    return {"executed": True, "reason": "video_ready", "video_file": path}
            if job and job.get("status") == "failed":
                failed_count = _failed_video_jobs_for_task(task["id"])
                if failed_count >= MAX_REVISIONS:
                    with connect() as conn:
                        conn.execute("UPDATE tasks SET status = 'needs_owner', updated_at = ? "
                                     "WHERE id = ?", (now_iso(), task["id"]))
                        if agent:
                            _set_status(conn, agent["id"], "idle", True)
                    inbox_message(account_id, project_id, "urgent",
                                  f"[Leader] Task '{task['title']}' gagal membuat video 3x "
                                  f"(terakhir: {job.get('error') or 'tanpa keterangan'}) "
                                  "— butuh tindakan owner.")
                    _leader_log(project_id,
                                f"Task '{task['title']}' gagal membuat video setelah 3x — needs_owner")
                    return {"executed": False, "reason": "video gagal 3x"}
                _leader_log(project_id,
                            f"Task '{task['title']}': video job {job['id']} gagal "
                            f"({job.get('error') or 'tanpa keterangan'}) — coba lagi "
                            f"(percobaan {failed_count + 1}/3).")
            # Belum ada job (atau job terakhir gagal dan masih ada percobaan)
            # — buat job baru 16:9 dari prompt scene.
            with connect() as conn:
                room_id = _project_chatroom_id(conn, project_id)
            if not room_id:
                _finish("pending", "tidak ada chatroom project untuk video job", worked=False)
                return {"executed": False, "reason": "tidak ada chatroom project"}
            prompt = (scene["prompt"]
                      + "\n\nFORMAT VIDEO: horizontal 16:9 landscape format — "
                        "wide landscape orientation for a long-form YouTube video; "
                        "frame the subject for a wide landscape frame.")
            job, note = create_video_job(account_id, room_id, prompt,
                                         task_id=task["id"], project_id=project_id,
                                         aspect_ratio="16:9")
            if job is None:
                _finish("pending", f"video job tidak bisa dibuat: {note}", worked=False)
                return {"executed": False, "reason": note or "model video tidak tersedia"}
            with connect() as conn:
                conn.execute("UPDATE tasks SET status = 'pending', result_url = ?, updated_at = ? "
                             "WHERE id = ?", (f"video_job:{job['id']}", now_iso(), task["id"]))
            _leader_log(project_id,
                        f"Task '{task['title']}' ({agent_name}): video job {job['id']} dibuat "
                        f"(scene {n}, 16:9) — menunggu model video (poller).")
            return {"executed": True, "reason": "video_job_created", "job_id": job["id"]}
        if job and job.get("status") in ("pending", "running"):
            # Job sedang dibuat poller — jangan buat duplikat. Task tetap
            # pending; tick berikutnya mengecek lagi.
            _park()
            return {"executed": True, "reason": "video_masih_dibuat",
                    "job_id": job["id"]}
        if job and job.get("status") == "done":
            path = _video_file_for_job(job)
            if not path:
                _finish("failed", "video selesai tapi file-nya tidak ditemukan di disk — coba lagi")
                return {"executed": False, "reason": "video file hilang"}
            with connect() as conn:
                conn.execute(
                    "INSERT INTO project_memory (project_id, content, kind, created_at) "
                    "VALUES (?, ?, 'video_file', ?)",
                    (project_id, json.dumps({
                        "task_id": task["id"], "job_id": job["id"], "path": path,
                        "title": task["title"]}), now_iso()))
            pub = _create_shorts_publish_task(project_id)
            _finish("done", f"video selesai — file siap diupload ({path})"
                    + (f"; task publish '{pub['title']}' dibuat" if pub else ""))
            return {"executed": True, "reason": "video_ready", "video_file": path}
        if job and job.get("status") == "failed":
            # Job gagal. Coba lagi dengan job baru (maks 3x) — backend
            # video sering gagal sesaat; bila sudah 3x gagal, eskalasi ke
            # owner (bukan mengulang tanpa henti).
            failed_count = _failed_video_jobs_for_task(task["id"])
            if failed_count >= MAX_REVISIONS:
                with connect() as conn:
                    conn.execute("UPDATE tasks SET status = 'needs_owner', updated_at = ? "
                                 "WHERE id = ?", (now_iso(), task["id"]))
                    if agent:
                        _set_status(conn, agent["id"], "idle", True)
                inbox_message(account_id, project_id, "urgent",
                              f"[Leader] Task '{task['title']}' gagal membuat video 3x "
                              f"(terakhir: {job.get('error') or 'tanpa keterangan'}) "
                              "— butuh tindakan owner.")
                _leader_log(project_id,
                            f"Task '{task['title']}' gagal membuat video setelah 3x — needs_owner")
                return {"executed": False, "reason": "video gagal 3x"}
            _leader_log(project_id,
                        f"Task '{task['title']}': video job {job['id']} gagal "
                        f"({job.get('error') or 'tanpa keterangan'}) — coba lagi "
                        f"(percobaan {failed_count + 1}/3).")
        # Belum ada job (atau job terakhir gagal dan masih ada percobaan)
        # — buat job baru. Prompt dibangun sekali di sini.
        built = build_prompt(project_id,
                             "Buat prompt video untuk task ini (siap dipakai model video).",
                             task["title"])
        if _is_shorts_task(task):
            # Shorts HARUS vertikal 9:16 (perintah owner 4 Des 2026) —
            # instruksikan komposisi vertikal ke model video (prompt ini
            # yang dikirim ke model, dan tersimpan di memory
            # 'video_prompt_ready').
            built["prompt"] += ("\n\nFORMAT VIDEO: vertical 9:16 portrait "
                                "format — tall portrait orientation for "
                                "YouTube Shorts; frame the subject for a "
                                "narrow vertical frame.")
        with connect() as conn:
            conn.execute(
                "INSERT INTO project_memory (project_id, content, kind, created_at) "
                "VALUES (?, ?, 'video_prompt_ready', ?)",
                (project_id, built["prompt"], now_iso()))
            room_id = _project_chatroom_id(conn, project_id)
        if not room_id:
            _finish("pending", "tidak ada chatroom project untuk video job", worked=False)
            return {"executed": False, "reason": "tidak ada chatroom project"}
        job, note = create_video_job(account_id, room_id, built["prompt"],
                                     task_id=task["id"], project_id=project_id)
        if job is None:
            _finish("pending", f"video job tidak bisa dibuat: {note}", worked=False)
            return {"executed": False, "reason": note or "model video tidak tersedia"}
        with connect() as conn:
            conn.execute("UPDATE tasks SET status = 'pending', result_url = ?, updated_at = ? "
                         "WHERE id = ?", (f"video_job:{job['id']}", now_iso(), task["id"]))
        _leader_log(project_id,
                    f"Task '{task['title']}' ({agent_name}): video job {job['id']} dibuat — "
                    "menunggu model video (poller).")
        return {"executed": True, "reason": "video_job_created", "job_id": job["id"]}

    if kind == "assemble":
        # --- Rakitan long-form (5 Des 2026) ---
        # Gabung klip scene (ffmpeg concat, TANPA zoom-tail / TANPA
        # gambar diam — hanya klip video asli) + mux VO + karaoke
        # horizontal best-effort. Scene yang gagal total setelah 3x
        # (task videonya needs_owner) DILEWATI dengan catatan jujur di
        # Log — episode tetap dirakit tanpa scene itu, jangan mengarang
        # pengganti. QC frame (gading/kaki/loop) TIDAK diperiksa di sini
        # — tetap butuh mata manusia (lihat BUILD-REPORT).
        from pathlib import Path

        from . import karaoke as karaoke_mod
        from .media_store import chat_uploads_dir
        run_date = lf_mod.longform_date(task) or utcnow().date().isoformat()
        lf_scenes = _latest_lf_scenes(project_id, run_date)
        scenes = (lf_scenes or {}).get("scenes") or []
        if not scenes:
            _finish("pending", "tidak ada scene long-form untuk dirakit — menunggu QC lolos",
                    worked=False)
            return {"executed": False, "reason": "tidak ada scene long-form"}
        with connect() as conn:
            rows = conn.execute(
                "SELECT content FROM project_memory WHERE project_id = ? AND kind = 'lf_scene_video' "
                "ORDER BY id DESC", (project_id,)).fetchall()
            task_rows = conn.execute(
                "SELECT title, status FROM tasks WHERE project_id = ? AND title LIKE ?",
                (project_id, f"Video Long-form {run_date} Scene %")).fetchall()
        by_scene: dict[int, str] = {}
        for r in rows:
            try:
                data = json.loads(r["content"])
            except Exception:
                continue
            if data.get("date") != run_date:
                continue
            path = data.get("path")
            if path and os.path.isfile(path):
                by_scene.setdefault(data.get("scene"), path)
        status_by_scene: dict[int, str] = {}
        for t in task_rows:
            n = lf_mod.scene_number({"title": t["title"]})
            if n is not None:
                status_by_scene[n] = t["status"]
        skipped = [s["n"] for s in scenes
                   if s["n"] not in by_scene
                   and status_by_scene.get(s["n"]) == "needs_owner"]
        missing = [s["n"] for s in scenes
                   if s["n"] not in by_scene and s["n"] not in skipped]
        if missing:
            # Masih ada scene yang belum jadi — tunggu (task tetap
            # pending, tanpa spam inbox).
            _park()
            _leader_log_once(project_id,
                             f"Rakitan long-form {run_date} menunggu scene "
                             f"{', '.join(str(m) for m in missing)} selesai dibuat.",
                             window_hours=24)
            return {"executed": True, "reason": "menunggu scene"}
        if skipped:
            _leader_log(project_id,
                        f"Rakitan long-form {run_date}: scene "
                        f"{', '.join(str(s) for s in skipped)} DILEWATI (gagal total "
                        f"setelah 3x percobaan) — episode dirakit tanpa scene itu.")
        clip_paths = [by_scene[s["n"]] for s in scenes if s["n"] in by_scene]
        if not clip_paths:
            _finish("failed", "semua scene long-form gagal — tidak ada klip untuk dirakit")
            return {"executed": False, "reason": "semua scene gagal"}
        vo_path = karaoke_mod.latest_vo_file(project_id, scope="longform")
        uploads = Path(chat_uploads_dir())
        uploads.mkdir(parents=True, exist_ok=True)
        out_path = uploads / f"longform-{run_date}-{uuid.uuid4().hex}.mp4"
        try:
            result = lf_mod.assemble_episode(clip_paths, vo_path, out_path)
        except Exception as e:
            _finish("failed", f"rakitan long-form gagal: {e}")
            return {"executed": False, "reason": f"rakitan gagal: {e}"}
        final_path = result["path"]
        # Karaoke horizontal (best-effort — gagal/skip = episode tetap
        # publish dengan VO; TIDAK PERNAH memblokir).
        karaoke_note = ""
        try:
            kr = karaoke_mod.run_karaoke_for_longform(project_id, final_path)
            if kr["applied"]:
                final_path = kr["path"]
                karaoke_note = f"; karaoke diterapkan ({kr['reason']})"
            else:
                karaoke_note = f"; karaoke dilewati: {kr['reason']}"
        except Exception as e:
            karaoke_note = f"; karaoke gagal: {e}"
        with connect() as conn:
            conn.execute(
                "INSERT INTO project_memory (project_id, content, kind, created_at) "
                "VALUES (?, ?, 'lf_video_file', ?)",
                (project_id, json.dumps({
                    "date": run_date, "path": final_path,
                    "duration": result["duration"],
                    "scenes": len(clip_paths),
                    "skipped_scenes": skipped,
                    "vo": bool(vo_path)}), now_iso()))
        pub = _create_longform_publish_task(project_id, run_date)
        notes = "; ".join(result["notes"])
        _finish("done",
                f"episode long-form {run_date} dirakit — {len(clip_paths)} scene, "
                f"{result['duration']:.0f} dtk ({final_path})"
                + (f" — {notes}" if notes else "") + karaoke_note
                + (f"; task publish '{pub['title']}' dibuat" if pub else ""))
        return {"executed": True, "reason": "episode_ready", "video_file": final_path}

    if kind == "publish":
        # Jalur Shorts otomatis (4 Des 2026): upload video yang sudah jadi
        # ke YouTube. Task publish yang dibuat otomatis oleh video task
        # (judul diawali "Publish Short ") HANYA memakai jalur ini — tidak
        # pernah menyelesaikan diri tanpa upload.
        is_shorts = (task.get("title") or "").startswith(SHORTS_PUBLISH_TASK_PREFIX)
        is_longform = (task.get("title") or "").startswith(
            lf_mod.LONGFORM_PUBLISH_TASK_PREFIX)
        if is_longform:
            # Jalur long-form otomatis (5 Des 2026): upload EPISODE yang
            # sudah dirakit (memory 'lf_video_file' tanggal itu) sebagai
            # video panjang (watch URL, bukan Shorts). Karaoke SUDAH
            # diterapkan (atau dilewati) di rakitan — jangan ulangi di
            # sini. Task publish long-form HANYA memakai jalur ini.
            run_date = lf_mod.longform_date(task)
            ready = _latest_lf_video(project_id, run_date)
            publish_kwargs = {"is_short": False, "apply_karaoke": False}
        else:
            ready = _latest_ready_video(project_id)
            publish_kwargs = {}
        if ready:
            res = _publish_ready_video(task, project, account_id, ready,
                                       **publish_kwargs)
            if res.get("ok"):
                _finish("done",
                        f"ter-posting ke YouTube: {res['url']} (video {res['video_id']})")
                with connect() as conn:
                    conn.execute("UPDATE tasks SET result_url = ? WHERE id = ?",
                                 (res["url"], task["id"]))
                return {"executed": True, "reason": "posted", "posted": True,
                        "video_id": res["video_id"], "url": res["url"]}
            if res.get("gate_failed"):
                # GATE PUBLISH (perintah owner 4 Des 2026, 13:16 WIB):
                # judul/deskripsi tidak layak publik — JANGAN upload.
                # Task 'failed' supaya tick me-retry maks 3x (pola yang
                # sudah ada) lalu needs_owner; owner bisa memperbaiki
                # draft/judul lalu task jalan lagi. posted TIDAK ditandai.
                _leader_log(project_id,
                            f"Gate publish task '{task['title']}': {res['reason']} — upload DIBATALKAN.")
                inbox_message(account_id, project_id, "urgent",
                              f"[Leader — {project['name']}] Publish dibatalkan gate: "
                              f"{res['reason']} (task '{task['title']}'). "
                              "Perbaiki judul/deskripsi di draft, lalu task akan dicoba lagi.")
                _finish("failed", f"gate publish: {res['reason']} — upload TIDAK dilakukan")
                return {"executed": False, "reason": res["reason"]}
            if res.get("waiting"):
                # Belum bisa upload (tidak ada koneksi / file hilang) —
                # task tetap pending, tanpa spam inbox (eskalasi koneksi
                # sudah ditangani temuan config check di tick).
                _park()
                _leader_log_once(project_id,
                                 f"Task '{task['title']}': {res['reason']} — "
                                 "video menunggu (posted:false).", window_hours=24)
                return {"executed": True, "reason": res["reason"]}
            _finish("failed", f"upload YouTube gagal: {res['reason']}")
            return {"executed": False, "reason": res["reason"]}
        if is_shorts:
            # Belum ada video — tunggu (task tetap pending, tanpa spam inbox).
            _park()
            _leader_log_once(project_id,
                             f"Task '{task['title']}' menunggu video Short selesai dibuat.",
                             window_hours=24)
            return {"executed": True, "reason": "menunggu video"}
        if is_longform:
            # Belum ada episode — tunggu rakitan selesai (task tetap
            # pending, tanpa spam inbox).
            _park()
            _leader_log_once(project_id,
                             f"Task '{task['title']}' menunggu episode long-form selesai dirakit.",
                             window_hours=24)
            return {"executed": True, "reason": "menunggu episode"}
        # Publish task manual / non-Shorts: perilaku lama (jalankan jadwal
        # due / laporkan koneksi secara jujur).
        with connect() as conn:
            scheds = [dict(r) for r in conn.execute(
                "SELECT * FROM schedules WHERE project_id = ? AND enabled = 1",
                (project_id,)).fetchall()]
            hols = {r["date"] for r in conn.execute(
                "SELECT date FROM holidays WHERE project_id = ?",
                (project_id,)).fetchall()}
        # Jadwal tidak due di hari libur — publish tidak jalan di hari libur.
        due = [s for s in scheds if schedule_is_due(s, holidays=hols)]
        if due:
            with connect() as conn:
                result = run_schedule_now(conn, project, due[0], account_id)
            _finish("done", f"jadwal '{due[0]['name']}' dijalankan — posted={result['posted']}")
            return {"executed": True, "reason": "schedule run", "posted": result["posted"]}
        with connect() as conn:
            connected = [c for c in project_connections_for(conn, project_id, account_id)
                         if c.get("status") == "connected"]
        if not connected:
            _finish("done", "tidak ter-posting — tidak ada akun platform terhubung untuk project ini (posted:false)")
            return {"executed": True, "reason": "no connected account"}
        _finish("done", "tidak ada jadwal yang due — publish menunggu jadwal berikutnya")
        return {"executed": True, "reason": "no due schedule"}

    _leader_log_once(project_id,
                     f"Tidak ada eksekutor untuk kind '{kind or '-'}' (task '{task['title']}') — butuh owner.")
    _finish("pending", f"tidak ada eksekutor untuk kind '{kind or '-'}' — butuh owner",
            worked=False)
    return {"executed": False, "reason": "unknown kind"}


# Aturan leader 7 (disepakati owner 3 Des 2026): task project yang
# berjalan harus selalu diperbarui — minimal 3 hari ke depan sudah ada
# task/jadwalnya.
COVERAGE_HORIZON_DAYS = 3


def _coverage_prep_title(d_iso: str) -> str:
    return f"Persiapan konten {d_iso}: rencanakan dan siapkan tugas hari itu"


def _day_is_covered(conn, project_id: int, scheds: list, d: date,
                    project_tz) -> bool:
    """True bila tanggal d sudah ada yang mengisinya: jadwal aktif yang
    jatuh di hari itu, konten di content_calendar, atau task yang menyebut
    tanggal itu (mis. task persiapan leader)."""
    for s in scheds:
        if not s.get("enabled"):
            continue
        try:
            days = parse_days(s.get("days"))
        except ValueError:
            days = []
        if days:
            try:
                sched_tz = ZoneInfo(s.get("timezone") or "Asia/Jakarta")
            except Exception:
                sched_tz = ZoneInfo("Asia/Jakarta")
            weekday = datetime(d.year, d.month, d.day, 12, 0,
                               tzinfo=project_tz).astimezone(sched_tz).strftime("%a")
            if weekday not in days:
                continue
        return True
    row = conn.execute(
        "SELECT id FROM content_calendar WHERE project_id = ? AND date = ?",
        (project_id, d.isoformat())).fetchone()
    if row:
        return True
    row = conn.execute(
        "SELECT id FROM tasks WHERE project_id = ? AND title LIKE ?",
        (project_id, f"%{d.isoformat()}%")).fetchone()
    return bool(row)


def _ensure_three_day_coverage(project: dict) -> list:
    """Aturan leader 7: untuk project yang berjalan, pastikan minimal 3
    hari ke depan sudah ada task/jadwalnya. Hari yang masih kosong (bukan
    libur) mendapat SATU task persiapan — jujur merencanakan, bukan
    mengklaim konten sudah ada. Idempotent: judul yang sama tidak dibuat
    dua kali. Mengembalikan daftar (title, ter-assign) task yang dibuat.
    Membuka koneksi sendiri, jadi dipanggil di luar transaksi tulis lain
    supaya tidak berebut kunci SQLite (lihat aturan di leader_tick)."""
    try:
        project_tz = ZoneInfo(project.get("timezone") or "Asia/Jakarta")
    except Exception:
        project_tz = ZoneInfo("Asia/Jakarta")
    today = utcnow().astimezone(project_tz).date()
    created = []
    with connect() as conn:
        scheds = [dict(r) for r in conn.execute(
            "SELECT * FROM schedules WHERE project_id = ?", (project["id"],)).fetchall()]
        holidays = {r["date"] for r in conn.execute(
            "SELECT date FROM holidays WHERE project_id = ?", (project["id"],)).fetchall()}
        for offset in range(1, COVERAGE_HORIZON_DAYS + 1):
            d = today + timedelta(days=offset)
            d_iso = d.isoformat()
            if d_iso in holidays:
                continue
            if _day_is_covered(conn, project["id"], scheds, d, project_tz):
                continue
            title = _coverage_prep_title(d_iso)
            exists = conn.execute(
                "SELECT id FROM tasks WHERE project_id = ? AND title = ?",
                (project["id"], title)).fetchone()
            if exists:
                continue
            agent = assign_agent_for_kind(conn, project["id"], "plan")
            conn.execute(
                "INSERT INTO tasks (project_id, title, kind, agent_id, created_at, updated_at) "
                "VALUES (?, ?, 'plan', ?, ?, ?)",
                (project["id"], title, agent["id"] if agent else None,
                 now_iso(), now_iso()))
            created.append((title, bool(agent)))
    return created


# Penjaga task 'running' yang macet (5 Des 2026: task 19 macet di
# 'running' sejak 23:06 WIB — satu eksekusi tick mati tanpa
# menyelesaikan task, dan tick hanya mengambil task 'pending').
STALE_RUNNING_MINUTES = 15
# Hanya kind non-video yang boleh direset otomatis: video sah menunggu
# media job (poller, timeout 30 menit) dan rakitan/upload bisa lama.
_STALE_RESET_KINDS = ("research", "plan", "script", "content", "qc", "voice")


def _reset_stale_running_tasks(conn, project_id: int) -> list[dict]:
    """Reset task non-video yang macet di status 'running' lebih dari
    STALE_RUNNING_MINUTES ke 'pending' supaya tick berikutnya bisa
    mencoba lagi. Eksekusi sah terlama: 2 panggilan model x timeout
    90 dtk + overhead — jauh di bawah 15 menit. Task apa pun yang
    masih punya media job aktif TIDAK disentuh. Kembalikan daftar
    task yang direset (title, updated_at) — pemanggil yang menulis
    Log-nya sesudah koneksi ditutup (aturan tetap: jangan panggil
    _leader_log selagi transaksi tulis masih terbuka)."""
    rows = conn.execute(
        "SELECT id, title, kind, agent_id, updated_at FROM tasks "
        "WHERE project_id = ? AND status = 'running'",
        (project_id,)).fetchall()
    reset: list[dict] = []
    for r in rows:
        if r["kind"] not in _STALE_RESET_KINDS:
            continue
        try:
            updated = datetime.fromisoformat(r["updated_at"])
        except Exception:
            continue
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        if (utcnow() - updated).total_seconds() < STALE_RUNNING_MINUTES * 60:
            continue
        active_job = conn.execute(
            "SELECT id FROM media_jobs WHERE task_id = ? "
            "AND status IN ('pending', 'running')", (r["id"],)).fetchone()
        if active_job:
            continue
        conn.execute("UPDATE tasks SET status = 'pending', updated_at = ? WHERE id = ?",
                     (now_iso(), r["id"]))
        if r["agent_id"]:
            conn.execute("UPDATE agents SET status = 'idle' WHERE id = ?", (r["agent_id"],))
        reset.append({"title": r["title"], "updated_at": r["updated_at"]})
    return reset


def _execute_task_guarded(task, account_id, project_id):
    """Panggil execute_agent_task; bila eksekutor melempar exception tak
    terduga (bukan kegagalan model biasa — itu sudah ditangani di dalam
    eksekutor), kembalikan task ke 'pending' + catat alasannya — jangan
    pernah membiarkan task macet di 'running'. Hanya task yang MASIH
    berstatus 'running' yang direset (bila _finish sudah berhasil
    sebelum exception, statusnya dibiarkan). Backstop-nya penjaga
    _reset_stale_running_tasks di tick berikutnya."""
    try:
        return execute_agent_task(task, account_id)
    except Exception as e:
        parked = False
        try:
            with connect() as conn:
                cur = row_to_dict(conn.execute(
                    "SELECT status FROM tasks WHERE id = ?", (task["id"],)).fetchone())
                if cur and cur["status"] == "running":
                    conn.execute(
                        "UPDATE tasks SET status = 'pending', updated_at = ? WHERE id = ?",
                        (now_iso(), task["id"]))
                    if task.get("agent_id"):
                        conn.execute("UPDATE agents SET status = 'idle' WHERE id = ?",
                                     (task["agent_id"],))
                    parked = True
        except Exception:
            pass
        _leader_log(project_id,
                    f"Task '{task['title']}': eksekutor gagal tak terduga ({e}) — "
                    + ("task dikembalikan ke pending."
                       if parked else "status task dibiarkan (sudah bukan 'running')."))
        return {"executed": False, "reason": f"eksekutor gagal: {e}"}


def leader_tick(project_id: int, account_id: int) -> dict:
    """Satu putaran kerja leader: cek konfigurasi, waktu, jadwal, konten,
    dan token YouTube. Idempotent; tidak pernah melakukan aksi terlarang.
    Boleh dipanggil manual walau otomatisasi OFF — tick sendiri menghormati
    toggle untuk menjalankan jadwal."""
    with connect() as conn:
        project = row_to_dict(conn.execute(
            "SELECT * FROM projects WHERE id = ? AND account_id = ?",
            (project_id, account_id)).fetchone())
    if not project:
        raise ValueError("project not found")
    now = utcnow()
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM leader_ticks WHERE project_id = ?", (project_id,)).fetchone())
        if row and row["running"]:
            started = None
            try:
                started = datetime.fromisoformat(row["started_at"]) if row.get("started_at") else None
            except Exception:
                started = None
            if started:
                if started.tzinfo is None:
                    started = started.replace(tzinfo=timezone.utc)
                if (now - started).total_seconds() < 600:
                    return {"project_id": project_id, "skipped": "tick already running"}
        conn.execute(
            "INSERT INTO leader_ticks (project_id, last_tick_at, running, started_at) "
            "VALUES (?, ?, 1, ?) ON CONFLICT(project_id) DO UPDATE SET running = 1, started_at = excluded.started_at",
            (project_id, now_iso(), now_iso()))
    counts = {"checked": 0, "tasks_created": 0, "tasks_assigned": 0,
              "tasks_executed": 0, "schedules_run": 0, "schedules_skipped": 0, "escalated": 0}
    failed_executions = 0
    result = None
    try:
        with connect() as conn:
            leader = get_leader(conn, project_id)
            if not leader:
                create_leader(conn, project_id, project["name"])
            conn.execute(
                "UPDATE agents SET status = 'working', last_worked_at = ? "
                "WHERE project_id = ? AND role = 'leader'",
                (now_iso(), project_id))
        _leader_log(project_id, "Leader tick dimulai.")

        # (a) Config check — temuan yang bisa diperbaiki agen jadi task,
        # yang butuh owner jadi inbox + usulan (bukan task pura-pura bisa).
        with connect() as conn:
            findings, proposals, missing = _compute_findings(conn, project, account_id)
        counts["checked"] += len(findings)
        GAP_TASK = {
            "template": ("plan", "Tentukan niche/template project"),
            "bible": ("research", "Riset bible yang cocok untuk project ini"),
            "schedule": ("plan", "Buat jadwal otomatisasi project"),
        }
        GAP_OWNER = {
            "connection": ("connect_platform", "Hubungkan akun platform agar konten bisa dikirim"),
            "provider": ("set_provider_key", "Isi API key provider agar model bisa dipakai"),
        }
        for key in missing:
            if key == "leader":
                continue  # leader sudah dibuat di atas
            if key in GAP_TASK:
                kind, title = GAP_TASK[key]
                no_agent = False
                with connect() as conn:
                    # Idempotent: jangan buat ulang task yang sama bila sudah
                    # dicoba dalam 24 jam terakhir (apa pun hasilnya) —
                    # kalau tidak, tick tiap 5 menit membanjiri task yang
                    # sama sementara gap-nya (mis. bible belum di-assign)
                    # memang belum tertutup.
                    existing = conn.execute(
                        "SELECT id FROM tasks WHERE project_id = ? AND title = ? "
                        "AND created_at >= datetime('now', '-24 hours')",
                        (project_id, title)).fetchone()
                    if existing:
                        continue
                    agent = assign_agent_for_kind(conn, project_id, kind)
                    conn.execute(
                        "INSERT INTO tasks (project_id, title, kind, agent_id, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (project_id, title, kind, agent["id"] if agent else None,
                         now_iso(), now_iso()))
                    counts["tasks_created"] += 1
                    if agent:
                        counts["tasks_assigned"] += 1
                    else:
                        no_agent = True
                # Log DI LUAR transaksi tulis di atas: _leader_log membuka
                # koneksi sendiri — memanggilnya di dalam blok `with`
                # membuat dua penulis SQLite berebut kunci (deadlock 30 dtk
                # lalu "database is locked"). Aturan tetap: jangan pernah
                # memanggil helper yang membuka koneksi sendiri selagi
                # transaksi tulis masih terbuka.
                if no_agent:
                    _leader_log(project_id,
                                f"Task '{title}' dibuat tapi tidak ada agen "
                                f"'{KIND_TO_AGENT.get(kind)}' di project ini.")
            elif key in GAP_OWNER:
                action, detail = GAP_OWNER[key]
                sent = inbox_message_once(account_id, project_id, "info",
                    f"[Leader — {project['name']}] Checklist belum lengkap: {detail}")
                if sent:
                    counts["escalated"] += 1
                with connect() as conn:
                    existing = conn.execute(
                        "SELECT id FROM proposals WHERE project_id = ? AND action = ? AND status = 'pending'",
                        (project_id, action)).fetchone()
                    if not existing:
                        conn.execute(
                            "INSERT INTO proposals (project_id, account_id, action, detail, created_at) "
                            "VALUES (?, ?, ?, ?, ?)",
                            (project_id, account_id, action, detail, now_iso()))
        for f in findings:
            if f["kind"] in ("connection_expiring", "connection_error", "connection_effective",
                             "schedule_failed"):
                sent = inbox_message_once(account_id, project_id, "urgent",
                    f"[Leader — {project['name']}] {f['detail']}",
                    dedup_prefix=_finding_dedup_prefix(project['name'], f))
                if sent:
                    counts["escalated"] += 1
        for prop in proposals:
            if prop["action"] == "create_leader":
                continue
            with connect() as conn:
                existing = conn.execute(
                    "SELECT id FROM proposals WHERE project_id = ? AND action = ? AND detail = ? AND status = 'pending'",
                    (project_id, prop["action"], prop["detail"])).fetchone()
                if not existing:
                    conn.execute(
                        "INSERT INTO proposals (project_id, account_id, action, detail, created_at) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (project_id, account_id, prop["action"], prop["detail"], now_iso()))
                    counts["escalated"] += 1

        # (b) Time check — timezone project valid? jadwal yang zonanya
        # beda dari project dicatat.
        try:
            ZoneInfo(project.get("timezone") or "Asia/Jakarta")
        except Exception:
            _leader_log(project_id,
                        f"Timezone project '{project.get('timezone')}' tidak valid — dipakai Asia/Jakarta.",
                        kind="warning")
            counts["escalated"] += 1
        with connect() as conn:
            scheds = [dict(r) for r in conn.execute(
                "SELECT * FROM schedules WHERE project_id = ?", (project_id,)).fetchall()]
        counts["checked"] += len(scheds)
        for s in scheds:
            info = schedule_times(s["time"], s.get("timezone") or "Asia/Jakarta")
            if s.get("timezone") and s["timezone"] != project.get("timezone"):
                _leader_log_once(project_id,
                    f"Jadwal '{s['name']}' memakai timezone {s['timezone']} "
                    f"(project: {project.get('timezone')}) — WIB {info['wib']}.")

        # (c) Scheduler check — hanya jadwal yang due; toggle OFF dan
        # hari libur dilewati (dicatat, tidak dijalankan).
        with connect() as conn:
            holidays = {r["date"] for r in conn.execute(
                "SELECT date FROM holidays WHERE project_id = ?", (project_id,)).fetchall()}
        for s in scheds:
            if not s.get("enabled"):
                continue
            if not schedule_is_due(s):
                continue
            try:
                local_date = utcnow().astimezone(
                    ZoneInfo(s.get("timezone") or "Asia/Jakarta")).date().isoformat()
            except Exception:
                local_date = utcnow().date().isoformat()
            if local_date in holidays:
                _leader_log_once(project_id,
                    f"Jadwal '{s['name']}' due tapi hari ini libur ({local_date}) — dilewati.")
                counts["schedules_skipped"] += 1
                continue
            if not project["automation_enabled"]:
                _leader_log_once(project_id,
                    f"Otomatisasi OFF — jadwal '{s['name']}' dilewati (due tapi tidak dijalankan).")
                counts["schedules_skipped"] += 1
                continue
            with connect() as conn:
                result = run_schedule_now(conn, project, s, account_id)
            counts["schedules_run"] += 1
            # Jalur long-form otomatis (5 Des 2026): run_schedule_now
            # membuat rantai long-form dan mengembalikannya di
            # result["chain"] (bila flag aktif) — catat di hitungan tick
            # supaya Log + statistik jujur.
            lf_created = (result or {}).get("chain") or []
            if lf_created:
                counts["tasks_created"] += len(lf_created)
                counts["tasks_assigned"] += sum(
                    1 for t in lf_created if t.get("agent_id"))
                _leader_log(project_id,
                            f"Jadwal long-form '{s['name']}' due — rantai long-form "
                            f"{local_date} dibuat ({len(lf_created)} task awal: riset, "
                            "naskah, QC, VO; video per scene + rakitan + publish "
                            "dibuat eksekutor berikutnya).")
            # Jalur Shorts otomatis (4 Des 2026): jadwal Shorts yang due
            # membuat RANTAI LENGKAP hari ini (riset -> naskah -> QC ->
            # video) — dieksekusi berurutan di content check (d) pada
            # tick yang SAMA (video job dibuat, poller yang
            # menyelesaikan; task publish dibuat saat video selesai).
            created = []
            with connect() as conn:
                if _is_shorts_schedule(conn, project, s, account_id):
                    created = _create_shorts_chain(conn, project, s, account_id,
                                                   local_date)
            if created:
                counts["tasks_created"] += len(created)
                counts["tasks_assigned"] += sum(
                    1 for t in created if t.get("agent_id"))
                _leader_log(project_id,
                            f"Jadwal Shorts '{s['name']}' due — rantai Shorts "
                            f"{local_date} dibuat ({len(created)} task: riset, "
                            "naskah, QC, VO, video).")

        # (d) Content check — task pending bertugas ke agen; task gagal
        # di-retry maks 3x; yang sudah needs_owner tidak disentuh.
        # Penjaga 5 Des 2026: bebaskan task non-video yang macet di
        # 'running' lebih dari 15 menit (task 19 macet sejak 23:06 WIB)
        # supaya bisa dieksekusi tick ini juga.
        with connect() as conn:
            stale = _reset_stale_running_tasks(conn, project_id)
        for s in stale:
            _leader_log(project_id,
                        f"Task '{s['title']}' macet di status running sejak "
                        f"{s['updated_at']} — direset ke pending.")
            counts["tasks_reset"] = counts.get("tasks_reset", 0) + 1
        with connect() as conn:
            pending = [dict(r) for r in conn.execute(
                "SELECT * FROM tasks WHERE project_id = ? AND status = 'pending' ORDER BY id",
                (project_id,)).fetchall()]
            failed = [dict(r) for r in conn.execute(
                "SELECT * FROM tasks WHERE project_id = ? AND status = 'failed' ORDER BY id",
                (project_id,)).fetchall()]
        counts["checked"] += len(pending) + len(failed)
        for t in pending:
            if not t.get("agent_id"):
                with connect() as conn:
                    agent = assign_agent_for_kind(conn, project_id, t.get("kind") or "")
                    if agent:
                        conn.execute("UPDATE tasks SET agent_id = ? WHERE id = ?",
                                     (agent["id"], t["id"]))
                        t["agent_id"] = agent["id"]
                        counts["tasks_assigned"] += 1
            if not t.get("agent_id"):
                continue
            res = _execute_task_guarded(t, account_id, project_id)
            if res.get("executed"):
                counts["tasks_executed"] += 1
            else:
                failed_executions += 1
        for t in failed:
            # Eksekusi dulu, baru revisi — supaya bila revisi ke-3 ini yang
            # membuat task jadi needs_owner, pesan eskalasinya membawa alasan
            # gagal SEBENARNYA dari eksekusi barusan (bukan kalimat umum).
            res = _execute_task_guarded(dict(t, status="pending"), account_id, project_id)
            if res.get("executed"):
                counts["tasks_executed"] += 1
                continue
            with connect() as conn:
                cur = row_to_dict(conn.execute(
                    "SELECT status FROM tasks WHERE id = ?", (t["id"],)).fetchone())
            if cur and cur["status"] == "needs_owner":
                # Eksekusi sendiri sudah menaikkan ke needs_owner + melapor
                # (jalur QC 3x) — jangan eskalasi dua kali untuk task yang sama.
                counts["escalated"] += 1
                continue
            with connect() as conn:
                rev = task_revise(conn, account_id, project_id, t,
                                  reason=res.get("reason"))
            if rev["status"] == "needs_owner":
                counts["escalated"] += 1
            else:
                failed_executions += 1

        # (e) Refresh token OAuth — koneksi OAuth EFEKTIF project (youtube,
        # gdrive, calendar, email) yang hampir habis; gagal refresh = error
        # + lapor urgent, dan koneksi TIDAK pernah ditandai sehat bila
        # refresh gagal. GitHub tidak masuk: tokennya tidak kedaluwarsa.
        with connect() as conn:
            oauth_rows = [c for c in project_connections_for(conn, project_id, account_id)
                          if c.get("auth_method") == "oauth" and c.get("status") == "connected"
                          and c.get("platform") in ("youtube", "gdrive", "calendar", "email")]
        for row in oauth_rows:
            exp = row.get("expires_at")
            try:
                left = (datetime.fromisoformat(exp) - utcnow()).total_seconds() if exp else 0
            except Exception:
                left = 0
            if left > 600:
                continue
            label = {"youtube": "YouTube", "gdrive": "Drive",
                     "calendar": "Kalender", "email": "Gmail"}.get(row.get("platform"),
                                                                   row.get("platform"))
            try:
                from .routers.resources import _google_refresh_tokens  # local import: avoid cycle
                _google_refresh_tokens(row)
                _leader_log(project_id,
                            f"Token {label} '{row.get('account_name')}' di-refresh (sisa {int(left)} dtk).")
            except Exception as e:
                detail = getattr(e, "detail", str(e))
                with connect() as conn:
                    conn.execute("UPDATE connections SET status = 'error' WHERE id = ?",
                                 (row["id"],))
                leader_error_report(account_id, project_id,
                                    f"Refresh token {label} gagal: {detail}")
                counts["escalated"] += 1

        # (g) Persiapan kalender — event 7 hari ke depan: satu task
        # persiapan per event + mark priority hijau 3 hari sebelumnya.
        # Idempotent: judul task sama tidak dibuat dua kali; event yang
        # sudah lewat tidak disentuh. Seed tanggal nyata dijalankan dulu
        # (best-effort) supaya persiapan jalan walau kalender belum dibuka.
        try:
            with connect() as conn:
                seed_calendar_dates(conn, project_id)
        except Exception:
            pass
        today = utcnow().date()
        horizon = today + timedelta(days=7)
        with connect() as conn:
            upcoming = [dict(r) for r in conn.execute(
                "SELECT * FROM calendar_events WHERE project_id = ? AND kind = 'event' "
                "AND date >= ? AND date <= ? ORDER BY date",
                (project_id, today.isoformat(), horizon.isoformat())).fetchall()]
        for ev in upcoming:
            title = f"Persiapan {ev['title']} ({ev['date']}): siapkan konten dan jadwal"
            with connect() as conn:
                exists = conn.execute(
                    "SELECT id FROM tasks WHERE project_id = ? AND title = ?",
                    (project_id, title)).fetchone()
                if exists:
                    continue
                agent = assign_agent_for_kind(conn, project_id, "plan")
                conn.execute(
                    "INSERT INTO tasks (project_id, title, kind, agent_id, created_at, updated_at) "
                    "VALUES (?, ?, 'plan', ?, ?, ?)",
                    (project_id, title, agent["id"] if agent else None,
                     now_iso(), now_iso()))
                counts["tasks_created"] += 1
                if agent:
                    counts["tasks_assigned"] += 1
            _leader_log(project_id, f"Persiapan kalender: task '{title}' dibuat.")
            ev_date = date.fromisoformat(ev["date"])
            for delta in (3, 2, 1):
                d = ev_date - timedelta(days=delta)
                if d < today:
                    continue
                with connect() as conn:
                    has = conn.execute(
                        "SELECT id FROM calendar_events WHERE project_id = ? AND date = ? "
                        "AND kind = 'priority' AND title = ?",
                        (project_id, d.isoformat(), f"Persiapan {ev['title']}")).fetchone()
                    if not has:
                        conn.execute(
                            "INSERT INTO calendar_events (project_id, date, kind, title, note, "
                            "source, created_at) VALUES (?, ?, 'priority', ?, ?, 'leader', ?)",
                            (project_id, d.isoformat(), f"Persiapan {ev['title']}",
                             f"{delta} hari sebelum {ev['title']} ({ev['date']}) — "
                             "prioritaskan eksekusi.",
                             now_iso()))

        # (h) Cakupan 3 hari ke depan (aturan leader 7, 3 Des 2026) —
        # hanya project yang berjalan (otomatisasi ON): tiap hari dalam
        # 3 hari ke depan yang masih kosong mendapat satu task persiapan.
        # Tidak menyentuh jadwal, tidak mengubah task yang ada, tidak
        # mem-publish apa pun. Task dibuat SETELAH content check (d),
        # jadi dieksekusi di tick berikutnya — sama seperti persiapan
        # kalender di (g).
        if project["automation_enabled"]:
            for title, assigned in _ensure_three_day_coverage(project):
                counts["tasks_created"] += 1
                if assigned:
                    counts["tasks_assigned"] += 1
                _leader_log(project_id,
                            f"Cakupan 3 hari: task '{title}' dibuat — hari itu belum ada jadwal/task.")

        # (f) Summary — satu baris log + SATU pesan inbox bila ada yang
        # butuh perhatian owner.
        needs_attention = (counts["escalated"] > 0 or failed_executions > 0
                           or counts["schedules_skipped"] > 0)
        summary = (f"Tick {project['name']}: {counts['checked']} diperiksa, "
                   f"{counts['tasks_created']} task dibuat, {counts['tasks_executed']} task dijalankan, "
                   f"{failed_executions} task gagal dijalankan, "
                   f"{counts['schedules_run']} jadwal jalan, {counts['schedules_skipped']} jadwal dilewati, "
                   f"{counts['escalated']} butuh owner.")
        _leader_log(project_id, summary)
        # 6 Des 2026, pangkas spam Pesan: ringkasan tick TIDAK lagi
        # dikirim ke Pesan — isinya sudah ada di Log project, dan
        # masalah sungguhan sudah punya pesannya sendiri (eskalasi /
        # leader_error_report). Sebelumnya tiap tick (5 menit) yang
        # bermasalah menulis satu pesan — 65 pesan dalam sehari.
        result = {"project_id": project_id, **counts,
                  "failed_executions": failed_executions,
                  "needs_attention": needs_attention, "summary": summary}
    except Exception as e:
        _leader_log(project_id, f"Leader tick gagal: {e}", kind="error")
        if project:
            leader_error_report(account_id, project_id, f"Leader tick gagal: {e}")
        result = {"project_id": project_id, "error": str(e)[:200], **counts}
    finally:
        with connect() as conn:
            conn.execute(
                "UPDATE leader_ticks SET running = 0, last_tick_at = ? WHERE project_id = ?",
                (now_iso(), project_id))
            conn.execute(
                "UPDATE agents SET status = 'active' WHERE project_id = ? AND role = 'leader'",
                (project_id,))
        # Notifikasi owner (6 Des 2026): kirim antrean forwarding urgent
        # yang dibuat di dalam transaksi tick (mis. eskalasi task_revise)
        # — semua transaksi itu sudah commit di titik ini. Tidak pernah
        # melempar; kegagalan dicatat notify sendiri di project_log.
        try:
            notify_mod.flush_notification_queue()
        except Exception:
            pass
    return result


def tick_all_automation() -> dict:
    """Satu putaran loop latar: tick semua project yang otomatisasinya ON
    (semua akun). Toggle global OFF menghentikan semuanya. Satu project
    gagal tidak menghentikan yang lain."""
    with connect() as conn:
        projects = [dict(r) for r in conn.execute(
            "SELECT * FROM projects WHERE automation_enabled = 1 AND status = 'active'").fetchall()]
    results = []
    for p in projects:
        try:
            with connect() as conn:
                glob = conn.execute(
                    "SELECT automation_global FROM global_settings WHERE account_id = ?",
                    (p["account_id"],)).fetchone()
            if glob and not glob["automation_global"]:
                continue
            results.append(leader_tick(p["id"], p["account_id"]))
        except Exception as e:
            results.append({"project_id": p["id"], "error": str(e)[:200]})
    return {"ticked": len(results), "results": results}


def project_readiness(conn, project: dict) -> dict:
    """Readiness project, dihitung LIVE dari state nyata (gaya ASY §11,
    disesuaikan ke HAFIZTECH — tanpa payout/budget): aksi owner terbuka
    untuk project ini + tugas macet (failed/needs_owner) + gap checklist.
    Skor: 100 dikurangi 20 per aksi terbuka, 15 per tugas macet, 5 per gap
    checklist (batas bawah 0). ready = tidak ada aksi terbuka dan tidak ada
    tugas macet (mengikuti definisi ASY)."""
    from .routers.projects import compute_checklist  # local import: avoid cycle
    pid = project["id"]
    open_actions = [dict(r) for r in conn.execute(
        "SELECT id, title FROM action_items WHERE project_id = ? "
        "AND status IN ('open', 'needs_attention')", (pid,)).fetchall()]
    failed_scheds = [dict(r) for r in conn.execute(
        "SELECT id, name FROM schedules WHERE project_id = ? AND last_status = 'failed'",
        (pid,)).fetchall()]
    stuck = [dict(r) for r in conn.execute(
        "SELECT id, title FROM tasks WHERE project_id = ? AND status IN ('failed', 'needs_owner')",
        (pid,)).fetchall()]
    checklist = compute_checklist(conn, project)
    gaps = [c["label"] for c in checklist if not c["done"]]
    action_titles = [a["title"] for a in open_actions] + [
        f"Jadwal '{s['name']}' gagal" for s in failed_scheds]
    score = max(0, 100 - 20 * len(action_titles) - 15 * len(stuck) - 5 * len(gaps))
    return {"project_id": pid, "score": score,
            "ready": not action_titles and not stuck,
            "open_actions": action_titles,
            "stuck_tasks": [t["title"] for t in stuck],
            "checklist_gaps": gaps, "checked_at": now_iso()}


def leader_knowledge_snapshot(conn, project_id: int, account_id: int) -> str:
    """Ringkasan keadaan live project untuk system prompt leader — supaya
    leader menjawab dari data nyata, bukan dari kira-kira. Ringkas (maks
    10 item per daftar) supaya prompt tidak membengkak. Hanya dibaca saat
    membangun prompt; tidak disimpan."""
    from .routers.projects import compute_checklist  # local import: avoid cycle
    project = row_to_dict(conn.execute(
        "SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone())
    if not project:
        return "Project tidak ditemukan."
    lines = [
        f"Project: {project['name']} (niche: {project.get('niche') or '-'}, "
        f"timezone: {project.get('timezone') or '-'}, "
        f"otomatisasi: {'ON' if project.get('automation_enabled') else 'OFF'}, "
        f"status: {project.get('status')})",
    ]
    checklist = compute_checklist(conn, project)
    done = [c["label"] for c in checklist if c["done"]]
    missing = [c["label"] for c in checklist if not c["done"]]
    lines.append(f"Checklist selesai: {', '.join(done) or '-'}")
    lines.append(f"Checklist kurang: {', '.join(missing) or '-'}")
    eff = project_connections_for(conn, project_id, account_id)
    if eff:
        parts = []
        for c in eff[:10]:
            dl = None
            if c.get("expires_at"):
                try:
                    dl = (datetime.fromisoformat(c["expires_at"]).date()
                          - utcnow().date()).days
                except Exception:
                    dl = None
            parts.append(f"{c['platform']} ({c.get('account_name')}) — {c.get('status')}"
                         + (f", sisa {dl} hari" if dl is not None else ""))
        lines.append("Koneksi efektif: " + "; ".join(parts))
    else:
        lines.append("Koneksi efektif: tidak ada")
    provs = [dict(r) for r in conn.execute(
        "SELECT * FROM providers WHERE account_id = ?", (account_id,)).fetchall()]
    if provs:
        for p in provs[:10]:
            models = [dict(m) for m in conn.execute(
                "SELECT model, modality FROM provider_models WHERE provider_id = ?",
                (p["id"],)).fetchall()]
            lines.append(
                f"Provider {p['name']} ({p['type']}): "
                + (", ".join(f"{m['model']} [{m['modality']}]" for m in models)
                   or "belum ada model")
                + (" — TANPA API KEY" if not p.get("api_key") else ""))
    else:
        lines.append("Provider: belum ada")
    for mod in ("chat", "image", "video"):
        picked = router_pick(account_id, mod)
        m = picked.get("model")
        lines.append("Router " + mod + ": " + (
            f"{m['model']} ({m.get('provider_name')})" if m
            else "belum dipilih — " + (picked.get("notice") or "")))
    scheds = [dict(r) for r in conn.execute(
        "SELECT * FROM schedules WHERE project_id = ? ORDER BY id", (project_id,)).fetchall()]
    if scheds:
        for s in scheds[:10]:
            lines.append(
                f"Jadwal '{s['name']}': {s['time']} {s.get('timezone')} "
                f"hari {s.get('days') or 'setiap hari'} — "
                f"{'aktif' if s.get('enabled') else 'nonaktif'}, "
                f"terakhir: {s.get('last_status') or '-'}, "
                f"jatuh tempo sekarang: {'YA' if schedule_is_due(s) else 'tidak'}")
    else:
        lines.append("Jadwal: belum ada")
    # Kalender 14 hari ke depan (event/libur/prioritas/jadwal/konten) —
    # supaya jawaban chat leader mengacu ke tanggal nyata, bukan kira-kira.
    today = utcnow().date()
    horizon = (today + timedelta(days=14)).isoformat()
    cal = build_calendar_view(conn, project_id, today.isoformat(), horizon)
    if cal["marks"]:
        lines.append("Kalender 14 hari ke depan:")
        by_date: dict = {}
        for m in cal["marks"][:40]:
            by_date.setdefault(m["date"], []).append(f"{m['kind']}: {m['title']}")
        for d in sorted(by_date)[:14]:
            lines.append(f"  {d}: " + "; ".join(by_date[d]))
    else:
        lines.append("Kalender 14 hari ke depan: tidak ada event/jadwal/libur")
    counts = conn.execute(
        "SELECT status, COUNT(*) n FROM tasks WHERE project_id = ? GROUP BY status",
        (project_id,)).fetchall()
    lines.append("Tugas: " + (", ".join(f"{r['status']}={r['n']}" for r in counts)
                               if counts else "belum ada"))
    failed = [dict(r) for r in conn.execute(
        "SELECT title, kind, revision FROM tasks WHERE project_id = ? "
        "AND status IN ('failed', 'needs_owner') ORDER BY id DESC LIMIT 10",
        (project_id,)).fetchall()]
    if failed:
        lines.append("Tugas gagal: " + "; ".join(
            f"'{t['title']}' ({t.get('kind') or '-'}, rev {t.get('revision', 0)})"
            for t in failed))
    agents = [dict(r) for r in conn.execute(
        "SELECT name, role, status, last_worked_at FROM agents WHERE project_id = ? "
        "ORDER BY role DESC, id", (project_id,)).fetchall()]
    if agents:
        lines.append("Agen: " + "; ".join(
            f"{a['name']} ({a['role']}, {a['status']}, terakhir kerja {a.get('last_worked_at') or '-'})"
            for a in agents[:10]))
    logs = [dict(r) for r in conn.execute(
        "SELECT at, kind, message FROM project_log WHERE project_id = ? "
        "ORDER BY id DESC LIMIT 10", (project_id,)).fetchall()]
    if logs:
        lines.append("Log terakhir:")
        for l in logs:
            lines.append(f"  - [{l['at']}] ({l['kind']}) {l['message'][:200]}")
    return "\n".join(lines)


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


def parse_days(days) -> list:
    """Validasi hari jadwal: 'Tue,Thu,Sat' -> ['Tue', 'Thu', 'Sat'].
    Kosong/None = setiap hari ([]). Melempar ValueError bila ada kode
    yang tidak dikenal."""
    if not days:
        return []
    if isinstance(days, (list, tuple)):
        parts = [str(p).strip() for p in days]
    else:
        parts = [p.strip() for p in str(days).split(",")]
    out = []
    for p in parts:
        if not p:
            continue
        code = p[:1].upper() + p[1:3].lower()
        if code not in WEEKDAYS:
            raise ValueError(f"Hari tidak valid: '{p}' — pakai Mon, Tue, Wed, Thu, Fri, Sat, Sun")
        if code not in out:
            out.append(code)
    return out


def normalize_days(days) -> str:
    """Hari jadwal dalam bentuk kanonik 'Tue,Thu,Sat' ('' = setiap hari)."""
    return ",".join(parse_days(days))


def schedule_is_due(sched: dict, now: datetime | None = None,
                    holidays: set | None = None) -> bool:
    """True bila jadwal harus jalan sekarang: enabled, hari cocok (bila
    ada), waktu di timezone jadwal sudah lewat, dan belum pernah jalan
    hari ini (di timezone jadwal) — mencegah jalan dua kali sehari.
    Bila `holidays` diberikan (kumpulan tanggal YYYY-MM-DD), jadwal
    TIDAK due di tanggal libur — klaim kalender "libur = tidak ada
    aktivitas" ditegakkan di sini, bukan hanya di tick."""
    if not sched.get("enabled"):
        return False
    tz_name = sched.get("timezone") or "Asia/Jakarta"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("Asia/Jakarta")
    now = now or utcnow()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    local = now.astimezone(tz)
    if holidays is not None and local.date().isoformat() in holidays:
        return False
    try:
        days = parse_days(sched.get("days"))
    except ValueError:
        days = []
    if days and local.strftime("%a") not in days:
        return False
    try:
        h, m = (int(x) for x in sched["time"].split(":"))
    except Exception:
        return False
    sched_dt = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if local < sched_dt:
        return False
    last = sched.get("last_run_at")
    if last:
        try:
            last_dt = datetime.fromisoformat(last)
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            if last_dt.astimezone(tz).date() == local.date():
                return False
        except Exception:
            pass
    return True


# ---------------------------------------------------------------- calendar
# Tanggal seed kalender (tambahan 11, 3 Des 2026). HANYA tanggal yang
# terverifikasi dari sumber resmi — tidak ada tanggal karangan.
# Sumber libur nasional:
# - 2026: SKB 3 Menteri No. 1497/2025 (Menag), No. 2/2025 (Menaker),
#   No. 5/2025 (PANRB), 19 Sep 2025 (17 hari libur nasional).
# - 2027: SKB 3 Menteri No. 1205/2026 (Menag), No. 3/2026 (Menaker),
#   No. 2/2026 (PANRB), 15 Sep 2026 (18 hari libur nasional).
# Catatan: Menag menyatakan tanggal Idul Fitri bisa bergeser (ditetapkan
# dengan Keputusan Menteri Agama) — owner bisa memperbaiki lewat UI.
# Cuti bersama SENGAJA tidak di-seed sebagai "libur tanpa aktivitas":
# saat cuti bersama audiens justru online (momen belanja/liburan) — hari
# itu tetap jalan; owner bisa menambahkannya manual bila mau.
# Event belanja (tanggal kembar + Harbolnas) berulang tiap tahun pada
# tanggal yang sama — tidak butuh verifikasi SKB.
SEED_HOLIDAYS = [
    ("2026-12-25", "Hari Raya Natal"),
    ("2027-01-01", "Tahun Baru 2027 Masehi"),
    ("2027-01-05", "Isra Mikraj Nabi Muhammad SAW 1448 H"),
    ("2027-02-06", "Tahun Baru Imlek 2578 Kongzili"),
    ("2027-03-08", "Hari Suci Nyepi (Tahun Baru Saka 1949)"),
    ("2027-03-10", "Hari Raya Idul Fitri 1448 H"),
    ("2027-03-11", "Hari Raya Idul Fitri 1448 H"),
    ("2027-03-26", "Wafat Yesus Kristus"),
    ("2027-03-28", "Hari Kebangkitan Yesus Kristus (Paskah)"),
    ("2027-05-01", "Hari Buruh Internasional"),
    ("2027-05-06", "Kenaikan Yesus Kristus"),
    ("2027-05-17", "Hari Raya Idul Adha 1448 H"),
    ("2027-05-20", "Hari Raya Waisak 2571 BE"),
    ("2027-06-01", "Hari Lahir Pancasila"),
    ("2027-06-06", "1 Muharam Tahun Baru Islam 1449 H"),
    ("2027-08-15", "Maulid Nabi Muhammad SAW"),
    ("2027-08-17", "Proklamasi Kemerdekaan"),
    ("2027-12-25", "Hari Raya Natal"),
    ("2027-12-26", "Isra Mikraj Nabi Muhammad SAW 1449 H"),
]

# (bulan, hari, judul, keterangan) — berulang tiap tahun.
SEED_EVENTS = [
    (12, 12, "Harbolnas — Hari Belanja Online Nasional",
     "Hari Belanja Online Nasional (Harbolnas) — puncak promo e-commerce; "
     "siapkan konten promo dan jadwal posting lebih padat."),
    (11, 11, "Promo 11.11",
     "Tanggal kembar 11.11 — promo besar e-commerce; siapkan konten promo "
     "dan jadwal posting lebih padat."),
    (10, 10, "Promo 10.10",
     "Tanggal kembar 10.10 — promo e-commerce; siapkan konten promo."),
    (9, 9, "Promo 9.9",
     "Tanggal kembar 9.9 — promo e-commerce; siapkan konten promo."),
    (8, 8, "Promo 8.8",
     "Tanggal kembar 8.8 — promo e-commerce; siapkan konten promo."),
    (7, 7, "Promo 7.7",
     "Tanggal kembar 7.7 — promo e-commerce; siapkan konten promo."),
    (6, 6, "Promo 6.6",
     "Tanggal kembar 6.6 — promo e-commerce; siapkan konten promo."),
    (5, 5, "Promo 5.5",
     "Tanggal kembar 5.5 — promo e-commerce; siapkan konten promo."),
    (4, 4, "Promo 4.4",
     "Tanggal kembar 4.4 — promo e-commerce; siapkan konten promo."),
    (3, 3, "Promo 3.3",
     "Tanggal kembar 3.3 — promo e-commerce; siapkan konten promo."),
    (2, 2, "Promo 2.2",
     "Tanggal kembar 2.2 — promo e-commerce; siapkan konten promo."),
    (1, 1, "Promo 1.1",
     "Tanggal kembar 1.1 — promo e-commerce; siapkan konten promo. "
     "Catatan: tanggal ini juga libur Tahun Baru — tidak ada aktivitas otomatis."),
]

CALENDAR_EVENT_KINDS = ("event", "priority", "low")


def seed_calendar_dates(conn, project_id: int, today: date | None = None) -> dict:
    """Seed tanggal nyata (libur nasional + event belanja) untuk project
    ini, idempotent: baris yang sudah ada (tanggal+nama/judul sama) tidak
    dibuat dua kali. Mencakup hari ini s.d. ~400 hari ke depan (12 bulan
    tampilan kalender + cadangan). Mengembalikan jumlah yang ditambahkan."""
    today = today or utcnow().date()
    end = today + timedelta(days=400)
    added = {"holidays": 0, "events": 0}
    for d, name in SEED_HOLIDAYS:
        if today.isoformat() <= d <= end.isoformat():
            exists = conn.execute(
                "SELECT id FROM holidays WHERE project_id = ? AND date = ?",
                (project_id, d)).fetchone()
            if not exists:
                conn.execute(
                    "INSERT INTO holidays (project_id, date, name) VALUES (?, ?, ?)",
                    (project_id, d, name))
                added["holidays"] += 1
    for month, day, title, note in SEED_EVENTS:
        for year in (today.year, today.year + 1, today.year + 2):
            try:
                d = date(year, month, day).isoformat()
            except ValueError:
                continue
            if not (today.isoformat() <= d <= end.isoformat()):
                continue
            exists = conn.execute(
                "SELECT id FROM calendar_events WHERE project_id = ? AND date = ? "
                "AND title = ? AND source = 'seed'",
                (project_id, d, title)).fetchone()
            if not exists:
                conn.execute(
                    "INSERT INTO calendar_events (project_id, date, kind, title, note, "
                    "source, created_at) VALUES (?, ?, 'event', ?, ?, 'seed', ?)",
                    (project_id, d, title, note, now_iso()))
                added["events"] += 1
    return added


def build_calendar_view(conn, project_id: int, date_from: str, date_to: str) -> dict:
    """Gabungkan holidays + calendar_events + jadwal terhitung + konten
    ke daftar mark per tanggal. Kind: holiday (merah), priority (hijau),
    low (abu-abu), event (gold), schedule (biru), content (ungu).
    Jadwal TIDAK diberi mark di tanggal libur — jadwal itu tidak jalan."""
    marks = []
    for h in conn.execute(
            "SELECT * FROM holidays WHERE project_id = ? AND date >= ? AND date <= ? "
            "ORDER BY date", (project_id, date_from, date_to)).fetchall():
        marks.append({"date": h["date"], "kind": "holiday", "title": h["name"],
                      "note": "Libur — tidak ada aktivitas otomatis.",
                      "source": "holiday"})
    holiday_dates = {m["date"] for m in marks}
    for e in conn.execute(
            "SELECT * FROM calendar_events WHERE project_id = ? AND date >= ? AND date <= ? "
            "ORDER BY date", (project_id, date_from, date_to)).fetchall():
        marks.append({"date": e["date"], "kind": e["kind"], "title": e["title"],
                      "note": e["note"] or "", "source": e["source"], "id": e["id"]})
    scheds = [dict(r) for r in conn.execute(
        "SELECT * FROM schedules WHERE project_id = ? AND enabled = 1",
        (project_id,)).fetchall()]
    d0 = date.fromisoformat(date_from)
    d1 = date.fromisoformat(date_to)
    day = d0
    while day <= d1:
        ds = day.isoformat()
        if ds not in holiday_dates:
            for s in scheds:
                try:
                    days = parse_days(s.get("days"))
                except ValueError:
                    days = []
                if days and day.strftime("%a") not in days:
                    continue
                marks.append({"date": ds, "kind": "schedule",
                              "title": f"Jadwal: {s['name']}",
                              "note": f"{s['time']} {s.get('timezone') or ''} — "
                                      f"{s.get('task') or ''}".strip(" —"),
                              "source": "schedule"})
        day += timedelta(days=1)
    for c in conn.execute(
            "SELECT * FROM content_calendar WHERE project_id = ? AND date >= ? AND date <= ? "
            "ORDER BY date", (project_id, date_from, date_to)).fetchall():
        note = (c["kind"] or "") + (f" — {c['status']}" if c["status"] else "")
        marks.append({"date": c["date"], "kind": "content", "title": c["title"],
                      "note": note.strip(" —"), "source": "content", "id": c["id"]})
    marks.sort(key=lambda m: (m["date"], m["kind"]))
    summary = {}
    for m in marks:
        summary[m["kind"]] = summary.get(m["kind"], 0) + 1
    return {"marks": marks, "summary": summary}


# ---------------------------------------------------------------- leader rules
def get_account_leader_rules(conn, account_id: int) -> list:
    """Aturan leader akun: yang tersimpan, atau DEFAULT_LEADER_RULES bila
    belum ada yang disimpan."""
    row = conn.execute(
        "SELECT leader_rules FROM global_settings WHERE account_id = ?",
        (account_id,)).fetchone()
    if row and row["leader_rules"]:
        try:
            stored = json.loads(row["leader_rules"])
            if isinstance(stored, list):
                return [str(r) for r in stored if str(r).strip()]
        except Exception:
            pass
    return list(DEFAULT_LEADER_RULES)


def get_project_leader_rules(conn, project_id: int) -> list:
    """Aturan leader tambahan per project (boleh kosong)."""
    row = conn.execute(
        "SELECT leader_rules FROM projects WHERE id = ?", (project_id,)).fetchone()
    if row and row["leader_rules"]:
        try:
            stored = json.loads(row["leader_rules"])
            if isinstance(stored, list):
                return [str(r) for r in stored if str(r).strip()]
        except Exception:
            pass
    return []


def merged_leader_rules(conn, account_id: int, project_id: int | None = None) -> list:
    """Aturan leader yang berlaku: aturan akun + tambahan project."""
    rules = get_account_leader_rules(conn, account_id)
    if project_id:
        rules = rules + get_project_leader_rules(conn, project_id)
    return rules


def leader_allowed(account_id: int, action: str) -> bool:
    """False bila aksi ada di daftar terlarang (blueprint §15.6) atau di
    batas leader yang ditetapkan owner di Owner Space."""
    if action in LEADER_FORBIDDEN:
        return False
    with connect() as conn:
        row = conn.execute(
            "SELECT leader_limits FROM global_settings WHERE account_id = ?",
            (account_id,)).fetchone()
    if row and row["leader_limits"]:
        try:
            limits = json.loads(row["leader_limits"])
            if action in limits:
                return False
        except Exception:
            pass
    return True


# ---------------------------------------------------------------- project connections
def project_connections_for(conn, project_id: int, account_id: int,
                            platform: str | None = None) -> list:
    """Koneksi EFEKTIF sebuah project (3 Des 2026): koneksi tertaut ke
    project itu, ATAU koneksi yang tidak tertaut ke project mana pun
    (legacy/shared, perilaku lama). Tapi bila project sudah punya minimal
    satu koneksi tertaut untuk satu platform, hanya koneksi tertaut platform
    itu yang berlaku — koneksi tak-tertaut di platform yang sama diabaikan
    untuk project itu."""
    q = "SELECT c.* FROM connections c WHERE c.account_id = ?"
    args = [account_id]
    if platform:
        q += " AND c.platform = ?"
        args.append(platform)
    rows = [dict(r) for r in conn.execute(q, args).fetchall()]
    this_linked = {r["connection_id"] for r in conn.execute(
        "SELECT connection_id FROM project_connections WHERE project_id = ?",
        (project_id,)).fetchall()}
    any_linked = {r["connection_id"] for r in conn.execute(
        "SELECT connection_id FROM project_connections").fetchall()}
    linked_platforms = set()
    if this_linked:
        ph = ",".join("?" * len(this_linked))
        linked_platforms = {r["platform"] for r in conn.execute(
            f"SELECT DISTINCT platform FROM connections WHERE id IN ({ph})",
            list(this_linked)).fetchall()}
    out = []
    for c in rows:
        if c["id"] in this_linked:
            out.append(c)
        elif c["id"] not in any_linked and c["platform"] not in linked_platforms:
            out.append(c)
    return out


def connection_usable_for_project(conn, connection_id: int, project_id: int) -> bool:
    """True bila koneksi boleh dipakai project ini (aturan efektif)."""
    row = row_to_dict(conn.execute(
        "SELECT * FROM connections WHERE id = ?", (connection_id,)).fetchone())
    if not row:
        return False
    linked = conn.execute(
        "SELECT 1 FROM project_connections WHERE project_id = ? AND connection_id = ?",
        (project_id, connection_id)).fetchone()
    if linked:
        return True
    any_link = conn.execute(
        "SELECT 1 FROM project_connections WHERE connection_id = ?",
        (connection_id,)).fetchone()
    if any_link:
        return False  # tertaut ke project lain saja
    n = conn.execute(
        "SELECT COUNT(*) FROM project_connections pc JOIN connections c ON c.id = pc.connection_id "
        "WHERE pc.project_id = ? AND c.platform = ?",
        (project_id, row["platform"])).fetchone()[0]
    return n == 0


# ---------------------------------------------------------------- media jobs (chatroom)
# Poller video job chatroom (3 Des 2026, tambahan 6): job 'pending'
# di-submit ke provider video (POST {base}/videos, alur muse2api — lihat
# muse2api-video.mjs), job 'running' di-poll (GET /v1/videos/{id}).
# Selesai -> mp4 diunduh, disimpan sebagai attachment, pesan follow-up
# ASSISTANT di chatroom yang sama (unread -> badge Prompts menghitungnya).
# Gagal / melewati 30 menit -> pesan follow-up jujur. TIDAK PERNAH video
# palsu. Dipanggil tiap 60 detik oleh loop di main.py (env
# HAFIZTECH_MEDIA_POLLER=0 mematikan).
MEDIA_JOB_TIMEOUT_SECONDS = 30 * 60


def poll_media_jobs() -> dict:
    """Proses semua media_jobs pending/running. Mengembalikan ringkasan."""
    counts = {"submitted": 0, "completed": 0, "failed": 0, "waiting": 0}
    with connect() as conn:
        jobs = [dict(r) for r in conn.execute(
            "SELECT * FROM media_jobs WHERE status IN ('pending', 'running') "
            "ORDER BY id").fetchall()]
    for job in jobs:
        try:
            _poll_one_media_job(job, counts)
        except Exception:
            continue
    return counts


def _media_job_fail(job: dict, reason: str, counts: dict):
    """Tandai job gagal + pesan follow-up assistant yang jujur."""
    with connect() as conn:
        conn.execute(
            "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at, attachments) "
            "VALUES (?, ?, 'assistant', ?, ?, '[]')",
            (job["chatroom_id"], None,
             f"Video gagal dibuat: {reason}. Prompt tidak hilang — coba lagi dengan perintah yang sama.",
             now_iso()))
        conn.execute("UPDATE media_jobs SET status = 'failed', error = ?, updated_at = ? WHERE id = ?",
                     (reason, now_iso(), job["id"]))
    counts["failed"] += 1


def _poll_one_media_job(job: dict, counts: dict):
    with connect() as conn:
        prov = row_to_dict(conn.execute(
            "SELECT api_key, base_url FROM providers WHERE id = ? AND account_id = ?",
            (job["provider_id"], job["account_id"])).fetchone())
    if not prov or not prov.get("api_key"):
        _media_job_fail(job, "provider video tidak punya API key lagi", counts)
        return
    base_url = (prov.get("base_url") or "").rstrip("/")
    now = utcnow()
    try:
        created = datetime.fromisoformat(job["created_at"])
    except Exception:
        created = now
    if (now - created).total_seconds() > MEDIA_JOB_TIMEOUT_SECONDS:
        _media_job_fail(job, "pembuatan video melewati batas waktu 30 menit", counts)
        return
    if job["status"] == "pending":
        # Arah video: job yang menyertakan aspect_ratio memakainya
        # (Shorts "9:16", scene long-form "16:9"). Job lama tanpa kolom
        # ini memakai heuristik lama: Shorts HARUS vertikal 9:16
        # (perintah owner 4 Des 2026) — job project (project_id terisi)
        # = jalur Shorts; job chatroom ad-hoc (project_id NULL) tetap
        # landscape 16:9.
        aspect = job.get("aspect_ratio") or (
            "9:16" if job.get("project_id") is not None else "16:9")
        try:
            resp = httpx.post(base_url + "/videos",
                              headers={"Authorization": f"Bearer {prov['api_key']}",
                                       "Content-Type": "application/json"},
                              json={"model": job["model"], "prompt": job["prompt"],
                                    "duration": 6, "aspect_ratio": aspect},
                              timeout=60)
            if resp.status_code != 200:
                _media_job_fail(job, f"provider menjawab HTTP {resp.status_code} saat submit", counts)
                return
            payload = resp.json() or {}
            task_id = payload.get("task_id") or payload.get("id")
            if not task_id:
                _media_job_fail(job, "provider tidak mengembalikan task id", counts)
                return
        except Exception:
            # Transport error: biarkan job tetap pending — poller berikutnya
            # mencoba lagi (belum tentu gagal permanen).
            counts["waiting"] += 1
            return
        with connect() as conn:
            conn.execute("UPDATE media_jobs SET status = 'running', provider_job_id = ?, "
                         "updated_at = ? WHERE id = ?",
                         (task_id, now_iso(), job["id"]))
        counts["submitted"] += 1
        return
    # running: poll status.
    task_id = job.get("provider_job_id")
    if not task_id:
        _media_job_fail(job, "job berjalan tanpa provider_job_id", counts)
        return
    try:
        resp = httpx.get(base_url + "/videos/" + str(task_id),
                         headers={"Authorization": f"Bearer {prov['api_key']}"}, timeout=30)
    except Exception:
        counts["waiting"] += 1
        return
    if resp.status_code == 404:
        _media_job_fail(job, "provider tidak menemukan task video (404)", counts)
        return
    if resp.status_code != 200:
        counts["waiting"] += 1
        return
    data = resp.json() or {}
    status = data.get("status")
    if status == "completed":
        raw_url = data.get("url") or (data.get("result") or {}).get("url") \
            or (data.get("video") or {}).get("url")
        if not raw_url or not str(raw_url).startswith("https://"):
            _media_job_fail(job, "provider menyatakan selesai tapi tidak memberi URL video", counts)
            return
        try:
            dl = httpx.get(raw_url, timeout=180)
            dl.raise_for_status()
            video_bytes = dl.content
        except Exception:
            counts["waiting"] += 1
            return
        from .media_store import store_bytes
        att = store_bytes(video_bytes, "generated-video.mp4")
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at, attachments) "
                "VALUES (?, ?, 'assistant', ?, ?, ?)",
                (job["chatroom_id"], None, f"Video selesai — {job['prompt'][:200]}",
                 now_iso(), json.dumps([att])))
            conn.execute("UPDATE media_jobs SET status = 'done', result_message_id = ?, "
                         "updated_at = ? WHERE id = ?",
                         (cur.lastrowid, now_iso(), job["id"]))
        counts["completed"] += 1
        return
    if status == "failed":
        err = data.get("error") if isinstance(data.get("error"), str) \
            else "provider menyatakan video gagal"
        _media_job_fail(job, err, counts)
        return
    counts["waiting"] += 1


# ---------------------------------------------------------------- jalur Shorts YouTube otomatis (4 Des 2026)
# Rantai: jadwal Shorts due -> task video -> media job (poller yang
# menyelesaikan, jalur yang sama dengan chatroom) -> task publish ->
# upload YouTube (videos.insert resumable). Aturan jujur (MUTLAK):
# posted=True HANYA bila YouTube mengembalikan video id; video diklaim
# ada HANYA bila file-nya benar-benar ada di disk.

SHORTS_PUBLISH_TASK_PREFIX = "Publish Short "
SHORTS_SCHEDULE_TIME = "06:00"
SHORTS_SCHEDULE_DAYS = "Mon,Tue,Wed,Thu,Fri"
YOUTUBE_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
YOUTUBE_UPLOAD_CHUNK = 8 * 1024 * 1024


def create_video_job(account_id: int, chatroom_id: int, prompt: str,
                     task_id: int | None = None, project_id: int | None = None,
                     aspect_ratio: str | None = None):
    """Buat media_jobs video (ASYNC — poller latar yang mengerjakannya).
    Jalur yang SAMA dengan chatroom (tambahan 6): submit POST /videos,
    poll, unduh mp4, simpan sebagai attachment. Kembalikan (job, note):
    job None bila tidak bisa dibuat (job TIDAK dibuat bila tidak ada
    model video / provider tidak didukung / tidak ada API key).
    aspect_ratio: "9:16" (Shorts) / "16:9" (long-form) — bila None,
    poller memakai heuristik lama (project job -> 9:16, ad-hoc -> 16:9)."""
    picked = router_pick(account_id, "video")
    model = picked.get("model")
    if not model:
        return None, "belum ada model video yang terdaftar di Provider"
    if model.get("provider_type") not in ("openai", "deepseek"):
        return None, (f"provider '{model.get('provider_name')}' bertipe "
                      f"{model.get('provider_type')} — belum didukung untuk video")
    with connect() as conn:
        prov = row_to_dict(conn.execute(
            "SELECT api_key FROM providers WHERE id = ? AND account_id = ?",
            (model["provider_id"], account_id)).fetchone())
    if not prov or not prov.get("api_key"):
        return None, f"provider '{model.get('provider_name')}' belum punya API key"
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO media_jobs (chatroom_id, account_id, kind, prompt, status, "
            "provider_id, model, project_id, task_id, aspect_ratio, created_at, updated_at) "
            "VALUES (?, ?, 'video', ?, 'pending', ?, ?, ?, ?, ?, ?, ?)",
            (chatroom_id, account_id, prompt, model["provider_id"], model["model"],
             project_id, task_id, aspect_ratio, now_iso(), now_iso()))
        job = {"id": cur.lastrowid}
    return job, None


def _project_chatroom_id(conn, project_id: int):
    """Chatroom project (tempat pesan follow-up video job mendarat)."""
    row = conn.execute(
        "SELECT id FROM chatrooms WHERE project_id = ? AND kind = 'project' "
        "ORDER BY id LIMIT 1", (project_id,)).fetchone()
    return row["id"] if row else None


def _latest_video_job_for_task(task_id: int):
    with connect() as conn:
        return row_to_dict(conn.execute(
            "SELECT * FROM media_jobs WHERE task_id = ? ORDER BY id DESC LIMIT 1",
            (task_id,)).fetchone())


def _failed_video_jobs_for_task(task_id: int) -> int:
    with connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM media_jobs WHERE task_id = ? AND status = 'failed'",
            (task_id,)).fetchone()[0]


def _video_file_for_job(job: dict):
    """Path file mp4 dari job yang done — None bila tidak ada / hilang.
    File diambil dari attachment pesan hasil poller (result_message_id)."""
    if not job or job.get("status") != "done" or not job.get("result_message_id"):
        return None
    with connect() as conn:
        msg = row_to_dict(conn.execute(
            "SELECT attachments FROM chat_messages WHERE id = ?",
            (job["result_message_id"],)).fetchone())
    if not msg:
        return None
    try:
        atts = json.loads(msg.get("attachments") or "[]")
    except Exception:
        return None
    for a in atts:
        if a.get("kind") == "video":
            from .media_store import attachment_path
            return attachment_path(a.get("stored_name"))
    return None


def _latest_ready_video(project_id: int):
    """Video siap upload terbaru project ini (memory kind 'video_file'
    yang file-nya masih ada di disk). Kembalikan dict JSON-nya atau None."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT content FROM project_memory WHERE project_id = ? AND kind = 'video_file' "
            "ORDER BY id DESC LIMIT 5", (project_id,)).fetchall()
    for r in rows:
        try:
            data = json.loads(r["content"])
        except Exception:
            continue
        path = data.get("path")
        if path and os.path.isfile(path):
            return data
    return None


def youtube_upload_video(row: dict, video_path: str, title: str, description: str = "",
                         privacy: str = "unlisted", made_for_kids: bool = False,
                         is_short: bool = True) -> dict:
    """Upload satu file video ke YouTube lewat koneksi OAuth `row`
    (videos.insert resumable, pola uploader Domang yang terbukti jalan —
    tanpa google-api-python-client, httpx saja). Mengembalikan
    {"video_id", "url"}; melempar ValueError dengan alasan jujur bila
    gagal di langkah mana pun. TIDAK PERNAH mengembalikan video id
    karangan. Batasan: bila gagal sesudah YouTube menerima video
    (mis. koneksi putus di chunk terakhir), percobaan ulang bisa membuat
    video duplikat di YouTube — tidak ada dedup sisi server di sini.
    is_short=True -> URL Shorts; False -> URL watch biasa (long-form)."""
    if not os.path.isfile(video_path):
        raise ValueError(f"File video tidak ditemukan: {video_path}")
    title = (title or "").strip()[:100]
    if not title:
        raise ValueError("Judul video kosong — tidak bisa upload tanpa judul")
    description = (description or "")[:5000]
    # Refresh access token dulu (local import: hindari import cycle).
    from .routers.resources import _google_refresh_tokens
    row = _google_refresh_tokens(row)
    access = row.get("access_token")
    if not access:
        raise ValueError("Google tidak mengembalikan access token baru.")
    size = os.path.getsize(video_path)
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": "27",
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(made_for_kids),
        },
    }
    # 1) Buka sesi resumable.
    try:
        resp = httpx.post(
            YOUTUBE_UPLOAD_URL,
            params={"uploadType": "resumable", "part": "snippet,status"},
            headers={"Authorization": f"Bearer {access}",
                     "Content-Type": "application/json",
                     "X-Upload-Content-Length": str(size),
                     "X-Upload-Content-Type": "video/mp4"},
            json=body, timeout=30)
    except Exception as e:
        raise ValueError(f"Gagal menghubungi YouTube: {e}")
    if resp.status_code != 200:
        raise ValueError(
            f"YouTube menolak pembukaan sesi upload (HTTP {resp.status_code})")
    headers = resp.headers or {}
    session_url = headers.get("location") or headers.get("Location")
    if not session_url:
        raise ValueError("YouTube tidak mengembalikan URL sesi upload.")
    # 2) Kirim file per chunk (8 MB, pola uploader yang terbukti).
    video_id = None
    with open(video_path, "rb") as f:
        start = 0
        while start < size:
            chunk = f.read(YOUTUBE_UPLOAD_CHUNK)
            end = start + len(chunk) - 1
            try:
                resp = httpx.put(
                    session_url,
                    headers={"Content-Type": "video/mp4",
                             "Content-Length": str(len(chunk)),
                             "Content-Range": f"bytes {start}-{end}/{size}"},
                    content=chunk, timeout=180)
            except Exception as e:
                raise ValueError(f"Gagal mengirim chunk video: {e}")
            if resp.status_code in (200, 201):
                video_id = (resp.json() or {}).get("id")
                break
            if resp.status_code != 308:
                raise ValueError(
                    f"YouTube menolak chunk upload (HTTP {resp.status_code})")
            start = end + 1
    if not video_id:
        raise ValueError("Upload selesai tapi YouTube tidak mengembalikan video id.")
    url = (f"https://www.youtube.com/shorts/{video_id}" if is_short
           else f"https://www.youtube.com/watch?v={video_id}")
    return {"video_id": video_id, "url": url}


def _is_shorts_schedule(conn, project: dict, sched: dict, account_id: int) -> bool:
    """True bila jadwal ini adalah jadwal Shorts YouTube: nama/tugas
    menyebut 'short' DAN (menyebut 'youtube' ATAU project punya koneksi
    YouTube yang efektif). Heuristik eksplisit — jadwal Shorts yang
    dibuat otomatis (bootstrap) maupun yang dibuat owner manual
    ('Daily Short', 'Shorts ...') sama-sama dikenali. Jadwal long-form
    TIDAK PERNAH dikenali sebagai Shorts (guard 5 Des 2026)."""
    text = ((sched.get("name") or "") + " " + (sched.get("task") or "")).lower()
    if "long-form" in text or "longform" in text:
        return False
    if "short" not in text:
        return False
    if "youtube" in text:
        return True
    effective = project_connections_for(conn, project["id"], account_id,
                                        platform="youtube")
    return any(c.get("status") == "connected" for c in effective)


# Rantai Shorts per tanggal (4 Des 2026 — perintah owner: alur baku
# Researcher -> Script Writer -> QC (maks 1x revisi) -> VOICE (sintesis
# VO per karakter, best-effort — tanpa provider TTS, task VO selesai
# dengan skrip VO tersimpan dan rantai lanjut) -> Video Creator ->
# Publisher; karaoke jalan di publish bila VO sudah ada). Task dibuat
# BERURUTAN supaya tick mengeksekusinya dalam urutan itu (content check
# mengambil pending ORDER BY id).
SHORTS_CHAIN_KINDS = (
    ("research", "Riset Shorts "),
    ("script", "Naskah Shorts "),
    ("qc", "QC Shorts "),
    ("voice", "VO Shorts "),
    ("video", "Video Shorts "),
)


def _create_shorts_chain(conn, project: dict, sched: dict, account_id: int,
                         run_date: str):
    """Buat rantai lengkap Shorts untuk satu jalan jadwal (idempotent per
    tanggal: satu rantai per hari per project — bila rantai hari ini sudah
    ada, atau task video gaya lama sudah dibuat, kembalikan []). `conn`
    koneksi terbuka milik pemanggil. Tema diambil dari nama jadwal."""
    existing = conn.execute(
        "SELECT id FROM tasks WHERE project_id = ? AND "
        "(title LIKE ? OR title LIKE ?)",
        (project["id"], f"%Shorts {run_date}%", f"%Buat video Short {run_date}%")
    ).fetchone()
    if existing:
        return []
    created = []
    for kind, prefix in SHORTS_CHAIN_KINDS:
        title = f"{prefix}{run_date} — {sched['name']}"
        agent = assign_agent_for_kind(conn, project["id"], kind)
        if agent is None and kind == "voice":
            # Voice Agent belum ada di project ini (set default agen
            # tidak memasukkannya) — buat dari katalog supaya task VO
            # punya pemilik; eksekutor tetap jalan walau agent None.
            from .db import AGENT_CATALOG
            if "Voice Agent" in AGENT_CATALOG:
                cur = conn.execute(
                    "INSERT INTO agents (project_id, name, role, jobdesk, status, created_at) "
                    "VALUES (?, 'Voice Agent', 'agent', ?, 'idle', ?)",
                    (project["id"], AGENT_CATALOG["Voice Agent"], now_iso()))
                agent = {"id": cur.lastrowid, "name": "Voice Agent"}
        cur = conn.execute(
            "INSERT INTO tasks (project_id, title, kind, agent_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (project["id"], title, kind, agent["id"] if agent else None, now_iso(), now_iso()))
        created.append({"id": cur.lastrowid, "title": title, "kind": kind,
                        "agent_id": agent["id"] if agent else None})
    return created


def _create_shorts_publish_task(project_id: int):
    """Buat task publish untuk video Short yang sudah jadi (idempotent
    per tanggal — satu Short per hari per project untuk rantai otomatis;
    publish manual tetap bisa lewat task publish biasa)."""
    today = utcnow().date().isoformat()
    title = f"{SHORTS_PUBLISH_TASK_PREFIX}{today} ke YouTube"
    with connect() as conn:
        existing = conn.execute(
            "SELECT id FROM tasks WHERE project_id = ? AND title = ?",
            (project_id, title)).fetchone()
        if existing:
            return None
        agent = assign_agent_for_kind(conn, project_id, "publish")
        cur = conn.execute(
            "INSERT INTO tasks (project_id, title, kind, agent_id, created_at, updated_at) "
            "VALUES (?, ?, 'publish', ?, ?, ?)",
            (project_id, title, agent["id"] if agent else None, now_iso(), now_iso()))
        return {"id": cur.lastrowid, "title": title}


# ---------------------------------------------------------------- jalur long-form otomatis (5 Des 2026)
# Rantai: jadwal long-form due -> riset -> naskah multi-scene (JSON) ->
# QC teks -> VO per scene (best-effort, tanpa provider TTS task VO
# selesai dengan skrip VO tersimpan dan rantai lanjut) -> video per
# scene 16:9 -> RAKITAN (concat ffmpeg + mux VO) -> publish (karaoke
# horizontal best-effort di dalam rakitan, gate, lalu upload watch URL).
# Batas jujur: maks LONGFORM_MAX_SCENES scene per episode (lihat
# app/longform.py); QC frame (gading/kaki/loop) TETAP BUTUH mata manusia;
# thumbnail di luar fase 1; sintesis VO di container belum ada.
LONGFORM_CHAIN_KINDS = (
    ("research", "Riset Long-form "),
    ("script", "Naskah Long-form "),
    ("qc", "QC Long-form "),
    ("voice", "VO Long-form "),
)


def _is_longform_schedule(conn, project: dict, sched: dict, account_id: int) -> bool:
    """True bila jadwal ini adalah jadwal long-form YouTube: nama/tugas
    menyebut 'long-form'/'longform' (bukan 'short') DAN (menyebut
    'youtube' ATAU project punya koneksi YouTube yang efektif).
    Heuristik cerminan _is_shorts_schedule — jadwal long-form yang
    dibuat otomatis (bootstrap 'Long-form Domang's World') maupun yang
    dibuat owner manual sama-sama dikenali."""
    text = ((sched.get("name") or "") + " " + (sched.get("task") or "")).lower()
    if "long-form" not in text and "longform" not in text:
        return False
    if "short" in text:
        return False
    if "youtube" in text:
        return True
    effective = project_connections_for(conn, project["id"], account_id,
                                        platform="youtube")
    return any(c.get("status") == "connected" for c in effective)


def _create_longform_chain(conn, project: dict, sched: dict, account_id: int,
                           run_date: str):
    """Buat rantai long-form untuk satu jalan jadwal (idempotent per
    tanggal: satu rantai per hari per project — bila rantai hari ini
    sudah ada, kembalikan []). Task video per scene + rakitan + publish
    dibuat BELAKANGAN oleh eksekutor QC / video / rakitan (scene datang
    dari draft yang lolos QC, bukan dari jadwal). `conn` koneksi terbuka
    milik pemanggil."""
    existing = conn.execute(
        "SELECT id FROM tasks WHERE project_id = ? AND title LIKE ?",
        (project["id"], f"%Long-form {run_date}%")).fetchone()
    if existing:
        return []
    created = []
    for kind, prefix in LONGFORM_CHAIN_KINDS:
        title = f"{prefix}{run_date} — {sched['name']}"
        agent = assign_agent_for_kind(conn, project["id"], kind)
        if agent is None and kind == "voice":
            # Voice Agent belum ada di project ini — buat dari katalog
            # (pola yang sama dengan rantai Shorts).
            from .db import AGENT_CATALOG
            if "Voice Agent" in AGENT_CATALOG:
                cur = conn.execute(
                    "INSERT INTO agents (project_id, name, role, jobdesk, status, created_at) "
                    "VALUES (?, 'Voice Agent', 'agent', ?, 'idle', ?)",
                    (project["id"], AGENT_CATALOG["Voice Agent"], now_iso()))
                agent = {"id": cur.lastrowid, "name": "Voice Agent"}
        cur = conn.execute(
            "INSERT INTO tasks (project_id, title, kind, agent_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (project["id"], title, kind, agent["id"] if agent else None, now_iso(), now_iso()))
        created.append({"id": cur.lastrowid, "title": title, "kind": kind,
                        "agent_id": agent["id"] if agent else None})
    return created


def _create_longform_publish_task(project_id: int, run_date: str):
    """Buat task publish untuk episode long-form yang sudah dirakit
    (idempotent per tanggal — satu episode per hari per project untuk
    rantai otomatis; publish manual tetap bisa lewat task publish biasa)."""
    title = f"{lf_mod.LONGFORM_PUBLISH_TASK_PREFIX}{run_date} ke YouTube"
    with connect() as conn:
        existing = conn.execute(
            "SELECT id FROM tasks WHERE project_id = ? AND title = ?",
            (project_id, title)).fetchone()
        if existing:
            return None
        agent = assign_agent_for_kind(conn, project_id, "publish")
        cur = conn.execute(
            "INSERT INTO tasks (project_id, title, kind, agent_id, created_at, updated_at) "
            "VALUES (?, ?, 'publish', ?, ?, ?)",
            (project_id, title, agent["id"] if agent else None, now_iso(), now_iso()))
        return {"id": cur.lastrowid, "title": title}


def _run_longform_schedule(conn, project: dict, sched: dict, account_id: int) -> dict:
    """Jalankan jadwal long-form: buat rantai (idempotent per tanggal)
    dan tandai jadwal selesai. Upload terjadi BELAKANGAN lewat eksekutor
    publish rantai — fungsi ini TIDAK PERNAH mengunggah langsung.
    Mengembalikan dict yang sama bentuknya dengan run_schedule_now
    (status + chain + note) supaya tick bisa mencatatnya."""
    tz = ZoneInfo(project.get("timezone") or "UTC")
    run_date = datetime.now(tz).date().isoformat()
    created = _create_longform_chain(conn, project, sched, account_id, run_date)
    conn.execute(
        "UPDATE schedules SET last_run_at = ?, last_status = ?, retry_count = 0 WHERE id = ?",
        (now_iso(), "completed", sched["id"]))
    conn.execute(
        "INSERT INTO project_log (project_id, at, kind, message) VALUES (?, ?, ?, ?)",
        (project["id"], now_iso(), "info",
         f"Jadwal long-form '{sched['name']}' dijalankan: rantai long-form "
         f"{run_date} dibuat ({len(created)} task awal: riset, naskah, QC, VO; "
         f"video per scene + rakitan + publish dibuat eksekutor berikutnya)."))
    return {"schedule_id": sched["id"], "status": "completed", "posted": False,
            "chain": created,
            "note": (f"Rantai long-form {run_date} dibuat ({len(created)} task awal); "
                     "upload terjadi lewat eksekutor publish setelah rakitan selesai.")}


def _latest_lf_scenes(project_id: int, run_date: str | None = None):
    """Scene JSON long-form terbaru (memory kind 'lf_scenes')."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT content FROM project_memory WHERE project_id = ? AND kind = 'lf_scenes' "
            "ORDER BY id DESC LIMIT 5", (project_id,)).fetchall()
    for r in rows:
        try:
            data = json.loads(r["content"])
        except Exception:
            continue
        if run_date and data.get("date") != run_date:
            continue
        return data
    return None


def _materialize_longform_scenes(project_id: int, task: dict, draft: str,
                                 account_id: int) -> tuple[bool, str]:
    """Setelah QC long-form lolos: simpan scene JSON (memory 'lf_scenes')
    dan buat task video per scene + task rakitan. Idempotent per tanggal
    — bila task scene hari itu sudah ada, tidak dibuat dua kali.
    Kembalikan (ok, reason). ok=False -> eksekutor QC mem-parkir task
    (menunggu naskah yang bisa dipecah jadi scene)."""
    run_date = lf_mod.longform_date(task) or utcnow().date().isoformat()
    scenes = lf_mod.parse_scenes(draft)
    if not scenes:
        return False, ("naskah long-form tidak berisi daftar scene JSON yang valid — "
                       "menunggu naskah multi-scene")
    if len(scenes) > lf_mod.LONGFORM_MAX_SCENES:
        scenes = scenes[:lf_mod.LONGFORM_MAX_SCENES]
    with connect() as conn:
        existing = conn.execute(
            "SELECT id FROM tasks WHERE project_id = ? AND title LIKE ?",
            (project_id, f"Video Long-form {run_date} Scene %")).fetchone()
        if existing:
            return True, f"{len(scenes)} scene (task scene sudah ada)"
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'lf_scenes', ?)",
            (project_id, json.dumps({"date": run_date, "scenes": scenes}), now_iso()))
        for s in scenes:
            title = f"Video Long-form {run_date} Scene {s['n']:02d}"
            agent = assign_agent_for_kind(conn, project_id, "video")
            conn.execute(
                "INSERT INTO tasks (project_id, title, kind, agent_id, created_at, updated_at) "
                "VALUES (?, ?, 'video', ?, ?, ?)",
                (project_id, title, agent["id"] if agent else None, now_iso(), now_iso()))
        agent = assign_agent_for_kind(conn, project_id, "assemble")
        conn.execute(
            "INSERT INTO tasks (project_id, title, kind, agent_id, created_at, updated_at) "
            "VALUES (?, ?, 'assemble', ?, ?, ?)",
            (project_id, f"Rakitan Long-form {run_date}",
             agent["id"] if agent else None, now_iso(), now_iso()))
    _leader_log(project_id,
                f"QC long-form {run_date} lolos — {len(scenes)} scene dibuat "
                f"({len(scenes)} task video 16:9 + 1 task rakitan).")
    return True, f"{len(scenes)} scene"


def _latest_lf_video(project_id: int, run_date: str | None = None):
    """Episode long-form yang sudah dirakit (memory kind 'lf_video_file'
    yang file-nya masih ada di disk; bila run_date diberikan, hanya
    episode tanggal itu). Kembalikan dict JSON-nya atau None."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT content FROM project_memory WHERE project_id = ? AND kind = 'lf_video_file' "
            "ORDER BY id DESC LIMIT 5", (project_id,)).fetchall()
    for r in rows:
        try:
            data = json.loads(r["content"])
        except Exception:
            continue
        if run_date and data.get("date") != run_date:
            continue
        path = data.get("path")
        if path and os.path.isfile(path):
            return data
    return None


def _latest_lf_script(project_id: int, run_date: str | None = None):
    """Skrip VO long-form terbaru (memory kind 'lf_vo_script')."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT content FROM project_memory WHERE project_id = ? AND kind = 'lf_vo_script' "
            "ORDER BY id DESC LIMIT 5", (project_id,)).fetchall()
    for r in rows:
        try:
            data = json.loads(r["content"])
        except Exception:
            continue
        if run_date and data.get("date") != run_date:
            continue
        return data
    return None


# ---------------------------------------------------------------- judul/deskripsi publish
# (perintah owner 4 Des 2026, 13:14 + 13:16 WIB — cacat judul S1E1:
# video terposting berjudul "Berikut revisi QC (Revision 1) — riset yang
# diperbaiki saja, belum produksi, belum render, belum upload." karena
# _publish_ready_video memakai baris pertama draft terakhir sebagai judul,
# dan draft terakhir adalah catatan revisi QC. Urutan di publish:
# ekstrak -> gate -> upload. Gate GAGAL = JANGAN upload.)

# Kata/frasa proses — teks internal yang TIDAK PERNAH boleh jadi judul
# atau deskripsi publik. Dicek case-insensitive (substring untuk frasa,
# kata utuh untuk kata tunggal seperti "qc"/"riset").
PROCESS_PHRASES = (
    "revisi qc", "revision", "berikut revisi", "belum produksi",
    "belum render", "belum upload", "berikut naskah",
)
PROCESS_WORDS = ("qc", "riset")

# Kata penanda Bahasa Indonesia (fungsional — untuk gate Kids: judul +
# deskripsi channel Kids harus berbahasa Inggris). Sengaja konservatif:
# kata sambung umum ("dan", "yang") TIDAK masuk — judul "Gajah dan Balon
# Merah" saja tidak cukup membuktikan Bahasa Indonesia.
INDONESIAN_MARKERS = (
    "berikut", "revisi", "belum", "naskah", "adalah", "dengan", "untuk",
    "saya", "kami", "kita", "ini", "itu", "juga", "akan", "tidak", "bisa",
    "mari", "ayo", "lihat", "sudah", "masih", "saat", "ketika", "sebuah",
    "dalam", "antara", "kepada", "tentang", "seperti", "karena", "supaya",
    "agar", "atau", "tetapi", "namun", "lalu", "kemudian", "sekarang",
    "nanti", "tadi", "kemarin", "besok",
)

# Contoh benar (jawaban leader 13:10 WIB, 4 Des 2026) — dipakai tes gate.
GOOD_TITLE_EXAMPLE = "The Red Balloon | Learn RED with Domang | Domang's World"
GOOD_DESCRIPTION_EXAMPLE = (
    "Join Domang, Seroja, and Harmoni in Sunny Meadow! Today we learn one color: RED. "
    "Look at the big red balloon float up, up, up! A gentle color-learning adventure "
    "for kids ages 4–8. #DomangsWorld #LearnColors #KidsLearning #Shorts")


def _contains_process_text(text: str) -> str | None:
    """Kembalikan frasa/kata proses pertama yang ditemukan (lowercase),
    atau None bila bersih."""
    low = (text or "").lower()
    for phrase in PROCESS_PHRASES:
        if phrase in low:
            return phrase
    words = re.findall(r"[a-z]+", low)
    for word in PROCESS_WORDS:
        if word in words:
            return word
    return None


def _looks_indonesian(text: str) -> str | None:
    """Kembalikan kata penanda Indonesia pertama yang ditemukan, atau None."""
    words = set(re.findall(r"[a-z]+", (text or "").lower()))
    for marker in INDONESIAN_MARKERS:
        if marker in words:
            return marker
    return None


def _is_kids_niche(project: dict) -> bool:
    niche = (project.get("niche") or "").lower()
    return ("kids" in niche) or ("anak" in niche)


def _clean_task_title(task: dict) -> str:
    """Judul task dibersihkan dari prefix + tanggal + 'ke YouTube' —
    fallback terakhir bila tidak ada draft yang bisa dipakai. Prefix
    publish long-form juga dibersihkan (5 Des 2026) — bila tidak, judul
    fallback long-form jadi 'Publish Long-form' yang lolos gate padahal
    tidak bermakna (gate harus gagal 'judul kosong' seperti Shorts)."""
    title = (task.get("title") or "").replace(SHORTS_PUBLISH_TASK_PREFIX, "").strip()
    title = title.replace(lf_mod.LONGFORM_PUBLISH_TASK_PREFIX, "").strip()
    for prefix in ("Video Shorts", "Riset Shorts", "Naskah Shorts", "QC Shorts"):
        if title.lower().startswith(prefix.lower()):
            title = title[len(prefix):].strip(" —-")
    title = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", "", title)
    title = re.sub(r"\bke YouTube\b", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\s+", " ", title).strip(" —-")
    return title


def _clean_description(draft: str) -> str:
    """Deskripsi = isi draft tanpa baris 'Judul:' dan tanpa baris yang
    mengandung kata proses (barisnya yang dibuang, bukan seluruh draft)."""
    kept = []
    for line in (draft or "").split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("judul:"):
            continue
        if _contains_process_text(stripped):
            continue
        kept.append(stripped)
    return "\n".join(kept).strip()[:5000]


def _extract_title_from_drafts(project_id: int, task: dict) -> tuple[str, str]:
    """Judul + deskripsi publish dari draft agen (project_memory kind
    'agent_result', terbaru dulu).
    Urutan: (1) baris 'Judul: <judul>' eksplisit di draft mana pun (terbaru
    dulu); (2) baris pertama draft (terbaru dulu) yang bebas kata proses —
    ini yang menyelamatkan draft lama tanpa baris Judul:; (3) judul task
    yang dibersihkan. Baris yang mengandung kata proses TIDAK PERNAH
    dijadikan judul. Deskripsi diambil dari draft terbaru (dibersihkan)."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT content FROM project_memory WHERE project_id = ? AND kind = 'agent_result' "
            "ORDER BY id DESC LIMIT 10", (project_id,)).fetchall()
    drafts = [(r["content"] or "").strip() for r in rows if (r["content"] or "").strip()]
    title = ""
    for draft in drafts:
        for line in draft.split("\n"):
            stripped = line.strip()
            if stripped.lower().startswith("judul:"):
                value = stripped[len("judul:"):].strip()
                if value and not _contains_process_text(value):
                    title = value
                    break
        if title:
            break
    if not title:
        for draft in drafts:
            first = draft.split("\n")[0].strip()
            if first and not _contains_process_text(first):
                title = first
                break
    if not title:
        title = _clean_task_title(task)
    description = _clean_description(drafts[0]) if drafts else ""
    return title, description


def check_publish_gate(title: str, description: str, is_kids: bool) -> tuple[bool, list]:
    """GATE WAJIB sebelum publish (kode, bukan prompt): judul + deskripsi
    harus layak publik dan aman untuk channel anak. Kembalikan
    (lolos, [alasan, ...]). Dipanggil SETELAH ekstraksi, SEBELUM upload."""
    reasons = []
    title = (title or "").strip()
    description = (description or "").strip()
    if not title:
        reasons.append("judul kosong")
    if len(title) > 100:
        reasons.append(f"judul {len(title)} karakter (maks 100)")
    bad = _contains_process_text(title)
    if bad:
        reasons.append(f"judul mengandung teks internal: '{bad}'")
    bad = _contains_process_text(description)
    if bad:
        reasons.append(f"deskripsi mengandung teks internal: '{bad}'")
    if is_kids:
        marker = _looks_indonesian(title)
        if marker:
            reasons.append(f"judul bukan bahasa Inggris untuk channel Kids (kata: '{marker}')")
        marker = _looks_indonesian(description)
        if marker:
            reasons.append(f"deskripsi bukan bahasa Inggris untuk channel Kids (kata: '{marker}')")
    return (not reasons), reasons


def _publish_ready_video(task: dict, project: dict, account_id: int, ready: dict,
                         is_short: bool = True, apply_karaoke: bool = True) -> dict:
    """Upload video siap ke YouTube. Sukses -> {"ok": True, "video_id",
    "url", "title"} (hasil dicatat: memory 'publish_result', statistik
    posts +1, Log, inbox berisi link). Gagal -> {"ok": False, "reason"}.
    Gate publish gagal -> {"ok": False, "gate_failed": True, "reason"}
    (judul/deskripsi tidak layak publik — upload TIDAK dilakukan).
    Tidak ada koneksi OAuth -> {"ok": False, "waiting": True} (task
    tetap pending — owner perlu Reauth/hubungkan dulu).
    is_short=True -> URL Shorts; False -> URL watch biasa (long-form).
    apply_karaoke=False -> karaoke TIDAK diterapkan di sini (long-form:
    karaoke sudah diterapkan/dilewati di rakitan — jangan ulangi)."""
    project_id = task["project_id"]
    video_path = ready.get("path")
    if not video_path or not os.path.isfile(video_path):
        return {"ok": False, "waiting": True,
                "reason": "video siap tercatat tapi file-nya tidak ada di disk"}
    with connect() as conn:
        effective = project_connections_for(conn, project_id, account_id,
                                            platform="youtube")
    oauth_rows = [c for c in effective
                  if c.get("status") == "connected" and c.get("auth_method") == "oauth"]
    if not oauth_rows:
        return {"ok": False, "waiting": True,
                "reason": "tidak ada koneksi YouTube OAuth yang bisa dipakai untuk upload"}
    row = oauth_rows[0]
    # Judul/deskripsi dari draft agen (baris "Judul:" eksplisit dulu,
    # lalu baris pertama yang bersih, lalu judul task yang dibersihkan) —
    # lalu GATE WAJIB: gagal = JANGAN upload (alasan di 'reason').
    title, description = _extract_title_from_drafts(project_id, task)
    niche = (project.get("niche") or "").lower()
    made_for_kids = _is_kids_niche(project)
    ok, reasons = check_publish_gate(title, description, made_for_kids)
    if not ok:
        return {"ok": False, "gate_failed": True,
                "reason": "judul/deskripsi tidak layak publik: " + "; ".join(reasons)}
    title = title[:100]
    label = "Short" if is_short else "Long-form"
    # Langkah karaoke (4 Des 2026): bila file VO sudah ada (hasil
    # sintesis pipeline ATAU vo-YYYY-MM-DD.mp3 yang dipasang owner di
    # chatroom), terapkan karaoke ke klip SEBELUM upload. Best-effort:
    # bila VO tidak ada / karaoke dilewati, Short tetap publish dengan
    # klip asli — JANGAN PERNAH memblokir publish karena karaoke.
    # Long-form (5 Des 2026): karaoke sudah diterapkan/dilewati di
    # rakitan (apply_karaoke=False) — langkah ini dilewati.
    if apply_karaoke:
        from .karaoke import run_karaoke_for_short
        kara = run_karaoke_for_short(project_id, video_path)
        if kara.get("applied"):
            video_path = kara["path"]
            _leader_log(project_id,
                        f"Karaoke diterapkan ke Short sebelum publish: {kara['reason']}")
        else:
            _leader_log(project_id,
                        f"Short publish tanpa karaoke: {kara.get('reason')}")
    try:
        result = youtube_upload_video(row, video_path, title, description,
                                      privacy="unlisted", made_for_kids=made_for_kids,
                                      is_short=is_short)
    except Exception as e:
        return {"ok": False, "reason": str(e)[:200]}
    video_id, url = result["video_id"], result["url"]
    today = utcnow().date().isoformat()
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'publish_result', ?)",
            (project_id, json.dumps({
                "task_id": task["id"], "video_id": video_id, "url": url,
                "title": title, "privacy": "unlisted",
                "made_for_kids": made_for_kids, "posted": True}), now_iso()))
        conn.execute(
            "INSERT INTO content_stats (project_id, date, views, likes, followers, posts) "
            "VALUES (?, ?, 0, 0, 0, 1) ON CONFLICT(project_id, date) "
            "DO UPDATE SET posts = posts + 1",
            (project_id, today))
    _leader_log(project_id,
                f"{label} ter-posting ke YouTube: '{title}' — {url} (video {video_id}, unlisted).")
    inbox_message(account_id, project_id, "info",
                  f"[Leader — {project['name']}] {label} ter-posting: {title} — {url}",
                  link_url=url)
    return {"ok": True, "video_id": video_id, "url": url, "title": title}
