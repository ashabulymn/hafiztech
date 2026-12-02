"""Prompts/chatrooms, approvals, inbox, search, browser, skills/tools."""
from conftest import make_project, second_user


def _room(client, owner, name="Room 1"):
    r = client.post("/api/chatrooms", json={"name": name, "kind": "general"}, headers=owner)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_chatroom_create_pin_archive(client, owner):
    rid = _room(client, owner, "Pin Room")
    r = client.post(f"/api/chatrooms/{rid}/pin", json={"pinned": True}, headers=owner)
    assert r.json()["pinned"] is True
    r = client.post(f"/api/chatrooms/{rid}/archive", json={"archived": True}, headers=owner)
    assert r.json()["archived"] is True
    r = client.get("/api/chatrooms", headers=owner)
    assert all(c["id"] != rid for c in r.json()["chatrooms"])
    r = client.get("/api/chatrooms?include_archived=true", headers=owner)
    assert any(c["id"] == rid for c in r.json()["chatrooms"])


def test_chat_message_risky_needs_approval(client, owner):
    rid = _room(client, owner, "Risky Room")
    r = client.post(f"/api/chatrooms/{rid}/messages",
                    json={"body": "Tolong hapus project lama saya."}, headers=owner)
    assert r.json()["approval"]["status"] == "pending"
    approval_id = r.json()["approval"]["id"]
    r = client.post(f"/api/approvals/{approval_id}/decide",
                    json={"approve": True}, headers=owner)
    assert r.json()["status"] == "approved"


def test_auto_accept_keyword_disables_approval(client, owner):
    rid = _room(client, owner, "Auto Room")
    r = client.post(f"/api/chatrooms/{rid}/messages",
                    json={"body": "semua accept dan otomatis"}, headers=owner)
    assert r.json()["auto_accept"] is True
    r = client.post(f"/api/chatrooms/{rid}/messages",
                    json={"body": "Tolong hapus project lama saya."}, headers=owner)
    assert "approval" not in r.json() or r.json().get("approval") is None
    # Reset for other tests.
    client.post("/api/auth/auto-accept", json={"auto_accept": False}, headers=owner)


def test_create_project_via_chat_prompt(client, owner):
    rid = _room(client, owner, "Builder Room")
    r = client.post(f"/api/chatrooms/{rid}/messages",
                    json={"body": "Buatkan project Kanal Anak Baru"}, headers=owner)
    assert r.json()["project_id"]
    pid = r.json()["project_id"]
    r = client.get(f"/api/projects/{pid}", headers=owner)
    assert r.json()["name"] == "Kanal Anak Baru"


def test_install_link_risk_disclosure_never_refuses(client, owner):
    rid = _room(client, owner, "Install Room")
    r = client.post(f"/api/chatrooms/{rid}/messages", json={
        "body": "Install skill baru dari https://example.com/skill.zip"}, headers=owner)
    assert "risk_note" in r.json() or "Risiko" in r.json()["reply"]


def test_root_chatroom_owner_only_and_change_log(client, owner):
    headers2 = second_user(client, owner, "rootuser@test.id")
    r = client.post("/api/chatrooms", json={"name": "root", "kind": "root"}, headers=headers2)
    assert r.status_code == 403
    r = client.post("/api/chatrooms", json={"name": "root", "kind": "root"}, headers=owner)
    assert r.status_code == 200
    rid = r.json()["id"]
    r = client.post(f"/api/chatrooms/{rid}/messages",
                    json={"body": "/change Tambah tombol export di Owner Space"},
                    headers=owner)
    assert "Dicatat" in r.json()["reply"]
    r = client.get("/api/owner/system-changes", headers=owner)
    assert any("Tambah tombol export" in c["change"] for c in r.json()["system_changes"])


def test_inbox_badge_and_read(client, owner):
    r = client.get("/api/inbox", headers=owner)
    assert "unread_count" in r.json()
    assert "unread_by_project" in r.json()
    msgs = r.json()["messages"]
    if msgs:
        mid = msgs[0]["id"]
        r = client.post(f"/api/inbox/{mid}/read", headers=owner)
        assert r.json()["read"] == mid


def test_global_search(client, owner):
    make_project(client, owner, name="Searchable Project XYZ")
    r = client.get("/api/search?q=Searchable", headers=owner)
    assert any(x["name"] == "Searchable Project XYZ" for x in r.json()["results"])
    r = client.get("/api/search?q=Domang", headers=owner)
    assert r.status_code == 200


def test_browser_fetch_ssrf_guard(client, owner):
    r = client.get("/api/browser/fetch", params={"url": "http://localhost:8000/admin"},
                   headers=owner)
    assert r.status_code == 400
    r = client.get("/api/browser/fetch", params={"url": "http://127.0.0.1/secret"},
                   headers=owner)
    assert r.status_code == 400
    r = client.get("/api/browser/fetch", params={"url": "ftp://example.com/x"},
                   headers=owner)
    assert r.status_code == 400


def test_skills_tools_crud_and_install_flow(client, owner):
    r = client.post("/api/skills", json={
        "name": "Video 3D Blender",
        "description": "Membuat video 3D pakai Blender.",
        "steps": ["Buka Blender", "Render Eevee", "Export MP4"]}, headers=owner)
    assert r.status_code == 200
    sid = r.json()["id"]
    r = client.get("/api/skills", headers=owner)
    assert any(s["id"] == sid for s in r.json()["skills"])
    r = client.post("/api/tools", json={"name": "Blender", "kind": "blender"}, headers=owner)
    assert r.status_code == 200
    # Install: first call discloses risk and waits for the user's order.
    r = client.post("/api/skills/install", json={
        "name": "Test Skill", "source_url": "https://example.com/skill.zip",
        "proceed": False}, headers=owner)
    assert r.json()["status"] == "awaiting_user_order"
    assert "risk_note" in r.json()
    # Unreachable source -> cannot_install with the problem stated.
    r = client.post("/api/skills/install", json={
        "name": "Bad Skill", "source_url": "https://nonexistent.invalid/x.zip",
        "proceed": True}, headers=owner)
    assert r.json()["status"] == "cannot_install"
    assert "problem" in r.json()
    # Reachable source installs (probe monkeypatched: the sandbox has no
    # reliable external network, so the probe result is stubbed here).
    import app.routers.resources as resources
    real_assess = resources._assess_source_risk
    resources._assess_source_risk = lambda url: ("Tidak ada risiko terdeteksi dari pemeriksaan dasar.", True)
    try:
        r = client.post("/api/skills/install", json={
            "name": "Good Skill", "source_url": "https://example.com/skill.zip",
            "proceed": True}, headers=owner)
    finally:
        resources._assess_source_risk = real_assess
    assert r.json()["status"] == "installed"
    r = client.get("/api/skills/installs", headers=owner)
    assert len(r.json()["installs"]) >= 2


def test_isolation_second_user_sees_nothing(client, owner):
    p = make_project(client, owner, name="Private Proj")
    headers2 = second_user(client, owner, "iso@test.id")
    assert client.get(f"/api/projects/{p['id']}", headers=headers2).status_code == 404
    assert client.get(f"/api/projects/{p['id']}/agents", headers=headers2).status_code == 404
    r = client.get("/api/projects", headers=headers2)
    assert all(x["name"] != "Private Proj" for x in r.json()["projects"])
    r = client.get("/api/bibles", headers=headers2)
    assert r.json()["bibles"] == []
    r = client.get("/api/connections", headers=headers2)
    assert r.json()["connections"] == []
    r = client.get("/api/chatrooms", headers=headers2)
    assert r.json()["chatrooms"] == []
