"""Koneksi project bisa diedit & ditambah via dropdown (3 Des 2026):
PUT /api/projects/{id}/connections/{conn_id} mengganti koneksi tertaut
dengan koneksi lain yang platform-nya sama dan sudah 'connected'.
Probe HTTP di-mock — tidak ada panggilan jaringan nyata. Semua tes pakai
akun kedua sendiri-sendiri: koneksi 'connected' di akun owner mencemari
tes lain (lihat BUILD-REPORT.md)."""
import app.routers.resources as res
from conftest import make_project, second_user


class _FakeResp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise Exception(f"HTTP {self.status_code}")


def _conn(client, headers, platform, name, api_key="k"):
    r = client.post("/api/connections", json={
        "platform": platform, "account_name": name, "api_key": api_key,
        "auth_method": "api"}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _verify_youtube(client, headers, conn_id, monkeypatch):
    monkeypatch.setattr(
        res.httpx, "get",
        lambda url, **kw: _FakeResp(200, {"items": [{"id": "dQw4w9WgXcQ"}]}))
    r = client.post(f"/api/connections/{conn_id}/verify", headers=headers)
    assert r.json()["status"] == "connected", r.text


def _setup(client, owner, email):
    u = second_user(client, owner, email=email)
    p = make_project(client, u, name="Conn Edit Proj")
    return u, p["id"]


def _linked_ids(client, headers, pid):
    r = client.get(f"/api/projects/{pid}/connections", headers=headers)
    assert r.status_code == 200, r.text
    return {c["id"] for c in r.json()["connections"] if c.get("linked")}


def _log_text(client, headers, pid):
    r = client.get(f"/api/projects/{pid}/log", headers=headers)
    assert r.status_code == 200, r.text
    return "\n".join(e.get("message", "") for e in r.json().get("log", []))


def test_replace_success_same_platform_connected(client, owner, monkeypatch):
    u, pid = _setup(client, owner, "conn-edit-1@test.id")
    a = _conn(client, u, "youtube", "YT A")
    b = _conn(client, u, "youtube", "YT B")
    _verify_youtube(client, u, a["id"], monkeypatch)
    _verify_youtube(client, u, b["id"], monkeypatch)
    r = client.post(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
    assert r.json()["linked"] is True
    r = client.put(f"/api/projects/{pid}/connections/{a['id']}",
                   json={"new_connection_id": b["id"]}, headers=u)
    assert r.status_code == 200, r.text
    assert r.json()["linked"] is True
    assert r.json()["replaced"] is True
    assert r.json()["old_connection_id"] == a["id"]
    assert r.json()["new_connection_id"] == b["id"]
    assert _linked_ids(client, u, pid) == {b["id"]}
    assert "diganti dengan" in _log_text(client, u, pid)


def test_replace_old_not_linked_404(client, owner, monkeypatch):
    u, pid = _setup(client, owner, "conn-edit-2@test.id")
    a = _conn(client, u, "youtube", "YT A")
    b = _conn(client, u, "youtube", "YT B")
    _verify_youtube(client, u, b["id"], monkeypatch)
    r = client.put(f"/api/projects/{pid}/connections/{a['id']}",
                   json={"new_connection_id": b["id"]}, headers=u)
    assert r.status_code == 404
    assert "tidak tertaut" in r.json()["detail"]


def test_replace_new_conn_other_account_404(client, owner, monkeypatch):
    u, pid = _setup(client, owner, "conn-edit-3@test.id")
    a = _conn(client, u, "youtube", "YT A")
    _verify_youtube(client, u, a["id"], monkeypatch)
    r = client.post(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
    assert r.json()["linked"] is True
    # B milik akun owner (akun lain) — bukan milik u.
    b = _conn(client, owner, "youtube", "YT Owner")
    r = client.put(f"/api/projects/{pid}/connections/{a['id']}",
                   json={"new_connection_id": b["id"]}, headers=u)
    assert r.status_code == 404


def test_replace_different_platform_400(client, owner, monkeypatch):
    u, pid = _setup(client, owner, "conn-edit-4@test.id")
    a = _conn(client, u, "youtube", "YT A")
    _verify_youtube(client, u, a["id"], monkeypatch)
    r = client.post(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
    assert r.json()["linked"] is True
    b = _conn(client, u, "github", "GH B")
    r = client.put(f"/api/projects/{pid}/connections/{a['id']}",
                   json={"new_connection_id": b["id"]}, headers=u)
    assert r.status_code == 400
    assert "platform yang sama" in r.json()["detail"]
    assert _linked_ids(client, u, pid) == {a["id"]}  # tautan lama utuh


def test_replace_not_connected_400(client, owner, monkeypatch):
    u, pid = _setup(client, owner, "conn-edit-5@test.id")
    a = _conn(client, u, "youtube", "YT A")
    _verify_youtube(client, u, a["id"], monkeypatch)
    r = client.post(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
    assert r.json()["linked"] is True
    b = _conn(client, u, "youtube", "YT B")  # tidak diverifikasi -> unverified
    r = client.put(f"/api/projects/{pid}/connections/{a['id']}",
                   json={"new_connection_id": b["id"]}, headers=u)
    assert r.status_code == 400
    assert "belum connected" in r.json()["detail"]
    assert _linked_ids(client, u, pid) == {a["id"]}  # tautan lama utuh


def test_replace_same_id_noop(client, owner, monkeypatch):
    u, pid = _setup(client, owner, "conn-edit-6@test.id")
    a = _conn(client, u, "youtube", "YT A")
    _verify_youtube(client, u, a["id"], monkeypatch)
    r = client.post(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
    assert r.json()["linked"] is True
    r = client.put(f"/api/projects/{pid}/connections/{a['id']}",
                   json={"new_connection_id": a["id"]}, headers=u)
    assert r.status_code == 200, r.text
    assert r.json()["linked"] is True
    assert r.json()["replaced"] is False
    assert _linked_ids(client, u, pid) == {a["id"]}
    assert "diganti dengan" not in _log_text(client, u, pid)


def test_link_idempotent_still(client, owner, monkeypatch):
    u, pid = _setup(client, owner, "conn-edit-7@test.id")
    a = _conn(client, u, "youtube", "YT A")
    _verify_youtube(client, u, a["id"], monkeypatch)
    for _ in range(2):
        r = client.post(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
        assert r.json()["linked"] is True
    assert _linked_ids(client, u, pid) == {a["id"]}


# ---------------------------------------------------------------- hapus koneksi
# dari halaman project (3 Des 2026): Hapus = koneksi itu sendiri dihapus
# dari AKUN (bukan sekadar Lepas tautan). Endpoint DELETE /api/connections
# sudah ada — diuji di sini lewat jalur project + cascade-nya.
def test_delete_linked_connection_cascades(client, owner, monkeypatch):
    import sqlite3

    from app.config import settings

    u, pid = _setup(client, owner, "conn-edit-8@test.id")
    a = _conn(client, u, "youtube", "YT A")
    _verify_youtube(client, u, a["id"], monkeypatch)
    r = client.post(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
    assert r.json()["linked"] is True
    r = client.delete(f"/api/connections/{a['id']}?confirm=true", headers=u)
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] == a["id"]
    # Koneksi hilang dari daftar project + dari daftar akun ...
    r = client.get(f"/api/projects/{pid}/connections", headers=u)
    assert not any(c["id"] == a["id"] for c in r.json()["connections"])
    r = client.get("/api/connections", headers=u)
    assert not any(c["id"] == a["id"] for c in r.json()["connections"])
    # ... dan baris project_connections-nya ikut hilang (tidak ada orphan).
    conn = sqlite3.connect(settings.db_path)
    n = conn.execute("SELECT COUNT(*) FROM project_connections WHERE connection_id = ?",
                     (a["id"],)).fetchone()[0]
    conn.close()
    assert n == 0


def test_delete_other_account_404(client, owner, monkeypatch):
    u, pid = _setup(client, owner, "conn-edit-9@test.id")
    a = _conn(client, u, "youtube", "YT A")
    _verify_youtube(client, u, a["id"], monkeypatch)
    r = client.post(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
    assert r.json()["linked"] is True
    r = client.delete(f"/api/connections/{a['id']}?confirm=true", headers=owner)
    assert r.status_code == 404
    # Koneksi utuh + tautan utuh.
    r = client.get("/api/connections", headers=u)
    assert any(c["id"] == a["id"] for c in r.json()["connections"])
    assert _linked_ids(client, u, pid) == {a["id"]}


def test_delete_without_confirm_requires_double_confirm(client, owner, monkeypatch):
    u, pid = _setup(client, owner, "conn-edit-10@test.id")
    a = _conn(client, u, "youtube", "YT A")
    _verify_youtube(client, u, a["id"], monkeypatch)
    r = client.post(f"/api/projects/{pid}/connections/{a['id']}", headers=u)
    assert r.json()["linked"] is True
    r = client.delete(f"/api/connections/{a['id']}", headers=u)
    assert r.status_code == 200, r.text
    assert r.json()["requires_double_confirm"] is True
    # Koneksi + tautan utuh.
    r = client.get("/api/connections", headers=u)
    assert any(c["id"] == a["id"] for c in r.json()["connections"])
    assert _linked_ids(client, u, pid) == {a["id"]}
