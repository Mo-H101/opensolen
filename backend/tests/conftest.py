from __future__ import annotations

from pathlib import Path
import pytest

from app.core.config import settings
from app.core.ipc import ipc_state
from app.database.init_db import init_db
from app.services.auth import active_remote_streams, login_rate_limiter
from app.services.knowledge.vector_store import reset_vector_store
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mcp.policy import approval_broker
from app.services.memory_engine import memory_engine
from app.services import terminal_tool


@pytest.fixture(autouse=True)
def isolated_opensolen_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Isolate every test to a fresh temporary directory for SQLite, Native Memory,
    File Vault uploads, and ChromaDB so real `D:\\Projects\\OpenSolen\\data\\` is
    never read or modified.
    """
    db_file = tmp_path / "opensolen_test.db"
    memory_dir = tmp_path / "memories"
    memory_index_file = tmp_path / "memory_index.db"
    uploads_dir = tmp_path / "uploads"
    vector_dir = tmp_path / "vector_db"
    workspace_dir = tmp_path / "workspace"
    workspace_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "opensolen_data_dir", str(tmp_path))
    monkeypatch.setattr(settings, "opensolen_vault_path", str(tmp_path / "secrets.vault"))
    monkeypatch.setattr(settings, "opensolen_db_path", str(db_file))
    monkeypatch.setattr(settings, "opensolen_memories_dir", str(memory_dir))
    monkeypatch.setattr(settings, "memories_dir", str(memory_dir))
    monkeypatch.setattr(settings, "memory_index_db_path", str(memory_index_file))
    monkeypatch.setattr(settings, "memory_vector_enabled", False)
    monkeypatch.setattr(settings, "memory_watcher_enabled", False)
    monkeypatch.setattr(settings, "basic_memory_dir", str(memory_dir))
    monkeypatch.setattr(settings, "opensolen_uploads_dir", str(uploads_dir))
    monkeypatch.setattr(settings, "opensolen_vector_db_dir", str(vector_dir))
    monkeypatch.setattr(settings, "opensolen_workspace_dir", str(workspace_dir))
    monkeypatch.setattr(settings, "opensolen_access_passphrase_hash", "")
    monkeypatch.setattr(settings, "opensolen_access_token", "")
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", True)
    monkeypatch.setattr(settings, "opensolen_tailscale_hostname", "")
    monkeypatch.setattr(settings, "opensolen_lan_host", "")
    monkeypatch.setattr(settings, "opensolen_allowed_hosts", "")
    monkeypatch.setattr(settings, "opensolen_trust_proxy_headers", False)
    monkeypatch.setattr(settings, "opensolen_serve_frontend", False)
    monkeypatch.setattr(settings, "terminal_isolation_mode", "local")
    monkeypatch.setattr(settings, "terminal_docker_image", "python:3.12-slim")
    monkeypatch.setattr(settings, "terminal_docker_network", "none")
    monkeypatch.setattr(settings, "terminal_docker_memory", "512m")
    monkeypatch.setattr(settings, "terminal_docker_cpus", 1.0)
    monkeypatch.setattr(settings, "terminal_docker_pids_limit", 64)
    monkeypatch.setattr(settings, "terminal_wsl_distro", "")

    async def _no_docker() -> bool:
        return False

    async def _no_wsl() -> bool:
        return False

    # Guarantee zero live Docker daemon or WSL2 invocations across all pytest runs
    monkeypatch.setattr(terminal_tool, "_probe_docker_available", _no_docker)
    monkeypatch.setattr(terminal_tool, "_probe_wsl_available", _no_wsl)
    terminal_tool.reset_terminal_isolation_cache()

    ipc_state.reset()
    active_remote_streams.reset()
    login_rate_limiter.reset()
    freellmapi_client.reset_model_catalog_cache()
    reset_vector_store()
    memory_engine.reset()
    approval_broker._pending.clear()
    init_db()

    yield tmp_path

    ipc_state.reset()
    active_remote_streams.reset()
    terminal_tool.reset_terminal_isolation_cache()
    login_rate_limiter.reset()
    freellmapi_client.reset_model_catalog_cache()
    approval_broker._pending.clear()
    memory_engine.reset()
    reset_vector_store()
