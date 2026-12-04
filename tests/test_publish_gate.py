"""Gate publish wajib + aturan judul/deskripsi (perintah owner 4 Des 2026,
13:14 + 13:16 WIB — cacat judul S1E1). Ekstrak -> gate -> upload; gate
gagal = upload TIDAK dipanggil, task failed (retry maks 3x lalu
needs_owner via pola tick yang sudah ada), Log + inbox jujur.
Juga: endpoint GET /api/tools/{id}/check + PUT /api/skills/{id},
pengayaan skill 2/5/6, instruksi baris 'Judul:' di prompt naskah,
dan larangan header di prompt auto-fix QC."""
import json
import sqlite3
import subprocess
from datetime import datetime, timedelta, timezone

import app.routers.resources as res
import app.services as svc
from app.db import connect
from conftest import make_project, second_user


# ---------------------------------------------------------------- gate (unit)
def test_gate_passes_good_example():
    ok, reasons = svc.check_publish_gate(
        svc.GOOD_TITLE_EXAMPLE, svc.GOOD_DESCRIPTION_EXAMPLE, True)
    assert ok, reasons
    assert reasons == []


def test_gate_blocks_revision_note_title():
    ok, reasons = svc.check_publish_gate(
        "Berikut revisi QC (Revision 1) — riset yang diperbaiki saja, belum produksi, belum render, belum upload.",
        "Naskah pendek tentang Domang.", True)
    assert not ok
    assert any("tidak layak publik" in r or "teks internal" in r for r in reasons)


def test_gate_blocks_process_words_in_description_and_empty_and_long_title():
    ok, _ = svc.check_publish_gate("Judul bersih", "Berikut naskah yang saya tulis.", True)
    assert not ok
    ok, reasons = svc.check_publish_gate("", "Deskripsi bersih.", False)
    assert not ok and any("kosong" in r for r in reasons)
    ok, reasons = svc.check_publish_gate("x" * 101, "Deskripsi bersih.", False)
    assert not ok and any("100" in r for r in reasons)
    ok, _ = svc.check_publish_gate("Judul bersih", "Deskripsi bersih.", False)
    assert ok


def test_gate_blocks_indonesian_for_kids_only():
    ok, _ = svc.check_publish_gate(
        "Balon Merah Domang", "Domang bermain dengan balon merah.", True)
    # 'berikut/revisi/belum/naskah' tidak ada, tapi 'dengan' menandai Indonesia.
    assert not ok
    ok, _ = svc.check_publish_gate(
        "Balon Merah Domang", "Domang bermain dengan balon merah.", False)
    assert ok  # non-Kids: aturan bahasa Inggris tidak berlaku


# ---------------------------------------------------------------- ekstraksi judul
def _seed_drafts(pid, drafts):
    with connect() as conn:
        for d in drafts:
            conn.execute(
                "INSERT INTO project_memory (project_id, content, kind, created_at) "
                "VALUES (?, ?, 'agent_result', ?)",
                (pid, d, datetime.now(timezone.utc).isoformat()))


def test_extract_uses_judul_line_from_newest_draft(client, owner):
    p = make_project(client, owner, name="Extract Judul")
    _seed_drafts(p["id"], [
        "Judul: Judul Lama\nIsi lama.",
        "Judul: The Red Balloon | Learn RED with Domang | Domang's World\nJoin Domang!",
    ])
    title, desc = svc._extract_title_from_drafts(
        p["id"], {"title": "Publish Short 2026-12-04 ke YouTube"})
    assert title == "The Red Balloon | Learn RED with Domang | Domang's World"
    assert "Judul:" not in desc
    assert "Join Domang!" in desc


def test_extract_skips_revision_only_draft_and_uses_older(client, owner):
    p = make_project(client, owner, name="Extract Skip Revisi")
    _seed_drafts(p["id"], [
        "Judul: The Red Balloon | Learn RED with Domang\nJoin Domang!",
        "Berikut revisi QC (Revision 1) — riset yang diperbaiki saja, belum produksi, belum render, belum upload.",
    ])
    title, _ = svc._extract_title_from_drafts(
        p["id"], {"title": "Publish Short 2026-12-04 ke YouTube"})
    assert title == "The Red Balloon | Learn RED with Domang"
    assert "revisi" not in title.lower()


def test_extract_falls_back_to_cleaned_task_title(client, owner):
    p = make_project(client, owner, name="Extract Fallback")
    title, _ = svc._extract_title_from_drafts(
        p["id"], {"title": "Publish Short 2026-12-04 ke YouTube"})
    assert title == "" or "2026-12-04" not in title
    assert "ke YouTube" not in title
    # Fallback dari judul task non-Shorts yang bermakna:
    title, _ = svc._extract_title_from_drafts(
        p["id"], {"title": "Publish Short Video Shorts S1E1 The Red Balloon"})
    assert "S1E1 The Red Balloon" in title


def test_clean_description_drops_process_lines_not_whole_draft():
    desc = svc._clean_description(
        "Judul: The Red Balloon\nBerikut revisi QC (Revision 1) — catatan.\n"
        "Join Domang in Sunny Meadow!\nBelum produksi — abaikan.")
    assert "Judul:" not in desc
    assert "revisi" not in desc.lower()
    assert "Belum produksi" not in desc
    assert "Join Domang in Sunny Meadow!" in desc


# ---------------------------------------------------------------- prompt naskah + QC
def _capture_model(monkeypatch):
    seen = {}

    def fake(account_id, system, user_text, timeout=90):
        seen.setdefault("systems", []).append(system)
        return ("Judul: The Red Balloon\nNaskah.", None)

    monkeypatch.setattr(svc, "_call_chat_model", fake)
    return seen


def test_script_prompt_requires_judul_line_english_for_kids(client, owner, monkeypatch):
    seen = _capture_model(monkeypatch)
    p = make_project(client, owner, name="Prompt Kids", niche="global kids")
    r = client.post(f"/api/projects/{p['id']}/tasks",
                    json={"title": "Naskah Shorts S1E1", "kind": "script"}, headers=owner)
    assert r.status_code == 200, r.text
    client.post(f"/api/projects/{p['id']}/leader/tick", headers=owner)
    assert seen["systems"], "model tidak dipanggil"
    assert any("Judul: <judul video>" in s for s in seen["systems"])
    assert any("berbahasa Inggris" in s for s in seen["systems"])


def test_script_prompt_no_english_requirement_for_non_kids(client, owner, monkeypatch):
    seen = _capture_model(monkeypatch)
    p = make_project(client, owner, name="Prompt Umum", niche="affiliate dapur")
    r = client.post(f"/api/projects/{p['id']}/tasks",
                    json={"title": "Naskah video", "kind": "script"}, headers=owner)
    assert r.status_code == 200, r.text
    client.post(f"/api/projects/{p['id']}/leader/tick", headers=owner)
    assert seen["systems"]
    assert any("Judul: <judul video>" in s for s in seen["systems"])
    assert not any("berbahasa Inggris" in s for s in seen["systems"])


def test_qc_firmer_prompt_bans_header_and_keeps_judul(client, owner):
    p = make_project(client, owner, name="QC Prompt")
    r = client.post("/api/bibles", json={"name": "B-QC", "description": "x"},
                    headers=owner)
    bible_id = r.json()["id"]
    client.post(f"/api/bibles/{bible_id}/assign", json={"project_id": p["id"]}, headers=owner)
    client.post(f"/api/bibles/{bible_id}/rules",
                json={"text": "Wajib menyebut gading",
                      "must_contain": ["two small white tusks"]}, headers=owner)
    result = svc.qc_check(p["id"], "Draf tanpa gading.", revision=0)
    assert not result["passed"]
    firmer = result["auto_fix"]["firmer_prompt"]
    assert "ONLY the corrected draft" in firmer
    assert "Berikut revisi" in firmer
    assert "KEEP that line" in firmer


def test_qc_executor_system_prompt_bans_header_and_keeps_judul(client, owner, monkeypatch):
    seen = _capture_model(monkeypatch)
    p = make_project(client, owner, name="QC Exec Prompt", niche="global kids")
    r = client.post("/api/bibles", json={"name": "B-QC2", "description": "x"},
                    headers=owner)
    bible_id = r.json()["id"]
    client.post(f"/api/bibles/{bible_id}/assign", json={"project_id": p["id"]}, headers=owner)
    client.post(f"/api/bibles/{bible_id}/rules",
                json={"text": "Wajib menyebut gading",
                      "must_contain": ["two small white tusks"]}, headers=owner)
    _seed_drafts(p["id"], ["Judul: The Red Balloon\nDraf tanpa gading."])
    r = client.post(f"/api/projects/{p['id']}/tasks",
                    json={"title": "QC Shorts S1E1", "kind": "qc"}, headers=owner)
    assert r.status_code == 200, r.text
    client.post(f"/api/projects/{p['id']}/leader/tick", headers=owner)
    # Sistem auto-fix (panggilan model kedua) harus memuat larangan header.
    assert any("PERTAHANKAN baris 'Judul:'" in s for s in seen["systems"])
    assert any("TANPA header" in s for s in seen["systems"])


# ---------------------------------------------------------------- publish + gate (mock upload)
def _yt_oauth(client, headers, name="YT Chan"):
    aid = client.get("/api/auth/me", headers=headers).json()["id"]
    exp = (datetime.now(timezone.utc) + timedelta(seconds=3600)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO connections (account_id, platform, account_name, auth_method, "
            "status, access_token, refresh_token, expires_at, created_at) "
            "VALUES (?, 'youtube', ?, 'oauth', 'connected', 'tok-1', 'rt-1', ?, ?)",
            (aid, name, exp, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        return cur.lastrowid


def _ready_video(client, headers, pid, tmp_path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"FAKE-MP4")
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'video_file', ?)",
            (pid, json.dumps({"task_id": 1, "job_id": 1, "path": str(path),
                              "title": "Video Shorts test"}),
             datetime.now(timezone.utc).isoformat()))


def _publish_task(client, headers, pid):
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Publish Short 2026-12-04 ke YouTube", "kind": "publish"},
                    headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _tasks(client, headers, pid):
    return client.get(f"/api/projects/{pid}/tasks", headers=headers).json()["tasks"]


def _inbox(aid):
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM inbox_messages WHERE account_id = ? ORDER BY id", (aid,)).fetchall()]


def test_publish_gate_blocks_upload_and_task_fails_honestly(
        client, owner, monkeypatch, tmp_path):
    """Judul berisi 'Berikut revisi QC' -> youtube_upload_video TIDAK
    dipanggil, task publish 'failed', tidak ada publish_result/posts."""
    calls = []
    monkeypatch.setattr(svc, "youtube_upload_video",
                        lambda *a, **k: calls.append(1) or {"video_id": "x", "url": "u"})
    monkeypatch.setattr(res, "_google_refresh_tokens", lambda row: {**row, "access_token": "acc-1"})
    u = second_user(client, owner, email="gate-block@test.id")
    _yt_oauth(client, u)
    p = make_project(client, u, name="Gate Block", niche="global kids")
    pid = p["id"]
    _seed_drafts(pid, [
        "Berikut revisi QC (Revision 1) — riset yang diperbaiki saja, belum produksi, belum render, belum upload.",
    ])
    _ready_video(client, u, pid, tmp_path)
    pub_id = _publish_task(client, u, pid)
    client.post(f"/api/projects/{pid}/leader/tick", headers=u)
    assert calls == [], "upload TIDAK BOLEH dipanggil saat gate gagal"
    task = [t for t in _tasks(client, u, pid) if t["id"] == pub_id][0]
    assert task["status"] == "failed"
    with connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM project_memory WHERE project_id = ? AND kind = 'publish_result'",
            (pid,)).fetchone()[0] == 0
        logs = [r["message"] for r in conn.execute(
            "SELECT message FROM project_log WHERE project_id = ?", (pid,)).fetchall()]
    assert any("Gate publish" in m and "DIBATALKAN" in m for m in logs)
    aid = client.get("/api/auth/me", headers=u).json()["id"]
    assert any("gate" in m["body"].lower() and "tidak layak publik" in m["body"]
               for m in _inbox(aid))


def test_publish_gate_passes_clean_title_and_uploads(
        client, owner, monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(svc, "youtube_upload_video",
                        lambda row, path, title, desc, **k: calls.append((title, desc)) or
                        {"video_id": "vid123",
                         "url": "https://www.youtube.com/shorts/vid123"})
    monkeypatch.setattr(res, "_google_refresh_tokens", lambda row: {**row, "access_token": "acc-1"})
    u = second_user(client, owner, email="gate-pass@test.id")
    _yt_oauth(client, u)
    p = make_project(client, u, name="Gate Pass", niche="global kids")
    pid = p["id"]
    _seed_drafts(pid, [
        "Judul: The Red Balloon | Learn RED with Domang | Domang's World\n"
        "Join Domang, Seroja, and Harmoni in Sunny Meadow! Today we learn one color: RED.",
    ])
    _ready_video(client, u, pid, tmp_path)
    pub_id = _publish_task(client, u, pid)
    client.post(f"/api/projects/{pid}/leader/tick", headers=u)
    assert len(calls) == 1
    assert calls[0][0] == svc.GOOD_TITLE_EXAMPLE
    task = [t for t in _tasks(client, u, pid) if t["id"] == pub_id][0]
    assert task["status"] == "done"
    assert task.get("result_url") == "https://www.youtube.com/shorts/vid123"


# ---------------------------------------------------------------- tools check + PUT skill
def test_tool_check_endpoint_reports_binaries_honestly(client, owner, monkeypatch):
    """Mock subprocess.run: ffmpeg ada, node ada, blender tidak ada,
    Whisper import OK; remote tool selalu available=False."""
    import app.routers.resources as res_mod

    real_run = subprocess.run

    class _P:
        def __init__(self, rc, out, err=""):
            self.returncode = rc
            self.stdout = out
            self.stderr = err

    def fake_run(cmd, **kw):
        if cmd[0] == "ffmpeg":
            return _P(0, "ffmpeg version 6.1.1 Copyright (c) 2000-2023\n")
        if cmd[0] == "node":
            return _P(0, "v20.19.0\n")
        if cmd[0] == "blender":
            raise FileNotFoundError("blender")
        if cmd[0].endswith("python"):
            return _P(0, "1.2.1\n")
        return real_run(cmd, **kw)

    monkeypatch.setattr(subprocess, "run", fake_run)
    # Remotion check kini menjalankan render still nyata (karaoke.py) —
    # mock di level itu supaya tes ini tetap ringan.
    import app.karaoke as k_mod
    monkeypatch.setattr(
        k_mod, "check_remotion_render",
        lambda timeout=300: (True, "render still KaraokeShort 1 frame berhasil dalam 12 dtk"))
    # Seed tools langsung (akun owner) — id urutan tidak diasumsikan.
    with connect() as conn:
        ids = {}
        for name in ("Blender", "ffmpeg", "Remotion", "muse-video", "Whisper", "Muse-Canvas"):
            cur = conn.execute(
                "INSERT INTO tools (account_id, name, kind, status, detail, created_at) "
                "VALUES (?, ?, 'video', 'available', '', ?)",
                (1, name, datetime.now(timezone.utc).isoformat()))
            ids[name] = cur.lastrowid
    for name, want_avail in (("ffmpeg", True), ("Remotion", True),
                             ("Blender", False), ("Whisper", True),
                             ("muse-video", False), ("Muse-Canvas", False)):
        r = client.get(f"/api/tools/{ids[name]}/check", headers=owner)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["tool_id"] == ids[name] and d["name"] == name
        assert d["available"] is want_avail, (name, d)
    r = client.get("/api/tools/999999/check", headers=owner)
    assert r.status_code == 404
    # Akun lain -> 404 (bukan kebocoran).
    u = second_user(client, owner, email="tool-other@test.id")
    r = client.get(f"/api/tools/{ids['ffmpeg']}/check", headers=u)
    assert r.status_code == 404


def test_update_skill_keeps_id_and_rejects_other_account(client, owner):
    r = client.post("/api/skills", json={"name": "S Tes", "description": "d",
                                         "steps": ["a"]}, headers=owner)
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    r = client.put(f"/api/skills/{sid}", json={
        "name": "S Tes", "description": "d2", "steps": ["a", "b baru"]}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == sid
    skills = client.get("/api/skills", headers=owner).json()["skills"]
    row = [s for s in skills if s["id"] == sid][0]
    assert row["steps"] == ["a", "b baru"] and row["description"] == "d2"
    u = second_user(client, owner, email="skill-other@test.id")
    r = client.put(f"/api/skills/{sid}", json={
        "name": "X", "description": "", "steps": []}, headers=u)
    assert r.status_code == 404
    r = client.put("/api/skills/999999", json={
        "name": "X", "description": "", "steps": []}, headers=owner)
    assert r.status_code == 404


def test_default_leader_rules_include_publish_gate(client, owner):
    d = client.get("/api/owner/leader-rules", headers=owner).json()
    rules = d["default"]
    assert len(rules) == 8
    assert "layak publik dan aman untuk channel anak" in rules[7]
    assert "WAJIB memeriksa judul + deskripsi" in rules[7]
