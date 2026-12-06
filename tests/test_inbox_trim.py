"""Pangkas spam Pesan (6 Des 2026): ringkasan tick tidak ke inbox, temuan
didedup 24 jam (awalan stabil untuk 'akan habis'), urgent yang sudah
diteruskan kanal tidak duplikat ke Pesan, antrean yang terkirim
menghapus salinan inbox-nya. Fallback: bila tidak ada kanal aktif atau
pengiriman gagal, Pesan tetap jadi tempat peringatan."""
import uuid

import pytest

from app import notify as notify_mod
from app import services
from app.db import connect as db_connect
from conftest import make_project


def _oid():
    with db_connect() as conn:
        row = conn.execute(
            "SELECT id FROM accounts WHERE email = 'owner@test.id'").fetchone()
    return row["id"]


def _inbox_count(body_like):
    with db_connect() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM inbox_messages WHERE body LIKE ?",
            (body_like,)).fetchone()[0]


def _tag():
    return uuid.uuid4().hex[:8]


# ------------------------------------------------- urgent vs Pesan
def test_urgent_delivered_skips_inbox(owner, monkeypatch):
    body = f"[test-{_tag()}] urgent terkirim"
    monkeypatch.setattr(notify_mod, "forward_urgent",
                        lambda *a, **k: {"email": {"sent": True, "detail": "ok"}})
    assert services.inbox_message(_oid(), None, "urgent", body) is None
    assert _inbox_count(f"%{body}%") == 0


def test_urgent_no_channel_falls_back_to_inbox(owner, monkeypatch):
    body = f"[test-{_tag()}] urgent tanpa kanal"
    monkeypatch.setattr(notify_mod, "forward_urgent",
                        lambda *a, **k: {})
    assert services.inbox_message(_oid(), None, "urgent", body) is not None
    assert _inbox_count(f"%{body}%") == 1


def test_urgent_failed_channel_falls_back_to_inbox(owner, monkeypatch):
    body = f"[test-{_tag()}] urgent gagal kirim"
    monkeypatch.setattr(notify_mod, "forward_urgent",
                        lambda *a, **k: {"email": {"sent": False, "detail": "SMTP error"}})
    assert services.inbox_message(_oid(), None, "urgent", body) is not None
    assert _inbox_count(f"%{body}%") == 1


def test_urgent_already_sent_today_skips_inbox(owner, monkeypatch):
    body = f"[test-{_tag()}] urgent sudah dikirim"
    monkeypatch.setattr(notify_mod, "forward_urgent",
                        lambda *a, **k: {"email": {"sent": False,
                                                  "detail": "sudah dikirim <24 jam — dedup"}})
    assert services.inbox_message(_oid(), None, "urgent", body) is None
    assert _inbox_count(f"%{body}%") == 0


def test_info_still_goes_to_inbox(owner, monkeypatch):
    body = f"[test-{_tag()}] info biasa"
    called = []
    monkeypatch.setattr(notify_mod, "forward_urgent",
                        lambda *a, **k: called.append(True) or {})
    assert services.inbox_message(_oid(), None, "info", body) is not None
    assert _inbox_count(f"%{body}%") == 1
    assert called == []  # info tidak pernah di-forward


# ------------------------------------------------- dedup temuan
def test_finding_dedup_prefix_expiring_twice_one_row():
    oid = _oid()
    prefix = "[Leader — P] Koneksi youtube"
    body1 = prefix + " (YT) akan habis 2026-12-06T13:28:29+00:00"
    body2 = prefix + " (YT) akan habis 2026-12-06T13:58:01+00:00"
    assert services.inbox_message_once(oid, None, "urgent", body1,
                                       dedup_prefix=prefix) is not None
    assert services.inbox_message_once(oid, None, "urgent", body2,
                                       dedup_prefix=prefix) is None
    assert _inbox_count(prefix + "%") == 1


def test_finding_dedup_prefix_helper():
    f = {"kind": "connection_expiring",
         "detail": "Koneksi youtube (Domang's World) akan habis 2026-12-06T13:58:01+00:00"}
    assert services._finding_dedup_prefix("Domang's World", f) == \
        "[Leader — Domang's World] Koneksi youtube"
    assert services._finding_dedup_prefix("X", {"kind": "checklist",
                                                "detail": "x"}) is None


# ------------------------------------------------- dedup email/WhatsApp
def test_notify_dedup_key_expiring_same_connection(owner, monkeypatch):
    calls = []
    monkeypatch.setattr(notify_mod, "send_email_notification",
                        lambda *a, **k: calls.append(True) or (True, "ok"))
    _set_notify_on()
    try:
        b1 = "[Leader — P] Koneksi youtube (YT) akan habis 2026-12-06T13:28:29+00:00"
        b2 = "[Leader — P] Koneksi youtube (YT) akan habis 2026-12-06T13:58:01+00:00"
        r1 = notify_mod.forward_urgent(_oid(), None, b1)
        r2 = notify_mod.forward_urgent(_oid(), None, b2)
        assert r1.get("email", {}).get("sent") is True
        assert r2.get("email", {}).get("sent") is False
        assert "dedup" in str(r2.get("email", {}).get("detail", ""))
        assert len(calls) == 1
    finally:
        _set_notify_off()


def _set_notify_on():
    with db_connect() as conn:
        conn.execute(
            "UPDATE accounts SET forward_email = 1 WHERE email = 'owner@test.id'")


def _set_notify_off():
    with db_connect() as conn:
        conn.execute(
            "UPDATE accounts SET forward_email = 0, forward_whatsapp = 0 "
            "WHERE email = 'owner@test.id'")


# ------------------------------------------------- ringkasan tick
def test_tick_summary_not_sent_to_inbox(client, owner):
    p = make_project(client, owner, name=f"Trim Proj {_tag()}")
    aid = client.get("/api/auth/me", headers=owner).json()["id"]
    before = _inbox_count("%diperiksa,%")
    services.leader_tick(p["id"], aid)
    # Ringkasan ada di Log project, bukan di Pesan.
    assert _inbox_count("%diperiksa,%") == before
    with db_connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM project_log WHERE project_id = ? "
            "AND message LIKE '%diperiksa,%'",
            (p["id"],)).fetchone()[0]
    assert row >= 1


# ------------------------------------------------- antrean flush
def _seed_queued(oid, body):
    with db_connect() as conn:
        conn.execute(
            "INSERT INTO inbox_messages (account_id, project_id, level, body, created_at) "
            "VALUES (?, ?, 'urgent', ?, datetime('now'))", (oid, None, body))
    notify_mod.queue_notification(oid, None, body)


def test_flush_deletes_inbox_copy_on_success(monkeypatch):
    oid = _oid()
    body = f"[test-{_tag()}] antrean terkirim"
    _seed_queued(oid, body)
    monkeypatch.setattr(notify_mod, "forward_urgent",
                        lambda *a, **k: {"email": {"sent": True, "detail": "ok"}})
    out = notify_mod.flush_notification_queue()
    assert out["sent"] >= 1
    assert _inbox_count(f"%{body}%") == 0


def test_flush_keeps_inbox_copy_on_failure(monkeypatch):
    oid = _oid()
    body = f"[test-{_tag()}] antrean gagal"
    _seed_queued(oid, body)
    monkeypatch.setattr(notify_mod, "forward_urgent",
                        lambda *a, **k: {"email": {"sent": False, "detail": "boom"}})
    out = notify_mod.flush_notification_queue()
    assert out["failed"] >= 1
    assert _inbox_count(f"%{body}%") == 1
