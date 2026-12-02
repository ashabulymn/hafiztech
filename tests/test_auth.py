"""Auth + multi-tenant isolation tests."""
from conftest import login, second_user


def test_config_reports_unconfigured_gracefully(client):
    r = client.get("/api/auth/config")
    assert r.status_code == 200
    data = r.json()
    assert data["smtp_configured"] is False
    assert data["oauth_configured"] is False
    assert data["password_required"] is False
    assert "ashabulymn@gmail.com" in data["registration_contact"]


def test_request_code_without_smtp_is_honest(client):
    r = client.post("/api/auth/request-code", json={"email": "a@test.id"})
    assert r.status_code == 200
    assert r.json()["sent"] is False
    assert "SMTP" in r.json()["message"]


def test_wrong_code_rejected(client):
    client.post("/api/auth/request-code", json={"email": "a@test.id"})
    r = client.post("/api/auth/verify-code", json={"email": "a@test.id", "code": "000000"})
    assert r.status_code == 400


def test_owner_login_and_me(client, owner):
    r = client.get("/api/auth/me", headers=owner)
    assert r.status_code == 200
    assert r.json()["is_owner"] is True
    assert r.json()["email"] == "owner@test.id"


def test_no_token_is_401(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/owner/overview").status_code == 401


def test_unlisted_email_blocked_with_registration_message(client, owner):
    # Owner exists now, so a fresh email is not allowed until invited.
    r = client.post("/api/auth/request-code", json={"email": "stranger@test.id"})
    code = r.json()["dev_code"]
    r = client.post("/api/auth/verify-code", json={"email": "stranger@test.id", "code": code})
    assert r.status_code == 403
    assert "ashabulymn@gmail.com" in r.json()["detail"]
    assert "wa.me/6289655455661" in r.json()["detail"]


def test_invited_user_can_login_but_is_not_owner(client, owner):
    headers2 = second_user(client, owner, "invited@test.id")
    r = client.get("/api/auth/me", headers=headers2)
    assert r.status_code == 200
    assert r.json()["is_owner"] is False


def test_non_owner_cannot_access_owner_space(client, owner):
    headers2 = second_user(client, owner, "invited2@test.id")
    assert client.get("/api/owner/overview", headers=headers2).status_code == 403
    assert client.get("/api/owner/users", headers=headers2).status_code == 403


def test_logout_invalidates_session(client, owner):
    assert client.get("/api/auth/me", headers=owner).status_code == 200
    r = client.post("/api/auth/logout", headers=owner)
    assert r.status_code == 200
    assert client.get("/api/auth/me", headers=owner).status_code == 401


def test_oauth_url_unconfigured_is_503(client):
    r = client.get("/api/auth/oauth/google")
    assert r.status_code == 503
    assert "belum dikonfigurasi" in r.json()["detail"]


def test_auto_accept_keyword_flag(client, owner):
    r = client.post("/api/auth/auto-accept", json={"auto_accept": True}, headers=owner)
    assert r.json()["auto_accept"] is True
    r = client.post("/api/auth/auto-accept", json={"auto_accept": False}, headers=owner)
    assert r.json()["auto_accept"] is False
