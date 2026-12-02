"""Test Model benar-benar mengecek model itu ada di daftar /models provider
(blueprint §9 amendment 2 Des 2026). Probe HTTP di-mock — tanpa jaringan."""
import pytest

import app.routers.resources as res


class _FakeResp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def _make_provider(client, headers, ptype="openai", name="P", key=None, models=None):
    body = {"type": ptype, "name": name}
    if key:
        body["api_key"] = key
    if models is not None:
        body["models"] = models
    r = client.post("/api/providers", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _test(client, headers, pid, model, modality="chat"):
    return client.post(f"/api/providers/{pid}/test-model",
                       json={"model": model, "modality": modality}, headers=headers)


def test_no_key_unregistered_model_is_not_configured(client, owner):
    # Provider tanpa model & tanpa key: tetap not_configured, bukan 404.
    pid = _make_provider(client, owner, ptype="gemini", name="GeminiNoKey")
    r = _test(client, owner, pid, "gemini-2.0-flash")
    assert r.status_code == 200, r.text
    assert r.json()["usable"] is False
    assert r.json()["reason"] == "not_configured"


def test_model_found_in_provider_list(client, owner, monkeypatch):
    pid = _make_provider(client, owner, key="k", models="gpt-4o")
    calls = {}

    def fake_get(url, headers=None, timeout=None):
        calls["url"] = url
        calls["headers"] = headers
        return _FakeResp(200, {"data": [{"id": "gpt-4o"}, {"id": "gpt-4o-mini"}]})

    monkeypatch.setattr(res.httpx, "get", fake_get)
    r = _test(client, owner, pid, "gpt-4o")
    assert r.status_code == 200, r.text
    assert r.json() == {"model": "gpt-4o", "usable": True, "reason": "ok",
                        "detail": "HTTP 200, 2 model di provider"}
    assert calls["url"].endswith("/models")
    assert calls["headers"] == {"Authorization": "Bearer k"}
    # last_test_ok tercatat di baris model.
    r = client.get(f"/api/providers/{pid}/models", headers=owner)
    row = [m for m in r.json()["models"] if m["model"] == "gpt-4o"][0]
    assert row["last_test_ok"] == 1
    assert row["last_test_at"]


def test_model_missing_from_provider_list(client, owner, monkeypatch):
    pid = _make_provider(client, owner, key="k", models="gpt-4o")
    monkeypatch.setattr(res.httpx, "get",
                        lambda url, headers=None, timeout=None:
                        _FakeResp(200, {"data": [{"id": "gpt-4o-mini"}]}))
    r = _test(client, owner, pid, "gpt-4o")
    assert r.status_code == 200, r.text
    assert r.json()["usable"] is False
    assert r.json()["reason"] == "model_not_found"
    assert "gpt-4o tidak ada di daftar" in r.json()["detail"]


def test_probe_http_error(client, owner, monkeypatch):
    pid = _make_provider(client, owner, key="k", models="gpt-4o")
    monkeypatch.setattr(res.httpx, "get",
                        lambda url, headers=None, timeout=None: _FakeResp(500))
    r = _test(client, owner, pid, "gpt-4o")
    assert r.json()["usable"] is False
    assert r.json()["reason"] == "probe_failed"
    assert r.json()["detail"] == "HTTP 500"


def test_unregistered_model_name_still_probes(client, owner, monkeypatch):
    # Nama model yang belum terdaftar tetap bisa dites (tidak 404).
    pid = _make_provider(client, owner, key="k")
    monkeypatch.setattr(res.httpx, "get",
                        lambda url, headers=None, timeout=None:
                        _FakeResp(200, {"data": [{"id": "gpt-4o"}]}))
    r = _test(client, owner, pid, "gpt-4o")
    assert r.status_code == 200, r.text
    assert r.json()["usable"] is True
    assert r.json()["reason"] == "ok"


def test_gemini_uses_key_query_param(client, owner, monkeypatch):
    pid = _make_provider(client, owner, ptype="gemini", name="G",
                         key="gem-key", models="gemini-2.0-flash")
    calls = {}

    def fake_get(url, headers=None, timeout=None):
        calls["url"] = url
        calls["headers"] = headers
        return _FakeResp(200, {"models": [{"name": "models/gemini-2.0-flash"}]})

    monkeypatch.setattr(res.httpx, "get", fake_get)
    r = _test(client, owner, pid, "gemini-2.0-flash")
    assert r.json()["usable"] is True
    assert "key=gem-key" in calls["url"]
    assert calls["headers"] == {}
