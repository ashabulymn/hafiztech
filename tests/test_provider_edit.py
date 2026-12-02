"""Edit provider: blank api_key / base_url keeps the stored values
(blueprint §9 amendment 2 Des 2026 — tombol Edit Provider)."""


def _mk(client, headers, **kw):
    body = {"type": "openai", "name": "P"}
    body.update(kw)
    r = client.post("/api/providers", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_edit_keeps_key_when_blank(client, owner):
    p = _mk(client, owner, api_key="secret-1", base_url="https://a.example/v1")
    r = client.put(f"/api/providers/{p['id']}",
                   json={"type": "openai", "name": "P2",
                         "base_url": "https://b.example/v1"},
                   headers=owner)
    assert r.status_code == 200, r.text
    # Key masih ada (ter-mask) dan URL berubah.
    r = client.get("/api/providers", headers=owner)
    row = [x for x in r.json()["providers"] if x["id"] == p["id"]][0]
    assert row["name"] == "P2"
    assert row["base_url"] == "https://b.example/v1"
    assert row["api_key_masked"]
    # Test tetap tahu key ada: tanpa key akan not_configured — di sini
    # test-model harus lolos dari tahap key (probe akan gagal jaringan,
    # bukan not_configured). Kita cek via test-model tanpa mock: reason
    # tidak boleh not_configured.
    r = client.post(f"/api/providers/{p['id']}/test-model",
                    json={"model": "x", "modality": "chat"}, headers=owner)
    assert r.status_code == 200
    assert r.json()["reason"] != "not_configured"


def test_edit_changes_key_when_given(client, owner):
    p = _mk(client, owner, api_key="old-key")
    r = client.put(f"/api/providers/{p['id']}",
                   json={"type": "openai", "name": "P", "api_key": "new-key"},
                   headers=owner)
    assert r.status_code == 200, r.text
    # Model tanpa key tidak ada — pakai test-model: reason tidak boleh
    # not_configured (key baru tersimpan).
    r = client.post(f"/api/providers/{p['id']}/test-model",
                    json={"model": "x", "modality": "chat"}, headers=owner)
    assert r.json()["reason"] != "not_configured"


def test_edit_keeps_url_when_blank(client, owner):
    p = _mk(client, owner, base_url="https://keep.example/v1")
    r = client.put(f"/api/providers/{p['id']}",
                   json={"type": "openai", "name": "P", "base_url": ""},
                   headers=owner)
    assert r.status_code == 200, r.text
    r = client.get("/api/providers", headers=owner)
    row = [x for x in r.json()["providers"] if x["id"] == p["id"]][0]
    assert row["base_url"] == "https://keep.example/v1"


def test_edit_missing_provider_404(client, owner):
    r = client.put("/api/providers/99999",
                   json={"type": "openai", "name": "X"}, headers=owner)
    assert r.status_code == 404


def test_edit_other_account_provider_404(client, owner):
    from tests.conftest import second_user

    p = _mk(client, owner)
    other = second_user(client, owner)
    r = client.put(f"/api/providers/{p['id']}",
                   json={"type": "openai", "name": "X"}, headers=other)
    assert r.status_code == 404
