# BUILD REPORT — HAFIZTECH Build 3

Tanggal: 2 Desember 2026. Build dari nol di `~/workspace/hafiztech-build3/`
(mengikuti `BLUEPRINT-KESEPAKATAN-2026-12-02.md`). Tidak ada kode yang disalin
dari `hafiztech-repo`, `hafiztech-rebuild`, maupun ASY Company.

## Hasil tes

- **218 pytest — SEMUA HIJAU** (`tests/`, ±592 detik, full suite dari kondisi
  bersih 3 Des 2026 (setelah perbaikan tes `test_reauth_no_probe_stays_unverified`:
  tiktok/api kini punya probe nyata, jadi baris legacy tanpa probe yang diuji
  diganti ke tiktok/oauth); `node --check app/static/app.js` lolos).
  Cakupan: auth + isolasi multi-tenant, Owner Space, Connection, Provider +
  Router, Bible + wrapper + QC, Template, Project (leader, checklist,
  otomatisasi, tasks, scheduler, Other, galeri/statistik/kalender/A-B/libur),
  Prompts (chatroom, approval, root, inbox, search, browser SSRF guard),
  Skill & Tool (install dengan risk disclosure) — DITAMBAH build 3 Des 2026:
  leader rules + tick + task→agen + weekday + koneksi per project + snapshot
  leader + bootstrap project baru + Pesan read/unread + Action Center +
  notifikasi Prompts + edit project modal + rombak Connection + loop balasan
  leader + Owner Messages read/unread + kejujuran laporan + kalender
  bulanan + checklist per project.
  Per kelompok: leader_tick 16, calendar_view 9, leader_reply_loop 8,
  action_center_fix 8, owner_messages_read 5, honest_reporting 4,
  connection_platforms 4, inbox_read_unread 4, prompts_unread 3,
  project_edit_modal 2 (sisanya: tes Build 3 yang lama — auth 11, prompts 11,
  projects 11, connections_providers 11, youtube_oauth 11, youtube_cookie 8,
  owner 8, bibles 7, test_model 6, chat_model_reply 6, provider_models_bulk 5,
  provider_edit 5, direct_login 5, provider_model_delete 4).
  Perjalanan: full suite pertama 12 gagal — semua diperbaiki sampai hijau
  (isolasi tes: koneksi YouTube 'connected' yang dibuat satu tes mencemari
  tes lain di DB sesi yang sama; dedup balasan membuang balasan pendek yang
  sah; rollback snapshot gagal FK — ketiganya dijelaskan di bawah).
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

## Build lanjutan 3 Desember 2026 — Leader aktif + tambahan 1–12

Perintah owner: leader harus AKTIF memeriksa dan mengatur semua konfigurasi
project (waktu, scheduler, masalah konten), menugaskan agen, dan agen otomatis
mengerjakan tugasnya sampai otomatisasi berjalan. Build ini TIDAK di-deploy
(pushed ke GitHub saja); live DB/API tidak disentuh.

### Yang dibangun

- **Leader rules (aturan tetap).** `global_settings.leader_rules` (akun) +
  `projects.leader_rules` (project), 6 aturan default Indonesia (perintah
  owner 3 Des). `GET/POST /api/owner/leader-rules`,
  `GET/POST /api/projects/{id}/leader/rules`; masuk ke `_leader_system_prompt`
  sebagai "ATURAN LEADER (berlaku setiap saat):".
- **Task → agent.** `tasks.agent_id`; `KIND_TO_AGENT` (research→Researcher,
  script→Script Writer, video→Video Creator, qc→QC Agent, publish→Publisher,
  plan→Planner, trend→Trend Watcher, analyse→Analyst, dst.); auto-assign saat
  create; `list_tasks` membawa `agent_name`; status task mengubah status agen
  (running → working; done/failed → idle + last_worked_at).
- **Weekday schedules.** `schedules.days` (`"Tue,Thu,Sat"`, kosong = setiap
  hari); `schedule_is_due()` menghormati hari + waktu + sekali sehari.
  Manual run/dry-run/retry selalu boleh (hanya tick yang menghormati hari).
- **Leader tick.** `services.leader_tick()` + `POST /api/projects/{id}/leader/tick`
  (boleh manual walau otomatisasi OFF; tick menghormati toggle untuk jalan).
  Lease `leader_ticks` (10 mnt, `{"skipped": "tick already running"}`).
  Langkah: (a) config check → gap yang bisa diperbaiki agen jadi task,
  yang butuh owner jadi inbox + proposal (leader TIDAK PERNAH pura-pura bisa
  memperbaiki kunci provider); (b) time check (timezone project + jadwal);
  (c) scheduler check (due → run bila ON, lewati + catat bila OFF/libur);
  (d) content check (pending ter-assign → `execute_agent_task`; gagal →
  retry maks 3x → needs_owner + eskalasi); (e) refresh token YouTube OAuth
  yang hampir habis (gagal → error + urgent, koneksi TIDAK ditandai sehat);
  (f) summary + SATU inbox bila ada yang butuh owner; (g) persiapan kalender
  (tambahan 11, di bawah). Background loop tiap 300 dtk (`main.py`,
  `HAFIZTECH_LEADER_LOOP=0` untuk mematikannya; satu worker uvicorn).
- **Agent execution.** research/plan/script/content → model chat
  (`_call_chat_model`), draft tersimpan di `project_memory` kind
  `agent_result`; tanpa model → task tetap pending + inbox project-level
  "tidak ada model chat". QC → `qc_check` + auto-fix (maks 3 revisi).
  Video → prompt video tersimpan kind `video_prompt_ready` (BUKAN klaim file
  video jadi). Publish → pipeline jadwal due / cek koneksi, `posted:false`
  + alasan jujur bila tidak ada akun terhubung. Kind tak dikenal → pending
  + log "tidak ada eksekutor".
- **Koneksi per project (tambahan 1).** Tabel `project_connections`
  (project_id, connection_id). Semantik: koneksi bisa dipakai project bila
  tertaut ke project itu ATAU tidak tertaut ke project mana pun (legacy);
  TAPI bila project sudah punya ≥1 koneksi tertaut untuk satu platform,
  hanya koneksi tertaut platform itu yang dipakai. `GET/POST/DELETE
  /api/projects/{id}/connections/{conn_id}` (404 bila bukan milik akun).
  Scheduler + tick + refresh token memakai koneksi EFEKTIF project.
- **Knowledge snapshot + bootstrap (tambahan 2).** `leader_knowledge_snapshot()`
  (checklist, koneksi efektif, provider + router, jadwal, tugas, 10 log
  terakhir, agen, toggle, timezone; maks 10 item per daftar) masuk ke system
  prompt sebagai "KEADAAN PROJECT SAAT INI (data live — jangan mengarang):".
  `create_project_record`: `leader_check()` + satu `leader_tick()` langsung
  (best-effort; pembuatan TIDAK PERNAH gagal gara-gara ini), pesan pertama
  chatroom adalah penilaian NYATA dari state live (bukan teks generik),
  ditulis SETELAH tick; salinan jadwal template kini membawa timezone + days.
  Keterbatasan: pembuatan menunggu tick awal; bila provider lambat/down,
  panggilan model bisa memakan waktu (timeout 90 dtk per panggilan).
- **Menu Pesan read/unread (tambahan 3).** Penyebab: frontend memeriksa
  `m.read` (tidak ada) padahal backend mengembalikan `read_at`. Perbaikan:
  `POST /api/inbox/{id}/unread` (read_at=NULL; 404 bila bukan milik akun),
  `POST /api/inbox/{id}/read` kini 404 bila pesan tidak ada/bukan milik akun;
  frontend memakai `m.read_at`, tombol Mark Read/Mark Unread, badge nav +
  bell di-refresh setelah aksi. Alur Owner Messages "Sudah"/ack TIDAK diubah.
- **Action Center seperti ASY §11 (tambahan 4).** SPA: SEMUA id terhitung
  (conn-/sched-/conflict-/prov-) → `/resolve`, hanya id numerik → `/complete`
  (sebelumnya 3 dari 4 jenis gagal 422). Stored item punya `verify_ref`
  (migrasi); complete memakai verify_ref — ref kosong/salah →
  NEEDS_ATTENTION "tidak ada referensi verifikasi"/"tidak ditemukan".
  Verifikasi koneksi memeriksa connected DAN tidak kedaluwarsa; resolve
  conn- OAuth kedaluwarsa mencoba refresh dulu. `GET /api/projects/{id}/readiness`
  dihitung LIVE (aksi terbuka + tugas macet + gap checklist → skor).
  GET action-center: actionable hanya open/needs_attention; verified di key
  `verified` (pill hijau, tanpa tombol Complete). `DELETE /api/owner/action-center/{id}`
  → cancelled (stored saja). Form create di SPA (verify_method + verify_ref).
  VERIFIED menulis activity log. **Perbedaan disengaja vs ASY: HAFIZTECH
  tidak punya kaitan tugas-diblokir-oleh-aksi, jadi TIDAK ada auto-resume
  tugas seperti ASY** — readiness live adalah penggantinya.
- **Notifikasi Prompts (tambahan 5).** Migrasi `chat_messages.read_at`;
  `GET /api/chatrooms` membawa `unread_leader` per room + `unread_total`
  (room terarsip tidak dihitung). `POST /api/chatrooms/{id}/messages`
  menandai pesan assistant lama sebagai dibaca SEBELUM balasan leader dibuat
  — yang menghapus badge adalah JAWABAN, bukan membuka room. Nav Prompts
  + daftar Prompts menampilkan badge angka; chatroom me-refresh badge
  setelah kirim.
- **Edit project lewat modal (tambahan 6, dikoreksi owner).** SEMUA field
  ProjectIn (name, description, niche, timezone) pindah ke modal; kartu
  Overview hanya read-only + SATU tombol "Edit". Simpan mengirim keempat
  nilai lengkap (field kosong dikembalikan ke nilai sekarang, kecuali
  description yang memang boleh kosong) lalu toast "Project disimpan."
  PERINGATAN: `PUT /api/projects/{id}` MENIMPA field yang tidak dikirim
  (description default `""`) — handler modal HARUS mengirim keempat nilai.
  Fallback field-kosong ini hanya di JS (node --check + review kode);
  tidak ada tes browser otomatis untuk itu.
- **Rombak Connection (tambahan 7).** Kartu "Add Account" generik DIHAPUS;
  link "Open {label} →" di grid platform DIHAPUS (tombol "Open Account" di
  tiap BARIS tabel dipertahankan — fitur yang disetujui owner 2 Des).
  Tombol "+ Add New Connection" → modal 2 langkah (pilih platform dari
  `GET /api/connections/platforms` → pilih metode dari `methods`).
  Capability map `PLATFORM_METHODS` (satu-satunya sumber kebenaran):
  youtube `["cookie", "oauth", "api"]`, github `["api"]`, semua platform
  lain `[]` — TIDAK ADA metode terverifikasi untuk facebook, instagram, x,
  pinterest, thread, shopee, tiktok, email, gdrive, calendar saat ini
  (tidak ada probe verifikasi yang bekerja untuk mereka — BUKAN disembunyikan).
  `POST /api/connections` menolak 400 "Metode X belum tersedia untuk platform
  Y" bila auth_method tidak ada di map (backend menegakkan walau UI dilewati).
  Metode 'browser' tidak lagi ditawarkan di UI mana pun. Kartu YouTube:
  state belum-terhubung dihapus (tambah lewat modal); state connected
  dipertahankan; panduan YouTube (ytGuideHtml) pindah ke langkah Cookie modal.
- **Loop balasan leader (tambahan 8).** Penyebab: `_leader_model_reply`
  memanggil `/chat/completions` TANPA max_tokens/penalty/stop — model kecil
  (muse-spark via muse2api) dengan system prompt panjang + repetitif jatuh
  ke degenerate repetition; history 10 pesan body PENUH membuat loop
  MENULAR ke balasan berikutnya; tidak ada cek pasca-generate. Perbaikan
  (semua di `app/routers/prompts.py`): kirim `max_tokens=800`,
  `frequency_penalty=0.6`, `presence_penalty=0.3` (temperature tetap 0.7);
  bila provider menolak HTTP 400, coba SEKALI lagi tanpa penalty params;
  `_dedupe_reply()` (dedupe paragraf, lalu baris >20 karakter yang muncul
  >2x; hasil kosong → None, dan hasil <20 karakter → None HANYA bila dedup
  benar-benar membuang pengulangan — balasan pendek yang sah tanpa
  pengulangan, mis. "Baik, saya bantu.", lolos apa adanya; aturan <20 yang
  lama membuang balasan itu dan memecahkan `test_generic_room_gets_model_reply`,
  diperbaiki 3 Des 2026 + ditambah tes regresi); bila None → balasan baku jujur
  "jawaban model berulang — dibuang", teks loop TIDAK tersimpan);
  tiap body history dipotong 600 karakter (menetralkan pesan loop yang
  SUDAH tersimpan di DB live). Bonus: leader tidak lagi memanggil owner
  "Seti" — `accounts` TIDAK punya kolom nama tampilan, jadi system prompt
  berisi instruksi: jangan pernah memanggil owner dengan nama orang.
  Batasan: model kecil tetap bisa sesekali mengulang — kini dipotong
  param + didedup + tidak tersimpan.
- **Owner Messages read/unread (tambahan 9).** Migrasi
  `owner_messages.read_at` (NULL = belum dibaca). `POST
  /api/inbox/owner-messages/{id}/read|unread` (404 bila bukan milik akun).
  Background kuning #fffbeb kini terikat READ (bukan ack); baris inbox yang
  belum dibaca juga diberi background #fffbeb + border-radius 8px.
  Tombol ack ("Sudah" / pill hijau "Sudah dibaca") tetap terpisah di baris
  yang sama. Read TIDAK meng-ack, ack TIDAK menandai read. Badge nav TIDAK
  berubah: tetap menghitung inbox_messages yang belum dibaca saja (owner
  message punya popup sendiri). Dua bug bentuk respons yang ditemukan dan
  diperbaiki di sini: (a) `pending_popup` dulu berisi daftar DICT baris
  padahal frontend memakai `.includes(m.id)` — hasilnya SELALU false,
  popup "Pesan dari Owner" TIDAK PERNAH muncul; kini berisi daftar ID
  integer. (b) Baris tidak punya field `acked` (hanya `acked_at`) padahal
  frontend memeriksa `m.acked` — SETIAP baris SELALU tampil kuning +
  tombol "Sudah" bahkan setelah di-ack; kini tiap baris membawa `acked`
  boolean. (Tes lama `test_owner.py` yang meng-assert bentuk lama
  diperbarui ke bentuk baru.)
- **Kejujuran laporan (tambahan 10).** (1) Ringkasan tick dihitung dari
  eksekusi nyata di tick itu (semua count mulai 0, naik hanya bila langkah
  benar-benar terjadi; langkah yang tidak dijalankan = 0 + alasan di log).
  Ringkasan kini juga menyebut "N task gagal dijalankan" (sebelumnya
  kegagalan eksekusi tidak muncul di teks ringkasan). (2) System prompt
  leader kini berisi instruksi eksplisit: HANYA nyatakan fakta dari
  'KEADAAN PROJECT SAAT INI'/data project; bila datanya tidak ada katakan
  "tidak ada data"/"belum tercatat" — jangan menebak, jangan mengarang
  status; jangan mengaku koneksi terhubung bila datanya bilang belum
  terverifikasi; jangan mengaku video sudah jadi bila hanya prompt-nya yang
  siap. (3) Eskalasi menyebut data konkret: `task_revise` kini menerima
  `reason` (alasan gagal sebenarnya dari eksekusi terakhir) dan menulisnya
  di pesan 3x; tick mengeksekusi dulu baru merevisi supaya alasan yang
  dibawa adalah alasan segar (dengan penjaga: bila eksekusi sendiri sudah
  menaikkan ke needs_owner — jalur QC 3x — tidak ada eskalasi ganda);
  eskalasi gagal QC 3x menyebut pelanggaran (`contains forbidden` /
  `missing required`) yang sebenarnya; temuan `schedule_failed` kini ikut
  dieskalasi ke inbox (sebelumnya hanya jadi proposal). (4) Aturan nama
  owner dari tambahan 8 tetap berlaku. Batasan: balasan chat tetap teks
  model — yang dijamin adalah DATA yang dikirim ke model (snapshot/DB) dan
  angka/count/log yang berasal dari eksekusi nyata; model tetap bisa salah
  kata, tapi tidak lagi diberi data karangan.
- **Kalender: Holidays gabung ke Content Calendar (tambahan 11).** Tab
  Holidays DIHAPUS (state lama `'holidays'` jatuh ke `'calendar'`);
  isinya (daftar + form + delete) pindah ke dalam tab Content Calendar.
  Tab calendar kini berisi: (a) GRID KALENDER BULANAN (navigasi prev/next,
  label bulan Indonesia, grid 7 kolom Senin–Minggu, dot warna per mark,
  klik tanggal → panel detail judul + keterangan + sumber; data diambil
  SEKALI dari calendar-view 12 bulan, navigasi me-render ulang tanpa
  refetch); (b) LEGENDA dengan checkbox show/hide per kind (merah "Libur —
  tidak ada aktivitas", hijau "Prioritas eksekusi lebih", abu-abu "Minat
  pelanggan rendah", gold "Event", biru "Jadwal berjalan", ungu "Konten
  terjadwal"); (c) daftar konten + Add Content (tetap); (d) seksi Holidays
  (pindah); (e) form tambah event + delete per event (owner/leader saja).
  Backend: tabel baru `calendar_events` (project_id, date, kind
  event|priority|low, title, note, source seed|leader|owner, created_at).
  `GET /api/projects/{id}/calendar-view?from&to` menggabungkan holidays +
  calendar_events + jadwal terhitung (weekday days + timezone project) +
  konten; jadwal TIDAK diberi mark di tanggal libur (jadwal itu tidak
  jalan). `POST/DELETE /api/projects/{id}/calendar-events` (source='owner',
  validasi kind + tanggal). Tick langkah (g): event 7 hari ke depan →
  SATU task persiapan per event (kind 'plan' → Planner, judul "Persiapan
  {title} ({date}): siapkan konten dan jadwal", idempotent per judul) +
  mark priority hijau 3 hari sebelum event (source='leader', idempotent);
  event yang sudah lewat tidak disentuh. Snapshot leader kini memuat
  kalender 14 hari ke depan. **Libur ditegakkan:** `schedule_is_due()`
  kini menerima `holidays` opsional (False di tanggal libur) — dipakai
  jalur publish; tick sudah melewati jadwal di hari libur (log + hitung
  `schedules_skipped`); manual run tetap boleh (pilihan eksplisit owner).
  **Seed tanggal (idempotent, source='seed', saat pertama calendar-view
  diminta / saat tick persiapan):** libur nasional 19 tanggal — 25 Des
  2026 + 18 hari 2027 (SKB 3 Menteri 2027 No. 1205/2026, No. 3/2026,
  No. 2/2026, 15 Sep 2026; SKB 2026 No. 1497/2025, No. 2/2025, No. 5/2025,
  19 Sep 2025 — diverifikasi dari teks SKB + Kemenag; daftar lengkap di
  `SEED_HOLIDAYS` di services.py) — dan event belanja 12 tanggal/tahun
  (Harbolnas 12 Des + tanggal kembar 11.11 s.d. 1.1, keterangan nyata per
  event). **Yang SENGAJA tidak di-seed:** cuti bersama (saat cuti bersama
  audiens justru online — hari itu tetap jalan; owner bisa menambah manual);
  tanggal 2028+ di luar jendela (seed mencakup hari ini s.d. +400 hari).
  Catatan: Menag menyatakan tanggal Idul Fitri bisa bergeser (ditetapkan
  Keputusan Menteri Agama) — owner bisa memperbaiki lewat UI Holidays.
  Event seed tidak bisa dihapus permanen lewat UI (seed akan memasukkannya
  lagi saat kalender dibuka — tertulis di UI).
- **Onboarding Wizard: checklist per project (tambahan 12).** Kartu
  "Checklist — Onboarding Wizard Progress" tetap menampilkan langkah akun
  di atas; di bawahnya seksi "Project Checklists": daftar project (dari
  `ov.projects`, tanpa fetch ulang daftar) — tiap baris nama + progress bar
  + teks progres + chevron ▸/▾. Klik baris → EXPAND: checklist project
  diambil LAZY via `GET /api/projects/{id}/checklist` yang sudah ada
  (TIDAK ada endpoint baru) dan di-cache di `state` selama halaman ini
  (expand kedua tidak fetch ulang); tampil dengan gaya `.check` yang sama
  seperti halaman project, READ-ONLY (tidak ada Mark done — item jadi done
  otomatis dari state nyata) + tombol "Open project". Tombol "Show less"
  + klik baris lagi menutup. State expand disimpan di `state`
  (module-level) supaya tidak hilang saat renderPage(). Bila belum ada
  project: "Belum ada project." Bila fetch gagal: pesan error kecil di
  bawah baris. Catatan: teks "X of Y selesai" di baris muncul setelah
  checklist project itu pertama kali dimuat (sebelumnya tampil persen
  progress) — karena pengambilan memang lazy sesuai perintah.

### Bug yang ditemukan & diperbaiki selama build ini

- **Deadlock tulis SQLite (besar):** `leader_tick` memanggil `_leader_log()`
  (membuka koneksi sendiri) dari DALAM blok `with connect()` yang sudah
  INSERT — dua penulis berebut kunci 30 dtk lalu "database is locked".
  Aturan tetap: jangan pernah memanggil helper yang membuka koneksi sendiri
  selagi transaksi tulis masih terbuka (`log_activity` sudah mendukung
  `conn=conn` untuk alasan yang sama). Ditambah: "Planner" masuk ke daftar
  agen default (kind "plan" sebelumnya tidak punya agen → pesan bootstrap
  leader yang mengklaim Planner ditugaskan adalah klaim palsu sebelum ini).
- **Test menulis sqlite tanpa commit sebelum memanggil API** (2 tes Action
  Center): koneksi mentah menahan write lock → API INSERT "database is
  locked" 30 dtk. Perbaiki: commit + close sebelum panggilan API.
- **`POST /api/bibles` mengabaikan field `rules`** (Pydantic extra diabaikan)
  — aturan harus dibuat lewat `POST /api/bibles/{id}/rules` (balasan
  memakai key `rule_id`, bukan `id`); 2 tes diperbaiki.
- **`sqlite3.Row` tidak punya `.get()`** — `build_calendar_view` memakai
  `c.get("status")` → AttributeError; diganti `c["status"]`.
- **Isolasi tes: koneksi YouTube 'connected' mencemari tes lain (3 Des).**
  DB tes dipakai bersama satu sesi; tes-tes baru membuat koneksi YouTube
  'connected' di akun owner, lalu (a) `check-video` lebih memilih oauth
  daripada cookie → 2 tes cookie gagal; (b) `_start_and_callback`
  meng-assert tepat 1 koneksi oauth → 4 tes oauth gagal; (c) run pipeline
  (fallback legacy) menganggap `posted=True` → 2 tes tick/weekday gagal.
  Perbaiki di TES (bukan di kode app): tes yang membuat koneksi 'connected'
  kini memakai akun kedua sendiri-sendiri (`second_user` + email unik per
  tes: connection_platforms, leader_tick refresh/run-pipeline/config-check/
  snapshot); tes Action Center (wajib akun owner — endpoint owner-only)
  membersihkan koneksi yang dibuatnya lewat fixture autouse (hapus
  `id > MAX(id)` sebelum tes); tes galeri di `test_projects.py` tidak lagi
  meng-assert jumlah holiday == 1 karena seed kalender sudah mengisi
  25 Des (Natal) — assert kehadiran holiday yang ditambahkan. Pelajaran:
  tes yang membuat koneksi 'connected' untuk akun owner harus membersihkan
  atau memakai akun sendiri.
- **Rollback snapshot gagal FK (3 Des).** Rollback menghapus
  `("agents", "tasks", "schedules")` berurutan — `DELETE FROM agents` gagal
  `FOREIGN KEY constraint failed` karena `tasks.agent_id REFERENCES
  agents(id)` (migrasi build ini) dan tick bootstrap sudah meng-assign task
  ke agen. Perbaiki: hapus tasks DULU (`"tasks", "agents", "schedules"`),
  dan rollback kini MEMPERTAHANKAN assignment agen (petakan id agen lama →
  id baru saat insert ulang; task tanpa agen di snapshot → NULL).
  `test_backup_snapshot_rollback_archive` kini juga meng-assert task yang
  direstore masih punya `agent_name`.

### Keterbatasan yang jujur (tambahan 10 + yang sudah ada)

- **Generasi video async TIDAK ada di tick** — task video hanya menyiapkan
  prompt video (`video_prompt_ready`); file video tidak dibuat di tick.
- **Upload YouTube BELUM DIIMPLEMENTASIKAN (koreksi 3 Des 2026)** — tick
  hanya me-refresh token dan menjalankan pipeline internal; `posted`
  SELALU False. Sebelum koreksi ini, run mengklaim `posted=True` +
  "ter-posting" hanya karena ada koneksi connected, padahal tidak ada
  pengiriman apa pun — klaim palsu itu sudah diperbaiki (lihat
  "Koreksi klaim ter-posting" di bawah) dan tesnya melarangnya kembali.
- **Tick tiap 5 menit** (loop latar) + tick manual
  (`POST /api/projects/{id}/leader/tick`).
- **Balasan chat tetap teks model** — yang dijamin adalah data (snapshot/DB)
  dan angka/count/log dari eksekusi nyata; model tetap bisa salah kata.
- **Model kecil tetap bisa sesekali mengulang** (tambahan 8) — kini dipotong
  param + didedup + tidak tersimpan.
- **Pembuatan project menunggu tick awal** (tambahan 2) — bila provider
  lambat/down, pembuatan terasa lambat.
- **Fallback field-kosong modal edit project hanya di JS** (tambahan 6) —
  tidak ada tes browser otomatis.
- **Platform tanpa metode koneksi terverifikasi** (tambahan 7): facebook,
  instagram, x, pinterest, thread, shopee, tiktok, email, gdrive, calendar
  — belum ada probe verifikasi yang bekerja untuk mereka.
- **Tidak ada auto-resume tugas seperti ASY** (tambahan 4) — disengaja,
  HAFIZTECH tidak punya kaitan tugas-diblokir-oleh-aksi.
- **UI expand/collapse checklist project (tambahan 12) diverifikasi manual
  setelah deploy** — bukan oleh tes otomatis (tes hanya membuktikan endpoint
  checklist mengembalikan data yang sesuai state nyata).

### Koreksi klaim "ter-posting" (3 Des 2026, ditemukan saat verifikasi live)

- **Yang salah:** `services.run_schedule_now` menganggap jadwal
  "ter-posting" (`posted=True`, log "ter-posting ke platform yang
  terhubung", task `posted:True`, `content_stats.posts` +1, pesan inbox
  "ter-posting") hanya karena tugas menyebut platform yang punya koneksi
  `connected` yang efektif — padahal fungsi itu TIDAK PERNAH mengunggah
  apa pun ke platform mana pun. Tes lama (`test_projects.py`,
  `test_leader_tick.py`) mengabadikan perilaku ini sebagai "benar".
- **Dampak live:** satu jalan perdana Shorts Domang's World (tick pertama,
  3 Des 2026 03:10 WIB) tercatat "ter-posting" di log, inbox, dan task,
  serta `content_stats.posts` = 1 untuk 2026-12-02 — padahal TIDAK ADA
  video yang diunggah ke YouTube. Baris-baris riwayat itu tetap ada di DB
  live (tidak ditulis ulang) dan harus diabaikan; owner sudah diberitahu.
- **Perbaikan:** `posted` kini SELALU `False` sampai upload nyata
  diimplementasikan; `note` menjelaskan alasannya (akun terhubung tapi
  upload belum diimplementasikan / tidak ada akun terhubung / tugas tidak
  menyebut platform); tidak ada lagi pesan inbox "ter-posting", tidak ada
  penambahan `posts`. Tes diperbarui + tes baru
  `test_schedule_run_never_claims_posted_without_upload` melarang klaim
  ini kembali (assert: posted False, tanpa "ter-posting" di log/inbox/
  task, `posts` == 0 — walau akun YouTube terhubung).

### Koreksi Action Center (3 Des 2026, ditemukan saat verifikasi live + tes)

- **Aksi conn- muncul lagi sesudah resolve "VERIFIED":** kondisi
  terhitung lama memakai ambang "kedaluwarsa dalam 3 hari". Token OAuth
  YouTube habis tiap jam dan di-refresh otomatis oleh tick, jadi aksi itu
  muncul terus-menerus dan langsung muncul lagi sesudah resolve berhasil
  — persis keluhan owner. Sekarang aksi conn- hanya muncul bila token
  SUDAH kedaluwarsa (yang benar-benar butuh owner / refresh); peringatan
  "segera habis" tetap ada di health Connection. Resolve conn- yang
  kedaluwarsa tetap mencoba refresh dulu, lalu verifikasi ulang.
- **Resolve conflict- memverifikasi bible yang salah:** id item
  `conflict-{rule_id}` membawa ID ATURAN, sedangkan verifikasi
  `bible_no_conflict` memakai ref itu sebagai ID BIBLE. Di DB segar
  keduanya kebetulan sama (1 = 1) sehingga tes lolos, tapi begitu ada
  bible/aturan lain, resolve mengembalikan 'verified' palsu. Sekarang
  resolve conflict- mengambil `bible_id` dari baris aturan itu dulu,
  baru memverifikasi bible yang benar.

## Tambahan 3 Desember 2026 — koneksi project edit/tambah/hapus + metode semua platform + attachment & media chatroom

Perintah owner 3 Des 2026 09:15–09:27 WIB, dikerjakan dalam satu commit.
Total tes: 218 pytest (173 + 45 baru: edit/hapus koneksi project 10,
Google/GitHub 14, sosial 13, attachment & media 8). Full suite dari
kondisi bersih HIJAU; `node --check app/static/app.js` lolos.

### 1. Koneksi project bisa diedit & ditambah via dropdown + dihapus

- `PUT /api/projects/{id}/connections/{conn_id}` `{"new_connection_id": N}`
  (ganti koneksi tertaut): lama harus tertaut (tidak → 404 "Koneksi tidak
  tertaut ke project ini"); N harus milik akun ini (tidak → 404); N harus
  platform yang SAMA (beda → 400); N harus status 'connected' (belum →
  400 jujur); N == lama → no-op `{"linked": true, "replaced": false}`;
  sukses → satu transaksi (hapus tautan lama + tambah baru + project_log
  "Koneksi #lama diganti dengan #baru untuk project."). Endpoint
  link/unlink lama tidak diubah.
- Frontend kartu "Koneksi Platform" (halaman project): form "Tambah
  koneksi" — dropdown HANYA koneksi akun yang status-nya 'connected'
  (label "platform — account_name"; data dari GET yang sudah diambil
  halaman, tanpa endpoint baru) + tombol "Tambah" → POST link; bila yang
  dipilih sudah tertaut → pesan jujur "Koneksi itu sudah tertaut ke
  project ini." tanpa memanggil API; bila tidak ada koneksi connected →
  "Belum ada platform yang terkoneksi — hubungkan dulu di menu
  Connection." (teks lama "Belum ada koneksi di akun ini" bila akun
  memang belum punya koneksi apa pun). Tombol "Edit" per baris tertaut →
  modal (openModal/closeModal) berisi koneksi 'connected' platform yang
  SAMA (tidak termasuk yang sedang tertaut) + Simpan/Batal; bila tidak
  ada pengganti → "Tidak ada koneksi {platform} lain yang terkoneksi
  untuk diganti." (tanpa tombol Simpan).
- Tombol "Hapus" (merah) per baris koneksi — menghapus KONEKSI ITU
  SENDIRI dari akun (bukan sekadar Lepas): konfirmasi dua langkah di
  halaman ("Yakin hapus?" + peringatan "Menghapus koneksi {platform}
  ({account_name}) dari AKUN — bukan hanya dari project ini. Project
  lain yang memakai koneksi ini juga kehilangan aksesnya; token OAuth
  dicabut.") → `DELETE /api/connections/{id}?confirm=true` (endpoint
  yang sudah ada). "Lepas" tetap hanya unlink. Cascade
  `project_connections` (ON DELETE CASCADE + foreign_keys=ON)
  terverifikasi lewat tes: tautan ikut hilang, tidak ada orphan.

### 2–5. Metode Cookie/OAuth/API Key untuk semua 12 platform + verifikasi yang benar-benar jalan

- `PLATFORM_METHODS` (satu-satunya sumber kebenaran modal + validasi
  backend): youtube/gdrive/calendar/email/github = `["cookie","oauth","api"]`;
  fb/ig/x/pinterest/thread/tiktok = `["cookie","api"]`; shopee =
  `["cookie"]` saja.
- OAuth Google generik: `GET /api/connections/google/oauth/start?platform=...`
  + `GET /api/connections/google/oauth/callback`. Scope per platform:
  youtube seperti lama; gdrive `drive.readonly`; calendar
  `calendar.readonly`; email `gmail.readonly` (HANYA BACA — kirim email
  belum termasuk). Profil per platform: youtube channels.list mine;
  gdrive Drive about.get; calendar calendarList.list (primary);
  email Gmail users.getProfile. Alur YouTube lama
  (`/youtube/oauth/*`) DIPERTAHANKAN apa adanya — koneksi live id 5 +
  refresh-nya tidak disentuh. Helper refresh digeneralisasi
  (`_google_refresh_tokens`; nama lama `_youtube_refresh_tokens` tetap
  bisa diimpor — dipakai owner.py + services.py). Tick leader
  me-refresh token OAuth youtube/gdrive/calendar/email yang hampir habis
  (GitHub tidak masuk: tokennya tidak kedaluwarsa).
- OAuth GitHub: `GET /api/connections/github/oauth/start` +
  `/callback` (scope minimal `read:user`; token tidak kedaluwarsa,
  `expires_at` NULL, tanpa refresh token). Env baru
  `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` (`settings.github_oauth_configured`;
  BELUM diisi — tombol memberi 503 jujur). Hapus koneksi OAuth GitHub
  mencabut token di GitHub (`DELETE /applications/{client_id}/token`,
  Basic auth; best-effort).
- Email: metode kunci BUKAN "API Key" melainkan "App Password (SMTP)" —
  Gmail API tidak menerima API key untuk mailbox (users.getProfile wajib
  OAuth). Probe SMTP login ke smtp.gmail.com:587 (STARTTLS) dengan
  (account_name sebagai alamat email + api_key sebagai app password);
  sukses → "Login SMTP Gmail berhasil."; gagal auth → "Gmail menolak app
  password (periksa kembali)."; bukan gmail.com → "SMTP hanya mendukung
  Gmail untuk saat ini." (status tidak berubah). Password TIDAK PERNAH
  masuk log/pesan error.
- API Shopee TIDAK ditawarkan: Shopee Open API butuh partner_id +
  partner_key + shop_id + access_token + signature HMAC — satu field
  kunci tidak mungkin lolos verifikasi, jadi menawarkannya berarti
  berbohong.
- Probe cookie memakai penanda login NYATA dari riset HTML logged-out
  3 Des 2026 (curl dari VM): YouTube `"isLoggedIn":true/false`; GitHub
  `<meta name="user-login" content="...">` (kosong = logout); Meta
  (fb/ig/thread) `CurrentUserInitialData` `USER_ID:"0"` = logout,
  `USER_ID` angka lain = login; X link onboarding login =
  logout, `pbs.twimg.com/profile_images` (avatar) = login; Pinterest
  `"is_authenticated":true/false`; Google (drive/calendar/gmail) redirect
  ke accounts.google.com = logout.
- Cookie yang TIDAK BISA diverifikasi otomatis (tidak ada penanda login
  yang andal di HTML-nya): Cookie Shopee, Cookie TikTok, Cookie Drive,
  Cookie Kalender, Cookie Gmail. Probe tetap memanggil halaman nyata,
  tapi hasilnya SELALU "Tidak bisa memastikan status login dari jawaban
  X." dan status tetap 'unverified'. Bukan ditebak valid, bukan ditebak
  mati. Penanda positif untuk ketiganya belum ditemukan — bila nanti
  ditemukan, probe bisa ditingkatkan.

### Matriks verifikasi (tes dua arah, mock HTTP/SMTP — tanpa jaringan)

| platform | api valid → connected? | api tidak valid → ditolak jujur? | cookie valid → connected? | cookie tidak valid → ditolak jujur? | catatan |
|---|---|---|---|---|---|
| youtube | Ya | Ya (HTTP 400) | Ya (`isLoggedIn`) | Ya (`false` → error) | oauth: Ya (channel) |
| gdrive | Ya | Ya (HTTP 400) | TIDAK BISA | Ya (redirect accounts.google.com → error) | oauth: Ya (about); key hanya data publik |
| calendar | Ya | Ya (HTTP 400) | TIDAK BISA | Ya (redirect → error) | oauth: Ya (calendarList) |
| email | Ya (SMTP login) | Ya (auth gagal → error) | TIDAK BISA | Ya (redirect → error) | oauth: Ya (getProfile, readonly); kunci = App Password SMTP |
| github | Ya | Ya (HTTP 401) | Ya (`user-login` berisi nama) | Ya (kosong → error) | oauth: Ya (/user, read:user) |
| fb | Ya | Ya (HTTP 401) | Ya (`USER_ID` non-nol) | Ya (`"0"` → error) | — |
| ig | Ya | Ya (HTTP 401) | Ya (`USER_ID` non-nol) | Ya (`"0"` → error) | — |
| x | Ya | Ya (401; 403 = token aplikasi tidak cukup, butuh token pengguna) | Ya (avatar `profile_images`) | Ya (link login → error) | — |
| pinterest | Ya | Ya (HTTP 401) | Ya (`is_authenticated:true`) | Ya (`false` → error) | — |
| thread | Ya | Ya (HTTP 401) | Ya (`USER_ID` non-nol) | Ya (`"0"` → error) | — |
| tiktok | Ya | Ya (HTTP 401) | TIDAK BISA | TIDAK BISA (selalu "tidak bisa memastikan") | — |
| shopee | TIDAK DITAWARKAN | — | TIDAK BISA | TIDAK BISA (selalu "tidak bisa memastikan") | API butuh partner + signature HMAC |

Pembuktian penuh tiap metode di live butuh kredensial asli owner
("butuh kredensial asli owner") — tes mock membuktikan jalur kodenya,
bukan platform live-nya. Parent memverifikasi live dengan kredensial
dummy sesudah deploy memakai matriks ini.

### 6. Attachment & media chatroom

- `POST /api/chatrooms/{id}/messages` menerima multipart/form-data:
  field teks (opsional) + 1–5 file per pesan, maks 20 MB per file.
  Allowlist: gambar (jpg/png/gif/webp), video (mp4/webm/mov), audio
  (mp3/wav/ogg), dokumen (pdf/txt/md); executable (.exe/.sh/.bat/.js/
  .py/dll) ditolak 400 jujur. File adalah DATA — tidak pernah
  dieksekusi; leader tidak boleh auto-run/install dari attachment.
  Simpan di `<parent-direktori-DB>/chat_uploads` (env `CHAT_UPLOADS_DIR`;
  di Docker `/app/data/chat_uploads`, persisten lewat volume). Nama
  server = UUID + ekstensi aman; path dari user tidak pernah dipercaya
  (proteksi path traversal). Kolom baru `chat_messages.attachments`
  (JSON array `{stored_name, original_name, mime, size, kind}`; migrasi
  PRAGMA). Jalur JSON text-only tetap jalan (pesan tanpa file tidak
  berubah).
- `GET /api/chatrooms/{id}/messages/{msg_id}/attachment/{stored_name}` —
  hanya pemilik chatroom (akun lain → 404); Content-Type benar;
  inline untuk media, attachment untuk unduhan.
- Gambar: intent "buatkan/generate/gambarkan/lukis/desain + gambar/foto/
  ilustrasi/poster/logo" → model image router (`POST {base_url}/
  images/generations`; tangani respons URL maupun base64; byte diunduh
  server, disimpan sebagai attachment pada balasan assistant). Tidak ada
  model gambar terdaftar → balasan jujur "belum ada model gambar yang
  terdaftar" (jangan pernah mengarang). Gagal → catatan jujur kenapa.
  Intent dicek SETELAH jalur keyword/approval yang sudah ada, supaya
  "hapus gambar" tetap memicu approval.
- Video (ASYNC): intent "buatkan/generate + video/klip/film/animasi" →
  tabel baru `media_jobs` (id, chatroom_id, account_id, kind 'video',
  prompt, status pending/running/done/failed, provider_id, model,
  provider_job_id, result_message_id, error, created_at, updated_at) +
  balasan langsung "Video sedang dibuat — nanti ana kirim di sini bila
  selesai." Poller latar baru di main.py tiap 60 detik (env
  `HAFIZTECH_MEDIA_POLLER=0` mematikan): submit `POST /v1/videos`
  (alur muse2api — model, prompt, duration 6, aspect_ratio 16:9; lihat
  muse2api-video.mjs) → poll `GET /v1/videos/{id}` → selesai: unduh mp4,
  simpan attachment, pesan follow-up ASSISTANT di chatroom yang sama
  (unread → badge Prompts menghitungnya); gagal / melewati 30 menit →
  pesan follow-up assistant dengan alasan gagal yang jujur. TIDAK PERNAH
  video palsu. Tidak ada model video terdaftar → balasan jujur, job TIDAK
  dibuat.
- Leader hanya menerima METADATA attachment (nama, jenis, ukuran) di
  system prompt + history — TIDAK dikirim sebagai image_url, karena
  sistem tidak punya penanda model mana yang mendukung vision; mengklaim
  bisa melihat gambar tanpa bukti berarti berbohong. Bila owner bertanya
  isi gambar/file, leader menjawab jujur hanya dari info file-nya.
- Frontend (pageChatroom): tombol Attach + chip preview (nama + ukuran +
  tombol hapus) sebelum kirim; pesan boleh file-saja; render gambar
  inline (klik → buka penuh), `<video controls>`, `<audio controls>`,
  file lain tautan unduh; hint "maks 20 MB per file". Poll pesan tiap 5
  detik selama halaman terbuka (video selesai + balasan leader muncul
  tanpa refresh manual; berhenti sendiri bila halaman ditinggalkan);
  indikator "Membuat video…" selama ada media job pending (dari
  `media_jobs` di respons `GET /api/chatrooms/{id}`).
- Dependensi baru: `python-multipart==0.0.34` (requirements.txt;
  dibutuhkan `request.form()`).

### Langkah parent yang tertunda (butuh browser/keputusan owner)

1. Daftarkan redirect URI baru di Google Cloud Console pada client
   "hafiztech":
   `https://hafiztech.masyamin.biz.id/api/connections/google/oauth/callback`
   (untuk OAuth gdrive/calendar/email; alur YouTube lama tidak butuh
   ini). Sampai terdaftar, Google menolak dengan `redirect_uri_mismatch`.
2. Buat GitHub OAuth App di akun owner (GitHub → Settings → Developer
   settings → OAuth Apps; Authorization callback URL:
   `https://hafiztech.masyamin.biz.id/api/connections/github/oauth/callback`)
   lalu isi `GITHUB_CLIENT_ID` + `GITHUB_CLIENT_SECRET` di env Dokploy
   aplikasi hafiztech, lalu redeploy.
3. Verifikasi live dengan kredensial dummy sesudah deploy (pakai matriks
   di atas); bukti penuh tiap metode butuh kredensial asli owner.

### Keterbatasan yang jujur (tambahan ini)

- Cookie Shopee, TikTok, Drive, Kalender, Gmail: belum bisa diverifikasi
  otomatis (tidak ada penanda login yang andal di HTML-nya) — lihat §2.
- API Shopee belum ditawarkan (butuh kredensial partner + signing HMAC).
- Vision: leader tidak melihat isi gambar (hanya metadata file) — lihat §6.
- Kirim email lewat koneksi Gmail belum termasuk (OAuth gmail.readonly).
- Video chatroom selalu 16:9, durasi 6 detik (default muse-video);
  durasi/aspect-ratio belum bisa dipilih owner dari chat.

## Tambahan 3 Desember 2026 — aturan leader 7: cakupan task 3 hari ke depan

Perintah owner 3 Des 2026 11:24 WIB: untuk task di project yang berjalan,
harus selalu update setidaknya untuk +3 hari ke depan sudah ada.

### Yang berubah

- `DEFAULT_LEADER_RULES` (`app/services.py`) sekarang 7 aturan. Aturan 7
  (teks persis perintah owner):
  "Tugas project yang berjalan harus selalu diperbarui sehingga minimal 3
  hari ke depan sudah ada/terjadwal."
  Aturan ini mengalir ke system prompt leader lewat `merged_leader_rules`
  (sudah ada — diverifikasi tes, bukan asumsi); owner bisa mengubahnya
  lewat `GET/POST /api/owner/leader-rules` seperti aturan lain.
- Penegakan di leader tick, langkah baru (h) sesudah persiapan kalender
  (g), sebelum ringkasan (f) — hanya untuk project yang berjalan
  (`automation_enabled = 1`):
  - Jendela = hari ini+1 s.d. hari ini+3, di timezone project.
  - Satu hari dianggap tertutup bila: ada jadwal aktif yang jatuh di hari
    itu (hari mingguan cocok, di timezone jadwal sendiri), ada baris
    `content_calendar` untuk tanggal itu, atau ada task yang menyebut
    tanggal itu di judulnya (mis. task persiapan kalender/event).
  - Hari libur (`holidays`) dilewati — tidak dibuatkan task (libur = tidak
    ada aktivitas, sesuai aturan kalender).
  - Tiap hari yang masih kosong mendapat SATU task persiapan kind `plan`
    (agen Planner): judul `Persiapan konten YYYY-MM-DD: rencanakan dan
    siapkan tugas hari itu` — jujur merencanakan, bukan mengklaim konten
    sudah ada. Task dibuat SETELAH content check (d), jadi dieksekusi di
    tick berikutnya, sama seperti task persiapan kalender.
  - Idempotent dua lapis: cek cakupan dulu (task persiapan dari tick
    sebelumnya menutup harinya lewat judul bertanggal), lalu cek judul
    persis sebelum insert — tick kedua tidak membuat duplikat.
  - Tiap task yang dibuat dicatat di Log project
    (`Cakupan 3 hari: task '...' dibuat — hari itu belum ada jadwal/task.`)
    dan dihitung di `tasks_created`/`tasks_assigned` ringkasan tick.
  - TIDAK menyentuh jadwal, TIDAK mengubah task yang ada, TIDAK
    mem-publish apa pun.
- Blueprint §11 dicatat satu baris: aturan leader 7 disepakati 3 Des 2026.

### Matriks verifikasi (tes, mock model — tanpa jaringan)

| Tes | Hasil |
| --- | --- |
| `test_leader_rules_default_and_roundtrip` — default kini 7 aturan, aturan 7 teks persis | ✅ lolos |
| `test_leader_rules_include_three_day_coverage` — 7 aturan di API + aturan 7 ada di system prompt leader | ✅ lolos |
| `test_tick_creates_prep_tasks_for_uncovered_days` — project tanpa jadwal + otomatisasi ON: tick 1 membuat tepat 3 task persiapan (kind plan, agen Planner, judul bertanggal hari+1..+3), tercatat di Log; tick 2 `tasks_created == 0`, tetap 3 task (tidak duplikat) | ✅ lolos |
| `test_tick_no_prep_tasks_when_window_covered` — (a) jadwal harian menutup semua hari → 0 task persiapan; (b) `content_calendar` menutup semua hari → 0 task persiapan | ✅ lolos |
| `test_tick_coverage_respects_weekday_schedule_and_holiday` — jadwal hanya Senin: hari lain dalam jendela dibuatkan task, hari libur tidak | ✅ lolos |
| `test_tick_coverage_skipped_when_automation_off` — tick manual project otomatisasi OFF: 0 task persiapan | ✅ lolos |
| Full suite: `node --check app/static/app.js && .venv/bin/python -m pytest tests/ -q` | ✅ **223 passed** (218 sebelumnya + 5 baru) |

### Keterbatasan yang jujur (tambahan ini)

- Cakupan hari dinilai dari jadwal/task/kalender yang tercatat di DB —
  bila owner merencanakan konten di luar HAFIZTECH (mis. catatan kertas),
  leader tidak tahu dan tetap membuat task persiapan.
- Task persiapan dieksekusi Planner di tick berikutnya lewat model chat
  (membuat rencana di memory project); isi rencana bergantung pada model
  yang terkonfigurasi, dan eksekusi gagal tetap mengikuti aturan retry
  maks 3x lalu eskalasi ke owner.
- Aturan lama (6 aturan) yang sudah diubah owner lewat API TIDAK otomatis
  mendapat aturan 7 — aturan 7 hanya masuk ke default; akun yang sudah
  menyimpan aturan custom perlu menambahkannya sendiri lewat halaman
  Aturan Leader (atau reset ke default).

## Tambahan 3 Desember 2026 — dua perubahan tampilan (ikut commit 9fe061b3)

Perintah owner 11:40 dan 11:43 WIB; keduanya frontend saja (`app/static/app.js`), tidak mengubah backend.

### 1. Project → Koneksi Platform: list hanya yang tertaut
- List di kartu "Koneksi Platform" halaman project kini hanya menampilkan koneksi yang `linked` (tertanda "Tertaut", dengan tombol Lepas/Edit/Hapus).
- Koneksi yang belum tertaut tidak muncul di list — hanya ada di dropdown "Tambah koneksi" saat mau menambahkan. Dropdown hanya berisi koneksi `connected` yang belum tertaut.
- Bila belum ada yang tertaut: "Belum ada koneksi yang tertaut ke project ini — tambah dari dropdown di bawah." Bila semua yang terkoneksi sudah tertaut: "Semua koneksi yang terkoneksi sudah tertaut ke project ini."
- Endpoint `GET /api/projects/{id}/connections` tidak berubah (tetap mengembalikan semua koneksi akun + flag `linked`); modal Edit tetap bisa memilih kandidat belum tertaut se-platform.

### 2. Owner Space → Checklist onboarding bisa di-expand/collapse
- Blok "Checklist — Onboarding Wizard Progress" kini seperti Project Checklists di bawahnya: default TERTUTUP (satu baris: judul + "N of M selesai" + panah ▸), klik baris untuk membuka ke-9 langkah + tombol "Show less" untuk menutup.
- State tersimpan di `state.ownerOnbExpanded` supaya tidak hilang saat halaman di-render ulang; binding "Mark done" dipindah ke dalam render section.

### Verifikasi
| Pemeriksaan | Hasil |
| --- | --- |
| `node --check app/static/app.js` | ✅ lolos |
| Full suite (bersama aturan leader 7) | ✅ **223 passed** |
| Live: cek isi `app.js` yang disajikan server sesudah redeploy mengandung `data-onb-toggle` + `_linkedConns` | (diisi saat verifikasi live) |

## Tambahan 3 Desember 2026 — Enter di chat jadi baris baru

Perintah owner 11:51 WIB (chatroom/Prompts).

- Kotak tulis pesan di chatroom diubah dari `<input>` satu baris menjadi `<textarea rows="2">` (bisa ditarik lebih tinggi); handler lama "Enter = kirim" dihapus — Enter kini memasukkan baris baru seperti biasa, pesan hanya terkirim lewat tombol **Send**.
- Pesan multi-baris tampil benar: `.msg` sudah `white-space:pre-wrap` di `style.css` (tidak diubah). Keterangan "Enter = baris baru; kirim pakai tombol Send." ditambahkan di teks bantuan bawah kotak chat.
- Tidak mengubah login (Enter di kolom kode/email tetap submit — itu perilaku yang benar di sana) dan tidak mengubah backend/pengiriman pesan.

## Tambahan 3 Desember 2026 — daftar kalender mengikuti bulan yang terlihat

Perintah owner 11:56 WIB (tab Calendar project).

- Tiga daftar di bawah kalender bulanan — Event Kalender, Content Calendar, Holidays — kini HANYA menampilkan item yang tanggalnya ada di bulan yang terlihat di kalender atas (`state.calMonth`). Ganti bulan dengan Prev/Next → ketiga daftar ikut ganti (seperti kalender biasa).
- Implementasi frontend saja (`app/static/app.js`, tab calendar): ketiga daftar dipindah ke wadah `ev-list-wrap` / `cal-list-wrap` / `hol-list-wrap` dan dirender fungsi `drawMonthLists()` (filter `(tanggal).slice(0,7) === state.calMonth`); tombol Prev/Next memanggilnya sesudah `drawCal()`; tombol Delete diikat di dalam `drawMonthLists()` supaya tetap terikat tiap render ulang.
- Bila bulan yang terlihat kosong: "Belum ada event di <Bulan Tahun>." / "Belum ada konten terjadwal di <Bulan Tahun>." / "Belum ada hari libur di <Bulan Tahun>." Form Tambah Event / Add Content / Add Holiday tidak berubah dan tetap di tempatnya. Legenda show/hide jenis tetap hanya memengaruhi titik di grid, bukan daftar (perilaku lama dipertahankan).

## Tambahan 3 Desember 2026 — Action Center sepenuhnya otomatis (tanpa "Buat Aksi")

Perintah owner (dua perintah): (1) hapus pembuatan aksi manual; (2) Action Center sepenuhnya otomatis seperti ASY Company.

### 1. Pembuatan manual dihapus
- Endpoint `POST /api/owner/action-center` + model `ActionItemIn` dihapus dari `app/routers/owner.py` (POST ke path itu kini 405).
- Form "Buat Aksi" di Owner Space (`app/static/app.js` pageOwner: Title/Why/Project/Risk/Steps/Deadline/Verify method/Verify ref + tombol "Buat Aksi" + handler `ac-create`) dihapus; subtitle Action Center kini "Hal yang perlu perhatian Anda — muncul otomatis dari kondisi sistem & project."
- Yang dipertahankan untuk data lama: `GET /api/owner/action-center` (stored item tetap tampil), `POST /{id}/complete` (auto-retest → VERIFIED/NEEDS_ATTENTION), `DELETE /{id}` (cancel stored item). Tidak ada jalur pembuatan manual baru di mana pun.

### 2. Sumber terhitung baru (di `_computed_actions`, gaya ASY: id deterministik, langkah persis, verifikasi lewat `/resolve`)
Empat sumber lama tidak berubah: `conn-` (koneksi kedaluwarsa), `sched-` (jadwal gagal), `conflict-` (aturan bible bertentangan), `prov-` (provider tanpa kunci). Tiga sumber baru:
- **`appr-` — approval menunggu keputusan.** Satu item per approval `status='pending'` (join chatroom untuk `project_id`). Langkah: "Buka chatroom > putuskan approval (Approve/Reject)." Verifikasi `approval_decided`: approval sudah tidak pending (approved/rejected); masih pending → needs_attention.
- **`task-` — tugas butuh owner.** Satu item per task `status IN ('failed','needs_owner')` dengan `project_id`. Langkah: "Buka project > Tasks > perbaiki atau tutup tugas." Verifikasi `task_ok`: task sudah tidak failed/needs_owner.
- **`ready-` — gap readiness per project.** Satu item per gap checklist project, HANYA dari `compute_checklist` yang sudah ada (tidak ada aturan readiness baru): `ready-{pid}-bible` (belum ada bible di-assign), `ready-{pid}-template` (niche/template belum dipilih), `ready-{pid}-leader` (leader belum ada — praktis tidak pernah terjadi karena leader otomatis dibuat), `ready-{pid}-schedule` (otomatisasi ON tapi belum ada jadwal). Verifikasi `readiness_gap` dengan ref `project_id:key` — cek ulang kondisi checklist yang sama secara live. Cakupan yang sengaja dibatasi: gap koneksi & provider adalah level akun, bukan per project (prov- sudah menangani provider tanpa kunci; koneksi ditangani halaman Connection), jadi tidak dibuat per project; gap jadwal hanya jadi aksi bila otomatisasi project ON — project yang sengaja manual tidak ditegur karena belum ada jadwal.
- Resolve: `POST /api/owner/action-center/{id}/resolve` kini menerima `appr-`/`task-`/`ready-` juga (frontend `data-ac` mengarahkan semua id terhitung ke `/resolve`); parse `ready-{pid}-{key}` dipisah karena ref-nya majemuk. Ref yang tidak ada → 200 needs_attention dengan alasan jujur ("approval/task/project tidak ditemukan"), konsisten dengan `sched-`/`prov-`; kind/key tidak dikenal → 404.

### Matriks verifikasi
| Tes | Hasil |
| --- | --- |
| `test_manual_create_endpoint_gone` — POST pembuatan → 405; GET tetap jalan; "Buat Aksi"/`ac-create` tidak ada di `app.js` | ✅ |
| `test_computed_appr_appears_and_resolves` — approval pending muncul; resolve saat pending → needs_attention; sesudah decide → hilang dari list + resolve verified | ✅ |
| `test_computed_task_appears_and_resolves` — task needs_owner muncul; resolve → needs_attention; sesudah done → hilang + resolve verified | ✅ |
| `test_computed_ready_gaps` — project baru: ready-bible + ready-template muncul, leader/schedule tidak (leader otomatis; otomatisasi OFF); assign bible + isi niche → hilang; otomatisasi ON tanpa jadwal → ready-schedule muncul; tambah jadwal → hilang + resolve verified | ✅ |
| `test_resolve_unknown_computed_id_404_or_honest_failure` — kind/key tidak dikenal → 404; ref tidak ada → needs_attention jujur | ✅ |
| Stored lama tetap bisa di-complete/di-cancel: `test_stored_complete_uses_verify_ref`, `test_verified_items_leave_actionable_list`, `test_delete_cancels_stored_item`, `test_readiness_reflects_open_actions_and_stuck_tasks` (kini menyisipkan stored item via SQL, bukan POST) | ✅ |
| Empat sumber lama tidak berubah: `test_resolve_sched_conflict_prov_no_422`, `test_action_center_shows_all_four_computed_types`, `test_connection_verify_fails_when_expired`, `test_resolve_conn_oauth_refreshes_first` | ✅ |
| Full suite: `node --check app/static/app.js && .venv/bin/python -m pytest tests/ -q` | ✅ **228 passed** (223 sebelumnya + 5 baru) |

### Keterbatasan yang jujur (tambahan ini)
- Gap koneksi & provider tidak dibuat sebagai item readiness per project (alasan cakupan di atas); bila akun tidak punya koneksi sama sekali, tidak ada aksi readiness yang mengingatkan — hanya checklist project yang menandainya.
- Item `ready-` tidak memfilter project yang diarsipkan (konsisten dengan `sched-` yang juga tidak memfilter); project arsip dengan gap tetap memunculkan aksi.

## Tambahan 3 Desember 2026 — UI responsif / mobile-friendly

Perintah owner 12:10 WIB (sesudah semua pekerjaan selesai): update UI supaya lebih responsif dan mobile-friendly TANPA mengubah sistem yang sudah ada. Backup dulu (owner bertanya apakah rollback GitHub sama amannya dengan backup — ya, GitHub = snapshot penuh tiap commit; tetap dibuat snapshot lokal juga).

- Backup lokal (SEBELUM edit apa pun): `~/workspace/hafiztech/backups/ui-responsive-2026-12-03/` — `style.css` + `app.js` (md5 terverifikasi sama dengan file live sebelum edit). Rollback GitHub: tiap commit = snapshot penuh; kembalikan = redeploy commit lama dari riwayat deployment Dokploy.
- CSS saja yang ditambah (akhir `app/static/style.css`, aturan desktop di atasnya TIDAK diubah): sidebar jadi off-canvas di layar <=1000px (fixed, geser keluar `translateX(-105%)`, muncul saat `body.nav-open`, overlay gelap di belakangnya); padding konten mengecil, judul mengecil, tombol/input target sentuh >=44px, font input 16px di HP (mencegah zoom otomatis iOS), baris flex boleh wrap, grid tidak meluber (`min-width:0`), kalender 7 kolom tetap muat di ~360px (sel 46px, titik 8px), modal/toast/login muat di layar kecil. Tabel SUDAH dibungkus `overflow-x:auto` sebelumnya — tidak diubah.
- JS minimal (`app/static/app.js`): tombol hamburger `&#9776;` di topbar (hanya tampil <=1000px, CSS), overlay penutup, fungsi global `toggleNav()` (class `nav-open` di `<body>` supaya tetap berlaku walau shell di-render ulang), `go()` menutup nav saat pindah halaman.
- TIDAK diubah: backend, API, teks/konten, perilaku apa pun, tampilan desktop (media query hanya aktif di layar sempit).
- Verifikasi: `node --check app/static/app.js` lolos; full suite **228 passed, 6 warnings** (1052 dtk — VM berat pasca-restart runtime, bukan karena tes gagal; satu run pertama terputus restart runtime di detik ke-41, diulang dari awal). Push commit `cad11268` (app.js + style.css + BUILD-REPORT.md); terverifikasi via raw GitHub (toggleNav/nav-overlay di app.js, nav-open di style.css). Deploy + cek viewport HP oleh parent.

## Tambahan 3 Desember 2026 — Mark All as Read di Menu Pesan

Perintah owner 17:07 WIB ("Tambahkan mark all as read di pesan").

- Menu Pesan kini punya tombol **Mark All as Read** di kedua daftar: Inbox dan Owner Messages. Tombol hanya muncul bila daftar itu masih punya pesan belum dibaca; sesudah ditekan, badge angka notif ikut hilang (Inbox) dan halaman di-render ulang.
- Backend (baru, `app/routers/prompts.py`): `POST /api/inbox/read-all` dan `POST /api/inbox/owner-messages/read-all` — menandai semua pesan akun itu yang masih unread (mengembalikan jumlah yang ditandai). Hanya milik akun sendiri; akun lain tidak tersentuh. Perilaku read dipertahankan: read-all owner message TIDAK meng-ack — popup "Sudah" tetap muncul sampai ditekan, sama seperti Mark as Read per pesan.
- Tes: 5 tes baru di `tests/test_inbox_read_all.py` (semua ditandai + hitungan nol; kosong → 0; isolasi antar akun; read-all owner message tidak meng-ack dan popup tetap). 14 tes file inbox terkait lolos (5 baru + 9 lama).

## Tambahan 3 Desember 2026 — Browser Lokal (Playwright/Chromium di dalam container) + Simpan Sesi ke Connection

Perintah owner 22:45 WIB ("Bisakah chat hafiztech dibuatkan browser seperti didalam chat muse?") + penegasan 22:47 WIB ("browser lokal di hafiztech bukan di luar. Krn firefox.masyamin.biz.id tidak terhubung secara sistem") + tambahan 22:52 WIB (login di browser lokal, cookie sesi diambil otomatis sesuai perintah dan dipasang ke Connection).

### Yang dibangun
- **Dockerfile + requirements.txt:** `playwright==1.62.1` (pin eksak — versi ini terverifikasi menyediakan Chromium native Linux ARM64, butuh 1.57+); build menjalankan `playwright install-deps chromium` + `playwright install chromium` dengan `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright` (browser di dalam image, bukan volume). Chromium jalan sebagai root → launch pakai `--no-sandbox` + `--disable-dev-shm-usage` + `--disable-gpu`.
- **Modul baru `app/browser_local.py`:** layanan async (Async Playwright — sync API tidak boleh jalan di thread event loop uvicorn). Satu sesi per akun (`asyncio.Lock` per akun); profil PERSISTEN per akun di `/app/data/browser_profiles/{account_id}` (login/cookie selamat dari redeploy); browser dibuka malas saat pertama dipakai; tutup otomatis bila idle >15 menit (dicek di tiap panggilan state/open); tutup eksplisit + retry sekali bila profil terkunci `SingletonLock` dari container sebelumnya. Screenshot disimpan sebagai file `/app/data/browser_profiles/shots/{account_id}/latest.png` (bukan base64 di JSON). URL dinormalisasi (tanpa skema → `https://`); host localhost / IP privat ditolak (SSRF guard). Fungsi: `playwright_status()`, `open_url()`, `act()`, `get_state()`, `close_session()`, `get_cookies()` (filter domain).
- **Router baru `app/routers/browser.py`** (daftar di `main.py`): `GET /api/browser/health`, `POST /api/browser/open`, `POST /api/browser/act` (click pakai selector atau koordinat relatif x/y 0..1 dari screenshot; type/key/scroll/back/forward/reload), `GET /api/browser/state`, `GET /api/browser/screenshot` (file PNG, path tetap per akun), `POST /api/browser/close`, `POST /api/browser/cookies/save`. Semua hanya untuk akun sendiri (profil/sesi/screenshot akun lain tidak bisa diakses).
- **Frontend (`app/static/app.js`, pageChatroom):** panel Browser lama (iframe noVNC Firefox eksternal + "Buka di tab baru") DIHAPUS, diganti panel Browser Lokal: bar URL + Go, Back/Forward/Reload/Tutup, tampilan screenshot live (poll `GET /api/browser/state` tiap 2 detik selama panel terbuka, gambar dimuat ulang hanya bila `shot_seq` berubah), klik pada gambar = klik di browser (koordinat relatif × viewport 1280×800), kotak ketik + tombol "Ketik + Enter". Bila health gagal, tampil pesan jujur "Browser lokal belum tersedia: <alasan>" — bukan panel rusak. Tombol **"Simpan sesi ke Connection"** + dropdown platform (diambil dari `GET /api/connections/platforms`, hanya yang metodenya memuat "cookie") + baris hasil verifikasi.
- **Terhubung secara sistem:** (a) perintah chat `browser: buka <url>` di handler pesan chatroom → backend navigasi + balasan berisi judul halaman + screenshot sebagai lampiran (pola intent detection media yang sudah ada); (b) `NO_BROWSER_RULE` di `prompts.py` diperbarui — leader BOLEH memakai browser LOKAL hanya atas perintah eksplisit owner, TIDAK BOLEH mengklaim pernah membuka Firefox eksternal; tes regresi lama `test_system_prompt_forbids_browser_claims` diperbarui ke aturan baru (tetap melarang klaim palsu).
- **Simpan sesi ke Connection (`POST /api/browser/cookies/save {platform}`, perintah chat `browser: simpan sesi <platform>`):** ambil `context.cookies()` lalu filter domain platform itu saja (peta domain di `PLATFORM_COOKIE_DOMAINS` — youtube→youtube.com, Google→google.com, github→github.com, dst.; cookie platform lain tidak pernah ikut), simpan ke `connections.cookie` (perbarui baris cookie terakhir platform itu, atau buat baris baru `auth_method='cookie'`, status awal `'unverified'`, nama akun `"<Label> (browser lokal)"`), lalu jalankan probe `_verify_connection` yang sudah ada (lewat `asyncio.to_thread`) dan kembalikan `{platform,label,connection_id,cookies_count,verified,status,detail,connection}`. Hanya jalan atas perintah eksplisit user (klik tombol / perintah chat) — TIDAK PERNAH ambil/pasang cookie otomatis diam-diam; sekadar membuka/menavigasi browser tidak membuat baris connection apa pun (diuji).

### Batasan jujur
- Tampilan live = screenshot polling tiap 2 detik, BUKAN video — tidak semulus browser di chat Muse; klik bekerja dari gambar, bukan dari DOM langsung.
- Satu sesi per akun; viewport tetap 1280×800; tidak ada multi-tab (satu halaman aktif).
- Cookie yang kedaluwarsa tetap harus login ulang di browser lokal, lalu simpan lagi (menimpa baris cookie platform itu).
- Platform yang probe cookie-nya tidak bisa memastikan — gdrive/calendar/email/tiktok/shopee — tetap dilaporkan jujur "tidak bisa memastikan" dan status tetap `'unverified'` (bukan `'connected'` palsu), sesuai keterbatasan yang sudah ada.
- Nilai cookie TIDAK PERNAH tampil di chat, log, toast, atau respons API (hanya nama platform + status + jumlah cookie); `_conn_view` sudah menutupi nilai cookie (`cookie_masked`).
- Image Docker membesar (Chromium + dependensi sistem, ratusan MB) dan build pertama lebih lama; render/otomatisasi berat di host kecil tetap dibatasi satu sesi per akun. Verifikasi live (apakah Chromium benar-benar jalan di container ARM64 Dokploy) dilakukan parent sesudah deploy — tes di VM ini memakai driver palsu.
- Tes: 22 tes baru di `tests/test_browser_local.py` (API + isolasi + idle/close + perintah chat + simpan sesi: filter domain, verifikasi terpanggil, gagal/`error`, tidak-bisa-memastikan/`unverified`, isolasi antar akun, tanpa perintah tidak ada penyimpanan). Satu smoke test browser asli, SKIP kecuali env `HAFIZTECH_BROWSER_SMOKE=1`.

## Perbaikan 3 Desember 2026 — Error "https://https://..." di Browser Lokal

Laporan user 23:34 WIB (screenshot): buka https://tiktok.com gagal —
toast "Gagal membuka https://https://tiktok.com: Page.goto:
net::ERR_NAME_NOT_RESOLVED" + "Request failed (500)".

- Diagnosis (verifikasi live): backend TIDAK menggandakan URL — POST
  /api/browser/open {"url": "https://tiktok.com"} di server live
  berhasil (redirect ke https://www.tiktok.com/). Alamat ganda berasal
  dari kolom URL di panel: poll 2 detik menimpa `lbUrl.value` dengan
  `st.url` selagi pengguna mengetik di HP, sehingga skema bisa tertulis
  dua kali. TikTok juga lambat render (screenshot awal hanya
  "Please wait..."), sehingga pengguna mencoba ulang.
- Perbaikan: (1) `_normalize_url` meruntuhkan skema ganda
  ("https://https://x" -> "https://x") dan memperbaiki "https:/x"
  (satu slash); (2) `lbRefresh` tidak lagi menimpa kolom URL saat
  kolom itu sedang fokus/diketik; (3) endpoint browser /open, /act,
  /cookies/save menangkap Exception tak terduga jadi 502 berisi pesan
  (bukan 500 kosong). Tes baru: 3 tes `_normalize_url` (skema ganda,
  satu slash, host biasa, host ditolak tetap ditolak).
- Tes: 258 passed, 1 skipped (255 + 3 baru).

## Perbaikan 4 Desember 2026 — Screenshot browser lokal tidak tampil (401)

Laporan user 08:13 WIB (screenshot): panel Browser Lokal menampilkan
URL + judul TikTok dengan benar, tapi gambarnya rusak — "browser sama
sekali tidak terbuka", baik lewat panel maupun perintah chatroom.

- Diagnosis: `lbShot.src = "/api/browser/screenshot"` memakai tag
  `<img>` biasa, yang tidak mengirim header Authorization. Endpoint
  screenshot menuntut token (CurrentAccount) — permintaan gambar selalu
  ditolak 401. Verifikasi live: GET /api/browser/screenshot tanpa
  token -> 401; dengan token -> 200 PNG. Sesi browser di server
  sebenarnya sudah terbuka (state open, URL + judul benar).
  Kekeliruan verifikasi 3 Des: ana hanya memeriksa screenshot lewat
  curl bertoken, bukan lewat render di browser — jadi cacat ini lolos.
  Mulai sekarang verifikasi tampilan harus di browser sungguhan.
- Perbaikan (frontend saja, backend tidak berubah): (1) screenshot
  diambil lewat fetch bertoken lalu ditampilkan sebagai blob URL
  (URL lama di-revoke); (2) cacat yang sama diperbaiki di lampiran
  chatroom — img/video/audio/tautan unduh memakai `data-auth` dan
  diambil lewat fetch bertoken oleh `authMedia()` (dipanggil tiap
  render pesan; blob lama di-revoke sebelum render ulang).
- Tes: 258 passed, 1 skipped (tidak ada tes backend baru — perubahan
  murni frontend; verifikasi via browser sungguhan setelah deploy).

## Perubahan 4 Desember 2026 — Tata letak baris ketik chat

Perintah user 08:20 WIB: tombol lampiran di kiri hanya ikon, tombol
Send di kanan saja.

- Baris ketik chatroom diubah: tombol lampiran (ikon penjepit kertas
  SVG, tanpa teks) di kiri, kotak ketik di tengah, tombol Send di
  kanan. ID elemen dan perilaku tidak berubah (klik ikon tetap membuka
  pemilih file; chip lampiran + teks bantuan tetap seperti semula).
- Tes: 258 passed, 1 skipped.

## Jalur Shorts YouTube Otomatis Penuh — 4 Desember 2026

Perintah user 08:31 WIB (pilihan "YouTube dulu — kejar Shorts otomatis
sampai terposting", target Minggu 6 Des 2026): project YouTube baru
harus otomatis siap (leader, agen, akun, video, sampai benar-benar
terposting). Dibangun di atas jalur yang sudah ada — leader tick 300
dtk, media job + poller 60 dtk (jalur yang sama dengan chatroom), dan
pola uploader Domang yang terbukti (`youtube_upload.py`: OAuth refresh,
resumable videos.insert, Made for Kids) — tanpa dependensi baru
(google-api-python-client TIDAK dipakai; upload memakai httpx mentah).

### (a) Bootstrap project YouTube (`app/routers/projects.py`)
- `create_project_record(..., timezone="Asia/Jakarta")` — endpoint
  `POST /api/projects` meneruskan `body.timezone`; pemanggil lain
  (from-template, chat "buatkan project") memakai default.
- Auto-taut koneksi YouTube, di transaksi yang sama dengan pembuatan
  project: bila akun punya TEPAT SATU koneksi YouTube berstatus
  'connected' -> INSERT `project_connections` + baris Log
  ("tertaut otomatis"); bila nol -> Log jujur ("Tidak ada koneksi
  YouTube yang terhubung — ..."); bila >1 -> Log jujur
  ("Ada N koneksi YouTube ... pilih salah satu di halaman project").
- Jadwal Shorts otomatis untuk project YouTube (template berkategori
  'youtube' ATAU niche menyebut youtube/shorts/short): bila template
  belum menyalin jadwal Shorts sendiri, dibuat jadwal
  "Shorts {nama}" Sen–Jum 06:00 di timezone project, tugas "Buat dan
  publish Short {nama} ke YouTube". Template Global Kids sudah punya
  "Daily Short" 18:00 -> tidak diduplikat. Project non-YouTube tidak
  berubah. Catatan: project template Quran (kategori youtube) juga
  mendapat jadwal Shorts — sesuai spesifikasi "project non-YouTube"
  sebagai satu-satunya pengecualian.

### (b) Task video leader (`app/services.py`)
- `create_video_job(account_id, chatroom_id, prompt, task_id=None,
  project_id=None)` — jalur pembuatan media job yang SAMA dengan
  chatroom (router_pick video, provider openai/deepseek, cek API key,
  INSERT media_jobs dengan kolom baru `project_id` + `task_id`,
  migrasi di `app/db.py`). `prompts.py::_start_video_job` sekarang
  mendelegasikan ke fungsi ini (satu jalur saja).
- Executor kind "video" ditulis ulang: job pending/running -> tunggu
  (tanpa duplikat); job done -> file diambil dari attachment pesan
  hasil poller (`_video_file_for_job`), disimpan sebagai memory kind
  'video_file' + task publish dibuat (`_create_shorts_publish_task`,
  idempotent per tanggal, judul "Publish Short YYYY-MM-DD ke
  YouTube"); job failed -> job baru (maks 3x) lalu needs_owner +
  inbox urgent; belum ada job -> prompt dibangun sekali
  ('video_prompt_ready') + job dibuat; tidak ada model/key -> hasil
  jujur, task tetap pending. Tick TIDAK PERNAH blokir menunggu video
  selesai — poller yang menyelesaikan, tick berikutnya mengambil file.
- Perbaikan bug yang ditemukan tes (4 Des): tiga jalur "menunggu"
  (video_masih_dibuat, publish menunggu koneksi, publish menunggu
  video) mengembalikan hasil tanpa mengubah status task — task
  tertahan di 'running' dan tidak pernah dieksekusi lagi (tick hanya
  mengambil task 'pending'). Ditambah helper `_park()` di
  `execute_agent_task` (kembalikan ke 'pending' + agen idle, tanpa
  Log) yang dipakai ketiga jalur itu; pesan sekali-per-24-jam tetap
  lewat `_leader_log_once`.

### (c) Task publish leader + jadwal Shorts due (`app/services.py`)
- `youtube_upload_video(row, video_path, title, description,
  privacy="unlisted", made_for_kids=False)` — refresh token lewat
  `_google_refresh_tokens` (resources.py, import lokal anti-cycle),
  lalu videos.insert resumable: POST sesi (snippet: title <=100,
  description <=5000, categoryId "27", defaultLanguage "en"; status:
  privacyStatus + selfDeclaredMadeForKids), PUT chunk 8 MB dengan
  Content-Range, 308 lanjut, 200/201 + {"id"} -> {"video_id", "url":
  "https://www.youtube.com/shorts/{id}"}. Gagal di langkah mana pun
  -> ValueError jujur. TIDAK PERNAH mengembalikan video id karangan.
- Executor kind "publish" ditulis ulang untuk task Shorts (judul
  diawali "Publish Short "): video siap ada -> upload; sukses ->
  task done + result_url = URL tonton, memory 'publish_result'
  (video_id, url, title, privacy, made_for_kids, posted: True),
  content_stats.posts +1 hari itu, Log, inbox berisi link. Gagal ->
  `_finish("failed")` -> retry max 3 mekanisme yang sudah ada ->
  needs_owner. Tidak ada koneksi OAuth efektif / file hilang -> task
  tetap pending + hasil jujur (tanpa klaim posted). Belum ada video
  -> tunggu. Task publish manual / non-Shorts memakai perilaku lama
  (jalankan jadwal due / laporkan koneksi secara jujur) — tidak
  berubah.
- Judul/deskripsi dari naskah terakhir (memory 'agent_result';
  fallback judul task tanpa awalan). Made for Kids = true bila niche
  menyebut "kids"/"anak". Privacy default "unlisted" (bukti pertama
  tidak mencemari channel) — belum ada preferensi privacy per project
  di sistem; bila owner mau default lain, itu setelan baru.
- Tick langkah (c): jadwal Shorts yang due (heuristik `_is_shorts_schedule`:
  nama/tugas menyebut "short" DAN menyebut "youtube" ATAU project
  punya koneksi YouTube efektif) membuat task video hari itu
  (idempotent per tanggal + nama jadwal) — dieksekusi di content
  check (d) pada tick yang SAMA.

### Batasan jujur
- `run_schedule_now` TIDAK diubah: pipeline jadwal internal tetap
  `posted: False` (perbaikan kejujuran 3 Des). Yang ter-posting
  adalah rantai task video -> publish; jadwal due hanya memicu task
  video + mencatat jadwal berjalan (completed_no_post) seperti
  sebelumnya.
- Upload gagal sesudah YouTube menerima video (mis. koneksi putus di
  chunk terakhir) lalu retry bisa membuat video DUPLIKAT di YouTube —
  tidak ada dedup sisi server di sini.
- Koneksi YouTube OAuth id 5 (Domang's World) masih status 'error'
  (refresh token ditolak Google 400, ditemukan 3 Des) — kode TIDAK
  mencoba "memperbaiki" token itu; owner harus Reauth dari halaman
  Connection. Jalur upload di atas diuji dengan MOCK saja; uji live
  end-to-end Short sungguhan masih menunggu Reauth itu.
- Video yang dibuat leader memakai model video via muse2api (16:9,
  durasi 6 dtk per panggilan poller) — Short vertikal 9:16 dan
  perakitan multi-klip belum ada di jalur ini.
- Tes: 13 tes baru di `tests/test_shorts_pipeline.py` (bootstrap
  auto-link 1/0/banyak + jadwal Shorts template, task video ->
  media job -> file di tick berikut, retry job gagal, publish
  sukses -> posted True + video id tersimpan + posts +1 + inbox
  berisi link, publish tanpa koneksi -> pending tanpa klaim,
  refresh gagal -> failed jujur, jadwal Shorts due -> satu task
  video tanpa duplikat). Suite penuh: 271 passed, 1 skipped (258
  sebelumnya + 13 baru; satu jalan penuh sempat 270 passed + 1 gagal
  — test honest-reporting yang urutan-bergantung pada akun owner,
  diperbaiki dengan isolasi akun kedua, lalu jalan penuh hijau).

## Aturan Standar Shorts + Rantai Penuh — 4 Desember 2026

Perintah owner 10:56 WIB (setelah melihat balasan leader yang
berulang di chatroom Connection): alur Shorts dibakukan menjadi
Researcher -> Script Writer -> QC maks 1x revisi (kalau masih salah
pakai yang terbaik) -> Video Creator -> Publisher langsung publish
TANPA approval owner. Berlaku untuk SEMUA project termasuk yang baru
dibuat. Tema test: teaser S1E1 The Red Balloon.

### (a) Aturan QC Shorts 1x + best-effort (`app/services.py`)
- Konstanta baru `SHORTS_QC_MAX_REVISIONS = 1` (di samping
  `MAX_REVISIONS = 3` yang TIDAK berubah). Helper `_is_shorts_task`
  (judul mengandung "shorts", case-insensitive — mencakup rantai jadwal
  maupun task test manual "Shorts S1E1 ...") + `_qc_max_revisions`.
- Executor kind "qc": bila task Shorts gagal QC setelah 1x auto-fix,
  task ditandai DONE dengan catatan "QC tidak lolos penuh — dipakai
  draft terbaik" + Log + pesan inbox level info ("...setelah 1x
  revisi — dipakai draft terbaik, rantai lanjut ke video/publish") —
  TANPA needs_owner, rantai lanjut ke video/publish. QC non-Shorts
  TIDAK berubah: 3x revisi lalu needs_owner + inbox urgent "gagal QC
  3x". `qc_check` sendiri tidak diubah (masih memakai MAX_REVISIONS
  untuk pesan auto-fix); keputusan 1x vs 3x ada di executor.
- Catatan: pesan urgent "Tick ... N butuh owner" yang muncul di
  bootstrap project baru berasal dari gap koneksi di config check
  (perilaku lama, bukan eskalasi QC).

### (b) Rantai penuh dari jadwal (`app/services.py`)
- `_create_shorts_video_task` + `_shorts_video_task_title` DIHAPUS,
  diganti `_create_shorts_chain` (dipakai langkah (c) leader_tick):
  jadwal Shorts yang due membuat 4 task sekaligus, BERURUTAN id
  (research -> script -> qc -> video) sehingga content check (d)
  mengeksekusinya dalam urutan itu pada tick yang sama. Judul:
  "Riset/Naskah/QC/Video Shorts {tanggal} — {nama jadwal}" (tema dari
  nama jadwal); agen via `KIND_TO_AGENT` (Researcher, Script Writer,
  QC Agent, Video Creator). Idempotent per tanggal per project (cek
  LIKE "%Shorts {tanggal}%" + "%Buat video Short {tanggal}%" untuk
  kompatibilitas dengan task video gaya lama) — due dua kali tidak
  duplikat. `run_schedule_now` dan jadwal long-form/non-Shorts TIDAK
  berubah.

### (c) Auto-publish tanpa approval — diverifikasi, bukan diubah
- Jalur publish Shorts TIDAK punya approval gate: grep "approval" di
  `app/services.py` + `app/routers/resources.py` = nol; executor
  "publish" memanggil `_publish_ready_video` -> `youtube_upload_video`
  langsung (refresh token + videos.insert resumable); "publish" tidak
  ada di `LEADER_FORBIDDEN`. Aturan ini dicatat di blueprint §11 dan
  BUILD-REPORT: "Publish Shorts otomatis tanpa approval owner
  (perintah owner 4 Des 2026)". Tes menegaskan tidak ada baris
  `approvals` yang dibuat saat publish Shorts sukses.

### (d) Project baru — diverifikasi, bootstrap sudah cukup
- Bootstrap (commit 342a06cd) sudah membuat jadwal Shorts otomatis
  untuk project YouTube + auto-taut koneksi; tidak ada perubahan di
  `app/routers/projects.py`. Tes baru membuktikan project baru dari
  template Youtube otomatis mendapat jadwal Shorts, dan saat jadwal
  itu due, tick membuat rantai lengkap 4 task. Tidak ada sistem
  template baru.

### (e) Shorts vertikal 9:16 (`app/services.py`, perintah owner 11:11 WIB)
- Akar penyebab (ditemukan parent): `_poll_one_media_job` mengirim
  `"aspect_ratio": "16:9"` secara HARDCODED saat submit video ke
  provider — itu sebabnya semua klip selama ini landscape.
- Submit job video: job project (`media_jobs.project_id` NOT NULL =
  jalur Shorts) kini mengirim `"aspect_ratio": "9:16"`; job chatroom
  ad-hoc (`project_id` NULL) tetap `"16:9"`.
- Prompt video task Shorts: executor kind "video" menambahkan
  instruksi "vertical 9:16 portrait format ..." ke prompt yang dikirim
  ke model video (dan yang tersimpan di memory `video_prompt_ready`),
  supaya komposisi gambarnya ikut vertikal. Task video non-Shorts
  tidak mendapat instruksi ini.
- 3 tes baru (mock httpx.post di `_poll_one_media_job`): job project
  -> 9:16 + prompt menyebut "vertical 9:16 portrait"; job chatroom
  -> 16:9; prompt video non-Shorts tanpa "9:16".

### Tes
- 8 tes baru di `tests/test_shorts_pipeline.py` (total 21 di file
  ini): QC Shorts gagal 1x lalu DONE best-effort (bukan needs_owner,
  inbox info "1x revisi", rantai lanjut ke video job); QC non-Shorts
  tetap 3x lalu needs_owner (revisi 1->2->3 pending, tick ke-4
  needs_owner + inbox urgent "gagal QC 3x"); rantai via API ("Shorts
  S1E1 The Red Balloon") dieksekusi berurutan dalam satu tick
  (research/script/QC done, video job dibuat; tick berikut video done
  + task publish dibuat); publish Shorts sukses tanpa baris approvals;
  bootstrap project baru -> jadwal Shorts due -> rantai lengkap;
  submit job video project -> aspect_ratio 9:16 (prompt menyebut
  vertikal 9:16); submit job video chatroom -> 16:9; prompt video
  non-Shorts tanpa instruksi vertikal.
  Test lama jadwal-due diperbarui ke rantai (4 task, bukan 1 task
  video). Perbaikan tes: endpoint assign bible yang benar adalah
  `POST /api/bibles/{id}/assign` (bukan `/api/projects/{id}/bibles`
  — pemakaian lama di test_leader_tick.py itu tidak di-assert dan
  mengembalikan 404).

### Batasan jujur
- Task test Shorts S1E1 dibuat owner lewat API
  (`POST /api/projects/{id}/tasks`, kind research/script/qc/video,
  judul mengandung "Shorts") — dieksekusi tick berikutnya (id
  berurutan). Rantai jadwal memakai tema dari nama jadwal; tema
  khusus (mis. "teaser S1E1 The Red Balloon") untuk jadwal harus
  ditulis di nama/tugas jadwal itu sendiri.
- QC Shorts best-effort berarti video bisa terbit dari naskah yang
  belum lolos QC penuh — itu perintah owner; kekurangannya tercatat di
  Log + inbox info supaya owner tahu.
- **Vertikal 9:16 — BELUM terbukti di provider.** Unit test hanya
  membuktikan HAFIZTECH mengirim `"aspect_ratio": "9:16"` + instruksi
  portrait ke provider; apakah muse-video via muse2api benar-benar
  menerima nilai 9:16 (atau mengabaikan/menolaknya) TIDAK bisa
  dibuktikan unit test — pembuktiannya lewat task test live owner
  (teaser S1E1) sesudah deploy, dengan memeriksa rasio file mp4 yang
  diunduh poller. Bila provider menolak 9:16, fallback-nya konversi
  ffmpeg sesudah unduh — fallback itu BELUM dibangun; dibangun hanya
  bila test live membuktikan provider menolak.
- Batasan lama tetap berlaku: retry upload putus bisa duplikat,
  default privacy unlisted, video chatroom ad-hoc tetap 16:9.

## Tambahan 4 Desember 2026 — tool biner + gate publish judul/deskripsi + panduan karaoke

Perintah owner 4 Des 2026 13:14 + 13:16 WIB. Pemicu: Shorts test S1E1
terposting ke YouTube dengan judul "Berikut revisi QC (Revision 1) — riset
yang diperbaiki saja, belum produksi, belum render, belum upload." —
penyebab: `_publish_ready_video` memakai baris pertama draft terakhir
sebagai judul, dan draft terakhir adalah catatan revisi QC. Owner mengajari
leader di chatroom (13:09 WIB) + menegaskan (13:16 WIB): pelajaran ini
harus permanen untuk SEMUA project. Leader sempat berjanji di chat (13:10
WIB) mengunci gate sebelum publish — janji di chat BUKAN aturan; build ini
membuatnya nyata di kode. **Judul video S1E1 yang sudah terposting TIDAK
diubah** (owner: "Biarkan dulu") — perbaikan hanya untuk publish berikutnya;
tidak ada panggilan YouTube API untuk mengubah judul yang sudah live.

### 1. Tool biner terpasang (Dockerfile + requirements)

- `Dockerfile`: `apt install ffmpeg curl ca-certificates gnupg`
  (python:3.11-slim TIDAK membawa curl/ca-certificates/gnupg — dipasang
  dulu karena dibutuhkan script setup nodesource), lalu Node.js 20 LTS via
  `curl -fsSL https://deb.nodesource.com/setup_20.x | bash -` +
  `apt install nodejs`.
- `requirements.txt`: `faster-whisper==1.2.1` — versi TERVERIFIKASI ada di
  PyPI 4 Des 2026 (`https://pypi.org/pypi/faster-whisper/json`,
  release_url `.../1.2.1/`); CPU via CTranslate2, bukan openai-whisper+torch.
- **Blender SENGAJA tidak dipasang** (keputusan owner 3 Des 2026 masih
  menggantung).
- Endpoint baru `GET /api/tools/{tool_id}/check` (di `app/routers/resources.py`,
  dekat `list_tools`): menjalankan biner tool itu (`--version`, timeout
  ~10 dtk, `subprocess`) dan mengembalikan
  `{"tool_id","name","available","version","detail"}` secara JUJUR.
  Pemetaan: ffmpeg → `ffmpeg -version`; Whisper → import faster-whisper +
  versinya; Remotion → `node --version` (Node adalah runtime Remotion);
  Blender → `blender --version` (melaporkan tidak terpasang — itu jawaban
  benar); muse-video / Muse-Canvas → layanan remote, "tidak bisa dicek
  lokal", `available=false` (JANGAN klaim available). Tool tidak ditemukan
  / milik akun lain → 404. Hasil check live sesudah deploy (lihat bawah).

### 2. Skill diperkaya (tanpa ubah id)

- Perbandingan live (GET /api/skills, 4 Des 2026) vs seed script: record
  live SAMA PERSIS dengan seed (id 2 = 6 langkah, id 5 = 4 langkah,
  id 6 = 4 langkah) — tapi lebih tipis dari skill lokal Remotion + format
  murottal (tanpa font/warna kanon, tanpa nilai spring, tanpa perintah
  Whisper/Remotion konkret). Maka diperkaya (langkah lama dipertahankan,
  langkah baru ditambahkan di akhir):
  - id 2 "Domang: Subtitle Tengah + Voice-Over": +2 langkah (font kanon
    Fredoka Bold / Baloo 2 + warna #E63946/#FFF8E7/#7EC8E3; rujukan karaoke
    ke skill 5/6 + PANDUAN-SUBTITLE-KARAOKE.md + prasyarat VO).
  - id 5 "Domang: Remotion Teks Karaoke": +3 langkah (font/warna kanon;
    format file kata `{w,start,end}` + contoh birthdayWords.ts +
    spring damping 10 / stiffness 140 / mass 0,6; perintah render Remotion
    + ffmpeg final yuv420p + faststart).
  - id 6 "Murottal: Karaoke Whisper + Remotion": +3 langkah (faster-whisper
    small/int8 CPU, `word_timestamps=True`, `language="ar"`, Whisper hanya
    jam; pemetaan match-words.py + flag matched/merged; acuan Ayat Kursi v3
    64,27 dtk, 1080x1920, audio ar.alafasy/262.mp3 51,92 dtk).
- Endpoint baru `PUT /api/skills/{skill_id}` (update name/description/steps,
  milik akun sendiri; 404 bila bukan miliknya). Seed script
  (`~/workspace/hafiztech/seed_domang_murottal.py`) diperbarui dengan steps
  yang sama supaya seed berikutnya membawa versi yang diperkaya; penerapan
  ke live dilakukan via API PUT sesudah deploy (id skill TIDAK berubah —
  tidak ada hapus + buat ulang).

### 3. Aturan judul/deskripsi + GATE WAJIB sebelum publish (kode)

- **Aturan leader 8** (baru, di `DEFAULT_LEADER_RULES`, mengalir ke system
  prompt leader lewat `merged_leader_rules` seperti aturan lain —
  diverifikasi tes): "Judul dan deskripsi video harus layak publik dan aman
  untuk channel anak — sesuai isi konten, bukan catatan proses (dilarang:
  'revisi QC', 'Revision', 'belum produksi/render/upload', 'Berikut naskah');
  judul maks 100 karakter; untuk channel Kids berbahasa Inggris. Sebelum
  publish, Leader WAJIB memeriksa judul + deskripsi — tidak boleh ada teks
  internal QC/riset/produksi yang lolos." Total aturan default kini 8.
  Digabung dengan rule judul/deskripsi brief awal menjadi SATU rule padat
  (tidak duplikat).
- **Ekstraksi judul** (`_extract_title_from_drafts()` di `app/services.py`):
  (1) baris `Judul: <judul>` eksplisit (case-insensitive) di draft terbaru
  dulu; (2) bila tidak ada, baris pertama draft (terbaru dulu) yang bebas
  kata proses; (3) fallback judul task yang dibersihkan dari prefix
  ("Video Shorts"/"Riset Shorts"/tanggal "2026-12-04"/"ke YouTube").
  Baris yang mengandung kata proses TIDAK PERNAH dijadikan judul.
  **Deskripsi** (`_clean_description()`): isi draft tanpa baris `Judul:`
  dan tanpa baris yang mengandung kata proses (barisnya yang dibuang,
  bukan seluruh draft). Judul dipotong maks 100 karakter sesudah gate lolos.
- **Gate** (`check_publish_gate()`): di `_publish_ready_video`, urutan
  ekstrak → gate → upload. Gate memeriksa: (a) tidak ada teks internal
  ("revisi QC", "Revision", "Berikut revisi", "belum produksi/render/upload",
  "Berikut naskah", "QC", "riset"); (b) judul tidak kosong, maks 100
  karakter; (c) project niche Kids/anak → judul + deskripsi berbahasa
  Inggris (deteksi kata penanda Indonesia, konservatif — kata sambung umum
  seperti "dan"/"yang" tidak dihitung); (d) deskripsi bukan draft mentah
  berisi header catatan (baris proses sudah dibuang di ekstraksi, gate
  memeriksa ulang hasil akhirnya).
- **Bila gate GAGAL: JANGAN upload.** `_publish_ready_video` mengembalikan
  `{"ok": False, "gate_failed": True, "reason": ...}`; executor kind
  `publish` menandai task `failed` (retry maks 3x oleh tick lewat pola
  `task_revise` yang sudah ada, lalu needs_owner — TIDAK ada mekanisme
  retry baru), menulis Log + inbox urgent yang jujur menyebut alasan gate
  ("judul/deskripsi tidak layak publik: ..."), dan TIDAK menandai posted.
  Bila gate lolos: upload seperti biasa.
- **Instruksi agen naskah** (executor kind research/plan/script/content):
  system prompt ditambah kewajiban draft diawali baris `Judul: <judul video>`
  (Bahasa Inggris bila niche Kids/anak — pola yang sama dengan
  `made_for_kids`); aturan Bahasa Indonesia untuk project non-Kids tidak
  berubah.
- **Prompt auto-fix QC**: `qc_check` (firmer_prompt) + system prompt executor
  kind `qc` kini memerintahkan: keluarkan HANYA draft yang sudah diperbaiki,
  TANPA header/catatan revisi di atasnya, dan PERTAHANKAN baris `Judul:`
  dari draft asal.
- **Contoh benar** (jawaban leader 13:10 WIB, dipakai satu tes gate —
  HARUS lolos): judul "The Red Balloon | Learn RED with Domang |
  Domang's World"; deskripsi "Join Domang, Seroja, and Harmoni in Sunny
  Meadow! Today we learn one color: RED. Look at the big red balloon float
  up, up, up! A gentle color-learning adventure for kids ages 4–8.
  #DomangsWorld #LearnColors #KidsLearning #Shorts".
- **Pelajaran durable**: aturan leader 8 (kode) + appendix ini + blueprint
  §11 + project_memory kind `lesson` di project 1 (Domang's World) via
  `POST /api/projects/1/memory` sesudah deploy.
- Isu looping balasan leader TIDAK disentuh (di luar scope).
  `MAX_REVISIONS=3` global dan jalur long-form/`run_schedule_now` tidak diubah.

### 4. Panduan subtitle + karaoke

`~/workspace/hafiztech/PANDUAN-SUBTITLE-KARAOKE.md` (dokumen arahan, BUKAN
build langkah render karaoke penuh): (a) rangkum cara kemarin — Short ultah
Domang (faster-whisper-small pada VO, geser +0,3 dtk, `birthdayWords.ts`
13 kata; spring damping 10/stiffness 140/mass 0,6) + Ayat Kursi v3
(`transcribe-fresh.py` small/int8/`word_timestamps`, `match-words.py`
flag matched/merged, `ayahWords.ts`, 1928 frame = 64,27 dtk, 1080x1920);
(b) langkah eksak Shorts: VO → faster-whisper word timestamps → JSON timing
→ komposisi Remotion → render mp4 → ffmpeg burn/mux (perintah konkret +
nama file contoh); (c) titik sambung pipeline (langkah baru antara
video-siap dan publish) + PRASYARAT JUJUR: klip Shorts saat ini tidak punya
track VO terpisah, jadi karaoke penuh butuh VO dulu — itu build berikutnya,
jangan diklaim sudah jalan; (d) skill/tool yang dipakai (skill id 2/5/6 +
tool ffmpeg/Whisper/Remotion + id-nya).

### Tes (baru 17, di tests/test_publish_gate.py; total suite 296 passed, 1 skipped, full suite dari kondisi bersih 4 Des 2026, ±321 dtk; `node --check app/static/app.js` lolos)

- Gate (unit): contoh benar lolos; judul "Berikut revisi QC..." gagal;
  kata proses di deskripsi / judul kosong / judul 101 karakter gagal;
  Bahasa Indonesia gagal hanya untuk Kids.
- Ekstraksi: baris `Judul:` dari draft terbaru; draft revisi-only dilewati
  ke draft lebih lama; fallback judul task yang dibersihkan; deskripsi
  tanpa baris proses (isi lain dipertahankan).
- Prompt: naskah Kids memuat instruksi baris `Judul:` + Bahasa Inggris;
  naskah non-Kids memuat `Judul:` tanpa syarat Inggris; firmer_prompt QC +
  system prompt auto-fix memuat larangan header + perintah pertahankan Judul.
- Publish (mock `youtube_upload_video`): gate gagal → upload TIDAK
  dipanggil, task `failed`, tanpa `publish_result`, Log "Gate publish ...
  DIBATALKAN" + inbox urgent; gate lolos → upload jalan dengan judul contoh
  benar, task `done`.
- Endpoint: `GET /api/tools/{id}/check` (mock `subprocess.run`: ffmpeg +
  node ada, Blender tidak ada, Whisper OK, muse-video/Muse-Canvas
  `available=false`; 404 untuk id tak ada / akun lain);
  `PUT /api/skills/{id}` (id tetap, 404 akun lain); aturan default kini 8.
- Tes lama yang disesuaikan: `test_leader_tick.py` (aturan default 7 → 8);
  `test_shorts_pipeline.py` (2 mock draft publish berbahasa Indonesia
  diganti draft Inggris berbaris `Judul:` — draft lama akan gagal gate
  Kids yang baru).

### Verifikasi live sesudah deploy (4 Des 2026, ~13:32 WIB)

- Push commit `083e77c3` (GitHub, terverifikasi via raw fetch); auto-deploy
  selesai ~2,5 menit sesudah push (endpoint check 404 → 200 pukul 13:32 WIB).
- `GET /api/tools/2/check` (ffmpeg): `available=true`, `ffmpeg version
  7.1.5-0+deb13u1`. `GET /api/tools/3/check` (Remotion): `available=true`,
  Node `v20.20.2`. `GET /api/tools/5/check` (Whisper): `available=true`,
  `faster-whisper 1.2.1`. `GET /api/tools/1/check` (Blender):
  `available=false`, "perintah 'blender' tidak ditemukan di container" —
  benar, sesuai keputusan. `GET /api/tools/4/check` (muse-video) dan
  `/6/check` (Muse-Canvas): `available=false`, "layanan remote — tidak bisa
  dicek lokal".
- `GET /api/owner/leader-rules` live: 8 aturan, aturan 8 teks gate publish.
- Pengayaan skill diterapkan live via `PUT /api/skills/{id}` (id tetap):
  id 2 → 8 langkah, id 5 → 7 langkah, id 6 → 7 langkah (terverifikasi via
  GET /api/skills).
- Pelajaran S1E1 disimpan sebagai project_memory kind `lesson` di project 1
  (Domang's World) via `POST /api/projects/1/memory` → id 34.

## Langkah VO (Voice-Over) + Karaoke — 4 Desember 2026

Perintah owner 4 Des 2026 14:29 WIB ("Ya, bangun langkah VO-nya") — target:
Short berikutnya BISA karaoke (VO → Whisper timing → Remotion → ffmpeg burn).

### FASE 1 — Investigasi: jalur TTS yang bisa jalan dari dalam container

Hasil: **TIDAK ADA jalur TTS in-container yang ditemukan.** Dicari berurutan:

1. **HTTP API Shortwave: tidak ada yang terdokumentasi.** `/opt/hatch/bin/tts`
   adalah biner ELF x86-64 dengan CLI saja (`speak` / `synthesize-script`,
   `--timeout-secs` menunjukkan layanan HTTP internal + diagnostik
   `shortwave_id`, tapi TANPA URL yang terdokumentasi di mana pun —
   `voice.py`, `config.yaml`/`config.py`, skill spoken-audio). Memanggilnya
   langsung butuh reverse-engineering biner — tidak dilakukan. Biner itu
   tidak bisa jalan di container HAFIZTECH (host Dokploy ARM64).
2. **Model TTS di muse2api: tidak ditemukan.** Tidak ada `/v1/audio/speech`
   di `app.py` muse2api-1.6.12; nama model yang terdokumentasi hanya
   muse-spark / muse-image / muse-video. Daftar model live tidak bisa dibaca
   tanpa API key (401 tanpa key) — tidak ada kandidat nama model dari
   dokumen, jadi tidak ditebak.
3. **Router audio:** `router_pick(account_id, "audio")` SECARA ARSITEKTUR
   bisa auto-pick bila ada baris model modality `audio` (query
   `pm.modality = ?`), tapi `router_settings` TIDAK punya kolom audio —
   tidak ada override owner untuk audio. Dicatat sebagai kekurangan, bukan
   dibangun (tidak ada modelnya).

### FASE 2 — Yang dibangun (fallback jujur, tanpa sintesis)

- **Modul baru `app/vo.py`** — port setia `automation/voice.py`: VOICES +
  SPEEDS terkunci v1.4 (9 suara), FORBIDDEN_VOICES (MAI_02/04/05/06),
  RETIRED_NAMES, SIGNATURE_WORDS (split suara/speed kata khas), normalisasi
  teks (angka/waktu/fraksi/akronim/stage direction), `parse_script_lines`
  (baris `Judul:` dilewati; `Speaker: teks` dikenal → speaker itu; prosa
  tanpa prefix → Narrator; speaker tak dikenal → Narrator + peringatan;
  pensiun → dibuang), `voice_for_speaker` (tolak unknown/pensiun/terlarang),
  `verify_tts_result` (aturan §8: field `"voice"` stdout JSON harus sama
  dengan yang diminta + tanpa pesan fallback di stderr — JANGAN percaya
  exit code 0), `verify_audibility` (volumedetect mean > -60 dB),
  `concatenate_mp3`, `build_vo_script_md`.
- **Hook provider `synthesize_vo_line()`** — hari ini SELALU raise
  `NoTTSProviderError` dengan pesan yang menyebut persis apa yang kurang
  (endpoint HTTP Shortwave ATAU model TTS muse2api). Bila provider ada
  nanti, isi hook ini + bungkus dengan `verify_tts_result`. JANGAN PERNAH
  memakai nada placeholder sebagai VO palsu.
- **Rantai Shorts kini 5 task:** riset → naskah → QC → **VO** → video
  (`SHORTS_CHAIN_KINDS` + `_create_shorts_chain` membuat baris agen
  "Voice Agent" bila belum ada di project). Pesan log tick diperbarui
  ("riset, naskah, QC, VO, video").
- **Eksekutor kind `voice`** (`execute_agent_task`): ambil draft naskah
  terbaru → parse baris → validasi speaker → sintesis per baris. Tanpa
  provider: task SELESAI (done) dengan **skrip VO tersimpan** (memory
  `vo_script` JSON + file `vo-script-YYYY-MM-DD.md` di chat_uploads) +
  Log + inbox info yang menyebut persis apa yang kurang; rantai LANJUT ke
  video/publish TANPA karaoke. Bila provider ada: sintesis per baris →
  gabung → verifikasi audibilitas → memory `vo_file` {path, duration,
  lines, mean_db}. VO gagal audibilitas → task `failed` (retry pola biasa).
- **Modul baru `app/karaoke.py`** — `latest_vo_file` (memory `vo_file` dulu,
  lalu lampiran audio `vo-*.mp3` terbaru di chatroom project — jalur
  "dipasang belakangan"), `transcribe_words` (faster-whisper small/int8
  CPU, word_timestamps), `render_karaoke_overlay` (Remotion, ProRes 4444
  transparan), `burn_karaoke` (ffmpeg overlay + mux VO; audio klip
  diturunkan bila ada; verifikasi audibilitas hasil akhir),
  `run_karaoke_for_short` (orkestrasi — TIDAK PERNAH raise; semua kegagalan
  = skip dengan alasan). Cek durasi: VO lebih panjang dari klip +2 dtk →
  dilewati supaya kata tidak terpotong.
- **Langkah karaoke di publish:** `_publish_ready_video` memanggil
  `run_karaoke_for_short` SESUDAH gate lolos, SEBELUM upload — karaoke
  diterapkan → upload file hasil karaoke; dilewati → upload klip asli +
  Log "tanpa karaoke". Gate publish TIDAK disentuh.
- **Tool record baru "TTS (Shortwave)"** — status JUJUR `unavailable`
  (endpoint `POST /api/tools` kini menerima `status` opsional
  `available|unavailable`, default `available`; status lain → 400).
  `GET /api/tools/{id}/check` punya cabang TTS: `available=false` dengan
  alasan persis. Skill id 2 diperkaya lagi (12 langkah — peta voice ID +
  speed, normalisasi, audibilitas, fallback tanpa provider) via
  `PUT /api/skills/2` + seed diperbarui.
- **PANDUAN-SUBTITLE-KARAOKE.md §c diperbarui:** wiring baru (VO di rantai,
  karaoke di dalam publish, konvensi lampiran `vo-YYYY-MM-DD.mp3`) +
  catatan bahwa proyek Remotion BELUM ada di image (render dilewati
  dengan jujur sampai proyek di-vendor).

### Yang BELUM bisa (jujur)

- **Sintesis VO di container: belum ada.** Butuh endpoint HTTP Shortwave
  (URL + kredensial) ATAU model audio/TTS di muse2api — keduanya belum
  tersedia. Sampai itu ada, VO dibuat di luar container dari skrip VO
  (di VM agent: `/opt/hatch/bin/tts` bekerja) lalu dipasang sebagai
  `vo-YYYY-MM-DD.mp3` di chatroom project.
- **Render karaoke penuh: belum terverifikasi.** Proyek Remotion
  (`~/workspace/domang-templates/remotion/`) BELUM ada di image container
  (`REMOTION_PROJECT_DIR` default `/app/remotion-domang` kosong) — langkah
  render dilewati dengan alasan jujur. Mem-vendor proyek + font kanon
  (Fredoka Bold/Baloo 2) ke image adalah build berikutnya.
- **Short 18:00 WIB 4 Des 2026 jalan TANPA karaoke** — build ini tidak
  selesai sebelum itu; yang berlaku untuk run itu adalah judul + gate yang
  benar (build sebelumnya). Karaoke berlaku untuk Short berikutnya SETELAH
  VO dipasang sebelum publish.
- **VO vs durasi klip:** klip muse-video ~10 dtk; narasi Short yang
  panjang melebihi klip akan membuat karaoke dilewati (cek durasi di atas)
  — naskah Short harus muat dalam durasi klip, atau klip harus lebih panjang.

### Pengujian

- 15 tes baru di `tests/test_vo_pipeline.py` (normalisasi, peta voice ID +
  penolakan terlarang, parsing naskah, verifikasi §8, hook tanpa provider,
  audibilitas mock, fallback VO end-to-end lewat jadwal due, publish tanpa
  VO memakai klip asli, skip karaoke tanpa VO / VO terlalu panjang /
  Remotion hilang, `latest_vo_file` via lampiran `vo-*.mp3`, endpoint tool
  status jujur, tripwire router audio tanpa model).
- 2 tes rantai di `test_shorts_pipeline.py` diperbarui (4 → 5 task, agen
  Voice Agent, judul "VO Shorts ...").
- `node --check app/static/app.js` lolos; FULL pytest hijau (lihat laporan
  akhir).

### Verifikasi live sesudah deploy (4 Des 2026, ~15:00 WIB)

- Push commit `ca2d6604` (GitHub, terverifikasi via raw fetch — `app/vo.py`
  + penanda `run_karaoke_for_short`/`synthesize_vo_line` ada di remote);
  auto-deploy selesai sebelum 15:00 WIB — bukti kode baru live: record
  tool tersimpan dengan status `unavailable` (kode lama meng-hardcode
  `available`) + cabang check TTS di endpoint baru.
- `POST /api/tools` (status `unavailable`) → tool id 7 "TTS (Shortwave)"
  tersimpan `unavailable` (respons pertama sempat hilang karena egress VM
  putus — dicek via GET dulu sebelum mengulang; tidak ada duplikat).
  `GET /api/tools/7/check` → `available=false`, "tidak ada provider TTS
  di container — biner tts (Shortwave, x86-64) tidak bisa jalan di host
  ARM64; belum ada endpoint HTTP Shortwave atau model TTS di muse2api".
- Pengayaan skill diterapkan live via `PUT /api/skills/2` (steps dari seed):
  id 2 → **12 langkah** (terverifikasi via `GET /api/skills`).
- Catatan verifikasi: tiga percobaan urllib ke `/check` gagal
  `RemoteDisconnected` berturut-turut (egress VM flaky) — curl
  `--retry --http1.1` yang berhasil; bukan cacat server.

## Vendor Remotion + Font Kanon ke Image — 4 Desember 2026

Perintah owner 4 Des 2026 14:57 WIB ("Ya, vendor-kan Remotion +
font-nya"). Tujuan: langkah karaoke di `app/karaoke.py` bisa benar-benar
render di container (sebelumnya dilewati karena proyek belum terpasang).

### Yang di-vendor

- **`remotion-domang/`** (baru, 1,9 MB — tanpa node_modules) di image
  (`/app/remotion-domang`): `src/` lengkap dari
  `~/workspace/domang-templates/remotion/` (termasuk komposisi lain —
  hanya `KaraokeShort` yang pernah di-render pipeline), `package.json` +
  `package-lock.json` (Remotion 4.0.547, React 18.3.1), `remotion.config.ts`,
  `tsconfig.json`; `npm ci --no-audit --no-fund` saat build image.
- **Komposisi generik baru `src/KaraokeShort.tsx`** (props-driven dari JSON
  karaoke.py: `{words: [{w, start, end}], durationSec, fps, width,
  height}`): subtitle TENGAH kata-per-kata, teks hitam tebal outline putih
  ukuran 48, font Baloo 2, kata aktif merah kanon #E63946 + pop; durasi
  dari `props.durationSec` via `calculateMetadata` di Root.tsx (bukan
  angka tetap); tanpa video/audio (lapisan transparan untuk overlay
  ffmpeg). Judul/spring-pop TIDAK ada — props tidak membawa judul.
- **Font kanon** (OFL, gratis): Fredoka Bold/SemiBold + Baloo 2
  Regular/Bold/ExtraBold (diunduh via Google Fonts css2 API; nama file
  diverifikasi dengan `fc-scan` karena dua URL Fredoka tertukar bobotnya)
  di `/usr/share/fonts/truetype/domang/` + `fc-cache` (paket `fontconfig`
  ditambahkan ke apt). Baloo2-Bold.ttf berasal dari
  `~/workspace/stiker-tesso-nilo/fonts/` (variable font).
- **Chrome di-resolve dinamis** di `remotion.config.ts`:
  `Config.setBrowserExecutable` (API Remotion 4 — `setChromiumExecutable`
  TIDAK ADA di 4.0.547, terbukti dari error pertama) → env
  `REMOTION_CHROMIUM_EXECUTABLE` → `PLAYWRIGHT_BROWSERS_PATH` →
  `~/.cache/ms-playwright` → `/ms-playwright`; subdir `chrome-linux64`
  DAN `chrome-linux` dicoba (Playwright 1.62 lokal memakai
  `chrome-linux64`, health check container lama melaporkan
  `chrome-linux`). Bila tidak ketemu, Remotion memakai default-nya.
- **`.dockerignore`** (baru): `node_modules`, `__pycache__`, `tests`,
  `hafiztech.db`, `chat_uploads` tidak masuk image.

### Dua flag render yang WAJIB (temuan nyata, bukan asumsi)

Perintah render di `app/karaoke.py` kini:
`npx remotion render <entry> KaraokeShort <out.mov> --codec prores
--pixel-format yuva444p10le --image-format png --prores-profile 4444
--overwrite --props <props.json>`.
- Tanpa `--image-format png`: render DITOLAK ("image format is not PNG")
  karena config proyek memakai jpeg.
- Tanpa `--prores-profile 4444`: Remotion memakai profil default HQ —
  output `apch` (ProRes 422 HQ) TANPA alpha (frame hasil RGB, alpha
  hilang), padahal pixel format sudah `yuva444p10le`.
- Sesudah kedua flag: output `ap4h` (ProRes 4444), `pix_fmt=yuva444p12le`,
  alpha terverifikasi (frame 45: 897.655 px transparan, 5.611 px opaque),
  smoke overlay ffmpeg ke klip warna menghasilkan subtitle yang benar.

### Verifikasi berlapis

- **Lokal (VM, Node 24, proyek lokal):** still 1 frame KaraokeShort
  (frame 45/90, kata aktif "red") 16,5 dtk — visual diperiksa: subtitle
  tengah, "Look, a red balloon!", "red" merah + membesar, font Baloo 2,
  PNG `rgba` (latar transparan); render ProRes 3 dtk (90 frame) ~27 dtk,
  5,6 MB.
- **Check endpoint diperluas:** `GET /api/tools/3/check` (Remotion) kini
  menjalankan render still NYATA 1 frame KaraokeShort (kata contoh,
  frame 45/90, timeout 300 dtk) + cek font via `fc-list` — `available`
  berarti render benar-benar jalan, bukan sekadar Node terpasang.
  Helper `check_remotion_render()` + `_fonts_present()` di
  `app/karaoke.py`; `render_karaoke_overlay` memakai `_find_entry()`
  yang sama.
- **Tes:** 10 tes baru di `tests/test_remotion_vendor.py` (file vendor +
  font, registrasi komposisi, resolve Chrome dinamis, flag alpha,
  check-render mock sukses/gagal/tanpa proyek/font hilang, endpoint
  dengan mock check); 1 tes lama di `test_publish_gate.py` disesuaikan
  (mock `check_remotion_render` supaya tetap ringan). `node --check
  app/static/app.js` lolos; FULL pytest **321 passed, 1 skipped**
  (311 + 10 baru) dalam 346 dtk, dari kondisi bersih.
- **Dokumen:** PANDUAN-SUBTITLE-KARAOKE.md §c + header diperbarui (status
  render + kedua flag + check endpoint); blueprint §11 diperbarui
  (proyek + font sudah di-vendor).

### Yang MASIH kurang (jujur)

- **Sintesis VO di container: tetap belum ada** (temuan build
  sebelumnya — tidak berubah oleh build ini). Render karaoke bisa jalan,
  tapi tetap butuh file VO terpisah; tanpa VO, langkah karaoke dilewati
  dan Short publish tanpa karaoke. Cara pasang VO hari ini tetap: sintesis
  di VM agent → `vo-YYYY-MM-DD.mp3` → lampirkan ke chatroom project.
- **Kecepatan render di host ARM64 kecil belum terukur live** — angka
  lokal (27 dtk untuk 3 dtk ProRes di VM) bukan patokan container; durasi
  render still di check endpoint live akan menjadi angka pertamanya.
  Render penuh 10 dtk ProRes di container kemungkinan ~1–2 menit (bukan
  blocker — timeout karaoke.py 900 dtk, check endpoint 300 dtk).

### Verifikasi live sesudah deploy (4 Des 2026, ~15:16 WIB)

- Push commit `7f07f89f` (GitHub, terverifikasi via raw fetch —
  `check_remotion_render` + `--prores-profile` di `app/karaoke.py`,
  `KaraokeShort.tsx` + registrasi di Root.tsx ada di remote); auto-deploy
  selesai ~15:15 WIB (health OK).
- `GET /api/tools/3/check` live → `available=true`, Node `v20.20.2`,
  detail: "render still KaraokeShort 1 frame berhasil dalam **29 dtk**
  (frame 45/90, 57 KB PNG, font Fredoka + Baloo 2 terpasang)". **Render
  Remotion pertama yang terbukti jalan DI CONTAINER** — proyek ter-vendor,
  font terpasang, Chrome Playwright ter-resolve dinamis. Angka live
  pertama di host ARM64 kecil: 29 dtk untuk 1 still (termasuk bundling);
  render penuh ProRes 10 dtk (300 frame) diperkirakan beberapa menit —
  masih dalam timeout karaoke.py (900 dtk) dan check (300 dtk).

## Otomatisasi Long-form Penuh — 5 Desember 2026

Perintah owner 5 Des 2026 01:50 WIB: "lanjut sampai bisa benar2
otomatis untuk garap dan upload video, bukan lagi hanya shorts".

### Yang dibangun

Rantai long-form dari jadwal (generik per project; pilot project 1
Domang's World; Murottal mewarisi rantai yang sama tapi automation-nya
OFF jadi tidak jalan):

```
jadwal long-form due → riset → naskah multi-scene (JSON) → QC teks →
VO per scene → video per scene (16:9) → RAKITAN (ffmpeg concat + mux VO)
→ karaoke horizontal (best-effort) → GATE publish (yang sama) →
upload YouTube (watch URL, unlisted, Made for Kids bila niche Kids)
```

- **`app/longform.py` (baru):** `parse_scenes()` (blok ```json atau JSON
  mentah; scene `{n, prompt, narration, speaker?, duration_s?}`),
  `LONGFORM_MAX_SCENES = 12`, `probe_clip` / `check_clip` (QC rakitan:
  durasi ≥ 1 dtk, stream video, blackdetect + freezedetect — frame hitam/
  beku > 50% = hard fail, klip DIBUANG), `concat_clips` (concat demuxer +
  re-encode 1920x1080@30 yuv420p, TANPA crossfade/zoom/gambar diam),
  `mux_vo` (audio klip 0.25 + VO 1.0, atau VO saja bila klip bisu,
  `-shortest`), `assemble_episode` (concat → mux → verifikasi akhir;
  gagal bila VO dipasang tapi hasil akhir tidak lolos audibilitas
  > -60 dB).
- **`app/db.py`:** migrasi `media_jobs.aspect_ratio` (PRAGMA-guarded;
  NULL = heuristik lama).
- **`app/services.py`:** `create_video_job(..., aspect_ratio)`; poller
  memakai aspect tersimpan (Shorts "9:16" eksplisit, scene long-form
  "16:9" eksplisit, job lama tetap heuristik); `youtube_upload_video(...,
  is_short)` (Shorts → `/shorts/{id}`, long-form → `/watch?v={id}`);
  `_is_longform_schedule` + `_create_longform_chain` (riset/naskah/QC/VO,
  idempotent per tanggal) + `_run_longform_schedule` (run_schedule_now
  long-form lama diganti: flag aktif → rantai baru; flag mati → jalur
  lama posted=False); `_is_shorts_schedule` tidak lagi mengenali jadwal
  long-form; tick membaca `result["chain"]` untuk hitungan; eksekutor
  naskah (validasi JSON scene + instruksi scene di prompt),
  QC (materialize scene → task video per scene + rakitan, di dua jalur
  lolos), VO (namespace long-form: `lf_scenes` → `lf_vo_script` /
  `lf_vo_file` / `vo-longform-YYYY-MM-DD.mp3`), video scene (prompt dari
  `lf_scenes`, job 16:9, QC klip → gagal keras = job gagal → retry 3x),
  rakitan kind baru `"assemble"` (Video Creator; scene needs_owner
  DILEWATI dengan catatan Log, episode tetap dirakit; karaoke horizontal
  best-effort di dalam rakitan; lalu task publish dibuat), publish
  (task `Publish Long-form …` memakai `lf_video_file` tanggal itu,
  `_publish_ready_video(..., is_short=False, apply_karaoke=False)` —
  karaoke TIDAK diulang di publish); `_clean_task_title` juga
  membersihkan prefix `Publish Long-form ` (tanpa ini fallback judul
  jadi "Publish Long-form" yang lolos gate — ditemukan lewat tes).
- **`app/karaoke.py`:** `latest_vo_file(..., scope)` ("longform" hanya
  melihat `lf_vo_file` / `vo-longform-*`; "short" tidak pernah melihat
  `vo-longform-*`); `render_karaoke_overlay(..., comp, width, height,
  fps)`; `burn_karaoke(..., shortest)` + scale overlay ke ukuran video;
  `run_karaoke_for_longform()` (komposisi KaraokeLongform 1280x720 @
  15fps; skip bila episode > 30 dtk atau VO lebih panjang dari episode
  +10 dtk); `check_remotion_render()` kini juga merender 1 still
  KaraokeLongform.
- **`remotion-domang/src/KaraokeShort.tsx` + `Root.tsx`:** tipografi
  diskala dari `props.width` (48px @ 720 lebar, maks 72px); komposisi
  baru `KaraokeLongform` (1280x720 @ 15fps, memakai komponen yang sama,
  `calculateMetadata` props-driven). JANGAN render vertikal untuk video
  landscape.
- **Flag rollout:** `HAFIZTECH_LONGFORM_ENABLED` (default MATI — run
  Sabtu 5 Des 19:00 WIB masih jalur lama; nyalakan di Dokploy + redeploy
  sebelum run Selasa 8 Des 19:00 WIB). Flag hanya menggerbang pembuatan
  rantai dari jadwal; eksekutor tetap generik.
- **Dokumen:** blueprint §11 (rantai long-form + flag + batas);
  PANDUAN-SUBTITLE-KARAOKE.md §c (rantai long-form + namespace VO +
  KaraokeLongform + cara pasang `vo-longform-YYYY-MM-DD.mp3`).

### Batas yang JUJUR (baca sebelum menilai)

- **Maks 12 scene per episode** (fase 1). S1E1 punya 35 scene — rantai
  pertama ini sengaja dibatasi supaya satu run selesai dalam waktu yang
  wajar; scene ke-13+ dipotong dengan catatan di Log. Episode 12 scene
  ≈ 2 menit (tiap klip ~10 dtk karena backend mengembalikan 10 dtk).
- **QC frame (gading/kaki/loop) TETAP BUTUH mata manusia.** Yang ada di
  rakitan hanyalah pemeriksaan murah yang nyata: durasi, stream
  audio/video, frame hitam + frame beku, audibilitas VO. Rantai ini
  best-effort dan TIDAK BOLEH diklaim setara QC manual S1E1. (Temuan
  saat membangun: `freezedetect` tidak pernah menutup freeze yang
  berjalan sampai akhir klip — hanya ada `freeze_start` tanpa
  `freeze_duration` — jadi `check_clip` menghitung freeze tak tertutup
  sampai durasi klip; `blackdetect` tidak punya masalah ini.)
- **Karaoke long-form dibatasi 30 dtk** (`LONGFORM_KARAOKE_MAX_SECONDS`):
  render ProRes penuh episode 2 menit di container kecil kemungkinan
  melebihi anggaran tick (~10 menit), jadi karaoke dilewati untuk
  episode lebih panjang — episode tetap publish dengan VO. Angka ini
  harus diukur ulang di run nyata pertama; jangan menaikkan tanpa data.
  Render karaoke 1280x720 @ 15fps lalu di-upscale ffmpeg saat burn.
- **Thumbnail TIDAK masuk fase 1** — episode ter-upload tanpa thumbnail
  khusus (thumbnail default YouTube).
- **Sintesis VO di container tetap belum ada** (tool id 7 unavailable —
  tidak berubah). VO long-form juga butuh file VO dari luar:
  `vo-longform-YYYY-MM-DD.mp3` dilampirkan ke chatroom project (cara:
  sintesis di VM agent → volumedetect > -60 dB → lampirkan). Tanpa VO,
  episode publish bisu dengan catatan jujur; karaoke berlaku untuk
  episode berikutnya bila VO dipasang sesudah episode ter-posting.
- **Run Sabtu 5 Des 19:00 WIB MASIH jalur lama** (build ini tidak
  selesai sebelum itu). Target realistis: **run Selasa 8 Des 19:00 WIB**.

### Perilaku run Selasa 8 Des 19:00 WIB yang diharapkan

Bila flag sudah aktif sebelum 19:00 WIB: jadwal long-form due → tick
membuat rantai (riset, naskah JSON 2–12 scene, QC, VO) dalam satu tick;
tick berikutnya task video per scene membuat media job 16:9 (poller
menyelesaikan, klip diperiksa QC rakitan); setelah semua scene jadi,
rakitan menggabung + mux VO (bila ada) + karaoke horizontal bila episode
≤ 30 dtk dan VO ada; lalu task publish mengunggah sebagai video panjang
(unlisted, Made for Kids) dengan judul dari baris `Judul:` yang lolos
gate. Bila ada scene gagal total setelah 3x, episode tetap dirakit tanpa
scene itu (catatan di Log). Bila flag belum aktif, run memakai jalur lama
(posted=False) — tidak ada upload.

### Tes (baru 16, di tests/test_longform_pipeline.py; total suite 336 passed, 1 failed, 1 skipped, full suite dari kondisi bersih 5 Des 2026, 437 dtk — satu-satunya gagal adalah tripwire `fontSize: 48` di tests/test_remotion_vendor.py yang memang diubah kontraknya oleh skala tipografi (diperbaiki jadi `48 * (w / 720)` + `Math.min(72,`); sesudah perbaikan, 5 file terdampak — remotion/longform/shorts/gate/vo — 79 passed; `node --check app/static/app.js` lolos)

- Unit `parse_scenes` (fence / JSON mentah / tanpa JSON / scene tak
  lengkap / jepit durasi), helper long-form, `build_lf_vo_script_md`.
- Unit ffmpeg asli: `check_clip` (klip bagus lolos; hitam penuh + beku
  penuh hard-fail; file palsu hard-fail), `concat_clips` + `mux_vo`
  (1920x1080, audio ada), `assemble_episode` (dengan/tanpa VO; VO sunyi
  gagal jujur; tanpa klip gagal).
- Unit karaoke long-form: pemisahan scope `latest_vo_file`, skip tanpa
  VO / episode terlalu panjang / VO terlalu panjang, `burn_karaoke`
  meng-scale overlay 1280x720 ke video 1920x1080.
- Integrasi: deteksi jadwal long-form vs Shorts; flag mati → jalur lama;
  jadwal due → rantai 7 task sekali saja (tanpa rantai Shorts); rantai
  penuh → publish dengan URL watch + posts=1; gate memblokir judul
  revisi QC untuk long-form; rakitan melewati scene needs_owner.
- Perbaikan yang ditemukan tes: `_clean_task_title` untuk prefix
  long-form + `freezedetect` EOF (di atas).

### Verifikasi live sesudah deploy

(TBD — diisi sesudah push + auto-deploy; yang harus dicek live:
`GET /api/tools/3/check` menyebut KaraokeLongform, dan run Selasa 8 Des
19:00 WIB setelah flag diaktifkan.)


---

## Tambahan 5 Desember 2026 — Piper TTS (provider TES, perintah owner 02:45 WIB)

**Perintah owner:** "Coba pasang dan test. Iya tidaknya nanti" — setelah
dijelaskan bahwa sintesis Shortwave TIDAK BISA dipasang di HAFIZTECH
(biner x86-64, CLI-only, autentikasi lewat soket internal runtime).
Tujuan build ini: membuktikan sintesis suara BISA jalan di dalam
container sebagai alternatif — supaya owner bisa MENDENGAR dan memutuskan
nanti. **Piper BUKAN pengganti suara Domang yang terkunci sampai owner
bilang "iya".**

### Yang dipasang

- `piper-tts==1.9.0` di `requirements.txt` (TERVERIFIKASI ada di PyPI
  5 Des 2026, wheel `manylinux_2_17_aarch64` cp39-abi3 ~34 MB — jalan di
  host ARM64; onnxruntime ikut sebagai dependensi).
- 2 model suara Inggris medium dari `rhasspy/piper-voices` (repo MIT),
  diunduh saat build Docker ke `/app/piper-voices/` (TIDAK masuk repo git
  — masing-masing ~60 MB, repo publik tidak dibengkak):
  `en_US-lessac-medium.onnx` (laki-laki, dataset lessac, 63.201.294
  byte) + `en_US-amy-medium.onnx` (perempuan, dataset amy, 63.221.984
  byte), masing-masing + file `.onnx.json` (sample rate 22050 Hz,
  single-speaker). Lisensi dataset asal tiap suara tidak tercantum di
  file model — pemakaian untuk konten sendiri, bukan redistribusi model.
- Perkiraan ukuran image bertambah: ~34 MB (piper-tts) + ~15–20 MB
  (onnxruntime) + ~120 MB (2 model) = **~170 MB**.

### Wiring (app/vo.py, app/routers/resources.py, app/services.py)

- Saklar env `HAFIZTECH_VO_PROVIDER`: `"shortwave"` (default) = perilaku
  lama persis (tanpa sintesis di container, task VO menyimpan skrip);
  `"piper"` = sintesis per baris via CLI `piper` di `synthesize_vo_line`
  (satu-satunya perubahan jalur eksekusi VO — gate publish, rantai
  Shorts/long-form, dan isu looping leader TIDAK disentuh).
- Pemetaan TES `PIPER_VOICES` (9 karakter -> 2 model: Narrator/Domang/
  Harmoni/Tesso/Imbo/Ganesha -> lessac; Seroja/Ria/Lisa -> amy).
  **JELAS didokumentasikan di kode bahwa ini pemetaan tes, BUKAN voice
  terkunci** — voice ID + speed Shortwave (VOICE_BIBLE.md v1.4) TIDAK
  BERUBAH. Piper tidak boleh diklaim sebagai suara Domang/Narrator/dll.
- Per baris: `piper --model <model> --length-scale <100/speed, jepit
  0.5-2.0> --output_file <wav>` (teks via stdin) -> ffmpeg transcode ke
  mp3 (kontrak eksekutor: file baris .mp3, digabung `concatenate_mp3`)
  -> verifikasi audibilitas volumedetect > -60 dB. Gagal apa pun =
  `NoTTSProviderError` -> eksekutor menyimpan skrip VO dan rantai lanjut
  tanpa VO (pola KaraokeSkipped — tidak pernah memblokir publish).
  Alasan gagal yang jujur diteruskan ke Log + inbox (services.py: alasan
  per provider; teks lama dipertahankan persis bila saklar shortwave).
- Tool record baru **"TTS (Piper)"** (POST /api/tools; seed
  `seed_domang_murottal.py` juga ditambahkan, idempotent by name).
  Tool 7 "TTS (Shortwave)" TIDAK DIUBAH (tetap unavailable).
- Endpoint `GET /api/tools/{id}/check` untuk Piper (cabang SEBELUM
  cabang "tts" generik): `piper --version` + `check_piper_synthesis()`
  — sintesis NYATA 1 baris contoh ("Look, a red balloon!") dengan model
  lessac, melaporkan model + durasi + mean_volume + status saklar.

### File contoh untuk didengar (disintesis di VM agent)

File-file ini dibuat dengan model yang SAMA dan MELALUI FUNGSI PIPELINE
YANG SAMA (`vo_mod.synthesize_vo_line`, speed karakter) — jadi isinya
persis seperti yang dihasilkan pipeline bila saklar Piper aktif; Piper
offline deterministik, model + teks sama = audio sama dengan output
container. Satu-satunya yang beda: file ini dibuat di VM (x86-64),
karena file dari dalam container tidak bisa diambil langsung.

- `~/workspace/hafiztech/piper-sample-lessac.mp3` — "Look, a red
  balloon!", model lessac (laki-laki), speed Domang 70
  (length-scale 1.43): 2,45 dtk, mean_volume -15,2 dB.
- `~/workspace/hafiztech/piper-sample-amy.mp3` — "Look, a red
  balloon!", model amy (perempuan), speed Seroja 60
  (length-scale 1,67): 2,97 dtk, mean_volume -16,7 dB.

### Tes (baru 10, di tests/test_piper_provider.py)

- Pemetaan tes (9 speaker -> 2 model; VOICES terkunci tidak berubah),
  `piper_model_for_voice` + `piper_length_scale` (termasuk jepit),
  `vo_provider()` default shortwave.
- Sintesis per baris end-to-end dengan piper PALSU di PATH (skrip yang
  menghasilkan nada sine WAV via ffmpeg — pemanggilan CLI, transcode,
  volumedetect, dan ffprobe semuanya NYATA; hanya suara Piper-nya yang
  diganti nada): file mp3 ada, durasi ~0,5 dtk, audibilitas lolos.
- Gagal jujur: biner tidak ada / model tidak ada -> NoTTSProviderError.
- `check_piper_synthesis` (ok + gagal) dan endpoint check (Piper
  available + versi 1.9.0 + detail; Shortwave tetap unavailable).
- Integrasi rantai VO: saklar piper aktif -> task VO selesai dengan
  memory `vo_file` nyata (2 baris, mean_db > -60, durasi > 0,5 dtk),
  TANPA memory `vo_script` (bukan fallback), inbox tanpa "tidak ada
  provider TTS".
- Tambahan: sintesis NYATA lokal dengan biner + model asli (bukan
  palsu) lewat `.venv` (piper-tts 1.9.0 diinstal di .venv untuk tes
  ini): `check_piper_synthesis()` -> True ("sintesis contoh berhasil
  dengan model piper:en_US-lessac-medium, 2,6 dtk, mean_volume -17,3
  dB"); boot uvicorn lokal (DB temp, loop/poller mati) -> /health 200.
- `node --check app/static/app.js` lolos. Full suite: **347 passed,
  1 skipped, 6 warnings, 463 dtk** (5 Des 2026, kondisi bersih — 337
  sebelumnya + 10 tes Piper baru).

### Batasan jujur

- **Suara BUKAN suara Domang / Narrator / karakter mana pun** — 9
  karakter dipetakan ke 2 suara dewasa generik (lessac/amy). Domang
  (anak 4 tahun) akan terdengar seperti pria dewasa; Seroja (bayi)
  seperti wanita dewasa. Keputusan "iya/tidak" ada di owner.
- Kualitas model "medium" (bukan high) — cukup jelas untuk tes
  (mean -15 s.d. -17 dB pada kalimat contoh), bukan kualitas produksi.
- Length-scale adalah perkiraan kasar dari speed Shortwave (100/speed)
  — tempo mungkin perlu dikalibrasi ulang bila dipakai serius.
- Image bertambah ~170 MB; build Docker lebih lama (unduh 120 MB model
  + install piper-tts tiap build).
- Bila owner bilang "tidak": matikan dengan TIDAK menyetel env
  (default sudah shortwave) — tidak perlu deploy ulang; bila bilang
  "iya": setel `HAFIZTECH_VO_PROVIDER=piper` di Dokploy env + redeploy,
  lalu verifikasi lewat check endpoint + run Shorts berikutnya.

### Verifikasi live sesudah deploy

TERVERIFIKASI 5 Des 2026 ~03:03 WIB (push commit
`04f080606a570d895aa82929b056861f54fe7327`, auto-deploy ~4–5 mnt —
lebih lama dari biasa karena image +~170 MB): tool "TTS (Piper)" dibuat
live via POST /api/tools (id 8; 7 tool lama utuh, Shortwave tetap
unavailable). `GET /api/tools/8/check` 4x berturut-turut ->
`available: true, version: "piper 1.9.0"`, detail: "sintesis contoh
'Look, a red balloon!' berhasil dengan model piper:en_US-lessac-medium
(2,4–2,7 dtk, mean_volume -15,6 s.d. -16,0 dB (> -60 dB)) — provider
belum diaktifkan (HAFIZTECH_VO_PROVIDER=shortwave — default)". /health
200 (smtp+oauth true). Satu cek pertama setelah deploy masih
menjawab kode lama (available false) — deploy belum selesai saat itu,
bukan cacat check.

## Tambahan 5 Desember 2026 — Piper: 1 suara per karakter + KOREKSI lessac (perintah owner 08:33 WIB)

**Perintah owner:** "Tolong tambah beberapa suara lain dan sesuaikan dengan
masing-masing karakter gajah. Buatkan contoh suaranya" — lanjutan build
Piper: 9 karakter Domang's World masing-masing punya suara sendiri
(1 file contoh per karakter). Tetap TES — saklar
`HAFIZTECH_VO_PROVIDER` default `'shortwave'` (Piper TIDAK aktif);
owner memutuskan iya/tidak nanti setelah mendengar.

### KOREKSI PENTING — "lessac" ternyata PEREMPUAN

Build Piper pertama (03:06 WIB) memasang `en_US-lessac-medium` sebagai
suara LAKI-LAKI dan memetakan keenam karakter laki-laki ke sana, lalu
contoh `piper-sample-lessac.mp3` disampaikan ke owner sebagai suara
laki-laki. Itu SALAH. Verifikasi 5 Des 2026 08:xx WIB: pembicara dataset
Lessac (Blizzard 2013, CSTR Edinburgh) adalah **Catherine Byers —
perempuan** ("biography of her"), dan pengukuran nada median (YIN +
autokorelasi, dua estimator independen, sampel resmi piper-samples)
menguatkan: lessac ~188 Hz — di klaster perempuan (amy 187, hfc_female
199, ljspeech 200 Hz), jauh di atas laki-laki (93–147 Hz). Model
`lessac` DIHAPUS dari Dockerfile + pemetaan; file contoh lama
`piper-sample-lessac.mp3` diganti namanya menjadi
`piper-sample-lessac-SUPERSEDED-female.mp3` supaya tidak membingungkan.
Koreksi ini harus disampaikan ke owner secara eksplisit (ia mendengar
lessac dengan label laki-laki). Pelajaran: jenis kelamin suara JANGAN
diasumsikan dari nama model — verifikasi dari dataset + pengukuran nada.

### Cara memilih 9 suara (terukur, bukan tebakan buta)

Median F0 diukur dari sampel resmi piper-samples (paragraf Wikipedia
yang sama untuk semua suara) dengan dua estimator independen (autokorelasi
+ YIN via aubio) — hasilnya cocok sampai ±10 Hz:

| Model | Median F0 | Jenis | Lisensi |
|---|---|---|---|
| en_US-joe-medium | 93 Hz | laki-laki | CC0 |
| en_US-norman-medium | 102 Hz | laki-laki | domain publik (Librivox) |
| en_US-john-medium | 114 Hz | laki-laki | domain publik (Librivox) |
| en_US-mike-medium | 120 Hz | laki-laki | CC0 |
| en_US-bryce-medium | 129 Hz | laki-laki | domain publik |
| en_US-sam-medium | 147 Hz | NON-BINER by design | Apache 2.0 |
| en_US-kathleen-medium | 147 Hz | perempuan | CC0 |
| en_US-amy-medium | 187 Hz | perempuan | Mimic3 (per repo — tidak dirinci di model card) |
| en_US-hifi_tts_92-medium | 207 Hz | perempuan (Cori Samuel, "her recordings") | CC BY 4.0 (butuh atribusi) |

Pemetaan (urutan nada relatif mengikuti Voice Bible — Domang tertinggi
laki-laki, Narrator terendah, Seroja tertinggi perempuan, Ria terendah
perempuan):

| Karakter | Model Piper | Alasan singkat |
|---|---|---|
| Narrator | en_US-joe-medium (93 Hz) | laki-laki TERDALAM — narator mid-low, tenang |
| Domang | en_US-bryce-medium (129 Hz) | laki-laki TERTINGGI yang jelas laki-laki — anak 4 thn, paling ceria |
| Seroja | en_US-hifi_tts_92-medium (207 Hz) | perempuan TERTINGGI — bayi perempuan, paling tinggi + lembut |
| Harmoni | en_US-mike-medium (120 Hz) | laki-laki menengah-atas, cerah — anak 8 thn musikal |
| Tesso | en_US-john-medium (114 Hz) | laki-laki menengah, mantap — pemuda 18 thn percaya diri |
| Ria | en_US-kathleen-medium (147 Hz) | perempuan TERENDAH — ibu 55 thn, dalam + lambat + menenangkan |
| Lisa | en_US-amy-medium (187 Hz) | perempuan menengah — bibi 45 thn, hangat, lebih cerah dari Ria |
| Imbo | en_US-norman-medium (102 Hz) | laki-laki menengah-bawah, ceria — anak 15 thn |
| Ganesha | en_US-sam-medium (147 Hz) | TERTINGGI yang tersisa + androgini — bayi laki-laki, kata tunggal, paling lambat; sam adalah suara NON-BINER by design (Accenture), dipakai karena paling dekat dengan "sangat tinggi dan lembut" — owner menilai dari contohnya |

DITOLAK dengan alasan tercatat: `ryan` + `hfc_male`/`hfc_female`
(CC BY-NC-SA — non-komersial, bertentangan dengan target monetisasi
YPP channel); `kusal`/`reza_ibrahim` (lisensi/aksen tidak jelas);
semua model multi-speaker (`arctic`, `l2arctic`, `libritts`,
`libritts_r`, `aru`, `semaine`, `vctk` — kode tidak punya dukungan
`--speaker`). Semua suara dewasa — TIDAK ADA suara anak di katalog
Piper; Domang (4 thn, target Shortwave ~352 Hz) tetap akan terdengar
seperti laki-laki dewasa muda. Lisensi hifi_tts_92 (CC BY 4.0) butuh
atribusi bila dipakai produksi (cantumkan di deskripsi video).

### Yang berubah (kode)

- `Dockerfile`: daftar unduh 2 model -> 9 model (joe, bryce,
  hifi_tts_92, mike, john, kathleen, amy, norman, sam); lessac DIHAPUS.
  Ukuran: 9 x ~63,2 MB = **~569 MB model di image** (sebelumnya ~126 MB
  untuk 2 model) — image bertambah bersih **~443 MB** + ~50 MB
  piper-tts/onnxruntime (sudah ada sejak build pertama).
- `app/vo.py`: `PIPER_VOICES` 9 karakter -> 9 model (satu per karakter);
  konstanta lama `PIPER_MODEL_MALE`/`PIPER_MODEL_FEMALE` dihapus,
  diganti `PIPER_MODELS` (tuple 9 nama). `check_piper_synthesis()`
  sekarang menyebut daftar 9 model terpasang di detailnya. Docstring
  modul + `check_piper_synthesis` diperbarui (koreksi lessac).
  Voice ID + speed Shortwave TIDAK BERUBAH; saklar default tetap
  `'shortwave'`.
- `seed_domang_murottal.py`: deskripsi tool "TTS (Piper)" diperbarui
  (9 model + koreksi lessac).
- `tests/test_piper_provider.py`: fixture `fake_piper` membuat model
  palsu untuk SEMUA `PIPER_MODELS`; tes pemetaan menegaskan 9 model
  berbeda + lessac tidak ada di mana pun; tes baru
  `test_piper_dockerfile_vendors_every_mapped_model` (Dockerfile
  mengunduh persis model yang dipetakan — tidak kurang, tidak lebih);
  ekspektasi `check_piper_synthesis` + endpoint check diperbarui
  (model Narrator sekarang `joe`, detail menyebut "model terpasang (9)").

### File contoh untuk didengar (9 file, disintesis di VM agent)

Sama seperti sebelumnya: model yang SAMA + fungsi pipeline yang SAMA
(`vo_mod.synthesize_vo_line`, speed karakter dari Voice Bible) + kalimat
yang SAMA ("Look, a red balloon!") — dibuat di VM (x86-64) karena file
dari container tidak bisa diambil; Piper offline deterministik, jadi
audio = output container bila saklar aktif.

- `~/workspace/hafiztech/piper-sample-narrator.mp3` — joe, speed 65
  (length-scale 1,54): 2,79 dtk, mean_volume -18,5 dB.
- `~/workspace/hafiztech/piper-sample-domang.mp3` — bryce, speed 70
  (length-scale 1,43): 2,76 dtk, mean_volume -15,7 dB.
- `~/workspace/hafiztech/piper-sample-seroja.mp3` — hifi_tts_92, speed 60
  (length-scale 1,67): 1,88 dtk, mean_volume -15,6 dB.
- `~/workspace/hafiztech/piper-sample-harmoni.mp3` — mike, speed 65
  (length-scale 1,54): 2,04 dtk, mean_volume -14,5 dB.
- `~/workspace/hafiztech/piper-sample-tesso.mp3` — john, speed 65
  (length-scale 1,54): 2,91 dtk, mean_volume -17,7 dB.
- `~/workspace/hafiztech/piper-sample-ria.mp3` — kathleen, speed 80
  (length-scale 1,25): 1,68 dtk, mean_volume -14,1 dB.
- `~/workspace/hafiztech/piper-sample-lisa.mp3` — amy, speed 80
  (length-scale 1,25): 2,28 dtk, mean_volume -16,9 dB.
- `~/workspace/hafiztech/piper-sample-imbo.mp3` — norman, speed 65
  (length-scale 1,54): 2,44 dtk, mean_volume -17,2 dB.
- `~/workspace/hafiztech/piper-sample-ganesha.mp3` — sam, speed 45
  (length-scale 2,00, dijepit): 3,42 dtk, mean_volume -18,3 dB.
  (Paling panjang — sesuai speed 45 yang paling lambat.)

File lama: `piper-sample-lessac.mp3` -> `piper-sample-lessac-SUPERSEDED-female.mp3`
(mislabeled, jangan dipakai); `piper-sample-amy.mp3` (speed 60, tes Seroja)
-> `piper-sample-amy-SUPERSEDED.mp3` (digantikan `piper-sample-lisa.mp3`,
amy pada speed Lisa 80).

### Tes + verifikasi live

- Full suite: **348 passed, 1 skipped, 6 warnings, 813 dtk** (5 Des 2026,
  kondisi bersih — 347 sebelumnya + 1 tes baru
  `test_piper_dockerfile_vendors_every_mapped_model`; tes pemetaan
  diperbarui ke 9 model berbeda + lessac dilarang).
- Dua kegagalan di run pertama (BUKAN dari perubahan ini): 2 tes kalender
  (`test_tick_creates_one_prep_task_and_priority_marks`,
  `test_tick_ignores_past_events`) gagal karena tanggal — begitu "today"
  (UTC) mencapai 5 Des, Harbolnas 12 Des masuk horizon 7 hari tick dan
  mark-nya menumpang di hitungan tes yang tidak memfilter judul. Tes itu
  lolos saat today <= 4 Des dan akan gagal untuk siapa pun yang menjalankan
  suite mulai 5 Des, di tree mana pun. Perbaikan (hanya di TES, logika
  produksi tidak disentuh): hitungan mark difilter berdasarkan judul
  event yang diuji — maksud tes (tick membuat persiapan untuk event yang
  diuji; tick mengabaikan event yang lewat) tidak berubah. Plus 1 tes
  baru saya sendiri yang salah baca Dockerfile (loop `for m in ...`
  memakai variabel `$m`, bukan nama literal) — diperbaiki ke parsing
  daftar loop.
- `node --check app/static/app.js` lolos. Sintesis NYATA 9 contoh di VM
  dengan biner + model asli: semua lolos audibilitas (lihat tabel di atas).

### Verifikasi live sesudah deploy

TERVERIFIKASI 5 Des 2026 ~09:2x WIB (push commit
`ed23de0e5459cfc2a4c198e66599ef4ea0745559`, auto-deploy — image lebih
besar, ~570 MB model): /health 200 (smtp+oauth true).
`GET /api/tools/8/check` -> `available: true, version: "piper 1.9.0"`,
detail: "sintesis contoh 'Look, a red balloon!' berhasil dengan model
piper:en_US-joe-medium (2,8 dtk, mean_volume -18,8 dB (> -60 dB)) —
provider belum diaktifkan (HAFIZTECH_VO_PROVIDER=shortwave — default);
model terpasang (9): en_US-amy-medium, en_US-bryce-medium,
en_US-hifi_tts_92-medium, en_US-joe-medium, en_US-john-medium,
en_US-kathleen-medium, en_US-mike-medium, en_US-norman-medium,
en_US-sam-medium". Cek pertama sesudah push masih menjawab kode lama
(lessac) — deploy belum selesai saat itu, bukan cacat check.

## Tambahan 5 Desember 2026 — Perbaikan executor naskah long-form + parser VO (perintah owner malam hari)

Dua cacat dari run Sabtu 5 Des 19:00 WIB, diperbaiki dalam satu pekerjaan
(perintah owner 22:39 WIB: "Perbaiki executor naskahnya" + "Ya, perbaiki
tugas VO-nya").

### Perbaikan A — Executor naskah long-form (task 19 macet)

Bukti live sebelum perbaikan: task 19 "Naskah Long-form 2026-12-05"
pending dengan revision 0 sesudah 15+ percobaan gagal (19:00–21:00 WIB);
task 20 QC needs_owner (rev 3); task 21 VO pending. Log tick berulang:
"naskah long-form tidak berisi daftar scene JSON yang valid". Isi memory
id 67 (naskah yang dihasilkan): HANYA baris `Judul: The Blue Puddle |
Learn BLUE with Domang | Domang's World` (64 karakter, tanpa blok json).
Memory id 50/52–63 (11 baris): kalimat error provider "Sorry, I ran into
a problem while responding. Please try again." tersimpan sebagai draft.

Akar masalah (tiga lapis):
1. Prompt executor naskah long-form (`app/services.py`, blok script)
   meminta SATU blok ```json, TAPI instruksi dasar system prompt di baris
   yang sama berkata "Jawab dalam Bahasa Indonesia" — model menulis prosa
   Indonesia (atau hanya baris Judul) sehingga `parse_scenes()` gagal.
2. Validasi gagal -> task tetap "pending" dan di-retry tiap tick dengan
   prompt YANG SAMA -> gagal selamanya; revision tidak pernah naik (tick
   hanya menaikkan revisi untuk task 'failed', bukan 'pending').
3. Kalimat error provider diperlakukan sebagai draft dan tersimpan di
   memory sebagai `agent_result`.

Yang diubah (`app/services.py`):
- Prompt naskah long-form tegas JSON-only: instruksi "Jawab dalam Bahasa
  Indonesia" DIGANTI aturan "Keluarkan HANYA baris 'Judul:' dan SATU blok
  ```json — tanpa kalimat pembuka/penutup, tanpa penjelasan, tanpa prosa
  di luar blok json" (narasi scene tetap bahasa Inggris); `_lf_scene_rule`
  kini berisi contoh bentuk SATU scene lengkap supaya formatnya terjangkar.
- Repair loop: bila `parse_scenes()` gagal, executor mencoba SEKALI lagi
  dengan perintah korektif eksplisit ("keluarkan HANYA baris 'Judul: ...'
  lalu SATU blok ```json ... — tanpa kalimat pembuka/penutup, tanpa
  penjelasan, tanpa prosa"); draft perbaikan yang valid disimpan sebagai
  `agent_result` baru (yang dibaca QC adalah yang terbaru).
- Batas percobaan: bila perbaikan juga gagal, revision naik lewat
  `task_revise` (mekanisme yang sudah ada); pada revisi ke-3 task jadi
  `needs_owner` + inbox urgent ke owner dengan alasan jujur + catatan Log
  ("percobaan ke-N dari 3"). Task tidak pernah pending selamanya.
- `_call_chat_model`: jawaban provider yang diawali "Sorry, I ran into a
  problem" diperlakukan sebagai kegagalan model (kembali None + alasan),
  bukan draft — supaya tidak mencemari memory.

### Perbaikan B — Tugas VO membacakan arahan visual sebagai narasi

Bukti live: memory kind 'vo_script' id 38 (project 1, 4 Des 2026) — 28
baris, disintesis jadi `vo-2026-12-04.mp3` 309,5 dtk (mean -21,8 dB) untuk
klip ~50 dtk. Baris yang SALAH dibacakan sebagai Narrator: header
"SHORTS S1E1 — T H E R E D BALLOON", metadata format ("YouTube Shorts,
Vertical 1080×1920, target fifty seconds, English, ages four-eight"),
"Sunny Meadow — master painting, Daytime variant", daftar pemain,
"R E D only", "Visual locks for all scenes:" + SATU paragraf raksasa
spesifikasi desain karakter dengan kode hex (#9AA5B5, #3E7C4F, #E63946,
dsb. — baris ini saja ~102 dtk), arahan panggung ("Storybook page over
Sunny Meadow...", "Domang stands upright in the lower two-thirds of the
vertical frame...", "The string slips gently... Slow wonder zoom.").

Akar masalah: `app/vo.py parse_script_lines()` — aturan "baris prosa
tanpa prefix speaker -> Narrator", dan hanya baris 'Judul:' yang dilewati.
Label seperti "Format:", "Location:", "Visual:" diperlakukan sebagai
speaker tak dikenal lalu tetap dibacakan sebagai Narrator.

Yang diubah (`app/vo.py`):
- `parse_script_lines()` kini MEMBUANG baris non-ucapan, dengan peringatan
  yang TERCATAT (masuk `warnings` -> tersimpan di memory `vo_script`):
  (a) label non-ucapan di awal baris — `Format:`, `Location:`, `Cast:`,
  `Learning word:`, `Visual:`, `Visual locks`, `On-screen ...`,
  `Continuity:`, `Title card`; (b) baris prosa yang mengandung kode warna
  hex (`#[0-9A-Fa-f]{6}`), penanda episode (`S1E1`), atau penanda arahan
  visual/framing (`bipedal`, `quadruped`, `master painting`, `storybook
  page`, `vertical frame`, `of/in the frame`, `zoom`, `on-screen` /
  `on screen`, `visual lock` — dicocokkan dengan batas kata supaya
  "zooms" di dalam dialog tidak ikut terbuang); (c) header huruf kapital
  semua (≥2 kata, tanpa tanda kutip). Aturan penyaringan hanya berlaku
  untuk baris TANPA prefix speaker dikenal — dialog (`DOMANG: ...`)
  tidak pernah diperiksa.
- Prompt executor naskah/QC diperkuat (`app/services.py`): segala yang
  BUKAN ucapan HARUS ditulis dengan prefix label (`Visual:`, `Format:`,
  `Location:`, `Cast:`, `On-screen text:`, `Continuity:`) — SATU cara,
  konsisten; prompt auto-fix QC membawa aturan yang sama (kecuali untuk
  naskah long-form, yang visualnya sudah di field "prompt" tiap scene).
- Voice ID/speed (VOICES/SPEEDS) TIDAK berubah; logika karaoke/publish
  TIDAK disentuh.

### Tes (baru 6)

- `tests/test_vo_pipeline.py::test_parse_script_lines_drops_visual_directions_dec4`
  — fixture = naskah Shorts 4 Des ASLI (memory id 37, 2962 karakter).
  Hasil: HANYA 11 baris ucapan lolos (speaker + teks diverifikasi persis);
  tidak ada baris berisi kode hex / "Visual locks" / "vertical frame" /
  "zoom" / "Storybook" / "master painting" / "SHORTS S1E1" / "On-screen" /
  "Continuity" / "bipedal"; 24 peringatan tercatat; perkiraan durasi
  ~75 kata pada 125 kata/menit = 36 dtk (dari 309,5 dtk) — masuk 30–50 dtk.
- `tests/test_longform_pipeline.py` (5 baru):
  `test_parse_scenes_rejects_blue_puddle_prose` (isi memory 67 + prosa
  bebas -> []); `test_longform_script_prompt_is_json_only` (prompt
  long-form tanpa "Jawab dalam Bahasa Indonesia" + berisi contoh scene;
  prompt Shorts tetap Bahasa Indonesia + aturan label VO);
  `test_longform_script_executor_repairs_prose_then_succeeds` (percobaan
  1 prosa -> repair loop -> draft JSON valid tersimpan, task done, model
  dipanggil tepat 2x);
  `test_longform_script_executor_escalates_after_max_revisions`
  (revision 2 + gagal terus -> needs_owner, revision 3, inbox urgent
  berisi "scene JSON" dan "3x");
  `test_call_chat_model_rejects_provider_error_string` (kalimat error
  provider -> (None, "pesan error"), bukan draft).

### Tes + verifikasi live

- Full suite: **354 passed, 1 skipped, 6 warnings, 517 dtk** (5 Des 2026,
  23:00 WIB — 348 sebelumnya + 6 tes baru).
- `node --check app/static/app.js` lolos (tidak ada perubahan JS; dicek
  sebagai rutinitas).

### Verifikasi live sesudah deploy

TERVERIFIKASI 5 Des 2026 ~23:05 WIB (push commit
`0409fcb3b854072e948b84e8fda5a2757eb59f17`, auto-deploy; /health 200).
Tick manual `POST /api/projects/1/leader/tick` (~23:04 WIB): checked 10,
0 dijalankan, 2 gagal, 1 butuh owner. **Kode baru TERBUKTI jalan di live:**
task 19 revision 0 -> 1 (pertama kalinya revision naik — sebelumnya rev 0
sesudah 15+ gagal) dan Log membawa kalimat baru "naskah long-form tidak
berisi daftar scene JSON yang valid — percobaan ke-1 dari 3 (status:
pending)". **TAPI scene BELUM terbentuk:** model tetap mengembalikan
hanya baris Judul pada percobaan pertama DAN perbaikan (memory id 84/85,
masing-masing 64 karakter: "The Blue Puddle" dan "The Red Balloon |
Learn RED with Domang!"). Task 19 tetap pending (rev 1); sesuai desain,
bila 2 tick berikutnya juga gagal, task jadi needs_owner + inbox urgent.
Penyebab di sisi model BELUM dapat ditentukan dari data yang ada
(dugaan: degradasi provider — kalimat error "Sorry, I ran into a
problem..." muncul 11x di memory hari ini; atau prompt sistem yang
terlalu panjang untuk model ini). TIDAK dipaksa berulang — satu tick
manual sesuai perintah.

### Batasan jujur

- Perbaikan A tidak menjamin model mengembalikan JSON valid — ia hanya
  membuat prompt tidak bertentangan, memberi satu kesempatan perbaikan,
  dan menjamin eskalasi (bukan macet selamanya). Bila provider terus
  error ("Sorry, I ran into a problem..."), task akan mencapai
  needs_owner dalam ~3 tick (±15 menit) dan butuh tindakan owner.
- Perbaikan B menyaring dari TEKS draft yang sudah ada. Bila naskah
  mendatang menulis arahan visual sebagai prosa polos tanpa label dan
  tanpa kata kunci yang dikenal (mis. "Domang tersenyum lalu menoleh"),
  baris itu masih bisa lolos sebagai narasi — penyaring kata kunci
  sengaja dibuat ketat supaya dialog/narasi asli tidak ikut terbuang.
- Task 20 (QC Long-form 5 Des) SUDAH needs_owner (rev 3) sebelum
  perbaikan ini — tick tidak menyentuh task needs_owner. Bila task 19
  berhasil sesudah perbaikan, QC tetap butuh tindakan owner (revise /
  reset manual) sebelum rantai lanjut; perbaikan ini tidak me-resetnya.
- File VO `vo-2026-12-04.mp3` yang sudah terpasang (309 dtk) TIDAK
  diubah; judul Short 4 Des yang sudah terposting TIDAK diubah.

## Tambahan 5 Desember 2026 — Naskah long-form per batch + penjaga task 'running' (perintah owner 23:32 WIB)

Dua cacat lanjutan dari run long-form Sabtu 5 Des 19:00 WIB (diselidiki
parent sebelum perintah, bukan dari nol):

1. Model muse-spark via muse2api **gagal pada output panjang, bukan
   karena prompt executor** — probe chatroom terkontrol malam itu:
   jawaban pendek OK, JSON 2 scene OK, JSON 5 scene (2.265 karakter) OK
   dan valid, JSON 12 scene GAGAL (hanya baris Judul, 27 karakter); sore
   harinya lebih parah (13x error provider "Sorry, I ran into a problem
   while responding. Please try again." sebagai draft, 19:17–20:22 WIB).
   Ambang terbukti: 5 scene bisa, 12 scene tidak.
2. Task 19 "Naskah Long-form 2026-12-05" **macet status 'running' sejak
   23:06:53 WIB** — tick 23:06 memulainya, tick selesai 23:17 tanpa
   pernah menyelesaikannya (tanpa memory baru, tanpa perubahan status,
   tanpa baris log untuk task itu). Tick hanya mengambil task 'pending',
   jadi task 19 tidak akan pernah dicoba lagi. Endpoint revise TIDAK
   membantu (`task_revise` mempertahankan status — rev naik tapi tetap
   'running').

### Perbaikan 1 — Naskah long-form per batch kecil

- `app/longform.py`: konstanta baru `LONGFORM_SCENES_PER_CALL = 5`
  (angka yang TERBUKTI bisa — jangan pakai angka lain tanpa bukti) +
  `batch_ranges(total=12, per_call=5)` -> `[(1, 5), (6, 10), (11, 12)]`.
  `LONGFORM_MAX_SCENES = 12` TIDAK berubah.
- `app/services.py` — `_lf_validate_batch(draft, start, end, need_title)`:
  sukses bila `parse_scenes()` menghasilkan >= jumlah yang diminta
  (diambil N pertama, dinomori ulang ke rentang batch); batch 1 wajib
  membawa baris `Judul:` (regex `^Judul:`), batch berikutnya tidak.
- `app/services.py` — `_lf_run_batches(account_id, make_system,
  user_prompt, project_id)`: tiap batch memakai prompt JSON-only seperti
  sebelumnya (baris 'Judul:' hanya di batch pertama; batch 2+ malah
  dilarang eksplisit menulis Judul; tiap batch menyebut nomor scene yang
  diminta); batch 2+ menerima scene sebelumnya sebagai JSON di user
  prompt (kontinuitas cerita + penomoran bersambung); tiap batch
  divalidasi sendiri + repair 1x bila gagal; hasil digabung jadi SATU
  daftar scene lalu dikembalikan; bila satu batch gagal total (setelah
  repair) -> error yang **menyebut nomor batch** ("batch scene 6–10
  gagal: ..."); model mengembalikan None (timeout/error) di batch mana
  pun -> transient (pending tanpa naik revisi, seperti dulu).
- Cabang script long-form di `execute_agent_task` ditulis ulang:
  sukses -> SATU `agent_result` berisi `Judul:` + blok json 12 scene,
  divalidasi sekali lagi dengan `parse_scenes()` sebelum `_finish("done")`
  (batch perantara TIDAK disimpan — QC membaca agent_result terbaru, jadi
  menyimpan batch parsial akan membuat QC hanya melihat scene terakhir);
  gagal -> `task_revise` + Log dengan nomor batch (rev 3 -> needs_owner +
  inbox urgent, seperti sebelumnya). Jalur naskah non-long-form
  (Shorts/dll) TIDAK berubah.

### Perbaikan 2 — Penjaga task 'running' yang macet

- `app/services.py` — `_reset_stale_running_tasks(conn, project_id)`
  (dipanggil di awal content check tiap `leader_tick`, SEBELUM query
  task pending): task non-video (`research`/`plan`/`script`/`content`/
  `qc`/`voice`) yang 'running' lebih dari `STALE_RUNNING_MINUTES = 15`
  direset ke 'pending' + dicatat di project_log ("Task '...' macet di
  status running sejak ... — direset ke pending."). Angka 15 menit
  diverifikasi dari kode: eksekusi sah terlama = 2 panggilan model x
  timeout 90 dtk + overhead — jauh di bawah 15 menit. Guard HARUS sempit:
  task video TIDAK PERNAH direset (sah menunggu media job — dicek dulu
  `media_jobs` pending/running untuk task itu, mengikuti pola `_park()`);
  task 'running' yang masih segar (<15 menit) tidak disentuh. Karena
  guard berjalan di tick, task 19 otomatis terbebas pada tick berikutnya
  — tanpa edit DB manual, tanpa endpoint baru.
- `app/services.py` — `_execute_task_guarded(task, account_id,
  project_id)`: membungkus kedua pemanggilan `execute_agent_task` di
  tick (loop pending + loop failed). Bila eksekutor melempar exception
  tak terduga (bukan kegagalan model biasa — itu sudah ditangani di
  dalam eksekutor), task dikembalikan ke 'pending' HANYA bila status DB
  masih 'running' + dicatat di Log ("eksekutor gagal tak terduga (...) —
  task dikembalikan ke pending.").
- Audit jalur return: SEMUA cabang executor (script/vo/qc/video/
  assemble/publish) sudah berakhir di `_finish`/`_park`/UPDATE status
  eksplisit — satu-satunya lubang adalah exception di tengah cabang
  (mis. DB lock, `build_prompt` gagal, error sintesis di luar
  `NoTTSProviderError`), yang kini ditutup oleh `_execute_task_guarded`
  + penjaga 15 menit sebagai backstop.

### Tes (baru 8, diubah 3)

- `tests/test_longform_pipeline.py`: `test_batch_ranges`;
  `test_longform_script_batches_merge_twelve_scenes` (mock 3 batch ->
  SATU agent_result 12 scene, penomoran 1–12 bersambung, Judul hanya di
  batch 1, tidak ada batch yang meminta >5 scene);
  `test_longform_script_batch_failure_names_batch` (batch 2 gagal setelah
  repair -> task pending rev 1, alasan + Log menyebut "batch scene
  6–10", TIDAK ADA agent_result parsial); `test_longform_script_prompt_is_json_only`
  ditulis ulang batch-aware; `test_longform_script_executor_repairs_prose_then_succeeds`
  ditulis ulang (prosa batch 1 -> repair valid -> batch 2/3 valid ->
  SATU agent_result 12 scene, 4 panggilan model);
  `test_longform_chain_full_run_to_publish` disesuaikan: naskah kini
  selalu 12 scene (bukan 2) — 12 task video, 12 media job 16:9, rakitan
  12 klip.
- `tests/test_leader_tick.py`: `test_tick_resets_stale_running_task`
  (20 menit -> reset + Log + dieksekusi tick yang sama sampai done);
  `test_tick_does_not_reset_fresh_running_task` (2 menit -> tetap
  'running'); `test_tick_does_not_reset_video_task_with_active_media_job`
  (video + media job pending -> tetap 'running');
  `test_tick_does_not_reset_task_with_active_media_job` (script + media
  job aktif -> tetap 'running');
  `test_tick_guarded_execution_parks_task_on_unexpected_error`
  (`_call_chat_model` melempar -> tick 200, task kembali 'pending', Log
  "gagal tak terduga").

### Tes + verifikasi live

- Full suite: **362 passed, 1 skipped, 6 warnings (868 dtk)** — run
  kedua; run pertama (865 dtk) melaporkan 3 gagal yang ketiganya
  LOLOS saat dijalankan ulang terpisah (`test_due_longform_schedule_creates_chain_once`,
  `test_longform_chain_full_run_to_publish`,
  `test_vo_task_synthesizes_with_piper_when_enabled`) dan lolos juga
  dalam run 5 file tetangga (75 passed) — flake/order-dependence di
  bawah beban VM (load ~1,9), BUKAN cacat kode; run ulang penuh hijau
  mengonfirmasi. (Catatan: suite pertama sesudah perbaikan batch juga
  sempat gagal 1x di `test_longform_chain_full_run_to_publish` karena
  tes itu masih mengasumsikan draft 2 scene — diperbaiki ke 12 scene,
  lolos sesudahnya.)
- `node --check app/static/app.js` lolos (JS tidak disentuh).

### Verifikasi live sesudah deploy

TERVERIFIKASI 6 Des 2026 ~00:40–00:42 WIB (push commit
`c982a773dbfb2f1bc781038a521ffa05bade2b4f`, auto-deploy; /health 200).
Tick manual 00:34 WIB masih berjalan di kode LAMA (deploy belum selesai
— tick 3 detik, 0 dijalankan, task 19 tetap 'running'), jadi BUKAN
bukti. Bukti kode baru datang dari tick loop 00:40:08 WIB: Log membawa
kalimat baru **"Task 'Naskah Long-form 2026-12-05 ...' macet di status
running sejak 2026-12-05T16:06:53+00:00 — direset ke pending."** —
penjaga TERBUKTI jalan dan task 19 TERBEBAS dari 'running' tanpa edit DB
manual. Tick yang sama lalu menjalankan executor batch: **tapi model
TETAP GAGAL walau batch sudah 5 scene** — Log 00:42:03 WIB: "batch
scene 1–5 gagal: model tidak mengembalikan 5 scene JSON yang valid
(setelah 1x perbaikan) (percobaan ke-2 dari 3, status: pending)".
Memory terbaru (id 85) = baris Judul saja ("The Red Balloon | Learn RED
with Domang! | Domang's World", 64 karakter) — pola gagal yang SAMA
seperti sebelum perbaikan (Judul saja, judul episode berbeda). **0 scene
terbentuk.** Keberhasilan JSON 5 scene dari probe terkontrol malam itu
TIDAK terulang di live 00:40 WIB — kondisi model malam ini lebih buruk
dari saat probe. TIDAK dipaksa retry berulang: sesuai desain, tick loop
berikutnya mencoba lagi (rev 2 -> bila gagal, rev 3 -> needs_owner +
inbox urgent). Status akhir: task 19 pending rev 2; task 20 QC tetap
needs_owner rev 3 (tidak direset, sesuai perintah); task 21 VO pending
(menunggu scene).

### Batasan jujur

- Perbaikan batch TIDAK menjamin model mengembalikan JSON valid — ia
  hanya menjaga tiap panggilan tetap di bawah ambang output panjang yang
  terbukti (5 scene). Bila provider memburuk lagi (error "Sorry..."),
  batch tetap bisa gagal; eskalasi rev 3 -> needs_owner berlaku seperti
  sebelumnya.
- Penjaga TIDAK menyentuh task video/assemble/publish yang 'running'
  (sengaja — video sah menunggu media job sampai timeout poller 30
  menit; rakitan/upload bisa lama). Bila task video/assemble/publish
  macet, tetap butuh pemeriksaan manual.
- Task 20 (QC Long-form 5 Des) SUDAH needs_owner (rev 3) sebelum
  perbaikan ini — tick tidak menyentuh task needs_owner. Bila task 19
  berhasil sesudah perbaikan, QC tetap butuh tindakan owner (revise /
  reset manual) sebelum rantai lanjut; perbaikan ini tidak me-resetnya.
- File VO `vo-2026-12-04.mp3` yang sudah terpasang (309 dtk) TIDAK
  diubah; judul Short 4 Des yang sudah terposting TIDAK diubah.
