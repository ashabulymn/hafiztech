"""Otomatisasi LONG-FORM HAFIZTECH (5 Des 2026 — perintah owner 01:50 WIB:
"lanjut sampai bisa benar2 otomatis untuk garap dan upload video, bukan
lagi hanya shorts").

Rantai long-form: jadwal long-form due -> riset -> naskah multi-scene
(JSON) -> QC teks -> VO per scene -> video per scene (16:9 landscape) ->
RAKITAN ffmpeg (gabung klip + mux VO) -> karaoke horizontal (best-effort)
-> GATE publish -> upload YouTube (watch URL, unlisted, Made for Kids
bila niche Kids).

Batas yang JUJUR dan EKSPLISIT (dicatat di BUILD-REPORT):
- Maks LONGFORM_MAX_SCENES scene per episode (S1E1 punya 35 scene —
  rantai pertama ini sengaja dibatasi supaya satu run selesai dalam
  waktu yang wajar; scene selebihnya dipotong dengan catatan di Log).
- Tiap klip scene ~10 detik (backend muse-video mengembalikan 10 dtk
  walau diminta lebih lama) — episode 12 scene ≈ 2 menit.
- QC FRAME OTOMATIS (gading/kaki/loop) TIDAK ADA di sini. Yang ada
  hanyalah pemeriksaan murah yang nyata: durasi, stream audio/video,
  frame hitam (blackdetect) + frame beku (freezedetect), dan audibilitas
  VO (volumedetect > -60 dB). QC frame (gading/kaki/loop) TETAP BUTUH
  mata manusia — rantai ini best-effort dan tidak boleh diklaim setara
  QC manual S1E1.
- Render karaoke Remotion di container kecil lambat: karaoke long-form
  di-render 1280x720 @ 15fps (lalu di-upscale ffmpeg saat burn) dan
  DILEWATI bila durasi video > LONGFORM_KARAOKE_MAX_SECONDS — episode
  tetap ter-publish dengan VO. Angka ini akan diukur ulang di run nyata
  pertama; jangan menaikkan tanpa data.
- Thumbnail TIDAK masuk fase 1.
- Sintesis VO di container tetap belum ada (tool id 7 unavailable) —
  VO long-form juga butuh file VO dari luar (`vo-longform-YYYY-MM-DD.mp3`
  di chatroom project), sama seperti Shorts.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import uuid
from pathlib import Path

# Batas scene per episode (fase 1 — lihat docstring di atas).
LONGFORM_MAX_SCENES = 12
# Jumlah scene per panggilan model (5 Des 2026, 23:32 WIB): muse-spark
# via muse2api TERBUKTI bisa 5 scene (2.265 karakter JSON valid) tapi
# GAGAL pada 12 scene sekaligus (hanya baris Judul yang kembali) —
# naskah long-form HARUS dibuat per batch kecil lalu digabung; jangan
# pernah minta 12 scene dalam satu panggilan model.
LONGFORM_SCENES_PER_CALL = 5


def batch_ranges(total: int = LONGFORM_MAX_SCENES,
                 per_call: int = LONGFORM_SCENES_PER_CALL) -> list[tuple[int, int]]:
    """Rentang nomor scene per batch: [(1, 5), (6, 10), (11, 12)] untuk
    total 12 scene @ 5 scene per panggilan."""
    return [(s, min(s + per_call - 1, total))
            for s in range(1, total + 1, per_call)]
# Dimensi video long-form (landscape 16:9).
LONGFORM_WIDTH = 1920
LONGFORM_HEIGHT = 1080
# Karaoke long-form: render 1280x720 @ 15fps (lalu upscale saat burn)
# supaya masih muat di anggaran tick (~10 menit). Bila video lebih
# panjang dari ini, karaoke dilewati dengan alasan jujur — episode
# tetap publish dengan VO.
LONGFORM_KARAOKE_WIDTH = 1280
LONGFORM_KARAOKE_HEIGHT = 720
LONGFORM_KARAOKE_FPS = 15
LONGFORM_KARAOKE_MAX_SECONDS = 30.0
# Toleransi VO lebih panjang dari video (karaoke tetap diterapkan bila
# selisihnya masih dalam batas ini; kata di luar durasi video terpotong).
LONGFORM_VO_TOLERANCE_S = 10.0

LONGFORM_PUBLISH_TASK_PREFIX = "Publish Long-form "

# Ambang QC klip (murah, nyata — lihat docstring): klip yang gagal
# salah satu ambang keras ini DIBUANG dari rakitan dengan catatan Log.
CLIP_MIN_DURATION_S = 1.0
CLIP_MAX_BLACK_FRACTION = 0.5
CLIP_MAX_FREEZE_FRACTION = 0.5


def longform_enabled() -> bool:
    """Rantai long-form aktif bila env HAFIZTECH_LONGFORM_ENABLED=1.
    Default MATI supaya run Sabtu 5 Des 19:00 WIB masih memakai jalur
    lama (posted=False); dinyalakan sebelum run Selasa 8 Des 19:00 WIB
    (tambah env di Dokploy + redeploy)."""
    return os.environ.get("HAFIZTECH_LONGFORM_ENABLED", "0") == "1"


def is_longform_task(task: dict) -> bool:
    """True bila task adalah task long-form (judul mengandung 'long-form',
    case-insensitive)."""
    return "long-form" in (task.get("title") or "").lower()


def longform_date(task: dict) -> str | None:
    """Tanggal ISO (YYYY-MM-DD) dari judul task long-form, atau None."""
    m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", task.get("title") or "")
    return m.group(1) if m else None


def is_longform_scene_task(task: dict) -> bool:
    """True bila task adalah task video satu scene long-form
    ('Video Long-form YYYY-MM-DD Scene NN')."""
    title = (task.get("title") or "")
    return bool(re.search(
        r"long-form \d{4}-\d{2}-\d{2} scene \d+", title, re.IGNORECASE))


def scene_number(task: dict) -> int | None:
    """Nomor scene dari judul task video scene, atau None."""
    m = re.search(r"scene (\d+)", task.get("title") or "", re.IGNORECASE)
    return int(m.group(1)) if m else None


def lf_vo_script_filename(run_date: str) -> str:
    """Nama file skrip VO long-form (berbeda dari Shorts supaya tidak
    tertukar di hari yang sama)."""
    return f"vo-script-longform-{run_date}.md"


def lf_vo_audio_filename(run_date: str) -> str:
    """Nama file audio VO long-form yang dicari pipeline di chatroom
    project (jalur 'dipasang belakangan')."""
    return f"vo-longform-{run_date}.mp3"


# ------------------------------------------------------------------ scene
def parse_scenes(draft: str) -> list[dict]:
    """Pecah draft naskah long-form menjadi daftar scene.

    Format yang diterima (ditulis agen naskah): blok ```json dengan
    {"scenes": [{n, prompt, narration, speaker?, duration_s?}]} atau
    daftar JSON mentah [...]. Tiap scene butuh 'prompt' (prompt video)
    dan 'narration' (teks yang dibacakan) yang tidak kosong.
    Normalisasi: n berurutan dari 1, speaker default "Narrator",
    duration_s default 10. Kembalikan [] bila tidak ada scene valid
    (bukan exception — pemanggil yang memutuskan: task pending).
    """
    text = draft or ""
    candidates: list[str] = []
    for m in re.finditer(r"```(?:json)?\s*(.*?)```", text, re.DOTALL | re.IGNORECASE):
        candidates.append(m.group(1).strip())
    # JSON mentah tanpa fence: objek { ... } atau list [ ... ] pertama
    # yang bisa di-parse.
    brace = text.find("{")
    bracket = text.find("[")
    if brace == -1 or (0 <= bracket < brace):
        start, open_c, close_c = bracket, "[", "]"
    else:
        start, open_c, close_c = brace, "{", "}"
    if start >= 0:
        candidates.append(text[start:text.rfind(close_c) + 1])
    for cand in candidates:
        try:
            data = json.loads(cand)
        except Exception:
            continue
        items = data.get("scenes") if isinstance(data, dict) else data
        if not isinstance(items, list):
            continue
        scenes: list[dict] = []
        for i, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            prompt = (item.get("prompt") or "").strip()
            narration = (item.get("narration") or "").strip()
            if not prompt or not narration:
                continue
            try:
                duration_s = float(item.get("duration_s") or 10)
            except (TypeError, ValueError):
                duration_s = 10.0
            scenes.append({
                "n": int(item.get("n") or i),
                "prompt": prompt,
                "narration": narration,
                "speaker": (item.get("speaker") or "Narrator").strip() or "Narrator",
                "duration_s": max(1.0, min(60.0, duration_s)),
            })
        if scenes:
            scenes.sort(key=lambda s: s["n"])
            for i, s in enumerate(scenes, start=1):
                s["n"] = i
            return scenes
    return []


def build_lf_vo_script_md(lines: list[dict], run_date: str,
                          project_name: str) -> str:
    """Skrip VO long-form yang bisa dibaca manusia (cerminan
    vo.build_vo_script_md, tapi footer-nya menyebut jalur long-form:
    audio dipasang sebagai vo-longform-YYYY-MM-DD.mp3)."""
    from .vo import SPEEDS, VOICES
    out = [f"# Skrip VO Long-form — {project_name} — {run_date}",
           "",
           "Satu suara per karakter, selalu (VOICE_BIBLE.md v1.4 — ID TERKUNCI).",
           "Teks di bawah ini SUDAH ternormalisasi (angka dieja, tanpa stage",
           "direction) — sintesis apa adanya, jangan diubah lagi.",
           ""]
    for i, line in enumerate(lines, start=1):
        voice_id = VOICES.get(line["speaker"], "?")
        speed = SPEEDS.get(line["speaker"], 65)
        out.append(f"{i:02d}. **{line['speaker']}** (`{voice_id}`, speed {speed}): "
                   f"{line['text']}")
    out += [
        "",
        "## Cara memasang audio VO long-form",
        "",
        "1. Sintesis tiap baris di atas dengan voice ID + speed yang tertulis",
        "   (di VM agent: `/opt/hatch/bin/tts synthesize-script` atau per baris",
        "   `tts speak`; verifikasi §8: field `\"voice\"` di stdout JSON harus",
        "   sama dengan ID yang diminta — jangan percaya exit code 0).",
        "2. Gabung berurutan jadi satu file mp3 (ffmpeg concat), lalu verifikasi",
        "   audibilitas: `volumedetect` mean_volume harus > -60 dB.",
        f"3. Simpan sebagai `vo-longform-{run_date}.mp3` dan lampirkan ke chatroom project",
        "   ini. Pipeline long-form akan memakainya untuk karaoke sebelum publish",
        "   (bila VO dipasang sesudah episode ter-posting, karaoke berlaku untuk",
        "   episode berikutnya).",
        "4. JANGAN memakai nada placeholder sebagai VO — itu bukan suara karakter.",
        "",
    ]
    return "\n".join(out)


# ------------------------------------------------------------------ probe/QC
def probe_clip(path: str | Path) -> dict:
    """ffprobe: durasi + lebar/tinggi + ada/tidaknya stream audio/video.
    Gagal -> {} (pemanggil memperlakukannya sebagai klip rusak)."""
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format=duration:stream=codec_type,width,height",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=60)
        data = json.loads(result.stdout or "{}")
    except Exception:
        return {}
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    try:
        duration = float((data.get("format") or {}).get("duration") or 0) or None
    except (TypeError, ValueError):
        duration = None
    return {
        "duration": duration,
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
        "has_video": video is not None,
        "width": (video or {}).get("width"),
        "height": (video or {}).get("height"),
    }


def check_clip(path: str | Path) -> dict:
    """QC murah yang NYATA untuk satu klip scene: durasi, stream,
    frame hitam (blackdetect) + frame beku (freezedetect). Kembalikan
    {"ok": bool, "hard_fail": bool, "reason": str, "warnings": [...],
    "duration": float|None, "black_s": float, "freeze_s": float}.
    hard_fail=True -> klip DIBUANG dari rakitan. QC frame (gading/kaki/
    loop) TIDAK diperiksa di sini — tetap butuh mata manusia."""
    info = probe_clip(path)
    duration = info.get("duration")
    black_s = 0.0
    freeze_s = 0.0
    warnings: list[str] = []
    if not info.get("has_video"):
        return {"ok": False, "hard_fail": True,
                "reason": "tidak ada stream video", "warnings": [],
                "duration": duration, "black_s": 0.0, "freeze_s": 0.0}
    if not duration or duration < CLIP_MIN_DURATION_S:
        return {"ok": False, "hard_fail": True,
                "reason": f"durasi {duration} dtk (< {CLIP_MIN_DURATION_S} dtk)",
                "warnings": [], "duration": duration,
                "black_s": 0.0, "freeze_s": 0.0}
    try:
        result = subprocess.run(
            ["ffmpeg", "-v", "info", "-i", str(path),
             "-vf", "blackdetect=d=0.5:pix_th=0.10,freezedetect=n=0.003:d=0.5",
             "-f", "null", "-"],
            capture_output=True, text=True, timeout=300)
        err = result.stderr or ""
        for m in re.finditer(r"black_duration:([0-9.]+)", err):
            black_s += float(m.group(1))
        for m in re.finditer(r"freeze_duration:([0-9.]+)", err):
            freeze_s += float(m.group(1))
        # freezedetect TIDAK pernah menutup freeze yang berjalan sampai
        # akhir klip (hanya ada freeze_start, tanpa freeze_end/duration)
        # — freeze yang tak tertutup dihitung sampai durasi klip.
        starts = [float(m.group(1)) for m in
                  re.finditer(r"freeze_start:\s*([0-9.]+)", err)]
        ends = [float(m.group(1)) for m in
                re.finditer(r"freeze_end:\s*([0-9.]+)", err)]
        unmatched = len(starts) - len(ends)
        if unmatched > 0:
            freeze_s += sum(duration - s for s in starts[-unmatched:])
    except Exception:
        warnings.append("blackdetect/freezedetect tidak bisa jalan — klip dipakai tanpa cek hitam/beku")
    if black_s > CLIP_MAX_BLACK_FRACTION * duration:
        return {"ok": False, "hard_fail": True,
                "reason": f"frame hitam {black_s:.1f} dtk dari {duration:.1f} dtk "
                          f"(> {int(CLIP_MAX_BLACK_FRACTION * 100)}%)",
                "warnings": warnings, "duration": duration,
                "black_s": black_s, "freeze_s": freeze_s}
    if freeze_s > CLIP_MAX_FREEZE_FRACTION * duration:
        return {"ok": False, "hard_fail": True,
                "reason": f"frame beku {freeze_s:.1f} dtk dari {duration:.1f} dtk "
                          f"(> {int(CLIP_MAX_FREEZE_FRACTION * 100)}%)",
                "warnings": warnings, "duration": duration,
                "black_s": black_s, "freeze_s": freeze_s}
    if black_s > 1.0:
        warnings.append(f"frame hitam {black_s:.1f} dtk")
    if freeze_s > 1.0:
        warnings.append(f"frame beku {freeze_s:.1f} dtk")
    if not info.get("has_audio"):
        warnings.append("klip tanpa audio (normal untuk klip muse-video)")
    return {"ok": True, "hard_fail": False, "reason": "",
            "warnings": warnings, "duration": duration,
            "black_s": black_s, "freeze_s": freeze_s}


# ------------------------------------------------------------------ rakitan
def _ffmpeg(args: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(["ffmpeg", "-y", "-v", "error"] + args,
                          capture_output=True, text=True, timeout=timeout)


def concat_clips(paths: list[str | Path], out_path: str | Path) -> Path:
    """Gabung klip berurutan jadi satu video (concat demuxer + re-encode
    ke 1920x1080@30fps yuv420p — menormalkan resolusi/fps klip yang
    mungkin berbeda; TANPA crossfade, TANPA zoom, TANPA gambar diam —
    hanya klip video asli)."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    list_file = out_path.with_suffix(".txt")
    with open(list_file, "w", encoding="utf-8") as f:
        for p in paths:
            safe = str(p).replace("'", "'\\''")
            f.write(f"file '{safe}'\n")
    try:
        result = _ffmpeg([
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-vf", ("scale=1920:1080:force_original_aspect_ratio=decrease,"
                    "pad=1920:1080:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p"),
            "-c:v", "libx264", "-preset", "veryfast",
            "-movflags", "+faststart", str(out_path)], timeout=900)
    finally:
        list_file.unlink(missing_ok=True)
    if result.returncode != 0 or not out_path.is_file():
        raise RuntimeError(
            f"ffmpeg concat gagal: {(result.stderr or '').strip()[:300]}")
    return out_path


def mux_vo(video_path: str | Path, vo_path: str | Path,
           out_path: str | Path) -> Path:
    """Tempel audio VO ke video hasil concat. Bila video sudah punya
    audio, audio video diturunkan (0.25) dan dicampur VO (1.0); bila
    bisu, VO jadi satu-satunya audio. Output dipotong di durasi video
    (-shortest) supaya tidak ada ekor audio dengan frame terakhir yang
    diam."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    info = probe_clip(video_path)
    if info.get("has_audio"):
        fc = ("[0:a]volume=0.25[a0];[1:a]volume=1.0[a1];"
              "[a0][a1]amix=inputs=2:duration=first:dropout_transition=0[a]")
        args = ["-i", str(video_path), "-i", str(vo_path),
                "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
                "-c:v", "copy", "-c:a", "aac", "-shortest", str(out_path)]
    else:
        args = ["-i", str(video_path), "-i", str(vo_path),
                "-map", "0:v", "-map", "1:a",
                "-c:v", "copy", "-c:a", "aac", "-shortest", str(out_path)]
    result = _ffmpeg(args, timeout=600)
    if result.returncode != 0 or not out_path.is_file():
        raise RuntimeError(
            f"ffmpeg mux VO gagal: {(result.stderr or '').strip()[:300]}")
    return out_path


def assemble_episode(clip_paths: list[str | Path], vo_path: str | Path | None,
                     out_path: str | Path) -> dict:
    """Rakit episode: concat klip -> mux VO (bila ada) -> verifikasi
    akhir. Kembalikan {"path", "duration", "notes": [...]}.
    Raise RuntimeError bila concat/mux gagal, atau bila VO dipasang tapi
    hasil akhirnya tidak lolos audibilitas (> -60 dB) — video bisu yang
    seharusnya bernarasi JANGAN di-publish diam-diam."""
    from . import vo as vo_mod
    out_path = Path(out_path)
    notes: list[str] = []
    if not clip_paths:
        raise RuntimeError("tidak ada klip untuk dirakit")
    tmp = out_path.with_name(out_path.stem + "-concat" + out_path.suffix)
    try:
        concat_clips(clip_paths, tmp)
        final = tmp
        if vo_path:
            muxed = out_path.with_name(out_path.stem + "-muxed" + out_path.suffix)
            mux_vo(tmp, vo_path, muxed)
            final = muxed
            ok, mean, detail = vo_mod.verify_audibility(final)
            if not ok:
                raise RuntimeError(
                    f"hasil rakitan tidak lolos audibilitas ({detail}) — VO "
                    "dipasang tapi hasil akhirnya tidak terdengar")
            notes.append(f"VO dimux, audibilitas akhir mean {mean} dB")
        else:
            notes.append("tanpa VO — episode bisu (VO belum dibuat/dipasang)")
        if final != out_path:
            final.replace(out_path)
        info = probe_clip(out_path)
        if not info.get("has_video") or not info.get("duration"):
            raise RuntimeError("hasil rakitan tidak punya stream video/durasi")
        return {"path": str(out_path), "duration": info["duration"],
                "notes": notes}
    finally:
        for p in (tmp,):
            try:
                if p.is_file() and p != out_path:
                    p.unlink(missing_ok=True)
            except Exception:
                pass
