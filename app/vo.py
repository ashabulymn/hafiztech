"""VO (Voice-Over) untuk pipeline Shorts HAFIZTECH (4 Des 2026).

Sumber kebenaran suara: ``~/workspace/youtube-kids-office/bibles/VOICE_BIBLE.md``
v1.4 + ``automation/voice.py`` (port setia: VOICES, SPEEDS, normalize_text,
aturan verifikasi §8). Satu-satunya yang TIDAK dipindah dari voice.py adalah
pemanggilan TTS-nya — alasannya di bawah.

KENAPA TIDAK ADA SINTESIS DI SINI (temuan investigasi 4 Des 2026):
- ``/opt/hatch/bin/tts`` (Meta Shortwave API) adalah biner ELF x86-64 dan
  HANYA punya CLI (``speak`` / ``synthesize-script``); tidak ada endpoint
  HTTP yang terdokumentasi di voice.py, config, atau skill spoken-audio
  (skill itu menyebut layanan HTTP internal + ``shortwave_id`` diagnostik,
  tapi TANPA URL — memanggilnya langsung butuh reverse-engineering biner,
  yang tidak dilakukan). Biner itu tidak bisa jalan di container HAFIZTECH
  (host Dokploy ARM64).
- muse2api TIDAK punya model TTS/audio yang terdokumentasi: tidak ada
  ``/v1/audio/speech`` di app.py muse2api-1.6.12, dan nama model yang
  terdokumentasi hanya muse-spark / muse-image / muse-video. Daftar model
  live tidak bisa dibaca tanpa API key (401 tanpa key).
- Jadi hari ini TIDAK ADA provider TTS di dalam container. ``synthesize_vo_line``
  di bawah adalah HOOK yang jujur melempar ``NoTTSProviderError`` — pipeline
  TIDAK PERNAH memblokir publish karenanya: VO task tetap selesai dengan
  skrip VO tersimpan (speaker + voice ID + teks ternormalisasi) supaya
  audionya bisa dibuat di luar (mis. di VM agent yang punya ``tts``) dan
  dipasang belakangan sebagai ``vo-YYYY-MM-DD.mp3`` di chatroom project.

Bila suatu hari ada provider (endpoint HTTP Shortwave, atau model audio di
muse2api), isi hook itu dengan implementasi provider tersebut — dan JANGAN
lupa verifikasi §8 (field ``"voice"`` di stdout JSON harus sama dengan ID
yang diminta, tanpa pesan fallback di stderr; substitusi = gagal, output
dihapus). JANGAN PERNAH memakai ``placeholder_tone`` sebagai VO palsu.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

# ---------------------------------------------------------------------------
# Cast — VOICE_BIBLE.md §1-7 (LOCKED 27 Nov 2026, owner "Acc, semua").
# ID terkunci TIDAK PERNAH berubah tanpa persetujuan CEO + re-render.
# ---------------------------------------------------------------------------
VOICES: dict[str, str] = {
    "Narrator": "avocado_v2:MAI_03",      # Helio — storyteller dewasa
    "Domang": "avocado_v2:vdc_NOID72",    # Nervy Windsock — anak 4 thn
    "Seroja": "avocado_v2:qvd_03323",     # Zany Bauble — bayi perempuan
    "Harmoni": "avocado_v2:qvd_03988",    # Debonair Bracelet — anak 8 thn
    "Tesso": "avocado_v2:History",        # Learned Globe — pemuda 18 thn
    "Ria": "avocado_v2:vd3_qvd_04433",    # Calming Shawl — ibu 55 thn
    "Lisa": "avocado_v2:qvd_04170",       # Homey Slipper — bibi 45 thn
    "Imbo": "avocado_v2:vd3_qvd_00052",   # Sprightly Sprinkler — 15 thn
    "Ganesha": "avocado_v2:qvd_04804",    # Fizzy Bicycle — bayi laki-laki
}

# Per-character TTS speed (persen; 100 = default service). Kalibrasi
# 27 Nov 2026: speed 100 ~190 wpm, jauh di atas jangkar ~125 wpm.
SPEEDS: dict[str, int] = {
    "Narrator": 65, "Domang": 70, "Seroja": 60, "Harmoni": 65, "Tesso": 65,
    "Ria": 80, "Lisa": 80, "Imbo": 65, "Ganesha": 45,
}

# TIDAK ADA — service diam-diam mengganti semuanya dengan MAI_03
# (Narrator). Jangan pernah dipakai; verifikasi §8 menangkapnya.
FORBIDDEN_VOICES = {
    "avocado_v2:MAI_02", "avocado_v2:MAI_04",
    "avocado_v2:MAI_05", "avocado_v2:MAI_06",
}

# Karakter pensiun — tidak pernah disuarakan walau disebut di naskah.
RETIRED_NAMES = {"Luna", "Pip", "Professor Bramble"}

# Kata khas Indonesia (VOICE_BIBLE.md): suara + speed KATA ini BERBEDA
# dari suara dialog (kecuali Ganesha yang memakai suaranya sendiri).
# Dicatat di sini supaya tidak tertukar; eksekutor VO memakai VOICES.
SIGNATURE_WORDS: dict[str, dict] = {
    "Domang": {"word": "Lihat!", "voice": "avocado_v2:vg_id_m28", "speed": 70},
    "Seroja": {"word": "Terima kasih!", "voice": "avocado_v2:vg_id_f33", "speed": 75},
    "Harmoni": {"word": "Ayo!", "voice": "avocado_v2:vg_id_m22", "speed": 65},
    "Tesso": {"word": "Maaf!", "voice": "avocado_v2:vg_id_m41", "speed": 65},
    "Ria": {"word": "Pelan-pelan.", "voice": "avocado_v2:vg_id_f32", "speed": 80},
    "Lisa": {"word": "Silakan!", "voice": "avocado_v2:vg_id_f25", "speed": 80},
    "Imbo": {"word": "Lagi!", "voice": "avocado_v2:vg_id_m31", "speed": 65},
    "Ganesha": {"word": "Dadah!", "voice": "avocado_v2:qvd_04804", "speed": 45},
}

# Ambang audibilitas (pelajaran QC 8 Okt 2026: cek keberadaan stream
# TIDAK cukup — -91 dB = sunyi digital). Dialog target -16 LUFS.
AUDIBILITY_MIN_DB = -60.0


class NoTTSProviderError(RuntimeError):
    """Tidak ada provider TTS yang terkonfigurasi di container ini."""


class KaraokeSkipped(RuntimeError):
    """Langkah karaoke dilewati dengan alasan jujur (bukan kegagalan)."""


# ---------------------------------------------------------------------------
# Normalisasi teks TTS (port setia automation/voice.py::normalize_text)
# ---------------------------------------------------------------------------
_ONES = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
    "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
    "sixteen", "seventeen", "eighteen", "nineteen",
]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty",
         "sixty", "seventy", "eighty", "ninety"]
_ORDINALS_1_19 = [
    "zeroth", "first", "second", "third", "fourth", "fifth", "sixth",
    "seventh", "eighth", "ninth", "tenth", "eleventh", "twelfth",
    "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
    "eighteenth", "nineteenth",
]
_TENS_ORDINAL = {"twenty": "twentieth", "thirty": "thirtieth",
                 "forty": "fortieth", "fifty": "fiftieth",
                 "sixty": "sixtieth", "seventy": "seventieth",
                 "eighty": "eightieth", "ninety": "ninetieth"}
ACRONYMS = {
    "TV": "T V", "DVD": "D V D", "CD": "C D", "USA": "U S A",
    "UK": "U K", "GPS": "G P S", "ABC": "A B C", "AM": "A M",
    "PM": "P M", "OK": "O K", "USB": "U S B", "WiFi": "WIFI",
}
_FRACTIONS = {
    "1/2": "one half", "1/3": "one third", "2/3": "two thirds",
    "1/4": "one quarter", "3/4": "three quarters",
}


def number_to_words(n: int) -> str:
    """Eja bilangan bulat 0-100 ('2' -> 'two', '42' -> 'forty-two')."""
    if not 0 <= n <= 100:
        raise ValueError(f"number_to_words only covers 0-100, got {n}")
    if n < 20:
        return _ONES[n]
    if n == 100:
        return "one hundred"
    tens, ones = divmod(n, 10)
    if ones == 0:
        return _TENS[tens]
    return f"{_TENS[tens]}-{_ONES[ones]}"


def ordinal_to_words(n: int) -> str:
    """Eja ordinal 1-100 ('1st' -> 'first', '21st' -> 'twenty-first')."""
    if not 1 <= n <= 100:
        raise ValueError(f"ordinal_to_words only covers 1-100, got {n}")
    if n < 20:
        return _ORDINALS_1_19[n]
    if n == 100:
        return "one hundredth"
    tens, ones = divmod(n, 10)
    if ones == 0:
        return _TENS_ORDINAL[_TENS[tens]]
    return f"{_TENS[tens]}-{_ORDINALS_1_19[ones]}"


def _spell_number_match(match: re.Match) -> str:
    n = int(match.group(1))
    return number_to_words(n) if 0 <= n <= 100 else match.group(0)


def _spell_ordinal_match(match: re.Match) -> str:
    n = int(match.group(1))
    return ordinal_to_words(n) if 1 <= n <= 100 else match.group(0)


def _spell_time_match(match: re.Match) -> str:
    hour, minute = int(match.group(1)), int(match.group(2))
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return match.group(0)
    hour_word = number_to_words(hour % 12 or 12)
    if minute == 0:
        return f"{hour_word} o'clock"
    if minute < 10:
        return f"{hour_word} oh {number_to_words(minute)}"
    return f"{hour_word} {number_to_words(minute)}"


def normalize_text(text: str) -> str:
    """Buat teks naskah aman untuk TTS (VOICE_BIBLE.md §2, §3, §5):
    buang stage direction, eja angka 0-100 / ordinal / jam / fraksi,
    eja akronim + kata ALL-CAPS lain, rapikan spasi."""
    if not text:
        return ""
    out = text
    out = re.sub(r"\[[^\]]*\]", " ", out)
    out = re.sub(r"\([^)]*\)", " ", out)
    out = re.sub(r"\*[^*]+\*", " ", out)
    for frac, words in _FRACTIONS.items():
        out = out.replace(frac, f" {words} ")
    out = re.sub(r"\b(\d{1,2}):(\d{2})\b", _spell_time_match, out)
    out = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", _spell_ordinal_match, out)
    out = re.sub(r"\b(\d+)\b", _spell_number_match, out)
    for acronym, spoken in ACRONYMS.items():
        out = re.sub(rf"\b{re.escape(acronym)}\b", spoken, out)
    out = re.sub(r"\b([A-Z]{2,5})\b", lambda m: " ".join(m.group(1)), out)
    out = re.sub(r"\s+", " ", out).strip()
    return out


# ---------------------------------------------------------------------------
# Pemetaan speaker -> voice ID terkunci
# ---------------------------------------------------------------------------
def voice_for_speaker(speaker: str) -> str:
    """Voice ID TERKUNCI untuk speaker; ValueError bila tidak dikenal,
    pensiun, atau ID-nya masuk daftar terlarang. Satu suara per karakter,
    selalu — tanpa substitusi 'yang mirip'."""
    name = (speaker or "").strip()
    if name in RETIRED_NAMES:
        raise ValueError(
            f"{name} adalah karakter pensiun — tidak pernah disuarakan "
            "(lihat VOICE_BIBLE.md)")
    voice_id = VOICES.get(name)
    if voice_id is None:
        raise ValueError(f"speaker tidak dikenal: {name!r}")
    if voice_id in FORBIDDEN_VOICES:
        raise ValueError(
            f"voice ID {voice_id} untuk {name} masuk daftar terlarang "
            "(MAI_02/04/05/06 tidak ada — service diam-diam mengganti "
            "dengan MAI_03)")
    return voice_id


def speed_for_speaker(speaker: str) -> int:
    """Speed TTS (persen) per karakter dari SPEEDS."""
    return SPEEDS.get((speaker or "").strip(), 65)


# ---------------------------------------------------------------------------
# Parsing baris narasi dari draft naskah
# ---------------------------------------------------------------------------
_KNOWN_SPEAKERS = set(VOICES) | {"Narrator"}


def parse_script_lines(draft: str) -> tuple[list[dict], list[str]]:
    """Pecah draft naskah menjadi baris VO: [{"speaker", "text", "raw"}].

    Aturan:
    - Baris 'Judul: ...' dilewati (bukan narasi).
    - 'Speaker: teks' dengan Speaker dikenal -> speaker itu.
    - Baris prosa tanpa prefix speaker -> Narrator.
    - 'X: teks' dengan X tidak dikenal -> seluruh baris jadi narasi
      Narrator + peringatan (teks tidak dibuang).
    - Speaker pensiun -> baris dibuang + peringatan.
    - Baris kosong / hanya stage direction / kosong sesudah normalisasi
      -> dibuang + peringatan.
    Kembalikan (lines, warnings). 'text' sudah ternormalisasi.
    """
    lines: list[dict] = []
    warnings: list[str] = []
    for raw in (draft or "").split("\n"):
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("judul:"):
            continue
        speaker = "Narrator"
        text = stripped
        m = re.match(r"^([A-Za-z][A-Za-z ]{1,20}):\s+(.+)$", stripped)
        if m:
            candidate, rest = m.group(1).strip(), m.group(2).strip()
            canonical = next(
                (k for k in _KNOWN_SPEAKERS if k.lower() == candidate.lower()),
                None)
            if canonical:
                speaker, text = canonical, rest
            elif candidate in RETIRED_NAMES:
                warnings.append(
                    f"baris '{stripped[:60]}' dibuang — {candidate} karakter pensiun")
                continue
            else:
                warnings.append(
                    f"speaker '{candidate}' tidak dikenal — baris dibaca sebagai Narrator")
                text = rest
        if speaker in RETIRED_NAMES:
            warnings.append(f"baris '{stripped[:60]}' dibuang — speaker pensiun")
            continue
        normalized = normalize_text(text)
        if not normalized:
            warnings.append(
                f"baris '{stripped[:60]}' dibuang — kosong sesudah normalisasi")
            continue
        lines.append({"speaker": speaker, "text": normalized, "raw": stripped})
    return lines, warnings


# ---------------------------------------------------------------------------
# Verifikasi identitas suara §8 + hook provider TTS
# ---------------------------------------------------------------------------
def verify_tts_result(stdout: str, stderr: str, requested_voice_id: str) -> str:
    """Verifikasi §8 (WAJIB): field 'voice' di stdout JSON harus sama
    dengan ID yang diminta DAN tidak ada pesan fallback di stderr.
    Kembalikan ID yang dikonfirmasi, atau raise RuntimeError (substitusi
    = gagal — output harus dihapus pemanggil). Jangan percaya exit code 0.
    """
    err = (stderr or "").strip()
    if "Using TTS voice" in err:
        raise RuntimeError(
            f"tts voice substitution: stderr melaporkan fallback "
            f"({err[:200]}). ID {requested_voice_id} mungkin tidak ada.")
    confirmed = None
    try:
        last_line = (stdout or "").strip().splitlines()[-1]
        confirmed = json.loads(last_line).get("voice")
    except Exception:
        confirmed = None
    if confirmed != requested_voice_id:
        raise RuntimeError(
            f"tts voice substitution: diminta {requested_voice_id} tapi "
            f"service memakai {confirmed!r}. ID ini tidak ada — jangan dipakai.")
    return confirmed


def synthesize_vo_line(text: str, voice_id: str, speed: int,
                       out_path: str | Path) -> str:
    """HOOK provider TTS — hari ini TIDAK ADA provider yang terkonfigurasi
    di container HAFIZTECH, jadi selalu raise NoTTSProviderError dengan
    pesan yang menyebut persis apa yang kurang.

    Bila provider tersedia nanti, isi fungsi ini dengan pemanggilan
    provider itu (perintah referensi Shortwave:
    ``tts speak --voice <id> --language en --speed <n> --format mp3
    --text <text> --output <path>``) DAN bungkus hasilnya dengan
    ``verify_tts_result`` di atas — kembalikan ID yang dikonfirmasi,
    hapus output + raise bila substitusi. Jangan pernah mengembalikan
    sukses dari exit code 0 saja.
    """
    raise NoTTSProviderError(
        "tidak ada provider TTS terkonfigurasi di container HAFIZTECH: "
        "biner /opt/hatch/bin/tts (Shortwave, x86-64) tidak bisa jalan di "
        "host ARM64, dan belum ada endpoint HTTP Shortwave atau model TTS "
        "di muse2api yang bisa dipakai. Yang dibutuhkan: endpoint HTTP "
        "Shortwave (URL + kredensial) ATAU model audio/TTS di muse2api. "
        "Sampai itu ada, VO dibuat di luar container dari skrip VO yang "
        "tersimpan, lalu dipasang sebagai vo-YYYY-MM-DD.mp3 di chatroom project.")


# ---------------------------------------------------------------------------
# Util audio (ffmpeg — sudah ada di container sejak 4 Des 2026)
# ---------------------------------------------------------------------------
def measure_duration(path: str | Path) -> float | None:
    """Durasi detik file audio/video via ffprobe; None bila tidak terbaca."""
    path = Path(path)
    if not path.is_file():
        return None
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, timeout=60)
    try:
        return float(result.stdout.strip())
    except (ValueError, TypeError):
        return None


def verify_audibility(path: str | Path) -> tuple[bool, float | None, str]:
    """Cek audibilitas via ffmpeg volumedetect. Kembalikan
    (lolos, mean_volume_db, detail). Lolos bila mean > -60 dB.
    Stream ada tapi -91 dB = sunyi digital = GAGAL (pelajaran 8 Okt)."""
    path = Path(path)
    if not path.is_file():
        return False, None, f"file tidak ditemukan: {path}"
    try:
        result = subprocess.run(
            ["ffmpeg", "-i", str(path), "-af", "volumedetect",
             "-vn", "-sn", "-dn", "-f", "null", "-"],
            capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        return False, None, "ffmpeg tidak ditemukan di container"
    except subprocess.TimeoutExpired:
        return False, None, "volumedetect timeout"
    m = re.search(r"mean_volume:\s*(-?[\d.]+)\s*dB",
                  result.stderr or "")
    if not m:
        return False, None, "volumedetect tidak mengembalikan mean_volume"
    mean = float(m.group(1))
    if mean > AUDIBILITY_MIN_DB:
        return True, mean, f"mean_volume {mean} dB (> -60 dB)"
    return False, mean, f"mean_volume {mean} dB (<= -60 dB — sunyi digital)"


def concatenate_mp3(paths: list[str | Path], out_path: str | Path) -> Path:
    """Gabung file mp3 berurutan (concat demuxer ffmpeg). Dipakai bila
    sintesis per baris sudah jalan (provider ada)."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    list_file = out_path.with_suffix(".txt")
    with open(list_file, "w", encoding="utf-8") as f:
        for p in paths:
            safe = str(p).replace("'", "'\\''")
            f.write(f"file '{safe}'\n")
    try:
        result = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
             "-i", str(list_file), "-c", "copy", str(out_path)],
            capture_output=True, text=True, timeout=300)
    finally:
        list_file.unlink(missing_ok=True)
    if result.returncode != 0 or not out_path.is_file():
        raise RuntimeError(
            f"ffmpeg concat gagal: {(result.stderr or '').strip()[:300]}")
    return out_path


# ---------------------------------------------------------------------------
# File skrip VO (untuk dibuat audionya di luar, dipasang belakangan)
# ---------------------------------------------------------------------------
def vo_script_filename(run_date: str) -> str:
    return f"vo-script-{run_date}.md"


def build_vo_script_md(lines: list[dict], run_date: str,
                       project_name: str) -> str:
    """Skrip VO yang bisa dibaca manusia: per baris speaker + voice ID
    terkunci + speed + teks ternormalisasi (siap disintesis apa adanya).
    Footer menjelaskan cara memasang audio: simpan sebagai
    ``vo-YYYY-MM-DD.mp3`` dan lampirkan ke chatroom project — pipeline
    akan memakainya untuk karaoke sebelum publish Short berikutnya."""
    out = [f"# Skrip VO — {project_name} — {run_date}",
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
        "## Cara memasang audio VO",
        "",
        "1. Sintesis tiap baris di atas dengan voice ID + speed yang tertulis",
        "   (di VM agent: `/opt/hatch/bin/tts synthesize-script` atau per baris",
        "   `tts speak`; verifikasi §8: field `\"voice\"` di stdout JSON harus",
        "   sama dengan ID yang diminta — jangan percaya exit code 0).",
        "2. Gabung berurutan jadi satu file mp3 (ffmpeg concat), lalu verifikasi",
        "   audibilitas: `volumedetect` mean_volume harus > -60 dB.",
        f"3. Simpan sebagai `vo-{run_date}.mp3` dan lampirkan ke chatroom project",
        "   ini. Pipeline Shorts akan memakainya untuk karaoke sebelum publish",
        "   (bila VO dipasang sesudah Short ter-posting, karaoke berlaku untuk",
        "   Short berikutnya).",
        "4. JANGAN memakai nada placeholder sebagai VO — itu bukan suara karakter.",
        "",
    ]
    return "\n".join(out)
