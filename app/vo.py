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

PIPER — PROVIDER TES (5 Des 2026, perintah owner "Coba pasang dan test.
Iya tidaknya nanti"; dipetakan per karakter 5 Des 2026 08:33 WIB):
Piper (onnx, offline) ADALAH satu-satunya mesin TTS yang bisa jalan di
container ARM64, jadi ia dipasang sebagai ALTERNATIF dengan saklar env
``HAFIZTECH_VO_PROVIDER`` (default "shortwave" = perilaku lama di atas;
"piper" = sintesis per baris via CLI ``piper``). Sembilan model Inggris
medium di-vendor ke image di ``/app/piper-voices/`` (satu per karakter),
dari rhasspy/piper-voices (repo MIT; ukuran ~63 MB per model). Pemetaan
speaker -> model (``PIPER_VOICES``) HANYA untuk tes, dan Piper TIDAK
BOLEH diklaim sebagai suara Domang / Narrator / karakter mana pun: voice
ID + speed TERKUNCI di atas tetap milik Shortwave dan tidak berubah.
KOREKSI 5 Des 2026: "lessac" yang dulu dipakai untuk semua laki-laki
ternyata PEREMPUAN (Catherine Byers, Blizzard 2013) — modelnya dihapus
dari image dan pemetaan dibangun ulang dari pengukuran nada (median F0).
Sampai owner bilang "iya", Piper TIDAK PERNAH menjadi default dan tidak
pernah dipakai tanpa saklar. Verifikasi Piper per baris: file mp3 ada +
audibilitas volumedetect > -60 dB (aturan yang sama dengan VO Shortwave);
gagal = ``NoTTSProviderError`` supaya eksekutor VO menyimpan skrip dan
rantai lanjut tanpa VO (pola KaraokeSkipped — jangan pernah memblokir
publish karena VO).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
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

# Label baris non-ucapan (5 Des 2026 — VO Shorts 4 Des membacakan header,
# metadata, dan arahan visual sebagai narasi: 28 baris, 309 dtk vs klip
# ~50 dtk): baris yang diawali label ini TIDAK PERNAH dibacakan — dibuang
# + peringatan. Draft naskah WAJIB memakai label ini untuk segala yang
# bukan ucapan (aturan prompt executor naskah di services.py).
_NON_SPEECH_LABELS = (
    "format:", "location:", "cast:", "learning word:", "visual:",
    "visual locks", "on-screen", "continuity:", "title card",
)

# Kata/frasa penanda arahan visual atau framing kamera (5 Des 2026):
# muncul di baris prosa (tanpa prefix speaker dikenal) -> baris itu
# arahan panggung, bukan narasi — dibuang + peringatan. Dipakai dengan
# batas kata (\b) supaya "zooms" di dalam dialog tidak ikut terbuang.
_VISUAL_MARKERS = (
    r"bipedal", r"quadruped", r"master painting", r"storybook page",
    r"vertical frame", r"of the frame", r"in the frame", r"zoom",
    r"on-screen", r"on screen", r"visual lock",
)
_VISUAL_RE = re.compile(
    r"\b(" + "|".join(_VISUAL_MARKERS) + r")\b", re.IGNORECASE)
_HEX_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")
_EPISODE_MARK_RE = re.compile(r"\bS\d+E\d+\b", re.IGNORECASE)


def _non_speech_reason(stripped: str) -> str | None:
    """Kembalikan alasan baris ini non-ucapan, atau None bila baris
    mungkin ucapan. Dipakai HANYA untuk baris tanpa prefix speaker
    dikenal (dialog 'DOMANG: ...' tidak pernah diperiksa di sini —
    ucapan karakter boleh menyebut kata apa pun)."""
    if _HEX_RE.search(stripped):
        return "mengandung kode warna hex (spesifikasi visual)"
    if _EPISODE_MARK_RE.search(stripped):
        return "penanda episode (header)"
    if _VISUAL_RE.search(stripped):
        return "mengandung penanda arahan visual/framing"
    letters = [c for c in stripped if c.isalpha()]
    words = stripped.split()
    if (len(letters) >= 2 and len(words) >= 2
            and all(c.isupper() for c in letters)
            and '"' not in stripped and "'" not in stripped):
        return "header huruf kapital semua"
    return None


def parse_script_lines(draft: str) -> tuple[list[dict], list[str]]:
    """Pecah draft naskah menjadi baris VO: [{"speaker", "text", "raw"}].

    Aturan:
    - Baris 'Judul: ...' dilewati (bukan narasi).
    - Baris berlabel non-ucapan ('Format:', 'Location:', 'Cast:',
      'Learning word:', 'Visual:', 'Visual locks', 'On-screen ...',
      'Continuity:', 'Title card') dibuang + peringatan — label-label
      ini TIDAK PERNAH dibacakan (5 Des 2026).
    - 'Speaker: teks' dengan Speaker dikenal -> speaker itu.
    - Baris prosa tanpa prefix speaker -> Narrator, KECUALI mengandung
      kode warna hex, penanda episode (S1E1), penanda arahan
      visual/framing ('bipedal', 'vertical frame', 'zoom', 'Storybook
      page', 'master painting', ...), atau berupa header huruf kapital
      semua -> dibuang + peringatan (5 Des 2026).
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
        lower = stripped.lower()
        if any(lower.startswith(lbl) for lbl in _NON_SPEECH_LABELS):
            warnings.append(
                f"baris '{stripped[:60]}' dibuang — label non-ucapan")
            continue
        speaker = "Narrator"
        text = stripped
        known_speaker = False
        m = re.match(r"^([A-Za-z][A-Za-z ]{1,20}):\s+(.+)$", stripped)
        if m:
            candidate, rest = m.group(1).strip(), m.group(2).strip()
            canonical = next(
                (k for k in _KNOWN_SPEAKERS if k.lower() == candidate.lower()),
                None)
            if canonical:
                speaker, text = canonical, rest
                known_speaker = True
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
        if not known_speaker:
            reason = _non_speech_reason(stripped)
            if reason:
                warnings.append(
                    f"baris '{stripped[:60]}' dibuang — {reason}")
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


def vo_provider() -> str:
    """Provider TTS aktif dari env HAFIZTECH_VO_PROVIDER.
    "shortwave" (default) = perilaku lama (tanpa sintesis di container);
    "piper" = sintesis Piper (provider TES 5 Des 2026)."""
    return (os.environ.get("HAFIZTECH_VO_PROVIDER", "shortwave")
            .strip().lower() or "shortwave")


# ---------------------------------------------------------------------------
# Piper — provider TES (5 Des 2026). BUKAN voice terkunci.
# ---------------------------------------------------------------------------
PIPER_VOICES_DIR = os.environ.get("PIPER_VOICES_DIR", "/app/piper-voices")
PIPER_SAMPLE_TEXT = "Look, a red balloon!"

# 9 model Piper medium (satu per karakter) — di-vendor ke image di
# /app/piper-voices/ (lihat Dockerfile). Daftar lengkap (urutan alfabet):
PIPER_MODELS: tuple[str, ...] = (
    "en_US-amy-medium", "en_US-bryce-medium", "en_US-hifi_tts_92-medium",
    "en_US-joe-medium", "en_US-john-medium", "en_US-kathleen-medium",
    "en_US-mike-medium", "en_US-norman-medium", "en_US-sam-medium",
)

# Pemetaan TES speaker -> model Piper (9 karakter -> 9 model, SATU per
# karakter). Ini BUKAN voice terkunci dan BUKAN suara karakter: hanya
# supaya rantai VO bisa jalan end-to-end di container untuk dites owner.
# Dipilih 5 Des 2026 dari pengukuran nada (median F0, YIN + autokorelasi,
# sampel resmi piper-samples) + profil Voice Bible: laki-laki joe 93 /
# norman 102 / john 114 / mike 120 / bryce 129 Hz, sam 147 Hz (suara
# NON-BINER by design — androgini, dipakai untuk Ganesha bayi karena
# itu yang paling dekat dengan "sangat tinggi dan lembut"); perempuan
# kathleen 147 / amy 187 / hifi_tts_92 207 Hz. Urutan nada relatif
# mengikuti Voice Bible (Domang tertinggi laki-laki, Narrator terendah,
# Seroja tertinggi perempuan, Ria terendah perempuan).
# KOREKSI 5 Des 2026: "lessac" (dulu semua laki-laki) ternyata PEREMPUAN
# (Catherine Byers, Blizzard 2013) — DIHAPUS dari pemetaan dan image.
# Jangan pernah menulis nama karakter di laporan sebagai "suara
# Domang/Narrator" bila yang dipakai adalah model Piper — sebut nama
# modelnya. Lisensi: CC0/domain publik kecuali hifi_tts_92 (CC BY 4.0,
# butuh atribusi) dan amy (Mimic3 — per repo); ryan + hfc_* DITOLAK
# (CC BY-NC-SA — non-komersial, bertentangan dengan target YPP).
PIPER_VOICES: dict[str, str] = {
    "Narrator": "en_US-joe-medium",
    "Domang": "en_US-bryce-medium",
    "Seroja": "en_US-hifi_tts_92-medium",
    "Harmoni": "en_US-mike-medium",
    "Tesso": "en_US-john-medium",
    "Ria": "en_US-kathleen-medium",
    "Lisa": "en_US-amy-medium",
    "Imbo": "en_US-norman-medium",
    "Ganesha": "en_US-sam-medium",
}
_VOICE_ID_TO_SPEAKER = {v: k for k, v in VOICES.items()}


def piper_length_scale(speed: int) -> float:
    """Perkiraan kasar speed Shortwave (%) -> length-scale Piper.
    Piper: length-scale 1.0 = tempo model; <1 lebih cepat, >1 lebih
    lambat. speed 65 -> ~1.54, speed 80 -> 1.25; dijepit 0.5-2.0."""
    return max(0.5, min(2.0, 100.0 / max(1, int(speed))))


def piper_model_for_voice(voice_id: str) -> tuple[str, str]:
    """(nama_model, speaker) Piper untuk voice ID Shortwave terkunci.
    ValueError bila voice ID tidak dikenal — jangan pernah menebak model."""
    speaker = _VOICE_ID_TO_SPEAKER.get(voice_id)
    if speaker is None:
        raise ValueError(f"voice ID tidak dikenal: {voice_id!r}")
    return PIPER_VOICES[speaker], speaker


def _synthesize_piper_line(text: str, voice_id: str, speed: int,
                           out_path: str | Path, timeout: int = 120) -> str:
    """Sintesis SATU baris via CLI Piper -> mp3 di out_path.
    Kembalikan "piper:<model>". Gagal apa pun (biner/model tidak ada,
    sintesis gagal, hasil tidak lolos audibilitas) = NoTTSProviderError
    supaya eksekutor VO menyimpan skrip dan rantai lanjut tanpa VO.
    Piper tidak punya substitusi diam-diam seperti Shortwave (model file
    = suara), jadi verifikasi di sini adalah: file ada + audibilitas."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if shutil.which("piper") is None:
        raise NoTTSProviderError(
            "perintah 'piper' tidak ditemukan di container — piper-tts "
            "belum terpasang di image")
    try:
        model, _speaker = piper_model_for_voice(voice_id)
    except ValueError as e:
        raise NoTTSProviderError(f"pemetaan Piper gagal: {e}")
    model_path = Path(PIPER_VOICES_DIR) / f"{model}.onnx"
    if not model_path.is_file():
        raise NoTTSProviderError(
            f"model Piper {model}.onnx tidak ada di {PIPER_VOICES_DIR} "
            "(model diunduh saat build image — lihat Dockerfile)")
    wav_path = out_path.with_suffix(".wav")
    try:
        result = subprocess.run(
            ["piper", "--model", str(model_path),
             "--length-scale", f"{piper_length_scale(speed):.2f}",
             "--output_file", str(wav_path)],
            input=text, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise NoTTSProviderError(
            "perintah 'piper' tidak ditemukan di container — piper-tts "
            "belum terpasang di image")
    except subprocess.TimeoutExpired:
        wav_path.unlink(missing_ok=True)
        raise NoTTSProviderError(
            f"sintesis Piper timeout setelah {timeout} dtk "
            f"(teks: {text[:60]!r})")
    if result.returncode != 0 or not wav_path.is_file() \
            or wav_path.stat().st_size == 0:
        wav_path.unlink(missing_ok=True)
        err = ((result.stderr or result.stdout or "").strip()[-200:])
        raise NoTTSProviderError(f"sintesis Piper gagal: {err}")
    try:
        conv = subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(wav_path),
             "-codec:a", "libmp3lame", "-q:a", "4", str(out_path)],
            capture_output=True, text=True, timeout=120)
    except FileNotFoundError:
        wav_path.unlink(missing_ok=True)
        raise NoTTSProviderError("ffmpeg tidak ditemukan di container")
    finally:
        wav_path.unlink(missing_ok=True)
    if conv.returncode != 0 or not out_path.is_file():
        raise NoTTSProviderError(
            "konversi wav Piper ke mp3 gagal: "
            f"{(conv.stderr or '').strip()[:200]}")
    ok, _mean, detail = verify_audibility(out_path)
    if not ok:
        out_path.unlink(missing_ok=True)
        raise NoTTSProviderError(
            f"hasil sintesis Piper tidak lolos audibilitas ({detail})")
    return f"piper:{model}"


def check_piper_synthesis(timeout: int = 120) -> tuple[bool, str]:
    """Sintesis NYATA 1 baris contoh dengan model Narrator (joe).
    Dipakai endpoint GET /api/tools/{id}/check untuk TTS (Piper) —
    supaya status 'available' berarti sintesis benar-benar jalan, bukan
    sekadar biner terpasang. Kembalikan (ok, detail). Detail menyebut
    model, durasi, mean_volume, dan apakah saklar provider sedang aktif."""
    tmp = Path(tempfile.mkdtemp(prefix="piper-check-"))
    try:
        out = tmp / "sample.mp3"
        try:
            model = _synthesize_piper_line(
                PIPER_SAMPLE_TEXT, VOICES["Narrator"], SPEEDS["Narrator"],
                out, timeout=timeout)
        except NoTTSProviderError as e:
            return False, str(e)
        duration = measure_duration(out)
        ok, _mean, detail = verify_audibility(out)
        active = ("provider AKTIF (HAFIZTECH_VO_PROVIDER=piper)"
                  if vo_provider() == "piper"
                  else "provider belum diaktifkan "
                       "(HAFIZTECH_VO_PROVIDER=shortwave — default)")
        if not ok:
            return False, (f"sintesis Piper jalan tapi hasil tidak lolos "
                           f"audibilitas ({detail}) — {active}")
        dur_s = f"{duration:.1f} dtk" if duration else "durasi tidak terbaca"
        installed = ", ".join(sorted(set(PIPER_VOICES.values())))
        return True, (f"sintesis contoh '{PIPER_SAMPLE_TEXT}' berhasil "
                      f"dengan model {model} ({dur_s}, {detail}) — {active}; "
                      f"model terpasang (9): {installed}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def synthesize_vo_line(text: str, voice_id: str, speed: int,
                       out_path: str | Path) -> str:
    """HOOK provider TTS — saklar env HAFIZTECH_VO_PROVIDER:
    - "shortwave" (default): TIDAK ADA provider yang terkonfigurasi di
      container HAFIZTECH, jadi selalu raise NoTTSProviderError dengan
      pesan yang menyebut persis apa yang kurang (perilaku sejak 4 Des
      2026 — eksekutor VO menyimpan skrip, rantai lanjut tanpa VO).
    - "piper" (TES 5 Des 2026): sintesis per baris via Piper (lihat
      _synthesize_piper_line) — kembalikan "piper:<model>". Pemetaan
      speaker->model HANYA untuk tes, BUKAN voice terkunci; voice ID +
      speed Shortwave di atas TIDAK BERUBAH.

    Bila provider Shortwave tersedia nanti, isi cabang "shortwave" dengan
    pemanggilan provider itu (perintah referensi:
    ``tts speak --voice <id> --language en --speed <n> --format mp3
    --text <text> --output <path>``) DAN bungkus hasilnya dengan
    ``verify_tts_result`` di atas — kembalikan ID yang dikonfirmasi,
    hapus output + raise bila substitusi. Jangan pernah mengembalikan
    sukses dari exit code 0 saja.
    """
    if vo_provider() == "piper":
        return _synthesize_piper_line(text, voice_id, speed, out_path)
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
