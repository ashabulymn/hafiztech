"""Provider Piper — provider TES (5 Des 2026, perintah owner "Coba pasang
dan test").

Yang diuji: saklar env HAFIZTECH_VO_PROVIDER (default "shortwave" = tanpa
sintesis, seperti sebelumnya), pemetaan TES speaker -> model (BUKAN voice
terkunci), sintesis per baris via CLI piper + transcode mp3 + audibilitas,
check endpoint TTS (Piper), dan rantai VO end-to-end saat saklar aktif.

Piper ASLI tidak dipakai di tes (biner tidak ada di .venv): yang dipakai
adalah skrip `piper` palsu di PATH yang menghasilkan nada sine WAV via
ffmpeg — jadi pemanggilan CLI, transcode, volumedetect, concat, dan
ffprobe semuanya jalan NYATA; hanya suara Piper-nya yang diganti nada.
"""
import json
import os
import stat
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

import app.services as svc
import app.vo as vo_mod
from app.db import connect
from conftest import make_project, second_user
from tests.test_vo_pipeline import (
    _account_id, _inbox, _log_lines, _memory, _mock_model,
    _provider_with_model, _tasks, _tick,
)

FAKE_PIPER_SCRIPT = """#!/bin/sh
if [ "$1" = "--version" ]; then echo "piper 1.9.0"; exit 0; fi
out=""
prev=""
for a in "$@"; do
  if [ "$prev" = "--output_file" ]; then out="$a"; fi
  prev="$a"
done
cat > /dev/null
ffmpeg -y -v error -f lavfi -i "sine=frequency=440:duration=0.5" -f wav "$out"
"""


@pytest.fixture
def fake_piper(monkeypatch, tmp_path):
    """Piper palsu di PATH + model palsu di PIPER_VOICES_DIR."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    script = bindir / "piper"
    script.write_text(FAKE_PIPER_SCRIPT, encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("PATH", f"{bindir}:{os.environ['PATH']}")
    voices = tmp_path / "voices"
    voices.mkdir()
    for model in vo_mod.PIPER_MODELS:
        (voices / f"{model}.onnx").write_bytes(b"FAKE-ONNX")
        (voices / f"{model}.onnx.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(vo_mod, "PIPER_VOICES_DIR", str(voices))
    return tmp_path


# ---------------------------------------------------------------- saklar + pemetaan
def test_piper_mapping_covers_all_speakers_and_is_test_only():
    # Semua 9 speaker punya pemetaan tes; nilainya 9 model BERBEDA
    # (satu per karakter — koreksi 5 Des 2026, sebelumnya 9 -> 2).
    assert set(vo_mod.PIPER_VOICES) == set(vo_mod.VOICES)
    assert len(set(vo_mod.PIPER_VOICES.values())) == 9
    assert set(vo_mod.PIPER_VOICES.values()) == set(vo_mod.PIPER_MODELS)
    assert vo_mod.PIPER_VOICES["Narrator"] == "en_US-joe-medium"
    assert vo_mod.PIPER_VOICES["Domang"] == "en_US-bryce-medium"
    assert vo_mod.PIPER_VOICES["Seroja"] == "en_US-hifi_tts_92-medium"
    assert vo_mod.PIPER_VOICES["Harmoni"] == "en_US-mike-medium"
    assert vo_mod.PIPER_VOICES["Tesso"] == "en_US-john-medium"
    assert vo_mod.PIPER_VOICES["Ria"] == "en_US-kathleen-medium"
    assert vo_mod.PIPER_VOICES["Lisa"] == "en_US-amy-medium"
    assert vo_mod.PIPER_VOICES["Imbo"] == "en_US-norman-medium"
    assert vo_mod.PIPER_VOICES["Ganesha"] == "en_US-sam-medium"
    # KOREKSI 5 Des 2026: lessac ternyata PEREMPUAN (Catherine Byers) —
    # tidak boleh ada lagi di pemetaan mana pun.
    assert "en_US-lessac-medium" not in vo_mod.PIPER_VOICES.values()
    assert "en_US-lessac-medium" not in vo_mod.PIPER_MODELS
    # Pemetaan tes TIDAK mengubah voice ID terkunci Shortwave.
    assert vo_mod.VOICES["Domang"] == "avocado_v2:vdc_NOID72"
    assert vo_mod.VOICES["Narrator"] == "avocado_v2:MAI_03"


def test_piper_dockerfile_vendors_every_mapped_model():
    """Dockerfile mengunduh persis model yang dipetakan (tidak kurang,
    tidak lebih) — dan lessac tidak ada lagi di daftar unduhan.
    Daftar model ada di loop `for m in ...` (bukan literal
    `en_US-<nama>-medium`, karena URL memakai variabel `$m`)."""
    import re
    from pathlib import Path

    dockerfile = Path(__file__).resolve().parent.parent / "Dockerfile"
    text = dockerfile.read_text(encoding="utf-8")
    loops = re.findall(r"for m in ([a-z0-9_ ]+); do", text)
    in_docker = {name for loop in loops for name in loop.split()}
    mapped = {m.removeprefix("en_US-").removesuffix("-medium")
              for m in vo_mod.PIPER_VOICES.values()}
    assert loops, "tidak ada loop `for m in ...` di Dockerfile"
    assert mapped <= in_docker, f"model terpetakan tapi tidak di-Dockerfile: {mapped - in_docker}"
    assert "lessac" not in in_docker
    assert in_docker == mapped, f"Dockerfile mengunduh model di luar pemetaan: {in_docker - mapped}"


def test_piper_model_for_voice_and_length_scale():
    model, speaker = vo_mod.piper_model_for_voice("avocado_v2:vdc_NOID72")
    assert (model, speaker) == ("en_US-bryce-medium", "Domang")
    model, speaker = vo_mod.piper_model_for_voice("avocado_v2:qvd_03323")
    assert (model, speaker) == ("en_US-hifi_tts_92-medium", "Seroja")
    with pytest.raises(ValueError):
        vo_mod.piper_model_for_voice("avocado_v2:tidak-ada")
    assert vo_mod.piper_length_scale(65) == pytest.approx(100 / 65)
    assert vo_mod.piper_length_scale(80) == pytest.approx(1.25)
    assert vo_mod.piper_length_scale(45) == 2.0  # dijepit
    assert vo_mod.piper_length_scale(200) == 0.5  # dijepit


def test_vo_provider_defaults_to_shortwave(monkeypatch):
    monkeypatch.delenv("HAFIZTECH_VO_PROVIDER", raising=False)
    assert vo_mod.vo_provider() == "shortwave"
    monkeypatch.setenv("HAFIZTECH_VO_PROVIDER", "piper")
    assert vo_mod.vo_provider() == "piper"
    monkeypatch.setenv("HAFIZTECH_VO_PROVIDER", "  Piper  ")
    assert vo_mod.vo_provider() == "piper"


def test_synthesize_default_still_has_no_provider(monkeypatch):
    monkeypatch.delenv("HAFIZTECH_VO_PROVIDER", raising=False)
    with pytest.raises(vo_mod.NoTTSProviderError) as exc:
        vo_mod.synthesize_vo_line("Hello", "avocado_v2:MAI_03", 65, "/tmp/x.mp3")
    assert "tidak ada provider TTS" in str(exc.value)


# ---------------------------------------------------------------- sintesis Piper
def test_synthesize_piper_line_end_to_end(monkeypatch, fake_piper, tmp_path):
    monkeypatch.setenv("HAFIZTECH_VO_PROVIDER", "piper")
    out = tmp_path / "line.mp3"
    got = vo_mod.synthesize_vo_line(
        "Look, a red balloon!", "avocado_v2:vdc_NOID72", 70, out)
    assert got == "piper:en_US-bryce-medium"
    assert out.is_file() and out.stat().st_size > 0
    dur = vo_mod.measure_duration(out)
    assert dur is not None and abs(dur - 0.5) < 0.2
    ok, mean, _ = vo_mod.verify_audibility(out)
    assert ok and mean is not None and mean > -60.0


def test_synthesize_piper_missing_binary(monkeypatch, tmp_path):
    monkeypatch.setenv("HAFIZTECH_VO_PROVIDER", "piper")
    monkeypatch.setattr(vo_mod, "PIPER_VOICES_DIR", str(tmp_path))
    with pytest.raises(vo_mod.NoTTSProviderError) as exc:
        vo_mod.synthesize_vo_line("Hello", "avocado_v2:MAI_03", 65,
                                  tmp_path / "x.mp3")
    assert "piper" in str(exc.value).lower()


def test_synthesize_piper_missing_model(monkeypatch, fake_piper, tmp_path):
    monkeypatch.setenv("HAFIZTECH_VO_PROVIDER", "piper")
    empty = tmp_path / "empty-voices"
    empty.mkdir()
    monkeypatch.setattr(vo_mod, "PIPER_VOICES_DIR", str(empty))
    with pytest.raises(vo_mod.NoTTSProviderError) as exc:
        vo_mod.synthesize_vo_line("Hello", "avocado_v2:MAI_03", 65,
                                  tmp_path / "x.mp3")
    assert "tidak ada di" in str(exc.value)


def test_check_piper_synthesis_ok_and_missing(monkeypatch, fake_piper):
    monkeypatch.setenv("HAFIZTECH_VO_PROVIDER", "piper")
    ok, detail = vo_mod.check_piper_synthesis()
    assert ok is True
    assert "joe" in detail and "mean_volume" in detail
    assert "model terpasang (9)" in detail
    assert "bryce" in detail and "hifi_tts_92" in detail
    assert "AKTIF" in detail
    # Tanpa biner piper di PATH -> gagal jujur.
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HAFIZTECH_VO_PROVIDER", "shortwave")
    ok, detail = vo_mod.check_piper_synthesis()
    assert ok is False
    assert "piper" in detail.lower()


# ---------------------------------------------------------------- endpoint check
def test_check_tool_piper_endpoint(client, owner, monkeypatch, fake_piper):
    import app.routers.resources as res

    monkeypatch.setenv("HAFIZTECH_VO_PROVIDER", "piper")
    u = second_user(client, owner, email="piper-check@test.id")
    r = client.post("/api/tools", json={
        "name": "TTS (Piper)", "kind": "audio", "detail": "tes",
        "status": "available"}, headers=u)
    assert r.status_code == 200, r.text
    tid = r.json()["id"]
    # Biner piper palsu + model palsu -> sintesis nyata (nada) -> available.
    r = client.get(f"/api/tools/{tid}/check", headers=u)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is True
    assert body["version"] == "piper 1.9.0"
    assert "joe" in body["detail"] and "mean_volume" in body["detail"]
    assert "model terpasang (9)" in body["detail"]
    # Tool Shortwave tetap unavailable walau Piper ada.
    r = client.post("/api/tools", json={
        "name": "TTS (Shortwave)", "kind": "audio", "detail": "x",
        "status": "unavailable"}, headers=u)
    sid = r.json()["id"]
    r = client.get(f"/api/tools/{sid}/check", headers=u)
    assert r.json()["available"] is False
    assert "tidak ada provider TTS" in r.json()["detail"]


# ---------------------------------------------------------------- rantai VO dgn Piper
def test_vo_task_synthesizes_with_piper_when_enabled(
        client, owner, monkeypatch, fake_piper, tmp_path):
    """Saklar piper aktif: task VO menghasilkan file VO nyata (bukan
    skrip fallback) dan rantai lanjut; tidak ada memory 'vo_script'."""
    monkeypatch.setenv("HAFIZTECH_VO_PROVIDER", "piper")
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    draft = ("Judul: The Red Balloon | Learn RED with Domang | Domang's World\n"
             "Narrator: Join Domang in Sunny Meadow!\n"
             "Domang: Look! A red balloon!\n")
    _mock_model(monkeypatch, draft)
    u = second_user(client, owner, email="vo-piper@test.id")
    _provider_with_model(client, u, "video", "muse-video")
    p = make_project(client, u, name="VO Piper", niche="global kids")
    pid = p["id"]
    client.post(f"/api/projects/{pid}/automation", json={"enabled": True}, headers=u)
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
    assert by_kind["voice"]["status"] == "done"
    assert _memory(pid, "vo_script") == []  # bukan fallback skrip
    files = _memory(pid, "vo_file")
    assert len(files) == 1
    data = json.loads(files[0])
    assert data["lines"] == 2
    assert data["mean_db"] is not None and data["mean_db"] > -60.0
    assert os.path.isfile(data["path"])
    assert data["duration"] is not None and data["duration"] > 0.5
    aid = _account_id(client, u)
    assert not any("tidak ada provider TTS" in m["body"] for m in _inbox(aid))
