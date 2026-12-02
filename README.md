# HAFIZTECH

Sistem otomatisasi seperti AI agent: punya memory, aturan (bible), leader per
project, dan wrapper yang menyuntikkan aturan bible + memory project ke setiap
generate — supaya hasilnya sesuai keinginan walau beda model/provider, dan
model tidak menebak hal yang sudah ditentukan.

Build 3 — ditulis dari nol (bukan modifikasi ASY Company, bukan salinan build
sebelumnya), mengikuti `BLUEPRINT-KESEPAKATAN-2026-12-02.md`.

- **Bahasa:** deskripsi Indonesia; menu/tombol/sistem Inggris. Menu tanpa nomor.
- **Login:** kode email (6 digit) + Google OAuth. Tanpa password. Invite-only,
  multiuser dengan isolasi penuh per akun.
- **Stack:** Python 3.11, FastAPI + SQLite, vanilla JS SPA, Docker.

## Menjalankan lokal

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Buka http://127.0.0.1:8000 — halaman login, lalu `/health` untuk status.

Dengan Docker:

```bash
docker build -t hafiztech .
docker run -p 8000:8000 -e HAFIZTECH_DB=/app/data/hafiztech.db -v hafiztech-data:/app/data hafiztech
```

## Variabel environment

| Variabel | Keterangan |
|---|---|
| `HAFIZTECH_DB` | Path file SQLite (default `hafiztech.db` di root repo) |
| `HAFIZTECH_HOST` / `HAFIZTECH_PORT` | Host/port server |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`, `SMTP_FROM`, `SMTP_USE_TLS` | Pengirim kode login email (Gmail app password). Tanpa ini, login kode menampilkan status "SMTP belum dikonfigurasi". |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | OAuth Google. Tanpa ini, tombol Google disembunyikan/dinonaktifkan. |
| `APP_URL` | URL publik aplikasi (untuk redirect OAuth) |
| `OWNER_EMAIL` | Email yang selalu dianggap owner |
| `REGISTRATION_CONTACT` | Kontak registrasi untuk email tak terdaftar (default: `ashabulymn@gmail.com atau wa.me/6289655455661`) |
| `ALLOW_DEV_CODE` | `true` = response request-code ikut mengembalikan kode (hanya untuk testing lokal — jangan aktif di deployment publik) |
| `TEMP_DIRECT_LOGIN` | **SEMENTARA** — `1` = owner (OWNER_EMAIL) bisa login langsung tanpa kode email (tombol "Masuk langsung" di halaman login). Nonaktifkan (hapus variabel) begitu SMTP sudah jalan. |

## Tes

```bash
.venv/bin/python -m pytest tests/ -q
```

## Struktur

```
app/
  main.py            FastAPI app, /health, static SPA
  config.py          Semua konfigurasi dari environment
  db.py              Skema SQLite + template bawaan (14) + daftar platform/provider
  auth.py            Email-code login, session, invite-only, log login/aktivitas
  services.py        Wrapper (bible+memory injection), QC auto-fix, leader, router, waktu
  routers/
    auth.py          Login, logout, OAuth Google, auto-accept
    owner.py         Overview, Action Center, onboarding, global toggle,
                     leader limits, manajemen user + kirim pesan, log
    resources.py     Connection, Provider + Router, Bible, Template, Skill & Tool
    projects.py      Project, leader, agents, tasks, scheduler, log, Other
                     (backup/export/snapshot/rollback/archive), galeri,
                     statistik, kalender, A/B test, hari libur
    prompts.py       Chatroom, approval, root, Menu Pesan, search global,
                     browser internal (SSRF-guarded)
  static/            SPA (index.html, style.css, app.js)
tests/               Pytest suite (auth, owner, connection/provider, bible,
                     project, prompt, isolasi multi-tenant)
API_CONTRACT.md      Daftar lengkap endpoint
BUILD-REPORT.md      Laporan build per fase + checklist verifikasi live
```

## Catatan

- **Tanpa kredensial aplikasi tetap jalan**: `/health` + UI login tampil;
  email-code memberi status jelas bila SMTP belum dikonfigurasi, tombol OAuth
  nonaktif bila Google belum dikonfigurasi.
- **Tidak ada budgeting/payout/biaya** di sistem (sesuai keputusan).
- **Tidak ada penolakan sistem** saat install skill/tool: risiko disampaikan,
  eksekusi mengikuti perintah user.
- Kunci API (provider/koneksi) disimpan di SQLite dan **tidak pernah**
  dikembalikan utuh lewat API (hanya bentuk mask).
