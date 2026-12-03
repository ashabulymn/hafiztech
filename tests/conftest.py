"""Pytest fixtures: fresh temp DB per test session, owner + second user."""
import os
import sys

import pytest

# Env must be set BEFORE importing the app (settings read env at import).
os.environ["HAFIZTECH_DB"] = os.path.join(
    os.path.dirname(__file__), "test-hafiztech.db")
os.environ["ALLOW_DEV_CODE"] = "true"
os.environ["OWNER_EMAIL"] = ""
# Loop leader latar dimatikan di tes — putaran loop diuji langsung lewat
# tick_all_automation(), bukan lewat loop tak berujung.
os.environ["HAFIZTECH_LEADER_LOOP"] = "0"
# Poller media juga dimatikan — dipanggil langsung lewat poll_media_jobs().
os.environ["HAFIZTECH_MEDIA_POLLER"] = "0"

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _fresh_db():
    db = os.environ["HAFIZTECH_DB"]
    if os.path.exists(db):
        os.remove(db)
    from app.db import init_db
    init_db()
    yield
    if os.path.exists(db):
        os.remove(db)


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def login(client, email: str):
    r = client.post("/api/auth/request-code", json={"email": email})
    assert r.status_code == 200, r.text
    code = r.json()["dev_code"]
    r = client.post("/api/auth/verify-code", json={"email": email, "code": code})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture()
def owner(client):
    token = login(client, "owner@test.id")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def owner_client(client):
    return client, {"Authorization": f"Bearer {login(client, 'owner@test.id')}"}


def make_project(client, headers, name="Project Alpha", **kw):
    body = {"name": name, **kw}
    r = client.post("/api/projects", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def second_user(client, owner_headers, email="user2@test.id"):
    """Invite (by owner) + login as a second (non-owner) account."""
    r = client.post("/api/owner/users/invite", json={"email": email}, headers=owner_headers)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {login(client, email)}"}
