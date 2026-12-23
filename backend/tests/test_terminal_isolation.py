"""
v1.9 Automated Test Suite — OS-Level Terminal Isolation (Docker & WSL2 Backends).

All tests run 100% offline in isolated `tmp_path` with ZERO live Docker daemon or
WSL2 invocations.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import (
    Settings,
    settings,
    validate_terminal_docker_cpus,
    validate_terminal_docker_image,
    validate_terminal_docker_memory,
    validate_terminal_docker_network,
    validate_terminal_docker_pids_limit,
    validate_terminal_isolation_mode,
    validate_terminal_wsl_distro,
)
from app.main import app
from app.services import terminal_tool
from app.services.mcp.policy import ALWAYS_REQUIRE_APPROVAL_TOOLS, requires_approval
from app.services.terminal_tool import (
    TerminalPolicyError,
    OPENSOLEN_RUN_COMMAND_TOOL_NAME,
    build_docker_run_argv,
    build_wsl_exec_argv,
    execute_terminal_command,
    get_terminal_isolation_status,
    reset_terminal_isolation_cache,
    windows_path_to_wsl_path,
)


class _FakeProcess:
    def __init__(
        self,
        *,
        returncode: int = 0,
        stdout: bytes = b"ok\n",
        stderr: bytes = b"",
        delay: float = 0.0,
        pid: int = 99999,
    ) -> None:
        self.returncode: int | None = None
        self._final_rc = returncode
        self._stdout = stdout
        self._stderr = stderr
        self._delay = delay
        self.pid = pid
        self.killed = False

    async def communicate(self) -> tuple[bytes, bytes]:
        if self._delay > 0:
            await asyncio.sleep(self._delay)
        self.returncode = self._final_rc
        return self._stdout, self._stderr

    async def wait(self) -> int:
        if self.returncode is None:
            self.returncode = self._final_rc
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


# ---------------------------------------------------------------------------
# 1. Hardened Config Validation & Injection Resistance
# ---------------------------------------------------------------------------


def test_config_rejects_dangerous_isolation_injections():
    with pytest.raises(ValueError):
        validate_terminal_isolation_mode("host")

    for bad_img in (
        "--privileged alpine",
        "-v /:/host alpine",
        "python:3.12; rm -rf /",
        "python:3.12 && id",
        "   ",
        "",
    ):
        with pytest.raises(ValueError):
            validate_terminal_docker_image(bad_img)

    for bad_net in ("host", "container:foo", "none --privileged", ""):
        with pytest.raises(ValueError):
            validate_terminal_docker_network(bad_net)

    for bad_mem in ("0m", "-512m", "512m; id", "unlimited"):
        with pytest.raises(ValueError):
            validate_terminal_docker_memory(bad_mem)

    for bad_cpus in (0.1, 0.0, -1.0, 4.5, 16.0):
        with pytest.raises(ValueError):
            validate_terminal_docker_cpus(bad_cpus)

    for bad_pids in (0, 8, 513, 9999, True):
        with pytest.raises(ValueError):
            validate_terminal_docker_pids_limit(bad_pids)

    for bad_distro in (
        "ubuntu; rm -rf /",
        "--exec sh",
        "Ubuntu 22.04",
        "ubuntu/../../etc",
    ):
        with pytest.raises(ValueError):
            validate_terminal_wsl_distro(bad_distro)

    # Valid values pass cleanly
    assert validate_terminal_isolation_mode("DOCKER") == "docker"
    assert validate_terminal_docker_image("ghcr.io/org/python:3.12-slim") == "ghcr.io/org/python:3.12-slim"
    assert validate_terminal_docker_network("none") == "none"
    assert validate_terminal_docker_network("bridge") == "bridge"
    assert validate_terminal_docker_memory("512M") == "512m"
    assert validate_terminal_docker_cpus(1.5) == 1.5
    assert validate_terminal_docker_pids_limit(64) == 64
    assert validate_terminal_wsl_distro("") == ""
    assert validate_terminal_wsl_distro("Ubuntu-24.04") == "Ubuntu-24.04"

    # Pydantic Settings also rejects bad values on instantiation
    with pytest.raises(ValueError):
        Settings(terminal_docker_image="--privileged alpine")
    with pytest.raises(ValueError):
        Settings(terminal_docker_network="host")
    with pytest.raises(ValueError):
        Settings(terminal_wsl_distro="ubuntu; rm -rf /")


# ---------------------------------------------------------------------------
# 2. Hardened Docker Run Argv Construction & Execution
# ---------------------------------------------------------------------------


def test_docker_backend_constructs_exact_hardened_argv(monkeypatch: pytest.MonkeyPatch):
    workspace = settings.workspace_path.resolve()
    subdir = workspace / "nested" / "app"
    subdir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(settings, "terminal_isolation_mode", "docker")
    monkeypatch.setattr(settings, "terminal_docker_image", "python:3.12-slim")
    monkeypatch.setattr(settings, "terminal_docker_network", "none")
    monkeypatch.setattr(settings, "terminal_docker_memory", "256m")
    monkeypatch.setattr(settings, "terminal_docker_cpus", 0.5)
    monkeypatch.setattr(settings, "terminal_docker_pids_limit", 48)

    async def _docker_ok() -> bool:
        return True

    monkeypatch.setattr(terminal_tool, "_probe_docker_available", _docker_ok)
    reset_terminal_isolation_cache()

    captured_calls: list[tuple[tuple[str, ...], dict[str, Any]]] = []

    async def _fake_exec(*argv: str, **kwargs: Any):
        captured_calls.append((argv, kwargs))
        return _FakeProcess(returncode=0, stdout=b"hello from container\n", stderr=b"")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)

    result = asyncio.run(
        execute_terminal_command(
            executable="python",
            args=["-c", "print('hello')"],
            cwd="nested/app",
            timeout_seconds=15,
        )
    )

    assert result["ok"] is True
    assert result["exit_code"] == 0
    assert "hello from container" in result["stdout"]
    assert result["isolation_backend"] == "docker"
    assert result["docker_network"] == "none"
    assert result["docker_image"] == "python:3.12-slim"

    assert len(captured_calls) == 1
    argv, kwargs = captured_calls[0]
    argv_list = list(argv)

    # Verify hardened container flags in exact order/presence
    assert argv_list[0:3] == ["docker", "run", "--rm"]
    name_idx = argv_list.index("--name")
    container_name = argv_list[name_idx + 1]
    assert container_name.startswith("opensolen-term-")
    assert len(container_name) == len("opensolen-term-") + 12

    assert argv_list[argv_list.index("--network") + 1] == "none"
    assert "--read-only" in argv_list
    assert argv_list[argv_list.index("--tmpfs") + 1] == "/tmp:rw,noexec,nosuid,size=64m"
    assert "--cap-drop=ALL" in argv_list
    assert "--security-opt=no-new-privileges:true" in argv_list
    assert argv_list[argv_list.index("--pids-limit") + 1] == "48"
    assert argv_list[argv_list.index("--memory") + 1] == "256m"
    assert argv_list[argv_list.index("--cpus") + 1] == "0.5"
    assert argv_list[argv_list.index("--mount") + 1] == f"type=bind,source={workspace},target=/workspace"
    assert argv_list[argv_list.index("-w") + 1] == "/workspace/nested/app"
    assert argv_list[-4:] == ["python:3.12-slim", "python", "-c", "print('hello')"]
    assert "shell" not in kwargs


def test_docker_backend_cleans_up_container_on_timeout(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "terminal_isolation_mode", "docker")

    async def _docker_ok() -> bool:
        return True

    monkeypatch.setattr(terminal_tool, "_probe_docker_available", _docker_ok)
    reset_terminal_isolation_cache()

    calls: list[list[str]] = []

    async def _fake_exec(*argv: str, **kwargs: Any):
        argv_list = list(argv)
        calls.append(argv_list)
        if argv_list[:2] == ["docker", "run"]:
            return _FakeProcess(returncode=0, stdout=b"", stderr=b"", delay=5.0)
        return _FakeProcess(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_exec)

    # Also keep _terminate_process_tree lightweight & offline
    async def _fake_terminate(proc: Any) -> None:
        proc.kill()

    monkeypatch.setattr(terminal_tool, "_terminate_process_tree", _fake_terminate)

    result = asyncio.run(
        execute_terminal_command(
            executable="python",
            args=["-c", "import time; time.sleep(60)"],
            cwd=".",
            timeout_seconds=1,
        )
    )

    assert result["ok"] is False
    assert result["timed_out"] is True
    assert result["isolation_backend"] == "docker"

    run_calls = [c for c in calls if c[:2] == ["docker", "run"]]
    rm_calls = [c for c in calls if c[:3] == ["docker", "rm", "-f"]]
    assert len(run_calls) == 1
    assert len(rm_calls) == 1
    container_name = run_calls[0][run_calls[0].index("--name") + 1]
    assert rm_calls[0] == ["docker", "rm", "-f", container_name]


def test_docker_runtime_config_injection_rejected_at_build_time(monkeypatch: pytest.MonkeyPatch):
    workspace = settings.workspace_path.resolve()
    monkeypatch.setattr(settings, "terminal_docker_image", "--privileged alpine")
    with pytest.raises(TerminalPolicyError):
        build_docker_run_argv("python", ["-V"], workspace, workspace)

    monkeypatch.setattr(settings, "terminal_docker_image", "python:3.12-slim")
    monkeypatch.setattr(settings, "terminal_docker_network", "host")
    with pytest.raises(TerminalPolicyError):
        build_docker_run_argv("python", ["-V"], workspace, workspace)


# ---------------------------------------------------------------------------
# 3. Fail-Closed Guarantees & Auto Mode Priority
# ---------------------------------------------------------------------------


def test_fail_closed_when_docker_or_wsl_explicitly_requested_but_unavailable(
    monkeypatch: pytest.MonkeyPatch,
):
    exec_called = {"flag": False}

    async def _spy_exec(*argv: str, **kwargs: Any):
        exec_called["flag"] = True
        return _FakeProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _spy_exec)

    # Explicit docker mode -> MUST fail closed, NEVER fall back to local
    monkeypatch.setattr(settings, "terminal_isolation_mode", "docker")
    reset_terminal_isolation_cache()
    with pytest.raises(TerminalPolicyError) as exc_docker:
        asyncio.run(execute_terminal_command(executable="python", args=["-V"], cwd="."))
    assert "TERMINAL_ISOLATION_MODE=docker" in str(exc_docker.value)
    assert exec_called["flag"] is False

    # Explicit wsl mode -> MUST fail closed, NEVER fall back to local
    monkeypatch.setattr(settings, "terminal_isolation_mode", "wsl")
    reset_terminal_isolation_cache()
    with pytest.raises(TerminalPolicyError) as exc_wsl:
        asyncio.run(execute_terminal_command(executable="python", args=["-V"], cwd="."))
    assert "TERMINAL_ISOLATION_MODE=wsl" in str(exc_wsl.value)
    assert exec_called["flag"] is False


def test_auto_mode_priority_order_docker_then_wsl_then_local(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "terminal_isolation_mode", "auto")

    async def _yes() -> bool:
        return True

    async def _no() -> bool:
        return False

    # 1. Both Docker and WSL available -> picks docker
    monkeypatch.setattr(terminal_tool, "_probe_docker_available", _yes)
    monkeypatch.setattr(terminal_tool, "_probe_wsl_available", _yes)
    reset_terminal_isolation_cache()
    st1 = asyncio.run(get_terminal_isolation_status())
    assert st1["configured_mode"] == "auto"
    assert st1["effective_mode"] == "docker"
    assert st1["docker_available"] is True
    assert st1["wsl_available"] is True

    # 2. Docker unavailable, WSL available -> picks wsl
    monkeypatch.setattr(terminal_tool, "_probe_docker_available", _no)
    monkeypatch.setattr(terminal_tool, "_probe_wsl_available", _yes)
    reset_terminal_isolation_cache()
    st2 = asyncio.run(get_terminal_isolation_status())
    assert st2["effective_mode"] == "wsl"

    # 3. Neither Docker nor WSL available -> falls back to local
    monkeypatch.setattr(terminal_tool, "_probe_docker_available", _no)
    monkeypatch.setattr(terminal_tool, "_probe_wsl_available", _no)
    reset_terminal_isolation_cache()
    st3 = asyncio.run(get_terminal_isolation_status())
    assert st3["effective_mode"] == "local"


# ---------------------------------------------------------------------------
# 4. WSL2 Path Conversion & Safe `--exec` Argv Construction
# ---------------------------------------------------------------------------


def test_windows_path_to_wsl_path_and_wsl_exec_argv(monkeypatch: pytest.MonkeyPatch):
    assert windows_path_to_wsl_path(r"D:\Projects\OpenSolen\workspace") == "/mnt/d/Projects/OpenSolen/workspace"
    assert windows_path_to_wsl_path(r"C:\Users\dev\work\sub") == "/mnt/c/Users/dev/work/sub"
    assert windows_path_to_wsl_path("E:/") == "/mnt/e"

    for bad_path in (
        r"\\server\share\dir",
        "//server/share/dir",
        "/usr/local/bin",
        "relative/path",
        "",
        "D:\\foo\\..\\bar",
    ):
        with pytest.raises(TerminalPolicyError):
            windows_path_to_wsl_path(bad_path)

    # Default distro (no -d flag)
    monkeypatch.setattr(settings, "terminal_wsl_distro", "")
    argv_default, meta_default = build_wsl_exec_argv(
        "pytest", ["-q", "tests/"], Path(r"D:\Projects\OpenSolen\workspace")
    )
    assert argv_default == [
        "wsl.exe",
        "--cd",
        "/mnt/d/Projects/OpenSolen/workspace",
        "--exec",
        "pytest",
        "-q",
        "tests/",
    ]
    assert meta_default == {}

    # Named distro (-d Ubuntu-24.04)
    monkeypatch.setattr(settings, "terminal_wsl_distro", "Ubuntu-24.04")
    argv_named, meta_named = build_wsl_exec_argv(
        "python", ["-c", "print(1)"], Path(r"D:\Projects\OpenSolen\workspace\sub")
    )
    assert argv_named == [
        "wsl.exe",
        "-d",
        "Ubuntu-24.04",
        "--cd",
        "/mnt/d/Projects/OpenSolen/workspace/sub",
        "--exec",
        "python",
        "-c",
        "print(1)",
    ]
    assert meta_named == {"wsl_distro": "Ubuntu-24.04"}

    # Distro injection rejected
    monkeypatch.setattr(settings, "terminal_wsl_distro", "ubuntu; rm -rf /")
    with pytest.raises(TerminalPolicyError):
        build_wsl_exec_argv("python", ["-V"], Path(r"D:\Projects\OpenSolen\workspace"))


# ---------------------------------------------------------------------------
# 5. Mandatory Policy Gate & `/api/terminal/status` Endpoint
# ---------------------------------------------------------------------------


def test_opensolen_run_command_always_requires_approval_across_all_modes(
    monkeypatch: pytest.MonkeyPatch,
):
    assert OPENSOLEN_RUN_COMMAND_TOOL_NAME in ALWAYS_REQUIRE_APPROVAL_TOOLS
    for mode in ("local", "docker", "wsl", "auto"):
        monkeypatch.setattr(settings, "terminal_isolation_mode", mode)
        needs, reason = requires_approval(
            "terminal",
            OPENSOLEN_RUN_COMMAND_TOOL_NAME,
            {"auto_approve_writes": True, "allowed_tools": [OPENSOLEN_RUN_COMMAND_TOOL_NAME]},
        )
        assert needs is True
        assert "approval" in reason.lower()


def test_terminal_status_endpoint_returns_clean_json_and_respects_cache(
    monkeypatch: pytest.MonkeyPatch,
):
    probe_calls = {"docker": 0, "wsl": 0}

    async def _count_docker() -> bool:
        probe_calls["docker"] += 1
        return True

    async def _count_wsl() -> bool:
        probe_calls["wsl"] += 1
        return False

    monkeypatch.setattr(terminal_tool, "_probe_docker_available", _count_docker)
    monkeypatch.setattr(terminal_tool, "_probe_wsl_available", _count_wsl)
    monkeypatch.setattr(settings, "terminal_isolation_mode", "auto")
    monkeypatch.setattr(settings, "terminal_docker_image", "python:3.12-slim")
    monkeypatch.setattr(settings, "terminal_docker_network", "none")
    reset_terminal_isolation_cache()

    client = TestClient(app)
    r1 = client.get("/api/terminal/status")
    assert r1.status_code == 200
    body1 = r1.json()
    assert body1["configured_mode"] == "auto"
    assert body1["effective_mode"] == "docker"
    assert body1["docker_available"] is True
    assert body1["wsl_available"] is False
    assert body1["docker_image"] == "python:3.12-slim"
    assert body1["docker_network"] == "none"
    assert "reason" in body1 and body1["reason"]
    assert probe_calls == {"docker": 1, "wsl": 1}

    # Cached second request does not re-probe
    r2 = client.get("/api/terminal/status")
    assert r2.status_code == 200
    assert probe_calls == {"docker": 1, "wsl": 1}

    # Manual refresh bypasses TTL cache
    r3 = client.get("/api/terminal/status?refresh=true")
    assert r3.status_code == 200
    assert probe_calls == {"docker": 2, "wsl": 2}


# ---------------------------------------------------------------------------
# 6. Pre-v1.9 Audit Regression Tests (Auth Gate, Coalescing, Relative Symlink)
# ---------------------------------------------------------------------------


def test_terminal_status_and_openapi_gated_when_auth_enabled(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "opensolen_access_token", "audit-secret-passphrase")
    monkeypatch.setattr(settings, "opensolen_auth_localhost_bypass", False)

    client = TestClient(app)
    for protected_path in ("/api/terminal/status", "/openapi.json", "/docs"):
        r_unauth = client.get(protected_path)
        assert r_unauth.status_code == 401, f"Expected 401 for {protected_path}"

    r_auth = client.get(
        "/api/terminal/status",
        headers={"Authorization": "Bearer audit-secret-passphrase"},
    )
    assert r_auth.status_code == 200


def test_concurrent_refresh_probes_coalesce_via_single_flight_lock(
    monkeypatch: pytest.MonkeyPatch,
):
    probe_calls = {"docker": 0, "wsl": 0}

    async def _slow_docker() -> bool:
        probe_calls["docker"] += 1
        await asyncio.sleep(0.05)
        return True

    async def _slow_wsl() -> bool:
        probe_calls["wsl"] += 1
        await asyncio.sleep(0.05)
        return False

    monkeypatch.setattr(terminal_tool, "_probe_docker_available", _slow_docker)
    monkeypatch.setattr(terminal_tool, "_probe_wsl_available", _slow_wsl)
    reset_terminal_isolation_cache()

    async def _burst():
        return await asyncio.gather(
            *(get_terminal_isolation_status(force_refresh=True) for _ in range(5))
        )

    results = asyncio.run(_burst())
    assert len(results) == 5
    assert all(r["docker_available"] is True for r in results)
    assert probe_calls == {"docker": 1, "wsl": 1}


def test_relative_symlink_arg_escaping_workspace_is_rejected(tmp_path: Path):
    workspace = settings.workspace_path.resolve()
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("do not read", encoding="utf-8")

    escape_link = workspace / "link_out.txt"
    try:
        escape_link.symlink_to(outside)
    except OSError:
        pytest.skip("Symlink creation requires elevated privileges on this Windows host")

    with pytest.raises(TerminalPolicyError):
        terminal_tool.validate_terminal_command("python", ["link_out.txt"], cwd=".")
