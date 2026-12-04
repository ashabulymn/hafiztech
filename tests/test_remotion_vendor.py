"""Vendor Remotion + font kanon (4 Des 2026).

Proyek Remotion di-vendor ke image (remotion-domang/) + font kanon
Fredoka/Baloo 2, dan endpoint GET /api/tools/{id}/check untuk Remotion
kini menjalankan render still NYATA 1 frame KaraokeShort — bukan sekadar
Node terpasang. Tes render BERAT tidak dijalankan di pytest (mock
subprocess); render nyata dibuktikan via check endpoint live.
"""
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

import app.karaoke as karaoke_mod
from app.db import connect
from conftest import second_user

REPO = Path(__file__).resolve().parent.parent
VENDORED = REPO / "remotion-domang"


# ---------------------------------------------------------------- file vendor
def test_vendored_project_files_exist():
    for rel in ("src/index.tsx", "src/Root.tsx", "src/KaraokeShort.tsx",
                "package.json", "package-lock.json", "remotion.config.ts",
                "tsconfig.json"):
        assert (VENDORED / rel).is_file(), rel
    fonts = sorted(p.name for p in (VENDORED / "fonts").glob("*.ttf"))
    assert fonts == ["Baloo2-Bold.ttf", "Baloo2-ExtraBold.ttf",
                     "Baloo2-Regular.ttf", "Fredoka-Bold.ttf",
                     "Fredoka-SemiBold.ttf"], fonts
    assert not (VENDORED / "node_modules").exists()


def test_karaoke_short_registered_in_root():
    root = (VENDORED / "src" / "Root.tsx").read_text(encoding="utf-8")
    assert 'id="KaraokeShort"' in root
    assert "calculateMetadata" in root
    assert "durationSec" in root


def test_karaoke_short_style_markers():
    src = (VENDORED / "src" / "KaraokeShort.tsx").read_text(encoding="utf-8")
    assert "'Baloo 2'" in src
    # 5 Des 2026 — long-form: font diskala dari props.width; 48px adalah
    # ukuran DASAR di lebar 720 (vertikal), maks 72px di layar lebar.
    assert "48 * (w / 720)" in src
    assert "Math.min(72," in src
    assert "#E63946" in src
    assert "buildKaraokeLines" in src


def test_remotion_config_resolves_chromium_dynamically():
    cfg = (VENDORED / "remotion.config.ts").read_text(encoding="utf-8")
    assert "setBrowserExecutable" in cfg
    assert "setChromiumExecutable" not in cfg  # bukan API Remotion 4
    assert "chrome-linux64" in cfg and "chrome-linux" in cfg
    assert "PLAYWRIGHT_BROWSERS_PATH" in cfg


def test_render_command_has_alpha_flags():
    src = (REPO / "app" / "karaoke.py").read_text(encoding="utf-8")
    assert '"--image-format", "png"' in src
    assert '"--prores-profile", "4444"' in src


# ------------------------------------------------------- check_remotion_render
class _P:
    def __init__(self, rc, out, err=""):
        self.returncode = rc
        self.stdout = out
        self.stderr = err


def _make_project(tmp_path):
    proj = tmp_path / "proj"
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "index.tsx").write_text("export {};\n", encoding="utf-8")
    (proj / "package.json").write_text('{"name": "remotion"}\n', encoding="utf-8")
    return proj


def _fake_run_factory(monkeypatch, npx_rc=0, fonts=True):
    real_run = subprocess.run

    def fake_run(cmd, **kw):
        if cmd[0] == "fc-list":
            if fonts:
                return _P(0, "/usr/share/fonts/Fredoka-Bold.ttf: Fredoka:style=Bold\n"
                              "/usr/share/fonts/Baloo2-Regular.ttf: Baloo 2:style=Regular\n")
            return _P(0, "/usr/share/fonts/DejaVuSans.ttf: DejaVu Sans:style=Book\n")
        if cmd[0] == "npx":
            if npx_rc != 0:
                return _P(1, "", "Error: render gagal (mock)")
            Path(cmd[5]).write_bytes(b"\x89PNG" + b"\x00" * 100)
            return _P(0, "Rendered 1/1\n")
        return real_run(cmd, **kw)

    monkeypatch.setattr(subprocess, "run", fake_run)


def test_check_remotion_render_success_mocked(tmp_path, monkeypatch):
    proj = _make_project(tmp_path)
    monkeypatch.setattr(karaoke_mod, "REMOTION_PROJECT_DIR", str(proj))
    _fake_run_factory(monkeypatch)
    ok, detail = karaoke_mod.check_remotion_render(timeout=60)
    assert ok is True, detail
    assert "berhasil" in detail and "Fredoka" in detail


def test_check_remotion_render_no_project(tmp_path, monkeypatch):
    monkeypatch.setattr(karaoke_mod, "REMOTION_PROJECT_DIR",
                        str(tmp_path / "kosong"))
    _fake_run_factory(monkeypatch)
    ok, detail = karaoke_mod.check_remotion_render(timeout=60)
    assert ok is False
    assert "belum terpasang" in detail


def test_check_remotion_render_fonts_missing(tmp_path, monkeypatch):
    proj = _make_project(tmp_path)
    monkeypatch.setattr(karaoke_mod, "REMOTION_PROJECT_DIR", str(proj))
    _fake_run_factory(monkeypatch, fonts=False)
    ok, detail = karaoke_mod.check_remotion_render(timeout=60)
    assert ok is False
    assert "font kanon" in detail


def test_check_remotion_render_npx_fails(tmp_path, monkeypatch):
    proj = _make_project(tmp_path)
    monkeypatch.setattr(karaoke_mod, "REMOTION_PROJECT_DIR", str(proj))
    _fake_run_factory(monkeypatch, npx_rc=1)
    ok, detail = karaoke_mod.check_remotion_render(timeout=60)
    assert ok is False
    assert "gagal" in detail


# ------------------------------------------------------------- endpoint check
def test_remotion_check_endpoint_runs_real_render_check(client, owner, monkeypatch):
    """Endpoint memanggil check_remotion_render (mock di level itu) +
    node --version; hasil jujur diteruskan."""
    import app.karaoke as k_mod

    real_run = subprocess.run

    def fake_run(cmd, **kw):
        if cmd[0] == "node":
            return _P(0, "v20.20.2\n")
        return real_run(cmd, **kw)

    monkeypatch.setattr(subprocess, "run", fake_run)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO tools (account_id, name, kind, status, detail, created_at) "
            "VALUES (?, 'Remotion', 'video', 'available', '', ?)",
            (1, datetime.now(timezone.utc).isoformat()))
        tid = cur.lastrowid
    monkeypatch.setattr(
        k_mod, "check_remotion_render",
        lambda timeout=300: (True, "render still KaraokeShort 1 frame berhasil dalam 12 dtk"))
    r = client.get(f"/api/tools/{tid}/check", headers=owner)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["available"] is True and d["version"] == "v20.20.2"
    assert "berhasil" in d["detail"]
    monkeypatch.setattr(
        k_mod, "check_remotion_render",
        lambda timeout=300: (False, "proyek Remotion belum terpasang"))
    r = client.get(f"/api/tools/{tid}/check", headers=owner)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["available"] is False
    assert "belum terpasang" in d["detail"]
    # Akun lain -> 404.
    u = second_user(client, owner, email="remotion-other@test.id")
    r = client.get(f"/api/tools/{tid}/check", headers=u)
    assert r.status_code == 404
