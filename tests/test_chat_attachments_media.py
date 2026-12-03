"""Tambahan 6 (3 Des 2026): attachment chatroom + generate gambar/video.
Semua panggilan provider di-mock — tanpa jaringan. File upload disimpan
di direktori sementara (CHAT_UPLOADS_DIR) per tes."""
import base64

import app.routers.prompts as pr
import app.services as svc
from app.db import connect
from conftest import second_user

PNG_1X1_B64 = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGA"
               "hKmMIQAAAABJRU5ErkJggg==")
PNG_1X1 = base64.b64decode(PNG_1X1_B64)


class _FakeResp:
    def __init__(self, status_code, payload=None, text="", content=b"", url="https://example.com/"):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text
        self.content = content
        self.url = url

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


class _FakeHttp:
    """httpx palsu dengan rute per URL (post/get dipasang per tes)."""
    post_fn = None
    get_fn = None

    @staticmethod
    def post(url, **kw):
        return _FakeHttp.post_fn(url, **kw)

    @staticmethod
    def get(url, **kw):
        return _FakeHttp.get_fn(url, **kw)


def _room(client, headers):
    r = client.post("/api/chatrooms", json={"name": "Ruang Tes", "kind": "general"},
                    headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _provider_with_model(client, headers, modality, model):
    r = client.post("/api/providers", json={
        "type": "openai", "name": "muse2api", "base_url": "https://muse2api.test/v1",
        "api_key": "key-123", "models": model, "models_modality": modality},
        headers=headers)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    models = client.get(f"/api/providers/{pid}/models", headers=headers).json()["models"]
    mid = [m for m in models if m["model"] == model][0]["id"]
    col = {"chat": "chat_model_id", "image": "image_model_id",
           "video": "video_model_id"}[modality]
    r = client.post("/api/providers/router/settings", json={col: mid}, headers=headers)
    assert r.status_code == 200, r.text
    return pid, mid


def _media_jobs():
    with connect() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM media_jobs ORDER BY id").fetchall()]


def test_upload_roundtrip_and_other_account_404(client, owner, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    u = second_user(client, owner, email="att-rt@test.id")
    room_id = _room(client, u)
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    files=[("files", ("foto.png", PNG_1X1, "image/png"))],
                    data={"body": "lihat ini"}, headers=u)
    assert r.status_code == 200, r.text
    assert "reply" in r.json()
    room = client.get(f"/api/chatrooms/{room_id}", headers=u).json()
    user_msgs = [m for m in room["messages"] if m["role"] == "user"]
    assert len(user_msgs) == 1
    atts = user_msgs[0]["attachments"]
    assert len(atts) == 1
    assert atts[0]["original_name"] == "foto.png"
    assert atts[0]["kind"] == "image"
    assert atts[0]["size"] == len(PNG_1X1)
    msg_id = user_msgs[0]["id"]
    url = (f"/api/chatrooms/{room_id}/messages/{msg_id}/attachment/"
           f"{atts[0]['stored_name']}")
    r = client.get(url, headers=u)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/png")
    assert r.content == PNG_1X1
    # Akun lain tidak bisa mengunduh (404) maupun membuka room (404).
    other = second_user(client, owner, email="att-rt-other@test.id")
    assert client.get(url, headers=other).status_code == 404
    assert client.get(f"/api/chatrooms/{room_id}", headers=other).status_code == 404


def test_upload_too_big_and_executable_rejected(client, owner, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    u = second_user(client, owner, email="att-lim@test.id")
    room_id = _room(client, u)
    big = b"x" * (20 * 1024 * 1024 + 1)
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    files=[("files", ("besar.mp4", big, "video/mp4"))],
                    data={"body": ""}, headers=u)
    assert r.status_code == 400
    assert "terlalu besar" in r.json()["detail"]
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    files=[("files", ("jahat.exe", b"MZ", "application/octet-stream"))],
                    data={"body": ""}, headers=u)
    assert r.status_code == 400
    assert "executable" in r.json()["detail"]
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    files=[("files", ("arsip.zip", b"PK", "application/zip"))],
                    data={"body": ""}, headers=u)
    assert r.status_code == 400
    assert "tidak diizinkan" in r.json()["detail"]


def test_image_gen_b64_and_url(client, owner, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    u = second_user(client, owner, email="img-gen@test.id")
    room_id = _room(client, u)
    _provider_with_model(client, u, "image", "muse-image")

    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        assert "/images/generations" in url
        return _FakeResp(200, {"data": [{"b64_json": PNG_1X1_B64}]})
    monkeypatch.setattr(pr.httpx, "post", fake_post)
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    json={"body": "buatkan gambar kucing oranye"}, headers=u)
    assert r.status_code == 200, r.text
    assert "Gambar selesai" in r.json()["reply"]
    assert len(r.json()["attachments"]) == 1
    assert r.json()["attachments"][0]["kind"] == "image"
    mid, stored = r.json()["message_id"], r.json()["attachments"][0]["stored_name"]
    r = client.get(f"/api/chatrooms/{room_id}/messages/{mid}/attachment/{stored}",
                   headers=u)
    assert r.status_code == 200
    assert r.content == PNG_1X1

    # Varian URL: byte diunduh server lalu disimpan sebagai attachment.
    def fake_post_url(url, headers=None, json=None, timeout=None, **kw):
        return _FakeResp(200, {"data": [{"url": "https://cdn.test/img.png"}]})
    monkeypatch.setattr(pr.httpx, "post", fake_post_url)
    monkeypatch.setattr(pr.httpx, "get",
                        lambda url, timeout=None, **kw: _FakeResp(200, content=PNG_1X1))
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    json={"body": "buatkan gambar matahari terbit"}, headers=u)
    assert r.status_code == 200, r.text
    assert "Gambar selesai" in r.json()["reply"]
    assert len(r.json()["attachments"]) == 1


def test_image_gen_no_model_is_honest(client, owner):
    u = second_user(client, owner, email="img-nomodel@test.id")
    room_id = _room(client, u)
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    json={"body": "buatkan gambar kucing"}, headers=u)
    assert r.status_code == 200, r.text
    assert "belum ada model gambar yang terdaftar" in r.json()["reply"]
    assert _media_jobs() == [] or all(j["kind"] != "image" for j in _media_jobs())


def test_video_job_lifecycle(client, owner, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    u = second_user(client, owner, email="vid-life@test.id")
    room_id = _room(client, u)
    _provider_with_model(client, u, "video", "muse-video")
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    json={"body": "buatkan video gajah menari"}, headers=u)
    assert r.status_code == 200, r.text
    assert "Video sedang dibuat" in r.json()["reply"]
    assert r.json()["media_job_id"]
    jobs = _media_jobs()
    assert len(jobs) == 1
    assert jobs[0]["status"] == "pending"

    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        assert url.endswith("/videos")
        return _FakeResp(200, {"task_id": "t1"})

    def fake_get(url, headers=None, timeout=None, **kw):
        if "/videos/t1" in url:
            return _FakeResp(200, {"status": "completed",
                                   "url": "https://cdn.test/v.mp4"})
        if url == "https://cdn.test/v.mp4":
            return _FakeResp(200, content=b"FAKE-MP4")
        raise AssertionError(f"GET tak terduga: {url}")

    _FakeHttp.post_fn = fake_post
    _FakeHttp.get_fn = fake_get
    monkeypatch.setattr(svc, "httpx", _FakeHttp)
    out = svc.poll_media_jobs()
    assert out["submitted"] == 1
    assert _media_jobs()[0]["status"] == "running"
    assert _media_jobs()[0]["provider_job_id"] == "t1"
    out = svc.poll_media_jobs()
    assert out["completed"] == 1
    job = _media_jobs()[0]
    assert job["status"] == "done"
    assert job["result_message_id"]
    room = client.get(f"/api/chatrooms/{room_id}", headers=u).json()
    follow = [m for m in room["messages"] if m["id"] == job["result_message_id"]]
    assert len(follow) == 1
    assert "Video selesai" in follow[0]["body"]
    assert len(follow[0]["attachments"]) == 1
    assert follow[0]["attachments"][0]["kind"] == "video"
    # Badge: pesan follow-up assistant belum dibaca.
    assert follow[0]["read_at"] is None
    att = follow[0]["attachments"][0]
    r = client.get(f"/api/chatrooms/{room_id}/messages/{follow[0]['id']}"
                   f"/attachment/{att['stored_name']}", headers=u)
    assert r.status_code == 200
    assert r.content == b"FAKE-MP4"


def test_video_job_failed_is_honest(client, owner, monkeypatch, tmp_path):
    monkeypatch.setenv("CHAT_UPLOADS_DIR", str(tmp_path))
    u = second_user(client, owner, email="vid-fail@test.id")
    room_id = _room(client, u)
    _provider_with_model(client, u, "video", "muse-video")
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    json={"body": "buatkan video kucing"}, headers=u)
    assert r.status_code == 200, r.text
    job_id = r.json()["media_job_id"]

    def fake_post(url, headers=None, json=None, timeout=None, **kw):
        return _FakeResp(200, {"task_id": "t9"})

    def fake_get(url, headers=None, timeout=None, **kw):
        return _FakeResp(200, {"status": "failed", "error": "boom"})

    _FakeHttp.post_fn = fake_post
    _FakeHttp.get_fn = fake_get
    monkeypatch.setattr(svc, "httpx", _FakeHttp)
    assert svc.poll_media_jobs()["submitted"] == 1
    assert svc.poll_media_jobs()["failed"] == 1
    job = [j for j in _media_jobs() if j["id"] == job_id][0]
    assert job["status"] == "failed"
    assert job["error"] == "boom"
    room = client.get(f"/api/chatrooms/{room_id}", headers=u).json()
    last = room["messages"][-1]
    assert "Video gagal dibuat: boom" in last["body"]


def test_video_no_model_is_honest(client, owner):
    u = second_user(client, owner, email="vid-nomodel@test.id")
    room_id = _room(client, u)
    before = len(_media_jobs())
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    json={"body": "buatkan video kucing"}, headers=u)
    assert r.status_code == 200, r.text
    assert "belum ada model video yang terdaftar" in r.json()["reply"]
    assert len(_media_jobs()) == before  # job TIDAK dibuat


def test_json_text_only_still_works(client, owner):
    u = second_user(client, owner, email="txt-only@test.id")
    room_id = _room(client, u)
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    json={"body": "halo"}, headers=u)
    assert r.status_code == 200, r.text
    assert "reply" in r.json()
    r = client.post(f"/api/chatrooms/{room_id}/messages",
                    json={"body": "   "}, headers=u)
    assert r.status_code == 400
