"""Langkah karaoke untuk pipeline Shorts HAFIZTECH (4 Des 2026).

Wiring (lihat PANDUAN-SUBTITLE-KARAOKE.md §b–§c):
video_file siap + file VO terpisah -> faster-whisper timing kata ->
render Remotion (lapisan teks) -> ffmpeg burn/mux ke klip -> file
yang di-upload.

Aturan keras: langkah ini BEST-EFFORT dan TIDAK PERNAH memblokir publish.
Setiap prasyarat yang belum ada (file VO, proyek Remotion di container,
faster-whisper) membuat langkah ini dilewati dengan alasan jujur lewat
``KaraokeSkipped`` — Short tetap publish tanpa karaoke. JANGAN mengarang
timing kata tanpa VO; JANGAN memakai nada placeholder sebagai VO.

Sumber VO (urutan): (1) memory kind 'vo_file' (hasil sintesis pipeline);
(2) lampiran audio terbaru di chatroom project yang namanya diawali 'vo-'
(mis. ``vo-2026-12-04.mp3``) — ini jalur "dipasang belakangan" untuk VO
yang dibuat di luar container.
"""

from __future__ import annotations

import json
import os
import subprocess
import uuid
from pathlib import Path

from . import vo as vo_mod
from .db import connect, row_to_dict
from .media_store import attachment_path, chat_uploads_dir

REMOTION_PROJECT_DIR = os.environ.get("REMOTION_PROJECT_DIR", "/app/remotion-domang")
REMOTION_KARAOKE_COMP = os.environ.get("REMOTION_KARAOKE_COMP", "KaraokeShort")
# Toleransi: VO boleh lebih panjang dari klip sampai batas ini (jeda akhir);
# selebihnya karaoke dilewati — kata tidak boleh terpotong di tengah.
VO_OVER_VIDEO_TOLERANCE_S = 2.0


def latest_vo_file(project_id: int) -> str | None:
    """File audio VO terbaru project ini, atau None.

    (1) memory 'vo_file' yang file-nya masih ada di disk; (2) lampiran
    audio terbaru di chatroom project dengan nama diawali 'vo-'.
    """
    with connect() as conn:
        rows = conn.execute(
            "SELECT content FROM project_memory WHERE project_id = ? AND kind = 'vo_file' "
            "ORDER BY id DESC LIMIT 5", (project_id,)).fetchall()
    for r in rows:
        try:
            data = json.loads(r["content"])
        except Exception:
            continue
        path = data.get("path")
        if path and os.path.isfile(path):
            return path
    with connect() as conn:
        room = conn.execute(
            "SELECT id FROM chatrooms WHERE project_id = ? AND kind = 'project' "
            "ORDER BY id LIMIT 1", (project_id,)).fetchone()
        if not room:
            return None
        msgs = conn.execute(
            "SELECT attachments FROM chat_messages WHERE chatroom_id = ? "
            "AND attachments IS NOT NULL AND attachments != '[]' "
            "ORDER BY id DESC LIMIT 20", (room["id"],)).fetchall()
    for m in msgs:
        try:
            atts = json.loads(m["attachments"] or "[]")
        except Exception:
            continue
        for a in atts:
            if a.get("kind") != "audio":
                continue
            if not (a.get("original_name") or "").lower().startswith("vo-"):
                continue
            path = attachment_path(a.get("stored_name"))
            if path:
                return path
    return None


def _probe(path: str) -> dict:
    """ffprobe: durasi + ada/tidaknya stream audio/video. Gagal -> {}."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60)
        data = json.loads(result.stdout or "{}")
    except Exception:
        return {}
    streams = {s.get("codec_type") for s in data.get("streams", [])}
    try:
        duration = float((data.get("format") or {}).get("duration") or 0) or None
    except (TypeError, ValueError):
        duration = None
    return {"duration": duration,
            "has_audio": "audio" in streams,
            "has_video": "video" in streams}


def transcribe_words(vo_path: str) -> list[dict]:
    """Timing kata dari file VO via faster-whisper (small, CPU, int8).
    Kembalikan [{w, start, end}] dengan waktu TERUKUR. Raise KaraokeSkipped
    bila faster-whisper tidak tersedia / transkripsi gagal."""
    try:
        from faster_whisper import WhisperModel
    except Exception as e:
        raise vo_mod.KaraokeSkipped(
            f"faster-whisper tidak tersedia di container: {e}")
    try:
        model = WhisperModel("small", device="cpu", compute_type="int8")
        segments, _info = model.transcribe(
            vo_path, language="en", word_timestamps=True)
        words = []
        for seg in segments:
            for w in (seg.words or []):
                words.append({"w": w.word,
                              "start": round(float(w.start), 3),
                              "end": round(float(w.end), 3)})
    except vo_mod.KaraokeSkipped:
        raise
    except Exception as e:
        raise vo_mod.KaraokeSkipped(f"transkripsi faster-whisper gagal: {e}")
    if not words:
        raise vo_mod.KaraokeSkipped(
            "faster-whisper tidak menemukan kata di file VO")
    return words


def render_karaoke_overlay(words: list[dict], duration_s: float,
                           out_path: str | Path) -> Path:
    """Render lapisan teks karaoke via Remotion (transparan, ProRes 4444).
    Proyek Remotion dicari di REMOTION_PROJECT_DIR; komposisi dari
    REMOTION_KARAOKE_COMP. Raise KaraokeSkipped bila proyek belum
    terpasang di container / render gagal. Perintah render ini BARU
    tervalidasi penuh bila proyek Remotion sudah di-vendor ke image —
    sampai saat itu, kegagalan di sini = dilewati dengan jujur.
    """
    out_path = Path(out_path)
    proj = Path(REMOTION_PROJECT_DIR)
    entry = None
    for cand in ("src/index.tsx", "src/index.ts", "src/index.jsx",
                 "src/index.js"):
        if (proj / cand).is_file():
            entry = str(proj / cand)
            break
    if not entry or not (proj / "package.json").is_file():
        raise vo_mod.KaraokeSkipped(
            f"proyek Remotion belum terpasang di container "
            f"(REMOTION_PROJECT_DIR={REMOTION_PROJECT_DIR} tidak berisi "
            f"proyek Remotion) — karaoke butuh proyek Remotion di image")
    props_file = Path(chat_uploads_dir()) / f"karaoke-props-{uuid.uuid4().hex}.json"
    props_file.parent.mkdir(parents=True, exist_ok=True)
    with open(props_file, "w", encoding="utf-8") as f:
        json.dump({"words": words, "durationSec": duration_s,
                   "fps": 30, "width": 720, "height": 1280}, f)
    try:
        result = subprocess.run(
            ["npx", "remotion", "render", entry, REMOTION_KARAOKE_COMP,
             str(out_path), "--codec", "prores",
             "--pixel-format", "yuva444p10le", "--overwrite",
             "--props", str(props_file)],
            capture_output=True, text=True, timeout=900,
            cwd=str(proj))
    finally:
        props_file.unlink(missing_ok=True)
    if result.returncode != 0 or not out_path.is_file():
        raise vo_mod.KaraokeSkipped(
            "render Remotion gagal: "
            f"{((result.stderr or result.stdout or '').strip()[:300])}")
    return out_path


def burn_karaoke(video_path: str, overlay_path: str, vo_path: str,
                 out_path: str | Path) -> Path:
    """Tempel lapisan teks ke klip + mux audio VO (ffmpeg). Bila klip
    sudah punya audio, audio klip diturunkan (music bed) dan dicampur
    dengan VO; bila klip bisu, VO jadi satu-satunya audio. Verifikasi
    audibilitas hasil akhir (> -60 dB) — gagal = KaraokeSkipped, klip
    asli tetap dipakai."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    probe = _probe(video_path)
    if probe.get("has_audio"):
        fc = ("[0:v][1:v]overlay=0:0:format=yuv420[v];"
              "[0:a]volume=0.25[a0];[2:a]volume=1.0[a1];"
              "[a0][a1]amix=inputs=2:duration=first:dropout_transition=0[a]")
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video_path),
               "-i", str(overlay_path), "-i", str(vo_path),
               "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
               "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", "-c:a", "aac", str(out_path)]
    else:
        fc = "[0:v][1:v]overlay=0:0:format=yuv420[v]"
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video_path),
               "-i", str(overlay_path), "-i", str(vo_path),
               "-filter_complex", fc, "-map", "[v]", "-map", "2:a",
               "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", "-c:a", "aac", str(out_path)]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except FileNotFoundError:
        raise vo_mod.KaraokeSkipped("ffmpeg tidak ditemukan di container")
    if result.returncode != 0 or not out_path.is_file():
        raise vo_mod.KaraokeSkipped(
            "ffmpeg burn/mux gagal: "
            f"{(result.stderr or '').strip()[:300]}")
    ok, mean, detail = vo_mod.verify_audibility(out_path)
    if not ok:
        out_path.unlink(missing_ok=True)
        raise vo_mod.KaraokeSkipped(
            f"hasil karaoke tidak lolos audibilitas ({detail}) — klip asli dipakai")
    return out_path


def run_karaoke_for_short(project_id: int, video_path: str) -> dict:
    """Orkestrasi langkah karaoke untuk satu Short. Kembalikan
    {"applied": bool, "path": str|None, "reason": str}. TIDAK PERNAH
    raise — semua kegagalan adalah skip dengan alasan (publish lanjut
    tanpa karaoke)."""
    vo_path = latest_vo_file(project_id)
    if not vo_path:
        return {"applied": False, "path": None,
                "reason": "tidak ada file VO — Short publish tanpa karaoke "
                          "(VO belum dibuat/dipasang; lihat skrip VO di memory)"}
    video_probe = _probe(video_path)
    vo_probe = _probe(vo_path)
    v_dur = video_probe.get("duration")
    a_dur = vo_probe.get("duration")
    if v_dur and a_dur and a_dur > v_dur + VO_OVER_VIDEO_TOLERANCE_S:
        return {"applied": False, "path": None,
                "reason": f"VO ({a_dur:.1f} dtk) lebih panjang dari klip "
                          f"({v_dur:.1f} dtk) — karaoke dilewati supaya kata "
                          f"tidak terpotong"}
    uploads = Path(chat_uploads_dir())
    uploads.mkdir(parents=True, exist_ok=True)
    overlay = uploads / f"karaoke-overlay-{uuid.uuid4().hex}.mov"
    final = uploads / f"shorts-karaoke-{uuid.uuid4().hex}.mp4"
    try:
        words = transcribe_words(vo_path)
        render_karaoke_overlay(words, v_dur or a_dur or 10.0, overlay)
        burn_karaoke(video_path, overlay, vo_path, final)
    except vo_mod.KaraokeSkipped as e:
        overlay.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
        return {"applied": False, "path": None, "reason": str(e)}
    except Exception as e:
        overlay.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
        return {"applied": False, "path": None,
                "reason": f"langkah karaoke gagal: {e}"}
    finally:
        overlay.unlink(missing_ok=True)
    return {"applied": True, "path": str(final),
            "reason": f"karaoke diterapkan ({len(words)} kata, VO {vo_path})"}
