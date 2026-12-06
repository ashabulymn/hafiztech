"""Notifikasi owner (6 Des 2026): setting, forwarding urgent saja,
dedup 24 jam, bentuk request WhatsApp, SMTP, antrean, dan endpoint test."""
import uuid

import httpx
import pytest

from app import notify as notify_mod
from app.db import connect as db_connect
from app import services


def _oid():
    with db_connect() as conn:
        row = conn.execute(
            "SELECT id FROM accounts WHERE email = 'owner@test.id'").fetchone()
    return row["id"]


def _set_settings(**kw):
    cols = {"forward_whatsapp", "forward_email", "notify_whatsapp_number",
            "gowa_base_url", "gowa_device_id", "gowa_username", "gowa_password"}
    updates = {k: v for k, v in kw.items() if k in cols}
    with db_connect() as conn:
        conn.execute(
            "UPDATE accounts SET " + ", ".join(f"{c} = ?" for c in updates)
            + " WHERE email = 'owner@test.id'",
            (*updates.values(),))


@pytest.fixture()
def notify_on(owner):
    """Aktifkan kedua kanal dengan konfigurasi GoWA palsu; matikan lagi
    sesudah tes (DB tes dipakai bersama satu sesi)."""
    _set_settings(forward_whatsapp=1, forward_email=1,
                  notify_whatsapp_number="6289655455661",
                  gowa_base_url="https://gowa.test",
                  gowa_device_id="6285291916565@s.whatsapp.net",
                  gowa_username="gowauser", gowa_password="gowapass")
    yield
    _set_settings(forward_whatsapp=0, forward_email=0, gowa_password="")


def _body(tag):
    return f"[test-{tag}] urgent {uuid.uuid4().hex}"


# ------------------------------------------------------------- settings API
def test_get_notifications_defaults(client, owner):
    _set_settings(forward_whatsapp=0, forward_email=0, gowa_password="",
                  notify_whatsapp_number="", gowa_base_url="",
                  gowa_device_id="", gowa_username="")
    r = client.get("/api/owner/notifications", headers=owner)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["forward_whatsapp"] is False
    assert d["forward_email"] is False
    assert d["gowa_password_set"] is False
    assert "gowa_password" not in d


def test_put_round_trip_and_password_not_leaked(client, owner):
    r = client.put("/api/owner/notifications", headers=owner, json={
        "forward_whatsapp": True, "forward_email": True,
        "notify_whatsapp_number": "6289655455661",
        "gowa_base_url": "https://whatsapp.masyamin.biz.id",
        "gowa_device_id": "6285291916565@s.whatsapp.net",
        "gowa_username": "gowauser", "gowa_password": "rahasia-123"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["forward_whatsapp"] is True
    assert d["notify_whatsapp_number"] == "6289655455661"
    assert d["gowa_base_url"] == "https://whatsapp.masyamin.biz.id"
    assert d["gowa_password_set"] is True
    assert "rahasia-123" not in r.text
    r = client.get("/api/owner/notifications", headers=owner)
    assert "rahasia-123" not in r.text
    assert r.json()["gowa_password_set"] is True
    _set_settings(forward_whatsapp=0, forward_email=0, gowa_password="")


def test_put_validation(client, owner):
    r = client.put("/api/owner/notifications", headers=owner,
                   json={"notify_whatsapp_number": "6289abc"})
    assert r.status_code == 400
    r = client.put("/api/owner/notifications", headers=owner,
                   json={"gowa_base_url": "http://whatsapp.masyamin.biz.id"})
    assert r.status_code == 400


def test_non_owner_forbidden(client, owner):
    from tests.conftest import second_user
    h2 = second_user(client, owner)
    r = client.get("/api/owner/notifications", headers=h2)
    assert r.status_code == 403


# ------------------------------------------------------------- forwarding
def test_forward_only_urgent(client, owner, notify_on, monkeypatch):
    calls = {"wa": [], "email": []}
    monkeypatch.setattr(notify_mod, "send_whatsapp_message",
                        lambda cfg, phone, msg: calls["wa"].append(msg) or (True, "terkirim"))
    monkeypatch.setattr(notify_mod, "send_email_notification",
                        lambda to, subj, body: calls["email"].append(body) or (True, "terkirim"))
    oid = _oid()
    services.inbox_message(oid, None, "info", _body("info"))
    assert calls == {"wa": [], "email": []}
    services.inbox_message(oid, None, "urgent", _body("urgent"))
    assert len(calls["wa"]) == 1
    assert len(calls["email"]) == 1


def test_dedup_24h(client, owner, notify_on, monkeypatch):
    calls = {"wa": 0}
    monkeypatch.setattr(notify_mod, "send_whatsapp_message",
                        lambda cfg, phone, msg: (calls.__setitem__("wa", calls["wa"] + 1), (True, "ok"))[1])
    monkeypatch.setattr(notify_mod, "send_email_notification",
                        lambda to, subj, body: (True, "ok"))
    oid = _oid()
    body = _body("dedup")
    services.inbox_message(oid, None, "urgent", body)
    services.inbox_message(oid, None, "urgent", body)
    assert calls["wa"] == 1


def test_toggles_off_no_send(client, owner, monkeypatch):
    _set_settings(forward_whatsapp=0, forward_email=0)
    calls = []
    monkeypatch.setattr(notify_mod, "send_whatsapp_message",
                        lambda *a: calls.append("wa") or (True, "ok"))
    monkeypatch.setattr(notify_mod, "send_email_notification",
                        lambda *a: calls.append("email") or (True, "ok"))
    services.inbox_message(_oid(), None, "urgent", _body("off"))
    assert calls == []


def test_send_failure_never_raises_and_is_logged(client, owner, monkeypatch):
    from tests.conftest import make_project
    _set_settings(forward_whatsapp=1, forward_email=0,
                  notify_whatsapp_number="6289655455661",
                  gowa_base_url="https://gowa.test",
                  gowa_device_id="6285291916565@s.whatsapp.net",
                  gowa_username="u", gowa_password="p")
    monkeypatch.setattr(httpx, "post",
                        lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("down")))
    proj = make_project(client, owner, name="NotifFail")
    oid = _oid()
    mid = services.inbox_message(oid, proj["id"], "urgent", _body("fail"))
    assert mid  # tidak melempar, inbox tetap tersimpan
    with db_connect() as conn:
        row = conn.execute(
            "SELECT message FROM project_log WHERE project_id = ? "
            "AND kind = 'notification' ORDER BY id DESC LIMIT 1",
            (proj["id"],)).fetchone()
    assert row and "Notifikasi owner gagal" in row["message"]
    _set_settings(forward_whatsapp=0, forward_email=0, gowa_password="")


# ------------------------------------------------------------- queue path
def test_queue_path_flushed_after_commit(client, owner, notify_on, monkeypatch):
    calls = []
    monkeypatch.setattr(notify_mod, "send_whatsapp_message",
                        lambda cfg, phone, msg: calls.append(msg) or (True, "ok"))
    monkeypatch.setattr(notify_mod, "send_email_notification",
                        lambda to, subj, body: (True, "ok"))
    oid = _oid()
    body = _body("queue")
    with db_connect() as conn:
        services.inbox_message(oid, None, "urgent", body, conn=conn)
    assert calls == []  # belum terkirim — masih antre
    with db_connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM notification_queue "
                         "WHERE account_id = ?", (oid,)).fetchone()[0]
    assert n >= 1
    out = notify_mod.flush_notification_queue()
    assert out["sent"] >= 1
    assert len(calls) == 1
    with db_connect() as conn:
        n = conn.execute("SELECT COUNT(*) FROM notification_queue "
                         "WHERE account_id = ?", (oid,)).fetchone()[0]
    assert n == 0


# ------------------------------------------------------------- WhatsApp wire
class _FakeResp:
    status_code = 200

    def json(self):
        return {"code": "SUCCESS", "results": {"message_id": "wamid.123"}}


def test_whatsapp_request_shape(monkeypatch):
    seen = {}
    def fake_post(url, auth=None, headers=None, json=None, timeout=None):
        seen.update(url=url, auth=auth, headers=headers, json=json, timeout=timeout)
        return _FakeResp()
    monkeypatch.setattr(httpx, "post", fake_post)
    cfg = {"gowa_base_url": "https://whatsapp.masyamin.biz.id/",
           "gowa_device_id": "6285291916565@s.whatsapp.net",
           "gowa_username": "gowauser", "gowa_password": "gowapass"}
    ok, detail = notify_mod.send_whatsapp_message(cfg, "6289655455661", "halo")
    assert ok, detail
    assert seen["url"] == "https://whatsapp.masyamin.biz.id/send/message"
    assert isinstance(seen["auth"], httpx.BasicAuth)
    import base64
    creds = base64.b64decode(seen["auth"]._auth_header.split()[1]).decode()
    assert creds == "gowauser:gowapass"
    assert seen["headers"]["X-Device-Id"] == "6285291916565@s.whatsapp.net"
    assert seen["json"] == {"phone": "6289655455661", "message": "halo"}


def test_whatsapp_unconfigured():
    ok, detail = notify_mod.send_whatsapp_message({}, "6289655455661", "halo")
    assert not ok and "belum dikonfigurasi" in detail


# ------------------------------------------------------------- email wire
def test_email_uses_smtp(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "smtp_host", "smtp.test")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_user", "u@test")
    monkeypatch.setattr(settings, "smtp_pass", "p")
    monkeypatch.setattr(settings, "smtp_from", "from@test")
    monkeypatch.setattr(settings, "smtp_use_tls", True)
    sent = {}
    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            sent["host"] = host
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self): sent["tls"] = True
        def login(self, u, p): sent["login"] = (u, p)
        def send_message(self, msg): sent["msg"] = msg
    monkeypatch.setattr("app.notify.smtplib.SMTP", FakeSMTP)
    ok, detail = notify_mod.send_email_notification(
        "owner@test.id", "[HAFIZTECH] Test", "isi")
    assert ok, detail
    assert sent["host"] == "smtp.test"
    assert sent["login"] == ("u@test", "p")
    assert sent["msg"]["To"] == "owner@test.id"
    assert sent["msg"]["Subject"] == "[HAFIZTECH] Test"


# ------------------------------------------------------------- test endpoint
def test_test_endpoint_whatsapp_unconfigured(client, owner):
    _set_settings(forward_whatsapp=0, gowa_base_url="", gowa_device_id="",
                  gowa_username="", gowa_password="")
    r = client.post("/api/owner/notifications/test",
                    json={"channel": "whatsapp"}, headers=owner)
    assert r.status_code == 400
    assert "GoWA belum dikonfigurasi" in r.json()["detail"]


def test_test_endpoint_ok(client, owner, notify_on, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "smtp_host", "smtp.test")
    monkeypatch.setattr(settings, "smtp_user", "u@test")
    monkeypatch.setattr(settings, "smtp_pass", "p")
    monkeypatch.setattr(notify_mod, "send_whatsapp_message",
                        lambda cfg, phone, msg: (True, "terkirim (message_id wamid.1)"))
    monkeypatch.setattr(notify_mod, "send_email_notification",
                        lambda to, subj, body: (True, "terkirim"))
    r = client.post("/api/owner/notifications/test",
                    json={"channel": "whatsapp"}, headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    r = client.post("/api/owner/notifications/test",
                    json={"channel": "email"}, headers=owner)
    assert r.status_code == 200, r.text
    r = client.post("/api/owner/notifications/test",
                    json={"channel": "telegram"}, headers=owner)
    assert r.status_code == 400
