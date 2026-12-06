"""Perbaikan loop pesan chat project (6 Des 2026, chatroom Domang's World):
(1) kalimat error literal provider bukan jawaban; (2) history model
difilter dari notifikasi job/balasan baku; (3) hanya instruksi/aturan
yang tersimpan sebagai project memory 'fact'; (4) fallback jujur tanpa
klaim "Dicatat"; (5) retry sekali saat timeout; (6) system prompt chat
dirampingkan (aturan <=20, memory <=8, history <=6). Probe HTTP di-mock."""
import sqlite3

import httpx
from conftest import make_project

import app.routers.prompts as pr
from app.config import settings


class _FakeResp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def _completion(text):
    return _FakeResp(200, {"choices": [{"message": {"content": text}}]})


def _provider_with_model(client, headers):
    r = client.post("/api/providers", json={
        "type": "openai", "name": "P", "base_url": "https://x.example/v1",
        "api_key": "k", "models": "muse-spark"}, headers=headers)
    assert r.status_code == 200, r.text


def _project_room(client, headers, name="Proj LoopFix"):
    p = make_project(client, headers, name=name)
    r = client.get("/api/chatrooms", headers=headers)
    rooms = [c for c in r.json()["chatrooms"] if c.get("project_id") == p["id"]]
    assert rooms, "project chatroom tidak dibuat"
    return p["id"], rooms[0]["id"]


def _send(client, headers, rid, text):
    return client.post(f"/api/chatrooms/{rid}/messages",
                       json={"body": text}, headers=headers)


def _account_id():
    conn = sqlite3.connect(settings.db_path)
    row = conn.execute(
        "SELECT id FROM accounts WHERE email = 'owner@test.id'").fetchone()
    conn.close()
    return row[0]


def _facts(pid):
    conn = sqlite3.connect(settings.db_path)
    rows = conn.execute(
        "SELECT content FROM project_memory WHERE project_id = ? AND kind = 'fact' "
        "ORDER BY id", (pid,)).fetchall()
    conn.close()
    return [r[0] for r in rows]


# (1) Kalimat error provider -> (None, note), bukan jawaban.
def test_provider_error_sentence_is_not_an_answer(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    pid, rid = _project_room(client, owner)
    room = {"id": rid, "project_id": pid, "account_id": _account_id(),
            "name": "Proj Err"}
    err = "Sorry, I ran into a problem while responding. Please try again."
    monkeypatch.setattr(pr.httpx, "post",
                        lambda url, headers=None, json=None, timeout=None:
                        _completion(err))
    reply, note = pr._leader_model_reply(_account_id(), room, "Status?")
    assert reply is None
    assert "model mengembalikan pesan error" in note
    # Kalimat error yang terselip di tengah jawaban juga bukan jawaban.
    monkeypatch.setattr(pr.httpx, "post",
                        lambda url, headers=None, json=None, timeout=None:
                        _completion("Halo! " + err))
    reply, note = pr._leader_model_reply(_account_id(), room, "Status?")
    assert reply is None
    # Dan lewat jalur kirim pesan: tidak pernah disajikan ke user.
    monkeypatch.setattr(pr.httpx, "post",
                        lambda url, headers=None, json=None, timeout=None:
                        _completion(err))
    r = _send(client, owner, rid, "Status?")
    assert r.status_code == 200, r.text
    assert "Sorry, I ran into a problem" not in r.json()["reply"]
    assert "model mengembalikan pesan error provider" in r.json()["reply"]


# (2) History terfilter: notifikasi job / balasan baku tidak masuk payload.
def test_history_drops_job_notifications_and_stock_replies(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    pid, rid = _project_room(client, owner)
    conn = sqlite3.connect(settings.db_path)
    seed = [
        ("assistant", "Video selesai — Soft 3D storybook render, Domang tersenyum."),
        ("assistant", "Video gagal dibuat: model tidak merespons."),
        ("assistant", "Dicatat ke memory project. Leader akan memakai ini sebagai aturan."),
        ("assistant", "Sorry, I ran into a problem while responding. Please try again."),
        ("assistant", "Permintaan 'hapus project' butuh persetujuan."),
        ("user", "Apakah jadwal Shorts besok sudah siap?"),
        ("assistant", "Jadwal Shorts besok sudah siap, video pertama jam 18:00."),
    ]
    for role, body in seed:
        conn.execute(
            "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at) "
            "VALUES (?, NULL, ?, ?, ?)",
            (rid, role, body, "2026-12-06T00:00:00+00:00"))
    conn.commit()
    conn.close()
    seen = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        seen["json"] = json
        return _completion("Baik, saya cek dulu.")

    monkeypatch.setattr(pr.httpx, "post", fake_post)
    r = _send(client, owner, rid, "Lanjutkan")
    assert r.status_code == 200, r.text
    msgs = seen["json"]["messages"]
    joined = "\n".join(m["content"] for m in msgs if m["role"] != "system")
    for dropped in ("Video selesai", "Video gagal", "Dicatat ke memory project",
                    "Sorry, I ran into a problem", "Permintaan '"):
        assert dropped not in joined
    assert "Apakah jadwal Shorts besok sudah siap?" in joined
    assert "Jadwal Shorts besok sudah siap" in joined
    # History cap: maks 6 pesan non-system yang dikirim ke model.
    assert len([m for m in msgs if m["role"] != "system"]) <= 6


# (3) Predikat fact: sapaan / keluhan / teks lampiran TIDAK tersimpan.
def test_fact_predicate_saves_only_rules(client, owner):
    pid, rid = _project_room(client, owner)
    assert _send(client, owner, rid, "Halo").status_code == 200
    assert _send(client, owner, rid, "Lanjutkan").status_code == 200
    assert _send(client, owner, rid,
                 "Sayang sekali banyak video sudah tergenerate tetapi gagal upload"
                 ).status_code == 200
    assert _facts(pid) == []
    assert _send(client, owner, rid, "QC maksimal 1x revisi").status_code == 200
    assert _facts(pid) == ["QC maksimal 1x revisi"]


def test_fact_predicate_skips_attachment_text(client, owner):
    pid, rid = _project_room(client, owner)
    caption = ("VO Long-form 2026-12-05 — The Blue Puddle "
               "(12 baris, suara terkunci, 116 detik).")
    r = client.post(f"/api/chatrooms/{rid}/messages", headers=owner,
                    files={"files": ("vo-longform-2026-12-05.mp3",
                                     b"ID3fake-audio-bytes", "audio/mpeg")},
                    data={"body": caption})
    assert r.status_code == 200, r.text
    # Panjang > 40 karakter, tapi ini teks lampiran — bukan aturan.
    assert _facts(pid) == []


def test_fact_predicate_markers_win_over_complaint(client, owner):
    pid, rid = _project_room(client, owner)
    assert _send(client, owner, rid,
                 "Tolong perbaiki video yang gagal itu").status_code == 200
    assert _facts(pid) == ["Tolong perbaiki video yang gagal itu"]


# (4) Fallback tidak mengandung kata "Dicatat" (juga tidak menyebut memory/bible).
def test_fallback_never_claims_dicatat(client, owner):
    pid, rid = _project_room(client, owner)
    r = _send(client, owner, rid, "Status project?")
    assert r.status_code == 200, r.text
    reply = r.json()["reply"]
    assert "Maaf, saya tidak bisa menjawab sekarang" in reply
    assert "Coba kirim lagi sebentar lagi" in reply
    assert "Dicatat" not in reply
    assert "memory" not in reply.lower()
    assert "bible" not in reply.lower()


# (5) Retry sekali saat timeout lalu berhasil; menyerah sesudah yang kedua.
def test_model_reply_retries_once_on_timeout(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    pid, rid = _project_room(client, owner)
    calls = {"n": 0}

    def fake_post(url, headers=None, json=None, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.TimeoutException("timed out")
        return _completion("Baik, akhirnya bisa menjawab.")

    monkeypatch.setattr(pr.httpx, "post", fake_post)
    r = _send(client, owner, rid, "Halo")
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "Baik, akhirnya bisa menjawab."
    assert calls["n"] == 2


def test_model_reply_gives_up_after_second_timeout(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    pid, rid = _project_room(client, owner)
    calls = {"n": 0}

    def fake_post(url, headers=None, json=None, timeout=None):
        calls["n"] += 1
        raise httpx.TimeoutException("timed out")

    monkeypatch.setattr(pr.httpx, "post", fake_post)
    r = _send(client, owner, rid, "Halo")
    assert r.status_code == 200, r.text
    assert "Maaf, saya tidak bisa menjawab sekarang" in r.json()["reply"]
    assert "gagal menghubungi provider" in r.json()["reply"]
    assert calls["n"] == 2


# (6) System prompt chat terpotong sesuai cap (aturan <=20, memory <=8).
def test_chat_system_prompt_caps_rules_and_memory(client, owner):
    p = make_project(client, owner, name="Caps Proj")
    pid = p["id"]
    r = client.post("/api/bibles", json={"name": "Bible Caps", "kind": "character",
                                         "description": "Bible cap."}, headers=owner)
    assert r.status_code == 200, r.text
    bid = r.json()["id"]
    for i in range(25):
        rr = client.post(f"/api/bibles/{bid}/rules", json={
            "text": f"Aturan {i + 1}: gajah selalu berdiri dua kaki.",
            "source": "manual"}, headers=owner)
        assert rr.status_code == 200, rr.text
    rr = client.post(f"/api/bibles/{bid}/assign", json={"project_id": pid},
                     headers=owner)
    assert rr.status_code == 200, rr.text
    for i in range(10):
        rr = client.post(f"/api/projects/{pid}/memory", json={
            "content": f"Fakta {i + 1} dari owner.", "kind": "fact"}, headers=owner)
        assert rr.status_code == 200, rr.text
    # Room project "Caps Proj" sudah dibuat oleh make_project di atas —
    # ambil room itu (bibles + memory sudah dipasang di pid ini).
    r = client.get("/api/chatrooms", headers=owner)
    rooms = [c for c in r.json()["chatrooms"] if c.get("project_id") == pid]
    assert rooms, "project chatroom tidak dibuat"
    rid = rooms[0]["id"]
    from app.db import connect
    with connect() as conn:
        system = pr._leader_system_prompt(
            conn, {"id": rid, "project_id": pid, "account_id": _account_id(),
                   "name": "Caps Proj"})
    rules_section = system.split("ATURAN PROJECT")[1].split("ATURAN LEADER")[0]
    rule_lines = [ln for ln in rules_section.splitlines() if ln.startswith("- [")]
    assert len(rule_lines) == 20
    mem_section = system.split("MEMORY PROJECT")[1]
    mem_lines = [ln for ln in mem_section.splitlines() if ln.startswith("- ")]
    assert len(mem_lines) == 8
