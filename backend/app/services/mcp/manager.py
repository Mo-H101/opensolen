"""
Multi-server MCP Python SDK v2.3.0+ client manager for OpenSolen (Phase 4).

Loads server definitions strictly from `backend/mcp_servers.json` on disk and
manages long-lived `mcp.Client(..., mode="auto")` sessions across:
- `streamable-http` (shared `httpx2.AsyncClient` pool)
- `stdio` (`StdioServerParameters`)
- `chain` (ordered priority fallback chain across multiple MCP providers, e.g.
  unified Web Search: You.com → DuckDuckGo → SearXNG)

Security & Reliability:
- Server commands, args, URLs, and env passthrough live exclusively in
  `mcp_servers.json`; UI APIs may only toggle `enabled` or trigger `reconnect`.
- Every discovered tool is filtered through `app.services.mcp.policy` before
  being exposed to the LLM, and checked again before execution.
- Any single server failing to connect records `last_error` and degrades
  gracefully without affecting other servers or OpenSolen startup.
- Preserves Phase 2 `memory__` tool namespacing and `status()` / `reconnect()`
  compatibility for Basic Memory.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import tempfile
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import httpx2

if TYPE_CHECKING:
    from mcp.client.stdio import StdioServerParameters

from app.core.config import BACKEND_ROOT, settings
from app.services.mcp.policy import is_tool_denied, requires_approval
from app.services.mcp.security import mcp_pin_store
from app.services.redaction import redact_text
from app.services.security.ssrf_proxy import get_playwright_quarantine_dir, ssrf_proxy

logger = logging.getLogger(__name__)

_SAFE_NAME_RE = re.compile(r"[^a-zA-Z0-9_-]+")

# Strict minimal allowlist of base environment keys for stdio MCP child processes (SPEC_04)
_BASE_STDIO_ENV_KEYS: tuple[str, ...] = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "COMSPEC",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "LANG",
    "PYTHONUTF8",
    "PYTHONIOENCODING",
    "NODE_ENV",
    "HOME",
)

# Internal OpenSolen / router secrets that must NEVER be passed through to child MCP subprocesses
_BLOCKED_CHILD_ENV_KEYS: frozenset[str] = frozenset(
    {
        "IPC_TOKEN",
        "ROUTER_TOKEN",
        "OPENSOLEN_IPC_TOKEN",
        "OPENSOLEN_ROUTER_TOKEN",
        "OPENSOLEN_ACCESS_TOKEN",
        "OPENSOLEN_ACCESS_PASSPHRASE_HASH",
        "FREELLMAPI_API_KEY",
        "ENCRYPTION_KEY",
        "REMOTE_SESSION_HMAC_KEY",
    }
)

_SEARCH_FAILURE_MARKERS: tuple[str, ...] = (
    "no results were found",
    "no results found",
    "bot detection",
    "tls fingerprint",
    "rate limit",
    "too many requests",
    "quota exceeded",
    "access denied",
    "unauthorized",
    "forbidden",
    "captcha",
    "blocked by",
)


def _to_openai_tool_name(server_id: str, raw_name: str) -> str:
    cleaned_server = _SAFE_NAME_RE.sub("_", server_id.strip()).strip("_") or "mcp"
    cleaned_tool = _SAFE_NAME_RE.sub("_", raw_name.strip()).strip("_") or "tool"
    return f"{cleaned_server}__{cleaned_tool}"


def _build_stdio_env(
    env_passthrough: Optional[list[str]],
    server_env: Optional[dict[str, Any]] = None,
    *,
    vault_secrets: Optional[dict[str, str]] = None,
) -> dict[str, str]:
    """
    Build a strict allowlist-only environment for stdio MCP child processes:
    ONLY `_BASE_STDIO_ENV_KEYS` plus that specific MCP server's own configured
    `env` / `env_passthrough` entries (never inheriting unrelated API keys or
    internal `ipc_token`/`router_token` secrets).
    """
    env: dict[str, str] = {}
    for key in _BASE_STDIO_ENV_KEYS:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val

    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")

    if isinstance(env_passthrough, list):
        for key in env_passthrough:
            k = str(key).strip()
            if not k or k.upper() in _BLOCKED_CHILD_ENV_KEYS:
                continue
            val = None
            if vault_secrets is not None and k in vault_secrets:
                val = vault_secrets[k]
            else:
                val = os.environ.get(k)
            if val is not None:
                env[k] = str(val)

    if isinstance(server_env, dict):
        for key, raw_val in server_env.items():
            k = str(key).strip()
            if not k or k.upper() in _BLOCKED_CHILD_ENV_KEYS or raw_val is None:
                continue
            env[k] = str(raw_val)

    return env


def _resolve_backend_dir(raw_path: str, base_dir: Optional[Path] = None) -> Path:
    """Resolve a relative path against `backend/` (or `base_dir`) and ensure it exists."""
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        candidate = (base_dir or BACKEND_ROOT) / candidate
    resolved = candidate.resolve()
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _discover_playwright_chromium_executable(packs_dir: Optional[Path] = None) -> Optional[Path]:
    """Locate the Chromium executable installed by the `browser-playwright` optional pack."""
    pw_root = ((packs_dir or settings.packs_path) / "browser-playwright").resolve()
    if not pw_root.is_dir():
        return None
    exe_names = (
        ("chrome.exe", "chrome-headless-shell.exe", "headless_shell.exe")
        if os.name == "nt"
        else ("chrome", "chromium", "chrome-headless-shell", "headless_shell")
    )
    for target_name in exe_names:
        try:
            for candidate in sorted(pw_root.rglob(target_name)):
                if candidate.is_file():
                    return candidate.resolve()
        except OSError:
            continue
    return None


def _resolve_stdio_command(command: str) -> str:
    """Resolve bundled Node/npx binaries when not installed globally on PATH."""
    cleaned = (command or "").strip()
    if not cleaned:
        return cleaned
    if os.name == "nt" and cleaned.lower() == "npx":
        npx_cmd = shutil.which("npx.cmd")
        if npx_cmd:
            return npx_cmd
    if shutil.which(cleaned):
        return cleaned

    lower = cleaned.lower()
    if lower in ("node", "node.exe", "npx", "npx.cmd"):
        roots = [
            Path(os.environ.get("OPENSOLEN_ROOT", "")).resolve()
            if os.environ.get("OPENSOLEN_ROOT")
            else None,
            BACKEND_ROOT.parent,
            BACKEND_ROOT.parent.parent,
        ]
        exe_names = (
            ("node.exe", "node")
            if lower.startswith("node")
            else ("npx.cmd", "npx.exe", "npx")
        )
        for root in roots:
            if root is None:
                continue
            node_dir = root / "runtime" / "node"
            for exe_name in exe_names:
                candidate = node_dir / exe_name
                if candidate.is_file():
                    return str(candidate)
    return cleaned


def _build_stdio_server_params(
    server_config: dict[str, Any],
    *,
    server_id: str = "stdio",
    base_dir: Optional[Path] = None,
    proxy_port: Optional[int] = None,
    quarantine_downloads_dir: Optional[Path] = None,
    cdp_endpoint: Optional[str] = None,
) -> StdioServerParameters:
    """
    Construct StdioServerParameters from a server config entry, resolving any
    relative `cwd` or `--output-dir` paths against the backend directory and
    ensuring those directories exist before spawning the subprocess.

    For Playwright MCP servers:
    - When `cdp_endpoint` is provided (desktop embedded WebView2), attaches via
      `--cdp-endpoint=<cdp_url>` without `--headless`.
    - Otherwise (headless CI / remote web fallback), enforces SSRF proxy routing,
      `--isolated`, `--headless`, `--proxy-bypass-list=<-loopback>`, and an
      isolated downloads quarantine dir.
    """
    command = _resolve_stdio_command(str(server_config.get("command") or "").strip())
    if not command:
        raise ValueError(f"Server '{server_id}' is missing a stdio command.")

    raw_args = server_config.get("args") or []
    input_args = [str(a) for a in raw_args] if isinstance(raw_args, list) else []

    is_playwright = (
        str(server_id or "").strip().lower() == "playwright"
        or any("@playwright/mcp" in a.lower() for a in input_args)
    )

    resolved_args: list[str] = []
    has_output_dir = False
    idx = 0
    while idx < len(input_args):
        arg = input_args[idx]
        if is_playwright and (
            arg.startswith("--proxy-server=")
            or arg.startswith("--proxy-bypass-list=")
            or arg.startswith("--proxy-bypass=")
        ):
            idx += 1
            continue
        if is_playwright and arg in ("--proxy-server", "--proxy-bypass-list", "--proxy-bypass"):
            idx += 2
            continue
        if arg.startswith("--output-dir="):
            has_output_dir = True
            raw_out = arg[len("--output-dir="):].strip()
            if raw_out:
                out_dir = _resolve_backend_dir(raw_out, base_dir=base_dir)
                resolved_args.append(f"--output-dir={out_dir}")
            else:
                resolved_args.append(arg)
            idx += 1
        elif arg == "--output-dir" and idx + 1 < len(input_args):
            has_output_dir = True
            raw_out = input_args[idx + 1].strip()
            resolved_args.append(arg)
            if raw_out:
                out_dir = _resolve_backend_dir(raw_out, base_dir=base_dir)
                resolved_args.append(str(out_dir))
            else:
                resolved_args.append(input_args[idx + 1])
            idx += 2
        else:
            resolved_args.append(arg)
            idx += 1

    # Always bind the filesystem MCP server to the active configured workspace_path
    if str(server_id or "").strip().lower() == "filesystem":
        ws_path = settings.workspace_path.resolve()
        ws_path.mkdir(parents=True, exist_ok=True)
        if resolved_args and not resolved_args[-1].startswith("-") and "@modelcontextprotocol/server-filesystem" not in resolved_args[-1]:
            resolved_args[-1] = str(ws_path)
        else:
            resolved_args.append(str(ws_path))

    raw_cwd = str(server_config.get("cwd") or "").strip()
    resolved_cwd: Optional[Path] = (
        _resolve_backend_dir(raw_cwd, base_dir=base_dir) if raw_cwd else None
    )

    env = _build_stdio_env(
        server_config.get("env_passthrough"),
        server_env=server_config.get("env") if isinstance(server_config.get("env"), dict) else None,
    )

    if is_playwright:
        cleaned_cdp = str(cdp_endpoint or "").strip() or None
        qdir = (quarantine_downloads_dir or get_playwright_quarantine_dir()).resolve()
        qdir.mkdir(parents=True, exist_ok=True)
        env["OPENSOLEN_DOWNLOADS_QUARANTINE_DIR"] = str(qdir)
        if not has_output_dir:
            resolved_args.append(f"--output-dir={qdir}")

        if cleaned_cdp:
            # Attach directly to the live desktop embedded WebView2 browser via CDP:
            # strip headless/isolated/executable/cdp-endpoint flags so Playwright drives
            # the visible embedded browser rather than spawning a hidden Chromium instance.
            filtered_args: list[str] = []
            skip_next = False
            for a in resolved_args:
                if skip_next:
                    skip_next = False
                    continue
                if a in ("--cdp-endpoint", "--executable-path"):
                    skip_next = True
                    continue
                if (
                    a in ("--headless", "--isolated")
                    or a.startswith("--cdp-endpoint=")
                    or a.startswith("--executable-path=")
                ):
                    continue
                filtered_args.append(a)
            filtered_args.append(f"--cdp-endpoint={cleaned_cdp}")
            resolved_args = filtered_args
        else:
            if "--isolated" not in resolved_args:
                resolved_args.append("--isolated")
            if "--headless" not in resolved_args:
                resolved_args.append("--headless")
            pw_pack_dir = (settings.packs_path / "browser-playwright").resolve()
            if pw_pack_dir.is_dir():
                env["PLAYWRIGHT_BROWSERS_PATH"] = str(pw_pack_dir)
            has_exec_path = any(
                a == "--executable-path" or a.startswith("--executable-path=")
                for a in resolved_args
            )
            chrome_exe = _discover_playwright_chromium_executable()
            if chrome_exe is not None:
                env["PLAYWRIGHT_MCP_EXECUTABLE_PATH"] = str(chrome_exe)
                if not has_exec_path:
                    resolved_args.append(f"--executable-path={chrome_exe}")
            active_proxy_port = proxy_port if proxy_port is not None else ssrf_proxy.port
            if active_proxy_port is not None:
                proxy_url = f"http://127.0.0.1:{int(active_proxy_port)}"
                resolved_args.append(f"--proxy-server={proxy_url}")
                env["PLAYWRIGHT_MCP_PROXY_SERVER"] = proxy_url
                # Pass bypass via env var so Windows cmd.exe (npx.cmd) never interprets '<' or '>' as redirection
                env["PLAYWRIGHT_MCP_PROXY_BYPASS"] = "<-loopback>"

    from mcp.client.stdio import StdioServerParameters

    return StdioServerParameters(
        command=command,
        args=resolved_args,
        env=env,
        cwd=resolved_cwd,
    )


_SCHEMA_STRIP_KEYS: frozenset[str] = frozenset(
    {"$schema", "additionalProperties", "title", "examples"}
)

CORE_ALWAYS_ATTACHED_SERVERS: frozenset[str] = frozenset({"web_search", "memory"})

_SERVER_INTENT_PATTERNS: dict[str, re.Pattern[str]] = {
    "playwright": re.compile(
        r"(?:https?://|www\.|\b[a-z0-9-]+\.(?:com|org|net|io|dev|ai|gov|edu|co|app)\b|"
        r"\b(?:browse|browser|screenshot|screen\s*shot|capture|website|webpage|web\s*page|"
        r"click|navigate|playwright|open\s+(?:the\s+)?(?:site|page|url|link)|render|dom)\b)",
        re.IGNORECASE,
    ),
    "filesystem": re.compile(
        r"\b(?:file|files|folder|directory|workspace|disk|read\s+file|write\s+file|"
        r"list\s+files|csv|json|yaml|toml|script|codebase|local\s+path)\b",
        re.IGNORECASE,
    ),
    "github": re.compile(
        r"\b(?:github|repo|repository|repositories|pull\s*request|\bpr\b|issues?|commit|branch|workflow)\b",
        re.IGNORECASE,
    ),
    "email": re.compile(
        r"\b(?:email|e-mail|inbox|imap|smtp|gmail|unread\s+mail|send\s+mail|mailbox)\b",
        re.IGNORECASE,
    ),
}


def compact_tool_description(text: str, max_chars: int = 160) -> str:
    """Collapse whitespace and cleanly trim a tool or property description."""
    cleaned = " ".join(str(text or "").split()).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    cut = cleaned[: max_chars - 1].rsplit(" ", 1)[0].rstrip(",;:-")
    if len(cut) < max_chars // 2:
        cut = cleaned[: max_chars - 1]
    return f"{cut}…"


def _compact_schema_node(node: Any, *, max_prop_desc: int = 100) -> Any:
    if isinstance(node, list):
        return [_compact_schema_node(item, max_prop_desc=max_prop_desc) for item in node]
    if not isinstance(node, dict):
        return node

    compacted: dict[str, Any] = {}
    for key, value in node.items():
        if key in _SCHEMA_STRIP_KEYS:
            continue
        if key == "description" and isinstance(value, str):
            trimmed = compact_tool_description(value, max_chars=max_prop_desc)
            if trimmed:
                compacted[key] = trimmed
            continue
        if key == "properties" and isinstance(value, dict):
            compacted[key] = {
                prop_name: _compact_schema_node(prop_schema, max_prop_desc=max_prop_desc)
                for prop_name, prop_schema in value.items()
            }
            continue
        compacted[key] = _compact_schema_node(value, max_prop_desc=max_prop_desc)
    return compacted


def compact_json_schema(schema: Any, *, max_prop_desc: int = 100) -> dict[str, Any]:
    """
    Strip redundant JSON Schema bloat ($schema, additionalProperties, title,
    examples) and trim long property descriptions while preserving required
    fields, types, enums, and core semantics.
    """
    if not isinstance(schema, dict):
        return {"type": "object", "properties": {}}
    compacted = _compact_schema_node(schema, max_prop_desc=max_prop_desc)
    if not isinstance(compacted, dict):
        return {"type": "object", "properties": {}}
    if "type" not in compacted:
        compacted["type"] = "object"
    return compacted


def _extract_message_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [
            str(item.get("text") or "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        return " ".join(p for p in parts if p)
    return ""


def select_relevant_server_ids(
    messages: list[dict[str, Any]],
    *,
    agent_mode: bool = False,
    browser_open: bool = False,
) -> Optional[set[str]]:
    """
    Decide which MCP server IDs to attach for a turn.

    - Agent Mode ON: returns None (attach all enabled connected servers).
    - Standard Chat: always attach core servers (`web_search`, `memory`), and
      attach heavy servers (`playwright`, `filesystem`, `github`, `email`) only
      when recent user turns match intent signals OR an earlier message in the
      conversation already invoked a tool from that server.
    """
    if agent_mode:
        return None

    from app.services.chat.smart_intent import needs_live_browser

    selected: set[str] = set(CORE_ALWAYS_ATTACHED_SERVERS)
    recent_user_texts: list[str] = []

    for msg in messages:
        role = str(msg.get("role") or "").lower()
        if role == "tool":
            tname = str(msg.get("name") or "")
            if "__" in tname:
                selected.add(tname.split("__", 1)[0])
        elif role == "assistant" and isinstance(msg.get("tool_calls"), list):
            for tc in msg["tool_calls"]:
                fn = tc.get("function") if isinstance(tc, dict) else None
                tname = str((fn or {}).get("name") or "")
                if "__" in tname:
                    selected.add(tname.split("__", 1)[0])
        elif role == "user":
            txt = _extract_message_text(msg.get("content"))
            if txt:
                recent_user_texts.append(txt)

    latest_user_text = recent_user_texts[-1] if recent_user_texts else ""
    if latest_user_text and needs_live_browser(latest_user_text, browser_open=browser_open):
        selected.add("playwright")

    combined_text = "\n".join(recent_user_texts[-4:])
    if combined_text:
        for server_id, pattern in _SERVER_INTENT_PATTERNS.items():
            if pattern.search(combined_text):
                selected.add(server_id)

    return selected


def _schema_types(prop_schema: Any) -> set[str]:
    if not isinstance(prop_schema, dict):
        return set()
    raw = prop_schema.get("type")
    if isinstance(raw, str):
        return {raw.lower()}
    if isinstance(raw, list):
        return {str(t).lower() for t in raw if t}
    return set()


_FILESYSTEM_SINGLE_PATH_KEYS: tuple[str, ...] = (
    "path",
    "source",
    "destination",
    "directory",
    "dir",
    "file_path",
    "target",
)


def _resolve_relative_workspace_path(raw_path: str, workspace_root: Path) -> str:
    """
    Resolve a relative path against *workspace_root*, strictly rejecting `..` or
    symlink escapes outside *workspace_root*. Leaves already-absolute paths intact.
    """
    cleaned = (raw_path or "").strip()
    if not cleaned:
        return raw_path
    p = Path(cleaned)
    if p.is_absolute():
        return cleaned
    root = workspace_root.resolve()
    candidate = (root / p).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError(
            f"Blocked relative filesystem path '{cleaned}': escapes workspace directory."
        )
    return str(candidate)


def resolve_filesystem_tool_arguments(
    args: dict[str, Any],
    *,
    workspace_dir: Optional[Path] = None,
) -> dict[str, Any]:
    """
    Resolve relative `path`/`source`/`destination`/`paths[]` arguments for the
    `filesystem` MCP server against `workspace_dir` after verifying no traversal
    or symlink escape.
    """
    if not isinstance(args, dict):
        return {}
    root = (workspace_dir or settings.workspace_path).resolve()
    updated = dict(args)
    for key in _FILESYSTEM_SINGLE_PATH_KEYS:
        val = updated.get(key)
        if isinstance(val, str) and val.strip():
            updated[key] = _resolve_relative_workspace_path(val, root)
    paths_val = updated.get("paths")
    if isinstance(paths_val, list):
        resolved_list: list[Any] = []
        for item in paths_val:
            if isinstance(item, str) and item.strip():
                resolved_list.append(_resolve_relative_workspace_path(item, root))
            else:
                resolved_list.append(item)
        updated["paths"] = resolved_list
    return updated


def coerce_tool_arguments(
    raw_name: str,
    args: dict[str, Any],
    schema: Optional[dict[str, Any]],
) -> tuple[dict[str, Any], list[str]]:
    """
    Sanitize and coerce model-supplied MCP tool arguments against `inputSchema`:
    - Drop undeclared top-level keys when `properties` is present and
      `additionalProperties` is not explicitly True.
    - Coerce stringified booleans ("true"/"false") and numbers.
    - Sanitize `filename` for screenshot tools to a safe basename.
    """
    if not isinstance(args, dict):
        return {}, []

    working = dict(args)
    dropped: list[str] = []

    props = schema.get("properties") if isinstance(schema, dict) else None
    if isinstance(props, dict) and props:
        allow_extra = schema.get("additionalProperties") is True
        if not allow_extra:
            for key in list(working.keys()):
                if key not in props:
                    working.pop(key, None)
                    dropped.append(key)

        for key, value in list(working.items()):
            prop_schema = props.get(key)
            types = _schema_types(prop_schema)
            if isinstance(value, str):
                stripped = value.strip()
                low = stripped.lower()
                if "boolean" in types:
                    if low in ("true", "yes", "1"):
                        working[key] = True
                    elif low in ("false", "no", "0"):
                        working[key] = False
                elif "integer" in types:
                    try:
                        working[key] = int(stripped)
                    except ValueError:
                        try:
                            fval = float(stripped)
                            if fval.is_integer():
                                working[key] = int(fval)
                        except ValueError:
                            pass
                elif "number" in types:
                    try:
                        working[key] = float(stripped)
                    except ValueError:
                        pass

    # Screenshot filename path-safety guard
    if (raw_name or "").endswith("take_screenshot") and "filename" in working:
        raw_fn = str(working.get("filename") or "").strip()
        safe_name = Path(raw_fn.replace("\\", "/")).name if raw_fn else ""
        if not safe_name or safe_name in (".", "..") or ".." in safe_name:
            working.pop("filename", None)
        else:
            working["filename"] = safe_name

    return working, dropped


def _format_expected_params_hint(schema: Optional[dict[str, Any]]) -> str:
    if not isinstance(schema, dict):
        return ""
    props = schema.get("properties")
    if not isinstance(props, dict) or not props:
        return ""
    required = set(schema.get("required") or []) if isinstance(schema.get("required"), list) else set()
    names = [f"{k}*" if k in required else k for k in sorted(props.keys())]
    return f"Expected parameters: {', '.join(names)}"


def _format_connection_error(
    exc: BaseException,
    *,
    server_id: str,
    transport_type: str,
    target: str = "",
) -> str:
    """
    Unwrap Python 3.11+ / anyio ExceptionGroup wrappers so the UI shows the
    real root cause (e.g. connection refused on a local HTTP port) instead of
    'unhandled errors in a TaskGroup (1 sub-exception)'.
    """
    current: BaseException = exc
    while isinstance(current, BaseExceptionGroup) and current.exceptions:
        current = current.exceptions[0]

    cls_name = current.__class__.__name__
    detail = str(current).strip()

    if isinstance(current, (TimeoutError, asyncio.TimeoutError)):
        if transport_type == "streamable-http" and target:
            return f"Timed out connecting to {target}. Verify the local server is running."
        return f"Timed out starting '{server_id}' ({transport_type})."

    if (
        cls_name in {"ConnectError", "ConnectionRefusedError", "RemoteProtocolError"}
        or "All connection attempts failed" in detail
        or "ConnectError" in detail
    ):
        if target:
            return f"Cannot connect to {target} — start the local server first."
        return f"Cannot connect to '{server_id}' — local server is not running."

    if isinstance(current, FileNotFoundError) or "[WinError 2]" in detail:
        cmd_name = Path((target or "").strip()).name.lower() if target else ""
        sid = (server_id or "").strip().lower()
        if sid == "playwright":
            return "Install Web Browser Pack in Optional Packs (or install Node.js / npx)"
        if cmd_name in ("npx", "npx.cmd", "npx.exe", "node", "node.exe", "npm", "npm.cmd"):
            return "Requires Node.js / npx"
        if cmd_name in ("uvx", "uvx.exe", "uv", "uv.exe"):
            return "Requires uv / uvx"
        return f"Requires '{cmd_name or sid or 'command'}' on PATH"

    return detail or cls_name


IMAGE_CAPTURED_PLACEHOLDER = "[Image captured and displayed inline to the user in chat]"

_SCREENSHOT_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]|/)?[^\s\"'`<>|*?\n]+?\.(?:png|jpe?g|webp)",
    re.IGNORECASE,
)
_SCREENSHOT_EXT_MIME: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_MAX_SCREENSHOT_DISK_BYTES = 15 * 1024 * 1024


def _extract_saved_screenshot_images(
    output_text: str,
    raw_name: str,
    safe_args: Optional[dict[str, Any]] = None,
    extra_search_dirs: Optional[list[Path]] = None,
) -> list[dict[str, str]]:
    """
    When `playwright__browser_take_screenshot` writes a `.png`/`.jpg`/`.webp` file
    to disk and returns its path/filename in text (without inline base64 ImageContent),
    safely read that verified screenshot file into base64 image blocks so OpenSolen
    persists it into `/api/files/{id}/content` and renders it reliably in chat.
    """
    if not (raw_name or "").lower().endswith("take_screenshot"):
        return []

    import base64
    import tempfile

    candidates: list[str] = []
    if isinstance(safe_args, dict):
        arg_fn = str(safe_args.get("filename") or "").strip()
        if arg_fn:
            candidates.append(arg_fn)
    for match in _SCREENSHOT_PATH_RE.finditer(output_text or ""):
        tok = match.group(0).strip(".,;:()[]{}'\"")
        if tok:
            candidates.append(tok)

    if not candidates:
        return []

    search_dirs: list[Path] = [
        settings.workspace_path,
        settings.app_data_path,
        Path(tempfile.gettempdir()),
        Path.cwd(),
    ]
    if extra_search_dirs:
        search_dirs.extend(extra_search_dirs)

    extracted: list[dict[str, str]] = []
    seen_resolved: set[Path] = set()
    for raw_cand in candidates:
        p = Path(raw_cand)
        probe_paths: list[Path] = []
        if p.is_absolute():
            probe_paths.append(p)
        else:
            for base_dir in search_dirs:
                probe_paths.append(base_dir / p)
                if p.name != raw_cand:
                    probe_paths.append(base_dir / p.name)

        for probe in probe_paths:
            try:
                resolved = probe.resolve(strict=True)
            except OSError:
                continue
            if resolved in seen_resolved or not resolved.is_file():
                continue
            ext = resolved.suffix.lower()
            mime = _SCREENSHOT_EXT_MIME.get(ext)
            if not mime:
                continue
            try:
                size = resolved.stat().st_size
                if size <= 0 or size > _MAX_SCREENSHOT_DISK_BYTES:
                    continue
                raw_bytes = resolved.read_bytes()
            except OSError:
                continue
            seen_resolved.add(resolved)
            extracted.append(
                {
                    "data": base64.b64encode(raw_bytes).decode("ascii"),
                    "mime_type": mime,
                }
            )
            break

    return extracted


def _extract_image_block(block: Any) -> Optional[dict[str, str]]:
    """Extract raw base64 data & MIME type if an MCP content block is an ImageContent."""
    if isinstance(block, dict):
        block_type = str(block.get("type") or "").strip().lower()
        if block_type == "image":
            data = block.get("data")
            mime = block.get("mimeType") or block.get("mime_type") or ""
            if isinstance(data, str):
                return {"data": data, "mime_type": str(mime)}
        return None

    block_type = str(getattr(block, "type", "") or "").strip().lower()
    if block_type == "image":
        data = getattr(block, "data", None)
        mime = getattr(block, "mimeType", None) or getattr(block, "mime_type", None) or ""
        if isinstance(data, str):
            return {"data": data, "mime_type": str(mime)}
    return None


def _parse_tool_result(result: Any) -> tuple[str, bool, list[dict[str, str]]]:
    """
    Convert an MCP CallToolResult into (output_text, ok, extracted_images).

    ImageContent blocks are extracted into `extracted_images` and replaced in
    `output_text` with a concise placeholder so raw base64 never floods the LLM
    context window or SQLite FTS5.
    """
    is_error = bool(
        getattr(result, "isError", False) or getattr(result, "is_error", False)
    )
    structured = getattr(result, "structuredContent", None) or getattr(
        result, "structured_content", None
    )
    content_blocks = getattr(result, "content", None)

    parts: list[str] = []
    images: list[dict[str, str]] = []
    if isinstance(content_blocks, list):
        for block in content_blocks:
            img_block = _extract_image_block(block)
            if img_block is not None:
                images.append(img_block)
                parts.append(IMAGE_CAPTURED_PLACEHOLDER)
                continue

            text = getattr(block, "text", None)
            if isinstance(text, str) and text.strip():
                parts.append(text)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
            else:
                try:
                    parts.append(json.dumps(block, default=str, ensure_ascii=False))
                except Exception:
                    parts.append(str(block))

    if not parts and structured is not None:
        try:
            parts.append(json.dumps(structured, default=str, ensure_ascii=False))
        except Exception:
            parts.append(str(structured))

    output = "\n".join(parts).strip()
    if not output:
        output = "OK" if not is_error else "Tool returned an empty error."
    return output, (not is_error), images


def _stringify_tool_result(result: Any) -> tuple[str, bool]:
    """Convert an MCP CallToolResult into (output_text, ok)."""
    output, ok, _images = _parse_tool_result(result)
    return output, ok


def _is_usable_search_result(output: str, ok: bool) -> bool:
    """
    Return False when a search provider failed, returned empty output, or
    returned a bot-block / rate-limit notice so the chain falls back cleanly.
    """
    if not ok:
        return False
    text = (output or "").strip()
    if not text or text == "OK":
        return False
    lowered = text.lower()
    if len(text) < 600 and any(marker in lowered for marker in _SEARCH_FAILURE_MARKERS):
        return False
    return True


@dataclass
class ManagedServer:
    id: str
    config: dict[str, Any]
    exit_stack: Optional[AsyncExitStack] = None
    client: Optional[Client] = None
    connected: bool = False
    last_error: Optional[str] = None
    openai_tools: list[dict[str, Any]] = field(default_factory=list)
    tool_metadata: list[dict[str, Any]] = field(default_factory=list)
    tool_name_map: dict[str, str] = field(default_factory=dict)
    tool_schemas: dict[str, dict[str, Any]] = field(default_factory=dict)
    blocked_tool_count: int = 0
    chain_children: list["ManagedServer"] = field(default_factory=list)
    chain_providers: list[dict[str, Any]] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def enabled(self) -> bool:
        return bool(self.config.get("enabled", False))

    @property
    def transport(self) -> str:
        return str(self.config.get("transport") or "streamable-http").strip().lower()

    @property
    def is_connected(self) -> bool:
        if self.transport == "chain":
            return self.connected and any(c.is_connected for c in self.chain_children)
        return self.connected and self.client is not None

    def to_status_dict(self) -> dict[str, Any]:
        description = str(self.config.get("description") or "")
        if self.id == "filesystem":
            live_workspace = str(settings.workspace_path)
            description = f"Sandboxed file access strictly jailed to {live_workspace}."
        data: dict[str, Any] = {
            "id": self.id,
            "label": str(self.config.get("label") or self.id.title()),
            "description": description,
            "transport": self.transport,
            "enabled": self.enabled,
            "connected": self.is_connected,
            "tool_count": len(self.openai_tools),
            "blocked_tool_count": self.blocked_tool_count,
            "last_error": self.last_error,
            "tools": list(self.tool_metadata),
        }
        if self.id == "filesystem":
            data["workspace_path"] = str(settings.workspace_path)
        if self.transport == "chain":
            data["providers"] = list(self.chain_providers)
        return data


class MCPManager:
    """Manages multiple persistent MCP v2 sessions from `mcp_servers.json`."""

    def __init__(self) -> None:
        self._http_client: Optional[httpx2.AsyncClient] = None
        self._servers: dict[str, ManagedServer] = {}
        self._server_order: list[str] = []
        self._config_lock = asyncio.Lock()
        self._playwright_cdp_endpoint: Optional[str] = None

    def _config_path(self) -> Path:
        return settings.mcp_servers_config_path

    def _default_memory_config(self) -> dict[str, Any]:
        return {
            "id": "memory",
            "label": "Basic Memory",
            "description": "Local Markdown knowledge graph & persistent memory.",
            "enabled": True,
            "transport": "streamable-http",
            "url": settings.basic_memory_mcp_url.strip() or "http://127.0.0.1:8000/mcp",
            "auto_approve_writes": True,
            "denied_tools": [],
        }

    def _load_config_from_disk(self) -> list[dict[str, Any]]:
        path = self._config_path()
        if not path.is_file():
            logger.warning(
                "MCP config file not found at %s; falling back to default Basic Memory entry.",
                path,
            )
            return [self._default_memory_config()]

        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.error("Failed to parse %s: %s; using default memory server.", path, exc)
            return [self._default_memory_config()]

        entries = raw.get("servers") if isinstance(raw, dict) else raw
        if not isinstance(entries, list):
            logger.error("Invalid mcp_servers.json structure; using default memory server.")
            return [self._default_memory_config()]

        valid: list[dict[str, Any]] = []
        seen: set[str] = set()
        for item in entries:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("id") or "").strip()
            if not sid or sid in seen:
                continue
            seen.add(sid)
            valid.append(dict(item))

        if not valid:
            return [self._default_memory_config()]
        return valid

    def _persist_enabled_flag(self, server_id: str, enabled: bool) -> None:
        """
        Update ONLY the `enabled` boolean for `server_id` in `mcp_servers.json`.
        Never mutates commands, args, URLs, or other security-sensitive fields.
        """
        path = self._config_path()
        if not path.is_file():
            return

        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("servers"), list):
            for entry in raw["servers"]:
                if isinstance(entry, dict) and str(entry.get("id") or "").strip() == server_id:
                    entry["enabled"] = bool(enabled)
                    break
        elif isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, dict) and str(entry.get("id") or "").strip() == server_id:
                    entry["enabled"] = bool(enabled)
                    break

        path.write_text(
            json.dumps(raw, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def _ensure_http_client(self) -> httpx2.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx2.AsyncClient(
                timeout=httpx2.Timeout(30.0, read=300.0),
                limits=httpx2.Limits(
                    max_connections=30,
                    max_keepalive_connections=15,
                ),
            )
        return self._http_client

    def _ensure_loaded(self) -> None:
        if self._servers:
            return
        entries = self._load_config_from_disk()
        self._servers = {}
        self._server_order = []
        for cfg in entries:
            sid = str(cfg["id"]).strip()
            self._servers[sid] = ManagedServer(id=sid, config=cfg)
            self._server_order.append(sid)

    # ------------------------------------------------------------------
    # Phase 2 backward-compatible properties & methods (Basic Memory)
    # ------------------------------------------------------------------

    def _memory_server(self) -> Optional[ManagedServer]:
        self._ensure_loaded()
        return self._servers.get("memory")

    @property
    def url(self) -> str:
        mem = self._memory_server()
        if mem and mem.config.get("url"):
            return str(mem.config["url"]).strip()
        return settings.basic_memory_mcp_url.strip()

    @property
    def connected(self) -> bool:
        """Whether the Basic Memory (`memory`) server is currently connected."""
        mem = self._memory_server()
        return bool(mem and mem.is_connected)

    @property
    def tool_count(self) -> int:
        mem = self._memory_server()
        return len(mem.openai_tools) if mem else 0

    def status(self) -> dict[str, Any]:
        """Backward-compatible Basic Memory status for `/api/memories/status`."""
        mem = self._memory_server()
        return {
            "connected": self.connected,
            "url": self.url,
            "tool_count": self.tool_count,
            "last_error": mem.last_error if mem else None,
        }

    async def reconnect(self) -> bool:
        """Backward-compatible Basic Memory reconnect for `/api/memories/reconnect`."""
        self._ensure_loaded()
        if "memory" not in self._servers:
            return False
        status = await self.reconnect_server("memory")
        return bool(status.get("connected", False))

    # ------------------------------------------------------------------
    # Multi-server lifecycle
    # ------------------------------------------------------------------

    async def startup(self) -> None:
        """Load `mcp_servers.json`, initialize shared HTTP pool, and connect enabled servers."""
        async with self._config_lock:
            self._ensure_http_client()
            entries = self._load_config_from_disk()
            self._servers = {}
            self._server_order = []
            for cfg in entries:
                sid = str(cfg["id"]).strip()
                self._servers[sid] = ManagedServer(id=sid, config=cfg)
                self._server_order.append(sid)

        enabled_ids = [
            sid for sid in self._server_order if self._servers[sid].enabled
        ]
        if enabled_ids:
            await asyncio.gather(
                *(self._connect_server(sid) for sid in enabled_ids),
                return_exceptions=True,
            )

    async def _close_server_unlocked(self, server: ManagedServer) -> None:
        if server.chain_children:
            for child in server.chain_children:
                await self._close_server_unlocked(child)
            server.chain_children = []
        server.chain_providers = []
        server.connected = False
        server.client = None
        server.openai_tools = []
        server.tool_metadata = []
        server.tool_name_map = {}
        server.tool_schemas = {}
        server.blocked_tool_count = 0
        if server.exit_stack is not None:
            try:
                await server.exit_stack.aclose()
            except Exception as exc:
                logger.debug("Error closing MCP session '%s': %s", server.id, exc)
            finally:
                server.exit_stack = None

    def _pick_child_tool(self, child: ManagedServer, kind: str) -> Optional[str]:
        """Resolve the raw MCP tool name on a chain provider child for 'search' or 'fetch'."""
        if not child.tool_schemas:
            return None
        hint_key = "search_tool" if kind == "search" else "fetch_tool"
        hint = str(child.config.get(hint_key) or "").strip()
        if hint and hint in child.tool_schemas:
            return hint

        for raw_name in child.tool_schemas.keys():
            low = raw_name.lower()
            if kind == "search" and "search" in low:
                return raw_name
            if kind == "fetch" and ("fetch" in low or "url_read" in low or "read_url" in low):
                return raw_name
        return None

    def _build_provider_args(
        self,
        child: ManagedServer,
        raw_tool_name: str,
        kind: str,
        incoming_args: dict[str, Any],
    ) -> dict[str, Any]:
        """Map unified chain arguments to a specific provider tool's JSON schema."""
        schema = child.tool_schemas.get(raw_tool_name) or {}
        props = schema.get("properties") if isinstance(schema, dict) else {}
        if not isinstance(props, dict):
            props = {}

        mapped: dict[str, Any] = {}
        if kind == "search":
            query = str(
                incoming_args.get("query")
                or incoming_args.get("q")
                or ""
            ).strip()
            preferred_key = str(child.config.get("query_arg") or "query").strip()
            if preferred_key in props or not props:
                mapped[preferred_key] = query
            elif "query" in props:
                mapped["query"] = query
            elif "q" in props:
                mapped["q"] = query
            else:
                mapped[preferred_key] = query

            max_results = incoming_args.get("max_results")
            if isinstance(max_results, int) and max_results > 0:
                for candidate in ("max_results", "count", "limit", "num_results"):
                    if candidate in props:
                        mapped[candidate] = max_results
                        break
        else:
            url = str(incoming_args.get("url") or incoming_args.get("uri") or "").strip()
            if "url" in props or not props:
                mapped["url"] = url
            elif "uri" in props:
                mapped["uri"] = url
            else:
                mapped["url"] = url

        return mapped

    async def _connect_single_server_unlocked(self, server: ManagedServer) -> bool:
        from mcp import Client
        from mcp.client.stdio import stdio_client
        from mcp.client.streamable_http import streamable_http_client

        transport_type = server.transport
        stack = AsyncExitStack()
        stdio_errlog: Any = None
        try:
            if transport_type == "streamable-http":
                target_url = str(server.config.get("url") or "").strip()
                if not target_url and server.id == "memory":
                    target_url = settings.basic_memory_mcp_url.strip()
                if not target_url:
                    raise ValueError(f"Server '{server.id}' is missing a streamable-http URL.")

                http_client = self._ensure_http_client()
                transport = streamable_http_client(
                    target_url,
                    http_client=http_client,
                )
                client = await asyncio.wait_for(
                    stack.enter_async_context(Client(transport, mode="auto")),
                    timeout=10.0,
                )
            elif transport_type == "stdio":
                proxy_port: Optional[int] = None
                cdp_endpoint: Optional[str] = None
                if str(server.id).strip().lower() == "playwright":
                    cdp_endpoint = self._playwright_cdp_endpoint
                    if not cdp_endpoint:
                        proxy_port = await ssrf_proxy.start()
                params = _build_stdio_server_params(
                    server.config,
                    server_id=server.id,
                    proxy_port=proxy_port,
                    cdp_endpoint=cdp_endpoint,
                )
                stdio_errlog = tempfile.TemporaryFile(
                    mode="w+", encoding="utf-8", errors="replace"
                )
                stack.callback(stdio_errlog.close)
                transport = stdio_client(params, errlog=stdio_errlog)
                client = await asyncio.wait_for(
                    stack.enter_async_context(Client(transport, mode="auto")),
                    timeout=45.0,
                )
            else:
                raise ValueError(f"Unsupported MCP transport: '{transport_type}'.")

            list_resp = await asyncio.wait_for(
                client.list_tools(),
                timeout=15.0,
            )
            raw_tools = getattr(list_resp, "tools", None) or []

            mcp_pin_store.clear_server_runtime_state(server.id)

            openai_tools: list[dict[str, Any]] = []
            tool_metadata: list[dict[str, Any]] = []
            name_map: dict[str, str] = {}
            tool_schemas: dict[str, dict[str, Any]] = {}
            blocked_count = 0

            for tool in raw_tools:
                raw_name = getattr(tool, "name", None)
                if not raw_name:
                    continue
                raw_name_str = str(raw_name)

                denied, _deny_reason = is_tool_denied(
                    server.id, raw_name_str, server.config
                )
                if denied:
                    blocked_count += 1
                    logger.info(
                        "Stripped denied MCP tool '%s' from server '%s'.",
                        raw_name_str,
                        server.id,
                    )
                    continue

                oa_name = _to_openai_tool_name(server.id, raw_name_str)
                description = (getattr(tool, "description", None) or "").strip()
                input_schema = (
                    getattr(tool, "inputSchema", None)
                    or getattr(tool, "input_schema", None)
                    or {"type": "object", "properties": {}}
                )
                if not isinstance(input_schema, dict):
                    input_schema = {"type": "object", "properties": {}}
                if "type" not in input_schema:
                    input_schema = {**input_schema, "type": "object"}

                verification = mcp_pin_store.verify_and_pin_tool(
                    server.id,
                    raw_name_str,
                    description,
                    input_schema,
                )
                if not verification.allowed:
                    blocked_count += 1
                    logger.warning(
                        "Quarantined MCP tool '%s' from server '%s' (%s): %s",
                        raw_name_str,
                        server.id,
                        verification.quarantine_type,
                        verification.reason,
                    )
                    continue

                needs_approval, _approval_reason = requires_approval(
                    server.id, raw_name_str, server.config
                )

                name_map[oa_name] = raw_name_str
                tool_schemas[raw_name_str] = input_schema
                compact_desc = compact_tool_description(
                    description or f"{server.id} tool: {raw_name_str}",
                    max_chars=160,
                )
                compact_params = compact_json_schema(input_schema, max_prop_desc=100)
                openai_tools.append(
                    {
                        "type": "function",
                        "function": {
                            "name": oa_name,
                            "description": compact_desc,
                            "parameters": compact_params,
                        },
                    }
                )
                tool_metadata.append(
                    {
                        "name": raw_name_str,
                        "full_name": oa_name,
                        "description": description,
                        "requires_approval": needs_approval,
                    }
                )

            server.exit_stack = stack
            server.client = client
            server.openai_tools = openai_tools
            server.tool_metadata = tool_metadata
            server.tool_name_map = name_map
            server.tool_schemas = tool_schemas
            server.blocked_tool_count = blocked_count
            server.connected = True
            server.last_error = None
            logger.info(
                "Connected to MCP server '%s' (%s): %d tools (%d blocked).",
                server.id,
                transport_type,
                len(openai_tools),
                blocked_count,
            )
            return True

        except Exception as exc:
            stderr_tail = ""
            if stdio_errlog is not None:
                try:
                    stdio_errlog.flush()
                    stdio_errlog.seek(0)
                    raw_err = stdio_errlog.read()
                    if isinstance(raw_err, str) and raw_err.strip():
                        stderr_tail = redact_text(raw_err.strip())[-500:].strip()
                except Exception:
                    pass
            try:
                await stack.aclose()
            except Exception:
                pass
            server.connected = False
            server.client = None
            server.openai_tools = []
            server.tool_metadata = []
            server.tool_name_map = {}
            server.tool_schemas = {}
            server.blocked_tool_count = 0
            base_err = _format_connection_error(
                exc,
                server_id=server.id,
                transport_type=transport_type,
                target=str(
                    server.config.get("url")
                    or server.config.get("command")
                    or ""
                ).strip(),
            )
            if stderr_tail and (base_err.lower() in {"connection closed", "mcp error"} or len(base_err) < 40):
                server.last_error = f"{base_err}: {stderr_tail}"
            elif stderr_tail and stderr_tail not in base_err:
                server.last_error = f"{base_err} ({stderr_tail})"
            else:
                server.last_error = base_err
            logger.warning(
                "MCP server '%s' (%s) unavailable: %s",
                server.id,
                transport_type,
                server.last_error,
            )
            return False

    async def _connect_chain_server_unlocked(self, server: ManagedServer) -> bool:
        """Connect all providers in a priority fallback chain in parallel."""
        raw_providers = server.config.get("providers") or []
        if not isinstance(raw_providers, list) or not raw_providers:
            server.last_error = f"Chain server '{server.id}' has no providers configured."
            return False

        children: list[ManagedServer] = []
        for idx, pcfg in enumerate(raw_providers):
            if not isinstance(pcfg, dict):
                continue
            pid = str(pcfg.get("id") or f"{server.id}_p{idx}").strip()
            child_cfg = {**pcfg, "id": pid, "enabled": True}
            children.append(ManagedServer(id=pid, config=child_cfg))

        await asyncio.gather(
            *(self._connect_single_server_unlocked(child) for child in children),
            return_exceptions=True,
        )

        server.chain_children = children
        server.chain_providers = [
            {
                "id": child.id,
                "label": str(child.config.get("label") or child.id),
                "transport": child.transport,
                "connected": child.is_connected,
                "tool_count": len(child.openai_tools),
                "last_error": child.last_error,
            }
            for child in children
        ]

        connected_children = [c for c in children if c.is_connected]
        if not connected_children:
            reasons = [
                f"{p['label']}: {p['last_error'] or 'offline'}"
                for p in server.chain_providers
            ]
            server.connected = False
            server.last_error = "All providers offline — " + "; ".join(reasons)
            return False

        chain_labels = " → ".join(
            str(c.config.get("label") or c.id) for c in connected_children
        )

        search_full = _to_openai_tool_name(server.id, "search")
        search_desc = (
            f"Search the live web using an automatic priority fallback chain ({chain_labels}). "
            "Returns ranked web results with titles, URLs, and snippets."
        )
        search_schema = {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The web search query.",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Optional maximum number of results to return (default 5).",
                },
            },
            "required": ["query"],
        }

        openai_tools: list[dict[str, Any]] = [
            {
                "type": "function",
                "function": {
                    "name": search_full,
                    "description": search_desc,
                    "parameters": search_schema,
                },
            }
        ]
        tool_metadata: list[dict[str, Any]] = [
            {
                "name": "search",
                "full_name": search_full,
                "description": search_desc,
                "requires_approval": False,
            }
        ]
        name_map: dict[str, str] = {search_full: "search"}

        if any(self._pick_child_tool(c, "fetch") for c in connected_children):
            fetch_full = _to_openai_tool_name(server.id, "fetch_url")
            fetch_desc = "Fetch and extract readable text content from a webpage URL."
            fetch_schema = {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "The full webpage URL to fetch.",
                    }
                },
                "required": ["url"],
            }
            openai_tools.append(
                {
                    "type": "function",
                    "function": {
                        "name": fetch_full,
                        "description": fetch_desc,
                        "parameters": fetch_schema,
                    },
                }
            )
            tool_metadata.append(
                {
                    "name": "fetch_url",
                    "full_name": fetch_full,
                    "description": fetch_desc,
                    "requires_approval": False,
                }
            )
            name_map[fetch_full] = "fetch_url"

        server.openai_tools = openai_tools
        server.tool_metadata = tool_metadata
        server.tool_name_map = name_map
        server.blocked_tool_count = sum(c.blocked_tool_count for c in children)
        server.connected = True
        server.last_error = None
        logger.info(
            "Connected MCP chain '%s': %d/%d providers ready (%s).",
            server.id,
            len(connected_children),
            len(children),
            chain_labels,
        )
        return True

    async def _connect_server(self, server_id: str) -> bool:
        server = self._servers.get(server_id)
        if server is None:
            return False

        async with server.lock:
            await self._close_server_unlocked(server)
            if not server.enabled:
                server.last_error = None
                return False

            if server.transport == "chain":
                return await self._connect_chain_server_unlocked(server)

            return await self._connect_single_server_unlocked(server)

    async def _disconnect_server(self, server_id: str) -> None:
        server = self._servers.get(server_id)
        if server is None:
            return
        async with server.lock:
            await self._close_server_unlocked(server)
            server.last_error = None

    def _refresh_server_config_from_disk(self, server_id: str) -> None:
        """Reload a single server's definition from mcp_servers.json on disk."""
        for cfg in self._load_config_from_disk():
            if str(cfg.get("id") or "").strip() == server_id:
                if server_id in self._servers:
                    self._servers[server_id].config = dict(cfg)
                break

    async def toggle_server(self, server_id: str, enabled: bool) -> dict[str, Any]:
        """
        Toggle `enabled` for an existing server in `mcp_servers.json` and
        connect/disconnect it live.
        """
        self._ensure_loaded()
        server = self._servers.get(server_id)
        if server is None:
            raise KeyError(f"Unknown MCP server: '{server_id}'")

        async with self._config_lock:
            self._refresh_server_config_from_disk(server_id)
            server.config["enabled"] = bool(enabled)
            self._persist_enabled_flag(server_id, bool(enabled))

        if enabled:
            await self._connect_server(server_id)
        else:
            await self._disconnect_server(server_id)

        return server.to_status_dict()

    @property
    def playwright_cdp_endpoint(self) -> Optional[str]:
        return self._playwright_cdp_endpoint

    async def set_playwright_cdp_endpoint(
        self,
        cdp_url: Optional[str],
        *,
        reconnect: bool = True,
    ) -> dict[str, Any]:
        """
        Configure Playwright MCP to attach to the desktop embedded WebView2
        browser via `--cdp-endpoint=<cdp_url>` (or clear to revert to headless).
        """
        self._ensure_loaded()
        normalized = str(cdp_url or "").strip() or None
        changed = normalized != self._playwright_cdp_endpoint
        self._playwright_cdp_endpoint = normalized
        server = self._servers.get("playwright")
        if server is None:
            return {"id": "playwright", "connected": False, "cdp_endpoint": normalized}
        if reconnect and server.enabled and (changed or not server.is_connected):
            await self._connect_server("playwright")
        status = server.to_status_dict()
        status["cdp_endpoint"] = normalized
        return status

    async def reconnect_server(self, server_id: str) -> dict[str, Any]:
        """Reconnect an existing MCP server (reloading its on-disk config first)."""
        self._ensure_loaded()
        server = self._servers.get(server_id)
        if server is None:
            raise KeyError(f"Unknown MCP server: '{server_id}'")

        async with self._config_lock:
            self._refresh_server_config_from_disk(server_id)

        if not server.enabled:
            server.last_error = "Server is disabled. Enable it to connect."
            return server.to_status_dict()

        await self._connect_server(server_id)
        return server.to_status_dict()

    def list_servers(self) -> list[dict[str, Any]]:
        self._ensure_loaded()
        all_quarantined = mcp_pin_store.list_quarantined()
        by_server: dict[str, list[dict[str, Any]]] = {}
        for item in all_quarantined:
            sid = str(item.get("server_id") or "").strip()
            if sid:
                by_server.setdefault(sid, []).append(item)

        result: list[dict[str, Any]] = []
        for sid in self._server_order:
            if sid not in self._servers:
                continue
            status = self._servers[sid].to_status_dict()
            q_tools = list(by_server.get(sid, []))
            for prov in status.get("providers") or []:
                pid = str(prov.get("id") or "").strip()
                if pid and pid in by_server:
                    q_tools.extend(by_server[pid])
            status["quarantined_tools"] = q_tools
            status["quarantined_count"] = len(q_tools)
            result.append(status)
        return result

    def get_server_config(self, server_id: str) -> Optional[dict[str, Any]]:
        self._ensure_loaded()
        server = self._servers.get(server_id)
        return dict(server.config) if server else None

    def get_openai_tools(
        self,
        server_ids: Optional[set[str]] = None,
    ) -> list[dict[str, Any]]:
        """Return policy-approved OpenAI function tool definitions across connected servers."""
        self._ensure_loaded()
        combined: list[dict[str, Any]] = []
        for sid in self._server_order:
            if server_ids is not None and sid not in server_ids:
                continue
            server = self._servers.get(sid)
            if server and server.enabled and server.is_connected:
                combined.extend(server.openai_tools)
        return combined

    def resolve_tool(self, full_name: str) -> tuple[str, str, dict[str, Any]]:
        """
        Resolve a model-requested tool name to `(server_id, raw_tool_name, server_cfg)`.
        """
        self._ensure_loaded()
        cleaned = (full_name or "").strip()

        # Exact match in any server's discovered tool map
        for sid in self._server_order:
            server = self._servers.get(sid)
            if server and cleaned in server.tool_name_map:
                return sid, server.tool_name_map[cleaned], dict(server.config)

        # Prefix split `<server_id>__<tool_name>`
        if "__" in cleaned:
            prefix, raw_name = cleaned.split("__", 1)
            server = self._servers.get(prefix)
            if server is not None:
                return prefix, raw_name, dict(server.config)
            return prefix, raw_name, {}

        # Legacy fallback for bare Basic Memory tool names
        mem = self._servers.get("memory")
        if mem is not None:
            return "memory", cleaned, dict(mem.config)
        return "memory", cleaned, {}

    async def _call_chain_tool(
        self,
        server: ManagedServer,
        raw_name: str,
        safe_args: dict[str, Any],
    ) -> tuple[str, bool]:
        """Execute a chain tool in strict priority order, falling back on errors or blocks."""
        kind = "fetch" if raw_name == "fetch_url" else "search"
        errors: list[str] = []

        for child in server.chain_children:
            label = str(child.config.get("label") or child.id)
            if not child.is_connected or child.client is None:
                errors.append(f"{label}: offline")
                continue

            child_tool = self._pick_child_tool(child, kind)
            if not child_tool:
                continue

            mapped_args = self._build_provider_args(child, child_tool, kind, safe_args)
            try:
                result = await asyncio.wait_for(
                    child.client.call_tool(child_tool, arguments=mapped_args),
                    timeout=45.0,
                )
                output, ok = _stringify_tool_result(result)
                usable = (
                    _is_usable_search_result(output, ok)
                    if kind == "search"
                    else (ok and bool(output.strip()))
                )
                if usable:
                    return f"[Via {label}]\n{output}", True

                logger.warning(
                    "Chain '%s' provider '%s' returned unusable result; trying next fallback.",
                    server.id,
                    label,
                )
                snippet = " ".join(output.split())[:160]
                errors.append(f"{label}: {snippet or 'no usable results'}")
            except asyncio.CancelledError:
                raise
            except TimeoutError:
                logger.warning(
                    "Chain '%s' provider '%s' timed out; trying next fallback.",
                    server.id,
                    label,
                )
                errors.append(f"{label}: timed out")
            except Exception as exc:
                detail = _format_connection_error(
                    exc,
                    server_id=child.id,
                    transport_type=child.transport,
                )
                logger.warning(
                    "Chain '%s' provider '%s' failed (%s); trying next fallback.",
                    server.id,
                    label,
                    detail,
                )
                errors.append(f"{label}: {detail}")

        summary = "; ".join(errors) if errors else "No providers available."
        return f"All {server.id} providers failed ({summary}).", False

    async def call_tool_with_media(
        self,
        name: str,
        arguments: Optional[dict[str, Any]] = None,
    ) -> tuple[str, bool, list[dict[str, str]]]:
        """Execute an MCP tool call and return (output_text, ok, extracted_images)."""
        server_id, raw_name, server_cfg = self.resolve_tool(name)

        denied, deny_reason = is_tool_denied(server_id, raw_name, server_cfg)
        if denied:
            logger.warning("Blocked execution of denied tool '%s' on '%s'.", raw_name, server_id)
            return deny_reason, False, []

        quarantined, quarantine_reason = mcp_pin_store.is_quarantined(server_id, raw_name)
        if quarantined:
            logger.warning("Blocked execution of quarantined tool '%s' on '%s'.", raw_name, server_id)
            return quarantine_reason, False, []

        server = self._servers.get(server_id)
        if server is None:
            return f"MCP server '{server_id}' is not configured.", False, []
        if not server.enabled or not server.is_connected:
            return f"MCP server '{server_id}' is currently offline.", False, []

        raw_args = arguments if isinstance(arguments, dict) else {}
        schema = server.tool_schemas.get(raw_name)
        safe_args, dropped_keys = coerce_tool_arguments(raw_name, raw_args, schema)
        if dropped_keys:
            logger.info(
                "Dropped undeclared args %s for MCP tool '%s__%s'.",
                dropped_keys,
                server_id,
                raw_name,
            )

        if server_id == "filesystem":
            try:
                safe_args = resolve_filesystem_tool_arguments(
                    safe_args,
                    workspace_dir=settings.workspace_path,
                )
            except ValueError as exc:
                logger.warning(
                    "Blocked unsafe relative filesystem path for '%s__%s': %s",
                    server_id,
                    raw_name,
                    exc,
                )
                return str(exc), False, []

        if server.transport == "chain":
            output, ok = await self._call_chain_tool(server, raw_name, safe_args)
            return output, ok, []

        if server.client is None:
            return f"MCP server '{server_id}' is currently offline.", False, []

        args_log = redact_text(json.dumps(safe_args, default=str, ensure_ascii=False))[:240]
        hint = _format_expected_params_hint(schema)
        try:
            result = await asyncio.wait_for(
                server.client.call_tool(raw_name, arguments=safe_args),
                timeout=60.0,
            )
            output, ok, images = _parse_tool_result(result)
            if ok and not images and (raw_name or "").lower().endswith("take_screenshot"):
                disk_images = await asyncio.to_thread(
                    _extract_saved_screenshot_images,
                    output,
                    raw_name,
                    safe_args,
                )
                if disk_images:
                    images = disk_images
            if not ok:
                logger.warning(
                    "MCP tool '%s__%s' returned error (args=%s): %s",
                    server_id,
                    raw_name,
                    args_log,
                    redact_text(output)[:300],
                )
                if hint:
                    output = f"{output}\n{hint}"
            return output, ok, images
        except asyncio.CancelledError:
            raise
        except TimeoutError:
            logger.warning(
                "MCP tool call '%s__%s' timed out after 60s (args=%s)",
                server_id,
                raw_name,
                args_log,
            )
            return f"Tool '{server_id}__{raw_name}' timed out after 60s.", False, []
        except Exception as exc:
            detail = redact_text(str(exc).strip() or exc.__class__.__name__)
            logger.warning(
                "MCP tool call '%s__%s' failed (args=%s): %s",
                server_id,
                raw_name,
                args_log,
                detail[:300],
            )
            err_msg = f"Tool '{server_id}__{raw_name}' failed: {detail}"
            if hint:
                err_msg = f"{err_msg}\n{hint}"
            return err_msg, False, []

    async def call_tool(
        self,
        name: str,
        arguments: Optional[dict[str, Any]] = None,
    ) -> tuple[str, bool]:
        """Execute an MCP tool call with defense-in-depth denylist check."""
        output, ok, _images = await self.call_tool_with_media(name, arguments)
        return output, ok

    def list_quarantined_tools(self) -> list[dict[str, Any]]:
        """Return all currently quarantined MCP tools (schema drift, collision, or Unicode injection)."""
        return mcp_pin_store.list_quarantined()

    def approve_mcp_tool_pin(
        self,
        server_id: str,
        tool_name: str,
        *,
        description: Optional[str] = None,
        input_schema: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Explicitly re-approve a quarantined MCP tool pin."""
        return mcp_pin_store.approve_mcp_tool_pin(
            server_id,
            tool_name,
            description=description,
            input_schema=input_schema,
        )

    async def aclose(self) -> None:
        """Close all active MCP sessions, the SSRF egress proxy, and the shared httpx2 pool."""
        for sid in list(self._server_order):
            server = self._servers.get(sid)
            if server is not None:
                async with server.lock:
                    await self._close_server_unlocked(server)

        await ssrf_proxy.stop()

        if self._http_client is not None and not self._http_client.is_closed:
            try:
                await self._http_client.aclose()
            except Exception as exc:
                logger.debug("Error closing MCP httpx2 pool: %s", exc)
        self._http_client = None


mcp_manager = MCPManager()
