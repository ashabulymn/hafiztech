"""Otomatisasi LONG-FORM penuh (5 Des 2026, perintah owner 01:50 WIB):
jadwal long-form due -> riset -> naskah multi-scene (JSON) -> QC teks ->
VO per scene (fallback jujur tanpa provider TTS) -> video per scene 16:9
-> rakitan ffmpeg -> publish (gate yang sama, URL watch, unlisted).
API YouTube + model video di-MOCK — tanpa jaringan nyata. ffmpeg ASLI
dipakai untuk tes unit rakitan/QC klip (ffmpeg terpasang di VM tes)."""
import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

import app.karaoke as kara
import app.longform as lf_mod
import app.routers.resources as res
import app.services as svc
import app.vo as vo_mod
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


def _tick(client, headers, pid):
    r = client.post(f"/api/projects/{pid}/leader/tick", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _memory(pid, kind):
    with connect() as conn:
        return [r["content"] for r in conn.execute(
            "SELECT content FROM project_memory WHERE project_id = ? AND kind = ? "
            "ORDER BY id", (pid, kind)).fetchall()]


def _log_lines(pid):
    with connect() as conn:
        return [r["message"] for r in conn.execute(
            "SELECT message FROM project_log WHERE project_id = ? ORDER BY id",
            (pid,)).fetchall()]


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


def _mock_youtube_upload(monkeypatch):
    """Mock httpx untuk upload YouTube: POST initiate -> Location,
    PUT chunk -> {"id": "vid123"}. Poller video tetap di-mock di sini."""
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
    monkeypatch.setattr(res, "_google_refresh_tokens",
                        lambda row: {**row, "access_token": "acc-1"})


LF_DRAFT = (
    "Judul: The Red Balloon | Learn RED with Domang | Domang's World\n"
    "```json\n"
    '{"scenes": ['
    '{"n": 1, "prompt": "Domang the young elephant holds a red balloon in Sunny Meadow, soft 3D animation, front view", "narration": "Look, a red balloon!", "speaker": "Domang", "duration_s": 10}, '
    '{"n": 2, "prompt": "Domang and Seroja walk together in Sunny Meadow, soft 3D animation, front view", "narration": "Let us go and play!", "speaker": "Seroja", "duration_s": 10}'
    ']}\n'
    "```\n"
)


# ---------------------------------------------------------------- unit: scene
def test_parse_scenes_fence_raw_list_and_invalid():
    assert [s["n"] for s in lf_mod.parse_scenes(LF_DRAFT)] == [1, 2]
    scenes = lf_mod.parse_scenes(LF_DRAFT)
    assert scenes[0]["prompt"].startswith("Domang the young elephant")
    assert scenes[0]["narration"] == "Look, a red balloon!"
    assert scenes[0]["speaker"] == "Domang"
    assert scenes[1]["speaker"] == "Seroja"
    # JSON mentah tanpa fence.
    raw = '[{"n": 1, "prompt": "p", "narration": "n"}]'
    parsed = lf_mod.parse_scenes(raw)
    assert len(parsed) == 1 and parsed[0]["speaker"] == "Narrator"
    assert parsed[0]["duration_s"] == 10.0
    # Teks tanpa JSON -> [] (bukan exception).
    assert lf_mod.parse_scenes("Draf naskah biasa tanpa scene.") == []
    assert lf_mod.parse_scenes("") == []
    # Scene tanpa prompt/narasi dilewati; nomor diurutkan ulang.
    mixed = ('```json\n{"scenes": ['
             '{"n": 5, "prompt": "p5", "narration": "n5"}, '
             '{"n": 2, "prompt": "", "narration": "kosong"}, '
             '{"n": 3, "prompt": "p3", "narration": ""}, '
             '{"n": 9, "prompt": "p9", "narration": "n9", "duration_s": 99}]}'
             '\n```')
    parsed = lf_mod.parse_scenes(mixed)
    assert [s["n"] for s in parsed] == [1, 2]
    assert parsed[1]["duration_s"] == 60.0  # dijepit ke maks 60


def test_longform_task_helpers():
    assert lf_mod.is_longform_task({"title": "QC Long-form 2026-12-08 — X"})
    assert not lf_mod.is_longform_task({"title": "QC Shorts 2026-12-08 — X"})
    assert lf_mod.longform_date({"title": "Naskah Long-form 2026-12-08 — X"}) == "2026-12-08"
    assert lf_mod.longform_date({"title": "Riset biasa"}) is None
    assert lf_mod.is_longform_scene_task(
        {"title": "Video Long-form 2026-12-08 Scene 02"})
    assert not lf_mod.is_longform_scene_task(
        {"title": "Video Long-form 2026-12-08"})
    assert lf_mod.scene_number({"title": "Video Long-form 2026-12-08 Scene 02"}) == 2
    assert lf_mod.lf_vo_script_filename("2026-12-08") == "vo-script-longform-2026-12-08.md"
    assert lf_mod.lf_vo_audio_filename("2026-12-08") == "vo-longform-2026-12-08.mp3"
    assert lf_mod.LONGFORM_MAX_SCENES == 12


# Naskah long-form task 19 ASLI (project_memory id 67, 64 karakter):
# model hanya mengembalikan baris Judul — tanpa blok json scene.
BLUE_PUDDLE_PROSE = (
    "Judul: The Blue Puddle | Learn BLUE with Domang | Domang's World\n")


def test_parse_scenes_rejects_blue_puddle_prose():
    """Regresi 5 Des 2026: naskah long-form task 19 hanya berisi baris
    Judul (memory 67) — parse_scenes HARUS menolaknya, begitu pula
    prosa bebas tanpa JSON."""
    assert lf_mod.parse_scenes(BLUE_PUDDLE_PROSE) == []
    prose = (BLUE_PUDDLE_PROSE +
             "\nDomang finds a blue puddle in Sunny Meadow. He splashes happily "
             "with Seroja and Harmoni. They learn the color blue together.\n")
    assert lf_mod.parse_scenes(prose) == []


def _lf_script_task(client, headers, pid,
                    title="Naskah Long-form 2026-12-08 — Long-form Test"):
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": title, "kind": "script"}, headers=headers)
    assert r.status_code == 200, r.text
    with connect() as conn:
        return dict(conn.execute(
            "SELECT * FROM tasks WHERE id = ?", (r.json()["id"],)).fetchone())


def _lf_batch_draft(start, end,
                    title="Judul: The Blue Puddle | Learn BLUE with Domang | Domang's World"):
    """Draft JSON valid untuk satu batch scene start–end (baris Judul
    hanya bila batch pertama)."""
    scenes = ", ".join(
        '{"n": %d, "prompt": "Scene %d prompt, Sunny Meadow, soft 3D animation", '
        '"narration": "Narration scene %d.", "speaker": "Narrator", "duration_s": 10}'
        % (n, n, n) for n in range(start, end + 1))
    head = (title + "\n") if start == 1 else ""
    return head + "```json\n{\"scenes\": [" + scenes + "]}\n```\n"


def _lf_batch_fake(calls, fail_ranges=frozenset()):
    """Fake model per batch: membaca rentang scene dari system prompt
    dan mengembalikan draft JSON valid untuk rentang itu (atau prosa
    bila rentang itu ada di fail_ranges — untuk menguji repair/gagal).
    Tanpa rentang di system prompt (mis. naskah Shorts), kembalikan
    LF_DRAFT seperti biasa."""
    def fake(account_id, system, user_text, timeout=90):
        calls.append(system)
        m = re.search(r"(?:batch )?scene (\d+)–(\d+)", system)
        if not m:
            return (LF_DRAFT, None)
        start, end = int(m.group(1)), int(m.group(2))
        if (start, end) in fail_ranges:
            return (BLUE_PUDDLE_PROSE, None)
        return (_lf_batch_draft(start, end), None)
    return fake


def test_longform_script_prompt_is_json_only(client, owner, monkeypatch):
    """Perbaikan executor 5 Des 2026: prompt naskah long-form tegas
    JSON-only — TANPA 'Jawab dalam Bahasa Indonesia' (bertentangan
    dengan tuntutan JSON) dan berisi contoh bentuk scene. Naskah Shorts
    tetap memakai instruksi Bahasa Indonesia + aturan label VO.
    Perbaikan batch 23:32 WIB: naskah dibuat per batch (5 scene per
    panggilan) — baris 'Judul:' hanya di batch pertama, tiap batch
    menyebut rentangnya dan jumlah scene yang tepat."""
    u = second_user(client, owner, email="lf-prompt@test.id")
    p = make_project(client, u, name="LF Prompt", niche="global kids")
    pid = p["id"]
    aid = _account_id(client, u)
    seen = []
    monkeypatch.setattr(svc, "_call_chat_model", _lf_batch_fake(seen))
    task = _lf_script_task(client, u, pid)
    assert svc.execute_agent_task(task, aid)["executed"] is True
    assert len(seen) == 3
    assert "1–5" in seen[0] and "6–10" in seen[1] and "11–12" in seen[2]
    assert "tepat 5 scene" in seen[0] and "tepat 5 scene" in seen[1]
    assert "tepat 2 scene" in seen[2]
    for system in seen:
        assert "Jawab dalam Bahasa Indonesia" not in system
        assert '"scenes":' in system
        assert "prefix label" not in system  # label VO bukan untuk long-form
    assert "HANYA baris 'Judul:'" in seen[0]
    # Batch 2/3 tidak diminta menulis Judul — malah dilarang eksplisit.
    assert "HANYA baris 'Judul:'" not in seen[1] and "HANYA baris 'Judul:'" not in seen[2]
    assert "tanpa baris 'Judul:'" in seen[1] and "tanpa baris 'Judul:'" in seen[2]
    # Shorts: instruksi Bahasa Indonesia + aturan label VO tetap ada.
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": "Naskah Shorts 2026-12-08 — Shorts Test",
                          "kind": "script"}, headers=u)
    assert r.status_code == 200, r.text
    with connect() as conn:
        shorts_task = dict(conn.execute(
            "SELECT * FROM tasks WHERE id = ?", (r.json()["id"],)).fetchone())
    assert svc.execute_agent_task(shorts_task, aid)["executed"] is True
    assert "Jawab dalam Bahasa Indonesia" in seen[-1]
    assert "prefix label" in seen[-1]
    assert "Visual:" in seen[-1]


def test_batch_ranges():
    """Batch long-form 5 Des 2026: 12 scene dipecah 5 + 5 + 2 (angka 5
    TERBUKTI bisa dari probe model; jangan ubah tanpa bukti baru)."""
    assert lf_mod.LONGFORM_SCENES_PER_CALL == 5
    assert lf_mod.batch_ranges() == [(1, 5), (6, 10), (11, 12)]
    assert lf_mod.batch_ranges(total=12, per_call=5) == [(1, 5), (6, 10), (11, 12)]


def test_longform_script_batches_merge_twelve_scenes(client, owner, monkeypatch):
    """Perbaikan batch 5 Des 2026 (23:32 WIB): 12 scene TIDAK PERNAH
    diminta sekaligus — model dipanggil 3x (5 + 5 + 2 scene), hasilnya
    digabung jadi satu naskah 12 scene dengan penomoran bersambung dan
    SATU agent_result (batch perantara tidak disimpan)."""
    u = second_user(client, owner, email="lf-batch@test.id")
    p = make_project(client, u, name="LF Batch", niche="global kids")
    pid = p["id"]
    aid = _account_id(client, u)
    task = _lf_script_task(client, u, pid)
    calls = []
    monkeypatch.setattr(svc, "_call_chat_model", _lf_batch_fake(calls))
    assert svc.execute_agent_task(task, aid)["executed"] is True
    assert len(calls) == 3
    assert "1–5" in calls[0] and "6–10" in calls[1] and "11–12" in calls[2]
    assert "tepat 5 scene" in calls[0]
    assert "tepat 2 scene" in calls[2]
    mem = _memory(pid, "agent_result")
    assert len(mem) == 1
    scenes = lf_mod.parse_scenes(mem[0])
    assert [s["n"] for s in scenes] == list(range(1, 13))
    assert mem[0].startswith("Judul: The Blue Puddle")
    assert "batch scene" not in mem[0]  # draft gabungan bersih dari instruksi batch
    with connect() as conn:
        row = conn.execute(
            "SELECT status FROM tasks WHERE id = ?", (task["id"],)).fetchone()
    assert row["status"] == "done"


def test_longform_script_batch_failure_names_batch(client, owner, monkeypatch):
    """Perbaikan batch 5 Des 2026: batch 2 gagal total (setelah repair)
    -> task gagal dengan alasan yang menyebut batch itu + revision naik;
    TIDAK ADA agent_result parsial yang tersimpan (QC tidak boleh
    melihat batch 1 saja sebagai naskah lengkap)."""
    u = second_user(client, owner, email="lf-batchfail@test.id")
    p = make_project(client, u, name="LF Batch Fail", niche="global kids")
    pid = p["id"]
    aid = _account_id(client, u)
    task = _lf_script_task(client, u, pid)
    calls = []
    monkeypatch.setattr(svc, "_call_chat_model",
                        _lf_batch_fake(calls, fail_ranges={(6, 10)}))
    res = svc.execute_agent_task(task, aid)
    assert res["executed"] is False
    assert "6–10" in res["reason"]
    assert _memory(pid, "agent_result") == []
    with connect() as conn:
        row = conn.execute(
            "SELECT status, revision FROM tasks WHERE id = ?",
            (task["id"],)).fetchone()
    assert (row["status"], row["revision"]) == ("pending", 1)
    assert any("batch scene 6–10" in m for m in _log_lines(pid))


def test_longform_script_executor_repairs_prose_then_succeeds(
        client, owner, monkeypatch):
    """Perbaikan executor 5 Des 2026: percobaan pertama mengembalikan
    prosa (hanya baris Judul, seperti task 19) -> executor mencoba
    SEKALI lagi dengan perintah korektif; draft perbaikan yang valid
    tersimpan dan task selesai.
    Perbaikan batch 23:32 WIB: repair berlaku PER BATCH — batch 1
    prosa -> repair valid, batch 2 dan 3 valid langsung; hasilnya
    digabung jadi SATU agent_result 12 scene (batch perantara tidak
    disimpan)."""
    u = second_user(client, owner, email="lf-repair@test.id")
    p = make_project(client, u, name="LF Repair", niche="global kids")
    pid = p["id"]
    aid = _account_id(client, u)
    task = _lf_script_task(client, u, pid)
    calls = []

    def fake_model(account_id, system, user_text, timeout=90):
        calls.append(system)
        m = re.search(r"(?:batch )?scene (\d+)–(\d+)", system)
        if m and (int(m.group(1)), int(m.group(2))) == (1, 5) and len(calls) == 1:
            return (BLUE_PUDDLE_PROSE, None)
        if m:
            return (_lf_batch_draft(int(m.group(1)), int(m.group(2))), None)
        return (LF_DRAFT, None)

    monkeypatch.setattr(svc, "_call_chat_model", fake_model)
    assert svc.execute_agent_task(task, aid)["executed"] is True
    assert len(calls) == 4  # batch 1 awal + repair + batch 2 + batch 3
    assert "HANYA baris 'Judul: <judul video>'" in calls[1]
    assert "tanpa penjelasan, tanpa prosa" in calls[1]
    mem = _memory(pid, "agent_result")
    assert len(mem) == 1  # hanya draft gabungan yang disimpan
    assert [s["n"] for s in lf_mod.parse_scenes(mem[-1])] == list(range(1, 13))
    with connect() as conn:
        row = conn.execute(
            "SELECT status FROM tasks WHERE id = ?", (task["id"],)).fetchone()
    assert row["status"] == "done"


def test_longform_script_executor_escalates_after_max_revisions(
        client, owner, monkeypatch):
    """Perbaikan executor 5 Des 2026: naskah yang tetap bukan JSON scene
    sesudah repair loop menaikkan revisi; pada revisi ke-3 task jadi
    needs_owner + inbox urgent ke owner — TIDAK pending selamanya
    (task 19: rev 0 sesudah 15+ percobaan gagal)."""
    u = second_user(client, owner, email="lf-escalate@test.id")
    p = make_project(client, u, name="LF Escalate", niche="global kids")
    pid = p["id"]
    aid = _account_id(client, u)
    task = _lf_script_task(client, u, pid)
    with connect() as conn:
        conn.execute("UPDATE tasks SET revision = 2 WHERE id = ?", (task["id"],))
    task["revision"] = 2
    monkeypatch.setattr(
        svc, "_call_chat_model",
        lambda a, s, u_, timeout=90: (BLUE_PUDDLE_PROSE, None))
    res = svc.execute_agent_task(task, aid)
    assert res["executed"] is False
    with connect() as conn:
        row = conn.execute(
            "SELECT status, revision FROM tasks WHERE id = ?",
            (task["id"],)).fetchone()
    assert (row["status"], row["revision"]) == ("needs_owner", 3)
    assert any("scene JSON" in m["body"] and "3x" in m["body"]
               for m in _inbox(aid))


def test_call_chat_model_rejects_provider_error_string(
        client, owner, monkeypatch):
    """Regresi 5 Des 2026: provider mengembalikan 'Sorry, I ran into a
    problem...' SEBAGAI jawaban — itu bukan draft dan tidak boleh
    tersimpan sebagai agent_result (11 baris error di memory live)."""
    u = second_user(client, owner, email="lf-errstr@test.id")
    _provider_with_model(client, u, "chat", "muse-spark")
    aid = _account_id(client, u)

    class _Resp:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content":
                "Sorry, I ran into a problem while responding. "
                "Please try again."}}]}

    _FakeHttp.post_fn = lambda url, **kw: _Resp()
    monkeypatch.setattr(svc, "httpx", _FakeHttp)
    text, note = svc._call_chat_model(aid, "system", "user")
    assert text is None
    assert "pesan error" in (note or "")


def test_build_lf_vo_script_md_names_longform_file():
    md = lf_mod.build_lf_vo_script_md(
        [{"speaker": "Domang", "text": "Look, a red balloon!"}],
        "2026-12-08", "Domang's World")
    assert "vo-longform-2026-12-08.mp3" in md
    assert "vdc_NOID72" in md
    assert "Look, a red balloon!" in md


# ---------------------------------------------------------------- unit: klip + rakitan (ffmpeg asli)
def _make_clip(tmp_path, name, lavfi):
    """Buat klip mp4 30fps dari sumber lavfi (spesifikasi lengkap, mis.
    'testsrc=duration=2:size=1280x720:rate=30')."""
    out = tmp_path / name
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", lavfi,
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)],
        check=True, timeout=120)
    return out


def _make_tone(tmp_path, name, duration=2, freq=440, volume=0.5):
    out = tmp_path / name
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", f"sine=frequency={freq}:duration={duration}",
         "-af", f"volume={volume}", str(out)],
        check=True, timeout=120)
    return out


def test_check_clip_ok_black_and_frozen(tmp_path):
    good = _make_clip(tmp_path, "good.mp4", "testsrc=duration=2:size=1280x720:rate=30")
    res = lf_mod.check_clip(good)
    assert res["ok"] is True and res["hard_fail"] is False
    assert res["duration"] is not None and res["duration"] >= 1.9
    assert res["black_s"] == 0.0
    # Hitam penuh -> hard fail (dibuang dari rakitan).
    black = _make_clip(tmp_path, "black.mp4", "color=c=black:duration=2:size=1280x720:rate=30")
    res = lf_mod.check_clip(black)
    assert res["ok"] is False and res["hard_fail"] is True
    assert "hitam" in res["reason"]
    # Frame beku (satu warna diam) -> hard fail.
    frozen = _make_clip(tmp_path, "frozen.mp4", "color=c=red:duration=2:size=1280x720:rate=30")
    res = lf_mod.check_clip(frozen)
    assert res["ok"] is False and res["hard_fail"] is True
    assert "beku" in res["reason"]
    # File bukan video -> hard fail.
    fake = tmp_path / "fake.mp4"
    fake.write_bytes(b"FAKE-MP4")
    res = lf_mod.check_clip(fake)
    assert res["ok"] is False and res["hard_fail"] is True


def test_concat_clips_and_mux_vo(tmp_path):
    c1 = _make_clip(tmp_path, "c1.mp4", "testsrc=duration=1:size=1280x720:rate=30")
    c2 = _make_clip(tmp_path, "c2.mp4", "testsrc=duration=1:size=1280x720:rate=30")
    joined = lf_mod.concat_clips([c1, c2], tmp_path / "joined.mp4")
    info = lf_mod.probe_clip(joined)
    assert info["has_video"] and info["width"] == 1920 and info["height"] == 1080
    assert info["duration"] is not None and info["duration"] >= 1.9
    vo = _make_tone(tmp_path, "vo.mp3", duration=2)
    muxed = lf_mod.mux_vo(joined, vo, tmp_path / "muxed.mp4")
    info = lf_mod.probe_clip(muxed)
    assert info["has_audio"] and info["has_video"]


def test_assemble_episode_with_and_without_vo(tmp_path):
    c1 = _make_clip(tmp_path, "s1.mp4", "testsrc=duration=1:size=1280x720:rate=30")
    c2 = _make_clip(tmp_path, "s2.mp4", "testsrc=duration=1:size=1280x720:rate=30")
    vo = _make_tone(tmp_path, "vo.mp3", duration=2)
    res = lf_mod.assemble_episode([c1, c2], vo, tmp_path / "ep.mp4")
    assert os.path.isfile(res["path"])
    assert res["duration"] >= 1.9
    assert any("VO dimux" in n for n in res["notes"])
    # Tanpa VO: episode bisu, tetap jadi (dicatat jujur).
    res2 = lf_mod.assemble_episode([c1, c2], None, tmp_path / "ep2.mp4")
    assert os.path.isfile(res2["path"])
    assert any("tanpa VO" in n for n in res2["notes"])
    # VO sunyi (anullsrc) -> gagal jujur, jangan publish bisu.
    silent = tmp_path / "silent.mp3"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", "anullsrc=r=44100:cl=stereo", "-t", "2", str(silent)],
        check=True, timeout=120)
    with pytest.raises(RuntimeError, match="audibilitas"):
        lf_mod.assemble_episode([c1, c2], silent, tmp_path / "ep3.mp4")
    # Tanpa klip -> gagal.
    with pytest.raises(RuntimeError, match="tidak ada klip"):
        lf_mod.assemble_episode([], None, tmp_path / "ep4.mp4")


# ---------------------------------------------------------------- unit: karaoke long-form
def test_latest_vo_file_scope_separation(client, owner, tmp_path):
    """Scope longform HANYA melihat lf_vo_file / vo-longform-*; scope
    short HANYA melihat vo_file / vo-* (bukan vo-longform-*)."""
    u = second_user(client, owner, email="vo-scope@test.id")
    p = make_project(client, u, name="VO Scope", niche="global kids")
    pid = p["id"]
    assert kara.latest_vo_file(pid, scope="longform") is None
    assert kara.latest_vo_file(pid, scope="short") is None
    lf_path = tmp_path / "vo-longform-2026-12-08.mp3"
    lf_path.write_bytes(b"LF")
    sh_path = tmp_path / "vo-2026-12-08.mp3"
    sh_path.write_bytes(b"SH")
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'lf_vo_file', ?)",
            (pid, json.dumps({"path": str(lf_path), "duration": 5.0}),
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'vo_file', ?)",
            (pid, json.dumps({"path": str(sh_path), "duration": 5.0}),
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    assert kara.latest_vo_file(pid, scope="longform") == str(lf_path)
    assert kara.latest_vo_file(pid, scope="short") == str(sh_path)


def test_run_karaoke_for_longform_skips_without_vo_and_when_too_long(monkeypatch, tmp_path):
    assert kara.run_karaoke_for_longform(999999, str(tmp_path / "ep.mp4"))["applied"] is False
    res = kara.run_karaoke_for_longform(999999, str(tmp_path / "ep.mp4"))
    assert "tidak ada file VO long-form" in res["reason"]
    # Episode lebih panjang dari batas render -> dilewati (tetap publish dgn VO).
    monkeypatch.setattr(kara, "latest_vo_file", lambda pid, scope="short": "/tmp/vo.mp3")
    monkeypatch.setattr(kara, "_probe",
                        lambda p: {"duration": 120.0, "has_audio": True}
                        if "ep" in p else {"duration": 10.0, "has_audio": True})
    res = kara.run_karaoke_for_longform(1, "/tmp/ep.mp4")
    assert res["applied"] is False
    assert "dilewati" in res["reason"] and "batas render" in res["reason"]
    # VO jauh lebih panjang dari episode -> dilewati.
    monkeypatch.setattr(kara, "_probe",
                        lambda p: {"duration": 10.0, "has_audio": True}
                        if "ep" in p else {"duration": 60.0, "has_audio": True})
    res = kara.run_karaoke_for_longform(1, "/tmp/ep.mp4")
    assert res["applied"] is False
    assert "lebih panjang" in res["reason"]


def test_burn_karaoke_scales_overlay_to_video(tmp_path):
    """Overlay 1280x720 di-burn ke video 1920x1080: output tetap 1920x1080."""
    video = _make_clip(tmp_path, "video.mp4", "testsrc=duration=1:size=1920x1080:rate=30")
    overlay = _make_clip(tmp_path, "overlay.mp4", "testsrc=duration=1:size=1280x720:rate=30")
    vo = _make_tone(tmp_path, "vo.mp3", duration=1)
    out = kara.burn_karaoke(str(video), str(overlay), str(vo),
                            tmp_path / "burned.mp4", shortest=True)
    info = lf_mod.probe_clip(out)
    assert info["width"] == 1920 and info["height"] == 1080
    assert info["has_audio"] and info["has_video"]


# ---------------------------------------------------------------- deteksi jadwal
def test_clean_task_title_strips_longform_publish_prefix():
    """Fallback judul long-form tanpa draft yang bisa dipakai harus
    kosong (gate gagal 'judul kosong') — bukan 'Publish Long-form'
    yang lolos gate padahal tidak bermakna."""
    assert svc._clean_task_title(
        {"title": "Publish Long-form 2026-12-08 ke YouTube"}) == ""
    assert svc._clean_task_title(
        {"title": "Publish Short 2026-12-08 ke YouTube"}) == ""


def test_longform_schedule_detection(client, owner):
    u = second_user(client, owner, email="lf-detect@test.id")
    _yt_oauth(client, u, name="Domang's World")
    p = make_project(client, u, name="LF Detect", niche="global kids")
    pid = p["id"]
    aid = _account_id(client, u)
    with connect() as conn:
        project = dict(conn.execute(
            "SELECT * FROM projects WHERE id = ?", (pid,)).fetchone())
        lf_sched = {"name": "Long-form Domang's World",
                    "task": "Buat dan publish video long-form ke YouTube"}
        sh_sched = {"name": "Shorts Pagi",
                    "task": "Buat dan publish Short ke YouTube"}
        assert svc._is_longform_schedule(conn, project, lf_sched, aid) is True
        assert svc._is_longform_schedule(conn, project, sh_sched, aid) is False
        assert svc._is_shorts_schedule(conn, project, sh_sched, aid) is True
        # Jadwal long-form TIDAK PERNAH dikenali sebagai Shorts.
        assert svc._is_shorts_schedule(conn, project, lf_sched, aid) is False
        # Tanpa kata 'youtube' di teks, koneksi YouTube yang terhubung
        # tetap membuat jadwal long-form dikenali.
        lf_no_yt = {"name": "Long-form Domang's World",
                    "task": "Buat episode baru"}
        assert svc._is_longform_schedule(conn, project, lf_no_yt, aid) is True


def test_longform_flag_off_uses_old_path(client, owner, monkeypatch):
    """Flag mati (default): jadwal long-form memakai jalur lama
    (posted=False, tidak ada rantai, tidak ada upload)."""
    monkeypatch.delenv("HAFIZTECH_LONGFORM_ENABLED", raising=False)
    _mock_model(monkeypatch, LF_DRAFT)
    u = second_user(client, owner, email="lf-flagoff@test.id")
    p = make_project(client, u, name="LF Flag Off", niche="global kids")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True}, headers=u)
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Long-form Domang's World", "time": _due_time_5_min_ago(),
        "timezone": "Asia/Jakarta",
        "task": "Buat dan publish video long-form ke YouTube", "days": ""}, headers=u)
    assert r.status_code == 200, r.text
    _tick(client, u, pid)
    tasks = [t for t in _tasks(client, u, pid) if "Long-form" in (t["title"] or "")]
    assert tasks == []
    assert _memory(pid, "lf_scenes") == []


def test_due_longform_schedule_creates_chain_once(client, owner, monkeypatch):
    """Flag aktif: jadwal long-form due -> rantai 4 task awal; tick
    berikut rantai tidak duplikat; TIDAK ADA rantai Shorts."""
    monkeypatch.setenv("HAFIZTECH_LONGFORM_ENABLED", "1")
    _mock_model(monkeypatch, LF_DRAFT)
    u = second_user(client, owner, email="lf-sched@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="LF Sched", niche="global kids")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True}, headers=u)
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Long-form Domang's World", "time": _due_time_5_min_ago(),
        "timezone": "Asia/Jakarta",
        "task": "Buat dan publish video long-form ke YouTube", "days": ""}, headers=u)
    assert r.status_code == 200, r.text
    _tick(client, u, pid)
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Asia/Jakarta")).date().isoformat()
    chain = [t for t in _tasks(client, u, pid)
             if today in (t["title"] or "") and "Long-form" in (t["title"] or "")]
    assert [t["kind"] for t in chain] == [
        "research", "script", "qc", "voice", "video", "video", "assemble"]
    assert [t["title"] for t in chain] == [
        f"Riset Long-form {today} — Long-form Domang's World",
        f"Naskah Long-form {today} — Long-form Domang's World",
        f"QC Long-form {today} — Long-form Domang's World",
        f"VO Long-form {today} — Long-form Domang's World",
        f"Video Long-form {today} Scene 01",
        f"Video Long-form {today} Scene 02",
        f"Rakitan Long-form {today}",
    ]
    # Scene JSON tersimpan; VO long-form fallback (tanpa provider).
    scenes = json.loads(_memory(pid, "lf_scenes")[0])
    assert scenes["date"] == today and len(scenes["scenes"]) == 2
    scripts = _memory(pid, "lf_vo_script")
    assert len(scripts) == 1
    assert json.loads(scripts[0])["lines"][0]["speaker"] == "Domang"
    assert _memory(pid, "lf_vo_file") == []
    assert _memory(pid, "vo_script") == []  # namespace Shorts tidak tersentuh
    # Tick kedua: tidak ada duplikat.
    _tick(client, u, pid)
    chain = [t for t in _tasks(client, u, pid)
             if today in (t["title"] or "") and "Long-form" in (t["title"] or "")]
    assert len(chain) == 7
    shorts = [t for t in _tasks(client, u, pid)
              if today in (t["title"] or "") and "Shorts" in (t["title"] or "")]
    assert shorts == []


# ---------------------------------------------------------------- rantai penuh -> publish
def test_longform_chain_full_run_to_publish(client, owner, monkeypatch, tmp_path):
    """End-to-end (mock video + upload + rakitan): jadwal due -> ... ->
    episode ter-posting dengan URL watch (bukan Shorts), posts=1.
    Sejak perbaikan batch 5 Des 2026 (23:32 WIB) naskah selalu 12 scene
    (3 batch x 5/5/2) — rakitan + poller memakai 12 klip, bukan 2."""
    monkeypatch.setenv("HAFIZTECH_LONGFORM_ENABLED", "1")
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    monkeypatch.setattr(svc, "_call_chat_model", _lf_batch_fake([]))
    _mock_youtube_upload(monkeypatch)
    u = second_user(client, owner, email="lf-full@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    _yt_oauth(client, u, name="Domang's World")
    p = make_project(client, u, name="LF Full", niche="global kids")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True}, headers=u)
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Long-form Domang's World", "time": _due_time_5_min_ago(),
        "timezone": "Asia/Jakarta",
        "task": "Buat dan publish video long-form ke YouTube", "days": ""}, headers=u)
    assert r.status_code == 200, r.text
    # Rakitan + QC klip di-mock (klip poller = byte palsu, bukan mp4 asli);
    # karaoke dilewati (tanpa VO) — publish tetap jalan.
    monkeypatch.setattr(
        lf_mod, "check_clip",
        lambda p: {"ok": True, "hard_fail": False, "reason": "", "warnings": [],
                   "duration": 10.0, "black_s": 0.0, "freeze_s": 0.0})

    def fake_assemble(clip_paths, vo_path, out_path):
        assert len(clip_paths) == 12
        assert vo_path is None  # tanpa provider TTS -> tanpa VO
        from pathlib import Path
        Path(out_path).write_bytes(b"FAKE-EPISODE")
        return {"path": str(out_path), "duration": 20.0,
                "notes": ["tanpa VO — episode bisu (VO belum dibuat/dipasang)"]}

    monkeypatch.setattr(lf_mod, "assemble_episode", fake_assemble)
    monkeypatch.setattr(
        kara, "run_karaoke_for_longform",
        lambda pid_, path: {"applied": False, "path": None,
                            "reason": "tidak ada file VO long-form — episode publish tanpa karaoke"})
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Asia/Jakarta")).date().isoformat()

    # Tick 1: rantai awal jalan (riset/naskah/QC/VO selesai; scene + rakitan dibuat).
    _tick(client, u, pid)
    by_kind = {}
    for t in _tasks(client, u, pid):
        if today in (t["title"] or "") and "Long-form" in (t["title"] or ""):
            by_kind.setdefault(t["kind"], []).append(t)
    assert [t["status"] for t in by_kind["research"]] == ["done"]
    assert [t["status"] for t in by_kind["script"]] == ["done"]
    assert [t["status"] for t in by_kind["qc"]] == ["done"]
    assert [t["status"] for t in by_kind["voice"]] == ["done"]
    assert len(by_kind["video"]) == 12
    assert len(by_kind["assemble"]) == 1

    # Tick 2: task video scene membuat media job 16:9; poller menyelesaikan.
    _tick(client, u, pid)
    with connect() as conn:
        jobs = [dict(x) for x in conn.execute(
            "SELECT * FROM media_jobs WHERE project_id = ?", (pid,)).fetchall()]
    assert len(jobs) == 12
    assert {j["aspect_ratio"] for j in jobs} == {"16:9"}
    svc.poll_media_jobs()
    svc.poll_media_jobs()
    with connect() as conn:
        done = conn.execute(
            "SELECT COUNT(*) FROM media_jobs WHERE project_id = ? AND status = 'done'",
            (pid,)).fetchone()[0]
    assert done == 12

    # Tick 3: scene selesai (QC klip mock) + rakitan jalan -> task publish dibuat.
    _tick(client, u, pid)
    tasks = {t["id"]: t for t in _tasks(client, u, pid)}
    scene_tasks = [t for t in tasks.values() if t["kind"] == "video"]
    assert [t["status"] for t in scene_tasks] == ["done"] * 12
    asm = [t for t in tasks.values() if t["kind"] == "assemble"][0]
    assert asm["status"] == "done"
    assert len(_memory(pid, "lf_video_file")) == 1
    pubs = [t for t in tasks.values()
            if t["kind"] == "publish"
            and t["title"].startswith("Publish Long-form ")]
    assert len(pubs) == 1
    assert pubs[0]["status"] == "pending"

    # Tick 4: publish -> URL watch (bukan /shorts/), posts=1.
    _tick(client, u, pid)
    pub = [t for t in _tasks(client, u, pid) if t["id"] == pubs[0]["id"]][0]
    assert pub["status"] == "done"
    assert pub.get("result_url") == "https://www.youtube.com/watch?v=vid123"
    results = _memory(pid, "publish_result")
    assert len(results) == 1
    data = json.loads(results[0])
    assert data["video_id"] == "vid123"
    assert data["posted"] is True
    assert data["url"] == "https://www.youtube.com/watch?v=vid123"
    assert data["made_for_kids"] is True
    assert _posts_today(pid) == 1
    aid = _account_id(client, u)
    assert any("vid123" in m["body"] or "vid123" in (m.get("link_url") or "")
               for m in _inbox(aid))


# ---------------------------------------------------------------- gate dipakai ulang
def test_longform_publish_gate_blocks_bad_title(client, owner, monkeypatch, tmp_path):
    """Gate publish yang sama berlaku untuk long-form: judul berisi
    'Berikut revisi QC' -> upload TIDAK dipanggil, task publish failed."""
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    calls = []
    monkeypatch.setattr(svc, "youtube_upload_video",
                        lambda *a, **k: calls.append(1) or {"video_id": "x", "url": "u"})
    monkeypatch.setattr(res, "_google_refresh_tokens",
                        lambda row: {**row, "access_token": "acc-1"})
    u = second_user(client, owner, email="lf-gate@test.id")
    _yt_oauth(client, u)
    p = make_project(client, u, name="LF Gate", niche="global kids")
    pid = p["id"]
    today = datetime.now(timezone.utc).date().isoformat()
    clip = tmp_path / "ep.mp4"
    clip.write_bytes(b"FAKE-EPISODE")
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'lf_video_file', ?)",
            (pid, json.dumps({"date": today, "path": str(clip), "duration": 20.0,
                              "scenes": 2, "vo": False}),
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'agent_result', ?)",
            (pid, "Berikut revisi QC (Revision 1) — riset yang diperbaiki saja, "
                  "belum produksi, belum render, belum upload.",
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": f"Publish Long-form {today} ke YouTube",
                          "kind": "publish"}, headers=u)
    assert r.status_code == 200, r.text
    pub_id = r.json()["id"]
    _tick(client, u, pid)
    assert calls == [], "upload TIDAK BOLEH dipanggil saat gate gagal"
    task = [t for t in _tasks(client, u, pid) if t["id"] == pub_id][0]
    assert task["status"] == "failed"
    assert _memory(pid, "publish_result") == []
    assert _posts_today(pid) == 0


# ---------------------------------------------------------------- scene dilewati
def test_assemble_skips_needs_owner_scene(client, owner, monkeypatch, tmp_path):
    """Scene yang gagal total (task video needs_owner) DILEWATI rakitan
    dengan catatan Log — episode tetap dirakit dari scene yang jadi."""
    monkeypatch.setenv("HAFIZTECH_LONGFORM_ENABLED", "1")
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    _mock_model(monkeypatch, LF_DRAFT)
    u = second_user(client, owner, email="lf-skip@test.id")
    p = make_project(client, u, name="LF Skip", niche="global kids")
    pid = p["id"]
    today = datetime.now(timezone.utc).date().isoformat()
    clip1 = tmp_path / "scene1.mp4"
    clip1.write_bytes(b"FAKE-SCENE-1")
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'lf_scenes', ?)",
            (pid, json.dumps({"date": today, "scenes": [
                {"n": 1, "prompt": "p1", "narration": "n1", "speaker": "Domang",
                 "duration_s": 10},
                {"n": 2, "prompt": "p2", "narration": "n2", "speaker": "Seroja",
                 "duration_s": 10}]}),
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'lf_scene_video', ?)",
            (pid, json.dumps({"date": today, "scene": 1, "path": str(clip1),
                              "duration": 10.0}),
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        # Task video scene 2 sudah needs_owner (gagal 3x); scene 1 done.
        conn.execute(
            "INSERT INTO tasks (project_id, title, kind, status, created_at, updated_at) "
            "VALUES (?, ?, 'video', 'done', ?, ?)",
            (pid, f"Video Long-form {today} Scene 01",
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        conn.execute(
            "INSERT INTO tasks (project_id, title, kind, status, created_at, updated_at) "
            "VALUES (?, ?, 'video', 'needs_owner', ?, ?)",
            (pid, f"Video Long-form {today} Scene 02",
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))

    def fake_assemble(clip_paths, vo_path, out_path):
        assert len(clip_paths) == 1  # hanya scene 1
        from pathlib import Path
        Path(out_path).write_bytes(b"FAKE-EPISODE")
        return {"path": str(out_path), "duration": 10.0, "notes": []}

    monkeypatch.setattr(lf_mod, "assemble_episode", fake_assemble)
    monkeypatch.setattr(
        kara, "run_karaoke_for_longform",
        lambda pid_, path: {"applied": False, "path": None, "reason": "tanpa VO"})
    # Rakitan butuh agen Video Creator di project (KIND_TO_AGENT).
    with connect() as conn:
        agent = conn.execute(
            "SELECT id FROM agents WHERE project_id = ? AND name = 'Video Creator'",
            (pid,)).fetchone()
        agent_id = agent["id"] if agent else None
        conn.execute(
            "INSERT INTO tasks (project_id, title, kind, agent_id, status, created_at, updated_at) "
            "VALUES (?, ?, 'assemble', ?, 'pending', ?, ?)",
            (pid, f"Rakitan Long-form {today}", agent_id,
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    _tick(client, u, pid)
    asm = [t for t in _tasks(client, u, pid) if t["kind"] == "assemble"][0]
    assert asm["status"] == "done"
    assert any("DILEWATI" in m and "scene 2" in m for m in _log_lines(pid))
    lf_video = json.loads(_memory(pid, "lf_video_file")[0])
    assert lf_video["scenes"] == 1
    assert lf_video["skipped_scenes"] == [2]
    pubs = [t for t in _tasks(client, u, pid)
            if t["kind"] == "publish" and t["title"].startswith("Publish Long-form ")]
    assert len(pubs) == 1
