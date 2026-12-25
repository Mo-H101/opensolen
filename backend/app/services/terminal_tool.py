"""
Phase 10 + v1.9: Policy-Gated Sandboxed Terminal Tool (`opensolen_run_command`)
with Optional OS-Level Isolation (Docker & WSL2 Backends).

Architecture & Security Hardening:
1. Built-in virtual tool (following the `opensolen_update_plan` pattern) so
   `backend/mcp_servers.json` remains 100% disk-locked.
2. Mandatory Policy Gate: `opensolen_run_command` is registered in `policy.py` under
   `ALWAYS_REQUIRE_APPROVAL_TOOLS` so it ALWAYS requires explicit human approval
   via `ApprovalBroker` in Chat, Agent Mode, AND Background/Scheduled Tasks
   across ALL isolation modes (`local`, `docker`, `wsl`, `auto`).
3. Strict Workspace Jail: `cwd` is resolved inside `settings.workspace_path`
   (default `D:\\Projects\\OpenSolen\\workspace`, overridable via `tmp_path` in tests).
   Rejects `..` traversal, absolute paths outside the jail, and symlinks/junctions
   escaping `workspace_root`.
4. No `shell=True`: executes via `asyncio.create_subprocess_exec(...)`
   against a configurable allowlist (`TERMINAL_ALLOWED_BINARIES`) while rejecting
   shell interpreters, dangerous flags, and protected path targets.
5. Minimal Sanitized Environment: passes only safe OS runtime variables and
   explicitly strips all API keys, tokens, secrets, and passwords.
6. Timeout & Output Bounds: enforces default timeout (`30s`, hard cap `120s`),
   kills subprocesses (and force-removes Docker containers) on timeout/cancellation,
   and caps combined stdout/stderr to `TERMINAL_MAX_OUTPUT_BYTES` with `[truncated]`.
7. Fail-Closed Isolation (v1.9): Explicit `docker` or `wsl` modes NEVER silently
   fall back to host `local` execution when Docker/WSL2 is unavailable. Only
   `auto` mode falls back (`docker` -> `wsl` -> `local`).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import sys
import time
import uuid
import weakref
from pathlib import Path
from typing import Any, Optional

from app.core.config import (
    settings,
    validate_terminal_docker_cpus,
    validate_terminal_docker_image,
    validate_terminal_docker_memory,
    validate_terminal_docker_network,
    validate_terminal_docker_pids_limit,
    validate_terminal_isolation_mode,
    validate_terminal_wsl_distro,
)
from app.services.redaction import redact_text

logger = logging.getLogger("opensolen.terminal")

OPENSOLEN_RUN_COMMAND_TOOL_NAME = "opensolen_run_command"
HARD_MAX_TIMEOUT_SECONDS = 120
ISOLATION_PROBE_TTL_SECONDS = 60.0
ISOLATION_PROBE_TIMEOUT_SECONDS = 2.0

OPENSOLEN_RUN_COMMAND_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": OPENSOLEN_RUN_COMMAND_TOOL_NAME,
        "description": (
            "Run an allowlisted command inside OpenSolen's sandboxed workspace directory. "
            "Always requires explicit user approval before execution. Pass executable "
            "and args as an argv list (never a shell command string)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "executable": {
                    "type": "string",
                    "description": "Allowlisted binary name (e.g. 'python', 'pytest', 'node', 'npm', 'git').",
                },
                "args": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Ordered list of command-line arguments (argv).",
                },
                "cwd": {
                    "type": "string",
                    "description": "Optional relative subdirectory inside the OpenSolen workspace (default '.').",
                },
                "timeout_seconds": {
                    "type": "integer",
                    "description": "Optional timeout in seconds (default 30, max 120).",
                },
            },
            "required": ["executable"],
        },
    },
}

# Binaries that are permanently forbidden even if misconfigured
_HARD_BLOCKED_EXECUTABLES: frozenset[str] = frozenset(
    {
        "sh",
        "bash",
        "zsh",
        "fish",
        "cmd",
        "cmd.exe",
        "powershell",
        "powershell.exe",
        "pwsh",
        "pwsh.exe",
        "format",
        "format.com",
        "diskpart",
        "diskpart.exe",
        "reg",
        "reg.exe",
        "shutdown",
        "shutdown.exe",
        "reboot",
        "mkfs",
        "dd",
        "sudo",
        "su",
        "runas",
        "schtasks",
        "icacls",
        "takeown",
    }
)

# Dangerous flags/patterns rejected across arguments
_DANGEROUS_ARG_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)^-(?:e|ec|enc|encodedcommand)$"),
    re.compile(r"(?i)(?:^|[\\/])\.env(?:\.|$)"),
    re.compile(r"(?i)(?:aegisai|relay)[\\/]"),
    re.compile(r"(?i)opensolen[\\/]data(?:[\\/]|$)"),
    re.compile(r"(?i)^[a-z]:[\\/](?:windows|program files|users)"),
    re.compile(r"^/(?:etc|usr|var|root|proc|sys|boot|dev)(?:/|$)"),
)

# Strictly allowlisted safe runtime env vars (NEVER pass secrets/tokens/keys)
_SAFE_ENV_KEYS: tuple[str, ...] = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "WINDIR",
    "TEMP",
    "TMP",
    "PYTHONUTF8",
    "PYTHONIOENCODING",
    "LANG",
    "LC_ALL",
    "TERM",
)

_SECRET_KEY_SUBSTRINGS: tuple[str, ...] = (
    "KEY",
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "CREDENTIAL",
    "AUTH",
    "FREELLMAPI",
    "OPENAI",
    "GEMINI",
    "ANTHROPIC",
    "DEEPSEEK",
    "GROQ",
    "GITHUB",
    "EMAIL",
    "SMTP",
    "IMAP",
)

_WINDOWS_DRIVE_RE = re.compile(r"^([A-Za-z]):(?:[\\/](.*))?$")

_isolation_probe_cache: dict[str, Any] = {
    "docker_available": None,
    "wsl_available": None,
    "checked_at": 0.0,
    "generation": 0,
}
_probe_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


def _get_probe_lock() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    lock = _probe_locks.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _probe_locks[loop] = lock
    return lock


class TerminalPolicyError(ValueError):
    """Raised when a terminal command violates workspace jail, allowlist, isolation, or safety rules."""

    def __init__(self, message: str, *, recovery_payload: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.recovery_payload = recovery_payload


def reset_terminal_isolation_cache() -> None:
    """Clear the TTL-cached Docker/WSL2 runtime availability probe."""
    _isolation_probe_cache["docker_available"] = None
    _isolation_probe_cache["wsl_available"] = None
    _isolation_probe_cache["checked_at"] = 0.0
    _isolation_probe_cache["generation"] = 0


async def _probe_subprocess_ok(*argv: str, timeout: float = ISOLATION_PROBE_TIMEOUT_SECONDS) -> bool:
    proc: Optional[asyncio.subprocess.Process] = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            env=build_sanitized_env(),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=timeout)
        return proc.returncode == 0
    except (FileNotFoundError, PermissionError, OSError):
        return False
    except asyncio.TimeoutError:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=1.0)
            except Exception:
                pass
        return False
    except Exception:
        return False


async def _probe_docker_available() -> bool:
    """Check whether Docker CLI is on PATH and the Docker daemon responds cleanly."""
    if not shutil.which("docker"):
        return False
    return await _probe_subprocess_ok("docker", "info", "--format", "{{.ServerVersion}}")


async def _probe_wsl_available() -> bool:
    """Check whether WSL2 is available on Windows."""
    if os.name != "nt":
        return False
    if not shutil.which("wsl.exe"):
        return False
    return await _probe_subprocess_ok("wsl.exe", "--status")


async def get_terminal_isolation_status(force_refresh: bool = False) -> dict[str, Any]:
    """
    Probe Docker & WSL2 availability off-loop with a 60-second TTL cache and
    single-flight lock, computing the effective terminal isolation mode.
    """
    now = time.monotonic()
    checked_at = float(_isolation_probe_cache.get("checked_at") or 0.0)
    cached_docker = _isolation_probe_cache.get("docker_available")
    cached_wsl = _isolation_probe_cache.get("wsl_available")
    seen_generation = int(_isolation_probe_cache.get("generation") or 0)

    if (
        not force_refresh
        and cached_docker is not None
        and cached_wsl is not None
        and (now - checked_at) < ISOLATION_PROBE_TTL_SECONDS
    ):
        docker_available = bool(cached_docker)
        wsl_available = bool(cached_wsl)
    else:
        async with _get_probe_lock():
            now_inner = time.monotonic()
            checked_inner = float(_isolation_probe_cache.get("checked_at") or 0.0)
            cached_d_inner = _isolation_probe_cache.get("docker_available")
            cached_w_inner = _isolation_probe_cache.get("wsl_available")
            current_generation = int(_isolation_probe_cache.get("generation") or 0)
            if (
                cached_d_inner is not None
                and cached_w_inner is not None
                and (
                    (not force_refresh and (now_inner - checked_inner) < ISOLATION_PROBE_TTL_SECONDS)
                    or (force_refresh and current_generation > seen_generation)
                )
            ):
                docker_available = bool(cached_d_inner)
                wsl_available = bool(cached_w_inner)
            else:
                docker_available, wsl_available = await asyncio.gather(
                    _probe_docker_available(),
                    _probe_wsl_available(),
                )
                _isolation_probe_cache["docker_available"] = bool(docker_available)
                _isolation_probe_cache["wsl_available"] = bool(wsl_available)
                _isolation_probe_cache["checked_at"] = time.monotonic()
                _isolation_probe_cache["generation"] = current_generation + 1

    try:
        configured_mode = validate_terminal_isolation_mode(settings.terminal_isolation_mode)
    except ValueError as exc:
        return {
            "configured_mode": str(settings.terminal_isolation_mode or ""),
            "effective_mode": "unavailable",
            "docker_available": docker_available,
            "wsl_available": wsl_available,
            "docker_image": str(settings.terminal_docker_image or ""),
            "docker_network": str(settings.terminal_docker_network or ""),
            "wsl_distro": str(settings.terminal_wsl_distro or ""),
            "reason": str(exc),
        }

    try:
        docker_image = validate_terminal_docker_image(settings.terminal_docker_image)
    except ValueError:
        docker_image = str(settings.terminal_docker_image or "")

    try:
        docker_network = validate_terminal_docker_network(settings.terminal_docker_network)
    except ValueError:
        docker_network = str(settings.terminal_docker_network or "")

    try:
        wsl_distro = validate_terminal_wsl_distro(settings.terminal_wsl_distro)
    except ValueError:
        wsl_distro = str(settings.terminal_wsl_distro or "")

    if configured_mode == "local":
        effective_mode = "local"
        reason = "Using hardened local workspace jail (TERMINAL_ISOLATION_MODE=local)."
    elif configured_mode == "docker":
        if docker_available:
            effective_mode = "docker"
            reason = f"Docker container isolation active ({docker_image}, network={docker_network})."
        else:
            effective_mode = "unavailable"
            reason = (
                "Docker terminal isolation is enabled (TERMINAL_ISOLATION_MODE=docker), "
                "but the Docker daemon is not running or docker CLI is unavailable."
            )
    elif configured_mode == "wsl":
        if wsl_available:
            effective_mode = "wsl"
            distro_suffix = f" ({wsl_distro})" if wsl_distro else ""
            reason = f"WSL2 Linux namespace isolation active{distro_suffix}."
        else:
            effective_mode = "unavailable"
            reason = (
                "WSL2 terminal isolation is enabled (TERMINAL_ISOLATION_MODE=wsl), "
                "but WSL2 is unavailable on this host."
            )
    else:  # configured_mode == "auto"
        if docker_available:
            effective_mode = "docker"
            reason = f"Auto-selected Docker container isolation ({docker_image}, network={docker_network})."
        elif wsl_available:
            effective_mode = "wsl"
            distro_suffix = f" ({wsl_distro})" if wsl_distro else ""
            reason = f"Auto-selected WSL2 Linux namespace isolation{distro_suffix} (Docker unavailable)."
        else:
            effective_mode = "local"
            reason = "Auto-selected local workspace jail (Docker and WSL2 unavailable)."

    recovery_required = configured_mode in ("docker", "wsl") and effective_mode == "unavailable"
    degraded_to_local = configured_mode == "auto" and effective_mode == "local"

    return {
        "configured_mode": configured_mode,
        "requested_mode": configured_mode,
        "effective_mode": effective_mode,
        "recovery_required": recovery_required,
        "degraded_to_local": degraded_to_local,
        "docker_available": docker_available,
        "wsl_available": wsl_available,
        "docker_image": docker_image,
        "docker_network": docker_network,
        "wsl_distro": wsl_distro,
        "reason": reason,
    }


def get_allowed_binaries() -> set[str]:
    raw = str(settings.terminal_allowed_binaries or "")
    allowed = {
        tok.strip().lower()
        for tok in raw.split(",")
        if tok.strip() and tok.strip().lower() not in _HARD_BLOCKED_EXECUTABLES
    }
    return allowed


def build_sanitized_env() -> dict[str, str]:
    """
    Construct a minimal runtime environment for sandboxed commands, stripping
    all API keys, tokens, secrets, passwords, and `.env` credentials.
    """
    env: dict[str, str] = {}
    for key in _SAFE_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            upper = key.upper()
            if any(sub in upper for sub in _SECRET_KEY_SUBSTRINGS):
                continue
            env[key] = val
    # Prepend active Python's directory on Windows so child scripts never hit the Microsoft Store python3 stub
    if os.name == "nt" and sys.executable:
        py_dir = str(Path(sys.executable).resolve().parent)
        current_path = env.get("PATH", "")
        if py_dir and py_dir.lower() not in current_path.lower():
            env["PATH"] = f"{py_dir};{current_path}" if current_path else py_dir
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    return env


def resolve_jailed_cwd(cwd: Optional[str] = None) -> Path:
    """
    Resolve `cwd` strictly inside `settings.workspace_path`.
    Rejects `..` traversal, absolute paths outside the jail, and symlinks/junctions
    escaping `workspace_root`.
    """
    workspace_root = settings.workspace_path.resolve()
    workspace_root.mkdir(parents=True, exist_ok=True)

    if not cwd or str(cwd).strip() in ("", "."):
        return workspace_root

    raw_str = str(cwd).strip()
    if "\x00" in raw_str:
        raise TerminalPolicyError("Invalid null byte in working directory path.")

    raw_path = Path(raw_str)
    if ".." in raw_path.parts:
        raise TerminalPolicyError("Path traversal ('..') is forbidden in working directory.")

    candidate = raw_path if raw_path.is_absolute() else (workspace_root / raw_path)

    # Check lexical/symlink resolution against workspace_root
    try:
        resolved = candidate.resolve(strict=False)
    except OSError as exc:
        raise TerminalPolicyError(f"Unable to resolve working directory: {exc}") from exc

    if not resolved.is_relative_to(workspace_root):
        raise TerminalPolicyError(
            f"Working directory '{raw_str}' escapes the sandboxed OpenSolen workspace."
        )

    if resolved.exists() and not resolved.is_dir():
        raise TerminalPolicyError(f"Working directory '{raw_str}' is not a directory.")

    if not resolved.exists():
        raise TerminalPolicyError(f"Working directory '{raw_str}' does not exist inside workspace.")

    return resolved


def _validate_executable_name(executable: str) -> str:
    clean = (executable or "").strip()
    if not clean:
        raise TerminalPolicyError("Executable name is required.")

    if "/" in clean or "\\" in clean or ":" in clean or "\x00" in clean:
        raise TerminalPolicyError(
            "Executable must be a bare allowlisted command name, not a path."
        )

    lower = clean.lower()
    base_lower = lower[:-4] if lower.endswith(".exe") else lower

    if lower in _HARD_BLOCKED_EXECUTABLES or base_lower in _HARD_BLOCKED_EXECUTABLES:
        raise TerminalPolicyError(
            f"Executable '{clean}' is permanently blocked by OpenSolen security policy."
        )

    allowed = get_allowed_binaries()
    if (
        lower not in allowed
        and base_lower not in allowed
        and not (base_lower == "python3" and "python" in allowed)
    ):
        raise TerminalPolicyError(
            f"Executable '{clean}' is not in TERMINAL_ALLOWED_BINARIES."
        )

    return clean


def _resolve_executable_path(executable: str) -> str:
    clean = _validate_executable_name(executable)
    lower = clean.lower()
    base_lower = lower[:-4] if lower.endswith(".exe") else lower

    # Always resolve python/python3 in Local mode to sys.executable so Windows
    # never hits the broken Microsoft Store WindowsApps python3 stub.
    if base_lower in ("python", "python3"):
        return sys.executable

    found = shutil.which(clean)
    if found and os.name == "nt" and "windowsapps\\python" in found.lower():
        return sys.executable
    if not found:
        raise TerminalPolicyError(f"Executable '{clean}' was not found on PATH.")
    return found


def _validate_args(
    args: list[str],
    workspace_root: Path,
    jailed_cwd: Optional[Path] = None,
) -> list[str]:
    base_dir = (jailed_cwd or workspace_root).resolve()
    cleaned_args: list[str] = []
    for raw_arg in args:
        arg = str(raw_arg)
        if "\x00" in arg:
            raise TerminalPolicyError("Invalid null byte in command arguments.")

        # Block `..` path traversal tokens
        if re.search(r"(?:^|[\\/])\.\.(?:[\\/]|$)", arg):
            raise TerminalPolicyError(
                f"Argument '{arg}' contains forbidden path traversal ('..')."
            )

        for pattern in _DANGEROUS_ARG_PATTERNS:
            if pattern.search(arg):
                raise TerminalPolicyError(
                    f"Argument '{arg}' violates OpenSolen terminal security policy."
                )

        # If an argument looks like an absolute filesystem path, require it to be inside workspace_root
        looks_abs_win = bool(re.match(r"^[a-zA-Z]:[\\/]", arg))
        looks_abs_posix = arg.startswith("/") and len(arg) > 1 and not arg.startswith("//")
        if looks_abs_win or looks_abs_posix:
            try:
                resolved_arg = Path(arg).resolve(strict=False)
                if not resolved_arg.is_relative_to(workspace_root):
                    raise TerminalPolicyError(
                        f"Absolute path argument '{arg}' targets a location outside the OpenSolen workspace."
                    )
            except TerminalPolicyError:
                raise
            except OSError:
                raise TerminalPolicyError(
                    f"Absolute path argument '{arg}' is not permitted outside the OpenSolen workspace."
                )
        elif arg and not arg.startswith("-") and len(arg) <= 260:
            # Block relative symlinks/junctions inside workspace that escape workspace_root
            try:
                rel_candidate = base_dir / arg
                if rel_candidate.is_symlink() or rel_candidate.exists():
                    resolved_rel = rel_candidate.resolve(strict=False)
                    if not resolved_rel.is_relative_to(workspace_root):
                        raise TerminalPolicyError(
                            f"Argument '{arg}' resolves outside the sandboxed OpenSolen workspace."
                        )
            except TerminalPolicyError:
                raise
            except OSError:
                pass

        cleaned_args.append(arg)
    return cleaned_args


def validate_terminal_command(
    executable: str,
    args: Optional[list[str]] = None,
    cwd: Optional[str] = None,
    *,
    backend: str = "local",
) -> tuple[str, list[str], Path]:
    """Validate executable allowlist, arguments, and workspace-jailed `cwd`."""
    jailed_cwd = resolve_jailed_cwd(cwd)
    workspace_root = settings.workspace_path.resolve()
    if backend == "local":
        resolved_bin = _resolve_executable_path(executable)
    else:
        resolved_bin = _validate_executable_name(executable)
    arg_list = list(args) if isinstance(args, list) else []
    validated_args = _validate_args(arg_list, workspace_root, jailed_cwd)
    return resolved_bin, validated_args, jailed_cwd


def windows_path_to_wsl_path(path: Path | str) -> str:
    """
    Convert a Windows drive path (e.g. `D:\\Projects\\OpenSolen\\workspace\\sub`) into
    its WSL2 mount path (`/mnt/d/Projects/OpenSolen/workspace/sub`).
    Rejects UNC paths, relative paths, and non-drive paths cleanly.
    """
    raw = str(path or "").strip()
    if not raw or "\x00" in raw:
        raise TerminalPolicyError("Invalid empty or null-containing path for WSL2.")
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise TerminalPolicyError(f"UNC paths are not supported for WSL2 isolation: '{raw}'.")

    match = _WINDOWS_DRIVE_RE.match(raw)
    if not match:
        raise TerminalPolicyError(
            f"Path '{raw}' must be a Windows drive path (e.g. 'D:\\\\Projects\\\\OpenSolen\\\\workspace') for WSL2 isolation."
        )

    drive = match.group(1).lower()
    remainder = (match.group(2) or "").replace("\\", "/")
    parts = [part for part in remainder.split("/") if part]
    if any(part == ".." for part in parts):
        raise TerminalPolicyError("Path traversal ('..') is forbidden in WSL2 path.")
    if not parts:
        return f"/mnt/{drive}"
    return f"/mnt/{drive}/" + "/".join(parts)


def build_docker_run_argv(
    executable_name: str,
    args: list[str],
    workspace_root: Path,
    jailed_cwd: Path,
    *,
    container_name: Optional[str] = None,
) -> tuple[str, list[str], dict[str, Any]]:
    """
    Construct a hardened `docker run` argv list (zero shell interpolation) with
    validated resource caps, read-only rootfs, dropped capabilities, workspace-only
    bind mount, and optional network isolation.
    """
    try:
        image = validate_terminal_docker_image(settings.terminal_docker_image)
        network = validate_terminal_docker_network(settings.terminal_docker_network)
        memory = validate_terminal_docker_memory(settings.terminal_docker_memory)
        cpus = validate_terminal_docker_cpus(settings.terminal_docker_cpus)
        pids_limit = validate_terminal_docker_pids_limit(settings.terminal_docker_pids_limit)
    except ValueError as exc:
        raise TerminalPolicyError(str(exc)) from exc

    resolved_root = workspace_root.resolve()
    resolved_cwd = jailed_cwd.resolve()
    try:
        rel_cwd = resolved_cwd.relative_to(resolved_root)
    except ValueError as exc:
        raise TerminalPolicyError("Working directory escapes the sandboxed OpenSolen workspace.") from exc

    if rel_cwd == Path("."):
        container_cwd = "/workspace"
    else:
        container_cwd = "/workspace/" + rel_cwd.as_posix()

    cname = container_name or f"opensolen-term-{uuid.uuid4().hex[:12]}"
    argv = [
        "docker",
        "run",
        "--rm",
        "--name",
        cname,
        "--network",
        network,
        "--read-only",
        "--tmpfs",
        "/tmp:rw,noexec,nosuid,size=64m",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--pids-limit",
        str(pids_limit),
        "--memory",
        memory,
        "--cpus",
        str(cpus),
        "--mount",
        f"type=bind,source={resolved_root},target=/workspace",
        "-w",
        container_cwd,
        image,
        executable_name,
        *args,
    ]
    meta = {
        "docker_image": image,
        "docker_network": network,
    }
    return cname, argv, meta


def build_wsl_exec_argv(
    executable_name: str,
    args: list[str],
    jailed_cwd: Path,
) -> tuple[list[str], dict[str, Any]]:
    """
    Construct a hardened `wsl.exe` argv list using `--cd` and `--exec` with
    zero shell wrapper to prevent flag or shell injection.
    """
    try:
        distro = validate_terminal_wsl_distro(settings.terminal_wsl_distro)
    except ValueError as exc:
        raise TerminalPolicyError(str(exc)) from exc

    wsl_cwd = windows_path_to_wsl_path(jailed_cwd)
    argv = ["wsl.exe"]
    if distro:
        argv.extend(["-d", distro])
    argv.extend(["--cd", wsl_cwd, "--exec", executable_name, *args])
    meta: dict[str, Any] = {}
    if distro:
        meta["wsl_distro"] = distro
    return argv, meta


async def _cleanup_docker_container(container_name: str) -> None:
    """Force-remove a timed-out or cancelled ephemeral Docker container."""
    proc: Optional[asyncio.subprocess.Process] = None
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "rm",
            "-f",
            container_name,
            env=build_sanitized_env(),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        await asyncio.wait_for(proc.wait(), timeout=5.0)
    except Exception:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
            except Exception:
                pass


async def _terminate_process_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if os.name == "nt" and proc.pid:
            killer = await asyncio.create_subprocess_exec(
                "taskkill",
                "/F",
                "/T",
                "/PID",
                str(proc.pid),
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(killer.wait(), timeout=5.0)
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
    try:
        await asyncio.wait_for(proc.wait(), timeout=5.0)
    except Exception:
        pass


def _cap_output(stdout_bytes: bytes, stderr_bytes: bytes, max_bytes: int) -> tuple[str, str, bool]:
    total = len(stdout_bytes) + len(stderr_bytes)
    if total <= max_bytes:
        return (
            stdout_bytes.decode("utf-8", errors="replace"),
            stderr_bytes.decode("utf-8", errors="replace"),
            False,
        )

    # Split budget proportionally while reserving room for marker
    stdout_budget = min(len(stdout_bytes), max(max_bytes // 2, max_bytes - len(stderr_bytes)))
    stderr_budget = max(0, max_bytes - stdout_budget)

    out_str = stdout_bytes[:stdout_budget].decode("utf-8", errors="replace")
    err_str = stderr_bytes[:stderr_budget].decode("utf-8", errors="replace")

    if len(stdout_bytes) > stdout_budget:
        out_str = out_str.rstrip() + "\n[truncated]"
    if len(stderr_bytes) > stderr_budget:
        err_str = err_str.rstrip() + "\n[truncated]"
    return out_str, err_str, True


async def execute_terminal_command(
    *,
    executable: str,
    args: Optional[list[str]] = None,
    cwd: Optional[str] = None,
    timeout_seconds: Optional[int] = None,
    cancel_event: Optional[asyncio.Event] = None,
) -> dict[str, Any]:
    """
    Execute a validated, allowlisted command inside the jailed OpenSolen workspace
    via the configured isolation backend (`local`, `docker`, `wsl`, or `auto`)
    using `asyncio.create_subprocess_exec` (never `shell=True`).
    """
    try:
        configured_mode = validate_terminal_isolation_mode(settings.terminal_isolation_mode)
    except ValueError as exc:
        raise TerminalPolicyError(str(exc)) from exc

    # Resolve effective backend (fail-closed for explicit docker/wsl)
    if configured_mode == "local":
        effective_backend = "local"
    else:
        iso_status = await get_terminal_isolation_status()
        effective_backend = str(iso_status.get("effective_mode") or "unavailable")
        if effective_backend == "unavailable":
            reason_msg = str(
                iso_status.get("reason")
                or f"Terminal isolation backend '{configured_mode}' is unavailable."
            )
            raise TerminalPolicyError(
                reason_msg,
                recovery_payload={
                    "recovery_required": True,
                    "requested_mode": configured_mode,
                    "reason": reason_msg,
                },
            )

    # Run identical pre-flight security validation for ALL backends
    resolved_bin, validated_args, jailed_cwd = validate_terminal_command(
        executable, args, cwd, backend=effective_backend
    )
    workspace_root = settings.workspace_path.resolve()

    default_timeout = max(1, int(settings.terminal_timeout_seconds))
    effective_timeout = min(
        HARD_MAX_TIMEOUT_SECONDS,
        max(1, int(timeout_seconds)) if timeout_seconds is not None else default_timeout,
    )
    max_output_bytes = max(1024, int(settings.terminal_max_output_bytes))
    sanitized_env = build_sanitized_env()

    container_name: Optional[str] = None
    isolation_meta: dict[str, Any] = {}
    subprocess_cwd: Optional[str] = str(jailed_cwd)

    if effective_backend == "docker":
        container_name, launch_argv, isolation_meta = build_docker_run_argv(
            resolved_bin,
            validated_args,
            workspace_root,
            jailed_cwd,
        )
        subprocess_cwd = None
    elif effective_backend == "wsl":
        launch_argv, isolation_meta = build_wsl_exec_argv(
            resolved_bin,
            validated_args,
            jailed_cwd,
        )
        subprocess_cwd = None
    else:
        launch_argv = [resolved_bin, *validated_args]

    started = time.monotonic()
    timed_out = False

    proc = await asyncio.create_subprocess_exec(
        *launch_argv,
        cwd=subprocess_cwd,
        env=sanitized_env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    comm_task = asyncio.create_task(proc.communicate())
    cancel_task = (
        asyncio.create_task(cancel_event.wait()) if cancel_event is not None else None
    )

    stdout_bytes = b""
    stderr_bytes = b""
    try:
        wait_set = {comm_task}
        if cancel_task is not None:
            wait_set.add(cancel_task)
        done, _pending = await asyncio.wait(
            wait_set,
            timeout=float(effective_timeout),
            return_when=asyncio.FIRST_COMPLETED,
        )
        if not done:
            timed_out = True
            await _terminate_process_tree(proc)
            if container_name is not None:
                await _cleanup_docker_container(container_name)
            comm_task.cancel()
            try:
                stdout_bytes, stderr_bytes = await comm_task
            except (asyncio.CancelledError, Exception):
                pass
        elif cancel_task is not None and cancel_task in done and not comm_task.done():
            await _terminate_process_tree(proc)
            if container_name is not None:
                await _cleanup_docker_container(container_name)
            comm_task.cancel()
            try:
                await comm_task
            except (asyncio.CancelledError, Exception):
                pass
            raise asyncio.CancelledError("Terminal command cancelled.")
        else:
            stdout_bytes, stderr_bytes = await comm_task
    finally:
        if cancel_task is not None and not cancel_task.done():
            cancel_task.cancel()

    duration_ms = int((time.monotonic() - started) * 1000)
    stdout_str, stderr_str, truncated = _cap_output(
        stdout_bytes, stderr_bytes, max_output_bytes
    )

    exit_code = -1 if timed_out else (int(proc.returncode) if proc.returncode is not None else -1)
    ok = (not timed_out) and exit_code == 0

    logger.info(
        "Terminal command finished: backend=%s exe=%s cwd=%s exit_code=%s duration_ms=%d timed_out=%s truncated=%s",
        effective_backend,
        executable,
        jailed_cwd,
        exit_code,
        duration_ms,
        timed_out,
        truncated,
    )

    result: dict[str, Any] = {
        "ok": ok,
        "executable": executable,
        "args": validated_args,
        "cwd": str(jailed_cwd),
        "exit_code": exit_code,
        "stdout": redact_text(stdout_str),
        "stderr": redact_text(stderr_str),
        "duration_ms": duration_ms,
        "timed_out": timed_out,
        "truncated": truncated,
        "isolation_backend": effective_backend,
    }
    result.update(isolation_meta)
    return result
