"""Leader aktif (3 Des 2026): aturan leader, penugasan task ke agen,
jadwal mingguan, leader tick, eksekusi agen, loop latar, koneksi per
project, snapshot pengetahuan leader, dan bootstrap project baru.
Probe HTTP di-mock — tidak ada panggilan jaringan nyata."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import app.routers.prompts as pr
import app.routers.resources as res
import app.services as services
from app.config import settings
from conftest import make_project, second_user


class _FakeResp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


def _provider_with_model(client, headers, key="k", models="muse-spark"):
    body = {"type": "openai", "name": "P", "base_url": "https://x.example/v1",
            "models": models}
    if key:
        body["api_key"] = key
    r = client.post("/api/providers", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _due_time_5_min_ago():
    now = datetime.now(ZoneInfo("Asia/Jakarta")) - timedelta(minutes=5)
    return now.strftime("%H:%M")


def _mock_model(monkeypatch, text="Draf hasil kerja agen."):
    monkeypatch.setattr(
        services, "_call_chat_model",
        lambda account_id, system, user_text, timeout=90: (text, None))


def _ready_project_local(client, owner, monkeypatch, name="Ready Proj"):
    """Project dengan provider, bible, jadwal, dan koneksi youtube
    'connected' (verify di-mock seperti di test_projects)."""
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, **kw: _FakeResp(200, {"items": [{"id": "dQw4w9WgXcQ"}]}))
    p = make_project(client, owner, name=name, niche="global kids")
    pid = p["id"]
    _provider_with_model(client, owner)
    r = client.post("/api/bibles", json={"name": "B1", "description": "x",
                                         "rules": ["R1"]}, headers=owner)
    bible_id = r.json()["id"]
    client.post(f"/api/projects/{pid}/bibles", json={"bible_id": bible_id},
                headers=owner)
    client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Daily", "time": "08:00", "timezone": "Asia/Jakarta",
        "task": "Publish youtube video"}, headers=owner)
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": "YT", "api_key": "k",
        "auth_method": "api"}, headers=owner)
    conn_id = r.json()["id"]
    r = client.post(f"/api/connections/{conn_id}/verify", headers=owner)
    assert r.json()["status"] == "connected", r.text
    return p


def _account_id(client, owner):
    return client.get("/api/auth/me", headers=owner).json()["id"]


def _project_room(client, owner, pid):
    r = client.get("/api/chatrooms", headers=owner)
    return [c for c in r.json()["chatrooms"] if c.get("project_id") == pid][0]


# ---------------------------------------------------------------- rules
def test_leader_rules_default_and_roundtrip(client, owner):
    r = client.get("/api/owner/leader-rules", headers=owner)
    assert r.status_code == 200
    d = r.json()
    assert len(d["rules"]) == 8
    assert d["custom"] is False
    assert "Leader aktif memeriksa project" in d["rules"][0]
    assert "minimal 3 hari ke depan sudah ada/terjadwal" in d["rules"][6]
    assert "layak publik dan aman untuk channel anak" in d["rules"][7]
    assert d["default"] == d["rules"]
    custom = ["Aturan khusus owner.", "Leader lapor tiap jam."]
    r = client.post("/api/owner/leader-rules", json={"rules": custom},
                    headers=owner)
    assert r.status_code == 200
    r = client.get("/api/owner/leader-rules", headers=owner)
    assert r.json()["rules"] == custom
    assert r.json()["custom"] is True
    # project rules round-trip
    p = make_project(client, owner, name="Rules Proj")
    r = client.get(f"/api/projects/{p['id']}/leader/rules", headers=owner)
    assert r.json()["rules"] == []
    r = client.post(f"/api/projects/{p['id']}/leader/rules",
                    json={"rules": ["Aturan project."]}, headers=owner)
    assert r.json()["rules"] == ["Aturan project."]
    r = client.get(f"/api/projects/{p['id']}/leader/rules", headers=owner)
    assert r.json()["rules"] == ["Aturan project."]


def test_leader_rules_appear_in_system_prompt(client, owner):
    # Tes ini jalan sesudah test round-trip yang mengubah aturan akun —
    # kembalikan dulu ke default supaya tidak bergantung urutan jalan.
    d = client.get("/api/owner/leader-rules", headers=owner).json()
    client.post("/api/owner/leader-rules", json={"rules": d["default"]},
                headers=owner)
    p = make_project(client, owner, name="Prompt Proj")
    pid = p["id"]
    room = _project_room(client, owner, pid)
    from app.db import connect
    with connect() as conn:
        system = pr._leader_system_prompt(
            conn, {"id": room["id"], "project_id": pid,
                   "account_id": _account_id(client, owner), "name": "Prompt Proj"})
    assert "ATURAN LEADER (berlaku setiap saat):" in system
    assert "Leader aktif memeriksa project" in system
    assert "KEADAAN PROJECT SAAT INI (data live" in system


# ---------------------------------------------------------------- tasks -> agent
def test_task_auto_assigns_agent(client, owner):
    p = make_project(client, owner, name="Assign Proj")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Tulis naskah episode 1", "kind": "script"},
                    headers=owner)
    assert r.status_code == 200
    assert r.json()["agent_name"] == "Script Writer"
    tid = r.json()["id"]
    r = client.get(f"/api/projects/{pid}/tasks", headers=owner)
    t = [x for x in r.json()["tasks"] if x["id"] == tid][0]
    assert t["agent_name"] == "Script Writer"
    r = client.put(f"/api/projects/{pid}/tasks/{tid}",
                   json={"status": "done"}, headers=owner)
    assert r.json()["status"] == "done"
    r = client.get(f"/api/projects/{pid}/agents", headers=owner)
    sw = [a for a in r.json()["agents"] if a["name"] == "Script Writer"][0]
    assert sw["last_worked_at"] is not None
    assert sw["status"] == "idle"


# ---------------------------------------------------------------- weekday schedules
def test_weekday_schedules_and_due(client, owner):
    p = make_project(client, owner, name="Days Proj")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Long-form", "time": "19:00", "timezone": "America/New_York",
        "days": "Tue,Thu,Sat", "task": "Publish youtube video"}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["days"] == "Tue,Thu,Sat"
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Bad", "time": "19:00", "days": "Senin"}, headers=owner)
    assert r.status_code == 400
    sched = {"enabled": 1, "time": "19:00", "timezone": "America/New_York",
             "days": "Tue,Thu,Sat", "last_run_at": None}
    # Selasa 1 Des 2026 19:05 ET -> due; Senin 7 Des 2026 -> tidak;
    # sebelum jam -> tidak; sudah jalan hari itu -> tidak.
    assert services.schedule_is_due(
        sched, now=datetime(2026, 12, 1, 19, 5, tzinfo=ZoneInfo("America/New_York"))) is True
    assert services.schedule_is_due(
        sched, now=datetime(2026, 12, 7, 19, 5, tzinfo=ZoneInfo("America/New_York"))) is False
    assert services.schedule_is_due(
        sched, now=datetime(2026, 12, 1, 18, 0, tzinfo=ZoneInfo("America/New_York"))) is False
    ran = dict(sched, last_run_at="2026-12-01T19:01:00+00:00")
    assert services.schedule_is_due(
        ran, now=datetime(2026, 12, 1, 19, 5, tzinfo=ZoneInfo("America/New_York"))) is False
    # manual run jalan di hari apa pun
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True},
                headers=owner)
    r = client.get(f"/api/projects/{pid}/schedules", headers=owner)
    sid = [s for s in r.json()["schedules"] if s["name"] == "Long-form"][0]["id"]
    r = client.post(f"/api/projects/{pid}/schedules/{sid}/run", headers=owner)
    assert r.status_code == 200
    assert r.json()["posted"] is False  # belum ada koneksi youtube


def test_domang_weekday_schedule_pattern(client, owner):
    """Contoh Domang's World: long-form Sel/Kam/Sab 19:00 ET + Short
    harian 18:00 ET."""
    p = make_project(client, owner, name="Domang's World", niche="YouTube Kids 4-8")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Long-form upload", "time": "19:00", "timezone": "America/New_York",
        "days": "Tue,Thu,Sat", "task": "Publish youtube long-form video"},
        headers=owner)
    assert r.json()["days"] == "Tue,Thu,Sat"
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Daily Short", "time": "18:00", "timezone": "America/New_York",
        "task": "Publish youtube Short"}, headers=owner)
    assert r.json()["days"] == ""
    sched = {"enabled": 1, "time": "19:00", "timezone": "America/New_York",
             "days": "Tue,Thu,Sat", "last_run_at": None}
    assert services.schedule_is_due(
        sched, now=datetime(2026, 12, 1, 19, 5, tzinfo=ZoneInfo("America/New_York"))) is True
    assert services.schedule_is_due(
        sched, now=datetime(2026, 12, 7, 19, 5, tzinfo=ZoneInfo("America/New_York"))) is False


# ---------------------------------------------------------------- tick
def test_tick_runs_due_schedule_and_creates_gap_tasks(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    _mock_model(monkeypatch, "Draf hasil riset: Domang suka balon merah.")
    p = make_project(client, owner, name="Tick Proj", niche="global kids")
    pid = p["id"]
    # hapus task hasil bootstrap supaya tick manual yang menguji
    # pembuatan task gap (idempotency 24 jam diuji di sini)
    conn = sqlite3.connect(settings.db_path)
    conn.execute("DELETE FROM tasks WHERE project_id = ?", (pid,))
    conn.commit()
    conn.close()
    client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Daily", "time": _due_time_5_min_ago(), "timezone": "Asia/Jakarta",
        "task": "Publish youtube video"}, headers=owner)
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True},
                headers=owner)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["schedules_run"] == 1
    assert d["tasks_created"] >= 1  # gap bible (schedule sudah ada)
    assert d["tasks_assigned"] >= 1
    assert d["tasks_executed"] >= 1  # gap task dieksekusi via model mock
    r = client.get(f"/api/projects/{pid}/schedules", headers=owner)
    s = [x for x in r.json()["schedules"] if x["name"] == "Daily"][0]
    assert s["last_status"] == "completed_no_post"
    r = client.get(f"/api/projects/{pid}/memory", headers=owner)
    assert any(m["kind"] == "agent_result" and "Domang suka balon" in m["content"]
               for m in r.json()["memory"])
    # tick kedua langsung: tidak ada duplikasi task gap (idempotent 24 jam)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.json()["tasks_created"] == 0


def test_tick_automation_off_skips_schedules(client, owner):
    p = make_project(client, owner, name="Off Proj")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Daily", "time": _due_time_5_min_ago(),
        "task": "Publish youtube video"}, headers=owner)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200
    assert r.json()["schedules_run"] == 0
    assert r.json()["schedules_skipped"] == 1


def test_tick_lease_prevents_overlap(client, owner):
    p = make_project(client, owner, name="Lease Proj")
    pid = p["id"]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "INSERT INTO leader_ticks (project_id, last_tick_at, running, started_at) "
        "VALUES (?, ?, 1, ?) ON CONFLICT(project_id) DO UPDATE SET "
        "running = 1, started_at = excluded.started_at",
        (pid, now, now))
    conn.commit()
    conn.close()
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.json().get("skipped") == "tick already running"
    # lease kedaluwarsa (>10 menit) -> tick jalan lagi
    old = (datetime.now(timezone.utc) - timedelta(minutes=11)).isoformat(timespec="seconds")
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE leader_ticks SET started_at = ? WHERE project_id = ?",
                 (old, pid))
    conn.commit()
    conn.close()
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert "skipped" not in r.json()


def _task_with_status(client, owner, pid, title, kind, status, age_minutes):
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": title, "kind": kind}, headers=owner)
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    old = (datetime.now(timezone.utc) - timedelta(minutes=age_minutes)
           ).isoformat(timespec="seconds")
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE tasks SET status = ?, updated_at = ? WHERE id = ?",
                 (status, old, tid))
    conn.commit()
    conn.close()
    return tid


def _task_row(tid):
    conn = sqlite3.connect(settings.db_path)
    row = conn.execute("SELECT status, revision FROM tasks WHERE id = ?",
                       (tid,)).fetchone()
    conn.close()
    return row


def _log_lines(pid):
    conn = sqlite3.connect(settings.db_path)
    rows = conn.execute("SELECT message FROM project_log WHERE project_id = ? ORDER BY id",
                        (pid,)).fetchall()
    conn.close()
    return [r[0] for r in rows]


def test_tick_resets_stale_running_task(client, owner, monkeypatch):
    """Penjaga 5 Des 2026 (task 19 macet 'running' sejak 23:06 WIB):
    task script 'running' berumur 20 menit direset ke pending + ada
    baris Log — lalu dieksekusi tick yang SAMA (mock model) sampai done."""
    _mock_model(monkeypatch)
    p = make_project(client, owner, name="Stale Proj")
    pid = p["id"]
    tid = _task_with_status(client, owner, pid, "Naskah biasa 2026-12-08",
                            "script", "running", 20)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    assert _task_row(tid)[0] == "done"
    assert any("macet di status running" in m and "direset ke pending" in m
               for m in _log_lines(pid))


def test_tick_does_not_reset_fresh_running_task(client, owner, monkeypatch):
    """Task 'running' berumur 2 menit (masih dalam eksekusi sah) TIDAK
    direset — penjaga hanya menyentuh yang sudah >15 menit."""
    _mock_model(monkeypatch)
    p = make_project(client, owner, name="Fresh Proj")
    pid = p["id"]
    tid = _task_with_status(client, owner, pid, "Naskah biasa 2026-12-08",
                            "script", "running", 2)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    assert _task_row(tid)[0] == "running"
    assert not any("direset ke pending" in m for m in _log_lines(pid))


def _insert_media_job(room_id, aid, tid, pid):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "INSERT INTO media_jobs (chatroom_id, account_id, kind, prompt, status, "
        "task_id, project_id, created_at, updated_at) VALUES (?, ?, 'video', ?, "
        "'pending', ?, ?, ?, ?)",
        (room_id, aid, "prompt video", tid, pid, now, now))
    conn.commit()
    conn.close()


def test_tick_does_not_reset_video_task_with_active_media_job(client, owner, monkeypatch):
    """Task video 'running' berumur 20 menit dengan media job pending
    TIDAK direset — video sah menunggu poller (timeout job 30 menit)."""
    _mock_model(monkeypatch)
    p = make_project(client, owner, name="Video Stale Proj")
    pid = p["id"]
    tid = _task_with_status(client, owner, pid, "Video Shorts 2026-12-08",
                            "video", "running", 20)
    room = _project_room(client, owner, pid)
    _insert_media_job(room["id"], _account_id(client, owner), tid, pid)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    assert _task_row(tid)[0] == "running"


def test_tick_does_not_reset_task_with_active_media_job(client, owner, monkeypatch):
    """Klausul media job berdiri sendiri: task script 'running' 20 menit
    TAPI masih punya media job aktif -> TIDAK direset (belt and braces)."""
    _mock_model(monkeypatch)
    p = make_project(client, owner, name="Script Job Proj")
    pid = p["id"]
    tid = _task_with_status(client, owner, pid, "Naskah biasa 2026-12-08",
                            "script", "running", 20)
    room = _project_room(client, owner, pid)
    _insert_media_job(room["id"], _account_id(client, owner), tid, pid)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    assert _task_row(tid)[0] == "running"


def test_tick_guarded_execution_parks_task_on_unexpected_error(client, owner, monkeypatch):
    """Audit jalur return 5 Des 2026: eksekutor yang melempar exception
    tak terduga (bukan kegagalan model biasa) TIDAK BOLEH meninggalkan
    task di 'running' — tick menangkapnya, task kembali 'pending', dan
    ada baris Log yang jujur."""
    def _boom(account_id, system, user_text, timeout=90):
        raise RuntimeError("boom")
    monkeypatch.setattr(services, "_call_chat_model", _boom)
    p = make_project(client, owner, name="Boom Proj")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Naskah biasa 2026-12-08", "kind": "script"},
                    headers=owner)
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    assert _task_row(tid)[0] == "pending"
    assert any("gagal tak terduga" in m for m in _log_lines(pid))


def test_tick_refreshes_youtube_token(client, owner, monkeypatch):
    # Akun sendiri (bukan owner): koneksi oauth 'connected' di sini tidak
    # boleh mencemari tes YouTube lain yang menghitung koneksi owner.
    u = second_user(client, owner, email="lt-refresh@test.id")
    p = make_project(client, u, name="Refresh Proj")
    pid = p["id"]
    past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    conn = sqlite3.connect(settings.db_path)
    cur = conn.execute(
        "INSERT INTO connections (account_id, platform, account_name, auth_method, "
        "status, expires_at, access_token, refresh_token, created_at) "
        "VALUES (?, 'youtube', 'YT', 'oauth', 'connected', ?, 'old-acc', 'ref-1', ?)",
        (_account_id(client, u), past,
         datetime.now(timezone.utc).isoformat()))
    cid = cur.lastrowid
    conn.commit()
    conn.close()

    def fake_post(url, data=None, headers=None, timeout=None, **kw):
        assert "oauth2.googleapis.com/token" in url
        return _FakeResp(200, {"access_token": "acc-2", "expires_in": 3600})

    monkeypatch.setattr(res.httpx, "post", fake_post)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=u)
    assert r.status_code == 200, r.text
    conn = sqlite3.connect(settings.db_path)
    row = conn.execute(
        "SELECT access_token, expires_at, status FROM connections WHERE id = ?",
        (cid,)).fetchone()
    conn.close()
    assert row[0] == "acc-2"
    assert row[2] == "connected"


def test_background_loop_ticks_automation_projects(client, owner, monkeypatch):
    _mock_model(monkeypatch, "Draf.")
    p = make_project(client, owner, name="Loop Proj")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Daily", "time": _due_time_5_min_ago(),
        "task": "Publish youtube video"}, headers=owner)
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True},
                headers=owner)
    out = services.tick_all_automation()
    assert out["ticked"] >= 1
    mine = [x for x in out["results"] if x.get("project_id") == pid]
    assert len(mine) == 1
    assert mine[0].get("schedules_run") == 1


# ---------------------------------------------------------------- per-project connections
def _youtube_conn(client, owner, name="YT"):
    r = client.post("/api/connections", json={
        "platform": "youtube", "account_name": name, "api_key": "k",
        "auth_method": "api"}, headers=owner)
    assert r.status_code == 200, r.text
    return r.json()


def _verify_youtube(client, owner, conn_id, monkeypatch):
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, **kw: _FakeResp(200, {"items": [{"id": "dQw4w9WgXcQ"}]}))
    r = client.post(f"/api/connections/{conn_id}/verify", headers=owner)
    assert r.json()["status"] == "connected", r.text


def test_project_connections_link_unlink(client, owner):
    p = make_project(client, owner, name="Conn Proj")
    pid = p["id"]
    c = _youtube_conn(client, owner)
    cid = c["id"]
    r = client.get(f"/api/projects/{pid}/connections", headers=owner)
    assert any(x["id"] == cid and x["linked"] is False
               for x in r.json()["connections"])
    r = client.post(f"/api/projects/{pid}/connections/{cid}", headers=owner)
    assert r.json()["linked"] is True
    # double-link idempotent
    r = client.post(f"/api/projects/{pid}/connections/{cid}", headers=owner)
    assert r.json()["linked"] is True
    r = client.get(f"/api/projects/{pid}/connections", headers=owner)
    assert sum(1 for x in r.json()["connections"]
               if x["id"] == cid and x["linked"]) == 1
    r = client.delete(f"/api/projects/{pid}/connections/{cid}", headers=owner)
    assert r.json()["linked"] is False
    r = client.get(f"/api/projects/{pid}/connections", headers=owner)
    assert any(x["id"] == cid and x["linked"] is False
               for x in r.json()["connections"])
    # 404 untuk project milik akun lain
    other = second_user(client, owner)
    r = client.post(f"/api/projects/{pid}/connections/{cid}", headers=other)
    assert r.status_code == 404


def test_run_pipeline_uses_effective_connections(client, owner, monkeypatch):
    # Akun sendiri (bukan owner): koneksi 'connected' di sini tidak boleh
    # mencemari tes lain yang mengasumsikan owner belum punya koneksi.
    u = second_user(client, owner, email="lt-effrun@test.id")
    p = make_project(client, u, name="Eff Run Proj")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Daily", "time": _due_time_5_min_ago(),
        "task": "Publish youtube video"}, headers=u)
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True},
                headers=u)
    r = client.get(f"/api/projects/{pid}/schedules", headers=u)
    sid = [s for s in r.json()["schedules"] if s["name"] == "Daily"][0]["id"]
    a = _youtube_conn(client, u, "A")
    _verify_youtube(client, u, a["id"], monkeypatch)
    # Upload BELUM diimplementasikan: posted SELALU False (koreksi 3 Des
    # 2026 — run lama mengklaim "ter-posting" hanya karena ada koneksi
    # connected, padahal tidak ada pengiriman apa pun). Yang diuji di sini
    # adalah pemilihan koneksi EFEKTIF, yang tercermin di `note`, bukan di
    # klaim posted.
    # (c) tanpa tautan: perilaku lama — koneksi akun connected dihitung
    r = client.post(f"/api/projects/{pid}/schedules/{sid}/run", headers=u)
    assert r.json()["posted"] is False
    assert "terhubung" in r.json()["note"] and "belum diimplementasikan" in r.json()["note"]
    # (a) koneksi tertaut connected -> note menyebut akun terhubung
    client.post(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
    r = client.post(f"/api/projects/{pid}/schedules/{sid}/run", headers=u)
    assert r.json()["posted"] is False
    assert "terhubung" in r.json()["note"] and "belum diimplementasikan" in r.json()["note"]
    # (b) yang tertaut error menang atas yang tidak tertaut connected
    b = _youtube_conn(client, u, "B")
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE connections SET status = 'error' WHERE id = ?",
                 (b["id"],))
    conn.commit()
    conn.close()
    client.delete(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
    client.post(f"/api/projects/{pid}/connections/{b['id']}", headers=u)
    r = client.post(f"/api/projects/{pid}/schedules/{sid}/run", headers=u)
    assert r.json()["posted"] is False
    assert "tidak ada akun youtube yang terhubung" in r.json()["note"]
    # lepas semua tautan -> perilaku lama lagi
    client.delete(f"/api/projects/{pid}/connections/{b['id']}", headers=u)
    r = client.post(f"/api/projects/{pid}/schedules/{sid}/run", headers=u)
    assert r.json()["posted"] is False
    assert "terhubung" in r.json()["note"] and "belum diimplementasikan" in r.json()["note"]


def test_tick_config_check_uses_effective_connections(client, owner, monkeypatch):
    # Akun sendiri (bukan owner) — alasan sama seperti tes di atas.
    u = second_user(client, owner, email="lt-effcheck@test.id")
    p = make_project(client, u, name="Eff Check Proj")
    pid = p["id"]
    a = _youtube_conn(client, u, "A")
    _verify_youtube(client, u, a["id"], monkeypatch)
    b = _youtube_conn(client, u, "B")
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE connections SET status = 'error' WHERE id = ?",
                 (b["id"],))
    conn.commit()
    conn.close()
    client.post(f"/api/projects/{pid}/connections/{b['id']}", headers=u)
    r = client.post(f"/api/projects/{pid}/leader/check", headers=u)
    assert r.status_code == 200
    kinds = [f["kind"] for f in r.json()["findings"]]
    assert "connection_effective" in kinds


# ---------------------------------------------------------------- snapshot + bootstrap
def test_snapshot_in_system_prompt(client, owner, monkeypatch):
    # Akun sendiri (bukan owner): _ready_project_local membuat koneksi
    # youtube 'connected' yang tidak boleh mencemari tes YouTube lain.
    u = second_user(client, owner, email="lt-snap@test.id")
    p = _ready_project_local(client, u, monkeypatch, name="Snap Proj")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Tugas gagal contoh", "kind": "script"},
                    headers=u)
    tid = r.json()["id"]
    client.put(f"/api/projects/{pid}/tasks/{tid}", json={"status": "failed"},
               headers=u)
    room = _project_room(client, u, pid)
    from app.db import connect
    with connect() as conn:
        system = pr._leader_system_prompt(
            conn, {"id": room["id"], "project_id": pid,
                   "account_id": _account_id(client, u), "name": "Snap Proj"})
    assert "KEADAAN PROJECT SAAT INI (data live" in system
    assert "youtube" in system.lower()
    assert "connected" in system
    assert "Daily" in system  # nama jadwal
    assert "Tugas gagal contoh" in system


def test_new_project_first_message_mentions_real_gaps(client, owner, monkeypatch):
    _mock_model(monkeypatch, "Draf.")
    p = make_project(client, owner, name="Boot Proj")  # kosong: tanpa niche
    pid = p["id"]
    room = _project_room(client, owner, pid)
    r = client.get(f"/api/chatrooms/{room['id']}", headers=owner)
    leader_msgs = [m for m in r.json()["messages"] if m["role"] == "leader"]
    assert leader_msgs
    first = leader_msgs[0]["body"]
    assert "Masih kurang" in first
    assert "Bible di-assign" in first  # benar-benar kurang di project baru
    assert "Jadwal diatur" in first
    assert "belum jelas" not in first  # teks generik lama sudah tidak ada
    # Log leader dari tick awal ada
    r = client.get(f"/api/projects/{pid}/log", headers=owner)
    assert any(l["kind"] == "leader" and "Tick" in l["message"]
               for l in r.json()["log"])


def test_template_creation_copies_schedules(client, owner):
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "INSERT INTO templates (account_id, name, category, description, "
        "structure, source, created_at) VALUES (0, 'Tpl Days', 'youtube', 't', "
        "?, 'builtin', ?)",
        (json.dumps({"agents": ["Script Writer"], "schedules": [
            {"name": "Selasa slot", "time": "19:00",
             "timezone": "America/New_York", "days": "Tue,Thu,Sat",
             "task": "Publish youtube video"}]}),
         datetime.now(timezone.utc).isoformat()))
    tpl_id = conn.execute(
        "SELECT id FROM templates WHERE name = 'Tpl Days'").fetchone()[0]
    conn.commit()
    conn.close()
    r = client.post(f"/api/templates/{tpl_id}/create-project",
                    json={"name": "Tpl Days Proj"}, headers=owner)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    r = client.get(f"/api/projects/{pid}/schedules", headers=owner)
    s = [x for x in r.json()["schedules"] if x["name"] == "Selasa slot"]
    assert len(s) == 1
    assert s[0]["time"] == "19:00"
    assert s[0]["timezone"] == "America/New_York"
    assert s[0]["days"] == "Tue,Thu,Sat"

# ---------------------------------------------------------------- cakupan 3 hari (aturan leader 7, 3 Des 2026)
RULE_7 = ("Tugas project yang berjalan harus selalu diperbarui sehingga "
          "minimal 3 hari ke depan sudah ada/terjadwal.")


def _window_dates():
    today = datetime.now(ZoneInfo("Asia/Jakarta")).date()
    return [(today + timedelta(days=i)).isoformat() for i in (1, 2, 3)]


def _prep_tasks(client, owner, pid):
    r = client.get(f"/api/projects/{pid}/tasks", headers=owner)
    assert r.status_code == 200, r.text
    return [t for t in r.json()["tasks"]
            if t["title"].startswith("Persiapan konten ")]


def _enable_automation(client, owner, pid):
    r = client.post(f"/api/projects/{pid}/automation", json={"enabled": True},
                    headers=owner)
    assert r.status_code == 200, r.text


def test_leader_rules_include_three_day_coverage(client, owner):
    # Kembalikan ke default dulu (tes round-trip di atas menyimpan aturan
    # custom di akun yang sama) supaya tidak bergantung urutan jalan.
    d = client.get("/api/owner/leader-rules", headers=owner).json()
    client.post("/api/owner/leader-rules", json={"rules": d["default"]},
                headers=owner)
    d = client.get("/api/owner/leader-rules", headers=owner).json()
    assert len(d["rules"]) == 8
    assert d["rules"][6] == RULE_7
    assert "layak publik dan aman untuk channel anak" in d["rules"][7]
    assert d["default"] == d["rules"]
    # Aturan 7 masuk ke system prompt leader (bukan hanya tersimpan).
    p = make_project(client, owner, name="Rules7 Proj")
    room = _project_room(client, owner, p["id"])
    from app.db import connect
    with connect() as conn:
        system = pr._leader_system_prompt(
            conn, {"id": room["id"], "project_id": p["id"],
                   "account_id": _account_id(client, owner), "name": "Rules7 Proj"})
    assert "ATURAN LEADER (berlaku setiap saat):" in system
    assert "minimal 3 hari ke depan sudah ada/terjadwal" in system


def test_tick_creates_prep_tasks_for_uncovered_days(client, owner, monkeypatch):
    _mock_model(monkeypatch, "Rencana konten: riset, naskah, rekam.")
    p = make_project(client, owner, name="Cover Proj")
    pid = p["id"]
    _enable_automation(client, owner, pid)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["tasks_created"] >= 3
    prep = _prep_tasks(client, owner, pid)
    assert sorted(t["title"].split(" ")[2].rstrip(":") for t in prep) == _window_dates()
    for t in prep:
        assert t["kind"] == "plan"
        assert t["agent_name"] == "Planner"
        # Judul jujur: "Persiapan ... rencanakan dan siapkan" — merencanakan,
        # bukan mengklaim konten sudah ada.
        assert t["title"].startswith("Persiapan konten ")
        assert "rencanakan dan siapkan" in t["title"]
    # Log leader mencatat tiap task persiapan yang dibuat.
    r = client.get(f"/api/projects/{pid}/log", headers=owner)
    assert any("Cakupan 3 hari" in l["message"] for l in r.json()["log"])
    # Tick kedua: tidak ada duplikasi — hari-hari itu sudah tertutup task
    # persiapan dari tick pertama.
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["tasks_created"] == 0
    assert len(_prep_tasks(client, owner, pid)) == 3


def test_tick_no_prep_tasks_when_window_covered(client, owner, monkeypatch):
    _mock_model(monkeypatch, "Draf.")
    # (a) Jadwal harian menutup semua hari dalam jendela.
    p = make_project(client, owner, name="Cover Daily Proj")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Daily", "time": "08:00", "timezone": "Asia/Jakarta",
        "task": "Publish video"}, headers=owner)
    _enable_automation(client, owner, pid)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    assert _prep_tasks(client, owner, pid) == []
    # (b) content_calendar menutup semua hari dalam jendela (tanpa jadwal).
    p2 = make_project(client, owner, name="Cover Cal Proj")
    pid2 = p2["id"]
    for d in _window_dates():
        r = client.post(f"/api/projects/{pid2}/calendar",
                        json={"date": d, "title": f"Konten {d}", "kind": "video"},
                        headers=owner)
        assert r.status_code == 200, r.text
    _enable_automation(client, owner, pid2)
    r = client.post(f"/api/projects/{pid2}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    assert _prep_tasks(client, owner, pid2) == []


def test_tick_coverage_respects_weekday_schedule_and_holiday(client, owner, monkeypatch):
    _mock_model(monkeypatch, "Draf.")
    p = make_project(client, owner, name="Cover Weekday Proj")
    pid = p["id"]
    # Jadwal hanya hari Senin — hari lain dalam jendela butuh task persiapan.
    client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Senin saja", "time": "08:00", "timezone": "Asia/Jakarta",
        "days": "Mon", "task": "Publish video"}, headers=owner)
    window = _window_dates()
    uncovered = [d for d in window
                 if datetime.fromisoformat(d).strftime("%a") != "Mon"]
    assert len(uncovered) >= 1
    # Libur di hari pertama yang tidak tertutup: hari itu TIDAK dibuatkan
    # task persiapan (libur = tidak ada aktivitas, sesuai aturan kalender).
    r = client.post(f"/api/projects/{pid}/holidays",
                    json={"date": uncovered[0], "name": "Libur Tes"}, headers=owner)
    assert r.status_code == 200, r.text
    expected = [d for d in uncovered if d != uncovered[0]]
    _enable_automation(client, owner, pid)
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    prep = _prep_tasks(client, owner, pid)
    assert sorted(t["title"].split(" ")[2].rstrip(":") for t in prep) == expected


def test_tick_coverage_skipped_when_automation_off(client, owner, monkeypatch):
    _mock_model(monkeypatch, "Draf.")
    p = make_project(client, owner, name="Cover Off Proj")
    pid = p["id"]
    # Tanpa jadwal, otomatisasi OFF: tick manual tidak boleh membuat task
    # persiapan — project tidak berjalan.
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    assert _prep_tasks(client, owner, pid) == []
