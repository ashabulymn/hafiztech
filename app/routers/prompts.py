"""Prompts: Muse-like chatrooms, approval flow, owner-only 'root' chatroom,
Menu Pesan (inbox), global search, internal browser panel (SSRF-guarded)."""
import ipaddress
import json
import re
import socket
import urllib.parse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

from ..auth import CurrentAccount
from ..db import connect, now_iso, row_to_dict
from ..media_store import (
    MAX_ATTACHMENTS_PER_MESSAGE,
    attachment_path,
    store_bytes,
)
from ..services import (
    active_rules,
    assigned_bibles,
    create_video_job,
    leader_knowledge_snapshot,
    memory_for_prompt,
    merged_leader_rules,
    router_pick,
)

router = APIRouter(prefix="/api", tags=["prompts"])

AUTO_ACCEPT_KEYWORD = "semua accept dan otomatis"
RISKY_WORDS = ["hapus", "delete", "matikan", "revoke", "cabut", "ubah kunci", "hapus project"]


def _chatroom_view(row: dict) -> dict:
    row = dict(row)
    row["pinned"] = bool(row["pinned"])
    row["archived"] = bool(row["archived"])
    return row


def _get_chatroom(conn, chatroom_id: int, account_id: int) -> dict:
    room = row_to_dict(conn.execute(
        "SELECT * FROM chatrooms WHERE id = ? AND account_id = ?",
        (chatroom_id, account_id)).fetchone())
    if not room:
        raise HTTPException(status_code=404, detail="Chatroom tidak ditemukan")
    return room


# ---------------------------------------------------------------- chatrooms
@router.get("/chatrooms")
def list_chatrooms(account: dict = CurrentAccount, include_archived: bool = False):
    with connect() as conn:
        q = "SELECT * FROM chatrooms WHERE account_id = ?"
        if not include_archived:
            q += " AND archived = 0"
        q += " ORDER BY pinned DESC, id DESC"
        rows = [dict(r) for r in conn.execute(q, (account["id"],)).fetchall()]
        # unread_leader: pesan leader (role 'assistant') yang belum dibaca
        # di room itu. Room yang di-archive TIDAK dihitung — total hanya
        # dari room yang tidak di-archive.
        unread_total = 0
        for r in rows:
            n = 0
            if not r["archived"]:
                n = conn.execute(
                    "SELECT COUNT(*) FROM chat_messages WHERE chatroom_id = ? "
                    "AND role = 'assistant' AND read_at IS NULL",
                    (r["id"],)).fetchone()[0]
                unread_total += n
            r["unread_leader"] = n
    return {"chatrooms": [_chatroom_view(r) for r in rows],
            "unread_total": unread_total}


class ChatroomIn(BaseModel):
    name: str
    kind: str = "general"
    project_id: int | None = None


@router.post("/chatrooms")
def create_chatroom(body: ChatroomIn, account: dict = CurrentAccount):
    if body.kind == "root" and not account.get("is_owner"):
        raise HTTPException(status_code=403, detail="Chatroom 'root' hanya untuk owner.")
    if body.kind not in ("general", "project", "root"):
        raise HTTPException(status_code=400, detail="kind tidak valid")
    with connect() as conn:
        if body.kind == "root":
            existing = conn.execute(
                "SELECT id FROM chatrooms WHERE account_id = ? AND kind = 'root'",
                (account["id"],)).fetchone()
            if existing:
                raise HTTPException(status_code=400, detail="Chatroom 'root' sudah ada.")
        cur = conn.execute(
            "INSERT INTO chatrooms (account_id, name, kind, project_id, created_at) VALUES (?, ?, ?, ?, ?)",
            (account["id"], body.name, body.kind, body.project_id, now_iso()))
    return {"id": cur.lastrowid, "name": body.name, "kind": body.kind}


@router.get("/chatrooms/{chatroom_id}")
def get_chatroom(chatroom_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        room = _get_chatroom(conn, chatroom_id, account["id"])
        messages = [dict(r) for r in conn.execute(
            "SELECT * FROM chat_messages WHERE chatroom_id = ? ORDER BY id",
            (chatroom_id,)).fetchall()]
        jobs = [dict(r) for r in conn.execute(
            "SELECT * FROM media_jobs WHERE chatroom_id = ? "
            "AND status IN ('pending', 'running') ORDER BY id",
            (chatroom_id,)).fetchall()]
    room = _chatroom_view(room)
    for m in messages:
        try:
            m["attachments"] = json.loads(m.get("attachments") or "[]")
        except Exception:
            m["attachments"] = []
    room["messages"] = messages
    room["media_jobs"] = jobs
    return room


@router.get("/chatrooms/{chatroom_id}/messages/{msg_id}/attachment/{stored_name}")
def download_attachment(chatroom_id: int, msg_id: int, stored_name: str,
                        account: dict = CurrentAccount):
    """Unduh attachment — hanya pemilik chatroom (akun lain -> 404).
    Media (gambar/video/audio) disajikan inline, file lain sebagai unduhan."""
    with connect() as conn:
        _get_chatroom(conn, chatroom_id, account["id"])
        msg = row_to_dict(conn.execute(
            "SELECT attachments FROM chat_messages WHERE id = ? AND chatroom_id = ?",
            (msg_id, chatroom_id)).fetchone())
    if not msg:
        raise HTTPException(status_code=404, detail="Pesan tidak ditemukan")
    try:
        atts = json.loads(msg.get("attachments") or "[]")
    except Exception:
        atts = []
    att = next((a for a in atts if a.get("stored_name") == stored_name), None)
    if not att:
        raise HTTPException(status_code=404, detail="Attachment tidak ditemukan")
    path = attachment_path(stored_name)
    if not path:
        raise HTTPException(status_code=404, detail="File attachment tidak ditemukan")
    disp = "inline" if att.get("kind") in ("image", "video", "audio") else "attachment"
    return FileResponse(path, media_type=att.get("mime") or "application/octet-stream",
                        filename=att.get("original_name") or stored_name,
                        content_disposition_type=disp)


@router.post("/chatrooms/{chatroom_id}/pin")
def pin_chatroom(chatroom_id: int, body: dict, account: dict = CurrentAccount):
    pinned = bool(body.get("pinned", True))
    with connect() as conn:
        _get_chatroom(conn, chatroom_id, account["id"])
        conn.execute("UPDATE chatrooms SET pinned = ? WHERE id = ?",
                     (1 if pinned else 0, chatroom_id))
    return {"pinned": pinned}


@router.post("/chatrooms/{chatroom_id}/archive")
def archive_chatroom(chatroom_id: int, body: dict, account: dict = CurrentAccount):
    archived = bool(body.get("archived", True))
    with connect() as conn:
        _get_chatroom(conn, chatroom_id, account["id"])
        conn.execute("UPDATE chatrooms SET archived = ? WHERE id = ?",
                     (1 if archived else 0, chatroom_id))
    return {"archived": archived}


OPENAI_COMPATIBLE_TYPES = ("openai", "deepseek")

# Aturan anti-halusinasi browser (2 Des 2026): Leader adalah jawaban teks
# model saja — ia TIDAK punya browser dan TIDAK boleh mengaku membukanya.
# Browser LOKAL (3 Des 2026) menggantikan aturan lama: HAFIZTECH kini
# punya Chromium sendiri di dalam container (Playwright), yang TERHUBUNG
# ke sistem. Aturan lama lahir karena Leader mengaku "Browser sudah saya
# buka ke YouTube" dan menulis baris palsu seperti "Open browserBrowser" /
# "Browser Working", padahal tidak ada browser apa pun yang dibuka.
# Yang berubah: klaim membuka browser HANYA boleh untuk browser LOKAL,
# dan HANYA bila owner memerintahkannya lewat chat ("browser: buka ...")
# atau panel Browser Lokal. Firefox eksternal (firefox.masyamin.biz.id)
# TIDAK terhubung ke sistem — jangan pernah mengaku membukanya.
# Browser TIDAK login / bayar / kirim pesan sendiri tanpa perintah
# eksplisit owner; jangan pernah minta password atau kode verifikasi
# dikirim ke chat.
NO_BROWSER_RULE = (
    "BROWSER LOKAL — Kamu punya browser Chromium sendiri di dalam server "
    "HAFIZTECH (panel Browser Lokal di chatroom ini). Kamu BOLEH memakai "
    "browser lokal itu HANYA bila owner memerintahkannya lewat chat "
    "(perintah 'browser: buka <url>') atau lewat panel Browser Lokal. "
    "Jangan pernah mengaku sudah membuka browser, sudah login, atau sedang "
    "membuka halaman, KECUALI itu benar-benar dilakukan browser lokal atas "
    "perintah owner. Jangan pernah menulis baris seperti 'Open browser', "
    "'Browser Working', atau 'Opening the ... page' tanpa tindakan nyata. "
    "Firefox eksternal (firefox.masyamin.biz.id) TIDAK terhubung ke sistem — "
    "jangan pernah mengaku membukanya. Kalau owner minta login, arahkan ke "
    "panel Browser Lokal (login dilakukan sendiri oleh owner di sana, profil "
    "tersimpan per akun); browser TIDAK BOLEH login, membayar, atau mengirim "
    "pesan sendiri tanpa perintah eksplisit owner. Jangan pernah minta "
    "password atau kode verifikasi dikirim ke chat.")


def _leader_system_prompt(conn, room: dict) -> str:
    """System prompt for the chatroom leader: project identity + bible
    rules + project memory. Generic rooms get a plain assistant prompt."""
    if not room.get("project_id"):
        return (
            "Kamu adalah asisten di dalam aplikasi HAFIZTECH. Jawab dengan "
            "singkat, jelas, dan jujur dalam Bahasa Indonesia. Jangan pernah "
            "mengaku sudah melakukan sesuatu yang belum kamu lakukan — kalau "
            "sebuah perintah butuh tindakan di aplikasi (mis. membuka browser, "
            "login, upload), jelaskan langkahnya atau arahkan ke menu yang tepat.\n\n"
            + NO_BROWSER_RULE
        )
    project = row_to_dict(conn.execute(
        "SELECT * FROM projects WHERE id = ?", (room["project_id"],)).fetchone())
    parts = []
    name = project["name"] if project else room["name"]
    parts.append(
        f"Kamu adalah Leader project '{name}' di aplikasi HAFIZTECH. "
        "Tugasmu: membantu owner menjalankan project ini — menjawab pertanyaan, "
        "menjelaskan rencana, dan mengarahkan langkah berikutnya. Jawab singkat, "
        "jelas, dan jujur dalam Bahasa Indonesia. Jangan pernah mengaku sudah "
        "melakukan sesuatu yang belum kamu lakukan. Kalau owner meminta tindakan "
        "di aplikasi (mis. membuka browser, login ke platform, upload), jelaskan "
        "langkahnya atau arahkan ke menu yang tepat — jangan berpura-pura sudah "
        "mengerjakannya.")
    parts.append(NO_BROWSER_RULE)
    # JANGAN mengarang nama owner: accounts tidak punya kolom nama tampilan,
    # dan aplikasi ini multiuser — jadi leader tidak boleh memanggil owner
    # dengan nama orang apa pun (pernah muncul halusinasi "Seti").
    # Aturan kejujuran laporan: hanya nyatakan fakta yang ada di
    # 'KEADAAN PROJECT SAAT INI' / data di atas. Bila datanya tidak ada,
    # katakan "tidak ada data" / "belum tercatat" — jangan menebak, jangan
    # mengarang status. Jangan mengaku koneksi terhubung bila datanya bilang
    # belum terverifikasi; jangan mengaku video sudah jadi bila hanya
    # prompt-nya yang siap.
    parts.append(
        "Jangan pernah memanggil owner dengan nama orang — kamu tidak tahu "
        "nama owner. Sapa secukupnya tanpa nama. HANYA nyatakan fakta yang "
        "ada di 'KEADAAN PROJECT SAAT INI' di bawah / data project. Bila "
        "datanya tidak ada, katakan 'tidak ada data' atau 'belum tercatat' — "
        "jangan menebak, jangan mengarang status.")
    if project and project.get("description"):
        parts.append(f"Deskripsi project: {project['description']}")
    if project and project.get("niche"):
        parts.append(f"Niche: {project['niche']}")
    # Cap CHAT saja (6 Des 2026, perbaikan loop): system prompt chat yang
    # terlalu besar (80 aturan + 20 memory) membuat model timeout dan
    # fallback berbohong. Generate TIDAK disentuh — build_prompt punya
    # jalurnya sendiri di services.py.
    rules = []
    for bible in assigned_bibles(conn, room["project_id"]):
        for rule in active_rules(conn, bible["id"]):
            rules.append(f"- [{bible['name']}] {rule['text']}")
            if len(rules) >= 20:
                break
        if len(rules) >= 20:
            break
    if rules:
        parts.append("ATURAN PROJECT (bible — harus dipatuhi saat generate):\n" + "\n".join(rules))
    lrules = merged_leader_rules(conn, room["account_id"], room["project_id"])
    if lrules:
        parts.append("ATURAN LEADER (berlaku setiap saat):\n" + "\n".join(f"- {r}" for r in lrules))
    parts.append("KEADAAN PROJECT SAAT INI (data live — jangan mengarang):\n"
                 + leader_knowledge_snapshot(conn, room["project_id"], room["account_id"]))
    # Penjaga memory (9 Des 2026): pakai memory_for_prompt — baris raksasa
    # (>200 rb karakter) tidak pernah masuk system prompt chat.
    mem_rows, _mem_skipped = memory_for_prompt(conn, room["project_id"], limit=8)
    memories = [f"- {m['content']}" for m in mem_rows]
    if memories:
        parts.append("MEMORY PROJECT (fakta/contoh dari owner):\n" + "\n".join(memories))
    return "\n\n".join(parts)


def _dedupe_reply(content: str):
    """Buang pengulangan degenerate dari balasan model (loop kalimat).

    (a) Paragraf (dipisah baris kosong) yang sudah muncul dibuang — hanya
    kemunculan pertama dipertahankan. (b) Baris (normalisasi strip+lowercase,
    panjang > 20 karakter) yang muncul lebih dari 2x: kemunculan berikutnya
    dibuang. (c) Sisa kosong, atau sisa < 20 karakter SETELAH ada pengulangan
    yang dibuang, dianggap degenerate -> None. Balasan pendek yang TIDAK
    mengandung pengulangan (mis. "Baik, saya bantu.") BUKAN loop — ia lolos
    apa adanya.
    """
    text = (content or "").strip()
    if not text:
        return None
    dropped = False
    seen_paras = set()
    kept_paras = []
    for p in text.split("\n\n"):
        key = p.strip().lower()
        if key and key in seen_paras:
            dropped = True
            continue
        seen_paras.add(key)
        kept_paras.append(p)
    counts: dict = {}
    out_lines = []
    for line in "\n\n".join(kept_paras).split("\n"):
        key = line.strip().lower()
        if len(key) > 20:
            counts[key] = counts.get(key, 0) + 1
            if counts[key] > 2:
                dropped = True
                continue
        out_lines.append(line)
    text = "\n".join(out_lines).strip()
    if not text:
        return None
    if len(text) < 20 and dropped:
        return None
    return text


# Pesan assistant yang BUKAN percakapan — notifikasi job video, balasan
# baku, dan kalimat error provider (6 Des 2026, perbaikan loop). Bila
# masuk history model, model meniru nadanya dan loop menular; karena itu
# dibuang dari payload model, BUKAN dari DB.
_HISTORY_DROP_PREFIXES = (
    "Video selesai",
    "Video gagal",
    "Dicatat ke memory project",
    "Sorry, I ran into a problem",
    "Permintaan '",
)


def _leader_model_reply(account_id: int, room: dict, text: str):
    """Ask the configured chat model to answer in the chatroom.

    Returns (reply_text, note): reply_text is None when the model could
    not answer, and note explains why (shown honestly to the user)."""
    picked = router_pick(account_id, "chat")
    model = picked.get("model")
    if not model:
        return None, "belum ada model chat yang terdaftar di Provider"
    if model.get("provider_type") not in OPENAI_COMPATIBLE_TYPES:
        return None, (f"provider '{model.get('provider_name')}' bertipe "
                      f"{model.get('provider_type')} — belum didukung untuk chat")
    with connect() as conn:
        prov = row_to_dict(conn.execute(
            "SELECT api_key, base_url FROM providers WHERE id = ? AND account_id = ?",
            (model["provider_id"], account_id)).fetchone())
        system = _leader_system_prompt(conn, room)
        history = [dict(r) for r in conn.execute(
            "SELECT role, body, attachments FROM chat_messages WHERE chatroom_id = ? "
            "ORDER BY id DESC LIMIT 6", (room["id"],)).fetchall()][::-1]
    if not prov or not prov.get("api_key"):
        return None, f"provider '{model.get('provider_name')}' belum punya API key"
    # Attachment: leader hanya menerima METADATA file (nama, jenis, ukuran)
    # — TIDAK dikirim sebagai image_url, karena sistem tidak punya penanda
    # model mana yang mendukung vision; mengklaim bisa melihat gambar
    # tanpa bukti berarti berbohong. Bila owner bertanya isi gambar/file,
    # leader menjawab jujur hanya dari info file-nya.
    latest_atts = []
    for h in reversed(history):
        if h["role"] == "user":
            try:
                latest_atts = json.loads(h.get("attachments") or "[]")
            except Exception:
                latest_atts = []
            break
    if latest_atts:
        system += ("\n\nLAMPIRAN PESAN TERAKHIR OWNER — kamu hanya menerima info "
                   "file ini, kamu TIDAK bisa melihat isi gambar/file-nya:\n" +
                   "\n".join(f"- {a.get('original_name')} ({a.get('kind')}, "
                             f"{a.get('size')} byte)" for a in latest_atts) +
                   "\nBila owner bertanya isi gambar/file, katakan jujur kamu "
                   "hanya melihat info file-nya — jangan mengarang isinya.")
    base_url = (prov.get("base_url") or model.get("base_url") or "").rstrip("/")
    messages = [{"role": "system", "content": system}]
    for h in history:
        # Hygiene history: buang pesan assistant yang bukan percakapan
        # (notifikasi job / balasan baku / kalimat error) — hanya
        # percakapan sungguhan yang masuk ke model.
        if h["role"] == "assistant" and (h["body"] or "").strip().startswith(_HISTORY_DROP_PREFIXES):
            continue
        # Hygiene history: potong tiap body jadi maks 600 karakter supaya
        # pesan loop yang sudah tersimpan di DB tidak mendominasi prompt
        # balasan berikutnya (loop itu menular lewat history).
        content = (h["body"] or "")[:600]
        try:
            atts = json.loads(h.get("attachments") or "[]")
        except Exception:
            atts = []
        if atts:
            content += "\n[lampiran: " + "; ".join(
                f"{a.get('original_name')} ({a.get('kind')}, {a.get('size')} byte)"
                for a in atts) + "]"
        messages.append({"role": "assistant" if h["role"] == "assistant" else "user",
                         "content": content})
    payload = {"model": model["model"], "messages": messages, "temperature": 0.7,
               "max_tokens": 800, "frequency_penalty": 0.6, "presence_penalty": 0.3}
    headers = {"Authorization": f"Bearer {prov['api_key']}"}
    # Retry SEKALI bila gagal transport/timeout (6 Des 2026, perbaikan
    # loop) — baru menyerah sesudah percobaan kedua. HTTP error (mis. 500)
    # bukan transport: langsung jadi note, tanpa retry.
    resp = None
    last_exc = None
    for _attempt in range(2):
        try:
            resp = httpx.post(base_url + "/chat/completions", headers=headers,
                              json=payload, timeout=90)
            break
        except Exception as e:
            last_exc = e
            resp = None
    if resp is None:
        return None, f"gagal menghubungi provider: {str(last_exc)[:120]}"
    try:
        if resp.status_code == 400:
            # Sebagian gateway menolak penalty params — coba sekali lagi
            # tanpa itu (tetap dengan max_tokens).
            payload = {"model": model["model"], "messages": messages,
                       "temperature": 0.7, "max_tokens": 800}
            resp = httpx.post(base_url + "/chat/completions", headers=headers,
                              json=payload, timeout=90)
        if resp.status_code != 200:
            return None, f"provider menjawab HTTP {resp.status_code}"
        content = ((resp.json().get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        content = content.strip()
        if not content:
            return None, "provider mengembalikan jawaban kosong"
        # Kalimat error literal provider BUKAN jawaban (6 Des 2026):
        # "Sorry, I ran into a problem..." sempat lolos dan disajikan
        # sebagai jawaban leader.
        if "sorry, i ran into a problem" in content.lower():
            return None, "model mengembalikan pesan error provider, bukan jawaban"
        deduped = _dedupe_reply(content)
        if deduped is None:
            return None, "jawaban model berulang — dibuang"
        return deduped[:4000], None
    except Exception as e:
        return None, f"gagal menghubungi provider: {str(e)[:120]}"


def _assistant_reply(conn, chatroom_id: int, body: str, attachments: list | None = None):
    cur = conn.execute(
        "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at, attachments) "
        "VALUES (?, ?, 'assistant', ?, ?, ?)",
        (chatroom_id, None, body, now_iso(), json.dumps(attachments or [])))
    return cur.lastrowid


def _browser_screenshot_attachment(account_id: int) -> list:
    """Screenshot browser lokal terbaru sebagai lampiran chat (gambar).
    Kembalikan [] bila belum ada screenshot (jangan gagalkan balasan)."""
    from ..browser_local import screenshot_path
    try:
        path = screenshot_path(account_id)
        with open(path, "rb") as f:
            return [store_bytes(f.read(), "browser-screenshot.png")]
    except Exception:
        return []


def _generate_image(account_id: int, prompt: str):
    """Generate gambar lewat model image router (OpenAI-compatible
    POST {base_url}/images/generations; tangani respons URL maupun base64,
    unduh byte-nya di server, simpan sebagai attachment).
    Kembalikan (attachments, note): attachments None bila gagal."""
    picked = router_pick(account_id, "image")
    model = picked.get("model")
    if not model:
        return None, "belum ada model gambar yang terdaftar di Provider"
    if model.get("provider_type") not in OPENAI_COMPATIBLE_TYPES:
        return None, (f"provider '{model.get('provider_name')}' bertipe "
                      f"{model.get('provider_type')} — belum didukung untuk gambar")
    with connect() as conn:
        prov = row_to_dict(conn.execute(
            "SELECT api_key, base_url FROM providers WHERE id = ? AND account_id = ?",
            (model["provider_id"], account_id)).fetchone())
    if not prov or not prov.get("api_key"):
        return None, f"provider '{model.get('provider_name')}' belum punya API key"
    base_url = (prov.get("base_url") or model.get("base_url") or "").rstrip("/")
    try:
        resp = httpx.post(base_url + "/images/generations",
                          headers={"Authorization": f"Bearer {prov['api_key']}"},
                          json={"model": model["model"], "prompt": prompt, "n": 1},
                          timeout=120)
        if resp.status_code != 200:
            return None, f"provider menjawab HTTP {resp.status_code}"
        data = (resp.json().get("data") or [{}])[0]
        raw = None
        ext = ".png"
        if data.get("b64_json"):
            import base64
            raw = base64.b64decode(data["b64_json"])
        elif data.get("url"):
            dl = httpx.get(data["url"], timeout=120)
            dl.raise_for_status()
            raw = dl.content
            low = data["url"].split("?")[0].lower()
            ext = ".jpg" if low.endswith((".jpg", ".jpeg")) else \
                ".webp" if low.endswith(".webp") else ".png"
        if not raw:
            return None, "provider mengembalikan gambar kosong"
        return [store_bytes(raw, f"generated-image{ext}")], None
    except Exception as e:
        return None, f"gagal menghubungi provider: {str(e)[:120]}"


def _start_video_job(account_id: int, chatroom_id: int, prompt: str):
    """Buat media_jobs video (ASYNC — poller latar yang mengerjakannya).
    Kembalikan (job, note): job None bila tidak bisa dibuat (job TIDAK
    dibuat bila tidak ada model video). Pembuatan job yang sama dipakai
    leader video task (services.create_video_job) — satu jalur saja."""
    return create_video_job(account_id, chatroom_id, prompt)


class MessageIn(BaseModel):
    body: str


# Predikat "pesan ini instruksi/aturan owner" (6 Des 2026, perbaikan loop):
# sebelumnya SETIAP pesan owner di chatroom project disimpan sebagai
# project_memory 'fact' — "Halo", "Lanjutkan", keluhan, sampai teks
# lampiran ikut tersimpan dan mengotori memory yang dibaca saat generate.
_FACT_MARKERS = ("catat", "ingat", "aturan", "jangan", "selalu", "harus",
                 "maksimal", "wajib", "tolong", "buatkan", "ganti", "pakai")
_COMPLAINT_MARKERS = ("sayang sekali", "sayangnya", "kecewa", "padahal",
                      "kenapa", "kok bisa", "gagal", "parah", "menyedihkan")


def _looks_like_rule(text: str, has_attachments: bool = False) -> bool:
    """True bila pesan tampak seperti instruksi/aturan owner yang layak
    disimpan sebagai project memory 'fact'. Teks lampiran tidak pernah
    disimpan (itu deskripsi file, bukan aturan). Keluhan tidak disimpan
    walau panjang. Penanda instruksi menang atas penanda keluhan — mis.
    "tolong perbaiki video yang gagal" tetap tersimpan."""
    if has_attachments:
        return False
    lowered = (text or "").lower()
    if any(m in lowered for m in _FACT_MARKERS):
        return True
    if any(m in lowered for m in _COMPLAINT_MARKERS):
        return False
    return len(text or "") > 40


@router.post("/chatrooms/{chatroom_id}/messages")
async def send_chat_message(chatroom_id: int, request: Request,
                            account: dict = CurrentAccount):
    """Send a chat message. Terima JSON text-only (jalur lama, tetap jalan)
    atau multipart/form-data: field teks (opsional) + 1-5 file per pesan,
    maks 20 MB per file (lihat media_store). Pesan boleh file-saja (teks
    kosong bila ada file). File adalah DATA — tidak pernah dieksekusi.

    Each DB step uses its own short connection: helpers like
    create_project_record open their own connections, so nothing here may
    call them from inside an open transaction.
    """
    content_type = request.headers.get("content-type", "")
    text = ""
    attachments = []
    if "multipart/form-data" in content_type:
        form = await request.form()
        raw_body = form.get("body")
        text = raw_body.strip() if isinstance(raw_body, str) else ""
        files = form.getlist("files")
        if len(files) > MAX_ATTACHMENTS_PER_MESSAGE:
            raise HTTPException(
                status_code=400,
                detail=f"Maks {MAX_ATTACHMENTS_PER_MESSAGE} file per pesan.")
        for up in files:
            if not getattr(up, "filename", None):
                continue
            data = await up.read()
            try:
                attachments.append(store_bytes(data, up.filename))
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
    else:
        try:
            payload = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Pesan kosong")
        text = ((payload or {}).get("body") or "").strip()
    if not text and not attachments:
        raise HTTPException(status_code=400, detail="Pesan kosong")
    with connect() as conn:
        room = _get_chatroom(conn, chatroom_id, account["id"])
        conn.execute(
            "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at, attachments) "
            "VALUES (?, ?, 'user', ?, ?, ?)",
            (chatroom_id, account["id"], text, now_iso(), json.dumps(attachments)))
        # Jawaban owner menghapus badge lama: semua pesan assistant yang
        # masih unread di room ini ditandai read — SEBELUM balasan leader
        # dibuat (balasan baru itu sendiri tetap unread, read_at NULL).
        # Yang menghapus badge adalah JAWABAN, bukan sekadar membuka room.
        conn.execute(
            "UPDATE chat_messages SET read_at = ? WHERE chatroom_id = ? "
            "AND role = 'assistant' AND read_at IS NULL",
            (now_iso(), chatroom_id))
    room = dict(room)

    def reply_with(reply: str, **extra):
        atts = extra.pop("attachments", None)
        with connect() as conn:
            mid = _assistant_reply(conn, chatroom_id, reply, atts)
        out = {"reply": reply, "message_id": mid, **extra}
        if atts:
            out["attachments"] = atts
        return out

    # Keyword: auto-accept everything from now on.
    if AUTO_ACCEPT_KEYWORD in text.lower():
        with connect() as conn:
            conn.execute("UPDATE accounts SET auto_accept = 1 WHERE id = ?", (account["id"],))
        return reply_with(
            "Baik — mulai sekarang semua perintah berisiko akan langsung dijalankan "
            "tanpa persetujuan dulu (mode 'semua accept dan otomatis' aktif).",
            auto_accept=True)

    auto_accept = bool(account.get("auto_accept"))

    # Root chatroom: system changes are logged.
    if room["kind"] == "root":
        if text.startswith("/change "):
            change = text[len("/change "):].strip()
            with connect() as conn:
                conn.execute(
                    "INSERT INTO system_changes (account_id, at, source, change, detail) "
                    "VALUES (?, ?, 'root', ?, ?)",
                    (account["id"], now_iso(), change, "Perubahan dicatat lewat chatroom root."))
            return reply_with(f"Dicatat di Log perubahan sistem: {change}")
        return reply_with(
            "Chatroom root — khusus owner untuk memperbaiki/memperbarui sistem HAFIZTECH. "
            "Tulis '/change <perubahan>' untuk mencatat perubahan sistem, "
            "atau perintahkan perbaikan dan saya akan menyiapkan langkahnya.")

    # Install skill/tool via link.
    urls = re.findall(r"https?://\S+", text)
    if urls and any(w in text.lower() for w in ("install", "pasang", "pelajari")):
        from ..routers.resources import _assess_source_risk
        risk_note, reachable = _assess_source_risk(urls[0])
        name = text.split("install")[-1].strip().strip(":") or "skill"
        if "pasang" in text.lower():
            name = text.split("pasang")[-1].strip().strip(":") or "skill"
        return reply_with(
            f"Link diterima: {urls[0]}\nRisiko: {risk_note}\n"
            f"{'Sumber bisa dijangkau.' if reachable else 'Sumber TIDAK dapat dijangkau — masalahnya seperti di atas.'}\n"
            "Balas 'pasang' untuk melanjutkan pemasangan, atau batalkan — keputusan ada di tangan Anda.",
            risk_note=risk_note, reachable=reachable)

    # Create a project via chat prompt.
    m = re.search(r"(?:buatkan|buat|create)\s+project\s+(?:baru\s+)?(.+)", text, re.IGNORECASE)
    if m:
        from ..routers.projects import create_project_record
        name = m.group(1).strip().strip("\"'")[:80]
        project = create_project_record(account["id"], name)
        return reply_with(
            f"Project '{name}' dibuat (id {project['id']}). Leader otomatis aktif dan "
            f"chatroom project '{name}' sudah dibuka — leader sudah menilai keadaan "
            "project dan menulis apa yang kurang dan apa yang dikerjakan berikutnya.",
            project_id=project["id"])

    # Duplicate a bible via chatroom.
    m = re.search(r"buatkan bible(?:\s+karakter)?\s+baru,?\s+salin\s+(\w+)(?:.*topi\s+ganti\s+(\w+))?(?:.*nama\s+(?:si\s+)?(\w+))?",
                  text, re.IGNORECASE)
    if m:
        source_name, hat_color, new_name = m.group(1), m.group(2), m.group(3)
        with connect() as conn:
            src = row_to_dict(conn.execute(
                "SELECT * FROM bibles WHERE account_id = ? AND LOWER(name) LIKE ?",
                (account["id"], f"%{source_name.lower()}%")).fetchone())
        if src:
            tweaks = []
            if hat_color:
                tweaks.append(f"warna topi diganti {hat_color}")
            if new_name:
                tweaks.append(f"nama diganti {new_name}")
            from ..routers.resources import duplicate_bible, DuplicateBibleIn
            dup = duplicate_bible(src["id"], DuplicateBibleIn(
                name=new_name or f"{src['name']} (copy)", tweaks=", ".join(tweaks)), account)
            reply = (f"Bible baru '{dup['name']}' dibuat dari '{src['name']}'"
                     + (f" ({', '.join(tweaks)})" if tweaks else "") + ".")
        else:
            reply = f"Bible '{source_name}' tidak ditemukan — cek daftar Bible dulu."
        return reply_with(reply)

    # Risky actions need approval first (unless auto-accept).
    lowered = text.lower()
    risky = next((w for w in RISKY_WORDS if w in lowered), None)
    if risky and not auto_accept:
        with connect() as conn:
            cur = conn.execute(
                "INSERT INTO approvals (account_id, chatroom_id, action, payload, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (account["id"], chatroom_id, f"chat_command:{risky}",
                 json.dumps({"text": text}), now_iso()))
            approval = {"id": cur.lastrowid, "action": risky, "status": "pending"}
        return reply_with(
            f"Perintah ini berisiko ('{risky}'). Saya buat permintaan persetujuan "
            f"(id {approval['id']}) — setujui dulu sebelum saya jalankan. "
            "Atau ucapkan 'semua accept dan otomatis' untuk melewati persetujuan ke depannya.",
            approval=approval)

    # Chatroom project: jawaban owner disimpan sebagai project memory —
    # SEBELUM balasan apa pun (termasuk media), supaya permintaan gambar/
    # video juga tercatat. HANYA bila tampak seperti instruksi/aturan
    # (predikat _looks_like_rule, 6 Des 2026) — sapaan, keluhan, dan teks
    # lampiran tidak disimpan.
    if room.get("project_id") and text and _looks_like_rule(text, bool(attachments)):
        with connect() as conn:
            conn.execute(
                "INSERT INTO project_memory (project_id, content, kind, created_at) VALUES (?, ?, 'fact', ?)",
                (room["project_id"], text, now_iso()))

    # Media: gambar / video yang diminta owner — generate lewat model
    # image/video yang terdaftar di router (bukan lewat chat model).
    # Dicek SETELAH jalur keyword/approval di atas, supaya "hapus gambar"
    # tetap memicu approval dan "buatkan project" tetap membuat project.
    image_m = re.search(
        r"(buat(?:kan)?|generate|gambarkan|lukis(?:kan)?|desain(?:kan)?)\s+"
        r"(?:sebuah\s+)?(gambar|foto|ilustrasi|poster|logo)\b", lowered)
    video_m = re.search(
        r"(buat(?:kan)?|generate)\s+(?:sebuah\s+)?(video|klip|film|animasi)\b", lowered)
    if image_m or video_m:
        if image_m:
            atts, note = _generate_image(account["id"], text)
            if atts is None:
                return reply_with(f"Belum bisa membuat gambar: {note}.")
            return reply_with(f"Gambar selesai — {text[:120]}",
                              attachments=atts, media="image")
        job, note = _start_video_job(account["id"], chatroom_id, text)
        if job is None:
            return reply_with(f"Belum bisa membuat video: {note}.")
        return reply_with(
            "Video sedang dibuat — nanti ana kirim di sini bila selesai.",
            media="video", media_job_id=job["id"])

    # Browser lokal: "browser: simpan sesi <platform>" — ambil cookie sesi
    # dari browser lokal, pasang ke Connection, verifikasi. Dicek SEBELUM
    # perintah "buka" di bawah (kalau tidak, kata "simpan" akan dibaca
    # sebagai URL). Hanya jalan atas perintah eksplisit ini; nilai cookie
    # tidak pernah ditampilkan di balasan.
    sm = re.match(r"browser\s*:\s*simpan\s+sesi\s+(\w+)", text, re.IGNORECASE)
    if sm:
        from ..browser_local import BrowserNotOpen
        from ..routers.browser import save_session_cookies
        try:
            saved = await save_session_cookies(account["id"],
                                               sm.group(1).lower())
        except BrowserNotOpen as e:
            return reply_with(f"Belum bisa menyimpan sesi: {e}")
        except ValueError as e:
            return reply_with(f"Belum bisa menyimpan sesi: {e}")
        except Exception as e:
            return reply_with(f"Gagal menyimpan sesi: {str(e)[:150]}")
        return reply_with(
            f"Sesi {saved['label']} disimpan ke Connection "
            f"({saved['cookies_count']} cookie, nilainya tidak ditampilkan).\n"
            f"Status: {saved['status']} — {saved['detail']}",
            browser_cookies=True)

    # Browser lokal (3 Des 2026): "browser: buka <url>" — navigasi lewat
    # Chromium di dalam container, balasan berisi judul halaman +
    # screenshot sebagai lampiran. Dicek SETELAH intent media, supaya
    # perintah gambar/video tetap menang. Perintah eksplisit owner ini
    # adalah izin membuka URL itu — bukan izin login/bayar/kirim pesan.
    bm = re.match(r"browser\s*:\s*(?:buka\s+)?(\S+)", text, re.IGNORECASE)
    if bm:
        from ..browser_local import BrowserNotAvailable, open_url
        try:
            st = await open_url(account["id"], bm.group(1))
        except BrowserNotAvailable as e:
            return reply_with(f"Browser lokal belum tersedia: {e}")
        except ValueError as e:
            return reply_with(f"URL tidak valid: {e}")
        except Exception as e:
            return reply_with(
                f"Browser lokal gagal membuka halaman: {str(e)[:150]}")
        atts = _browser_screenshot_attachment(account["id"])
        return reply_with(
            f"Browser lokal membuka {st['url']}\n"
            f"Judul: {st['title'] or '(tanpa judul)'}",
            attachments=atts, browser=True)

    # Project chatroom: store the owner's answers as project memory,
    # then let the configured chat model actually answer (2 Des 2026:
    # sebelumnya semua pesan dijawab kalimat baku "Dicatat ke memory
    # project" tanpa pernah memanggil model — itu sebabnya chat selalu
    # terlihat sama).
    if room.get("project_id"):
        reply_text, note = _leader_model_reply(account["id"], room, text)
        if reply_text:
            return reply_with(reply_text, model_reply=True)
        # Fallback jujur (6 Des 2026, perbaikan loop): JANGAN klaim
        # "Dicatat ke memory project" bila model tidak menjawab — klaim
        # itu yang membuat user mengulang pesan yang sama dan mendapat
        # balasan baku yang sama lagi.
        reason = note or "alasan tidak diketahui"
        return reply_with(
            f"Maaf, saya tidak bisa menjawab sekarang ({reason}). "
            "Coba kirim lagi sebentar lagi.")
    reply_text, note = _leader_model_reply(account["id"], room, text)
    if reply_text:
        return reply_with(reply_text, model_reply=True)
    return reply_with(
        "Baik, saya catat. Perintahkan saya lewat chat ini — misalnya 'buatkan project <nama>', "
        "'install <nama> dari <link>', atau tanyakan status project Anda."
        + (f" (Catatan: {note}.)" if note else ""))


# ---------------------------------------------------------------- approvals
@router.get("/approvals")
def list_approvals(account: dict = CurrentAccount, status: str = "pending"):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM approvals WHERE account_id = ? AND status = ? ORDER BY id DESC",
            (account["id"], status)).fetchall()]
    return {"approvals": rows}


@router.post("/approvals/{approval_id}/decide")
def decide_approval(approval_id: int, body: dict, account: dict = CurrentAccount):
    approve = bool(body.get("approve", True))
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM approvals WHERE id = ? AND account_id = ?",
            (approval_id, account["id"])).fetchone())
        if not row or row["status"] != "pending":
            raise HTTPException(status_code=404, detail="Permintaan persetujuan tidak ditemukan")
        conn.execute(
            "UPDATE approvals SET status = ?, decided_at = ? WHERE id = ?",
            ("approved" if approve else "rejected", now_iso(), approval_id))
        if row.get("chatroom_id"):
            _assistant_reply(
                conn, row["chatroom_id"],
                f"Permintaan '{row['action']}' {'DISETUJUI — saya jalankan sekarang.' if approve else 'DITOLAK — tidak dijalankan.'}")
    return {"id": approval_id, "status": "approved" if approve else "rejected"}


# ---------------------------------------------------------------- Menu Pesan (inbox)
@router.get("/inbox")
def inbox(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM inbox_messages WHERE account_id = ? ORDER BY id DESC LIMIT 100",
            (account["id"],)).fetchall()]
        unread = conn.execute(
            "SELECT COUNT(*) FROM inbox_messages WHERE account_id = ? AND read_at IS NULL",
            (account["id"],)).fetchone()[0]
        by_project = {}
        for r in rows:
            if r["read_at"] is None:
                key = r["project_id"] or 0
                by_project[key] = by_project.get(key, 0) + 1
    return {"messages": rows, "unread_count": unread, "unread_by_project": by_project}


@router.post("/inbox/{message_id}/read")
def inbox_read(message_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM inbox_messages WHERE id = ? AND account_id = ?",
            (message_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Pesan tidak ditemukan")
        conn.execute(
            "UPDATE inbox_messages SET read_at = ? WHERE id = ? AND account_id = ?",
            (now_iso(), message_id, account["id"]))
    return {"read": message_id}


@router.post("/inbox/{message_id}/unread")
def inbox_unread(message_id: int, account: dict = CurrentAccount):
    """Tandai belum dibaca lagi (read_at kembali NULL)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM inbox_messages WHERE id = ? AND account_id = ?",
            (message_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Pesan tidak ditemukan")
        conn.execute(
            "UPDATE inbox_messages SET read_at = NULL WHERE id = ? AND account_id = ?",
            (message_id, account["id"]))
    return {"unread": message_id}


@router.post("/inbox/read-all")
def inbox_read_all(account: dict = CurrentAccount):
    """Tandai SEMUA pesan inbox akun ini sudah dibaca (3 Des 2026,
    perintah owner: tombol Mark All as Read di Menu Pesan). Hanya
    milik akun sendiri; yang sudah dibaca tidak dihitung ulang."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE inbox_messages SET read_at = ? WHERE account_id = ? AND read_at IS NULL",
            (now_iso(), account["id"]))
        return {"read_all": cur.rowcount}


@router.get("/inbox/owner-messages")
def owner_messages_for_me(account: dict = CurrentAccount):
    """Messages the owner sent to this user: highlight + popup until 'sudah'.

    Bentuk respons (diperbaiki 3 Des 2026, tambahan 9): tiap baris membawa
    `acked` (boolean dari acked_at) dan `pending_popup` berisi daftar ID
    (integer) pesan yang belum di-ack — BUKAN dict baris. Frontend memakai
    pending_popup.includes(m.id) untuk popup, jadi bentuk ini wajib ID.
    """
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT om.*, a.email AS from_email FROM owner_messages om "
            "JOIN accounts a ON a.id = om.from_account_id "
            "WHERE om.to_account_id = ? ORDER BY om.id DESC LIMIT 20",
            (account["id"],)).fetchall()]
        for r in rows:
            r["acked"] = bool(r.get("acked_at"))
        pending = [r["id"] for r in rows if not r["acked_at"]]
    return {"messages": rows, "pending_popup": pending}


@router.post("/inbox/owner-messages/{message_id}/read")
def owner_message_read(message_id: int, account: dict = CurrentAccount):
    """Tandai owner message sudah dibaca. Terpisah dari ack: read TIDAK
    meng-ack (popup tetap muncul sampai 'Sudah' ditekan)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM owner_messages WHERE id = ? AND to_account_id = ?",
            (message_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Pesan tidak ditemukan")
        conn.execute(
            "UPDATE owner_messages SET read_at = ? WHERE id = ? AND to_account_id = ?",
            (now_iso(), message_id, account["id"]))
    return {"read": message_id}


@router.post("/inbox/owner-messages/{message_id}/unread")
def owner_message_unread(message_id: int, account: dict = CurrentAccount):
    """Tandai owner message belum dibaca lagi (read_at kembali NULL)."""
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM owner_messages WHERE id = ? AND to_account_id = ?",
            (message_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Pesan tidak ditemukan")
        conn.execute(
            "UPDATE owner_messages SET read_at = NULL WHERE id = ? AND to_account_id = ?",
            (message_id, account["id"]))
    return {"unread": message_id}


@router.post("/inbox/owner-messages/read-all")
def owner_messages_read_all(account: dict = CurrentAccount):
    """Tandai SEMUA owner message sudah dibaca (3 Des 2026, perintah
    owner: tombol Mark All as Read di Menu Pesan). Read TIDAK meng-ack —
    popup tetap muncul sampai 'Sudah' ditekan, sama seperti Mark as Read
    per pesan."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE owner_messages SET read_at = ? WHERE to_account_id = ? AND read_at IS NULL",
            (now_iso(), account["id"]))
        return {"read_all": cur.rowcount}


@router.post("/inbox/owner-messages/{message_id}/ack")
def ack_owner_message(message_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM owner_messages WHERE id = ? AND to_account_id = ?",
            (message_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Pesan tidak ditemukan")
        conn.execute("UPDATE owner_messages SET acked_at = ? WHERE id = ?",
                     (now_iso(), message_id))
    return {"acked": message_id}


# ---------------------------------------------------------------- global search
@router.get("/search")
def global_search(q: str, account: dict = CurrentAccount):
    """Global search: projects, bibles, chatrooms, log — also from chatrooms."""
    like = f"%{q}%"
    with connect() as conn:
        projects = [dict(r) for r in conn.execute(
            "SELECT id, name, 'project' AS type FROM projects WHERE account_id = ? AND (name LIKE ? OR description LIKE ?)",
            (account["id"], like, like)).fetchall()]
        bibles = [dict(r) for r in conn.execute(
            "SELECT id, name, 'bible' AS type FROM bibles WHERE account_id = ? AND name LIKE ?",
            (account["id"], like)).fetchall()]
        rooms = [dict(r) for r in conn.execute(
            "SELECT id, name, 'chatroom' AS type FROM chatrooms WHERE account_id = ? AND name LIKE ?",
            (account["id"], like)).fetchall()]
        logs = [dict(r) for r in conn.execute(
            "SELECT pl.id, pl.message AS name, 'log' AS type, pl.project_id FROM project_log pl "
            "JOIN projects p ON p.id = pl.project_id WHERE p.account_id = ? AND pl.message LIKE ? LIMIT 20",
            (account["id"], like)).fetchall()]
    return {"query": q, "results": projects + bibles + rooms + logs}


# ---------------------------------------------------------------- internal browser
@router.get("/browser/fetch")
def browser_fetch(url: str, account: dict = CurrentAccount):
    """Internal browser panel: fetch a URL server-side with SSRF guard."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(status_code=400, detail="URL harus http(s) dengan host yang valid")
    host = parsed.hostname.lower()
    if host in ("localhost",):
        raise HTTPException(status_code=400, detail="Host tidak diizinkan (SSRF guard)")
    try:
        ip = socket.gethostbyname(host)
        addr = ipaddress.ip_address(ip)
        if addr.is_private or addr.is_loopback or addr.is_reserved or addr.is_link_local:
            raise HTTPException(status_code=400, detail="Host tidak diizinkan (SSRF guard)")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail="Host tidak bisa di-resolve")
    try:
        resp = httpx.get(url, timeout=10, follow_redirects=True,
                         headers={"User-Agent": "HAFIZTECH-internal-browser/1.0"})
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Tidak bisa mengambil URL: {e}")
    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", resp.text, re.IGNORECASE | re.DOTALL)
    if m:
        title = re.sub(r"\s+", " ", m.group(1)).strip()
    return {"url": str(resp.url), "status": resp.status_code, "title": title,
            "snippet": re.sub(r"<[^>]+>", " ", resp.text)[:500].strip()}
