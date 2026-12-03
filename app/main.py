"""HAFIZTECH — automation system with wrapper (bible + memory), leader agents,
and per-project automation. Build 3, from scratch, per BLUEPRINT-KESEPAKATAN-2026-12-02.md.

Login: email code + Google OAuth (both degrade gracefully when unconfigured).
No password. Invite-only multi-tenant accounts.
"""
import asyncio
import os

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .db import init_db
from .routers import auth, browser, owner, projects, prompts, resources
from .services import poll_media_jobs, tick_all_automation

app = FastAPI(title="HAFIZTECH", version="3.0.0")

# Initialise schema at import (idempotent) as well as on startup, so the
# app works even when the ASGI lifespan is not run (e.g. TestClient).
init_db()

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")


@app.on_event("startup")
async def startup():
    init_db()
    # Loop leader latar (3 Des 2026): tiap 5 menit tick semua project yang
    # otomatisasinya ON. Dockerfile menjalankan SATU proses uvicorn tanpa
    # --workers, jadi hanya ada satu loop yang berjalan. Matikan dengan
    # env HAFIZTECH_LEADER_LOOP=0.
    if os.environ.get("HAFIZTECH_LEADER_LOOP", "1") != "0":
        asyncio.create_task(_leader_loop())
    # Poller video job chatroom (3 Des 2026): tiap 60 detik. Matikan
    # dengan env HAFIZTECH_MEDIA_POLLER=0.
    if os.environ.get("HAFIZTECH_MEDIA_POLLER", "1") != "0":
        asyncio.create_task(_media_loop())


async def _leader_loop():
    """Background leader loop — never crashes the app: setiap tick
    dibungkus try/except di tick_all_automation dan di sini."""
    while True:
        await asyncio.sleep(300)
        try:
            await asyncio.to_thread(tick_all_automation)
        except Exception:
            pass


async def _media_loop():
    """Background media poller — never crashes the app."""
    while True:
        await asyncio.sleep(60)
        try:
            await asyncio.to_thread(poll_media_jobs)
        except Exception:
            pass


@app.get("/health")
def health():
    return {"status": "ok", "app": "HAFIZTECH", "version": "3.0.0",
            "smtp_configured": settings.smtp_configured,
            "oauth_configured": settings.oauth_configured}


app.include_router(auth.router)
app.include_router(owner.router)
app.include_router(resources.router)
app.include_router(projects.router)
app.include_router(prompts.router)
app.include_router(browser.router)


if os.path.isdir(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    index_path = os.path.join(STATIC_DIR, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return JSONResponse({"app": "HAFIZTECH", "message": "API running — see /health and /docs"})
