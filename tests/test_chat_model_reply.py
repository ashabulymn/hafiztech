"""Leader chatroom benar-benar menjawab lewat model (2 Des 2026):
sebelumnya semua pesan dijawab kalimat baku tanpa pernah memanggil model.
Probe HTTP di-mock — tanpa jaringan."""
from conftest import make_project

import app.routers.prompts as pr


class _FakeResp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def _provider_with_model(client, headers, key="k", models="muse-spark"):
    body = {"type": "openai", "name": "P", "base_url": "https://x.example/v1",
            "models": models}
    if key:
        body["api_key"] = key
    r = client.post("/api/providers", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _project_room(client, headers):
    p = make_project(client, headers, name="Proj Chat")
    r = client.get("/api/chatrooms", headers=headers)
    rooms = [c for c in r.json()["chatrooms"] if c.get("project_id") == p["id"]]
    assert rooms, "project chatroom tidak dibuat"
    return p["id"], rooms[0]["id"]


def _send(client, headers, rid, text):
    return client.post(f"/api/chatrooms/{rid}/messages",
                       json={"body": text}, headers=headers)


def _completion(text):
    return _FakeResp(200, {"choices": [{"message": {"content": text}}]})


def test_project_chat_gets_real_model_reply(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    pid, rid = _project_room(client, owner)
    calls = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        calls["url"] = url
        calls["headers"] = headers
        calls["json"] = json
        return _completion("Halo! Ada yang bisa saya bantu untuk project ini?")

    monkeypatch.setattr(pr.httpx, "post", fake_post)
    r = _send(client, owner, rid, "Halo")
    assert r.status_code == 200, r.text
    assert r.json()["reply"] == "Halo! Ada yang bisa saya bantu untuk project ini?"
    assert r.json().get("model_reply") is True
    assert calls["url"] == "https://x.example/v1/chat/completions"
    assert calls["headers"] == {"Authorization": "Bearer k"}
    assert calls["json"]["model"] == "muse-spark"
    # System prompt membawa identitas leader project.
    assert "Proj Chat" in calls["json"]["messages"][0]["content"]
    # Pesan owner tetap tersimpan sebagai project memory.
    r = client.get(f"/api/projects/{pid}", headers=owner)
    assert r.status_code == 200


def test_no_model_falls_back_with_honest_note(client, owner):
    # Akun kedua yang masih kosong — tanpa provider/model apa pun.
    from conftest import second_user

    other = second_user(client, owner)
    pid, rid = _project_room(client, other)
    r = _send(client, other, rid, "Halo")
    assert r.status_code == 200, r.text
    assert "Dicatat ke memory project" in r.json()["reply"]
    assert "belum ada model chat" in r.json()["reply"]


def test_provider_without_key_falls_back(client, owner):
    from conftest import second_user

    other = second_user(client, owner)
    _provider_with_model(client, other, key=None)
    pid, rid = _project_room(client, other)
    r = _send(client, other, rid, "Halo")
    assert "Dicatat ke memory project" in r.json()["reply"]
    assert "belum punya API key" in r.json()["reply"]


def test_provider_http_error_falls_back(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    pid, rid = _project_room(client, owner)
    monkeypatch.setattr(pr.httpx, "post",
                        lambda url, headers=None, json=None, timeout=None:
                        _FakeResp(500))
    r = _send(client, owner, rid, "Halo")
    assert r.status_code == 200, r.text
    assert "Dicatat ke memory project" in r.json()["reply"]
    assert "HTTP 500" in r.json()["reply"]


def test_system_prompt_forbids_browser_claims(client, owner, monkeypatch):
    """Regresi 2 Des 2026 (diperbarui 3 Des 2026, browser lokal): Leader
    pernah mengaku 'Browser sudah saya buka' + menulis baris palsu
    'Open browserBrowser'. Aturan baru: klaim membuka browser HANYA boleh
    untuk browser LOKAL atas perintah eksplisit owner; Firefox eksternal
    TIDAK terhubung ke sistem — system prompt harus melarang klaim itu,
    di room project maupun umum."""
    _provider_with_model(client, owner)
    pid, rid = _project_room(client, owner)
    seen = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        seen["system"] = json["messages"][0]["content"]
        return _completion("Baik.")

    monkeypatch.setattr(pr.httpx, "post", fake_post)
    _send(client, owner, rid, "Buka browser disini")
    assert "Jangan pernah mengaku sudah membuka browser" in seen["system"]
    assert "Firefox eksternal" in seen["system"]
    assert "TIDAK terhubung ke sistem" in seen["system"]
    assert "HANYA bila owner memerintahkannya" in seen["system"]
    assert "panel Browser Lokal" in seen["system"]

    r = client.post("/api/chatrooms", json={"name": "Umum2", "kind": "general"},
                    headers=owner)
    _send(client, owner, r.json()["id"], "Buka browser disini")
    assert "Jangan pernah mengaku sudah membuka browser" in seen["system"]
    assert "Firefox eksternal" in seen["system"]


def test_generic_room_gets_model_reply(client, owner, monkeypatch):
    _provider_with_model(client, owner)
    r = client.post("/api/chatrooms", json={"name": "Umum", "kind": "general"},
                    headers=owner)
    rid = r.json()["id"]
    monkeypatch.setattr(pr.httpx, "post",
                        lambda url, headers=None, json=None, timeout=None:
                        _completion("Baik, saya bantu."))
    r = _send(client, owner, rid, "Halo")
    assert r.json()["reply"] == "Baik, saya bantu."
