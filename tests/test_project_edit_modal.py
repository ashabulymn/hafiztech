"""Tambahan 6 (koreksi, 3 Des 2026): edit project lewat modal — SEMUA
field (name, description, niche, timezone) di modal. Kontrak API yang
dipakai handler Simpan modal: PUT full-payload mengubah keempat field.
Logika "field yang dikosongkan dikirim dengan nilai lama" hidup di handler
JS modal (tidak bisa diuji lewat TestClient) — diverifikasi node --check
+ review kode; lihat BUILD-REPORT.md."""
from conftest import make_project


def test_put_full_payload_changes_all_four_fields(client, owner):
    p = make_project(client, owner, name="Edit Proj", niche="awal")
    pid = p["id"]
    r = client.put(f"/api/projects/{pid}", json={
        "name": "Nama Baru", "description": "Deskripsi baru",
        "niche": "niche baru", "timezone": "America/New_York"}, headers=owner)
    assert r.status_code == 200, r.text
    d = client.get(f"/api/projects/{pid}", headers=owner).json()
    assert d["name"] == "Nama Baru"
    assert d["description"] == "Deskripsi baru"
    assert d["niche"] == "niche baru"
    assert d["timezone"] == "America/New_York"


def test_put_without_description_clears_it(client, owner):
    # Bukti perilaku PUT yang harus dihindari handler modal: field yang
    # tidak dikirim ikut tertimpa default (description -> ""). Karena itu
    # modal WAJIB mengirim keempat nilai dari state saat ini.
    p = make_project(client, owner, name="Wipe Proj")
    pid = p["id"]
    client.put(f"/api/projects/{pid}", json={
        "name": "Wipe Proj", "description": "Jangan hapus",
        "niche": "x", "timezone": "Asia/Jakarta"}, headers=owner)
    assert client.get(f"/api/projects/{pid}", headers=owner).json()["description"] == "Jangan hapus"
    client.put(f"/api/projects/{pid}", json={
        "name": "Wipe Proj", "niche": "x", "timezone": "Asia/Jakarta"},
        headers=owner)
    assert client.get(f"/api/projects/{pid}", headers=owner).json()["description"] == ""
