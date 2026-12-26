"""
Bundled Node.js / npm / npx runtime resolution helpers for OpenSolen.

Ensures optional packs (such as the Web Browser Agent / Playwright pack) and
stdio MCP servers prefer the staged Node.js runtime shipped with OpenSolen
(`OPENSOLEN_NODE_BIN` and its sibling `npx.cmd` / `npm.cmd` /
`node_modules/npm/bin/npx-cli.js`) before falling back to system `PATH` in dev
mode.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
from typing import Optional

from app.core.config import BACKEND_ROOT


def _candidate_node_dirs() -> list[Path]:
    """Return candidate bundled Node directories in strict priority order."""
    dirs: list[Path] = []
    seen: set[str] = set()

    def _add(path: Optional[Path]) -> None:
        if path is None:
            return
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        key = str(resolved).lower()
        if key not in seen and resolved.is_dir():
            seen.add(key)
            dirs.append(resolved)

    env_node_bin = str(os.environ.get("OPENSOLEN_NODE_BIN") or "").strip()
    if env_node_bin:
        p = Path(env_node_bin)
        if p.is_file():
            _add(p.parent)
        elif p.is_dir():
            _add(p)

    opensolen_root = str(os.environ.get("OPENSOLEN_ROOT") or "").strip()
    roots: list[Optional[Path]] = [
        Path(opensolen_root) if opensolen_root else None,
        BACKEND_ROOT.parent,
        BACKEND_ROOT.parent.parent,
    ]
    for root in roots:
        if root is not None:
            _add(root / "runtime" / "node")

    return dirs


def resolve_node_executable() -> Optional[str]:
    """Resolve bundled `node.exe`/`node` first, falling back to system PATH in dev mode."""
    env_node_bin = str(os.environ.get("OPENSOLEN_NODE_BIN") or "").strip()
    if env_node_bin:
        p = Path(env_node_bin)
        if p.is_file():
            return str(p.resolve())

    exe_names = ("node.exe", "node") if os.name == "nt" else ("node", "node.exe")
    for node_dir in _candidate_node_dirs():
        for exe_name in exe_names:
            candidate = node_dir / exe_name
            if candidate.is_file():
                return str(candidate.resolve())

    for exe_name in exe_names:
        found = shutil.which(exe_name)
        if found:
            return found
    return None


def resolve_npx_executable() -> Optional[str]:
    """Resolve bundled `npx.cmd` / `npx` / `node_modules/npm/bin/npx-cli.js` first, then PATH."""
    npx_names = ("npx.cmd", "npx.exe", "npx") if os.name == "nt" else ("npx", "npx.cmd", "npx.exe")
    for node_dir in _candidate_node_dirs():
        for exe_name in npx_names:
            candidate = node_dir / exe_name
            if candidate.is_file():
                return str(candidate.resolve())
        npx_cli = node_dir / "node_modules" / "npm" / "bin" / "npx-cli.js"
        if npx_cli.is_file():
            return str(npx_cli.resolve())

    for exe_name in npx_names:
        found = shutil.which(exe_name)
        if found:
            return found
    return None


def resolve_npx_command(extra_args: Optional[list[str]] = None) -> Optional[tuple[str, list[str]]]:
    """
    Build an executable `(command, args)` pair for running `npx`.

    If `resolve_npx_executable()` locates `npx-cli.js` (e.g., when only `node.exe`
    + `node_modules/npm/bin/npx-cli.js` is present), invokes it directly via
    `resolve_node_executable()` without needing `cmd.exe`.
    """
    args = list(extra_args or [])
    npx_target = resolve_npx_executable()
    if not npx_target:
        return None
    if npx_target.lower().endswith(".js"):
        node_bin = resolve_node_executable()
        if not node_bin:
            return None
        return node_bin, [npx_target, *args]
    return npx_target, args


def prepend_bundled_node_to_env(env: dict[str, str]) -> dict[str, str]:
    """Prepend the bundled Node directory (if present) to `env['PATH']`."""
    node_dirs = _candidate_node_dirs()
    if not node_dirs:
        return env
    node_dir_str = str(node_dirs[0])
    existing_path = env.get("PATH") or env.get("Path") or ""
    parts = [p for p in existing_path.split(os.pathsep) if p]
    norm_target = os.path.normcase(os.path.normpath(node_dir_str))
    already_first = bool(parts) and os.path.normcase(os.path.normpath(parts[0])) == norm_target
    if not already_first:
        filtered = [p for p in parts if os.path.normcase(os.path.normpath(p)) != norm_target]
        env["PATH"] = os.pathsep.join([node_dir_str, *filtered])
    return env
