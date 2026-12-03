"""Mark All as Read di Menu Pesan (3 Des 2026, perintah owner):
satu klik menandai semua pesan inbox / owner message sudah dibaca.
Read-all hanya milik akun sendiri, tidak meng-ack owner message,
dan yang sudah dibaca tidak dihitung ulang."""
import app.services as services
from conftest import second_user


def _make_inbox(client, owner, body="Pesan tes read-all."):
    aid = client.get("/api/auth/me", headers=owner).json()["id"]
    return aid, services.inbox_message(aid, None, "info", body)


def _send_owner_message(client, owner, email="ra2@test.id"):
    r = client.get("/api/owner/users", headers=owner)
    user = [u for u in r.json()["users"] if u["email"] == email][0]
    r = client.post(f"/api/owner/users/{user['id']}/message", json={
        "body": "Pengumuman owner untuk tes read-all."}, headers=owner)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_inbox_read_all_marks_all_unread_and_count_zero(client, owner):
    base = client.get("/api/inbox", headers=owner).json()["unread_count"]
    _aid, m1 = _make_inbox(client, owner, "Satu.")
    _aid, m2 = _make_inbox(client, owner, "Dua.")
    _aid, m3 = _make_inbox(client, owner, "Tiga.")
    client.post(f"/api/inbox/{m3}/read", headers=owner)  # sudah dibaca duluan
    r = client.post("/api/inbox/read-all", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["read_all"] == base + 2  # hanya yang belum dibaca
    after = client.get("/api/inbox", headers=owner).json()
    assert after["unread_count"] == 0
    by_id = {m["id"]: m for m in after["messages"]}
    assert by_id[m1]["read_at"] is not None
    assert by_id[m2]["read_at"] is not None
    assert by_id[m3]["read_at"] is not None


def test_inbox_read_all_empty_returns_zero(client, owner):
    # Tandai dulu semua yang ada (bila ada), lalu ulangi saat kosong.
    client.post("/api/inbox/read-all", headers=owner)
    r = client.post("/api/inbox/read-all", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["read_all"] == 0


def test_inbox_read_all_only_own_account(client, owner):
    other = second_user(client, owner, "ra3@test.id")
    other_id = client.get("/api/auth/me", headers=other).json()["id"]
    services.inbox_message(other_id, None, "info", "Pesan akun lain.")
    _aid, mine = _make_inbox(client, owner, "Pesan saya.")
    r = client.post("/api/inbox/read-all", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["read_all"] >= 1
    d = client.get("/api/inbox", headers=other).json()
    assert d["unread_count"] >= 1  # pesan akun lain tetap belum dibaca
    m = [x for x in d["messages"] if x["body"] == "Pesan akun lain."]
    assert m and m[0]["read_at"] is None


def test_owner_messages_read_all_marks_read_not_ack(client, owner):
    headers2 = second_user(client, owner, "ra2@test.id")
    base = len([m for m in client.get("/api/inbox/owner-messages", headers=headers2).json()["messages"] if m["read_at"] is None])
    mid1 = _send_owner_message(client, owner)
    mid2 = _send_owner_message(client, owner)
    r = client.post("/api/inbox/owner-messages/read-all", headers=headers2)
    assert r.status_code == 200, r.text
    assert r.json()["read_all"] == base + 2
    data = client.get("/api/inbox/owner-messages", headers=headers2).json()
    rows = {m["id"]: m for m in data["messages"]}
    assert rows[mid1]["read_at"] is not None
    assert rows[mid2]["read_at"] is not None
    assert rows[mid1]["acked"] is False  # read TIDAK meng-ack
    assert rows[mid2]["acked"] is False
    assert mid1 in data["pending_popup"]  # popup tetap sampai 'Sudah'
    assert mid2 in data["pending_popup"]


def test_owner_messages_read_all_only_own_account(client, owner):
    headers2 = second_user(client, owner, "ra2@test.id")
    other = second_user(client, owner, "ra4@test.id")
    mid = _send_owner_message(client, owner)
    r = client.post("/api/inbox/owner-messages/read-all", headers=other)
    assert r.status_code == 200, r.text
    assert r.json()["read_all"] == 0  # bukan untuk akun ini
    row = [m for m in client.get("/api/inbox/owner-messages", headers=headers2).json()["messages"] if m["id"] == mid][0]
    assert row["read_at"] is None
