"""Tambahan 5 (3 Des 2026): notifikasi Prompts — unread_leader per
chatroom + unread_total, dan badge hilang begitu owner menjawab."""
import sqlite3
from datetime import datetime, timezone

import app.routers.prompts as pr
from app.config import settings
from app.db import now_iso


def _make_room(client, owner, name):
    r = client.post("/api/chatrooms", json={"name": name, "kind": "general"},
                    headers=owner)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _insert_assistant(room_id, body):
    conn = sqlite3.connect(settings.db_path)
    cur = conn.execute(
        "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at) "
        "VALUES (?, NULL, 'assistant', ?, ?)",
        (room_id, body, now_iso()))
    mid = cur.lastrowid
    conn.commit()
    conn.close()
    return mid


def _room_state(client, owner, room_id):
    r = client.get("/api/chatrooms", headers=owner).json()
    room = [c for c in r["chatrooms"] if c["id"] == room_id][0]
    return room["unread_leader"], r["unread_total"]


def test_chatrooms_unread_leader_counts(client, owner):
    r1 = _make_room(client, owner, "Room Satu")
    r2 = _make_room(client, owner, "Room Dua")
    _insert_assistant(r1, "Pesan leader di room satu.")
    _insert_assistant(r2, "Pesan leader di room dua.")
    n1, total = _room_state(client, owner, r1)
    n2, _ = _room_state(client, owner, r2)
    assert n1 == 1
    assert n2 == 1
    assert total >= 2
    # Pesan 'user' tidak dihitung.
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at) "
        "VALUES (?, 1, 'user', 'pesan user', ?)", (r1, now_iso()))
    conn.commit()
    conn.close()
    n1, _ = _room_state(client, owner, r1)
    assert n1 == 1


def test_archived_rooms_not_counted(client, owner):
    r1 = _make_room(client, owner, "Room Arsip")
    _insert_assistant(r1, "Pesan leader.")
    n1, total_before = _room_state(client, owner, r1)
    assert n1 == 1
    client.post(f"/api/chatrooms/{r1}/archive", json={"archived": True},
                headers=owner)
    d = client.get("/api/chatrooms", headers=owner).json()
    assert all(c["id"] != r1 for c in d["chatrooms"])
    assert d["unread_total"] == total_before - 1


def test_reply_clears_old_unread_new_reply_is_unread(client, owner, monkeypatch):
    monkeypatch.setattr(pr, "_leader_model_reply",
                        lambda account_id, room, text: ("Balasan leader.", None))
    r1 = _make_room(client, owner, "Room Balas")
    r2 = _make_room(client, owner, "Room Diam")
    old1 = _insert_assistant(r1, "Pesan leader lama.")
    _insert_assistant(r2, "Pesan leader room lain.")
    assert _room_state(client, owner, r1)[0] == 1
    # Owner menjawab di room 1.
    r = client.post(f"/api/chatrooms/{r1}/messages", json={"body": "halo"},
                    headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "Balasan leader."
    # Pesan assistant LAMA sudah read_at terisi...
    msgs = client.get(f"/api/chatrooms/{r1}", headers=owner).json()["messages"]
    old = [m for m in msgs if m["id"] == old1][0]
    assert old["read_at"] is not None
    # ...tapi balasan leader yang BARU tetap unread (badge muncul lagi).
    assert _room_state(client, owner, r1)[0] == 1
    new_reply = [m for m in msgs if m["role"] == "assistant" and m["id"] != old1]
    assert len(new_reply) == 1
    assert new_reply[0]["read_at"] is None
    # Room lain yang tidak dijawab tetap terhitung.
    assert _room_state(client, owner, r2)[0] == 1
