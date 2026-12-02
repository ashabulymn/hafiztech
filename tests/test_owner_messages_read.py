"""Tambahan 9 — Owner Messages disamakan dengan notifikasi Pesan:
Mark as Read berganti Mark as Unread, background kuning terikat READ
(bukan ack), plus perbaikan dua bug bentuk respons: pending_popup
berisi daftar ID (bukan dict) dan tiap baris membawa `acked` boolean.
Read TIDAK meng-ack, ack TIDAK menandai read — keduanya terpisah."""
import sqlite3

from conftest import second_user

from app.config import settings


def _send_owner_message(client, owner, headers2):
    r = client.get("/api/owner/users", headers=owner)
    user = [u for u in r.json()["users"] if u["email"] == "msg2@test.id"][0]
    r = client.post(f"/api/owner/users/{user['id']}/message", json={
        "body": "Pengumuman owner untuk tes baca."}, headers=owner)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _get_rows(client, headers2):
    r = client.get("/api/inbox/owner-messages", headers=headers2)
    assert r.status_code == 200, r.text
    return r.json()


def _row(client, headers2, mid):
    data = _get_rows(client, headers2)
    rows = [m for m in data["messages"] if m["id"] == mid]
    assert rows, "owner message tidak ditemukan di GET"
    return rows[0], data


def test_owner_message_read_unread_roundtrip(client, owner):
    headers2 = second_user(client, owner, "msg2@test.id")
    mid = _send_owner_message(client, owner, headers2)
    row, data = _row(client, headers2, mid)
    assert row["read_at"] is None
    assert row["acked"] is False
    assert mid in data["pending_popup"]
    assert all(isinstance(x, int) for x in data["pending_popup"])

    r = client.post(f"/api/inbox/owner-messages/{mid}/read", headers=headers2)
    assert r.status_code == 200, r.text
    row, _ = _row(client, headers2, mid)
    assert row["read_at"] is not None
    assert row["acked"] is False  # read TIDAK meng-ack
    assert mid in _get_rows(client, headers2)["pending_popup"]  # popup tetap

    r = client.post(f"/api/inbox/owner-messages/{mid}/unread", headers=headers2)
    assert r.status_code == 200, r.text
    row, _ = _row(client, headers2, mid)
    assert row["read_at"] is None


def test_owner_message_ack_does_not_mark_read(client, owner):
    headers2 = second_user(client, owner, "msg2@test.id")
    mid = _send_owner_message(client, owner, headers2)
    r = client.post(f"/api/inbox/owner-messages/{mid}/ack", headers=headers2)
    assert r.status_code == 200, r.text
    row, data = _row(client, headers2, mid)
    assert row["acked"] is True
    assert row["read_at"] is None  # ack TIDAK menandai read
    assert mid not in data["pending_popup"]  # popup hilang setelah 'Sudah'


def test_owner_message_read_unread_other_account_404(client, owner):
    headers2 = second_user(client, owner, "msg2@test.id")
    mid = _send_owner_message(client, owner, headers2)
    other = second_user(client, owner, "msg3@test.id")
    r = client.post(f"/api/inbox/owner-messages/{mid}/read", headers=other)
    assert r.status_code == 404, r.text
    r = client.post(f"/api/inbox/owner-messages/{mid}/unread", headers=other)
    assert r.status_code == 404, r.text
    row, _ = _row(client, headers2, mid)
    assert row["read_at"] is None  # tidak ada perubahan


def test_pending_popup_is_id_list_only_unacked(client, owner):
    headers2 = second_user(client, owner, "msg2@test.id")
    mid1 = _send_owner_message(client, owner, headers2)
    mid2 = _send_owner_message(client, owner, headers2)
    client.post(f"/api/inbox/owner-messages/{mid1}/ack", headers=headers2)
    data = _get_rows(client, headers2)
    assert all(isinstance(x, int) for x in data["pending_popup"])
    assert mid1 not in data["pending_popup"]
    assert mid2 in data["pending_popup"]
    # Bentuk lama (dict baris) tidak boleh kembali: .includes(id) frontend
    # hanya benar bila isinya integer.
    assert not any(isinstance(x, dict) for x in data["pending_popup"])


def test_owner_message_missing_404(client, owner):
    headers2 = second_user(client, owner, "msg2@test.id")
    r = client.post("/api/inbox/owner-messages/999999/read", headers=headers2)
    assert r.status_code == 404
    r = client.post("/api/inbox/owner-messages/999999/unread", headers=headers2)
    assert r.status_code == 404
