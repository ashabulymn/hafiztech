"""Tambahan 10 — laporan jujur berbasis data:
- Ringkasan tick dihitung dari eksekusi nyata (bukan angka hardcode).
- Balasan chat leader hanya menyatakan fakta dari snapshot/DB.
- Pesan inbox eskalasi menyebut data konkret (nama, alasan, retry)."""
import sqlite3

from conftest import make_project

import app.routers.prompts as pr
from app.config import settings


class _FakeResp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def _completion(text):
    return _FakeResp(200, {"choices": [{"message": {"content": text}}]})


def _tick(client, owner, pid):
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=owner)
    assert r.status_code == 200, r.text
    return r.json()


def _inbox_bodies(client, owner, after_id=0):
    r = client.get("/api/inbox", headers=owner)
    assert r.status_code == 200, r.text
    return [m["body"] for m in r.json()["messages"] if m["id"] > after_id]


def _max_inbox_id(client, owner):
    r = client.get("/api/inbox", headers=owner)
    msgs = r.json()["messages"]
    return max((m["id"] for m in msgs), default=0)


def _set_schedule_failed(pid, name="Jadwal Gagal Tes"):
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE schedules SET last_status = 'failed' WHERE project_id = ? "
                 "AND name = ?", (pid, name))
    conn.commit()
    conn.close()


def test_tick_failed_schedule_reports_failure_honestly(client, owner):
    p = make_project(client, owner, name="Honest Sched Proj")
    pid = p["id"]
    # Jadwal TIDAK due (jam 23:59, tick jalan siang) + terakhir gagal.
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Jadwal Gagal Tes", "time": "23:59", "task": "Publish video"},
        headers=owner)
    assert r.status_code == 200, r.text
    _set_schedule_failed(pid)
    before = _max_inbox_id(client, owner)
    res = _tick(client, owner, pid)
    assert res["schedules_run"] == 0  # tidak dijalankan — jangan klaim jalan
    assert "berhasil" not in res.get("summary", "")
    bodies = _inbox_bodies(client, owner, after_id=before)
    esc = [b for b in bodies if "Jadwal Gagal Tes" in b and "gagal" in b]
    assert esc, f"eskalasi jadwal gagal tidak ada; inbox: {bodies}"
    assert not any("ter-posting" in b and "Jadwal Gagal Tes" in b for b in bodies)


def test_tick_empty_project_counts_zero_and_no_false_claims(client, owner):
    p = make_project(client, owner, name="Honest Empty Proj")
    pid = p["id"]
    before = _max_inbox_id(client, owner)
    res = _tick(client, owner, pid)
    # Tidak ada jadwal/provider/koneksi — tidak ada yang bisa jalan.
    assert res["schedules_run"] == 0
    assert res["tasks_executed"] == 0
    bodies = _inbox_bodies(client, owner, after_id=before)
    assert bodies, "tick project kosong harus melapor"
    # Ringkasan tick ini sendiri jujur: kegagalan dijalankan disebut
    # angkanya ("3 task gagal dijalankan"), bukan disembunyikan.
    summary = [b for b in bodies if b.startswith("[Leader — Honest Empty Proj] Tick")]
    assert summary, f"ringkasan tick tidak ada; inbox: {bodies}"
    assert "0 jadwal jalan" in summary[0]
    assert "gagal dijalankan" in summary[0]
    # Kekurangan nyata sudah dilaporkan (oleh tick bootstrap saat project
    # dibuat — pesan gap di-dedupe 24 jam, jadi tick kedua tidak mengulang):
    # ambil semua inbox project ini, bukan hanya yang baru.
    r = client.get("/api/inbox", headers=owner)
    proj_bodies = [m["body"] for m in r.json()["messages"]
                   if m.get("project_id") == pid]
    joined = "\n".join(proj_bodies)
    assert ("Checklist belum lengkap" in joined or "Tidak ada model chat" in joined
            or "Isi API key" in joined or "Hubungkan akun" in joined), joined
    # Tanpa satu pun klaim palsu di semua pesan project ini.
    assert "sudah terhubung" not in joined
    assert "berjalan" not in joined
    assert "berhasil" not in joined


def test_chat_prompt_shows_real_unverified_status(client, owner, monkeypatch):
    p = make_project(client, owner, name="Honest Snap Proj")
    pid = p["id"]
    conn = sqlite3.connect(settings.db_path)
    acc = conn.execute("SELECT id FROM accounts WHERE email = 'owner@test.id'"
                       ).fetchone()[0]
    conn.execute(
        "INSERT INTO connections (account_id, platform, account_name, auth_method, "
        "status, created_at) VALUES (?, 'youtube', 'YT Belum Verif', 'api', "
        "'unverified', ?)",
        (acc, "2026-12-03T00:00:00+00:00"))
    conn.commit()
    conn.close()
    r = client.post("/api/providers", json={
        "type": "openai", "name": "P", "base_url": "https://x.example/v1",
        "api_key": "k", "models": "muse-spark"}, headers=owner)
    assert r.status_code == 200, r.text
    r = client.get("/api/chatrooms", headers=owner)
    rid = [c for c in r.json()["chatrooms"] if c.get("project_id") == pid][0]["id"]
    seen = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        seen["system"] = json["messages"][0]["content"]
        return _completion("Baik, saya cek dulu.")

    monkeypatch.setattr(pr.httpx, "post", fake_post)
    r = client.post(f"/api/chatrooms/{rid}/messages",
                    json={"body": "Apakah YouTube sudah terhubung?"}, headers=owner)
    assert r.status_code == 200, r.text
    system = seen["system"]
    # Snapshot yang dikirim ke model mengandung status SEBENARNYA.
    assert "youtube (YT Belum Verif) — unverified" in system
    assert "Koneksi efektif: tidak ada" not in system
    # Instruksi kejujuran eksplisit ada di prompt.
    assert "HANYA nyatakan fakta" in system
    assert "tidak ada data" in system


def test_failed_task_escalation_names_reason_and_retries(client, owner, monkeypatch):
    """Task gagal 3x: eskalasi menyebut nama task, alasan gagal sebenarnya,
    dan jumlah retry — bukan kalimat umum."""
    import app.services as sv

    p = make_project(client, owner, name="Honest Retry Proj")
    pid = p["id"]
    # Task 'script' yang gagal, sudah revisi 2x; tanpa model chat eksekusi
    # gagal dengan alasan nyata "belum ada model chat".
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "INSERT INTO tasks (project_id, title, kind, status, revision, created_at, updated_at) "
        "VALUES (?, 'Naskah Uji Gagal', 'script', 'failed', 2, ?, ?)",
        (pid, "2026-12-03T00:00:00+00:00", "2026-12-03T00:00:00+00:00"))
    conn.commit()
    conn.close()
    # Alasan gagal dibuat deterministik: model chat tidak ada.
    monkeypatch.setattr(
        sv, "_call_chat_model",
        lambda *a, **k: (None, "belum ada model chat yang terdaftar di Provider"))
    before = _max_inbox_id(client, owner)
    res = _tick(client, owner, pid)
    assert res["escalated"] >= 1
    bodies = _inbox_bodies(client, owner, after_id=before)
    esc = [b for b in bodies if "Naskah Uji Gagal" in b and "3x" in b]
    assert esc, f"eskalasi 3x tidak ada; inbox: {bodies}"
    assert "belum ada model chat" in esc[0], f"alasan gagal tidak disebut: {esc[0]}"
