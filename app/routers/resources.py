"""Connections, Providers (+Router), Bibles, Templates, Skills & Tools."""
import json
from datetime import datetime, timedelta

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..auth import CurrentAccount, mask_secret
from ..db import PLATFORMS, PROVIDER_TYPES, connect, now_iso, row_to_dict, utcnow
from ..services import build_prompt, learn_rule, qc_check, router_pick

router = APIRouter(prefix="/api", tags=["resources"])

PLATFORM_URLS = {
    "fb": "https://www.facebook.com", "ig": "https://www.instagram.com",
    "x": "https://x.com", "pinterest": "https://www.pinterest.com",
    "thread": "https://www.threads.net", "youtube": "https://studio.youtube.com",
    "shopee": "https://shopee.co.id", "tiktok": "https://www.tiktok.com",
    "github": "https://github.com", "email": "https://mail.google.com",
    "gdrive": "https://drive.google.com", "calendar": "https://calendar.google.com",
}


def _days_left(expires_at):
    if not expires_at:
        return None
    try:
        d = datetime.fromisoformat(expires_at)
        return (d.date() - utcnow().date()).days
    except Exception:
        return None


def _conn_view(row: dict) -> dict:
    row = dict(row)
    row["api_key_masked"] = mask_secret(row.pop("api_key", None))
    row["days_left"] = _days_left(row.get("expires_at"))
    row["health"] = (
        "expiring" if row["days_left"] is not None and row["days_left"] <= 3
        else ("expired" if row["days_left"] is not None and row["days_left"] < 0 else "ok")
    )
    return row


# ---------------------------------------------------------------- connections
@router.get("/connections/platforms")
def list_platforms(account: dict = CurrentAccount):
    with connect() as conn:
        counts = {r["platform"]: r["n"] for r in conn.execute(
            "SELECT platform, COUNT(*) n FROM connections WHERE account_id = ? GROUP BY platform",
            (account["id"],)).fetchall()}
    return {"platforms": [
        {"key": key, "label": label, "connected": counts.get(key, 0),
         "open_url": PLATFORM_URLS.get(key, "")}
        for key, label in PLATFORMS]}


@router.get("/connections")
def list_connections(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM connections WHERE account_id = ? ORDER BY platform, id",
            (account["id"],)).fetchall()]
    return {"connections": [_conn_view(r) for r in rows]}


class ConnectionIn(BaseModel):
    platform: str
    account_name: str
    api_key: str | None = None
    auth_method: str = "api"


@router.post("/connections")
def add_connection(body: ConnectionIn, account: dict = CurrentAccount):
    """Add account: (1) login in internal browser, or (2) write + submit API
    (fields: account name + API)."""
    if body.platform not in [p[0] for p in PLATFORMS]:
        raise HTTPException(status_code=400, detail="Platform tidak dikenal")
    if body.auth_method == "api" and not body.api_key:
        raise HTTPException(status_code=400, detail="API key wajib diisi untuk cara submit API")
    expires = (utcnow() + timedelta(days=90)).isoformat()
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO connections (account_id, platform, account_name, api_key, auth_method, status, expires_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'connected', ?, ?)",
            (account["id"], body.platform, body.account_name, body.api_key,
             body.auth_method, expires, now_iso()),
        )
        row = row_to_dict(conn.execute(
            "SELECT * FROM connections WHERE id = ?", (cur.lastrowid,)).fetchone())
    return _conn_view(row)


@router.post("/connections/{conn_id}/reauth")
def reauth_connection(conn_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM connections WHERE id = ? AND account_id = ?",
            (conn_id, account["id"])).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
        expires = (utcnow() + timedelta(days=90)).isoformat()
        conn.execute(
            "UPDATE connections SET status = 'connected', expires_at = ? WHERE id = ?",
            (expires, conn_id))
        row["status"] = "connected"
        row["expires_at"] = expires
    return _conn_view(row)


@router.delete("/connections/{conn_id}")
def delete_connection(conn_id: int, confirm: bool = False, account: dict = CurrentAccount):
    """Delete account — DOUBLE confirmation required."""
    if not confirm:
        return {"requires_double_confirm": True,
                "message": "Hapus akun memerlukan konfirmasi ganda. Kirim lagi dengan confirm=true."}
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM connections WHERE id = ? AND account_id = ?",
            (conn_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
        conn.execute("DELETE FROM connections WHERE id = ?", (conn_id,))
    return {"deleted": conn_id}


@router.get("/connections/{conn_id}/open")
def open_connection(conn_id: int, account: dict = CurrentAccount):
    """'Open account' button: open the platform in the internal browser."""
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM connections WHERE id = ? AND account_id = ?",
            (conn_id, account["id"])).fetchone())
    if not row:
        raise HTTPException(status_code=404, detail="Koneksi tidak ditemukan")
    return {"platform": row["platform"], "account_name": row["account_name"],
            "open_url": PLATFORM_URLS.get(row["platform"], ""),
            "browser": "internal"}


# ---------------------------------------------------------------- providers
@router.get("/providers/types")
def provider_types():
    return {"types": [
        {"type": k, "label": v["label"], "base_url": v["base_url"],
         "models": [{"model": m, "modality": mod} for m, mod in v["models"]]}
        for k, v in PROVIDER_TYPES.items()]}


@router.get("/providers")
def list_providers(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM providers WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
        for r in rows:
            r["api_key_masked"] = mask_secret(r.pop("api_key", None))
            r["models"] = [dict(m) for m in conn.execute(
                "SELECT * FROM provider_models WHERE provider_id = ? ORDER BY id", (r["id"],)).fetchall()]
    return {"providers": rows}


class ProviderIn(BaseModel):
    type: str
    name: str
    base_url: str | None = None
    api_key: str | None = None
    auth_type: str = "api_key"
    # Extra models at creation: comma-separated string ("a, b") or list.
    # Added on top of the type's defaults, duplicates skipped.
    models: str | list[str] | None = None
    models_modality: str = "chat"


def parse_models(value: str | list[str] | None) -> list[str]:
    """Split comma-separated models (or a list) into clean unique names."""
    if value is None:
        return []
    items = value.split(",") if isinstance(value, str) else value
    out: list[str] = []
    for item in items:
        name = str(item).strip()
        if name and name not in out:
            out.append(name)
    return out


@router.post("/providers")
def add_provider(body: ProviderIn, account: dict = CurrentAccount):
    """Add provider. type=openai with a custom base_url covers muse2api
    (OpenAI-compatible endpoint) — muse2api is not a separate provider type."""
    if body.type not in PROVIDER_TYPES:
        raise HTTPException(status_code=400, detail="Tipe provider tidak dikenal")
    if body.models_modality not in ("chat", "image", "video"):
        raise HTTPException(status_code=400, detail="Modality tidak dikenal")
    extra_models = parse_models(body.models)
    base_url = (body.base_url or PROVIDER_TYPES[body.type]["base_url"]).rstrip("/")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO providers (account_id, type, name, base_url, api_key, auth_type, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (account["id"], body.type, body.name, base_url, body.api_key, body.auth_type, now_iso()),
        )
        pid = cur.lastrowid
        # NO automatic models (blueprint §9 amendment 2 Des 2026): a new
        # provider starts with zero models — only the models the user typed
        # in the Models field (comma-separated) are registered.
        existing: set[str] = set()
        added = 0
        for model in extra_models:
            if model in existing:
                continue
            conn.execute(
                "INSERT INTO provider_models (provider_id, model, modality) VALUES (?, ?, ?)",
                (pid, model, body.models_modality))
            existing.add(model)
            added += 1
        row = row_to_dict(conn.execute("SELECT * FROM providers WHERE id = ?", (pid,)).fetchone())
    row["api_key_masked"] = mask_secret(row.pop("api_key", None))
    row["models_added"] = added
    return row


@router.put("/providers/{provider_id}")
def update_provider(provider_id: int, body: ProviderIn, account: dict = CurrentAccount):
    """Edit provider. Blank api_key keeps the stored key; blank base_url
    keeps the stored URL (it is NOT reset to the type default)."""
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        base_url = (body.base_url or row["base_url"]
                    or PROVIDER_TYPES[body.type]["base_url"]).rstrip("/")
        api_key = body.api_key if body.api_key else row["api_key"]
        conn.execute(
            "UPDATE providers SET name = ?, base_url = ?, api_key = ?, auth_type = ? WHERE id = ?",
            (body.name or row["name"], base_url, api_key,
             body.auth_type or row["auth_type"], provider_id))
    return {"updated": provider_id}


@router.delete("/providers/{provider_id}")
def delete_provider(provider_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        conn.execute("DELETE FROM providers WHERE id = ?", (provider_id,))
    return {"deleted": provider_id}


@router.get("/providers/{provider_id}/models")
def list_provider_models(provider_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        prov = conn.execute(
            "SELECT id FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone()
        if not prov:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM provider_models WHERE provider_id = ? ORDER BY id", (provider_id,)).fetchall()]
    return {"models": rows}


class ModelIn(BaseModel):
    model: str
    modality: str = "chat"


@router.post("/providers/{provider_id}/models")
def add_provider_model(provider_id: int, body: ModelIn, account: dict = CurrentAccount):
    with connect() as conn:
        prov = conn.execute(
            "SELECT id FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone()
        if not prov:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        cur = conn.execute(
            "INSERT INTO provider_models (provider_id, model, modality) VALUES (?, ?, ?)",
            (provider_id, body.model, body.modality))
    return {"id": cur.lastrowid, "model": body.model, "modality": body.modality}


@router.delete("/providers/{provider_id}/models/{model_id}")
def delete_provider_model(provider_id: int, model_id: int, account: dict = CurrentAccount):
    """Delete one model from a provider (2 Des 2026: model tidak bisa
    dihapus sama sekali — baris tes gpt-4o nyangkut di provider akhi)."""
    with connect() as conn:
        prov = conn.execute(
            "SELECT id FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone()
        if not prov:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        cur = conn.execute(
            "DELETE FROM provider_models WHERE id = ? AND provider_id = ?",
            (model_id, provider_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Model tidak ditemukan")
    return {"deleted": model_id}


def _extract_model_ids(payload) -> list[str]:
    """Collect model ids from a provider /models response.

    OpenAI-style: {"data": [{"id": "..."}]}. Gemini-style:
    {"models": [{"name": "models/..."}]}. Anything else: best effort.
    """
    ids: list[str] = []
    if not isinstance(payload, dict):
        return ids
    for key in ("data", "models"):
        items = payload.get(key)
        if isinstance(items, list):
            for item in items:
                if isinstance(item, dict):
                    v = item.get("id") or item.get("name")
                    if isinstance(v, str) and v:
                        ids.append(v.split("/")[-1])
                elif isinstance(item, str) and item:
                    ids.append(item.split("/")[-1])
    return ids


@router.post("/providers/{provider_id}/test-model")
def test_provider_model(provider_id: int, body: ModelIn, account: dict = CurrentAccount):
    """Really test a model: probe the provider's /models list with the
    stored key and check THIS model is in it. No key -> honest
    'not_configured'. A model name that is not registered is still
    testable (no 404) — registration only controls last_test_* recording."""
    with connect() as conn:
        prov = row_to_dict(conn.execute(
            "SELECT * FROM providers WHERE id = ? AND account_id = ?",
            (provider_id, account["id"])).fetchone())
        if not prov:
            raise HTTPException(status_code=404, detail="Provider tidak ditemukan")
        if not prov.get("api_key"):
            return {"model": body.model, "usable": False, "reason": "not_configured",
                    "message": "API key belum diisi — isi API Key provider dulu, lalu Test."}
        model_row = row_to_dict(conn.execute(
            "SELECT * FROM provider_models WHERE provider_id = ? AND model = ?",
            (provider_id, body.model)).fetchone())
        url = prov["base_url"].rstrip("/") + "/models"
        headers = {"Authorization": f"Bearer {prov['api_key']}"}
        if prov["type"] == "gemini":
            url = prov["base_url"].rstrip("/") + "/models?key=" + prov["api_key"]
            headers = {}
        ok, reason, detail = False, "probe_failed", ""
        try:
            resp = httpx.get(url, headers=headers, timeout=10)
            if resp.status_code != 200:
                detail = f"HTTP {resp.status_code}"
            else:
                try:
                    listed = _extract_model_ids(resp.json())
                except Exception:
                    listed = []
                detail = f"HTTP 200, {len(listed)} model di provider"
                if body.model in listed:
                    ok, reason = True, "ok"
                else:
                    reason = "model_not_found"
                    detail += f" — {body.model} tidak ada di daftar"
        except Exception as e:
            detail = str(e)[:200]
        if model_row:
            conn.execute(
                "UPDATE provider_models SET last_test_at = ?, last_test_ok = ? WHERE id = ?",
                (now_iso(), 1 if ok else 0, model_row["id"]))
    return {"model": body.model, "usable": ok, "reason": reason, "detail": detail}


@router.get("/providers/router/settings")
def get_router_settings(account: dict = CurrentAccount):
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM router_settings WHERE account_id = ?", (account["id"],)).fetchone())
    return row or {"auto": True, "chat_model_id": None, "image_model_id": None, "video_model_id": None}


class RouterSettingsIn(BaseModel):
    auto: bool = True
    chat_model_id: int | None = None
    image_model_id: int | None = None
    video_model_id: int | None = None


@router.post("/providers/router/settings")
def set_router_settings(body: RouterSettingsIn, account: dict = CurrentAccount):
    with connect() as conn:
        conn.execute(
            "INSERT INTO router_settings (account_id, auto, chat_model_id, image_model_id, video_model_id, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(account_id) DO UPDATE SET "
            "auto = excluded.auto, chat_model_id = excluded.chat_model_id, "
            "image_model_id = excluded.image_model_id, video_model_id = excluded.video_model_id, "
            "updated_at = excluded.updated_at",
            (account["id"], 1 if body.auto else 0, body.chat_model_id,
             body.image_model_id, body.video_model_id, now_iso()),
        )
    return {"ok": True}


@router.get("/providers/router/pick")
def router_pick_endpoint(modality: str = "chat", account: dict = CurrentAccount):
    return router_pick(account["id"], modality)


class RouterFailureIn(BaseModel):
    modality: str
    model: str
    error: str


@router.post("/providers/router/report-failure")
def router_report_failure(body: RouterFailureIn, account: dict = CurrentAccount):
    """Router failure -> NOTIFICATION so the user can change the model
    (never a silent automatic switch)."""
    from ..services import inbox_message
    inbox_message(account["id"], None, "urgent",
                  f"Router: model '{body.model}' ({body.modality}) gagal — {body.error}. "
                  "Silakan ubah model di Provider.")
    return {"notified": True,
            "message": "Notifikasi dikirim — silakan ubah model di Provider."}

# ---------------------------------------------------------------- bibles
@router.get("/bibles")
def list_bibles(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM bibles WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
        for r in rows:
            r["rules"] = conn.execute(
                "SELECT COUNT(*) FROM bible_rules WHERE bible_id = ? AND status = 'active'",
                (r["id"],)).fetchone()[0]
            r["conflicts"] = conn.execute(
                "SELECT COUNT(*) FROM bible_rules WHERE bible_id = ? AND status = 'conflicted'",
                (r["id"],)).fetchone()[0]
            r["projects"] = [dict(x) for x in conn.execute(
                "SELECT p.id, p.name FROM projects p JOIN bible_assignments a ON a.project_id = p.id "
                "WHERE a.bible_id = ?", (r["id"],)).fetchall()]
    return {"bibles": rows}


class BibleIn(BaseModel):
    name: str
    kind: str = "character"
    description: str = ""


@router.post("/bibles")
def create_bible(body: BibleIn, account: dict = CurrentAccount):
    if body.kind not in ("character", "world"):
        raise HTTPException(status_code=400, detail="kind harus 'character' atau 'world'")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO bibles (account_id, name, kind, description, created_at) VALUES (?, ?, ?, ?, ?)",
            (account["id"], body.name, body.kind, body.description, now_iso()),
        )
        bid = cur.lastrowid
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bid, now_iso(), "created", f"Bible '{body.name}' dibuat ({body.kind}).", "manual"),
        )
    return {"id": bid, "name": body.name, "kind": body.kind}


@router.get("/bibles/{bible_id}")
def get_bible(bible_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        bible = row_to_dict(conn.execute(
            "SELECT * FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone())
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        bible["rules"] = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_rules WHERE bible_id = ? ORDER BY id", (bible_id,)).fetchall()]
        bible["timeline"] = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_timeline WHERE bible_id = ? ORDER BY id DESC LIMIT 50", (bible_id,)).fetchall()]
    return bible


@router.put("/bibles/{bible_id}")
def update_bible(bible_id: int, body: BibleIn, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        conn.execute("UPDATE bibles SET name = ?, kind = ?, description = ? WHERE id = ?",
                     (body.name, body.kind, body.description, bible_id))
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bible_id, now_iso(), "edited", f"Bible diubah: {body.name}.", "manual"))
    return {"updated": bible_id}


@router.delete("/bibles/{bible_id}")
def delete_bible(bible_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        conn.execute("DELETE FROM bibles WHERE id = ?", (bible_id,))
    return {"deleted": bible_id}


class RuleIn(BaseModel):
    text: str
    source: str = "manual"
    must_contain: list | None = None
    must_not_contain: list | None = None


@router.post("/bibles/{bible_id}/rules")
def add_bible_rule(bible_id: int, body: RuleIn, account: dict = CurrentAccount):
    try:
        return learn_rule(account["id"], bible_id, body.text, body.source,
                          body.must_contain, body.must_not_contain)
    except ValueError:
        raise HTTPException(status_code=404, detail="Bible tidak ditemukan")


@router.post("/bibles/{bible_id}/learn")
def learn_bible_rule(bible_id: int, body: RuleIn, account: dict = CurrentAccount):
    """Auto-learn entry point: a rule learned from a request/revision."""
    return add_bible_rule(bible_id, body, account)


@router.post("/bibles/{bible_id}/rules/{rule_id}/resolve")
def resolve_rule_conflict(bible_id: int, rule_id: int, body: dict, account: dict = CurrentAccount):
    """Owner decides a conflict: keep 'new' (the learned rule wins) or 'old'."""
    keep = body.get("keep", "new")
    if keep not in ("new", "old"):
        raise HTTPException(status_code=400, detail="keep harus 'new' atau 'old'")
    with connect() as conn:
        bible = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        rule = row_to_dict(conn.execute(
            "SELECT * FROM bible_rules WHERE id = ? AND bible_id = ?", (rule_id, bible_id)).fetchone())
        if not rule or rule["status"] != "conflicted":
            raise HTTPException(status_code=404, detail="Aturan konflik tidak ditemukan")
        if keep == "new":
            conn.execute("UPDATE bible_rules SET status = 'active' WHERE id = ?", (rule_id,))
            if rule.get("conflict_with"):
                conn.execute("UPDATE bible_rules SET status = 'superseded' WHERE id = ?",
                             (rule["conflict_with"],))
            detail = f"Konflik diselesaikan: aturan baru #{rule_id} menang."
        else:
            conn.execute("UPDATE bible_rules SET status = 'superseded' WHERE id = ?", (rule_id,))
            detail = f"Konflik diselesaikan: aturan lama #{rule['conflict_with']} dipertahankan."
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bible_id, now_iso(), "conflict_resolved", detail, "owner"))
    return {"resolved": rule_id, "keep": keep}


@router.delete("/bibles/{bible_id}/rules/{rule_id}")
def delete_bible_rule(bible_id: int, rule_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        bible = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        conn.execute("DELETE FROM bible_rules WHERE id = ? AND bible_id = ?", (rule_id, bible_id))
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bible_id, now_iso(), "rule_deleted", f"Aturan #{rule_id} dihapus.", "owner"))
    return {"deleted": rule_id}


@router.get("/bibles/{bible_id}/timeline")
def bible_timeline(bible_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        bible = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_timeline WHERE bible_id = ? ORDER BY id DESC LIMIT 100",
            (bible_id,)).fetchall()]
    return {"timeline": rows}


@router.get("/bibles/{bible_id}/versions")
def bible_versions(bible_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        bible = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_versions WHERE bible_id = ? ORDER BY version DESC",
            (bible_id,)).fetchall()]
    return {"versions": rows}


@router.post("/bibles/{bible_id}/versions")
def snapshot_bible_version(bible_id: int, account: dict = CurrentAccount):
    """Snapshot the current bible as a new version (old versions kept)."""
    with connect() as conn:
        bible = row_to_dict(conn.execute(
            "SELECT * FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone())
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        rules = [dict(r) for r in conn.execute(
            "SELECT * FROM bible_rules WHERE bible_id = ?", (bible_id,)).fetchall()]
        new_version = bible["version"] + 1
        conn.execute(
            "INSERT INTO bible_versions (bible_id, version, snapshot, created_at) VALUES (?, ?, ?, ?)",
            (bible_id, new_version, json.dumps({"name": bible["name"], "kind": bible["kind"], "rules": rules}), now_iso()))
        conn.execute("UPDATE bibles SET version = ? WHERE id = ?", (new_version, bible_id))
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (bible_id, now_iso(), "version", f"Versi {new_version} disimpan.", "owner"))
    return {"bible_id": bible_id, "version": new_version}


class AssignIn(BaseModel):
    project_id: int


@router.post("/bibles/{bible_id}/assign")
def assign_bible(bible_id: int, body: AssignIn, account: dict = CurrentAccount):
    with connect() as conn:
        bible = conn.execute(
            "SELECT id FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone()
        project = conn.execute(
            "SELECT id FROM projects WHERE id = ? AND account_id = ?", (body.project_id, account["id"])).fetchone()
        if not bible or not project:
            raise HTTPException(status_code=404, detail="Bible atau project tidak ditemukan")
        conn.execute(
            "INSERT OR IGNORE INTO bible_assignments (bible_id, project_id) VALUES (?, ?)",
            (bible_id, body.project_id))
    return {"assigned": True, "bible_id": bible_id, "project_id": body.project_id}


@router.delete("/bibles/{bible_id}/assign/{project_id}")
def unassign_bible(bible_id: int, project_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        conn.execute("DELETE FROM bible_assignments WHERE bible_id = ? AND project_id = ?",
                     (bible_id, project_id))
    return {"unassigned": True}


class DuplicateBibleIn(BaseModel):
    name: str
    tweaks: str = ""


@router.post("/bibles/{bible_id}/duplicate")
def duplicate_bible(bible_id: int, body: DuplicateBibleIn, account: dict = CurrentAccount):
    """Duplicate a bible (e.g. via chatroom: 'salin Domang, ganti warna topi')."""
    with connect() as conn:
        bible = row_to_dict(conn.execute(
            "SELECT * FROM bibles WHERE id = ? AND account_id = ?", (bible_id, account["id"])).fetchone())
        if not bible:
            raise HTTPException(status_code=404, detail="Bible tidak ditemukan")
        cur = conn.execute(
            "INSERT INTO bibles (account_id, name, kind, description, created_at) VALUES (?, ?, ?, ?, ?)",
            (account["id"], body.name, bible["kind"],
             (bible.get("description") or "") + (f" | Duplikat dari {bible['name']}: {body.tweaks}" if body.tweaks else ""),
             now_iso()))
        new_id = cur.lastrowid
        rules = conn.execute(
            "SELECT text, source, must_contain, must_not_contain FROM bible_rules "
            "WHERE bible_id = ? AND status = 'active'", (bible_id,)).fetchall()
        for r in rules:
            conn.execute(
                "INSERT INTO bible_rules (bible_id, text, source, status, must_contain, must_not_contain, created_at) "
                "VALUES (?, ?, ?, 'active', ?, ?, ?)",
                (new_id, r["text"], "duplicate", r["must_contain"], r["must_not_contain"], now_iso()))
        if body.tweaks:
            conn.execute(
                "INSERT INTO bible_rules (bible_id, text, source, status, created_at) VALUES (?, ?, ?, 'active', ?)",
                (new_id, body.tweaks, "duplicate-tweak", now_iso()))
        conn.execute(
            "INSERT INTO bible_timeline (bible_id, at, event, detail, source) VALUES (?, ?, ?, ?, ?)",
            (new_id, now_iso(), "created", f"Duplikat dari bible '{bible['name']}'.", "duplicate"))
    return {"id": new_id, "name": body.name, "from_bible": bible_id}


# ---------------------------------------------------------------- wrapper
class BuildPromptIn(BaseModel):
    project_id: int
    task: str
    prompt: str


@router.post("/wrapper/build-prompt")
def wrapper_build_prompt(body: BuildPromptIn, account: dict = CurrentAccount):
    with connect() as conn:
        project = conn.execute(
            "SELECT id FROM projects WHERE id = ? AND account_id = ?",
            (body.project_id, account["id"])).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Project tidak ditemukan")
    return build_prompt(body.project_id, body.task, body.prompt)


class QcIn(BaseModel):
    project_id: int
    draft: str
    revision: int = 0


@router.post("/wrapper/qc")
def wrapper_qc(body: QcIn, account: dict = CurrentAccount):
    with connect() as conn:
        project = conn.execute(
            "SELECT id FROM projects WHERE id = ? AND account_id = ?",
            (body.project_id, account["id"])).fetchone()
        if not project:
            raise HTTPException(status_code=404, detail="Project tidak ditemukan")
    return qc_check(body.project_id, body.draft, body.revision)


# ---------------------------------------------------------------- templates
@router.get("/templates")
def list_templates(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM templates WHERE account_id = ? OR account_id = 0 ORDER BY id",
            (account["id"],)).fetchall()]
        for r in rows:
            r["structure"] = json.loads(r["structure"])
    return {"templates": rows}


@router.get("/templates/{template_id}")
def get_template(template_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM templates WHERE id = ? AND (account_id = ? OR account_id = 0)",
            (template_id, account["id"])).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="Template tidak ditemukan")
        row["structure"] = json.loads(row["structure"])
    return row


class CreateProjectFromTemplateIn(BaseModel):
    name: str
    description: str = ""


@router.post("/templates/{template_id}/create-project")
def create_project_from_template(template_id: int, body: CreateProjectFromTemplateIn,
                                 account: dict = CurrentAccount):
    from ..routers.projects import create_project_record
    with connect() as conn:
        tpl = row_to_dict(conn.execute(
            "SELECT * FROM templates WHERE id = ? AND (account_id = ? OR account_id = 0)",
            (template_id, account["id"])).fetchone())
        if not tpl:
            raise HTTPException(status_code=404, detail="Template tidak ditemukan")
    project = create_project_record(
        account["id"], body.name, body.description,
        template_id=template_id,
        niche=json.loads(tpl["structure"]).get("niche", ""))
    return project


class LearnTemplateIn(BaseModel):
    project_id: int
    name: str
    category: str
    notes: str = ""


@router.post("/templates/learn-from-project")
def learn_template_from_project(body: LearnTemplateIn, account: dict = CurrentAccount):
    """Build a template from an automation-ready project — via chatroom
    discussion, so nothing is missed. The project must be automation-ready
    (checklist mostly complete)."""
    from ..routers.projects import compute_checklist
    with connect() as conn:
        project = row_to_dict(conn.execute(
            "SELECT * FROM projects WHERE id = ? AND account_id = ?",
            (body.project_id, account["id"])).fetchone())
        if not project:
            raise HTTPException(status_code=404, detail="Project tidak ditemukan")
        checklist = compute_checklist(conn, project)
        done = sum(1 for c in checklist if c["done"])
        if done < 4:
            raise HTTPException(
                status_code=400,
                detail=f"Project belum siap otomatisasi (checklist {done}/{len(checklist)}). "
                       "Template hanya dibuat dari project yang sudah siap otomatisasi.")
        agents = [r["name"] for r in conn.execute(
            "SELECT name FROM agents WHERE project_id = ? AND role = 'agent'", (body.project_id,)).fetchall()]
        tasks = [r["title"] for r in conn.execute(
            "SELECT title FROM tasks WHERE project_id = ?", (body.project_id,)).fetchall()]
        schedules = [dict(r) for r in conn.execute(
            "SELECT name, time, task FROM schedules WHERE project_id = ?", (body.project_id,)).fetchall()]
        structure = {"agents": agents, "tasks": tasks, "schedules": schedules,
                     "niche": project.get("niche", ""), "learned_from": project["name"],
                     "notes": body.notes}
        cur = conn.execute(
            "INSERT INTO templates (account_id, name, category, description, structure, source, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'learned', ?)",
            (account["id"], body.name, body.category,
             f"Dipelajari dari project '{project['name']}' lewat chatroom. {body.notes}",
             json.dumps(structure), now_iso()))
    return {"id": cur.lastrowid, "name": body.name, "source": "learned",
            "checklist": f"{done}/{len(checklist)}"}


@router.delete("/templates/{template_id}")
def delete_template(template_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = row_to_dict(conn.execute(
            "SELECT * FROM templates WHERE id = ? AND account_id = ?",
            (template_id, account["id"])).fetchone())
        if not row:
            raise HTTPException(status_code=404, detail="Template tidak ditemukan atau template bawaan")
        conn.execute("DELETE FROM templates WHERE id = ?", (template_id,))
    return {"deleted": template_id}


# ---------------------------------------------------------------- skills & tools
@router.get("/skills")
def list_skills(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM skills WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
        for r in rows:
            r["steps"] = json.loads(r["steps"])
    return {"skills": rows}


class SkillIn(BaseModel):
    name: str
    description: str = ""
    steps: list = []


@router.post("/skills")
def create_skill(body: SkillIn, account: dict = CurrentAccount):
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO skills (account_id, name, description, steps, created_at) VALUES (?, ?, ?, ?, ?)",
            (account["id"], body.name, body.description, json.dumps(body.steps), now_iso()))
    return {"id": cur.lastrowid, "name": body.name}


@router.delete("/skills/{skill_id}")
def delete_skill(skill_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM skills WHERE id = ? AND account_id = ?", (skill_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Skill tidak ditemukan")
        conn.execute("DELETE FROM skills WHERE id = ?", (skill_id,))
    return {"deleted": skill_id}


@router.get("/tools")
def list_tools(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM tools WHERE account_id = ? ORDER BY id", (account["id"],)).fetchall()]
    return {"tools": rows}


class ToolIn(BaseModel):
    name: str
    kind: str = "other"
    detail: str = ""


@router.post("/tools")
def create_tool(body: ToolIn, account: dict = CurrentAccount):
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO tools (account_id, name, kind, status, detail, created_at) VALUES (?, ?, ?, 'available', ?, ?)",
            (account["id"], body.name, body.kind, body.detail, now_iso()))
    return {"id": cur.lastrowid, "name": body.name}


@router.delete("/tools/{tool_id}")
def delete_tool(tool_id: int, account: dict = CurrentAccount):
    with connect() as conn:
        row = conn.execute(
            "SELECT id FROM tools WHERE id = ? AND account_id = ?", (tool_id, account["id"])).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Tool tidak ditemukan")
        conn.execute("DELETE FROM tools WHERE id = ?", (tool_id,))
    return {"deleted": tool_id}


def _assess_source_risk(source_url: str) -> tuple[str, bool]:
    """Risk disclosure for a skill/tool install link. Returns (note, reachable).
    The system never refuses on its own — it states the risk/problem and
    waits for the user's order."""
    import urllib.parse
    notes = []
    try:
        parsed = urllib.parse.urlparse(source_url)
    except Exception:
        return ("URL tidak bisa diparse.", False)
    if parsed.scheme == "http":
        notes.append("URL memakai http (tidak terenkripsi).")
    if not parsed.netloc:
        notes.append("URL tidak memiliki host yang valid.")
        return ("; ".join(notes), False)
    host = parsed.netloc.split(":")[0]
    if host.replace(".", "").isdigit():
        notes.append("Host adalah alamat IP langsung, bukan domain.")
    if any(w in source_url.lower() for w in ("free-money", "crack", "keygen", "nulled")):
        notes.append("URL mengandung kata yang sering dipakai situs berisiko.")
    reachable = True
    try:
        resp = httpx.head(source_url, timeout=8, follow_redirects=True)
        if resp.status_code >= 400:
            notes.append(f"Sumber mengembalikan HTTP {resp.status_code} (tidak dapat diakses).")
            reachable = False
    except Exception as e:
        notes.append(f"Sumber tidak dapat dijangkau: {e}")
        reachable = False
    if not notes:
        notes.append("Tidak ada risiko terdeteksi dari pemeriksaan dasar.")
    return ("; ".join(notes), reachable)


class InstallIn(BaseModel):
    name: str
    source_url: str
    proceed: bool = False


@router.post("/skills/install")
def install_skill(body: InstallIn, account: dict = CurrentAccount):
    """Install skill/tool via chatroom link. Risk is disclosed; if the source
    cannot be installed the problem is stated. Execution follows the user's
    order — there is no system refusal."""
    risk_note, reachable = _assess_source_risk(body.source_url)
    if not body.proceed:
        return {
            "status": "awaiting_user_order",
            "name": body.name, "source_url": body.source_url,
            "risk_note": risk_note, "reachable": reachable,
            "message": "Risiko di atas disampaikan. Kirim lagi dengan proceed=true untuk memasang, "
                       "atau batalkan — keputusan ada di tangan user.",
        }
    if not reachable:
        with connect() as conn:
            conn.execute(
                "INSERT INTO skill_installs (account_id, name, source_url, risk_note, status, installed_at) "
                "VALUES (?, ?, ?, ?, 'failed', ?)",
                (account["id"], body.name, body.source_url, risk_note, now_iso()))
        return {"status": "cannot_install", "name": body.name,
                "problem": risk_note,
                "message": "Tidak dapat diinstal — masalahnya seperti di atas. Perintah selanjutnya terserah user."}
    with connect() as conn:
        conn.execute(
            "INSERT INTO skill_installs (account_id, name, source_url, risk_note, status, installed_at) "
            "VALUES (?, ?, ?, ?, 'installed', ?)",
            (account["id"], body.name, body.source_url, risk_note, now_iso()))
        conn.execute(
            "INSERT INTO skills (account_id, name, description, steps, source_url, created_at) "
            "VALUES (?, ?, ?, '[]', ?, ?)",
            (account["id"], body.name, f"Dipelajari dari {body.source_url}.", body.source_url, now_iso()))
    return {"status": "installed", "name": body.name, "risk_note": risk_note}


@router.get("/skills/installs")
def list_installs(account: dict = CurrentAccount):
    with connect() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM skill_installs WHERE account_id = ? ORDER BY id DESC",
            (account["id"],)).fetchall()]
    return {"installs": rows}
