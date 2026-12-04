"""Jalur Shorts YouTube otomatis penuh (4 Des 2026): bootstrap project
YouTube (auto-taut koneksi + jadwal Shorts), task video leader (media
job -> file), task publish leader (upload YouTube -> posted jujur).
API YouTube + model video di-MOCK — tanpa jaringan nyata."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import app.routers.resources as res
import app.services as svc
from app.db import connect
from conftest import make_project, second_user


class _FakeResp:
    def __init__(self, status_code, payload=None, content=b"", headers=None):
        self.status_code = status_code
        self._payload = payload or {}
        self.content = content
        self.headers = headers or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


class _FakeHttp:
    """httpx palsu dengan rute per URL (post/get/put dipasang per tes)."""
    post_fn = None
    get_fn = None
    put_fn = None

    @staticmethod
    def post(url, **kw):
        return _FakeHttp.post_fn(url, **kw)

    @staticmethod
    def get(url, **kw):
        return _FakeHttp.get_fn(url, **kw)

    @staticmethod
    def put(url, **kw):
        return _FakeHttp.put_fn(url, **kw)


def _provider_with_model(client, headers, modality, model):
    r = client.post("/api/providers", json={
        "type": "openai", "name": "muse2api", "base_url": "https://muse2api.test/v1",
        "api_key": "key-123", "models": model, "models_modality": modality},
        headers=headers)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    models = client.get(f"/api/providers/{pid}/models", headers=headers).json()["models"]
    mid = [m for m in models if m["model"] == model][0]["id"]
    col = {"chat": "chat_model_id", "image": "image_model_id",
           "video": "video_model_id"}[modality]
    r = client.post("/api/providers/router/settings", json={col: mid}, headers=headers)
    assert r.status_code == 200, r.text
    return pid, mid


def _mock_model(monkeypatch, text="Draf hasil kerja agen."):
    monkeypatch.setattr(
        svc, "_call_chat_model",
        lambda account_id, system, user_text, timeout=90: (text, None))


def _account_id(client, headers):
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _yt_oauth(client, headers, name="YT Chan", expires_in=3600):
    """Koneksi YouTube OAuth 'connected' (baris DB langsung — bypass
    verify; expires_at jauh di masa depan supaya tick tidak mencoba
    refresh sungguhan)."""
    aid = _account_id(client, headers)
    exp = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO connections (account_id, platform, account_name, auth_method, "
            "status, access_token, refresh_token, expires_at, created_at) "
            "VALUES (?, 'youtube', ?, 'oauth', 'connected', 'tok-1', 'rt-1', ?, ?)",
            (aid, name, exp, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        return cur.lastrowid


def _tasks(client, headers, pid):
    r = client.get(f"/api/projects/{pid}/tasks", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["tasks"]


def _schedules(client, headers, pid):
    r = client.get(f"/api/projects/{pid}/schedules", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["schedules"]


def _project_connections(client, headers, pid):
    r = client.get(f"/api/projects/{pid}/connections", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["connections"]


def _tick(client, headers, pid):
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _log_lines(pid):
    with connect() as conn:
        return [r["message"] for r in conn.execute(
            "SELECT message FROM project_log WHERE project_id = ? ORDER BY id",
            (pid,)).fetchall()]


def _memory(pid, kind):
    with connect() as conn:
        return [r["content"] for r in conn.execute(
            "SELECT content FROM project_memory WHERE project_id = ? AND kind = ? "
            "ORDER BY id", (pid, kind)).fetchall()]


def _inbox(aid):
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM inbox_messages WHERE account_id = ? ORDER BY id",
            (aid,)).fetchall()]


def _posts_today(pid):
    today = datetime.now(timezone.utc).date().isoformat()
    with connect() as conn:
        row = conn.execute(
            "SELECT posts FROM content_stats WHERE project_id = ? AND date = ?",
            (pid, today)).fetchone()
    return row["posts"] if row else 0


def _template_id(client, headers, name):
    r = client.get("/api/templates", headers=headers)
    assert r.status_code == 200, r.text
    for t in r.json()["templates"]:
        if t["name"] == name:
            return t["id"]
    raise AssertionError(f"template '{name}' tidak ditemukan")


def _due_time_5_min_ago():
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo("Asia/Jakarta")) - timedelta(minutes=5)
    return now.strftime("%H:%M")


def _fake_video_poller(monkeypatch):
    """Mock httpx untuk poller media: POST /videos -> t1, GET /videos/t1
    -> completed + URL CDN, GET CDN -> byte mp4 palsu."""
    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        assert url.endswith("/videos"), url
        return _FakeResp(200, {"task_id": "t1"})

    def fake_get(url, headers=None, timeout=None, **kw):
        if "/videos/t1" in url:
            return _FakeResp(200, {"status": "completed",
                                   "url": "https://cdn.test/v.mp4"})
        if url == "https://cdn.test/v.mp4":
            return _FakeResp(200, content=b"FAKE-MP4")
        raise AssertionError(f"GET tak terduga: {url}")

    _FakeHttp.post_fn = fake_post
    _FakeHttp.get_fn = fake_get
    monkeypatch.setattr(svc, "httpx", _FakeHttp)


# ---------------------------------------------------------------- (a) bootstrap
def test_bootstrap_autolinks_single_youtube_connection(client, owner, monkeypatch):
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="bs-one@test.id")
    conn_id = _yt_oauth(client, u, name="Domang's World")
    p = make_project(client, u, name="Shorts Satu", niche="global kids")
    linked = [c for c in _project_connections(client, u, p["id"]) if c.get("linked")]
    assert [c["id"] for c in linked] == [conn_id]
    assert any("tertaut otomatis" in m for m in _log_lines(p["id"]))


def test_bootstrap_no_link_when_zero_youtube_connections(client, owner, monkeypatch):
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="bs-zero@test.id")
    p = make_project(client, u, name="Shorts Nol", niche="global kids")
    linked = [c for c in _project_connections(client, u, p["id"]) if c.get("linked")]
    assert linked == []
    assert any("Tidak ada koneksi YouTube" in m for m in _log_lines(p["id"]))


def test_bootstrap_no_link_when_many_youtube_connections(client, owner, monkeypatch):
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="bs-many@test.id")
    _yt_oauth(client, u, name="Chan A")
    _yt_oauth(client, u, name="Chan B")
    p = make_project(client, u, name="Shorts Banyak", niche="global kids")
    linked = [c for c in _project_connections(client, u, p["id"]) if c.get("linked")]
    assert linked == []
    assert any("Ada 2 koneksi YouTube" in m for m in _log_lines(p["id"]))


def test_bootstrap_creates_shorts_schedule_for_youtube_template(client, owner, monkeypatch):
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="bs-tpl@test.id")
    tid = _template_id(client, u, "Youtube — General")
    r = client.post(f"/api/templates/{tid}/create-project",
                    json={"name": "YT General Baru"}, headers=u)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    shorts = [s for s in _schedules(client, u, pid) if "short" in s["name"].lower()]
    assert len(shorts) == 1
    assert shorts[0]["time"] == "06:00"
    assert shorts[0]["days"] == "Mon,Tue,Wed,Thu,Fri"
    assert shorts[0]["timezone"] == "Asia/Jakarta"


def test_bootstrap_no_duplicate_shorts_schedule_when_template_has_one(client, owner, monkeypatch):
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="bs-tpl2@test.id")
    tid = _template_id(client, u, "Youtube — Global Kids")
    r = client.post(f"/api/templates/{tid}/create-project",
                    json={"name": "YT Kids Baru"}, headers=u)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    shorts = [s for s in _schedules(client, u, pid) if "short" in s["name"].lower()]
    # Template Global Kids sudah menyalin "Daily Short" 18:00 — jangan duplikat.
    assert len(shorts) == 1
    assert shorts[0]["time"] == "18:00"


def test_bootstrap_no_shorts_schedule_for_non_youtube_template(client, owner, monkeypatch):
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="bs-tpl3@test.id")
    tid = _template_id(client, u, "Affiliate — TikTok")
    r = client.post(f"/api/templates/{tid}/create-project",
                    json={"name": "Affil Baru"}, headers=u)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    shorts = [s for s in _schedules(client, u, pid) if "short" in s["name"].lower()]
    assert shorts == []


# ---------------------------------------------------------------- (b) task video
def test_video_task_creates_media_job_then_next_tick_picks_up_file(
        client, owner, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    _mock_model(monkeypatch)
    _fake_video_poller(monkeypatch)
    u = second_user(client, owner, email="vid-pipe@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="Video Pipe", niche="global kids")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Buat video Short test", "kind": "video"}, headers=u)
    assert r.status_code == 200, r.text
    task_id = r.json()["id"]

    # Tick 1: video task -> media job dibuat (task tetap pending).
    _tick(client, u, pid)
    with connect() as conn:
        jobs = [dict(x) for x in conn.execute(
            "SELECT * FROM media_jobs WHERE task_id = ?", (task_id,)).fetchall()]
    assert len(jobs) == 1
    assert jobs[0]["status"] == "pending"
    assert jobs[0]["project_id"] == pid
    task = [t for t in _tasks(client, u, pid) if t["id"] == task_id][0]
    assert task["status"] == "pending"
    assert task.get("result_url") == f"video_job:{jobs[0]['id']}"

    # Poller menyelesaikan job (mock): submit -> running -> done + file.
    # Hitungan poller global bisa tercemar job pending dari tes lain,
    # jadi yang di-assert adalah status job task ini sendiri.
    svc.poll_media_jobs()
    svc.poll_media_jobs()
    with connect() as conn:
        job = conn.execute(
            "SELECT status FROM media_jobs WHERE task_id = ? ORDER BY id DESC LIMIT 1",
            (task_id,)).fetchone()
    assert job and job["status"] == "done"

    # Tick 2: video task selesai -> video_file + task publish dibuat.
    _tick(client, u, pid)
    task = [t for t in _tasks(client, u, pid) if t["id"] == task_id][0]
    assert task["status"] == "done"
    ready = _memory(pid, "video_file")
    assert len(ready) == 1
    import os
    path = json.loads(ready[0])["path"]
    assert os.path.isfile(path)
    pubs = [t for t in _tasks(client, u, pid)
            if t["kind"] == "publish" and t["title"].startswith("Publish Short ")]
    assert len(pubs) == 1


def test_video_task_without_model_is_honest_and_creates_no_job(client, owner, monkeypatch):
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="vid-nomodel@test.id")
    p = make_project(client, u, name="Video NoModel", niche="global kids")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Buat video Short test", "kind": "video"}, headers=u)
    task_id = r.json()["id"]
    _tick(client, u, pid)
    with connect() as conn:
        jobs = conn.execute(
            "SELECT COUNT(*) FROM media_jobs WHERE task_id = ?", (task_id,)).fetchone()[0]
    assert jobs == 0
    task = [t for t in _tasks(client, u, pid) if t["id"] == task_id][0]
    assert task["status"] == "pending"
    assert _memory(pid, "video_file") == []


def test_video_job_failed_retries_with_new_job(client, owner, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="vid-retry@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="Video Retry", niche="global kids")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Buat video Short test", "kind": "video"}, headers=u)
    task_id = r.json()["id"]
    _tick(client, u, pid)
    with connect() as conn:
        job = conn.execute(
            "SELECT id FROM media_jobs WHERE task_id = ?", (task_id,)).fetchone()
    assert job is not None
    # Tandai job gagal (seolah provider gagal) — tick berikut harus membuat job baru.
    with connect() as conn:
        conn.execute("UPDATE media_jobs SET status = 'failed', error = 'boom' WHERE id = ?",
                     (job["id"],))
    _tick(client, u, pid)
    with connect() as conn:
        jobs = [dict(x) for x in conn.execute(
            "SELECT * FROM media_jobs WHERE task_id = ? ORDER BY id", (task_id,)).fetchall()]
    assert len(jobs) == 2
    assert jobs[0]["status"] == "failed"
    assert jobs[1]["status"] == "pending"
    task = [t for t in _tasks(client, u, pid) if t["id"] == task_id][0]
    assert task["status"] == "pending"


# ---------------------------------------------------------------- (c) publish
def _run_video_flow_to_ready(client, u, pid, monkeypatch):
    """Jalankan rantai video sampai video_file siap; kembalikan publish task."""
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Buat video Short test", "kind": "video"}, headers=u)
    task_id = r.json()["id"]
    _tick(client, u, pid)
    svc.poll_media_jobs()
    svc.poll_media_jobs()
    with connect() as conn:
        job = conn.execute(
            "SELECT status FROM media_jobs WHERE task_id = ? ORDER BY id DESC LIMIT 1",
            (task_id,)).fetchone()
    assert job and job["status"] == "done"
    _tick(client, u, pid)
    pubs = [t for t in _tasks(client, u, pid)
            if t["kind"] == "publish" and t["title"].startswith("Publish Short ")]
    assert len(pubs) == 1
    return pubs[0]


def _mock_youtube_upload(monkeypatch):
    """Mock httpx untuk upload YouTube: POST initiate -> Location,
    PUT chunk -> {"id": "vid123"}. Poller video tetap di-mock di sini
    (dipakai sebelum publish, tapi _FakeHttp dipasang sekali)."""
    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        if "googleapis.com/upload/youtube" in url:
            return _FakeResp(200, {}, headers={"Location": "https://up.test/sess1"})
        assert url.endswith("/videos"), url
        return _FakeResp(200, {"task_id": "t1"})

    def fake_get(url, headers=None, timeout=None, **kw):
        if "/videos/t1" in url:
            return _FakeResp(200, {"status": "completed",
                                   "url": "https://cdn.test/v.mp4"})
        if url == "https://cdn.test/v.mp4":
            return _FakeResp(200, content=b"FAKE-MP4")
        raise AssertionError(f"GET tak terduga: {url}")

    def fake_put(url, headers=None, content=None, timeout=None, **kw):
        assert url == "https://up.test/sess1", url
        assert headers.get("Content-Range", "").startswith("bytes 0-"), headers
        return _FakeResp(200, {"id": "vid123"})

    _FakeHttp.post_fn = fake_post
    _FakeHttp.get_fn = fake_get
    _FakeHttp.put_fn = fake_put
    monkeypatch.setattr(svc, "httpx", _FakeHttp)
    # Refresh token di-mock: kembalikan access token tanpa jaringan.
    monkeypatch.setattr(res, "_google_refresh_tokens",
                        lambda row: {**row, "access_token": "acc-1"})


def test_publish_success_posts_true_and_stores_video_id(
        client, owner, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    _mock_model(monkeypatch, "Judul: The Red Balloon | Learn RED with Domang | Domang's World\nJoin Domang, Seroja, and Harmoni in Sunny Meadow! Today we learn one color: RED.")
    _mock_youtube_upload(monkeypatch)
    u = second_user(client, owner, email="pub-ok@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    _yt_oauth(client, u, name="Domang's World")
    p = make_project(client, u, name="Publish OK", niche="global kids")
    pid = p["id"]
    # Koneksi YouTube dibuat SEBELUM project — bootstrap sudah menautkannya
    # otomatis (diuji terpisah di test_bootstrap_*).
    linked = [c for c in _project_connections(client, u, pid)
              if c.get("linked") and c["platform"] == "youtube"]
    assert len(linked) == 1

    pub = _run_video_flow_to_ready(client, u, pid, monkeypatch)
    # Tick publish: upload (mock) -> posted True + video id tersimpan.
    _tick(client, u, pid)
    task = [t for t in _tasks(client, u, pid) if t["id"] == pub["id"]][0]
    assert task["status"] == "done"
    assert task.get("result_url") == "https://www.youtube.com/shorts/vid123"
    results = _memory(pid, "publish_result")
    assert len(results) == 1
    data = json.loads(results[0])
    assert data["video_id"] == "vid123"
    assert data["posted"] is True
    assert data["url"] == "https://www.youtube.com/shorts/vid123"
    assert data["privacy"] == "unlisted"
    assert data["made_for_kids"] is True  # niche "global kids"
    assert _posts_today(pid) == 1
    aid = _account_id(client, u)
    assert any("vid123" in m["body"] or "vid123" in (m.get("link_url") or "")
               for m in _inbox(aid))
    assert any("vid123" in m for m in _log_lines(pid))


def test_publish_without_connection_stays_pending_and_never_claims_posted(
        client, owner, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    _mock_model(monkeypatch)
    _fake_video_poller(monkeypatch)
    u = second_user(client, owner, email="pub-noconn@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="Publish NoConn", niche="global kids")
    pid = p["id"]
    pub = _run_video_flow_to_ready(client, u, pid, monkeypatch)
    _tick(client, u, pid)
    task = [t for t in _tasks(client, u, pid) if t["id"] == pub["id"]][0]
    assert task["status"] == "pending"
    assert _memory(pid, "publish_result") == []
    assert _posts_today(pid) == 0
    assert not any("ter-posting" in m for m in _log_lines(pid))


def test_publish_refresh_failure_fails_honestly(client, owner, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    _mock_model(monkeypatch)
    _fake_video_poller(monkeypatch)
    u = second_user(client, owner, email="pub-badtoken@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    _yt_oauth(client, u, name="Domang's World")
    p = make_project(client, u, name="Publish BadToken", niche="global kids")
    pid = p["id"]
    pub = _run_video_flow_to_ready(client, u, pid, monkeypatch)
    # Refresh token DITOLAK Google (seperti koneksi id 5 live) — mock
    # _google_refresh_tokens melempar HTTPException 400.
    from fastapi import HTTPException

    def _boom(row):
        raise HTTPException(status_code=400, detail="Refresh token gagal: 400 Bad Request")

    monkeypatch.setattr(res, "_google_refresh_tokens", _boom)
    _tick(client, u, pid)
    task = [t for t in _tasks(client, u, pid) if t["id"] == pub["id"]][0]
    assert task["status"] == "failed"
    assert _memory(pid, "publish_result") == []
    assert _posts_today(pid) == 0


# ---------------------------------------------------------------- jadwal due -> rantai
def test_due_shorts_schedule_creates_full_chain_once(client, owner, monkeypatch):
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="sched-shorts@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="Sched Shorts", niche="global kids")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True}, headers=u)
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Shorts Pagi", "time": _due_time_5_min_ago(), "timezone": "Asia/Jakarta",
        "task": "Buat dan publish Short ke YouTube", "days": ""}, headers=u)
    assert r.status_code == 200, r.text
    _tick(client, u, pid)
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Asia/Jakarta")).date().isoformat()
    chain = [t for t in _tasks(client, u, pid)
             if today in (t["title"] or "") and "Shorts" in (t["title"] or "")]
    assert [t["kind"] for t in chain] == ["research", "script", "qc", "voice", "video"]
    assert [t.get("agent_name") for t in chain] == [
        "Researcher", "Script Writer", "QC Agent", "Voice Agent", "Video Creator"]
    assert [t["title"] for t in chain] == [
        f"Riset Shorts {today} — Shorts Pagi",
        f"Naskah Shorts {today} — Shorts Pagi",
        f"QC Shorts {today} — Shorts Pagi",
        f"VO Shorts {today} — Shorts Pagi",
        f"Video Shorts {today} — Shorts Pagi",
    ]
    # Tick kedua: jadwal sudah jalan hari ini — rantai tidak duplikat.
    _tick(client, u, pid)
    chain = [t for t in _tasks(client, u, pid)
             if today in (t["title"] or "") and "Shorts" in (t["title"] or "")]
    assert len(chain) == 5


# ---------------------------------------------------------------- QC Shorts 1x (perintah owner 4 Des 2026)
def _bible_with_tusks_rule(client, headers, pid):
    """Bible + satu rule must_contain yang draf mock TIDAK penuhi."""
    r = client.post("/api/bibles", json={"name": "B-QC", "description": "x",
                                         "rules": ["Domang bergading"]},
                    headers=headers)
    assert r.status_code == 200, r.text
    bible_id = r.json()["id"]
    r = client.post(f"/api/bibles/{bible_id}/assign", json={"project_id": pid},
                    headers=headers)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/bibles/{bible_id}/rules",
                    json={"text": "Domang harus bergading dua",
                          "must_contain": ["two small white tusks"]},
                    headers=headers)
    assert r.status_code == 200, r.text
    return bible_id


def _create_chain_via_api(client, headers, pid, theme):
    """Rantai Shorts persis seperti yang dibuat owner lewat API untuk
    task test ('Shorts S1E1 ...'). Kembalikan id task berurutan."""
    ids = []
    for title, kind in [
            (f"Riset Shorts {theme}", "research"),
            (f"Naskah Shorts {theme}", "script"),
            (f"QC Shorts {theme}", "qc"),
            (f"Video Shorts {theme}", "video")]:
        r = client.post(f"/api/projects/{pid}/tasks",
                        json={"title": title, "kind": kind}, headers=headers)
        assert r.status_code == 200, r.text
        ids.append(r.json()["id"])
    return ids


def test_shorts_qc_fails_once_then_uses_best_draft(client, owner, monkeypatch, tmp_path):
    """QC Shorts: 1x revisi lalu DONE pakai draft terbaik — BUKAN
    needs_owner, dan rantai lanjut ke video."""
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    _mock_model(monkeypatch, "Draf naskah Domang tanpa gading.")
    u = second_user(client, owner, email="qc-shorts@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="QC Shorts", niche="global kids")
    pid = p["id"]
    _bible_with_tusks_rule(client, u, pid)
    ids = _create_chain_via_api(client, u, pid, "S1E1 The Red Balloon")
    _tick(client, u, pid)
    tasks = {t["id"]: t for t in _tasks(client, u, pid)}
    assert tasks[ids[0]]["status"] == "done"  # research
    assert tasks[ids[1]]["status"] == "done"  # script
    qc = tasks[ids[2]]
    assert qc["status"] == "done"  # best-effort, bukan needs_owner
    assert qc["revision"] == 1
    assert "dipakai draft terbaik" in " ".join(_log_lines(pid))
    aid = _account_id(client, u)
    inbox = _inbox(aid)
    assert any(m["level"] == "info" and "1x revisi" in m["body"] for m in inbox)
    # Tidak ada eskalasi QC: pesan urgent yang ada hanyalah ringkasan tick
    # bootstrap (gap koneksi) — bukan soal QC task ini.
    assert not any(m["level"] == "urgent" and "gagal QC" in m["body"] for m in inbox)
    assert not any(m["level"] == "urgent" and "QC Shorts S1E1" in m["body"] for m in inbox)
    # Rantai lanjut: task video membuat media job di tick yang sama.
    assert tasks[ids[3]]["status"] == "pending"
    with connect() as conn:
        jobs = conn.execute(
            "SELECT COUNT(*) FROM media_jobs WHERE task_id = ?", (ids[3],)).fetchone()[0]
    assert jobs == 1


def test_non_shorts_qc_still_three_revisions_then_needs_owner(client, owner, monkeypatch):
    """QC non-Shorts TIDAK berubah: 3x revisi lalu needs_owner + inbox urgent '3x'."""
    _mock_model(monkeypatch, "Draf naskah Domang tanpa gading.")
    u = second_user(client, owner, email="qc-long@test.id")
    p = make_project(client, u, name="QC Long", niche="global kids")
    pid = p["id"]
    _bible_with_tusks_rule(client, u, pid)
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Riset long-form Domang", "kind": "research"}, headers=u)
    assert r.status_code == 200, r.text
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "QC long-form Domang", "kind": "qc"}, headers=u)
    assert r.status_code == 200, r.text
    qc_id = r.json()["id"]
    _tick(client, u, pid)
    task = [t for t in _tasks(client, u, pid) if t["id"] == qc_id][0]
    assert task["status"] == "pending" and task["revision"] == 1
    _tick(client, u, pid)
    task = [t for t in _tasks(client, u, pid) if t["id"] == qc_id][0]
    assert task["status"] == "pending" and task["revision"] == 2
    _tick(client, u, pid)
    task = [t for t in _tasks(client, u, pid) if t["id"] == qc_id][0]
    assert task["status"] == "pending" and task["revision"] == 3
    _tick(client, u, pid)
    task = [t for t in _tasks(client, u, pid) if t["id"] == qc_id][0]
    assert task["status"] == "needs_owner"
    aid = _account_id(client, u)
    assert any(m["level"] == "urgent" and "gagal QC 3x" in m["body"]
               for m in _inbox(aid))


# ---------------------------------------------------------------- rantai via API dieksekusi berurutan
def test_shorts_chain_created_via_api_executes_in_order_in_one_tick(
        client, owner, monkeypatch, tmp_path):
    """Task test Shorts S1E1 (dibuat lewat API) dieksekusi berurutan
    dalam satu tick: research -> script -> QC -> video job; tick
    berikut video selesai -> task publish dibuat."""
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    _mock_model(monkeypatch, "Naskah teaser S1E1 The Red Balloon: Domang dan balon merah.")
    _fake_video_poller(monkeypatch)
    u = second_user(client, owner, email="chain-api@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="Chain API", niche="global kids")
    pid = p["id"]
    ids = _create_chain_via_api(client, u, pid, "S1E1 The Red Balloon")
    tasks = {t["id"]: t for t in _tasks(client, u, pid)}
    assert [tasks[i].get("agent_name") for i in ids] == [
        "Researcher", "Script Writer", "QC Agent", "Video Creator"]
    _tick(client, u, pid)
    tasks = {t["id"]: t for t in _tasks(client, u, pid)}
    assert tasks[ids[0]]["status"] == "done"  # research
    assert tasks[ids[1]]["status"] == "done"  # script
    assert tasks[ids[2]]["status"] == "done"  # QC lolos (tanpa bible)
    assert tasks[ids[3]]["status"] == "pending"  # video: job dibuat
    with connect() as conn:
        jobs = [dict(x) for x in conn.execute(
            "SELECT * FROM media_jobs WHERE task_id = ?", (ids[3],)).fetchall()]
    assert len(jobs) == 1 and jobs[0]["status"] == "pending"
    # Poller menyelesaikan job; tick berikut video selesai + publish dibuat.
    svc.poll_media_jobs()
    svc.poll_media_jobs()
    _tick(client, u, pid)
    tasks = {t["id"]: t for t in _tasks(client, u, pid)}
    assert tasks[ids[3]]["status"] == "done"
    pubs = [t for t in _tasks(client, u, pid)
            if t["kind"] == "publish" and t["title"].startswith("Publish Short ")]
    assert len(pubs) == 1
    assert pubs[0]["status"] == "pending"  # menunggu upload (tanpa koneksi di tes ini)


# ---------------------------------------------------------------- publish Shorts tanpa approval
def test_publish_shorts_creates_no_approval(client, owner, monkeypatch, tmp_path):
    """Publish Shorts otomatis TANPA approval owner (perintah owner
    4 Des 2026): upload langsung, tidak ada baris approvals yang dibuat."""
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    _mock_model(monkeypatch, "Judul: The Red Balloon | Learn RED with Domang | Domang's World\nJoin Domang, Seroja, and Harmoni in Sunny Meadow! Today we learn one color: RED.")
    _mock_youtube_upload(monkeypatch)
    u = second_user(client, owner, email="pub-noappr@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    _yt_oauth(client, u, name="Domang's World")
    p = make_project(client, u, name="Publish NoAppr", niche="global kids")
    pid = p["id"]
    aid = _account_id(client, u)
    with connect() as conn:
        before = conn.execute(
            "SELECT COUNT(*) FROM approvals WHERE account_id = ?", (aid,)).fetchone()[0]
    assert before == 0
    pub = _run_video_flow_to_ready(client, u, pid, monkeypatch)
    _tick(client, u, pid)
    task = [t for t in _tasks(client, u, pid) if t["id"] == pub["id"]][0]
    assert task["status"] == "done"
    assert task.get("result_url") == "https://www.youtube.com/shorts/vid123"
    with connect() as conn:
        after = conn.execute(
            "SELECT COUNT(*) FROM approvals WHERE account_id = ?", (aid,)).fetchone()[0]
    assert after == 0


# ---------------------------------------------------------------- (d) bootstrap -> rantai
def test_bootstrap_shorts_schedule_due_creates_full_chain(client, owner, monkeypatch):
    """Project baru (template Youtube) otomatis mendapat jadwal Shorts;
    saat jadwal itu due, tick membuat rantai lengkap 4 task."""
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="bs-chain@test.id")
    tid = _template_id(client, u, "Youtube — General")
    r = client.post(f"/api/templates/{tid}/create-project",
                    json={"name": "YT Chain Baru"}, headers=u)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    shorts = [s for s in _schedules(client, u, pid) if "short" in s["name"].lower()]
    assert len(shorts) == 1
    assert shorts[0]["time"] == "06:00"
    # Buat jadwal bootstrap jadi due + nyalakan otomatisasi.
    sid = shorts[0]["id"]
    r = client.put(f"/api/projects/{pid}/schedules/{sid}", json={
        "name": shorts[0]["name"], "time": _due_time_5_min_ago(),
        "timezone": "Asia/Jakarta", "task": shorts[0]["task"], "days": ""}, headers=u)
    assert r.status_code == 200, r.text
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True}, headers=u)
    _tick(client, u, pid)
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Asia/Jakarta")).date().isoformat()
    chain = [t for t in _tasks(client, u, pid)
             if today in (t["title"] or "") and "Shorts" in (t["title"] or "")]
    assert [t["kind"] for t in chain] == ["research", "script", "qc", "voice", "video"]
    assert [t["title"] for t in chain] == [
        f"Riset Shorts {today} — Shorts YT Chain Baru",
        f"Naskah Shorts {today} — Shorts YT Chain Baru",
        f"QC Shorts {today} — Shorts YT Chain Baru",
        f"VO Shorts {today} — Shorts YT Chain Baru",
        f"Video Shorts {today} — Shorts YT Chain Baru",
    ]


# ---------------------------------------------------------------- (e) Shorts vertikal 9:16
def _capture_submit(monkeypatch):
    """Mock httpx yang menangkap JSON submit POST /videos (pending -> running)."""
    captured = {}

    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        assert url.endswith("/videos"), url
        captured["json"] = json
        return _FakeResp(200, {"task_id": "t1"})

    _FakeHttp.post_fn = fake_post
    _FakeHttp.get_fn = lambda *a, **k: _FakeResp(200, {"status": "running"})
    monkeypatch.setattr(svc, "httpx", _FakeHttp)
    return captured


def test_project_video_job_submits_9_16_and_prompt_says_vertical(
        client, owner, monkeypatch):
    """Job video project (jalur Shorts) di-submit dengan aspect_ratio 9:16,
    dan prompt video task Shorts menyebut format vertikal 9:16."""
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="vid-916@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="Shorts Vertikal", niche="global kids")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Video Shorts S1E1 The Red Balloon", "kind": "video"},
                    headers=u)
    assert r.status_code == 200, r.text
    task_id = r.json()["id"]
    _tick(client, u, pid)
    # Prompt video yang disimpan di memory wajib menyebut vertikal 9:16.
    prompts = _memory(pid, "video_prompt_ready")
    assert len(prompts) == 1
    assert "vertical 9:16 portrait" in prompts[0]
    # Submit job project ke provider wajib aspect_ratio 9:16.
    with connect() as conn:
        job = dict(conn.execute(
            "SELECT * FROM media_jobs WHERE task_id = ?", (task_id,)).fetchone())
    assert job["project_id"] == pid
    captured = _capture_submit(monkeypatch)
    counts = {"submitted": 0, "completed": 0, "failed": 0, "waiting": 0}
    svc._poll_one_media_job(job, counts)
    assert captured["json"]["aspect_ratio"] == "9:16"
    assert counts["submitted"] == 1


def test_chatroom_video_job_submits_16_9(client, owner, monkeypatch):
    """Job video chatroom ad-hoc (project_id NULL) tetap 16:9."""
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="vid-169@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="Chatroom Landscape", niche="global kids")
    pid = p["id"]
    aid = _account_id(client, u)
    with connect() as conn:
        room_id = svc._project_chatroom_id(conn, pid)
    job, note = svc.create_video_job(aid, room_id, "video kucing lucu")
    assert job is not None, note
    with connect() as conn:
        row = dict(conn.execute(
            "SELECT * FROM media_jobs WHERE id = ?", (job["id"],)).fetchone())
    assert row["project_id"] is None
    captured = _capture_submit(monkeypatch)
    counts = {"submitted": 0, "completed": 0, "failed": 0, "waiting": 0}
    svc._poll_one_media_job(row, counts)
    assert captured["json"]["aspect_ratio"] == "16:9"
    assert counts["submitted"] == 1


def test_non_shorts_video_prompt_has_no_vertical_instruction(
        client, owner, monkeypatch):
    """Task video non-Shorts tidak mendapat instruksi vertikal 9:16."""
    _mock_model(monkeypatch)
    u = second_user(client, owner, email="vid-long@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="Long-form Biasa", niche="global kids")
    pid = p["id"]
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Buat video long-form episode 1", "kind": "video"},
                    headers=u)
    assert r.status_code == 200, r.text
    _tick(client, u, pid)
    prompts = _memory(pid, "video_prompt_ready")
    assert len(prompts) == 1
    assert "9:16" not in prompts[0]
