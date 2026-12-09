"""Penjaga memory (9 Des 2026, perintah owner "Bersihkan").

Regresi: baris video_prompt_ready 140 jt karakter meracuni semua prompt
(endpoint memory 290 MB, provider timeout) dan mematikan rantai 7–8 Des.
Penjaga: baris >200 rb karakter tidak pernah masuk prompt, total bagian
memory satu prompt dibatasi 200 rb karakter; owner bisa menghapus satu
baris memory via DELETE.
"""
from tests.conftest import make_project, second_user

GIANT = "G" * 300_000  # > MEMORY_MAX_CHARS_PER_ROW (200.000)


def _add_memory(client, headers, pid, content, kind="fact"):
    r = client.post(f"/api/projects/{pid}/memory",
                    json={"content": content, "kind": kind}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _build_prompt(client, headers, pid):
    r = client.post("/api/wrapper/build-prompt",
                    json={"project_id": pid, "task": "video",
                          "prompt": "Buat video Domang."},
                    headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_build_prompt_skips_giant_row(client, owner):
    p = make_project(client, owner, name="Guard Proj")
    pid = p["id"]
    _add_memory(client, owner, pid, "Domang's cap is red.", "fact")
    giant_id = _add_memory(client, owner, pid, GIANT, "video_prompt_ready")
    data = _build_prompt(client, owner, pid)
    assert data["memories_applied"] == 1
    assert "cap is red" in data["prompt"]
    assert "G" * 1000 not in data["prompt"]
    assert len(data["prompt"]) < 300_000
    skipped = data["memories_skipped"]
    assert len(skipped) == 1
    assert skipped[0]["id"] == giant_id
    assert skipped[0]["reason"] == "row_too_large"


def test_build_prompt_total_budget(client, owner):
    p = make_project(client, owner, name="Budget Proj")
    pid = p["id"]
    # Tiga baris 100 rb karakter: hanya 2 terbaru yang muat dalam
    # budget total 200 rb; yang tertua dilewati (alasan total_budget).
    for i in range(3):
        _add_memory(client, owner, pid, f"R{i}:" + "x" * 99_996, "fact")
    data = _build_prompt(client, owner, pid)
    assert data["memories_applied"] == 2
    assert "R2:" in data["prompt"]
    assert "R1:" in data["prompt"]
    assert "R0:" not in data["prompt"]
    assert len(data["prompt"]) <= 200_000 + 5_000
    assert data["memories_skipped"][0]["reason"] == "total_budget"


def test_video_prompt_feedback_loop_stays_bounded(client, owner):
    """Simulasi umpan balik video_prompt_ready: prompt hasil build disimpan
    sebagai memory (persis yang dilakukan executor video), lalu build lagi
    berulang — prompt harus tetap dalam batas, tidak berlipat ganda."""
    p = make_project(client, owner, name="Loop Proj")
    pid = p["id"]
    _add_memory(client, owner, pid, "F" * 150_000, "fact")
    for _ in range(3):
        data = _build_prompt(client, owner, pid)
        assert len(data["prompt"]) < 250_000, \
            f"prompt membesar tanpa batas: {len(data['prompt'])}"
        _add_memory(client, owner, pid, data["prompt"], "video_prompt_ready")


def test_delete_memory_owner_only(client, owner):
    p = make_project(client, owner, name="Del Proj")
    pid = p["id"]
    row_id = _add_memory(client, owner, pid, "Fakta yang akan dihapus.", "fact")
    u2 = second_user(client, owner, email="del2@test.id")
    r = client.delete(f"/api/projects/{pid}/memory/{row_id}", headers=u2)
    assert r.status_code == 403, r.text
    r = client.delete(f"/api/projects/{pid}/memory/999999", headers=owner)
    assert r.status_code == 404, r.text
    p2 = make_project(client, owner, name="Del Proj 2")
    other_id = _add_memory(client, owner, p2["id"], "Fakta project lain.", "fact")
    r = client.delete(f"/api/projects/{pid}/memory/{other_id}", headers=owner)
    assert r.status_code == 404, r.text
    r = client.delete(f"/api/projects/{pid}/memory/{row_id}", headers=owner)
    assert r.status_code == 200, r.text
    assert r.json()["deleted"] == row_id
    assert r.json()["kind"] == "fact"
    r = client.get(f"/api/projects/{pid}/memory", headers=owner)
    assert all(m["id"] != row_id for m in r.json()["memory"])
    # Baris project lain tidak ikut terhapus.
    r = client.get(f"/api/projects/{p2['id']}/memory", headers=owner)
    assert any(m["id"] == other_id for m in r.json()["memory"])
