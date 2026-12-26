"""Permanent regression tests for Task AE (bundled Node runtime & remote-access bind host reload)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from app.api.network import _build_remote_access_payload
from app.core.config import settings
from app.core.node_runtime import (
    prepend_bundled_node_to_env,
    resolve_node_executable,
    resolve_npx_command,
    resolve_npx_executable,
)
from app.core.vault import SecretsVault
from app.services.mcp.manager import _build_stdio_server_params
from app.services.settings_store import (
    RUNTIME_BIND_FILENAME,
    SettingsStore,
    write_runtime_bind_host,
)


def test_resolve_npx_executable_prefers_bundled_npx_cmd_without_system_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    node_dir = tmp_path / "runtime" / "node"
    node_dir.mkdir(parents=True)
    node_exe = node_dir / "node.exe"
    npx_cmd = node_dir / "npx.cmd"
    node_exe.write_bytes(b"")
    npx_cmd.write_text("@echo off\n", encoding="utf-8")

    monkeypatch.setenv("OPENSOLEN_NODE_BIN", str(node_exe))
    monkeypatch.setenv("PATH", "")

    with patch("app.core.node_runtime.shutil.which", return_value=None):
        assert Path(resolve_node_executable() or "") == node_exe.resolve()
        assert Path(resolve_npx_executable() or "") == npx_cmd.resolve()
        cmd = resolve_npx_command(["--yes", "playwright", "install", "chromium"])
        assert cmd is not None
        assert Path(cmd[0]) == npx_cmd.resolve()
        assert cmd[1] == ["--yes", "playwright", "install", "chromium"]


def test_resolve_npx_executable_falls_back_to_bundled_npx_cli_js_without_system_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    node_dir = tmp_path / "runtime" / "node"
    npx_cli = node_dir / "node_modules" / "npm" / "bin" / "npx-cli.js"
    npx_cli.parent.mkdir(parents=True)
    node_exe = node_dir / "node.exe"
    node_exe.write_bytes(b"")
    npx_cli.write_text("// npx-cli\n", encoding="utf-8")

    monkeypatch.setenv("OPENSOLEN_NODE_BIN", str(node_exe))
    monkeypatch.setenv("PATH", "")

    with patch("app.core.node_runtime.shutil.which", return_value=None):
        assert Path(resolve_npx_executable() or "") == npx_cli.resolve()
        cmd = resolve_npx_command(["-y", "@playwright/mcp@latest"])
        assert cmd is not None
        assert Path(cmd[0]) == node_exe.resolve()
        assert Path(cmd[1][0]) == npx_cli.resolve()
        assert cmd[1][1:] == ["-y", "@playwright/mcp@latest"]

        params = _build_stdio_server_params(
            {
                "command": "npx",
                "args": ["-y", "@playwright/mcp@latest"],
            },
            server_id="playwright",
            base_dir=tmp_path,
            quarantine_downloads_dir=tmp_path / "quarantine",
        )
        assert Path(params.command) == node_exe.resolve()
        assert Path(params.args[0]) == npx_cli.resolve()
        assert str(node_dir.resolve()) in (params.env or {}).get("PATH", "")


def test_prepend_bundled_node_to_env_prepends_without_duplicating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    node_dir = tmp_path / "runtime" / "node"
    node_dir.mkdir(parents=True)
    node_exe = node_dir / "node.exe"
    node_exe.write_bytes(b"")

    monkeypatch.setenv("OPENSOLEN_NODE_BIN", str(node_exe))
    env = {"PATH": r"C:\Windows\System32"}
    prepend_bundled_node_to_env(env)
    assert env["PATH"].startswith(str(node_dir.resolve()))
    # Calling twice does not duplicate the bundled node directory
    first_path = env["PATH"]
    prepend_bundled_node_to_env(env)
    assert env["PATH"] == first_path


@pytest.mark.asyncio
async def test_remote_access_toggle_writes_runtime_bind_json_and_clears_restart_banner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    vault = SecretsVault(vault_path=tmp_path / "secrets.vault")
    store = SettingsStore(settings_path=tmp_path / "settings.json", vault=vault)
    bind_file = tmp_path / RUNTIME_BIND_FILENAME

    monkeypatch.setattr("app.api.network.settings_store", store)
    monkeypatch.setattr(
        "app.api.network._probe_tailscale_status",
        lambda _port: {
            "installed": False,
            "connected": False,
            "ip": None,
            "ip_url": None,
            "dns_name": None,
            "https_url": None,
            "serve_active": False,
        },
    )
    monkeypatch.setattr("app.api.network._detect_lan_ipv4", lambda: "192.168.1.50")
    monkeypatch.delenv("OPENSOLEN_BIND_HOST", raising=False)
    monkeypatch.setattr(settings, "opensolen_host", "127.0.0.1")

    # 1. Toggling remote_access_enabled=True writes {"bind_host": "0.0.0.0"}
    res_on = await store.patch_settings({"privacy": {"remote_access_enabled": True}})
    assert res_on["saved"] is True
    assert bind_file.is_file()
    assert json.loads(bind_file.read_text(encoding="utf-8")) == {"bind_host": "0.0.0.0"}

    # Before restart (still bound to 127.0.0.1): restart_required_for_bind is True
    before_restart = _build_remote_access_payload()
    assert before_restart["remote_access_enabled"] is True
    assert before_restart["active_bind_host"] == "127.0.0.1"
    assert before_restart["restart_required_for_bind"] is True

    # After restart (respawned with OPENSOLEN_BIND_HOST=0.0.0.0 / --host 0.0.0.0): banner clears!
    monkeypatch.setenv("OPENSOLEN_BIND_HOST", "0.0.0.0")
    monkeypatch.setattr(settings, "opensolen_host", "0.0.0.0")
    after_restart = _build_remote_access_payload()
    assert after_restart["remote_access_enabled"] is True
    assert after_restart["bind_host"] == "0.0.0.0"
    assert after_restart["active_bind_host"] == "0.0.0.0"
    assert after_restart["restart_required_for_bind"] is False

    # 2. Toggling remote_access_enabled=False writes {"bind_host": "127.0.0.1"}
    res_off = await store.patch_settings({"privacy": {"remote_access_enabled": False}})
    assert res_off["saved"] is True
    assert json.loads(bind_file.read_text(encoding="utf-8")) == {"bind_host": "127.0.0.1"}

    # Before restart (still bound to 0.0.0.0): restart_required_for_bind is True
    before_disable_restart = _build_remote_access_payload()
    assert before_disable_restart["restart_required_for_bind"] is True

    # After restart back to 127.0.0.1: restart_required_for_bind is False
    monkeypatch.setenv("OPENSOLEN_BIND_HOST", "127.0.0.1")
    monkeypatch.setattr(settings, "opensolen_host", "127.0.0.1")
    after_disable_restart = _build_remote_access_payload()
    assert after_disable_restart["active_bind_host"] == "127.0.0.1"
    assert after_disable_restart["restart_required_for_bind"] is False


def test_write_runtime_bind_host_rejects_untrusted_values(tmp_path: Path):
    target = write_runtime_bind_host("192.168.1.5", data_dir=tmp_path)
    assert json.loads(target.read_text(encoding="utf-8")) == {"bind_host": "127.0.0.1"}
    target2 = write_runtime_bind_host("0.0.0.0", data_dir=tmp_path)
    assert json.loads(target2.read_text(encoding="utf-8")) == {"bind_host": "0.0.0.0"}
