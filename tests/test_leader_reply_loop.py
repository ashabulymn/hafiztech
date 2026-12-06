"""Tambahan 8 — balasan leader tidak boleh looping (2-3 Des 2026):
parameter generate (max_tokens + penalty), _dedupe_reply, history
dipotong 600 karakter, dan balasan loop dibuang (balasan baku yang
jujur yang disimpan, bukan teks loop). Probe HTTP di-mock."""
import sqlite3

from conftest import make_project

import app.routers.prompts as pr
from app.config import settings

LOOP_TEXT = (
    "Siap — poin 1 tercatat: browser sudah login.\n\n"
    "Siap — poin 1 tercatat: browser sudah login.\n\n"
    "Tinggal 2 keputusan yang perlu diambil owner hari ini.\n\n"
    "Setuju: QC → approval saya → Publisher boleh publish langsung setelah QC.\n"
    "Setuju: QC → approval saya → Publisher boleh publish langsung setelah QC.\n"
    "Setuju: QC → approval saya → Publisher boleh publish langsung setelah QC.\n"
    "Setuju: QC → approval saya → Publisher boleh publish langsung setelah QC."
)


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


def _project_room(client, headers):
    p = make_project(client, headers, name="Proj Loop")
    r = client.get("/api/chatrooms", headers=headers)
    rooms = [c for c in r.json()["chatrooms"] if c.get("project_id") == p["id"]]
    assert rooms, "project chatroom tidak dibuat"
    return p["id"], rooms[0]["id"]


def _send(client, headers, rid, text):
    return client.post(f"/api/chatrooms/{rid}/messages",
                       json={"body": text}, headers=headers)


def test_dedupe_removes_loop_keeps_first():
    out = pr._dedupe_reply(LOOP_TEXT)
    assert out is not None
    # Paragraf pertama utuh, kemunculan kedua dibuang.
    assert out.count("Siap — poin 1 tercatat: browser sudah login.") == 1
    # Baris yang muncul 4x dipertahankan 2x, sisanya dibuang.
    assert out.count("Setuju: QC") == 2
    # Isi yang bukan loop tetap ada.
    assert "Tinggal 2 keputusan" in out


def test_dedupe_leaves_normal_text_unchanged():
    text = ("Halo, ini jawaban normal.\n\n"
            "Ada dua poin penting:\n"
            "- pertama: cek koneksi YouTube\n"
            "- kedua: jadwal Short jam 18:00")
    assert pr._dedupe_reply(text) == text


def test_dedupe_fully_loop_returns_none():
    assert pr._dedupe_reply("Siap, dicatat.\n\nSiap, dicatat.\n\nSiap, dicatat.") is None
    assert pr._dedupe_reply("Ya.\n\nYa.") is None
    assert pr._dedupe_reply("") is None


def test_dedupe_keeps_short_reply_without_repetition():
    # Regresi: "Baik, saya bantu." (18 karakter) sempat dibuang karena aturan
    # lama "< 20 karakter -> None" — padahal tidak ada pengulangan di dalamnya.
    # Aturan < 20 hanya berlaku bila dedup benar-benar membuang pengulangan.
    assert pr._dedupe_reply("Baik, saya bantu.") == "Baik, saya bantu."
    assert pr._dedupe_reply("Ya.") == "Ya."


def test_model_reply_sends_limits_and_penalties(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    _, rid = _project_room(client, owner)
    seen = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        seen["json"] = json
        return _completion("Baik, saya bantu.")

    monkeypatch.setattr(pr.httpx, "post", fake_post)
    r = _send(client, owner, rid, "Halo")
    assert r.status_code == 200, r.text
    payload = seen["json"]
    assert payload["max_tokens"] == 800
    assert payload["frequency_penalty"] == 0.6
    assert payload["presence_penalty"] == 0.3
    assert payload["temperature"] == 0.7
    # Instruksi nama + kejujuran ada di system prompt yang dikirim.
    system = payload["messages"][0]["content"]
    assert "Jangan pernah memanggil owner dengan nama orang" in system
    assert "tidak ada data" in system


def test_model_reply_retries_without_penalties_on_400(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    _, rid = _project_room(client, owner)
    calls = []

    def fake_post(url, headers=None, json=None, timeout=None):
        calls.append(dict(json))
        if len(calls) == 1:
            return _FakeResp(400)
        return _completion("Baik, tanpa penalty.")

    monkeypatch.setattr(pr.httpx, "post", fake_post)
    r = _send(client, owner, rid, "Halo")
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "Baik, tanpa penalty."
    assert len(calls) == 2
    assert "frequency_penalty" not in calls[1]
    assert "presence_penalty" not in calls[1]
    assert calls[1]["max_tokens"] == 800


def test_history_bodies_truncated_to_600(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    _, rid = _project_room(client, owner)
    long_body = "x" * 4000
    conn = sqlite3.connect(settings.db_path)
    conn.execute(
        "INSERT INTO chat_messages (chatroom_id, account_id, role, body, created_at) "
        "VALUES (?, NULL, 'assistant', ?, ?)",
        (rid, long_body, "2026-12-03T00:00:00+00:00"))
    conn.commit()
    conn.close()
    seen = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        seen["json"] = json
        return _completion("Baik.")

    monkeypatch.setattr(pr.httpx, "post", fake_post)
    _send(client, owner, rid, "Lanjut")
    history = [m for m in seen["json"]["messages"] if m["role"] != "system"]
    assert history, "history kosong"
    assert all(len(m["content"]) <= 600 for m in history)
    assert any(len(m["content"]) == 600 for m in history)


def test_loop_model_reply_falls_back_honestly(client, owner, monkeypatch):
    # Dulu: jawaban model yang loop dibuang lalu diganti balasan baku
    # "Dicatat ke memory project" — klaim yang memicu user mengulang pesan.
    # Sekarang: fallback jujur tanpa klaim "Dicatat".
    _provider_with_model(client, owner)
    pid, rid = _project_room(client, owner)
    monkeypatch.setattr(pr.httpx, "post",
                        lambda url, headers=None, json=None, timeout=None:
                        _completion("Siap, dicatat.\n\nSiap, dicatat.\n\nSiap, dicatat."))
    r = _send(client, owner, rid, "Status S1E1?")
    assert r.status_code == 200, r.text
    assert "Maaf, saya tidak bisa menjawab sekarang" in r.json()["reply"]
    assert "jawaban model berulang — dibuang" in r.json()["reply"]
    assert "Dicatat" not in r.json()["reply"]
    conn = sqlite3.connect(settings.db_path)
    last = conn.execute(
        "SELECT body FROM chat_messages WHERE chatroom_id = ? AND role = 'assistant' "
        "ORDER BY id DESC LIMIT 1", (rid,)).fetchone()[0]
    conn.close()
    assert "Siap, dicatat." not in last
    assert "Maaf, saya tidak bisa menjawab sekarang" in last
