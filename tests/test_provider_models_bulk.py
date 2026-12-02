"""Bulk models at provider creation (blueprint §9 amendment 2 Des 2026):
comma-separated models in Add Provider, OpenAI placeholder."""
import pytest


def _create(client, headers, **kw):
    body = {"type": "openai", "name": "OpenAI", **kw}
    r = client.post("/api/providers", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _models(client, headers, pid):
    r = client.get(f"/api/providers/{pid}/models", headers=headers)
    assert r.status_code == 200, r.text
    return [(m["model"], m["modality"]) for m in r.json()["models"]]


def test_bulk_models_comma_separated(client, owner):
    prov = _create(client, owner, models="claude-sonnet-4, deepseek-chat")
    assert prov["models_added"] == 2
    models = _models(client, owner, prov["id"])
    assert ("claude-sonnet-4", "chat") in models
    assert ("deepseek-chat", "chat") in models
    # Type defaults still seeded too.
    assert ("gpt-4o", "chat") in models


def test_bulk_models_trims_empties_and_dedupes(client, owner):
    prov = _create(client, owner, name="OpenAI 2",
                   models=" deepseek-chat , , deepseek-chat, gpt-4o ")
    # deepseek-chat added once; gpt-4o already a default -> not counted.
    assert prov["models_added"] == 1
    names = [m for m, _ in _models(client, owner, prov["id"])]
    assert names.count("deepseek-chat") == 1
    assert names.count("gpt-4o") == 1


def test_bulk_models_list_input_and_modality(client, owner):
    prov = _create(client, owner, name="OpenAI 3",
                   models=["veo-3", "sora-2"], models_modality="video")
    assert prov["models_added"] == 2
    models = _models(client, owner, prov["id"])
    assert ("veo-3", "video") in models
    assert ("sora-2", "video") in models


def test_bulk_models_bad_modality_rejected(client, owner):
    r = client.post("/api/providers", json={
        "type": "openai", "name": "Bad", "models": "x",
        "models_modality": "audio"}, headers=owner)
    assert r.status_code == 400, r.text


def test_no_models_field_still_seeds_defaults(client, owner):
    prov = _create(client, owner, name="OpenAI 4")
    assert prov["models_added"] == 0
    models = _models(client, owner, prov["id"])
    assert ("gpt-4o", "chat") in models
    assert ("dall-e-3", "image") in models
