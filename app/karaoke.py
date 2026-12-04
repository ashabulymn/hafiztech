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
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from . import vo as vo_mod
from .db import connect, row_to_dict
from .media_store import attachment_path, chat_uploads_dir

REMOTION_PROJECT_DIR = os.environ.get("REMOTION_PROJECT_DIR", "/app/remotion-domang")
REMOTION_KARAOKE_COMP = os.environ.get("REMOTION_KARAOKE_COMP", "KaraokeShort")
# 5 Des 2026 — long-form: komposisi horizontal untuk video landscape.
REMOTION_KARAOKE_LONGFORM_COMP = os.environ.get(
    "REMOTION_KARAOKE_LONGFORM_COMP", "KaraokeLongform")
# Toleransi: VO boleh lebih panjang dari klip sampai batas ini (jeda akhir);
# selebihnya karaoke dilewati — kata tidak boleh terpotong di tengah.
VO_OVER_VIDEO_TOLERANCE_S = 2.0


def latest_vo_file(project_id: int, scope: str = "short") -> str | None:
    """File audio VO terbaru project ini, atau None.

    scope "short": memory 'vo_file' / lampiran audio 'vo-*.mp3' (bukan
    vo-longform-*). scope "longform": memory 'lf_vo_file' / lampiran
    audio 'vo-longform-*.mp3'. Nama long-form sengaja diawali
    "vo-longform-" supaya TIDAK tertangkap jalur Shorts di hari yang
    sama (dan sebaliknya).
    """
    if scope not in ("short", "longform"):
        scope = "short"
    memory_kind = "lf_vo_file" if scope == "longform" else "vo_file"
    prefix = "vo-longform-" if scope == "longform" else "vo-"
    with connect() as conn:
        rows = conn.execute(
            "SELECT content FROM project_memory WHERE project_id = ? AND kind = ? "
            "ORDER BY id DESC LIMIT 5", (project_id, memory_kind)).fetchall()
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
            name = (a.get("original_name") or "").lower()
            if not name.startswith(prefix):
                continue
            if scope == "short" and name.startswith("vo-longform-"):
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
             "format=duration:stream=codec_type,width,height",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60)
        data = json.loads(result.stdout or "{}")
    except Exception:
        return {}
    streams = {s.get("codec_type") for s in data.get("streams", [])}
    video = next((s for s in data.get("streams", [])
                  if s.get("codec_type") == "video"), None)
    try:
        duration = float((data.get("format") or {}).get("duration") or 0) or None
    except (TypeError, ValueError):
        duration = None
    return {"duration": duration,
            "has_audio": "audio" in streams,
            "has_video": "video" in streams,
            "width": (video or {}).get("width"),
            "height": (video or {}).get("height")}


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


def _find_entry() -> str | None:
    """Entry proyek Remotion (src/index.tsx dkk.) atau None bila belum
    terpasang di container."""
    proj = Path(REMOTION_PROJECT_DIR)
    for cand in ("src/index.tsx", "src/index.ts", "src/index.jsx",
                 "src/index.js"):
        if (proj / cand).is_file():
            return str(proj / cand)
    return None


def _project_ready() -> bool:
    return bool(_find_entry()) and (Path(REMOTION_PROJECT_DIR) / "package.json").is_file()


# Kata contoh untuk check render (frame 45/90 = 1,5 dtk, kata aktif "red").
CHECK_SAMPLE_WORDS = [
    {"w": "Look,", "start": 0.5, "end": 1.1},
    {"w": "a", "start": 1.1, "end": 1.3},
    {"w": "red", "start": 1.3, "end": 1.7},
    {"w": "balloon!", "start": 1.7, "end": 2.4},
]
CHECK_DURATION_S = 3.0
CHECK_FRAME = 45


def _fonts_present() -> tuple[bool, str]:
    """fc-list: font kanon Fredoka + Baloo 2 harus terpasang di image.
    Kembalikan (ok, detail)."""
    try:
        result = subprocess.run(
            ["fc-list", ":family"], capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        return False, "fontconfig (fc-list) tidak ditemukan di container"
    except Exception as e:
        return False, f"fc-list gagal: {e}"
    fams = (result.stdout or "").lower()
    missing = [f for f in ("fredoka", "baloo 2") if f not in fams]
    if missing:
        return False, ("font kanon belum terpasang: "
                       + ", ".join(missing) + " tidak ada di fc-list")
    return True, "font kanon Fredoka + Baloo 2 terpasang"


def check_remotion_render(timeout: int = 300) -> tuple[bool, str]:
    """Render still NYATA 1 frame KaraokeShort (kata contoh, frame 45/90)
    + 1 frame KaraokeLongform (horizontal, 1280x720). Dipakai endpoint
    GET /api/tools/{id}/check untuk Remotion — supaya status 'available'
    berarti render benar-benar jalan, bukan sekadar Node terpasang.
    Kembalikan (ok, detail)."""
    if not _project_ready():
        return False, (
            "proyek Remotion belum terpasang di container "
            f"(REMOTION_PROJECT_DIR={REMOTION_PROJECT_DIR} tidak berisi "
            f"proyek Remotion)")
    fonts_ok, fonts_detail = _fonts_present()
    if not fonts_ok:
        return False, fonts_detail
    tmp = Path(tempfile.mkdtemp(prefix="remotion-check-"))
    try:
        props_file = tmp / "props.json"
        props_file.write_text(json.dumps(
            {"words": CHECK_SAMPLE_WORDS, "durationSec": CHECK_DURATION_S,
             "fps": 30, "width": 720, "height": 1280}), encoding="utf-8")
        out = tmp / "still.png"
        t0 = time.monotonic()
        result = subprocess.run(
            ["npx", "remotion", "still", _find_entry(),
             REMOTION_KARAOKE_COMP, str(out), f"--frame={CHECK_FRAME}",
             "--props", str(props_file), "--overwrite"],
            capture_output=True, text=True, timeout=timeout,
            cwd=str(Path(REMOTION_PROJECT_DIR)))
        dur = time.monotonic() - t0
        if (result.returncode != 0 or not out.is_file()
                or out.stat().st_size == 0):
            return False, ("render still KaraokeShort gagal: "
                           + ((result.stderr or result.stdout or "")
                              .strip()[:300]))
        detail_short = (
            f"render still KaraokeShort 1 frame berhasil dalam {dur:.0f} dtk "
            f"(frame {CHECK_FRAME}/90, {out.stat().st_size // 1024} KB PNG, "
            f"font Fredoka + Baloo 2 terpasang)")
        # 5 Des 2026 — long-form: cek juga komposisi horizontal.
        props_lf = tmp / "props-lf.json"
        props_lf.write_text(json.dumps(
            {"words": CHECK_SAMPLE_WORDS, "durationSec": CHECK_DURATION_S,
             "fps": 15, "width": 1280, "height": 720}), encoding="utf-8")
        out_lf = tmp / "still-lf.png"
        t0 = time.monotonic()
        result_lf = subprocess.run(
            ["npx", "remotion", "still", _find_entry(),
             REMOTION_KARAOKE_LONGFORM_COMP, str(out_lf), "--frame=22",
             "--props", str(props_lf), "--overwrite"],
            capture_output=True, text=True, timeout=timeout,
            cwd=str(Path(REMOTION_PROJECT_DIR)))
        dur_lf = time.monotonic() - t0
        if (result_lf.returncode != 0 or not out_lf.is_file()
                or out_lf.stat().st_size == 0):
            return False, (detail_short + "; render still KaraokeLongform "
                           "gagal: "
                           + ((result_lf.stderr or result_lf.stdout or "")
                              .strip()[:300]))
        return True, (
            detail_short + f"; render still KaraokeLongform 1 frame berhasil "
            f"dalam {dur_lf:.0f} dtk (frame 22/45, "
            f"{out_lf.stat().st_size // 1024} KB PNG, 1280x720)")
    except subprocess.TimeoutExpired:
        return False, (f"render still KaraokeShort timeout setelah "
                       f"{timeout} dtk")
    except FileNotFoundError:
        return False, "perintah 'npx' tidak ditemukan di container"
    except Exception as e:
        return False, f"render still KaraokeShort gagal: {e}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def render_karaoke_overlay(words: list[dict], duration_s: float,
                           out_path: str | Path,
                           comp: str | None = None,
                           width: int = 720, height: int = 1280,
                           fps: int = 30) -> Path:
    """Render lapisan teks karaoke via Remotion (transparan, ProRes 4444).
    Proyek Remotion dicari di REMOTION_PROJECT_DIR; komposisi default
    REMOTION_KARAOKE_COMP (KaraokeShort, vertikal 720x1280). Long-form
    memakai comp=REMOTION_KARAOKE_LONGFORM_COMP (KaraokeLongform,
    horizontal 1280x720 @ 15fps — render 1280x720 lalu di-upscale
    ffmpeg saat burn; JANGAN render vertikal untuk video landscape).
    Raise KaraokeSkipped bila proyek belum terpasang di container /
    render gagal.
    Dua flag WAJIB di perintah render (terbukti 4 Des 2026 — tanpa keduanya
    alpha hilang): --image-format png (config proyek memakai jpeg) dan
    --prores-profile 4444 (default Remotion adalah profil HQ/apch yang
    membuang alpha)."""
    out_path = Path(out_path)
    comp = comp or REMOTION_KARAOKE_COMP
    entry = _find_entry()
    if not entry or not (Path(REMOTION_PROJECT_DIR) / "package.json").is_file():
        raise vo_mod.KaraokeSkipped(
            f"proyek Remotion belum terpasang di container "
            f"(REMOTION_PROJECT_DIR={REMOTION_PROJECT_DIR} tidak berisi "
            f"proyek Remotion) — karaoke butuh proyek Remotion di image")
    props_file = Path(chat_uploads_dir()) / f"karaoke-props-{uuid.uuid4().hex}.json"
    props_file.parent.mkdir(parents=True, exist_ok=True)
    with open(props_file, "w", encoding="utf-8") as f:
        json.dump({"words": words, "durationSec": duration_s,
                   "fps": fps, "width": width, "height": height}, f)
    try:
        result = subprocess.run(
            ["npx", "remotion", "render", entry, comp,
             str(out_path), "--codec", "prores",
             "--pixel-format", "yuva444p10le",
             "--image-format", "png", "--prores-profile", "4444",
             "--overwrite", "--props", str(props_file)],
            capture_output=True, text=True, timeout=900,
            cwd=str(Path(REMOTION_PROJECT_DIR)))
    finally:
        props_file.unlink(missing_ok=True)
    if result.returncode != 0 or not out_path.is_file():
        raise vo_mod.KaraokeSkipped(
            "render Remotion gagal: "
            f"{((result.stderr or result.stdout or '').strip()[:300])}")
    return out_path


def burn_karaoke(video_path: str, overlay_path: str, vo_path: str,
                 out_path: str | Path, shortest: bool = False) -> Path:
    """Tempel lapisan teks ke klip + mux audio VO (ffmpeg). Bila klip
    sudah punya audio, audio klip diturunkan (music bed) dan dicampur
    dengan VO; bila klip bisu, VO jadi satu-satunya audio. Lapisan
    overlay di-scale ke ukuran video bila berbeda (karaoke long-form
    di-render 1280x720 lalu di-upscale ke 1920x1080). Verifikasi
    audibilitas hasil akhir (> -60 dB) — gagal = KaraokeSkipped, klip
    asli tetap dipakai. shortest=True: output dipotong di stream
    terpendek (dipakai long-form supaya VO lebih panjang dari video
    tidak membuat ekor diam)."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    probe = _probe(video_path)
    overlay_probe = _probe(overlay_path)
    v_w, v_h = probe.get("width"), probe.get("height")
    o_w, o_h = overlay_probe.get("width"), overlay_probe.get("height")
    if v_w and v_h and o_w and o_h and (o_w != v_w or o_h != v_h):
        ov_filter = f"[1:v]scale={v_w}:{v_h}[ov];[0:v][ov]overlay=0:0:format=yuv420[v]"
    else:
        ov_filter = "[0:v][1:v]overlay=0:0:format=yuv420[v]"
    if probe.get("has_audio"):
        fc = (ov_filter + ";"
              "[0:a]volume=0.25[a0];[2:a]volume=1.0[a1];"
              "[a0][a1]amix=inputs=2:duration=first:dropout_transition=0[a]")
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video_path),
               "-i", str(overlay_path), "-i", str(vo_path),
               "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
               "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", "-c:a", "aac"]
    else:
        fc = ov_filter
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(video_path),
               "-i", str(overlay_path), "-i", str(vo_path),
               "-filter_complex", fc, "-map", "[v]", "-map", "2:a",
               "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", "-c:a", "aac"]
    if shortest:
        cmd.append("-shortest")
    cmd.append(str(out_path))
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


# ---------------------------------------------------------------- long-form
def run_karaoke_for_longform(project_id: int, video_path: str) -> dict:
    """Orkestrasi karaoke untuk satu EPISODE long-form (5 Des 2026).
    Kembalikan {"applied": bool, "path": str|None, "reason": str}.
    TIDAK PERNAH raise — semua kegagalan adalah skip dengan alasan
    (episode publish dengan VO tanpa karaoke).

    Berbeda dari Shorts:
    - VO dicari scope "longform" (vo-longform-*.mp3 / memory lf_vo_file).
    - Render komposisi KaraokeLongform, 1280x720 @ 15fps, lalu burn
      meng-upscale overlay ke ukuran video.
    - Bila video lebih panjang dari LONGFORM_KARAOKE_MAX_SECONDS,
      karaoke DILEWATI duluan (render penuh akan melebihi anggaran
      tick) — episode tetap publish dengan VO. Angka ini harus diukur
      ulang di run nyata pertama; jangan menaikkan tanpa data.
    - VO boleh lebih panjang dari video sampai
      LONGFORM_VO_TOLERANCE_S; burn memakai -shortest supaya tidak ada
      ekor diam (kata di luar durasi video terpotong).
    """
    from .longform import (LONGFORM_KARAOKE_FPS, LONGFORM_KARAOKE_HEIGHT,
                           LONGFORM_KARAOKE_MAX_SECONDS,
                           LONGFORM_KARAOKE_WIDTH, LONGFORM_VO_TOLERANCE_S)
    vo_path = latest_vo_file(project_id, scope="longform")
    if not vo_path:
        return {"applied": False, "path": None,
                "reason": "tidak ada file VO long-form — episode publish "
                          "tanpa karaoke (VO belum dibuat/dipasang; lampirkan "
                          "vo-longform-YYYY-MM-DD.mp3 ke chatroom project)"}
    video_probe = _probe(video_path)
    vo_probe = _probe(vo_path)
    v_dur = video_probe.get("duration")
    a_dur = vo_probe.get("duration")
    if v_dur and v_dur > LONGFORM_KARAOKE_MAX_SECONDS:
        return {"applied": False, "path": None,
                "reason": f"episode {v_dur:.0f} dtk — karaoke long-form "
                          f"dilewati (batas render {LONGFORM_KARAOKE_MAX_SECONDS:.0f} "
                          f"dtk; episode publish dengan VO)"}
    if v_dur and a_dur and a_dur > v_dur + LONGFORM_VO_TOLERANCE_S:
        return {"applied": False, "path": None,
                "reason": f"VO ({a_dur:.1f} dtk) lebih panjang dari episode "
                          f"({v_dur:.1f} dtk) — karaoke dilewati supaya kata "
                          f"tidak terpotong"}
    uploads = Path(chat_uploads_dir())
    uploads.mkdir(parents=True, exist_ok=True)
    overlay = uploads / f"karaoke-lf-overlay-{uuid.uuid4().hex}.mov"
    final = uploads / f"longform-karaoke-{uuid.uuid4().hex}.mp4"
    try:
        words = transcribe_words(vo_path)
        render_karaoke_overlay(
            words, v_dur or a_dur or 10.0, overlay,
            comp=REMOTION_KARAOKE_LONGFORM_COMP,
            width=LONGFORM_KARAOKE_WIDTH, height=LONGFORM_KARAOKE_HEIGHT,
            fps=LONGFORM_KARAOKE_FPS)
        burn_karaoke(video_path, overlay, vo_path, final, shortest=True)
    except vo_mod.KaraokeSkipped as e:
        overlay.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
        return {"applied": False, "path": None, "reason": str(e)}
    except Exception as e:
        overlay.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
        return {"applied": False, "path": None,
                "reason": f"langkah karaoke long-form gagal: {e}"}
    finally:
        overlay.unlink(missing_ok=True)
    return {"applied": True, "path": str(final),
            "reason": f"karaoke long-form diterapkan ({len(words)} kata, "
                      f"VO {vo_path})"}
