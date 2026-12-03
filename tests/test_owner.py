"""Owner Space tests: overview, Action Center, onboarding, global toggle,
user management + messages, logs."""
import sqlite3
from datetime import datetime, timezone

from app.config import settings
from conftest import login, make_project, second_user


def _insert_stored_item(client, owner, title="Custom check"):
    """Sisipkan stored action_item via SQL (POST /api/owner/action-center
    dihapus 3 Des 2026 — Action Center sepenuhnya otomatis)."""
    conn = sqlite3.connect(settings.db_path)
    aid = client.get("/api/auth/me", headers=owner).json()["id"]
    cur = conn.execute(
        "INSERT INTO action_items (account_id, title, why, project_id, risk, steps, "
        "deadline, verify_method, verify_ref, status, created_at) "
        "VALUES (?, ?, '', NULL, '', '', NULL, 'custom', NULL, 'open', ?)",
        (aid, title, datetime.now(timezone.utc).isoformat()))
    item_id = cur.lastrowid
    conn.commit()
    conn.close()
    return item_id


def test_overview_reflects_real_data(client, owner):
    p = make_project(client, owner, name="Overview Proj")
    r = client.get("/api/owner/overview", headers=owner)
    assert r.status_code == 200
    data = r.json()
    assert data["total_projects"] >= 1
    assert any(x["name"] == "Overview Proj" for x in data["projects"])
    proj = [x for x in data["projects"] if x["name"] == "Overview Proj"][0]
    assert proj["progress"] < 100  # checklist incomplete
    assert "Bible di-assign" in proj["missing"]


def test_action_center_computed_items_and_retest(client, owner):
    # Provider without a key produces a computed action item.
    r = client.post("/api/providers", json={
        "type": "openai", "name": "NoKey", "base_url": "https://api.openai.com/v1"},
        headers=owner)
    assert r.status_code == 200
    pid = r.json()["id"]
    r = client.get("/api/owner/action-center", headers=owner)
    items = r.json()["items"]
    assert any(i["id"] == f"prov-{pid}" for i in items)
    # Resolve before adding the key -> needs_attention.
    r = client.post(f"/api/owner/action-center/prov-{pid}/resolve", headers=owner)
    assert r.json()["status"] == "needs_attention"
    # Add a key -> retest passes.
    client.put(f"/api/providers/{pid}", json={
        "type": "openai", "name": "NoKey", "base_url": "https://api.openai.com/v1",
        "api_key": "sk-test"}, headers=owner)
    r = client.post(f"/api/owner/action-center/prov-{pid}/resolve", headers=owner)
    assert r.json()["verified"] is True


def test_action_center_stored_item_complete_retest(client, owner):
    item_id = _insert_stored_item(client, owner)
    r = client.post(f"/api/owner/action-center/{item_id}/complete", headers=owner)
    assert r.json()["status"] == "verified"


def test_onboarding_computed_from_real_state(client, owner):
    r = client.get("/api/owner/onboarding", headers=owner)
    assert r.status_code == 200
    steps = {s["step"]: s for s in r.json()["steps"]}
    assert steps["setup_workspace"]["done"] is True
    assert steps["create_project"]["done"] is True  # projects exist from other tests
    # Manual completion works for a human-action step.
    r = client.post("/api/owner/onboarding/invite_user/done", headers=owner)
    assert r.json()["done"] is True


def test_global_toggle_needs_double_confirm(client, owner):
    r = client.post("/api/owner/global-toggle",
                    json={"enabled": False, "confirm": False}, headers=owner)
    assert r.json()["requires_double_confirm"] is True
    r = client.get("/api/owner/global-toggle", headers=owner)
    assert r.json()["automation_global"] is True  # unchanged
    r = client.post("/api/owner/global-toggle",
                    json={"enabled": False, "confirm": True}, headers=owner)
    assert r.json()["automation_global"] is False
    # Restore for other tests.
    client.post("/api/owner/global-toggle",
                json={"enabled": True, "confirm": True}, headers=owner)


def test_user_invite_message_and_ack(client, owner):
    headers2 = second_user(client, owner, "msguser@test.id")
    r = client.get("/api/owner/users", headers=owner)
    user = [u for u in r.json()["users"] if u["email"] == "msguser@test.id"][0]
    r = client.post(f"/api/owner/users/{user['id']}/message", json={
        "body": "Halo, ada pengumuman penting.",
        "link_url": "https://example.com/info", "button_label": "Lihat"},
        headers=owner)
    assert r.status_code == 200
    mid = r.json()["id"]
    # The user sees it as pending popup until 'sudah'.
    # Bentuk respons (diperbaiki tambahan 9): pending_popup berisi daftar ID
    # integer — BUKAN dict baris (bentuk lama membuat .includes(id) selalu
    # false sehingga popup tidak pernah muncul).
    r = client.get("/api/inbox/owner-messages", headers=headers2)
    assert len(r.json()["pending_popup"]) >= 1
    assert mid in r.json()["pending_popup"]
    assert all(isinstance(x, int) for x in r.json()["pending_popup"])
    r = client.post(f"/api/inbox/owner-messages/{mid}/ack", headers=headers2)
    assert r.json()["acked"] == mid
    r = client.get("/api/inbox/owner-messages", headers=headers2)
    assert mid not in r.json()["pending_popup"]


def test_login_and_activity_logs(client, owner):
    r = client.get("/api/owner/login-log", headers=owner)
    assert r.status_code == 200
    assert len(r.json()["login_log"]) >= 1
    r = client.get("/api/owner/activity-log", headers=owner)
    assert r.status_code == 200
    assert len(r.json()["activity_log"]) >= 1


def test_leader_limits(client, owner):
    r = client.get("/api/owner/leader-limits", headers=owner)
    assert "delete_project" in r.json()["forbidden_default"]
    r = client.post("/api/owner/leader-limits",
                    json={"limits": ["delete_project", "revoke_connection"]}, headers=owner)
    assert r.json()["limits"] == ["delete_project", "revoke_connection"]
    r = client.post("/api/owner/leader-limits",
                    json={"limits": ["nonsense"]}, headers=owner)
    assert r.status_code == 400
