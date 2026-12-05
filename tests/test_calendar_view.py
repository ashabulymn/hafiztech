"""Tambahan 11 — Holidays gabung ke Content Calendar + kalender bulanan
dengan tanda nyata + persiapan leader. Tambahan 12 — checklist per project
(GET /api/projects/{id}/checklist sesuai state nyata)."""
import sqlite3
from datetime import date, datetime, timedelta, timezone

from conftest import make_project

import app.services as sv
from app.config import settings


def _db():
    return sqlite3.connect(settings.db_path)


def _tick(client, owner, pid):
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    return r.json()


def _marks(client, owner, pid, frm, to):
    r = client.get(f"/api/projects/{pid}/calendar-view?from={frm}&to={to}",
                   headers=owner)
    assert r.status_code == 200, r.text
    return r.json()


def _d(days):
    return (datetime.now(timezone.utc).date() + timedelta(days=days)).isoformat()


def test_calendar_view_merges_all_kinds(client, owner):
    p = make_project(client, owner, name="Cal View Proj")
    pid = p["id"]
    # Jendela 4-8 Des 2026: tidak ada tanggal seed di sini (seed Des 2026:
    # Harbolnas 12 Des + Natal 25 Des) — jadi mark yang muncul hanya dari data tes.
    frm, to = "2026-12-04", "2026-12-08"
    # Jadwal harian (tanpa days) jam 08:00 — mark biru tiap tanggal kecuali libur.
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Jadwal Harian", "time": "08:00", "task": "Publish video"},
        headers=owner)
    assert r.status_code == 200, r.text
    # Libur 6 Des, event 7 Des, konten 8 Des.
    r = client.post(f"/api/projects/{pid}/holidays",
                    json={"date": "2026-12-06", "name": "Libur Tes"}, headers=owner)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/projects/{pid}/calendar-events", json={
        "date": "2026-12-07", "kind": "event", "title": "Event Tes",
        "note": "Keterangan event tes."}, headers=owner)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/projects/{pid}/calendar", json={
        "date": "2026-12-08", "title": "Konten Tes", "kind": "video"},
        headers=owner)
    assert r.status_code == 200, r.text
    view = _marks(client, owner, pid, frm, to)
    marks = view["marks"]

    def has(d, kind):
        return any(m["date"] == d and m["kind"] == kind for m in marks)

    assert has("2026-12-06", "holiday")
    assert not has("2026-12-06", "schedule")  # libur: jadwal tidak jalan
    assert has("2026-12-07", "schedule")
    assert has("2026-12-07", "event")
    ev = [m for m in marks if m["date"] == "2026-12-07" and m["kind"] == "event"][0]
    assert ev["title"] == "Event Tes" and ev["note"] == "Keterangan event tes."
    assert has("2026-12-08", "content")
    assert has("2026-12-04", "schedule")
    assert view["summary"]["holiday"] == 1
    assert view["summary"]["event"] == 1
    assert view["summary"]["content"] == 1
    assert view["summary"]["schedule"] == 4  # 4,5,7,8 Des (6 Des libur)


def test_seed_is_idempotent(client, owner):
    p = make_project(client, owner, name="Cal Seed Proj")
    pid = p["id"]
    _marks(client, owner, pid, "2026-12-01", "2027-12-31")
    conn = _db()
    h1 = conn.execute("SELECT COUNT(*) FROM holidays WHERE project_id = ?",
                      (pid,)).fetchone()[0]
    e1 = conn.execute("SELECT COUNT(*) FROM calendar_events WHERE project_id = ? "
                      "AND source = 'seed'", (pid,)).fetchone()[0]
    conn.close()
    assert h1 >= 19 and e1 >= 12  # 19 libur + 12 event dalam jendela seed
    _marks(client, owner, pid, "2026-12-01", "2027-12-31")
    conn = _db()
    h2 = conn.execute("SELECT COUNT(*) FROM holidays WHERE project_id = ?",
                      (pid,)).fetchone()[0]
    e2 = conn.execute("SELECT COUNT(*) FROM calendar_events WHERE project_id = ? "
                      "AND source = 'seed'", (pid,)).fetchone()[0]
    # Tiap tanggal seed tepat satu baris.
    n_natal = conn.execute(
        "SELECT COUNT(*) FROM holidays WHERE project_id = ? AND date = '2027-08-17'",
        (pid,)).fetchone()[0]
    n_harbolnas = conn.execute(
        "SELECT COUNT(*) FROM calendar_events WHERE project_id = ? AND date = '2027-12-12' "
        "AND title LIKE 'Harbolnas%'", (pid,)).fetchone()[0]
    conn.close()
    assert (h2, e2) == (h1, e1)
    assert n_natal == 1 and n_harbolnas == 1


def test_tick_creates_one_prep_task_and_priority_marks(client, owner):
    p = make_project(client, owner, name="Cal Prep Proj")
    pid = p["id"]
    ev_date = _d(5)
    r = client.post(f"/api/projects/{pid}/calendar-events", json={
        "date": ev_date, "kind": "event", "title": "Uji Event Lima Hari",
        "note": "Event tes persiapan."}, headers=owner)
    assert r.status_code == 200, r.text
    res = _tick(client, owner, pid)
    assert res["tasks_created"] >= 1
    title = f"Persiapan Uji Event Lima Hari ({ev_date}): siapkan konten dan jadwal"
    conn = _db()
    tasks = conn.execute(
        "SELECT id, kind, agent_id FROM tasks WHERE project_id = ? AND title = ?",
        (pid, title)).fetchall()
    assert len(tasks) == 1
    assert tasks[0][1] == "plan"
    assert tasks[0][2] is not None  # ter-assign ke Planner
    # Mark priority hijau 3 hari sebelum event.
    # CATATAN 5 Des 2026: hitung HANYA mark untuk event ini (filter judul)
    # — seed tanggal nyata (mis. Harbolnas 12 Des) ikut masuk horizon
    # 7 hari tick begitu "today" mencapai 5 Des, dan mark-nya (judul
    # "Persiapan Harbolnas") menumpang di tanggal yang sama. Tanpa filter
    # judul, tes ini rapuh terhadap tanggal (lolos saat today <= 4 Des,
    # gagal mulai 5 Des) padahal perilaku tick-nya benar.
    ev = date.fromisoformat(ev_date)
    for delta in (3, 2, 1):
        d = (ev - timedelta(days=delta)).isoformat()
        n = conn.execute(
            "SELECT COUNT(*) FROM calendar_events WHERE project_id = ? AND date = ? "
            "AND kind = 'priority' AND source = 'leader' "
            "AND title = 'Persiapan Uji Event Lima Hari'", (pid, d)).fetchone()[0]
        assert n == 1, f"tidak ada mark priority untuk {d}"
    conn.close()
    # Tick kedua: TIDAK menduplikasi task maupun mark.
    # (Filter judul — alasan sama seperti di atas: mark seed Harbolnas
    # ikut terhitung bila dihitung semua.)
    _tick(client, owner, pid)
    conn = _db()
    n_tasks = conn.execute(
        "SELECT COUNT(*) FROM tasks WHERE project_id = ? AND title = ?",
        (pid, title)).fetchone()[0]
    n_marks = conn.execute(
        "SELECT COUNT(*) FROM calendar_events WHERE project_id = ? "
        "AND kind = 'priority' AND source = 'leader' "
        "AND title = 'Persiapan Uji Event Lima Hari'", (pid,)).fetchone()[0]
    conn.close()
    assert n_tasks == 1
    assert n_marks == 3


def test_tick_ignores_past_events(client, owner):
    p = make_project(client, owner, name="Cal Past Proj")
    pid = p["id"]
    past = _d(-3)
    r = client.post(f"/api/projects/{pid}/calendar-events", json={
        "date": past, "kind": "event", "title": "Event Lewat",
        "note": "Sudah lewat."}, headers=owner)
    assert r.status_code == 200, r.text
    _tick(client, owner, pid)
    conn = _db()
    n = conn.execute(
        "SELECT COUNT(*) FROM tasks WHERE project_id = ? AND title LIKE 'Persiapan Event Lewat%'",
        (pid,)).fetchone()[0]
    # Hitung HANYA mark untuk event yang lewat (filter judul) — mark seed
    # (mis. Harbolnas 12 Des, masuk horizon 7 hari sejak today 5 Des)
    # bukan bukti tick menyentuh event yang lewat.
    m = conn.execute(
        "SELECT COUNT(*) FROM calendar_events WHERE project_id = ? "
        "AND kind = 'priority' AND source = 'leader' "
        "AND title LIKE 'Persiapan Event Lewat%'", (pid,)).fetchone()[0]
    conn.close()
    assert n == 0
    assert m == 0


def test_schedule_is_due_false_on_holiday():
    sched = {"enabled": 1, "time": "08:00", "timezone": "Asia/Jakarta",
             "days": "", "last_run_at": None}
    now = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)  # 19:00 WIB
    assert sv.schedule_is_due(sched, now) is True
    assert sv.schedule_is_due(sched, now, holidays={"2026-12-03"}) is False
    assert sv.schedule_is_due(sched, now, holidays={"2026-12-04"}) is True


def test_tick_skips_schedule_on_holiday(client, owner):
    from zoneinfo import ZoneInfo

    p = make_project(client, owner, name="Cal Holiday Skip Proj")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True},
                headers=owner)
    # Jadwal harian jam 00:00 — due kapan pun hari ini setelah tengah malam WIB.
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Jadwal Libur", "time": "00:00", "task": "Publish video"},
        headers=owner)
    assert r.status_code == 200, r.text
    # Libur memakai tanggal LOKAL jadwal (Asia/Jakarta), bukan tanggal UTC.
    today = datetime.now(timezone.utc).astimezone(
        ZoneInfo("Asia/Jakarta")).date().isoformat()
    r = client.post(f"/api/projects/{pid}/holidays",
                    json={"date": today, "name": "Libur Hari Ini"}, headers=owner)
    assert r.status_code == 200, r.text
    res = _tick(client, owner, pid)
    assert res["schedules_run"] == 0
    assert res["schedules_skipped"] >= 1
    conn = _db()
    last = conn.execute(
        "SELECT last_status FROM schedules WHERE project_id = ? AND name = 'Jadwal Libur'",
        (pid,)).fetchone()[0]
    conn.close()
    assert last != "completed"  # tidak dijalankan di hari libur


def test_calendar_events_validation_and_delete(client, owner):
    p = make_project(client, owner, name="Cal Event CRUD Proj")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/calendar-events", json={
        "date": "2027-01-15", "kind": "bogus", "title": "X"}, headers=owner)
    assert r.status_code == 400, r.text
    r = client.post(f"/api/projects/{pid}/calendar-events", json={
        "date": "15-01-2027", "kind": "event", "title": "X"}, headers=owner)
    assert r.status_code == 400, r.text
    r = client.post(f"/api/projects/{pid}/calendar-events", json={
        "date": "2027-01-15", "kind": "priority", "title": "Fokus Januari",
        "note": "Awal tahun."}, headers=owner)
    assert r.status_code == 200, r.text
    eid = r.json()["id"]
    view = _marks(client, owner, pid, "2027-01-01", "2027-01-31")
    assert any(m["date"] == "2027-01-15" and m["kind"] == "priority"
               and m["title"] == "Fokus Januari" for m in view["marks"])
    r = client.delete(f"/api/projects/{pid}/calendar-events/{eid}", headers=owner)
    assert r.status_code == 200, r.text
    view = _marks(client, owner, pid, "2027-01-01", "2027-01-31")
    assert not any(m.get("id") == eid for m in view["marks"])


def test_holidays_tab_removed_from_app_js():
    from pathlib import Path

    src = (Path(__file__).resolve().parent.parent / "app/static/app.js"
           ).read_text(encoding="utf-8")
    assert 'tabBtn("holidays"' not in src
    assert 'tab === "holidays"' not in src
    assert 'tabBtn("calendar", "Content Calendar")' in src
    assert "cal-grid-wrap" in src
    assert "cal-legend" in src


def test_checklist_endpoint_matches_real_state(client, owner):
    # Item yang terikat PROJECT (bukan akun) bersifat deterministik walau
    # DB sesi dipakai bersama tes lain (koneksi/provider akun bisa bocor
    # dari tes lain — jadi done total tidak di-assert mutlak, melainkan
    # konsistensi done == jumlah item done + nilai item project).
    # Project 1: baru dibuat — leader selesai; template + jadwal belum.
    p1 = make_project(client, owner, name="Checklist Proj Satu")
    r = client.get(f"/api/projects/{p1['id']}/checklist", headers=owner)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 6
    assert {c["key"] for c in body["checklist"]} == {
        "connection", "template", "bible", "provider", "leader", "schedule"}
    c1 = {c["key"]: c["done"] for c in body["checklist"]}
    assert c1["leader"] is True
    assert c1["template"] is False
    assert c1["schedule"] is False
    assert body["done"] == sum(1 for v in c1.values() if v)
    # Project 2: niche + jadwal → template + schedule + leader selesai.
    p2 = make_project(client, owner, name="Checklist Proj Dua", niche="edukasi")
    r = client.post(f"/api/projects/{p2['id']}/schedules", json={
        "name": "Jadwal Rutin", "time": "09:00", "task": "Publish video"},
        headers=owner)
    assert r.status_code == 200, r.text
    r = client.get(f"/api/projects/{p2['id']}/checklist", headers=owner)
    assert r.status_code == 200, r.text
    body = r.json()
    c2 = {c["key"]: c["done"] for c in body["checklist"]}
    assert c2["template"] is True
    assert c2["schedule"] is True
    assert c2["leader"] is True
    assert body["done"] == sum(1 for v in c2.values() if v)
    assert body["total"] == 6
