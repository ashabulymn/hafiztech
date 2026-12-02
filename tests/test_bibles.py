"""Bible + wrapper + QC tests."""
from conftest import make_project


def _bible(client, owner, name="Domang"):
    r = client.post("/api/bibles", json={"name": name, "kind": "character",
                                         "description": "Gajah Domang."}, headers=owner)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_bible_crud(client, owner):
    bid = _bible(client, owner, "DomangCRUD")
    r = client.get(f"/api/bibles/{bid}", headers=owner)
    assert r.json()["name"] == "DomangCRUD"
    r = client.put(f"/api/bibles/{bid}", json={
        "name": "DomangCRUD2", "kind": "character", "description": "x"}, headers=owner)
    assert r.json()["updated"] == bid
    r = client.delete(f"/api/bibles/{bid}", headers=owner)
    assert r.json()["deleted"] == bid
    assert client.get(f"/api/bibles/{bid}", headers=owner).status_code == 404


def test_rule_learn_and_conflict_flow(client, owner):
    bid = _bible(client, owner, "DomangConflict")
    r = client.post(f"/api/bibles/{bid}/rules", json={
        "text": "Domang has two small short white tusks in every frame.",
        "source": "prompt",
        "must_contain": ["tusk"], "must_not_contain": ["four legs"]}, headers=owner)
    assert r.json()["status"] == "active"
    rule_id = r.json()["rule_id"]
    # Same text again -> conflict, not silent overwrite.
    r = client.post(f"/api/bibles/{bid}/rules", json={
        "text": "Domang has two small short white tusks in every frame.",
        "source": "revision"}, headers=owner)
    assert r.json()["status"] == "conflicted"
    conflict_id = r.json()["rule_id"]
    assert r.json()["conflict_with"] == rule_id
    # Timeline recorded the learning.
    r = client.get(f"/api/bibles/{bid}/timeline", headers=owner)
    assert any(t["event"] == "conflict" for t in r.json()["timeline"])
    # Owner resolves: new wins.
    r = client.post(f"/api/bibles/{bid}/rules/{conflict_id}/resolve",
                    json={"keep": "new"}, headers=owner)
    assert r.json()["keep"] == "new"
    r = client.get(f"/api/bibles/{bid}", headers=owner)
    statuses = {x["id"]: x["status"] for x in r.json()["rules"]}
    assert statuses[conflict_id] == "active"
    assert statuses[rule_id] == "superseded"


def test_bible_versions_snapshot(client, owner):
    bid = _bible(client, owner, "DomangVersion")
    client.post(f"/api/bibles/{bid}/rules", json={"text": "Rule one.", "source": "manual"}, headers=owner)
    r = client.post(f"/api/bibles/{bid}/versions", headers=owner)
    assert r.json()["version"] == 2
    r = client.get(f"/api/bibles/{bid}/versions", headers=owner)
    assert len(r.json()["versions"]) == 1
    assert r.json()["versions"][0]["version"] == 2


def test_bible_assign_to_multiple_projects(client, owner):
    bid = _bible(client, owner, "DomangMulti")
    p1 = make_project(client, owner, name="Proj A")
    p2 = make_project(client, owner, name="Proj B")
    for p in (p1, p2):
        r = client.post(f"/api/bibles/{bid}/assign", json={"project_id": p["id"]}, headers=owner)
        assert r.json()["assigned"] is True
    r = client.get("/api/bibles", headers=owner)
    bible = [b for b in r.json()["bibles"] if b["id"] == bid][0]
    assert len(bible["projects"]) == 2


def test_wrapper_build_prompt_injects_rules_and_memory(client, owner):
    bid = _bible(client, owner, "DomangWrap")
    client.post(f"/api/bibles/{bid}/rules", json={
        "text": "Domang walks on TWO legs like a human, never on all fours.",
        "source": "prompt"}, headers=owner)
    p = make_project(client, owner, name="Wrap Proj")
    client.post(f"/api/bibles/{bid}/assign", json={"project_id": p["id"]}, headers=owner)
    client.post(f"/api/projects/{p['id']}/memory",
                json={"content": "Domang's cap is red.", "kind": "fact"}, headers=owner)
    r = client.post("/api/wrapper/build-prompt", json={
        "project_id": p["id"], "task": "image", "prompt": "Buatkan gambar Domang."},
        headers=owner)
    assert r.status_code == 200
    data = r.json()
    assert data["rules_applied"] == 1
    assert data["memories_applied"] == 1
    assert "TWO legs" in data["prompt"]
    assert "cap is red" in data["prompt"]
    assert "Do NOT guess" in data["prompt"]


def test_qc_auto_fix_and_max_revisions(client, owner):
    bid = _bible(client, owner, "DomangQC")
    client.post(f"/api/bibles/{bid}/rules", json={
        "text": "Domang must have tusks.",
        "source": "prompt", "must_contain": ["tusk"],
        "must_not_contain": ["four legs"]}, headers=owner)
    p = make_project(client, owner, name="QC Proj")
    client.post(f"/api/bibles/{bid}/assign", json={"project_id": p["id"]}, headers=owner)
    # Draft violates: no tusk, has four legs.
    r = client.post("/api/wrapper/qc", json={
        "project_id": p["id"], "draft": "An elephant walking on four legs.", "revision": 0},
        headers=owner)
    assert r.json()["passed"] is False
    assert len(r.json()["violations"]) == 2
    assert r.json()["auto_fix"]["revision"] == 1
    assert "STRICT CORRECTION" in r.json()["auto_fix"]["firmer_prompt"]
    # Good draft passes.
    r = client.post("/api/wrapper/qc", json={
        "project_id": p["id"], "draft": "Domang the elephant with two small white tusks, walking on two legs.",
        "revision": 1}, headers=owner)
    assert r.json()["passed"] is True
    # Max revisions: revision 3 still failing -> leader must report.
    r = client.post("/api/wrapper/qc", json={
        "project_id": p["id"], "draft": "four legs again", "revision": 3}, headers=owner)
    assert "max revisions" in r.json()["auto_fix"]["status"]


def test_duplicate_bible_via_chatroom_style(client, owner):
    bid = _bible(client, owner, "DomangOrig")
    client.post(f"/api/bibles/{bid}/rules", json={
        "text": "Domang wears a red cap.", "source": "prompt"}, headers=owner)
    r = client.post(f"/api/bibles/{bid}/duplicate", json={
        "name": "Fulan", "tweaks": "warna topi diganti biru, nama diganti Fulan"},
        headers=owner)
    assert r.status_code == 200
    new_id = r.json()["id"]
    r = client.get(f"/api/bibles/{new_id}", headers=owner)
    texts = [x["text"] for x in r.json()["rules"]]
    assert "Domang wears a red cap." in texts
    assert any("biru" in t for t in texts)
