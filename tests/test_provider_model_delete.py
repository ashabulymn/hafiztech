"""Delete provider model (2 Des 2026: model tidak bisa dihapus —
baris tes nyangkut di provider akhi)."""


def _mk_provider_with_model(client, headers, model="gpt-4o", modality="chat"):
    r = client.post("/api/providers",
                    json={"type": "openai", "name": "P", "models": f"{model}"},
                    headers=headers)
    assert r.status_code == 200, r.text
    pid = r.json()["id"]
    r = client.get(f"/api/providers/{pid}/models", headers=headers)
    mid = [m for m in r.json()["models"] if m["model"] == model][0]["id"]
    return pid, mid


def test_delete_model_removes_it(client, owner):
    pid, mid = _mk_provider_with_model(client, owner)
    r = client.delete(f"/api/providers/{pid}/models/{mid}", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json() == {"deleted": mid}
    r = client.get(f"/api/providers/{pid}/models", headers=owner)
    assert r.json()["models"] == []


def test_delete_missing_model_404(client, owner):
    pid, _ = _mk_provider_with_model(client, owner)
    r = client.delete(f"/api/providers/{pid}/models/99999", headers=owner)
    assert r.status_code == 404


def test_delete_model_missing_provider_404(client, owner):
    r = client.delete("/api/providers/99999/models/1", headers=owner)
    assert r.status_code == 404


def test_delete_model_other_account_404(client, owner):
    from tests.conftest import second_user

    pid, mid = _mk_provider_with_model(client, owner)
    other = second_user(client, owner)
    r = client.delete(f"/api/providers/{pid}/models/{mid}", headers=other)
    assert r.status_code == 404
    # Model masih ada.
    r = client.get(f"/api/providers/{pid}/models", headers=owner)
    assert len(r.json()["models"]) == 1
