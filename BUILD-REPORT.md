# BUILD REPORT — HAFIZTECH Build 3

Tanggal: 2 Desember 2026. Build dari nol di `~/workspace/hafiztech-build3/`
(mengikuti `BLUEPRINT-KESEPAKATAN-2026-12-02.md`). Tidak ada kode yang disalin
dari `hafiztech-repo`, `hafiztech-rebuild`, maupun ASY Company.

## Hasil tes

- **58 pytest — SEMUA HIJAU** (`tests/`, ±65 detik).
  Cakupan: auth + isolasi multi-tenant, Owner Space, Connection, Provider +
  Router, Bible + wrapper + QC, Template, Project (leader, checklist,
  otomatisasi, tasks, scheduler, Other, galeri/statistik/kalender/A-B/libur),
  Prompts (chatroom, approval, root, inbox, search, browser SSRF guard),
  Skill & Tool (install dengan risk disclosure).
- **Verifikasi live lokal** (uvicorn 127.0.0.1:8931): `/health` 200,
  SPA `/` 200, `/static/app.js` 200, login kode → verify → overview 200,
  create project (leader + agen + chatroom otomatis), 14 template, onboarding
  4/9. Server dimatikan setelah verifikasi.
- `node --check app/static/app.js` lolos. Total kode: ~6.700 baris
  (backend + tes; SPA 1.633 baris).

## Yang dibangun per fase (blueprint §14)

- **Fase 0 — Fondasi + login + isolasi.** FastAPI + SQLite (WAL, timeout 30 dtk),
  skema 30+ tabel, login kode email 6 digit (SMTP via smtplib) + Google OAuth
  (URL + callback, httpx), tanpa password, invite-only (email pertama jadi
  owner), session Bearer token, isolasi per akun di semua query (diuji:
  akun kedua mendapat 404 untuk data akun pertama), log login + aktivitas.
  Graceful degradation: tanpa SMTP → request-code mengembalikan status jelas;
  tanpa OAuth → endpoint 503 + tombol disembunyikan.
- **Fase 1 — Owner Space.** Overview dari data nyata (project, agen aktif,
  task selesai, jadwal, views/likes/posts, progress checklist + item yang
  kurang per project). Action Center: item komputasi (koneksi hampir habis,
  jadwal gagal, konflik bible, provider tanpa kunci) + item tersimpan;
  complete → auto-retest dengan verify method nyata (verified/needs_attention).
  Onboarding 9 langkah dihitung dari state nyata + centang manual.
  Global toggle HANYA di Owner Space + konfirmasi ganda. Manajemen user:
  invite, kirim pesan (highlight + popup sampai tekan "sudah"), riwayat login
  per user, log login/aktivitas, log perubahan sistem (root), batas leader
  global (di Action Center).
- **Fase 2 — Connection.** 12 platform (fb, ig, x, pinterest, thread,
  youtube, shopee, tiktok, github, email, gdrive, calendar). Tambah akun:
  login browser internal atau submit API (nama akun + API). Hapus akun butuh
  konfirmasi ganda. Reauth (+90 hari), status + sisa hari + health
  (ok/expiring/expired, angka durasi seperti musepool), tombol buka akun
  (URL platform untuk browser internal).
- **Fase 3 — Provider + Router.** Provider tampil: OpenAI, Gemini, Claude,
  DeepSeek. muse2api TIDAK tampil sendiri — ditambahkan sebagai endpoint
  OpenAI-compatible (type openai + base URL kustom). Model terpisah per
  chat/image/video, tambah model, test model (probe HTTP nyata bila ada kunci;
  `not_configured` bila belum ada kunci). Router: auto-select + override user
  + laporan gagal → notifikasi (bukan pindah diam-diam).
- **Fase 4 — Bible + wrapper + QC auto-fix.** Bible Character/World, CRUD
  aturan, auto-learn dari request/revisi (masuk otomatis + timeline),
  konflik ditandai (bukan ditimpa diam-diam) + resolve keep new/old, versi +
  snapshot (versi lama tersimpan), assign ke banyak project, duplikat
  (termasuk lewat chatroom: "salin Domang, ganti warna topi").
  Wrapper: `POST /api/wrapper/build-prompt` menyuntikkan aturan bible +
  memory project (dengan sumber). QC: cek `must_contain`/`must_not_contain`,
  pelanggaran → auto-fix dengan prompt lebih tegas + nomor revisi terlihat,
  maks 3x revisi lalu leader melapor. Memory project terpisah dari bible.
- **Fase 5 — Project Templates.** 14 template bawaan (Youtube global kids /
  quran / general, affiliate tiktok/shopee/amazon, sosmed growth, content
  factory, trend opportunity, digital factory, lead engine, ecommerce
  intelligence, faceless content factory, newsletter engine). Template
  dipakai → project nyata (agen + jadwal dari struktur template).
  Belajar template dari project yang siap otomatisasi (checklist ≥4/6)
  lewat chatroom; template bawaan tidak bisa dihapus.
- **Fase 6 — Prompts.** Chatroom seperti Muse: tambah chatroom baru,
  pin/archive, isolasi per akun, kirim pesan memahami perintah (buat project
  lewat chat, install dari link, duplikat bible, kata kunci
  "semua accept dan otomatis"). Perintah berisiko → approval dulu (kecuali
  auto-accept). Chatroom project menyimpan jawaban owner sebagai memory.
  Chatroom khusus "root" (owner saja, satu saja; `/change ...` tercatat di
  log perubahan sistem). Search global (project/bible/chatroom/log, juga dari
  chatroom). Browser internal SSRF-guarded (tolak localhost/IP privat).
  Menu Pesan: badge jumlah pesan per project, level urgent/info, notifikasi
  posting berhasil + tautan.
- **Fase 7 — Skill and Tool.** Skill = kemampuan (langkah tersimpan di
  memory, bisa dipakai ulang); Tool = alat (Blender/ffmpeg/browser/dll).
  Install lewat link: risiko disampaikan, bila tidak bisa diinstal masalahnya
  disampaikan, eksekusi mengikuti perintah user — tidak ada penolakan sistem.
- **Fase 8 — Project.** Sandbox terisolasi per project. Deskripsi bisa
  diubah; checklist 6 item dari state nyata; toggle otomatisasi per project
  (checklist belum lengkap → JALAN dengan peringatan berisi efek tiap item
  yang kurang; toggle global OFF memblokir). Leader auto-dibuat saat project
  dibuat (proaktif: check, daily summary, error report → pesan urgent,
  propose/decide satu ketuk, execute dengan batas leader → approval bila
  terlarang, indikator working). Leader menentukan agen (dari template/niche)
  + jobdesk + waktu terakhir bekerja. Tasks (status + revisi maks 3x →
  needs_owner). Scheduler: zona waktu + perbandingan jam WIB, dry-run (tanpa
  posting), run (pipeline nyata: task + log + statistik + notifikasi;
  posting eksternal hanya bila akun platform target terhubung), retry (maks
  3x). Log (+ filter kind). Sub-menu "Other": export JSON, backup
  (manual/otomatis), snapshot + rollback, archive/restore. Galeri (penyimpanan
  Google Drive — item menyimpan drive_file_id/drive_url akun Drive terhubung).
  Statistik konten, kalender konten, A/B test (metric + decide), kalender
  libur. Office TIDAK ada (sesuai keputusan).
- **Fase 9 — Add New Project + verifikasi akhir.** Form (nama, deskripsi,
  template, niche, timezone) + lewat chat prompt. Saat dibuat: leader
  otomatis + chatroom project baru dibuka dengan leader yang bertanya apa
  yang belum jelas. Verifikasi: 58 tes hijau + live check di atas.

## Menjalankan lokal

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
# tes: .venv/bin/python -m pytest tests/ -q
# Docker: docker build -t hafiztech . && docker run -p 8000:8000 -v hafiztech-data:/app/data hafiztech
```

`.venv/` sudah terpasang di direktori ini (terverifikasi) dan tercantum di
`.gitignore` — tidak ikut ke repo.

## Yang masih butuh kredensial nanti (bukan blocker build)

- **SMTP** (Gmail app password) untuk pengiriman kode login:
  `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`.
  Tanpa ini aplikasi tetap jalan; request-code memberi status jelas.
- **Google OAuth**: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `APP_URL`.
  Akun Google = sama seperti musecanvas.masyamin.biz.id (verifikasi saat setup).
- **Kunci provider** (per akun, diisi lewat menu Provider): muse2api (sebagai
  endpoint OpenAI-compatible), OpenAI, Gemini, Claude, DeepSeek.
- **Koneksi platform** (diisi lewat menu Connection setelah sistem jadi).

## Checklist verifikasi live (untuk langkah deploy)

1. `GET /health` → 200 `{status: ok, smtp_configured, oauth_configured}`.
2. Buka `/` → halaman login tampil; `/api/auth/config` → `smtp_configured:false`,
   `oauth_configured:false` sampai kredensial diatur.
3. Login kode (dengan SMTP) → dashboard Owner Space; tanpa SMTP → pesan
   "SMTP belum dikonfigurasi" (bukan crash).
4. `GET /api/templates` → 14 template; buat project dari template Quran →
   agen "Quran Researcher" ada.
5. Buat project → Leader otomatis + chatroom project dengan pesan leader.
6. `POST /api/projects/{id}/automation {"enabled": true}` dengan checklist
   belum lengkap → 200 + `warnings` berisi efek.
7. Connection: tambah akun TikTok via submit API → tampil dengan
   `days_left` ~90; hapus tanpa confirm → `requires_double_confirm`.
8. Provider: tambah OpenAI base URL muse2api → model ter-seed; test model
   tanpa kunci → `not_configured`.
9. Bible: tambah aturan → timeline tercatat; aturan duplikat → `conflicted`;
   resolve keep new → `active`/`superseded`.
10. Prompts: kirim "Tolong hapus project lama" → approval pending; ucapkan
    "semua accept dan otomatis" → auto-accept aktif.
11. Menu Pesan: kirim pesan owner→user → popup sampai tekan "sudah".
12. `GET /api/search?q=...` → hasil project/bible/chatroom/log.

## Yang tidak selesai / keterbatasan (jujur)

- **UI SPA belum menampilkan sebagian endpoint** (tidak ada halaman yang
  membutuhkannya): log perubahan sistem (`GET /api/owner/system-changes`),
  batas leader (`POST /api/owner/leader-limits`), auto-accept toggle,
  usulan leader (propose/proposals/decide), eksekusi leader, wrapper
  build-prompt/QC, dan browser fetch. Semua endpoint-nya ADA, teruji, dan
  siap dipakai — hanya belum ada permukaan UI-nya. Bisa ditambahkan nanti.
- **Posting eksternal belum benar-benar terjadi**: scheduler menjalankan
  pipeline internal secara nyata, tetapi posting ke TikTok/YouTube/dll.
  membutuhkan akun platform terhubung + kredensial — belum ada saat ini.
  Run mencatat `posted:false` + alasannya secara jujur bila tidak ada akun
  target yang terhubung.
- **Probe HTTP eksternal di sandbox tidak stabil**: `httpx.head` ke internet
  dari VM ini gagal karena proxy (`InvalidURL Invalid port`) — ini memengaruhi
  test-model provider dan risk-assessment install link bila dijalankan dari
  VM ini. Di server deploy (Dokploy) dengan egress normal, probe tersebut
  bekerja. Tes untuk jalur install memakai stub probe agar deterministik.
- **OAuth Google dan pengiriman SMTP belum bisa dites end-to-end** tanpa
  kredensial (sesuai perintah: setup setelah selesai, seperti musecanvas).
  Kode callback OAuth sudah diimplementasikan (tukar code → userinfo Google).
