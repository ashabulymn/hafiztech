# Skrip VO — YT Chain Baru — 2026-12-09

Satu suara per karakter, selalu (VOICE_BIBLE.md v1.4 — ID TERKUNCI).
Teks di bawah ini SUDAH ternormalisasi (angka dieja, tanpa stage
direction) — sintesis apa adanya, jangan diubah lagi.

01. **Narrator** (`avocado_v2:MAI_03`, speed 65): Draf hasil kerja agen.

## Cara memasang audio VO

1. Sintesis tiap baris di atas dengan voice ID + speed yang tertulis
   (di VM agent: `/opt/hatch/bin/tts synthesize-script` atau per baris
   `tts speak`; verifikasi §8: field `"voice"` di stdout JSON harus
   sama dengan ID yang diminta — jangan percaya exit code 0).
2. Gabung berurutan jadi satu file mp3 (ffmpeg concat), lalu verifikasi
   audibilitas: `volumedetect` mean_volume harus > -60 dB.
3. Simpan sebagai `vo-2026-12-09.mp3` dan lampirkan ke chatroom project
   ini. Pipeline Shorts akan memakainya untuk karaoke sebelum publish
   (bila VO dipasang sesudah Short ter-posting, karaoke berlaku untuk
   Short berikutnya).
4. JANGAN memakai nada placeholder sebagai VO — itu bukan suara karakter.
