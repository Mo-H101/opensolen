"""Permanent tests for Task N fixes:
- GET /api/tools/servers dynamically reflects updated workspace_dir live after PATCH /api/settings
- PATCH /api/settings persists recent_workspace_folders (deduplicated, newest first, capped at 6)
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import app
from app.services.mcp.manager import mcp_manager
from app.services.settings_store import SettingsStore


def test_tools_servers_reflects_live_workspace_dir_after_patch_settings(tmp_path: Path) -> None:
    """GET /api/tools/servers must dynamically compute the Filesystem (Workspace) description from live settings.workspace_path."""
    ws_a = (tmp_path / "alpha_workspace").resolve()
    ws_b = (tmp_path / "beta_workspace").resolve()
    ws_a.mkdir(parents=True, exist_ok=True)
    ws_b.mkdir(parents=True, exist_ok=True)

    isolated_store = SettingsStore(settings_path=tmp_path / "settings.json")
    orig_ws = settings.opensolen_workspace_dir

    try:
        with (
            patch("app.api.settings.settings_store", isolated_store),
            patch.object(mcp_manager, "reconnect_server", new=AsyncMock(return_value={"id": "filesystem", "connected": True})),
        ):
            client = TestClient(app)

            patch_a = client.patch("/api/settings", json={"general": {"workspace_dir": str(ws_a)}})
            assert patch_a.status_code == 200, patch_a.text
            assert patch_a.json()["settings"]["general"]["workspace_dir"] == str(ws_a)

            servers_a = client.get("/api/tools/servers")
            assert servers_a.status_code == 200, servers_a.text
            fs_a = next(s for s in servers_a.json()["servers"] if s["id"] == "filesystem")
            assert str(ws_a) in fs_a["description"]
            assert fs_a.get("workspace_path") == str(ws_a)

            patch_b = client.patch("/api/settings", json={"general": {"workspace_dir": str(ws_b)}})
            assert patch_b.status_code == 200, patch_b.text
            recent = patch_b.json()["settings"]["general"]["recent_workspace_folders"]
            assert recent[0] == str(ws_b)
            assert str(ws_a) in recent

            servers_b = client.get("/api/tools/servers")
            assert servers_b.status_code == 200, servers_b.text
            fs_b = next(s for s in servers_b.json()["servers"] if s["id"] == "filesystem")
            assert str(ws_b) in fs_b["description"]
            assert str(ws_a) not in fs_b["description"]
            assert fs_b.get("workspace_path") == str(ws_b)
    finally:
        settings.opensolen_workspace_dir = orig_ws


def test_recent_workspace_folders_capped_at_six_unique_entries(tmp_path: Path) -> None:
    isolated_store = SettingsStore(settings_path=tmp_path / "settings.json")
    orig_ws = settings.opensolen_workspace_dir

    try:
        with (
            patch("app.api.settings.settings_store", isolated_store),
            patch.object(mcp_manager, "reconnect_server", new=AsyncMock(return_value={"id": "filesystem", "connected": True})),
        ):
            client = TestClient(app)
            created_dirs: list[str] = []
            for idx in range(8):
                folder = (tmp_path / f"ws_{idx}").resolve()
                folder.mkdir(parents=True, exist_ok=True)
                created_dirs.append(str(folder))
                res = client.patch("/api/settings", json={"general": {"workspace_dir": str(folder)}})
                assert res.status_code == 200

            final_settings = client.get("/api/settings").json()
            recent = final_settings["general"]["recent_workspace_folders"]
            assert len(recent) <= 6
            assert recent[0] == created_dirs[-1]
    finally:
        settings.opensolen_workspace_dir = orig_ws
