"""Project lifecycle tests: leader, checklist, automation, tasks, scheduler,
Other sub-menu (backup/snapshot/rollback/archive), gallery/stats/calendar/AB/holidays."""
from conftest import make_project


class _FakeResp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


def _ready_project(client, owner, name="Ready Proj", monkeypatch=None):
    """A project with connection + provider + bible + schedule (checklist ~full).
    Bila monkeypatch diberikan, koneksi YouTube ikut DIVERIFIKASI (probe
    di-mock) supaya statusnya 'connected' yang jujur — 2 Des 2026."""
    p = make_project(client, owner, name=name, niche="global kids")
    pid = p["id"]
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "ch", "api_key": "k",
        "auth_method": "api"}, headers=owner)
    cid = r.json()["id"]
    if monkeypatch is not None:
        import app.routers.resources as res
        monkeypatch.setattr(res.httpx, "get",
                            lambda url, params=None, headers=None, timeout=None:
                            _FakeResp(200, {"items": [{"id": "dQw4w9WgXcQ"}]}))
        client.post(f"/api/connections/{cid}/verify", headers=owner)
    client.post("/api/providers", json={
        "type": "openai", "name": "P", "api_key": "k"}, headers=owner)
    r = client.post("/api/bibles", json={"name": f"B-{name}", "kind": "character"}, headers=owner)
    bid = r.json()["id"]
    client.post(f"/api/bibles/{bid}/assign", json={"project_id": pid}, headers=owner)
    client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Daily", "time": "08:00", "timezone": "Asia/Jakarta", "task": "Publish video"},
        headers=owner)
    return pid


def test_create_project_auto_leader_agents_chatroom(client, owner):
    p = make_project(client, owner, name="Auto Proj", niche="global kids")
    pid = p["id"]
    r = client.get(f"/api/projects/{pid}/agents", headers=owner)
    roles = [(a["name"], a["role"]) for a in r.json()["agents"]]
    assert any(role == "leader" for _, role in roles)
    leader = [a for a in r.json()["agents"] if a["role"] == "leader"][0]
    assert leader["jobdesk"]  # jobdesk shown
    # Project chatroom exists; the leader's first message is a real
    # assessment of live state (bootstrap, 3 Des 2026): it names items
    # that are actually missing, not the old generic interview text.
    r = client.get("/api/chatrooms", headers=owner)
    room = [c for c in r.json()["chatrooms"] if c["name"] == "Auto Proj"]
    assert len(room) == 1 and room[0]["kind"] == "project"
    r = client.get(f"/api/chatrooms/{room[0]['id']}", headers=owner)
    assert any(m["role"] == "leader" and "Masih kurang" in m["body"]
               and "Bible di-assign" in m["body"]
               for m in r.json()["messages"])
    assert not any("belum jelas" in m["body"] for m in r.json()["messages"])


def test_create_project_from_template(client, owner):
    r = client.get("/api/templates", headers=owner)
    tpl = [t for t in r.json()["templates"] if t["name"].startswith("Youtube — Quran")][0]
    r = client.post(f"/api/templates/{tpl['id']}/create-project",
                    json={"name": "Quran Proj"}, headers=owner)
    assert r.status_code == 200
    pid = r.json()["id"]
    r = client.get(f"/api/projects/{pid}/agents", headers=owner)
    names = [a["name"] for a in r.json()["agents"]]
    assert "Quran Researcher" in names
    r = client.get(f"/api/projects/{pid}/schedules", headers=owner)
    assert len(r.json()["schedules"]) >= 1


def test_learn_template_requires_ready_project(client, owner):
    p = make_project(client, owner, name="NotReady")
    r = client.post("/api/templates/learn-from-project", json={
        "project_id": p["id"], "name": "Tpl X", "category": "test"}, headers=owner)
    assert r.status_code == 400  # checklist too incomplete
    pid = _ready_project(client, owner, "ReadyForTpl")
    r = client.post("/api/templates/learn-from-project", json={
        "project_id": pid, "name": "Tpl Ready", "category": "youtube",
        "notes": "Dipelajari lewat chatroom."}, headers=owner)
    assert r.status_code == 200
    assert r.json()["source"] == "learned"


def test_automation_runs_with_warning_when_checklist_incomplete(client, owner):
    p = make_project(client, owner, name="Warn Proj", niche="x")
    r = client.post(f"/api/projects/{p['id']}/automation",
                    json={"enabled": True}, headers=owner)
    assert r.status_code == 200
    assert r.json()["automation_enabled"] is True
    warnings = r.json()["warnings"]
    # Bible + schedule are project-scoped, so they are always missing here
    # (connection/provider are account-scoped and may already exist).
    assert len(warnings) >= 1
    missing_labels = [w["missing"] for w in warnings]
    assert "Bible di-assign" in missing_labels
    assert "Jadwal diatur" in missing_labels
    assert all(w["effect"] for w in warnings)
    # Toggle off again.
    r = client.post(f"/api/projects/{p['id']}/automation",
                    json={"enabled": False}, headers=owner)
    assert r.json()["automation_enabled"] is False


def test_global_toggle_blocks_project_automation(client, owner):
    p = make_project(client, owner, name="Blocked Proj")
    client.post("/api/owner/global-toggle",
                json={"enabled": False, "confirm": True}, headers=owner)
    r = client.post(f"/api/projects/{p['id']}/automation",
                    json={"enabled": True}, headers=owner)
    assert r.status_code == 400
    client.post("/api/owner/global-toggle",
                json={"enabled": True, "confirm": True}, headers=owner)


def test_tasks_and_revision_limit(client, owner):
    p = make_project(client, owner, name="Task Proj")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Generate video"}, headers=owner)
    tid = r.json()["id"]
    r = client.put(f"/api/projects/{pid}/tasks/{tid}",
                   json={"status": "running"}, headers=owner)
    assert r.json()["status"] == "running"
    for i in (1, 2):
        r = client.post(f"/api/projects/{pid}/tasks/{tid}/revise", headers=owner)
        assert r.json()["revision"] == i
    r = client.post(f"/api/projects/{pid}/tasks/{tid}/revise", headers=owner)
    assert r.json()["revision"] == 3
    assert r.json()["status"] == "needs_owner"
    # Leader reported to inbox.
    r = client.get("/api/inbox", headers=owner)
    assert any("3x revisi" in m["body"] for m in r.json()["messages"])


def test_scheduler_dry_run_run_retry_and_wib(client, owner, monkeypatch):
    pid = _ready_project(client, owner, "Sched Proj", monkeypatch)
    r = client.get(f"/api/projects/{pid}/schedules", headers=owner)
    sched = r.json()["schedules"][0]
    assert sched["wib"] == sched["time"]  # Asia/Jakarta == WIB
    sid = sched["id"]
    # Dry run: no posting.
    r = client.post(f"/api/projects/{pid}/schedules/{sid}/dry-run", headers=owner)
    assert r.json()["dry_run"] is True and r.json()["posted"] is False
    # Run without automation ON -> 400.
    r = client.post(f"/api/projects/{pid}/schedules/{sid}/run", headers=owner)
    assert r.status_code == 400
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True}, headers=owner)
    # Timezone with WIB comparison (US Eastern).
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "US slot", "time": "19:00", "timezone": "America/New_York",
        "task": "Publish youtube video"}, headers=owner)
    assert r.json()["timezone"] == "America/New_York"
    assert r.json()["wib"] != "19:00"  # WIB comparison differs
    us_sid = r.json()["id"]
    # Run: walau koneksi youtube terhubung, upload BELUM diimplementasikan
    # -> posted SELALU False dan note-nya jujur (koreksi 3 Des 2026:
    # run lama mengklaim "ter-posting" hanya karena ada koneksi connected,
    # padahal tidak ada pengiriman apa pun ke YouTube).
    r = client.post(f"/api/projects/{pid}/schedules/{us_sid}/run", headers=owner)
    assert r.json()["posted"] is False
    assert "belum diimplementasikan" in r.json()["note"]
    # Retry path: force a failure then retry.
    with open("/dev/null") as _:
        pass
    import sqlite3, os
    from app.config import settings
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE schedules SET last_status='failed', retry_count=0 WHERE id=?", (us_sid,))
    conn.commit(); conn.close()
    r = client.post(f"/api/projects/{pid}/schedules/{us_sid}/retry", headers=owner)
    assert r.json()["posted"] is False


def test_backup_snapshot_rollback_archive(client, owner):
    pid = _ready_project(client, owner, "Snap Proj")
    r = client.get(f"/api/projects/{pid}/export", headers=owner)
    assert r.json()["project"]["name"] == "Snap Proj"
    assert len(r.json()["agents"]) >= 1
    r = client.post(f"/api/projects/{pid}/backup", json={"kind": "manual"}, headers=owner)
    assert r.json()["backup_id"]
    r = client.post(f"/api/projects/{pid}/snapshots", json={"label": "before change"}, headers=owner)
    snap_id = r.json()["snapshot_id"]
    # Change something, then roll back.
    client.put(f"/api/projects/{pid}", json={
        "name": "Changed Name", "description": "", "niche": "x",
        "timezone": "Asia/Jakarta"}, headers=owner)
    r = client.post(f"/api/projects/{pid}/snapshots/{snap_id}/rollback", headers=owner)
    assert r.json()["rolled_back_to"] == snap_id
    r = client.get(f"/api/projects/{pid}", headers=owner)
    assert r.json()["name"] == "Snap Proj"
    # Rollback mempertahankan assignment agen pada task (agent_id dipetakan
    # ke id agen yang baru di-insert; sebelumnya rollback gagal total dengan
    # FK constraint karena tasks.agent_id menunjuk agents yang dihapus dulu).
    r = client.get(f"/api/projects/{pid}/tasks", headers=owner)
    assert any(t.get("agent_name") for t in r.json()["tasks"])
    # Archive stops automation and can be restored.
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True}, headers=owner)
    r = client.post(f"/api/projects/{pid}/archive", headers=owner)
    assert r.json()["archived"] == pid
    r = client.get(f"/api/projects/{pid}", headers=owner)
    assert r.json()["status"] == "archived"
    assert r.json()["automation_enabled"] is False
    r = client.post(f"/api/projects/{pid}/restore", headers=owner)
    assert r.json()["restored"] == pid


def test_gallery_stats_calendar_ab_holidays(client, owner):
    p = make_project(client, owner, name="Content Proj")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/gallery", json={
        "title": "Domang scene 1", "kind": "video",
        "drive_file_id": "abc123", "drive_url": "https://drive.google.com/file/d/abc123"},
        headers=owner)
    assert r.status_code == 200
    r = client.get(f"/api/projects/{pid}/gallery", headers=owner)
    assert "Google Drive" in r.json()["storage"]
    assert len(r.json()["gallery"]) == 1
    r = client.post(f"/api/projects/{pid}/stats", json={
        "date": "2026-12-02", "views": 100, "likes": 10, "posts": 2}, headers=owner)
    assert r.json()["ok"] is True
    r = client.get(f"/api/projects/{pid}/stats", headers=owner)
    assert r.json()["totals"]["views"] == 100
    r = client.post(f"/api/projects/{pid}/calendar", json={
        "date": "2026-12-03", "title": "Episode 2", "kind": "long-form"}, headers=owner)
    assert r.status_code == 200
    r = client.post(f"/api/projects/{pid}/ab-tests", json={
        "name": "Thumbnail test", "variant_a": "A: Domang close-up",
        "variant_b": "B: Domang wide"}, headers=owner)
    ab_id = r.json()["id"]
    client.post(f"/api/projects/{pid}/ab-tests/{ab_id}/metric",
                json={"variant": "a", "value": 50}, headers=owner)
    client.post(f"/api/projects/{pid}/ab-tests/{ab_id}/metric",
                json={"variant": "b", "value": 80}, headers=owner)
    r = client.post(f"/api/projects/{pid}/ab-tests/{ab_id}/decide", headers=owner)
    assert r.json()["winner"] == "b"
    r = client.post(f"/api/projects/{pid}/holidays", json={
        "date": "2026-12-25", "name": "Libur"}, headers=owner)
    assert r.status_code == 200
    r = client.get(f"/api/projects/{pid}/holidays", headers=owner)
    # Seed kalender (tambahan 11) sudah mengisi 2026-12-25 "Hari Raya Natal"
    # lewat tick bootstrap saat project dibuat — jadi yang di-assert adalah
    # kehadiran holiday yang baru ditambahkan, bukan jumlah total.
    assert any(h["name"] == "Libur" and h["date"] == "2026-12-25"
               for h in r.json()["holidays"])


def test_leader_check_proposals_and_forbidden_execute(client, owner):
    pid = _ready_project(client, owner, "Leader Proj")
    r = client.post(f"/api/projects/{pid}/leader/check", headers=owner)
    assert r.status_code == 200
    assert "findings" in r.json()
    # Leader proposes a change; owner approves in one tap.
    r = client.post(f"/api/projects/{pid}/leader/propose", json={
        "action": "add_schedule", "detail": "Tambah jadwal jam 20:00"}, headers=owner)
    prop_id = r.json()["id"]
    r = client.post(f"/api/projects/{pid}/leader/proposals/{prop_id}/decide",
                    json={"approve": True}, headers=owner)
    assert r.json()["status"] == "approved"
    # Forbidden action needs approval, never executes directly.
    r = client.post(f"/api/projects/{pid}/leader/execute",
                    json={"action": "delete_project", "detail": "hapus project"}, headers=owner)
    assert r.json()["needs_approval"] is True
    assert "approval_id" in r.json()
    # Leader error report -> urgent inbox message.
    r = client.post(f"/api/projects/{pid}/leader/error",
                    json={"error": "CAPTCHA muncul dan tidak bisa resolve sendiri"},
                    headers=owner)
    assert r.json()["reported"] is True
    r = client.get("/api/inbox", headers=owner)
    assert any("CAPTCHA" in m["body"] and m["level"] == "urgent"
               for m in r.json()["messages"])
    # Leader working indicator.
    r = client.post(f"/api/projects/{pid}/leader/working",
                    json={"working": True, "task": "generate video"}, headers=owner)
    assert r.json()["working"] is True
    r = client.get(f"/api/projects/{pid}/leader", headers=owner)
    assert r.json()["working"] is True
    # Daily summary lands in the inbox.
    r = client.post(f"/api/projects/{pid}/leader/daily-summary", headers=owner)
    assert "Ringkasan harian" in r.json()["summary"]


def test_project_log_and_memory(client, owner):
    p = make_project(client, owner, name="Log Proj")
    pid = p["id"]
    r = client.get(f"/api/projects/{pid}/log", headers=owner)
    assert any("dibuat" in m["message"] for m in r.json()["log"])
    r = client.post(f"/api/projects/{pid}/memory",
                    json={"content": "Fakta penting.", "kind": "fact"}, headers=owner)
    assert r.status_code == 200
    r = client.get(f"/api/projects/{pid}/memory", headers=owner)
    assert len(r.json()["memory"]) == 1
