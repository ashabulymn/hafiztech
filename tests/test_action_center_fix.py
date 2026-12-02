"""Tambahan 4 (3 Des 2026): Action Center diperbaiki seperti ASY §11 —
semua id terhitung lewat /resolve, verify_ref untuk stored item,
verifikasi koneksi memeriksa kedaluwarsa (+refresh OAuth),
readiness live, daftar actionable vs verified, pembatalan."""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import app.routers.resources as res
from app.config import settings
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


def _account_id(client, owner):
    return client.get("/api/auth/me", headers=owner).json()["id"]


def _provider_no_key(client, owner, name="NoKey"):
    r = client.post("/api/providers", json={
        "type": "openai", "name": name, "base_url": "https://api.openai.com/v1"},
        headers=owner)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _set_provider_key(client, owner, pid, key="sk-test"):
    r = client.put(f"/api/providers/{pid}", json={
        "type": "openai", "name": "NoKey", "base_url": "https://api.openai.com/v1",
        "api_key": key}, headers=owner)
    assert r.status_code == 200, r.text


def _action_ids(client, owner):
    return [i["id"] for i in client.get("/api/owner/action-center", headers=owner).json()["items"]]


@pytest.fixture(autouse=True)
def _clean_connections_created_here():
    """Tes file ini wajib memakai akun owner (endpoint owner-only) dan
    beberapa tes menyisipkan koneksi YouTube 'connected'. Tanpa cleanup,
    koneksi itu mencemari tes lain yang mengasumsikan owner belum punya
    koneksi YouTube (check-video lebih memilih oauth, hitung oauth == 1,
    run pipeline menganggap posted). Hapus koneksi yang dibuat selama tes."""
    conn = sqlite3.connect(settings.db_path)
    before = conn.execute("SELECT COALESCE(MAX(id), 0) FROM connections").fetchone()[0]
    conn.close()
    yield
    conn = sqlite3.connect(settings.db_path)
    conn.execute("DELETE FROM connections WHERE id > ?", (before,))
    conn.commit()
    conn.close()


def test_resolve_sched_conflict_prov_no_422(client, owner):
    # sched-: jadwal gagal
    p = make_project(client, owner, name="AC Sched Proj")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Jadwal Rusak", "time": "08:00", "task": "Publish video"},
        headers=owner)
    sid = r.json()["id"]
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE schedules SET last_status = 'failed' WHERE id = ?", (sid,))
    conn.commit()
    conn.close()
    # conflict-: aturan bible bertentangan
    r = client.post("/api/bibles", json={"name": "B AC", "description": "x"},
                    headers=owner)
    bible_id = r.json()["id"]
    r = client.post(f"/api/bibles/{bible_id}/rules", json={"text": "R1"},
                    headers=owner)
    assert r.status_code == 200, r.text
    rule_id = r.json()["rule_id"]
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE bible_rules SET status = 'conflicted' WHERE id = ?", (rule_id,))
    conn.commit()
    conn.close()
    # prov-: provider tanpa key
    prov_id = _provider_no_key(client, owner, "ACNoKey")
    ids = _action_ids(client, owner)
    assert f"sched-{sid}" in ids
    assert f"conflict-{rule_id}" in ids
    assert f"prov-{prov_id}" in ids
    # resolve ketiganya TANPA 422; masih gagal -> needs_attention
    for item_id in (f"sched-{sid}", f"conflict-{rule_id}", f"prov-{prov_id}"):
        r = client.post(f"/api/owner/action-center/{item_id}/resolve", headers=owner)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "needs_attention"
    # Perbaiki kondisinya -> resolve lolos.
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE schedules SET last_status = 'completed' WHERE id = ?", (sid,))
    conn.execute("UPDATE bible_rules SET status = 'active' WHERE id = ?", (rule_id,))
    conn.commit()
    conn.close()
    _set_provider_key(client, owner, prov_id)
    for item_id in (f"sched-{sid}", f"conflict-{rule_id}", f"prov-{prov_id}"):
        r = client.post(f"/api/owner/action-center/{item_id}/resolve", headers=owner)
        assert r.json()["verified"] is True, r.text
        assert r.json()["status"] == "verified"


def test_stored_complete_uses_verify_ref(client, owner):
    prov_id = _provider_no_key(client, owner, "RefKey")
    # ref benar tapi key belum ada -> needs_attention
    r = client.post("/api/owner/action-center", json={
        "title": "Isi key provider", "verify_method": "provider_key_set",
        "verify_ref": str(prov_id)}, headers=owner)
    item_id = r.json()["id"]
    r = client.post(f"/api/owner/action-center/{item_id}/complete", headers=owner)
    assert r.json()["status"] == "needs_attention"
    # isi key -> complete lagi -> verified
    _set_provider_key(client, owner, prov_id)
    r = client.post(f"/api/owner/action-center/{item_id}/complete", headers=owner)
    assert r.json()["status"] == "verified"
    # ref salah -> needs_attention dengan alasan jujur
    r = client.post("/api/owner/action-center", json={
        "title": "Ref salah", "verify_method": "provider_key_set",
        "verify_ref": "999999"}, headers=owner)
    bad_id = r.json()["id"]
    r = client.post(f"/api/owner/action-center/{bad_id}/complete", headers=owner)
    assert r.json()["status"] == "needs_attention"
    assert "tidak ditemukan" in (r.json().get("detail") or "")
    # method butuh ref tapi ref kosong (baris lama) -> needs_attention,
    # bukan verifikasi ID yang salah
    r = client.post("/api/owner/action-center", json={
        "title": "Tanpa ref", "verify_method": "schedule_ok"}, headers=owner)
    noref_id = r.json()["id"]
    r = client.post(f"/api/owner/action-center/{noref_id}/complete", headers=owner)
    assert r.json()["status"] == "needs_attention"
    assert "tidak ada referensi verifikasi" in (r.json().get("detail") or "")


def test_connection_verify_fails_when_expired(client, owner):
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    conn = sqlite3.connect(settings.db_path)
    cur = conn.execute(
        "INSERT INTO connections (account_id, platform, account_name, auth_method, "
        "status, expires_at, created_at) VALUES (?, 'youtube', 'YT Exp', 'api', "
        "'connected', ?, ?)",
        (_account_id(client, owner), past,
         datetime.now(timezone.utc).isoformat()))
    cid = cur.lastrowid
    conn.commit()
    conn.close()
    assert f"conn-{cid}" in _action_ids(client, owner)
    r = client.post(f"/api/owner/action-center/conn-{cid}/resolve", headers=owner)
    assert r.status_code == 200
    assert r.json()["verified"] is False
    assert r.json()["status"] == "needs_attention"
    assert "kedaluwarsa" in (r.json().get("detail") or "")


def test_resolve_conn_oauth_refreshes_first(client, owner, monkeypatch):
    past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    conn = sqlite3.connect(settings.db_path)
    cur = conn.execute(
        "INSERT INTO connections (account_id, platform, account_name, auth_method, "
        "status, expires_at, access_token, refresh_token, created_at) "
        "VALUES (?, 'youtube', 'YT OAuth', 'oauth', 'connected', ?, 'old', 'ref-1', ?)",
        (_account_id(client, owner), past,
         datetime.now(timezone.utc).isoformat()))
    cid = cur.lastrowid
    conn.commit()
    conn.close()

    def fake_post(url, data=None, headers=None, timeout=None, **kw):
        assert "oauth2.googleapis.com/token" in url
        return _FakeResp(200, {"access_token": "acc-2", "expires_in": 3600})

    monkeypatch.setattr(res.httpx, "post", fake_post)
    r = client.post(f"/api/owner/action-center/conn-{cid}/resolve", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["verified"] is True
    conn = sqlite3.connect(settings.db_path)
    row = conn.execute(
        "SELECT access_token FROM connections WHERE id = ?", (cid,)).fetchone()
    conn.close()
    assert row[0] == "acc-2"


def test_verified_items_leave_actionable_list(client, owner):
    r = client.post("/api/owner/action-center", json={
        "title": "Aksi custom", "verify_method": "custom"}, headers=owner)
    item_id = r.json()["id"]
    r = client.post(f"/api/owner/action-center/{item_id}/complete", headers=owner)
    assert r.json()["status"] == "verified"
    d = client.get("/api/owner/action-center", headers=owner).json()
    assert all(i["id"] != item_id for i in d["items"])
    assert any(i["id"] == item_id for i in d["verified"])


def test_delete_cancels_stored_item(client, owner):
    r = client.post("/api/owner/action-center", json={
        "title": "Aksi batal", "verify_method": "custom"}, headers=owner)
    item_id = r.json()["id"]
    r = client.delete(f"/api/owner/action-center/{item_id}", headers=owner)
    assert r.status_code == 200
    assert r.json()["status"] == "cancelled"
    d = client.get("/api/owner/action-center", headers=owner).json()
    assert all(i["id"] != item_id for i in d["items"])
    assert all(i["id"] != item_id for i in d["verified"])
    # hapus item yang tidak ada -> 404
    r = client.delete("/api/owner/action-center/999999", headers=owner)
    assert r.status_code == 404


def test_readiness_reflects_open_actions_and_stuck_tasks(client, owner):
    p = make_project(client, owner, name="Ready Proj")
    pid = p["id"]
    r = client.post("/api/owner/action-center", json={
        "title": "Aksi terbuka project", "project_id": pid,
        "verify_method": "custom"}, headers=owner)
    assert r.status_code == 200
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Tugas macet", "kind": "script"}, headers=owner)
    tid = r.json()["id"]
    client.put(f"/api/projects/{pid}/tasks/{tid}", json={"status": "failed"},
               headers=owner)
    r = client.get(f"/api/projects/{pid}/readiness", headers=owner)
    assert r.status_code == 200
    d = r.json()
    assert d["ready"] is False
    assert d["score"] < 100
    assert "Aksi terbuka project" in d["open_actions"]
    assert "Tugas macet" in d["stuck_tasks"]
    assert d["checklist_gaps"]  # project baru masih ada gap
    # overview ikut menampilkan readiness
    ov = client.get("/api/owner/overview", headers=owner).json()
    proj = [x for x in ov["projects"] if x["name"] == "Ready Proj"][0]
    assert proj["readiness_score"] == d["score"]
    assert proj["ready"] is False


def test_action_center_shows_all_four_computed_types(client, owner):
    # conn-: koneksi youtube connected tapi SUDAH kedaluwarsa (koreksi
    # 3 Des 2026: aksi conn- hanya muncul bila token sudah habis — token
    # yang "akan habis" masih ditangani refresh otomatis tick dan hanya
    # tampil sebagai health di Connection, bukan aksi).
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "INSERT INTO connections (account_id, platform, account_name, auth_method, "
        "status, expires_at, created_at) VALUES (?, 'youtube', 'YT Soon', 'api', "
        "'connected', ?, ?)",
        (_account_id(client, owner), yesterday,
         datetime.now(timezone.utc).isoformat()))
    conn.commit()
    conn.close()
    # sched-: jadwal gagal
    p = make_project(client, owner, name="AC Four Proj")
    r = client.post(f"/api/projects/{p['id']}/schedules", json={
        "name": "Jadwal Gagal", "time": "08:00", "task": "Publish video"},
        headers=owner)
    sid = r.json()["id"]
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE schedules SET last_status = 'failed' WHERE id = ?", (sid,))
    conn.commit()
    conn.close()
    # conflict-: aturan bertentangan
    r = client.post("/api/bibles", json={"name": "B Four", "description": "x"},
                    headers=owner)
    bible_id = r.json()["id"]
    r = client.post(f"/api/bibles/{bible_id}/rules", json={"text": "R1"},
                    headers=owner)
    assert r.status_code == 200, r.text
    rule_id = r.json()["rule_id"]
    conn = sqlite3.connect(settings.db_path)
    conn.execute("UPDATE bible_rules SET status = 'conflicted' WHERE id = ?", (rule_id,))
    conn.commit()
    conn.close()
    _provider_no_key(client, owner, "FourNoKey")
    ids = _action_ids(client, owner)
    assert any(i.startswith("conn-") for i in ids)
    assert f"sched-{sid}" in ids
    assert f"conflict-{rule_id}" in ids
    assert any(i.startswith("prov-") for i in ids)
