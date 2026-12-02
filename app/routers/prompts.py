"""Prompts: Muse-like chatrooms, approval flow, owner-only 'root' chatroom,
Menu Pesan (inbox), global search, internal browser panel (SSRF-guarded)."""
import ipaddress
import json
import re
import socket
import urllib.parse

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import CurrentAccount
from ..db import connect, now_iso, row_to_dict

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
    return {"chatrooms": [_chatroom_view(r) for r in rows]}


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
    room = _chatroom_view(room)
    room["messages"] = messages
    return room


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


def _assistant_reply(conn, chatroom_id: int, body: str):
    conn.execute(
        "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at) "
        "VALUES (?, ?, 'assistant', ?, ?)",
        (chatroom_id, None, body, now_iso()))


class MessageIn(BaseModel):
    body: str


@router.post("/chatrooms/{chatroom_id}/messages")
def send_chat_message(chatroom_id: int, body: MessageIn, account: dict = CurrentAccount):
    """Send a chat message. The chatroom works like Muse: it executes,
    interacts, and generates media/files — with approval for risky actions
    unless the account said 'semua accept dan otomatis'.

    Each DB step uses its own short connection: helpers like
    create_project_record open their own connections, so nothing here may
    call them from inside an open transaction.
    """
    text = body.body.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Pesan kosong")
    with connect() as conn:
        room = _get_chatroom(conn, chatroom_id, account["id"])
        conn.execute(
            "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at) "
            "VALUES (?, ?, 'user', ?, ?)",
            (chatroom_id, account["id"], text, now_iso()))
    room = dict(room)

    def reply_with(reply: str, **extra):
        with connect() as conn:
            _assistant_reply(conn, chatroom_id, reply)
        return {"reply": reply, **extra}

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
            f"chatroom project '{name}' sudah dibuka — leader akan bertanya apa yang belum jelas.",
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

    # Project chatroom: store the owner's answers as project memory.
    if room.get("project_id"):
        with connect() as conn:
            conn.execute(
                "INSERT INTO project_memory (project_id, content, kind, created_at) VALUES (?, ?, 'fact', ?)",
                (room["project_id"], text, now_iso()))
        return reply_with(
            "Dicatat ke memory project. Leader akan memakai ini sebagai aturan/contoh "
            "saat generate — dan bila ini aturan tetap, saya akan mempelajarinya ke bible.")
    return reply_with(
        "Baik, saya catat. Perintahkan saya lewat chat ini — misalnya 'buatkan project <nama>', "
        "'install <nama> dari <link>', atau tanyakan status project Anda.")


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
        conn.execute(
            "UPDATE inbox_messages SET read_at = ? WHERE id = ? AND account_id = ?",
            (now_iso(), message_id, account["id"]))
    return {"read": message_id}


@router.get("/inbox/owner-messages")
def owner_messages_for_me(account: dict = CurrentAccount):
    """Messages the owner sent to this user: highlight + popup until 'sudah'."""
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT om.*, a.email AS from_email FROM owner_messages om "
            "JOIN accounts a ON a.id = om.from_account_id "
            "WHERE om.to_account_id = ? ORDER BY om.id DESC LIMIT 20",
            (account["id"],)).fetchall()]
        pending = [r for r in rows if not r["acked_at"]]
    return {"messages": rows, "pending_popup": pending}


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
