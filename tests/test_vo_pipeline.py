"""Langkah VO + karaoke pipeline Shorts (4 Des 2026, perintah owner 14:29 WIB).

Tanpa jaringan nyata: model chat di-mock, upload YouTube di-mock,
faster-whisper/Remotion di-mock bila disentuh. Yang diuji: normalisasi
teks, pemetaan speaker -> voice ID terkunci, penolakan ID terlarang,
verifikasi substitusi §8, audibilitas, rantai Shorts berisi task VO,
fallback jujur tanpa provider TTS (Short tetap jalan, tanpa karaoke),
dan wiring karaoke di publish (tanpa VO -> upload klip asli).
"""
import json
import os
import sqlite3
from datetime import datetime, timezone

import pytest

import app.karaoke as kara
import app.services as svc
import app.vo as vo_mod
from app.db import connect
from conftest import make_project, second_user


def _mock_model(monkeypatch, text="Draf hasil kerja agen."):
    monkeypatch.setattr(
        svc, "_call_chat_model",
        lambda account_id, system, user_text, timeout=90: (text, None))


def _account_id(client, headers):
    return client.get("/api/auth/me", headers=headers).json()["id"]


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


# ---------------------------------------------------------------- normalisasi
def test_normalize_text_spells_numbers_times_fractions_and_strips_directions():
    assert vo_mod.normalize_text("Domang found 42 balloons at 3:30") == \
        "Domang found forty-two balloons at three thirty"
    assert vo_mod.normalize_text("the 1st and 2nd of 3") == \
        "the first and second of three"
    assert vo_mod.normalize_text("one half of the cake") == \
        "one half of the cake"
    assert vo_mod.normalize_text("half of 1/2 a cake") == \
        "half of one half a cake"
    assert vo_mod.normalize_text("[laughs] Hello (pause) *sigh* world") == \
        "Hello world"
    assert vo_mod.normalize_text("Watch TV at 12:05 PM") == \
        "Watch T V at twelve oh five P M"
    assert vo_mod.normalize_text("") == ""
    assert vo_mod.normalize_text("101 balloons") == "101 balloons"


def test_number_to_words_boundaries():
    assert vo_mod.number_to_words(0) == "zero"
    assert vo_mod.number_to_words(100) == "one hundred"
    assert vo_mod.number_to_words(21) == "twenty-one"
    with pytest.raises(ValueError):
        vo_mod.number_to_words(101)
    assert vo_mod.ordinal_to_words(1) == "first"
    assert vo_mod.ordinal_to_words(21) == "twenty-first"
    with pytest.raises(ValueError):
        vo_mod.ordinal_to_words(0)


# ---------------------------------------------------------------- pemetaan speaker
def test_locked_voices_match_bible_v14():
    expected = {
        "Narrator": "avocado_v2:MAI_03",
        "Domang": "avocado_v2:vdc_NOID72",
        "Seroja": "avocado_v2:qvd_03323",
        "Harmoni": "avocado_v2:qvd_03988",
        "Tesso": "avocado_v2:History",
        "Ria": "avocado_v2:vd3_qvd_04433",
        "Lisa": "avocado_v2:qvd_04170",
        "Imbo": "avocado_v2:vd3_qvd_00052",
        "Ganesha": "avocado_v2:qvd_04804",
    }
    for speaker, voice_id in expected.items():
        assert vo_mod.voice_for_speaker(speaker) == voice_id
    # Tidak satu pun ID terkunci masuk daftar terlarang.
    assert not (set(vo_mod.VOICES.values()) & vo_mod.FORBIDDEN_VOICES)
    assert vo_mod.speed_for_speaker("Domang") == 70
    assert vo_mod.speed_for_speaker("Ria") == 80
    assert vo_mod.speed_for_speaker("Ganesha") == 45


def test_voice_for_speaker_rejects_unknown_retired_and_forbidden():
    with pytest.raises(ValueError):
        vo_mod.voice_for_speaker("Guru")
    with pytest.raises(ValueError):
        vo_mod.voice_for_speaker("Luna")
    # ID terlarang tidak boleh lolos walau dipaksa masuk ke VOICES.
    saved = dict(vo_mod.VOICES)
    try:
        vo_mod.VOICES["Seroja"] = "avocado_v2:MAI_02"
        with pytest.raises(ValueError):
            vo_mod.voice_for_speaker("Seroja")
    finally:
        vo_mod.VOICES.clear()
        vo_mod.VOICES.update(saved)


def test_parse_script_lines():
    draft = (
        "Judul: The Red Balloon | Learn RED with Domang | Domang's World\n"
        "Narrator: Join Domang in Sunny Meadow!\n"
        "Domang: Look! I found 3 red balloons!\n"
        "A gentle adventure for kids ages 4-8.\n"
        "Luna: I am retired.\n"
        "Guru: This speaker is unknown.\n"
        "[laughs]\n")
    lines, warnings = vo_mod.parse_script_lines(draft)
    assert [(l["speaker"], l["text"]) for l in lines] == [
        ("Narrator", "Join Domang in Sunny Meadow!"),
        ("Domang", "Look! I found three red balloons!"),
        ("Narrator", "A gentle adventure for kids ages four-eight."),
        ("Narrator", "This speaker is unknown."),
    ]
    assert any("Luna" in w and "pensiun" in w for w in warnings)
    assert any("Guru" in w for w in warnings)
    assert any("kosong sesudah normalisasi" in w for w in warnings)


# Naskah Shorts 4 Des 2026 ASLI (project_memory id 37, 2962 karakter) —
# naskah yang VO-nya jadi 309 dtk karena header/metadata/arahan visual
# ikut dibacakan sebagai narasi. Dipakai sebagai fixture regresi.
DEC4_DRAFT = (
    "Judul: The Red Balloon | Learn RED with Domang | Domang's World\n"
    "SHORTS S1E1 — THE RED BALLOON\n"
    "Format: YouTube Shorts, Vertical 1080×1920, target 50 seconds, English, ages 4-8\n"
    "Location: Sunny Meadow — master painting, Daytime variant\n"
    "Cast: Narrator (voice only, no avatar), Domang, Seroja, Harmoni\n"
    "Learning word: RED only\n"
    "\n"
    "Visual locks for all scenes:\n"
    "Domang — bipedal, exactly two legs and two arms, body vertical, chest facing forward, warm grey skin #9AA5B5, green baseball cap #3E7C4F with 'Domang' in white, two small identical white tusks, no cheek blush, woven basket carried on his trunk. Seroja — bipedal, smallest at 0.42 scale, light grey skin #B7BCC4, pink lotus #F2B8C6 behind her RIGHT ear, no tusks, very large round eyes. Harmoni — bipedal, 0.68 scale, slightly taller than Domang, grey skin #A3A8B0, plain yellow headband #FFD66B with no flower, two small identical white tusks, no cheek blush, cream songbook #FFF8E7 and short pencil. Balloon — true learning red #E63946 in every frame, never dull, never orange, never pink. Sunny Meadow daisies — white petals #FFFDF5 and yellow centers #FFD66B only.\n"
    "\n"
    "[Title Card — 3 seconds]\n"
    "Visual: Storybook page over Sunny Meadow, title \"The Red Balloon\"\n"
    "NARRATOR: \"Welcome to Domang's World!\"\n"
    "\n"
    "[Scene 1 — Sunny Meadow — 9 seconds]\n"
    "Visual: Domang stands upright in the lower two-thirds of the vertical frame, holding the string of one big red balloon high in the center of the frame. Seroja stands beside him, waddling gently in place.\n"
    "DOMANG: \"Lihat! That means look! A big balloon!\"\n"
    "SEROJA: \"Me too! Me too!\"\n"
    "\n"
    "[Scene 2 — The Balloon Floats — 10 seconds]\n"
    "Visual: The string slips gently from Domang's trunk. The balloon rises slowly. No panic, no crying, no danger. Slow wonder zoom.\n"
    "DOMANG: \"I wonder why it floats up… Let's find out!\"\n"
    "NARRATOR: \"A balloon filled with light air floats up, up, up! The balloon is red. Red!\"\n"
    "On-screen text: Cream card #FFF8E7, large rounded letters, Fredoka Bold — RED\n"
    "\n"
    "[Scene 3 — Following the Balloon — 13 seconds]\n"
    "Visual: Domang and Seroja walk upright at a gentle walking pace under the balloon. Giant white and yellow daisies in the background only.\n"
    "DOMANG: \"Red balloon, red balloon, up in the blue sky!\"\n"
    "SEROJA: \"Toot!\"\n"
    "\n"
    "[Scene 4 — The Wonder Find — 10 seconds]\n"
    "Visual: The balloon drifts far away and becomes a small, safe dot. One red feather falls gently. Domang catches it and places it into his woven basket on screen.\n"
    "NARRATOR: \"Domang found a red feather to remember.\"\n"
    "DOMANG: \"A red feather! My first wonder find!\"\n"
    "Continuity: Domang's basket after this episode contains the red feather only.\n"
    "\n"
    "[Ending — 5 seconds]\n"
    "Visual: Harmoni enters holding his cream songbook and short pencil, swaying gently. Domang, Seroja, and Harmoni stand together and wave.\n"
    "HARMONI: \"Let's sing it so we remember. Red, red, the red balloon!\"\n"
    "ALL: \"Bye-bye!\"\n"
    "On-screen end card: What did we learn today? RED\n"
    "Continuity: Harmoni's songbook gains its first verse — The Red Balloon.\n"
)


def test_parse_script_lines_drops_visual_directions_dec4():
    """Regresi 5 Des 2026: skrip Shorts 4 Des dibacakan utuh sebagai
    narasi — 28 baris, 309 dtk — karena header, metadata, dan arahan
    visual tidak disaring. Sesudah perbaikan: hanya 11 baris ucapan
    yang lolos; tiap baris yang dibuang tercatat sebagai peringatan."""
    lines, warnings = vo_mod.parse_script_lines(DEC4_DRAFT)
    assert [(l["speaker"], l["text"]) for l in lines] == [
        ("Narrator", '"Welcome to Domang\'s World!"'),
        ("Domang", '"Lihat! That means look! A big balloon!"'),
        ("Seroja", '"Me too! Me too!"'),
        ("Domang", '"I wonder why it floats up… Let\'s find out!"'),
        ("Narrator", '"A balloon filled with light air floats up, up, up! '
                    'The balloon is red. Red!"'),
        ("Domang", '"Red balloon, red balloon, up in the blue sky!"'),
        ("Seroja", '"Toot!"'),
        ("Narrator", '"Domang found a red feather to remember."'),
        ("Domang", '"A red feather! My first wonder find!"'),
        ("Harmoni", '"Let\'s sing it so we remember. Red, red, the red balloon!"'),
        ("Narrator", '"Bye-bye!"'),
    ]
    joined = " ".join(l["text"] for l in lines)
    for banned in ("#9AA5B5", "#E63946", "#FFF8E7", "Visual locks",
                   "vertical frame", "zoom", "Storybook", "master painting",
                   "SHORTS S1E1", "On-screen", "Continuity", "bipedal"):
        assert banned not in joined, banned
    # Tiap baris yang dibuang tercatat sebagai peringatan (bukan diam-diam).
    assert len(warnings) >= 10
    assert any("Visual" in w for w in warnings)
    assert any("hex" in w for w in warnings)
    assert any("label non-ucapan" in w for w in warnings)
    # Perkiraan durasi: ~75 kata pada 125 kata/menit -> ~36 dtk
    # (dari 309,5 dtk hasil sintesis sebelumnya) — masuk 30-50 dtk.
    words = sum(len(l["text"].split()) for l in lines)
    est_s = words / 125.0 * 60.0
    assert 30 <= est_s <= 50, est_s


# ---------------------------------------------------------------- verifikasi §8
def test_verify_tts_result_ok_and_substitution():
    stdout = json.dumps({"ok": True, "voice": "avocado_v2:vdc_NOID72"})
    assert vo_mod.verify_tts_result(stdout, "", "avocado_v2:vdc_NOID72") == \
        "avocado_v2:vdc_NOID72"
    # Substitusi diam-diam (kasus MAI_02 -> MAI_03): raise.
    stdout_sub = json.dumps({"ok": True, "voice": "avocado_v2:MAI_03"})
    with pytest.raises(RuntimeError):
        vo_mod.verify_tts_result(stdout_sub, "", "avocado_v2:MAI_02")
    # Pesan fallback di stderr: raise walau stdout cocok.
    with pytest.raises(RuntimeError):
        vo_mod.verify_tts_result(
            stdout, 'Using TTS voice "avocado_v2:MAI_03" for requested ID '
                    '"avocado_v2:MAI_02"', "avocado_v2:MAI_02")
    # Stdout tidak bisa diparse: raise (jangan percaya exit 0).
    with pytest.raises(RuntimeError):
        vo_mod.verify_tts_result("bukan json", "", "avocado_v2:MAI_03")


def test_synthesize_vo_line_has_no_provider_today():
    with pytest.raises(vo_mod.NoTTSProviderError) as exc:
        vo_mod.synthesize_vo_line("Hello", "avocado_v2:MAI_03", 65, "/tmp/x.mp3")
    assert "tidak ada provider TTS" in str(exc.value)


# ---------------------------------------------------------------- audibilitas
def test_verify_audibility_parses_volumedetect(monkeypatch, tmp_path):
    fake = tmp_path / "fake.mp3"
    fake.write_bytes(b"FAKE")

    class _R:
        def __init__(self, stderr):
            self.stderr = stderr
            self.returncode = 0

    def fake_run(cmd, **kw):
        assert "volumedetect" in cmd
        return _R("n: 100\nmean_volume: -23.5 dB\nmax_volume: -5.0 dB\n")

    monkeypatch.setattr(vo_mod.subprocess, "run", fake_run)
    ok, mean, _ = vo_mod.verify_audibility(fake)
    assert ok and mean == -23.5
    # Sunyi digital -91 dB = GAGAL walau stream ada.
    monkeypatch.setattr(vo_mod.subprocess, "run",
                        lambda *a, **k: _R("mean_volume: -91.0 dB\n"))
    ok, mean, _ = vo_mod.verify_audibility(fake)
    assert not ok and mean == -91.0
    # Tanpa baris mean_volume = gagal jujur.
    monkeypatch.setattr(vo_mod.subprocess, "run", lambda *a, **k: _R(""))
    ok, mean, detail = vo_mod.verify_audibility(fake)
    assert not ok and mean is None


# ---------------------------------------------------------------- rantai + fallback VO
def test_vo_task_falls_back_to_script_and_chain_continues(
        client, owner, monkeypatch, tmp_path):
    """Tanpa provider TTS: task VO selesai (done) dengan skrip VO
    tersimpan; rantai lanjut ke video; tidak ada file mp3 placeholder.
    Rantai dibuat lewat jadwal due (jalur produksi yang sebenarnya)."""
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    draft = ("Judul: The Red Balloon | Learn RED with Domang | Domang's World\n"
             "Narrator: Join Domang in Sunny Meadow!\n"
             "Domang: Look! A red balloon!\n")
    _mock_model(monkeypatch, draft)
    u = second_user(client, owner, email="vo-fallback@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="VO Fallback", niche="global kids")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True}, headers=u)
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    due = (datetime.now(ZoneInfo("Asia/Jakarta")) - timedelta(minutes=5)).strftime("%H:%M")
    r = client.post(f"/api/projects/{pid}/schedules", json={
        "name": "Shorts Pagi", "time": due, "timezone": "Asia/Jakarta",
        "task": "Buat dan publish Short ke YouTube", "days": ""}, headers=u)
    assert r.status_code == 200, r.text
    _tick(client, u, pid)
    today = datetime.now(ZoneInfo("Asia/Jakarta")).date().isoformat()
    chain = [t for t in _tasks(client, u, pid)
             if today in (t["title"] or "") and "Shorts" in (t["title"] or "")]
    assert [t["kind"] for t in chain] == ["research", "script", "qc", "voice", "video"]
    by_kind = {t["kind"]: t for t in chain}
    assert by_kind["research"]["status"] == "done"
    assert by_kind["script"]["status"] == "done"
    assert by_kind["qc"]["status"] == "done"  # tanpa rule bible
    assert by_kind["voice"]["status"] == "done"  # fallback jujur, bukan gagal
    assert by_kind["voice"].get("agent_name") == "Voice Agent"
    assert by_kind["video"]["status"] == "pending"  # video job dibuat, menunggu poller
    scripts = _memory(pid, "vo_script")
    assert len(scripts) == 1
    data = json.loads(scripts[0])
    assert [l["speaker"] for l in data["lines"]] == ["Narrator", "Domang"]
    assert data["lines"][0]["voice_id"] == "avocado_v2:MAI_03"
    assert data["lines"][1]["voice_id"] == "avocado_v2:vdc_NOID72"
    assert data["lines"][1]["speed"] == 70
    assert _memory(pid, "vo_file") == []  # tidak ada file VO
    # File skrip .md tersimpan di disk; TIDAK ADA mp3 (tanpa placeholder).
    assert any(f.suffix == ".md" for f in tmp_path.iterdir())
    assert not any(f.suffix == ".mp3" for f in tmp_path.iterdir())
    aid = _account_id(client, u)
    assert any("tidak ada provider TTS" in m["body"] for m in _inbox(aid))
    assert any("tidak ada provider TTS" in m for m in _log_lines(pid))


# ---------------------------------------------------------------- karaoke wiring
def _yt_oauth(client, headers, name="YT Chan"):
    aid = _account_id(client, headers)
    exp = (datetime.now(timezone.utc).replace(year=2030)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO connections (account_id, platform, account_name, auth_method, "
            "status, access_token, refresh_token, expires_at, created_at) "
            "VALUES (?, 'youtube', ?, 'oauth', 'connected', 'tok-1', 'rt-1', ?, ?)",
            (aid, name, exp, datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        return cur.lastrowid


def test_publish_without_vo_uploads_original_video(client, owner, monkeypatch, tmp_path):
    """Tanpa VO: karaoke dilewati, upload memakai klip asli (bukan gagal)."""
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    u = second_user(client, owner, email="kara-no-vo@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="Kara Tanpa VO", niche="global kids")
    pid = p["id"]
    _yt_oauth(client, u)
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"FAKE-MP4")
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'video_file', ?)",
            (pid, json.dumps({"task_id": 1, "job_id": 1, "path": str(clip),
                              "title": "Video Shorts S1E1"}),
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'agent_result', ?)",
            (pid, "Judul: The Red Balloon | Learn RED with Domang | Domang's World\n"
                  "Join Domang, Seroja, and Harmoni in Sunny Meadow! Today we learn "
                  "one color: RED.",
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    today = datetime.now(timezone.utc).date().isoformat()
    r = client.post(f"/api/projects/{pid}/tasks",
                    json={"title": f"Publish Short {today} ke YouTube",
                          "kind": "publish"}, headers=u)
    assert r.status_code == 200, r.text
    called = {}

    def fake_upload(row, video_path, title, description="",
                    privacy="unlisted", made_for_kids=False, is_short=True):
        called["path"] = video_path
        called["title"] = title
        called["is_short"] = is_short
        return {"video_id": "vid-1",
                "url": "https://www.youtube.com/shorts/vid-1"}

    monkeypatch.setattr(svc, "youtube_upload_video", fake_upload)
    _tick(client, u, pid)
    assert called.get("path") == str(clip)  # klip asli, bukan hasil karaoke
    assert called.get("is_short") is True  # Shorts: URL Shorts
    assert called.get("title") == "The Red Balloon | Learn RED with Domang | Domang's World"
    tasks = _tasks(client, u, pid)
    pub = [t for t in tasks if t["kind"] == "publish"][0]
    assert pub["status"] == "done"
    assert any("tanpa karaoke" in m for m in _log_lines(pid))


def test_karaoke_skips_without_vo_and_when_vo_too_long(monkeypatch, tmp_path):
    assert kara.latest_vo_file(999999) is None
    res = kara.run_karaoke_for_short(999999, str(tmp_path / "clip.mp4"))
    assert res["applied"] is False
    assert "tidak ada file VO" in res["reason"]
    # VO lebih panjang dari klip -> dilewati (kata tidak terpotong).
    monkeypatch.setattr(kara, "_probe",
                        lambda p: {"duration": 25.0, "has_audio": True}
                        if "vo" in p else {"duration": 10.0, "has_audio": False})
    monkeypatch.setattr(kara, "latest_vo_file", lambda pid: "/tmp/vo.mp3")
    res = kara.run_karaoke_for_short(1, "/tmp/clip.mp4")
    assert res["applied"] is False
    assert "lebih panjang" in res["reason"]


def test_karaoke_skips_when_remotion_project_missing(monkeypatch, tmp_path):
    """VO ada + durasi cocok, tapi proyek Remotion belum terpasang di
    container -> dilewati dengan alasan jujur (bukan gagal)."""
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    monkeypatch.setattr(kara, "latest_vo_file", lambda pid: "/tmp/vo.mp3")
    monkeypatch.setattr(kara, "_probe",
                        lambda p: {"duration": 8.0, "has_audio": True})
    monkeypatch.setattr(kara, "transcribe_words",
                        lambda p: [{"w": "Look,", "start": 0.5, "end": 1.0}])
    monkeypatch.setattr(kara, "REMOTION_PROJECT_DIR", str(tmp_path / "no-remotion"))
    res = kara.run_karaoke_for_short(1, "/tmp/clip.mp4")
    assert res["applied"] is False
    assert "Remotion" in res["reason"]


def test_latest_vo_file_prefers_memory_then_vo_attachment(
        client, owner, monkeypatch, tmp_path):
    """latest_vo_file: memory 'vo_file' dulu; bila tidak ada, lampiran
    audio 'vo-*.mp3' terbaru di chatroom project."""
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    u = second_user(client, owner, email="vo-attach@test.id")
    p = make_project(client, u, name="VO Attach", niche="global kids")
    pid = p["id"]
    assert kara.latest_vo_file(pid) is None
    with connect() as conn:
        room = conn.execute(
            "SELECT id FROM chatrooms WHERE project_id = ? AND kind = 'project'",
            (pid,)).fetchone()
    assert room is not None
    r = client.post(f"/api/chatrooms/{room['id']}/messages",
                    data={"text": "VO untuk Short"},
                    files=[("files", ("vo-2026-12-04.mp3", b"FAKE-MP3",
                                      "audio/mpeg"))],
                    headers=u)
    assert r.status_code == 200, r.text
    found = kara.latest_vo_file(pid)
    assert found is not None and found.endswith(".mp3")
    assert os.path.isfile(found)
    # Memory 'vo_file' mengalahkan lampiran.
    mem_path = tmp_path / "vo-memory.mp3"
    mem_path.write_bytes(b"MEM")
    with connect() as conn:
        conn.execute(
            "INSERT INTO project_memory (project_id, content, kind, created_at) "
            "VALUES (?, ?, 'vo_file', ?)",
            (pid, json.dumps({"path": str(mem_path), "duration": 5.0}),
             datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")))
    assert kara.latest_vo_file(pid) == str(mem_path)


# ---------------------------------------------------------------- tool record
def test_tool_create_accepts_honest_unavailable_status(client, owner):
    u = second_user(client, owner, email="tool-tts@test.id")
    r = client.post("/api/tools", json={
        "name": "TTS (Shortwave)", "kind": "audio",
        "detail": "belum ada jalur", "status": "unavailable"}, headers=u)
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    tools = client.get("/api/tools", headers=u).json()["tools"]
    row = [t for t in tools if t["id"] == tid][0]
    assert row["status"] == "unavailable"
    r = client.get(f"/api/tools/{tid}/check", headers=u)
    assert r.status_code == 200, r.text
    assert r.json()["available"] is False
    assert "tidak ada provider TTS" in r.json()["detail"]
    # Status sembarang ditolak; tanpa status = 'available' (perilaku lama).
    r = client.post("/api/tools", json={"name": "Bogus", "status": "maybe"}, headers=u)
    assert r.status_code == 400, r.text
    r = client.post("/api/tools", json={"name": "Tool Lama"}, headers=u)
    assert r.status_code == 200, r.text
    tools = client.get("/api/tools", headers=u).json()["tools"]
    assert [t for t in tools if t["name"] == "Tool Lama"][0]["status"] == "available"


def test_router_has_no_audio_model_today(client, owner):
    """Tripwire jujur: router audio belum punya model (tidak ada model
    TTS di muse2api yang terdokumentasi). Bila suatu hari model audio
    didaftarkan, tes ini GAGAL dengan sengaja — perbarui bersamanya."""
    u = second_user(client, owner, email="router-audio@test.id")
    aid = _account_id(client, u)
    picked = svc.router_pick(aid, "audio")
    assert picked["model"] is None
    assert "No model configured" in (picked["notice"] or "")
