"""Penyimpanan attachment chatroom (3 Des 2026, tambahan 6).

File adalah DATA — tidak pernah dieksekusi; leader tidak boleh auto-run /
install dari attachment (aturan risiko install tetap berlaku). Nama file
sisi server = UUID + ekstensi aman; path dari user TIDAK PERNAH dipercaya
(proteksi path traversal). Lokasi: env CHAT_UPLOADS_DIR, atau
<parent-direktori-DB>/chat_uploads (di Docker volume /app/data sudah
persisten). Direktori dibuat saat pertama kali menyimpan.
"""
import os
import uuid

from .config import settings

MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
MAX_ATTACHMENTS_PER_MESSAGE = 5

# ekstensi -> (kind, mime)
ALLOWED_EXTENSIONS = {
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".png": ("image", "image/png"),
    ".gif": ("image", "image/gif"),
    ".webp": ("image", "image/webp"),
    ".mp4": ("video", "video/mp4"),
    ".webm": ("video", "video/webm"),
    ".mov": ("video", "video/quicktime"),
    ".mp3": ("audio", "audio/mpeg"),
    ".wav": ("audio", "audio/wav"),
    ".ogg": ("audio", "audio/ogg"),
    ".pdf": ("file", "application/pdf"),
    ".txt": ("file", "text/plain"),
    ".md": ("file", "text/markdown"),
}

# Ditolak eksplisit dengan pesan yang jelas (allowlist di atas sudah
# menolaknya, tapi pesan untuk executable harus tegas).
EXECUTABLE_EXTENSIONS = {
    ".exe", ".sh", ".bat", ".cmd", ".js", ".py", ".dll", ".so",
    ".bin", ".apk", ".msi", ".ps1", ".vbs", ".jar", ".com", ".scr",
}


def chat_uploads_dir() -> str:
    """Lokasi penyimpanan — dihitung tiap panggilan supaya tes bisa
    mengarahkan lewat env CHAT_UPLOADS_DIR."""
    env = os.environ.get("CHAT_UPLOADS_DIR", "").strip()
    if env:
        return env
    db_path = os.path.abspath(settings.db_path)
    return os.path.join(os.path.dirname(db_path), "chat_uploads")


def validate_filename(filename: str) -> tuple[str, str]:
    """Kembalikan (kind, mime) untuk nama file, atau raise ValueError
    dengan pesan jujur bila ekstensi tidak diizinkan."""
    name = (filename or "").strip()
    _, ext = os.path.splitext(name.lower())
    if ext in EXECUTABLE_EXTENSIONS:
        raise ValueError(
            f"File executable ({ext}) tidak diizinkan — attachment hanya untuk "
            f"gambar, video, audio, dan dokumen.")
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Jenis file ({ext or 'tanpa ekstensi'}) tidak diizinkan — yang bisa "
            f"dilampirkan: gambar (jpg/png/gif/webp), video (mp4/webm/mov), "
            f"audio (mp3/wav/ogg), dokumen (pdf/txt/md).")
    return ALLOWED_EXTENSIONS[ext]


def store_bytes(data: bytes, original_name: str) -> dict:
    """Simpan byte ke disk; kembalikan record attachment."""
    kind, mime = validate_filename(original_name)
    if len(data) > MAX_ATTACHMENT_BYTES:
        raise ValueError(
            f"File '{original_name}' terlalu besar ({len(data) // (1024 * 1024)} MB) "
            f"— maks 20 MB per file.")
    _, ext = os.path.splitext(original_name.lower())
    stored_name = uuid.uuid4().hex + ext
    directory = chat_uploads_dir()
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, stored_name)
    with open(path, "wb") as f:
        f.write(data)
    return {"stored_name": stored_name, "original_name": original_name,
            "mime": mime, "size": len(data), "kind": kind}


def attachment_path(stored_name: str) -> str | None:
    """Path aman untuk stored_name — None bila namanya tidak aman
    (path traversal) atau file tidak ada."""
    base = os.path.basename(stored_name or "")
    if not base or base != stored_name or ".." in base:
        return None
    path = os.path.join(chat_uploads_dir(), base)
    return path if os.path.isfile(path) else None
