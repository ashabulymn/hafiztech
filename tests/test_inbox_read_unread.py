"""Tambahan 3 (3 Des 2026): Menu Pesan — Mark Read memakai read_at,
Mark Unread, dan angka notif yang ikut berubah."""
import app.services as services
from conftest import second_user


def _make_inbox(client, owner, body="Pesan tes inbox."):
    aid = client.get("/api/auth/me", headers=owner).json()["id"]
    mid = services.inbox_message(aid, None, "info", body)
    return aid, mid


def test_inbox_read_marks_read_and_count_drops(client, owner):
    _aid, mid = _make_inbox(client, owner)
    before = client.get("/api/inbox", headers=owner).json()["unread_count"]
    r = client.post(f"/api/inbox/{mid}/read", headers=owner)
    assert r.status_code == 200
    assert r.json()["read"] == mid
    after = client.get("/api/inbox", headers=owner).json()
    assert after["unread_count"] == before - 1
    m = [x for x in after["messages"] if x["id"] == mid][0]
    assert m["read_at"] is not None


def test_inbox_unread_restores_null_and_count_rises(client, owner):
    _aid, mid = _make_inbox(client, owner)
    client.post(f"/api/inbox/{mid}/read", headers=owner)
    before = client.get("/api/inbox", headers=owner).json()["unread_count"]
    r = client.post(f"/api/inbox/{mid}/unread", headers=owner)
    assert r.status_code == 200
    assert r.json()["unread"] == mid
    after = client.get("/api/inbox", headers=owner).json()
    assert after["unread_count"] == before + 1
    m = [x for x in after["messages"] if x["id"] == mid][0]
    assert m["read_at"] is None


def test_inbox_read_unread_other_account_404_no_change(client, owner):
    _aid, mid = _make_inbox(client, owner)
    other = second_user(client, owner, "inbox2@test.id")
    r = client.post(f"/api/inbox/{mid}/read", headers=other)
    assert r.status_code == 404
    r = client.post(f"/api/inbox/{mid}/unread", headers=other)
    assert r.status_code == 404
    # Tidak ada perubahan: pesan masih unread untuk owner.
    d = client.get("/api/inbox", headers=owner).json()
    m = [x for x in d["messages"] if x["id"] == mid][0]
    assert m["read_at"] is None


def test_inbox_read_missing_message_404(client, owner):
    r = client.post("/api/inbox/999999/read", headers=owner)
    assert r.status_code == 404
    r = client.post("/api/inbox/999999/unread", headers=owner)
    assert r.status_code == 404
