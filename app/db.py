"""HAFIZTECH SQLite layer — one schema, tenant-scoped everywhere.

Every tenant-owned row carries account_id. All queries in the routers
filter by the current account; nothing is ever listed cross-account.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from .config import settings

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    is_owner INTEGER NOT NULL DEFAULT 0,
    auto_accept INTEGER NOT NULL DEFAULT 0,
    forward_whatsapp INTEGER NOT NULL DEFAULT 0,
    forward_email INTEGER NOT NULL DEFAULT 0,
    notify_whatsapp_number TEXT NOT NULL DEFAULT '',
    gowa_base_url TEXT NOT NULL DEFAULT '',
    gowa_device_id TEXT NOT NULL DEFAULT '',
    gowa_username TEXT NOT NULL DEFAULT '',
    gowa_password TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS notification_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    channel TEXT NOT NULL,
    body_hash TEXT NOT NULL,
    sent_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notification_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    project_id INTEGER,
    body TEXT NOT NULL,
    link_url TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS invites (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    invited_by INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    used_at TEXT
);

CREATE TABLE IF NOT EXISTS login_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL,
    code TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT UNIQUE NOT NULL,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS login_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    at TEXT NOT NULL,
    method TEXT NOT NULL,
    ip TEXT,
    user_agent TEXT
);

CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    at TEXT NOT NULL,
    action TEXT NOT NULL,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS owner_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_account_id INTEGER NOT NULL REFERENCES accounts(id),
    to_account_id INTEGER NOT NULL REFERENCES accounts(id),
    body TEXT NOT NULL,
    link_url TEXT,
    button_label TEXT,
    created_at TEXT NOT NULL,
    acked_at TEXT
);

CREATE TABLE IF NOT EXISTS action_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    title TEXT NOT NULL,
    why TEXT,
    project_id INTEGER,
    risk TEXT,
    steps TEXT,
    deadline TEXT,
    verify_method TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS onboarding_state (
    account_id INTEGER NOT NULL,
    step TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    manual INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (account_id, step)
);

CREATE TABLE IF NOT EXISTS global_settings (
    account_id INTEGER PRIMARY KEY REFERENCES accounts(id),
    automation_global INTEGER NOT NULL DEFAULT 1,
    leader_limits TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS system_changes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    at TEXT NOT NULL,
    source TEXT NOT NULL,
    change TEXT NOT NULL,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS connections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    platform TEXT NOT NULL,
    account_name TEXT NOT NULL,
    api_key TEXT,
    auth_method TEXT NOT NULL DEFAULT 'api',
    status TEXT NOT NULL DEFAULT 'connected',
    expires_at TEXT,
    created_at TEXT NOT NULL,
    access_token TEXT,
    refresh_token TEXT,
    external_id TEXT,
    external_name TEXT,
    scopes TEXT,
    cookie TEXT
);

CREATE TABLE IF NOT EXISTS oauth_states (
    state TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    platform TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS providers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    type TEXT NOT NULL,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key TEXT,
    auth_type TEXT NOT NULL DEFAULT 'api_key',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS provider_models (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id INTEGER NOT NULL REFERENCES providers(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    modality TEXT NOT NULL DEFAULT 'chat',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_test_at TEXT,
    last_test_ok INTEGER
);

CREATE TABLE IF NOT EXISTS router_settings (
    account_id INTEGER PRIMARY KEY REFERENCES accounts(id),
    auto INTEGER NOT NULL DEFAULT 1,
    chat_model_id INTEGER,
    image_model_id INTEGER,
    video_model_id INTEGER,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bibles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'character',
    description TEXT,
    version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bible_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bible_id INTEGER NOT NULL REFERENCES bibles(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    source TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    conflict_with INTEGER,
    must_contain TEXT,
    must_not_contain TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bible_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bible_id INTEGER NOT NULL REFERENCES bibles(id) ON DELETE CASCADE,
    version INTEGER NOT NULL,
    snapshot TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS bible_assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bible_id INTEGER NOT NULL REFERENCES bibles(id) ON DELETE CASCADE,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    UNIQUE (bible_id, project_id)
);

CREATE TABLE IF NOT EXISTS bible_timeline (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bible_id INTEGER NOT NULL REFERENCES bibles(id) ON DELETE CASCADE,
    at TEXT NOT NULL,
    event TEXT NOT NULL,
    detail TEXT,
    source TEXT
);

CREATE TABLE IF NOT EXISTS project_memory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'fact',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL DEFAULT 0,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT,
    structure TEXT NOT NULL DEFAULT '{}',
    source TEXT NOT NULL DEFAULT 'builtin',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    name TEXT NOT NULL,
    description TEXT,
    template_id INTEGER,
    niche TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    automation_enabled INTEGER NOT NULL DEFAULT 0,
    timezone TEXT NOT NULL DEFAULT 'Asia/Jakarta',
    created_at TEXT NOT NULL,
    archived_at TEXT
);

CREATE TABLE IF NOT EXISTS agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'agent',
    jobdesk TEXT,
    status TEXT NOT NULL DEFAULT 'idle',
    last_worked_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    kind TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    revision INTEGER NOT NULL DEFAULT 0,
    result_url TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS schedules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    time TEXT NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'Asia/Jakarta',
    task TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    dry_run_done INTEGER NOT NULL DEFAULT 0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    last_run_at TEXT,
    last_status TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    at TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    at TEXT NOT NULL,
    label TEXT,
    snapshot TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS project_backups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    at TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'manual',
    data TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS gallery_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'image',
    drive_file_id TEXT,
    drive_url TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS content_stats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    views INTEGER NOT NULL DEFAULT 0,
    likes INTEGER NOT NULL DEFAULT 0,
    followers INTEGER NOT NULL DEFAULT 0,
    posts INTEGER NOT NULL DEFAULT 0
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_stats_project_date ON content_stats(project_id, date);

CREATE TABLE IF NOT EXISTS content_calendar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    title TEXT NOT NULL,
    kind TEXT,
    status TEXT NOT NULL DEFAULT 'planned'
);

CREATE TABLE IF NOT EXISTS ab_tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    variant_a TEXT NOT NULL,
    variant_b TEXT NOT NULL,
    metric_a INTEGER NOT NULL DEFAULT 0,
    metric_b INTEGER NOT NULL DEFAULT 0,
    winner TEXT,
    status TEXT NOT NULL DEFAULT 'running',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS holidays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calendar_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    note TEXT,
    source TEXT NOT NULL DEFAULT 'owner',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chatrooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'general',
    project_id INTEGER,
    pinned INTEGER NOT NULL DEFAULT 0,
    archived INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chatroom_id INTEGER NOT NULL REFERENCES chatrooms(id) ON DELETE CASCADE,
    account_id INTEGER,
    role TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    attachments TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    chatroom_id INTEGER,
    action TEXT NOT NULL,
    payload TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS media_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chatroom_id INTEGER NOT NULL REFERENCES chatrooms(id) ON DELETE CASCADE,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    kind TEXT NOT NULL DEFAULT 'video',
    prompt TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    provider_id INTEGER,
    model TEXT,
    provider_job_id TEXT,
    result_message_id INTEGER,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    name TEXT NOT NULL,
    description TEXT,
    steps TEXT NOT NULL DEFAULT '[]',
    source_url TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other',
    status TEXT NOT NULL DEFAULT 'available',
    detail TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS skill_installs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    name TEXT NOT NULL,
    source_url TEXT,
    risk_note TEXT,
    status TEXT NOT NULL DEFAULT 'installed',
    installed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS inbox_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    project_id INTEGER,
    level TEXT NOT NULL DEFAULT 'info',
    body TEXT NOT NULL,
    link_url TEXT,
    created_at TEXT NOT NULL,
    read_at TEXT
);

CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    action TEXT NOT NULL,
    detail TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS leader_ticks (
    project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    last_tick_at TEXT,
    running INTEGER NOT NULL DEFAULT 0,
    started_at TEXT
);

CREATE TABLE IF NOT EXISTS project_connections (
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    connection_id INTEGER NOT NULL REFERENCES connections(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    PRIMARY KEY (project_id, connection_id)
);
"""

# Built-in project templates (blueprint §6). A template is a ready-made
# project structure: default agents, tasks and schedules.
BUILTIN_TEMPLATES = [
    ("Youtube — Global Kids", "youtube",
     "Saluran anak global berbahasa Inggris (contoh: Domang's World).",
     {"agents": ["Script Writer", "Video Creator", "QC Agent", "Publisher"],
      "tasks": ["Write episode script", "Generate video", "QC review", "Publish + schedule"],
      "schedules": [{"name": "Long-form upload", "time": "19:00", "task": "Publish long-form video"},
                    {"name": "Daily Short", "time": "18:00", "task": "Publish Short"}],
      "niche": "global kids"}),
    ("Youtube — Quran", "youtube",
     "Pipeline murottal global untuk semua surah: Arab Uthmani + terjemahan Kemenag + transliterasi, tilawah Mishary Alafasy, karaoke Whisper kata-per-kata, cover + asbabun nuzul/keutamaan singkat dari tafsir (jangan dikarang).",
     {"agents": ["Quran Researcher", "Karaoke Editor", "Cover Designer", "Publisher"],
      "tasks": ["Pick surah + verify text", "Build karaoke video", "Design cover", "Publish"],
      "schedules": [{"name": "Weekly murottal", "time": "19:00", "task": "Publish murottal video"}],
      "niche": "quran"}),
    ("Youtube — General", "youtube",
     "Saluran YouTube umum: riset topik, skrip, video, publikasi.",
     {"agents": ["Researcher", "Script Writer", "Video Creator", "Publisher"],
      "tasks": ["Research topic", "Write script", "Generate video", "Publish"],
      "schedules": [{"name": "Weekly upload", "time": "19:00", "task": "Publish video"}],
      "niche": "general"}),
    ("Affiliate — TikTok", "affiliate",
     "Konten afiliasi TikTok: riset produk, video demo, posting + link afiliasi.",
     {"agents": ["Product Researcher", "Video Creator", "Publisher"],
      "tasks": ["Find product", "Create demo video", "Post with affiliate link"],
      "schedules": [{"name": "Morning post", "time": "08:00", "task": "Post affiliate video"},
                    {"name": "Evening post", "time": "19:00", "task": "Post affiliate video"}],
      "niche": "tiktok affiliate"}),
    ("Affiliate — Shopee", "affiliate",
     "Konten afiliasi Shopee: riset produk, video, posting + link afiliasi.",
     {"agents": ["Product Researcher", "Video Creator", "Publisher"],
      "tasks": ["Find product", "Create video", "Post with affiliate link"],
      "schedules": [{"name": "Daily post", "time": "11:00", "task": "Post affiliate video"}],
      "niche": "shopee affiliate"}),
    ("Affiliate — Amazon", "affiliate",
     "Konten afiliasi Amazon untuk audiens global.",
     {"agents": ["Product Researcher", "Video Creator", "Publisher"],
      "tasks": ["Find product", "Create video", "Post with affiliate link"],
      "schedules": [{"name": "Daily post", "time": "20:00", "task": "Post affiliate video"}],
      "niche": "amazon affiliate"}),
    ("Sosmed Growth", "growth",
     "Pertumbuhan akun sosmed: konten harian, interaksi, analitik.",
     {"agents": ["Content Creator", "Engagement Agent", "Analyst"],
      "tasks": ["Create daily post", "Engage comments", "Weekly analytics"],
      "schedules": [{"name": "Daily post", "time": "09:00", "task": "Publish post"}],
      "niche": "sosmed growth"}),
    ("Content Factory", "factory",
     "Pabrik konten: produksi massal terstruktur per tema.",
     {"agents": ["Planner", "Creator", "QC Agent", "Publisher"],
      "tasks": ["Plan batch", "Produce content", "QC review", "Publish batch"],
      "schedules": [{"name": "Batch publish", "time": "10:00", "task": "Publish batch"}],
      "niche": "content factory"}),
    ("Trend Opportunity", "trend",
     "Menangkap tren: pantau tren, buat konten cepat, publikasi.",
     {"agents": ["Trend Watcher", "Creator", "Publisher"],
      "tasks": ["Scan trends", "Create trend content", "Publish fast"],
      "schedules": [{"name": "Trend scan", "time": "07:00", "task": "Scan trends"}],
      "niche": "trend"}),
    ("Digital Factory", "factory",
     "Pabrik produk digital: ide, produksi, listing, promosi.",
     {"agents": ["Product Designer", "Creator", "Marketer"],
      "tasks": ["Design product", "Produce assets", "List + promote"],
      "schedules": [{"name": "Weekly launch", "time": "10:00", "task": "Launch product"}],
      "niche": "digital factory"}),
    ("Lead Engine", "leads",
     "Mesin lead: konten umpan, tangkap lead, follow-up.",
     {"agents": ["Content Creator", "Lead Capturer", "Follow-up Agent"],
      "tasks": ["Create lead magnet", "Capture leads", "Follow up"],
      "schedules": [{"name": "Daily follow-up", "time": "09:00", "task": "Follow up leads"}],
      "niche": "lead engine"}),
    ("Ecommerce Intelligence", "ecommerce",
     "Intelijen ecommerce: pantau harga, stok, kompetitor, laporan.",
     {"agents": ["Price Watcher", "Competitor Analyst", "Reporter"],
      "tasks": ["Monitor prices", "Analyse competitors", "Weekly report"],
      "schedules": [{"name": "Daily scan", "time": "08:00", "task": "Scan prices"}],
      "niche": "ecommerce"}),
    ("Faceless Content Factory", "factory",
     "Pabrik konten tanpa wajah: naskah, voice-over, video, publikasi.",
     {"agents": ["Script Writer", "Voice Agent", "Video Creator", "Publisher"],
      "tasks": ["Write script", "Generate voice-over", "Generate video", "Publish"],
      "schedules": [{"name": "Daily faceless video", "time": "18:00", "task": "Publish faceless video"}],
      "niche": "faceless"}),
    ("Newsletter Engine", "newsletter",
     "Mesin newsletter: kurasi, tulis, kirim, ukur.",
     {"agents": ["Curator", "Writer", "Sender", "Analyst"],
      "tasks": ["Curate topics", "Write newsletter", "Send", "Measure opens"],
      "schedules": [{"name": "Weekly newsletter", "time": "08:00", "task": "Send newsletter"}],
      "niche": "newsletter"}),
]

# Platforms from the spec (blueprint §5). Added/removed later is easy.
PLATFORMS = [
    ("fb", "Facebook"), ("ig", "Instagram"), ("x", "X"),
    ("pinterest", "Pinterest"), ("thread", "Threads"),
    ("youtube", "YouTube"), ("shopee", "Shopee"), ("tiktok", "TikTok"),
    ("github", "GitHub"), ("email", "Email"), ("gdrive", "Google Drive"),
    ("calendar", "Calendar"),
]

# Provider types shown in the Provider menu (blueprint §9). muse2api is
# added as an OpenAI-compatible endpoint, not its own provider type.
PROVIDER_TYPES = {
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1",
               "models": [("gpt-4o", "chat"), ("gpt-4o-mini", "chat"),
                          ("dall-e-3", "image"), ("sora", "video")]},
    "gemini": {"label": "Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta",
               "models": [("gemini-2.0-flash", "chat"), ("gemini-2.0-flash", "image"),
                          ("veo-2", "video")]},
    "claude": {"label": "Claude", "base_url": "https://api.anthropic.com/v1",
               "models": [("claude-sonnet-4", "chat"), ("claude-opus-4", "chat")]},
    "deepseek": {"label": "DeepSeek", "base_url": "https://api.deepseek.com/v1",
                 "models": [("deepseek-chat", "chat"), ("deepseek-reasoner", "chat")]},
}

# Leader may never do these alone (blueprint §15.6) — always owner approval.
LEADER_FORBIDDEN = [
    "delete_project", "revoke_connection", "change_provider_key",
    "message_other_user",
]

AGENT_CATALOG = {
    "Script Writer": "Menulis naskah konten sesuai bible dan niche project.",
    "Video Creator": "Membuat video dari naskah memakai tool yang tersedia.",
    "QC Agent": "Memeriksa hasil generate terhadap aturan bible; memperbaiki otomatis dengan prompt lebih tegas bila melanggar (maks 3x revisi).",
    "Publisher": "Mengunggah konten ke platform yang terhubung sesuai jadwal.",
    "Researcher": "Mencari topik, tren, dan referensi untuk konten.",
    "Product Researcher": "Mencari produk afiliasi yang layak dipromosikan.",
    "Trend Watcher": "Memantau tren yang sedang naik di platform.",
    "Engagement Agent": "Menanggapi komentar dan interaksi audiens.",
    "Analyst": "Menganalisis statistik konten dan melaporkan performa.",
    "Planner": "Merencanakan batch produksi konten.",
    "Quran Researcher": "Memverifikasi teks Arab Uthmani, terjemahan Kemenag, dan tafsir dari sumber sahih.",
    "Karaoke Editor": "Menyusun karaoke kata-per-kata mengikuti tilawah.",
    "Cover Designer": "Mendesain cover sesuai isi ayat/surah.",
    "Voice Agent": "Menghasilkan voice-over dari naskah.",
    "Curator": "Mengkurasi topik untuk newsletter.",
    "Writer": "Menulis naskah/newsletter.",
    "Sender": "Mengirim newsletter ke daftar pelanggan.",
    "Lead Capturer": "Menangkap dan mencatat lead yang masuk.",
    "Follow-up Agent": "Menindaklanjuti lead sesuai jadwal.",
    "Price Watcher": "Memantau harga dan stok produk.",
    "Competitor Analyst": "Menganalisis kompetitor dan pasar.",
    "Reporter": "Menyusun laporan berkala.",
    "Product Designer": "Merancang produk digital.",
    "Marketer": "Mempromosikan produk ke audiens.",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def connect(db_path: str = None):
    path = db_path or settings.db_path
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: str = None):
    """Create schema + seed built-in templates (idempotent)."""
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)
        # Migrasi ringan: kolom OAuth ditambahkan 2 Des 2026 — DB lama yang
        # dibuat sebelum itu belum punya kolom ini.
        cols = {r[1] for r in conn.execute("PRAGMA table_info(connections)").fetchall()}
        for col in ("access_token", "refresh_token", "external_id", "external_name", "scopes", "cookie"):
            if col not in cols:
                conn.execute(f"ALTER TABLE connections ADD COLUMN {col} TEXT")
        # 2 Des 2026: status 'connected' palsu dihapus — koneksi API yang
        # belum pernah diverifikasi menjadi 'unverified' tanpa tanggal palsu.
        conn.execute("UPDATE connections SET status = 'unverified', expires_at = NULL "
                     "WHERE auth_method = 'api' AND status = 'connected'")
        # 3 Des 2026 (build leader-tick): aturan leader per akun + per
        # project, penugasan task ke agen, dan hari jadwal.
        cols = {r[1] for r in conn.execute("PRAGMA table_info(global_settings)").fetchall()}
        if "leader_rules" not in cols:
            conn.execute("ALTER TABLE global_settings ADD COLUMN leader_rules TEXT")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(projects)").fetchall()}
        if "leader_rules" not in cols:
            conn.execute("ALTER TABLE projects ADD COLUMN leader_rules TEXT")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)").fetchall()}
        if "agent_id" not in cols:
            conn.execute("ALTER TABLE tasks ADD COLUMN agent_id INTEGER REFERENCES agents(id)")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(schedules)").fetchall()}
        if "days" not in cols:
            conn.execute("ALTER TABLE schedules ADD COLUMN days TEXT")
        # 3 Des 2026 (tambahan 4): stored action item butuh verify_ref —
        # complete memakai ref itu (bukan project_id/id item yang salah).
        cols = {r[1] for r in conn.execute("PRAGMA table_info(action_items)").fetchall()}
        if "verify_ref" not in cols:
            conn.execute("ALTER TABLE action_items ADD COLUMN verify_ref TEXT")
        # 3 Des 2026 (tambahan 5): penanda dibaca untuk pesan leader di
        # chatroom — NULL = belum dibaca (badge Prompts).
        cols = {r[1] for r in conn.execute("PRAGMA table_info(chat_messages)").fetchall()}
        if "read_at" not in cols:
            conn.execute("ALTER TABLE chat_messages ADD COLUMN read_at TEXT")
        # 3 Des 2026 (tambahan 9): penanda dibaca untuk owner message —
        # NULL = belum dibaca (background kuning di Owner Messages). Terpisah
        # dari acked_at: read TIDAK meng-ack, ack TIDAK menandai read.
        cols = {r[1] for r in conn.execute("PRAGMA table_info(owner_messages)").fetchall()}
        if "read_at" not in cols:
            conn.execute("ALTER TABLE owner_messages ADD COLUMN read_at TEXT")
        # 3 Des 2026 (tambahan 6): attachment di pesan chatroom — JSON
        # array [{stored_name, original_name, mime, size, kind}].
        cols = {r[1] for r in conn.execute("PRAGMA table_info(chat_messages)").fetchall()}
        if "attachments" not in cols:
            conn.execute("ALTER TABLE chat_messages ADD COLUMN attachments TEXT NOT NULL DEFAULT '[]'")
        # 4 Des 2026 (jalur Shorts otomatis): media job bisa ditautkan ke
        # project + task leader yang membuatnya (video task), supaya tick
        # berikutnya bisa mengambil file video yang sudah jadi tanpa
        # menebak dari pesan chatroom. Job chatroom lama (task_id NULL)
        # tidak berubah.
        cols = {r[1] for r in conn.execute("PRAGMA table_info(media_jobs)").fetchall()}
        if "project_id" not in cols:
            conn.execute("ALTER TABLE media_jobs ADD COLUMN project_id INTEGER")
        if "task_id" not in cols:
            conn.execute("ALTER TABLE media_jobs ADD COLUMN task_id INTEGER")
        # 5 Des 2026 — long-form: arah video per job. Shorts pakai
        # "9:16", scene long-form pakai "16:9". NULL = jalur lama
        # (heuristik project job -> 9:16, ad-hoc -> 16:9).
        if "aspect_ratio" not in cols:
            conn.execute("ALTER TABLE media_jobs ADD COLUMN aspect_ratio TEXT")
        # 6 Des 2026 (notifikasi owner): kolom GoWA + nomor WhatsApp di
        # accounts — toggle forward_whatsapp/forward_email sudah ada sejak
        # awal tapi belum pernah dipakai. DB baru mendapatkannya dari
        # CREATE TABLE di atas; DB lama ditambah di sini.
        cols = {r[1] for r in conn.execute("PRAGMA table_info(accounts)").fetchall()}
        for col in ("notify_whatsapp_number", "gowa_base_url", "gowa_device_id",
                    "gowa_username", "gowa_password"):
            if col not in cols:
                conn.execute(f"ALTER TABLE accounts ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
        # 6 Des 2026 (perbaikan loop chat): bersihkan data loop yang
        # sudah telanjur tersimpan di project Domang's World. Idempotent
        # — barisnya hilang sesudah boot pertama, jadi aman di-boot
        # berikutnya. (a) 21 'fact' sampah di project 1 (sapaan,
        # "Lanjutkan", keluhan, teks lampiran, perintah sekali jalan).
        # Aturan sungguhan id 15/16/17 DIPERTAHANKAN. (b) Balasan baku
        # loop + kalimat error provider di chatroom 1. Pesan job video
        # ("Video selesai/gagal") dan pesan user TIDAK disentuh.
        # Koreksi 22:30 WIB: enumerasi awal hanya melihat 24 fact
        # terbaru — ternyata ada 6 fact lama (id 1–6: sapaan + perintah
        # browser) yang juga sampah; ikut dihapus di sini.
        conn.execute(
            "DELETE FROM project_memory WHERE kind = 'fact' AND project_id = 1 AND id IN "
            "(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 18, 19, 20, 21, 24, 26, 32, 33, 35, 36, 44, 95, 106, 107)")
        conn.execute(
            "DELETE FROM chat_messages WHERE chatroom_id = 1 AND "
            "(body LIKE 'Dicatat ke memory project. Leader akan memakai ini%' "
            "OR body = 'Sorry, I ran into a problem while responding. Please try again.')")
        # 6 Des 2026 (pangkas spam Pesan): hapus sampah inbox yang sudah
        # telanjur menumpuk — ringkasan tick (satu pesan tiap 5 menit,
        # isinya sudah ada di Log project) dan peringatan 'akan habis'
        # yang berulang tiap tick. Peringatan koneksi dibuat ulang
        # (dedup 24 jam) oleh leader_check berikutnya bila masih
        # berlaku, jadi tidak ada info yang hilang.
        conn.execute(
            "DELETE FROM inbox_messages WHERE body LIKE '%Tick %: % diperiksa,%'")
        conn.execute(
            "DELETE FROM inbox_messages WHERE body LIKE '%akan habis %'")
        for name, category, desc, structure in BUILTIN_TEMPLATES:
            row = conn.execute(
                "SELECT id FROM templates WHERE name = ? AND source = 'builtin'", (name,)
            ).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO templates (account_id, name, category, description, structure, source, created_at) "
                    "VALUES (0, ?, ?, ?, ?, 'builtin', ?)",
                    (name, category, desc, json.dumps(structure), now_iso()),
                )


def row_to_dict(row):
    if row is None:
        return None
    return dict(row)
