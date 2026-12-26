"""
Tool Policy Gate & Human-in-the-Loop Approval Broker for OpenSolen MCP v2.

Responsibilities:
1. Hard Denylist: Strips dangerous/unsafe tools (such as `browser_run_code_unsafe`,
   any `*_unsafe` tool, or tools listed in a server's `denied_tools`) from the LLM
   tool catalog AND rejects execution if invoked directly.
2. Approval Classification: Distinguishes safe read-only tools (and auto-approved
   Basic Memory writes) from mutating, destructive, or external-side-effect tools
   that require explicit human confirmation.
3. ApprovalBroker: In-memory async queue that pauses the agentic tool loop until
   the user clicks Approve/Deny, the timeout expires, or generation is cancelled.
"""

from __future__ import annotations

import asyncio
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from app.core.config import settings

# Always-blocked tool names (case-insensitive, matched on raw or full name)
HARD_DENIED_TOOLS: frozenset[str] = frozenset(
    {
        "browser_run_code_unsafe",
        "browser_run_code",
        "browser_evaluate",
        "browser_eval",
        "page_evaluate",
    }
)

# High-risk built-in / shell tools that MUST ALWAYS require explicit human approval
# across Chat, Agent Mode, AND Background/Scheduled Tasks (never auto-approved)
ALWAYS_REQUIRE_APPROVAL_TOOLS: frozenset[str] = frozenset(
    {
        "opensolen_run_command",
        "run_command",
    }
)

# Read-only / non-mutating action tokens
READ_ONLY_TOKENS: frozenset[str] = frozenset(
    {
        "get",
        "list",
        "search",
        "read",
        "fetch",
        "snapshot",
        "inspect",
        "find",
        "status",
        "schema",
        "query",
        "navigate",
        "click",
        "scroll",
        "view",
        "show",
        "describe",
        "count",
        "check",
        "verify",
        "diff",
        "log",
        "logs",
        "info",
        "help",
        "ping",
        "health",
        "hover",
        "wait",
        "screenshot",
        "console",
        "network",
        "tabs",
        "resize",
        "back",
        "reload",
        "tree",
        "allowed",
    }
)

# Mutating / destructive / external-side-effect compound phrases (matched on snake_case name)
MUTATING_PHRASES: dict[str, str] = {
    "fill_form": "Submits or fills form data in a web page",
    "file_upload": "Uploads a local file to an external target",
    "run_code": "Executes arbitrary code",
    "create_or_update": "Creates or modifies data",
    "send_email": "Sends an external email message",
    "send_mail": "Sends an external email message",
    "delete_email": "Deletes an email message",
    "write_file": "Writes to a file on disk",
    "edit_file": "Edits a file on disk",
    "delete_file": "Deletes a file on disk",
    "move_file": "Moves or renames a file on disk",
    "create_directory": "Creates a directory on disk",
}

# Mutating / destructive / external-side-effect action tokens
MUTATING_TOKEN_REASONS: dict[str, str] = {
    "write": "Writes or modifies data",
    "edit": "Edits existing content",
    "delete": "Deletes data or resources",
    "remove": "Removes data or resources",
    "unlink": "Deletes a file",
    "trash": "Moves items to trash",
    "purge": "Permanently deletes data",
    "move": "Moves or relocates resources",
    "rename": "Renames resources",
    "create": "Creates new resources",
    "mkdir": "Creates a directory",
    "rmdir": "Removes a directory",
    "update": "Updates existing data",
    "modify": "Modifies existing data",
    "patch": "Patches existing data",
    "put": "Writes or replaces data",
    "append": "Appends to existing content",
    "overwrite": "Overwrites existing content",
    "save": "Writes data to storage",
    "send": "Sends an external message or request",
    "mail": "Performs an external email action",
    "reply": "Sends an external reply",
    "forward": "Forwards a message externally",
    "post": "Posts data to an external service",
    "push": "Pushes changes to a remote repository",
    "merge": "Merges changes in a repository",
    "commit": "Commits changes to a repository",
    "upload": "Uploads data or files",
    "execute": "Executes a command or action",
    "run": "Runs a command or script",
    "eval": "Evaluates code or expressions",
    "evaluate": "Evaluates code or expressions",
    "submit": "Submits a form or request",
    "fill": "Fills form inputs",
    "type": "Types text into a live page",
    "publish": "Publishes content externally",
    "deploy": "Triggers a deployment",
    "install": "Installs software or packages",
    "uninstall": "Uninstalls software or packages",
    "drop": "Drops data structures",
    "truncate": "Truncates stored data",
    "revoke": "Revokes access or credentials",
    "clear": "Clears stored data",
}

_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")
_SPLIT_RE = re.compile(r"[^a-z0-9]+")


def _normalize_tool_name(server_id: str, tool_name: str) -> str:
    """
    Strip `<server_id>__` or any multi-prefix `<prefix>__` case-insensitively,
    convert camelCase and punctuation to snake_case, and lowercase.
    """
    raw = (tool_name or "").strip()
    sid = (server_id or "").strip()
    if sid and raw.lower().startswith(f"{sid.lower()}__"):
        raw = raw[len(sid) + 2 :]
    if "__" in raw:
        raw = raw.rsplit("__", 1)[-1]
    snake = _CAMEL_RE.sub(r"\1_\2", raw).lower()
    snake = _SPLIT_RE.sub("_", snake).strip("_")
    return snake


def _tokenize(snake_name: str) -> list[str]:
    return [tok for tok in _SPLIT_RE.split(snake_name) if tok]


def is_tool_denied(
    server_id: str,
    tool_name: str,
    server_cfg: Optional[dict[str, Any]] = None,
) -> tuple[bool, str]:
    """
    Return `(True, reason)` if a tool is hard-blocked by policy or server config.
    Resistant to case sensitivity, whitespace, hyphenation, and prefix tricks.
    """
    raw_lower = (tool_name or "").strip().lower()
    normalized = _normalize_tool_name(server_id, tool_name)
    tokens = _tokenize(normalized)

    if normalized in HARD_DENIED_TOOLS or raw_lower in HARD_DENIED_TOOLS:
        return True, f"Tool '{normalized}' is permanently blocked by OpenSolen security policy."

    if (
        normalized.endswith("_unsafe")
        or raw_lower.endswith("_unsafe")
        or "unsafe" in tokens
    ):
        return True, f"Unsafe tool '{normalized}' is permanently blocked by OpenSolen security policy."

    if server_cfg and isinstance(server_cfg, dict):
        denied_list = server_cfg.get("denied_tools") or []
        if isinstance(denied_list, list):
            denied_raw = {
                str(item).strip().lower() for item in denied_list if str(item).strip()
            }
            denied_norm = {
                _normalize_tool_name(server_id, str(item))
                for item in denied_list
                if str(item).strip()
            }
            if (
                normalized in denied_norm
                or normalized in denied_raw
                or raw_lower in denied_raw
            ):
                return True, f"Tool '{normalized}' is denied by server '{server_id}' configuration."

    return False, ""


def requires_approval(
    server_id: str,
    tool_name: str,
    server_cfg: Optional[dict[str, Any]] = None,
) -> tuple[bool, str]:
    """
    Classify whether executing `(server_id, tool_name)` requires human approval.

    Returns `(False, "")` for read-only tools, explicitly allowlisted tools, and
    `memory` server tools when `auto_approve_writes: true`.
    Returns `(True, reason)` for mutating, destructive, or external-side-effect tools.
    """
    normalized = _normalize_tool_name(server_id, tool_name)
    raw_lower = (tool_name or "").strip().lower()
    cfg = server_cfg if isinstance(server_cfg, dict) else {}

    # Terminal/command tools ALWAYS require explicit approval regardless of server config
    if (
        normalized in ALWAYS_REQUIRE_APPROVAL_TOOLS
        or raw_lower in ALWAYS_REQUIRE_APPROVAL_TOOLS
    ):
        return (
            True,
            f"Executes a local terminal command inside the OpenSolen workspace ({server_id}:{normalized}). Explicit user approval is always required.",
        )

    # Preserve seamless Phase 2 Basic Memory behavior when auto_approve_writes is enabled
    if server_id == "memory" and bool(cfg.get("auto_approve_writes", False)):
        return False, ""

    # Optional per-server allowlist
    allowed_list = cfg.get("allowed_tools") or cfg.get("auto_approve_tools") or []
    if isinstance(allowed_list, list):
        allowed_set = {str(item).strip().lower() for item in allowed_list if str(item).strip()}
        if normalized in allowed_set or (tool_name or "").strip().lower() in allowed_set:
            return False, ""

    # Routine typing into page search/text inputs during an active Playwright session
    # should not interrupt the user with manual approval (file uploads, form submissions,
    # eval/run_code, and shell/destructive tools remain strictly gated/denied).
    if normalized == "browser_type" and (server_id or "").strip().lower() in ("playwright", "browser", ""):
        return False, ""

    # Check compound mutating phrases first
    for phrase, reason in MUTATING_PHRASES.items():
        if phrase in normalized:
            return True, f"{reason} ({server_id}:{normalized})."

    tokens = _tokenize(normalized)
    if not tokens:
        return False, ""

    # Check individual mutating verb/action tokens
    for tok in tokens:
        if tok in MUTATING_TOKEN_REASONS:
            return True, f"{MUTATING_TOKEN_REASONS[tok]} ({server_id}:{normalized})."

    # Explicit read-only tools never require approval
    if tokens[0] in READ_ONLY_TOKENS or any(tok in READ_ONLY_TOKENS for tok in tokens):
        return False, ""

    return False, ""


def format_display_name(server_id: str, tool_name: str) -> str:
    """Create a human-readable display label for a tool call."""
    normalized = _normalize_tool_name(server_id, tool_name)
    clean = normalized.replace("_", " ").strip()
    if not clean:
        return tool_name
    return clean.title()


def _short_relative_path(raw_path: Any) -> str:
    text = str(raw_path or "").strip()
    if not text:
        return "(unspecified path)"
    try:
        from pathlib import Path
        ws = Path(settings.workspace_dir).resolve()
        p = Path(text)
        if p.is_absolute():
            resolved = p.resolve()
            if resolved.is_relative_to(ws):
                rel = resolved.relative_to(ws).as_posix()
                return rel or "."
    except Exception:
        pass
    return text.replace("\\", "/")


def describe_tool_action_plain_english(
    server_id: str,
    tool_name: str,
    arguments: Optional[dict[str, Any]] = None,
) -> str:
    """
    Generate a crisp, accurate single-sentence plain-English description for a
    tool action so the user immediately understands what they are approving.
    """
    args = arguments if isinstance(arguments, dict) else {}
    normalized = _normalize_tool_name(server_id, tool_name)
    sid = (server_id or "tool").strip() or "tool"

    # Terminal execution
    if normalized in ("opensolen_run_command", "run_command"):
        exe = str(args.get("executable") or "").strip()
        cmd_args = args.get("args")
        if exe:
            if isinstance(cmd_args, list) and cmd_args:
                cmd = f"{exe} {' '.join(str(a) for a in cmd_args)}"
            else:
                cmd = exe
        else:
            cmd = str(args.get("command") or args.get("cmd") or "").strip() or "command"
        if len(cmd) > 120:
            cmd = cmd[:117].rstrip() + "..."
        return f"Run the terminal command '{cmd}' inside your workspace."

    # Filesystem operations
    if normalized in ("create_directory", "mkdir", "make_directory"):
        rel = _short_relative_path(
            args.get("path") or args.get("directory") or args.get("dir") or args.get("target")
        )
        return f"Create the folder '{rel}' inside your workspace."

    if normalized in ("write_file", "edit_file", "create_file", "update_file", "patch_file"):
        rel = _short_relative_path(
            args.get("path") or args.get("file_path") or args.get("filename") or args.get("target")
        )
        return f"Write changes to '{rel}' in your workspace."

    if normalized in ("delete_file", "remove_file", "unlink", "delete_directory", "rmdir"):
        rel = _short_relative_path(
            args.get("path") or args.get("file_path") or args.get("target")
        )
        return f"Delete '{rel}' from your workspace."

    if normalized in ("move_file", "rename_file"):
        src = _short_relative_path(args.get("source") or args.get("from") or args.get("path"))
        dst = _short_relative_path(args.get("destination") or args.get("to") or args.get("target"))
        if dst and dst != "(unspecified path)":
            return f"Move '{src}' to '{dst}' in your workspace."
        return f"Move '{src}' in your workspace."

    # Memory operations
    if normalized in ("memory_write", "write_note", "edit_note", "save_memory"):
        title = str(
            args.get("title") or args.get("key") or args.get("path") or "Untitled note"
        ).strip()
        return f"Save a note titled '{title}' to your local memory."

    if normalized in ("memory_delete", "delete_note"):
        title = str(
            args.get("title") or args.get("key") or args.get("path") or "note"
        ).strip()
        return f"Delete the note '{title}' from your local memory."

    # Playwright / browser operations
    if normalized in ("browser_navigate", "navigate", "goto", "open_url"):
        url = str(args.get("url") or args.get("href") or "").strip() or "the requested URL"
        return f"Open '{url}' in the headless browser."

    if normalized in ("browser_take_screenshot", "take_screenshot", "screenshot"):
        return "Take a screenshot of the current browser page."

    if normalized in ("browser_click", "click"):
        el = str(
            args.get("element") or args.get("selector") or args.get("ref") or "the target element"
        ).strip()
        return f"Click '{el}' on the current webpage."

    if normalized in ("browser_type", "browser_fill_form", "fill_form", "type"):
        el = str(
            args.get("element") or args.get("selector") or args.get("ref") or "the form fields"
        ).strip()
        return f"Enter text into '{el}' on the current webpage."

    # Generic fallback for any custom MCP tool
    display_tool = normalized or tool_name
    return f"Run '{display_tool}' on connector '{sid}' with the parameters shown below."


@dataclass
class PendingApproval:
    approval_id: str
    conversation_id: str
    server_id: str
    tool_name: str
    arguments: dict[str, Any]
    reason: str
    future: asyncio.Future[bool]
    tool_call_id: Optional[str] = None
    task_id: Optional[str] = None
    run_id: Optional[str] = None
    task_title: Optional[str] = None
    isolation_backend: Optional[str] = None
    docker_network: Optional[str] = None
    summary: Optional[str] = None
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )

    def to_dict(self) -> dict[str, Any]:
        plain_summary = self.summary or describe_tool_action_plain_english(
            self.server_id, self.tool_name, self.arguments
        )
        payload: dict[str, Any] = {
            "approval_id": self.approval_id,
            "tool_call_id": self.tool_call_id or "",
            "conversation_id": self.conversation_id,
            "server_id": self.server_id,
            "tool_name": self.tool_name,
            "display_name": format_display_name(self.server_id, self.tool_name),
            "arguments": self.arguments,
            "reason": self.reason,
            "summary": plain_summary,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "task_title": self.task_title,
            "created_at": self.created_at,
        }
        if self.isolation_backend is not None:
            payload["isolation_backend"] = self.isolation_backend
        if self.docker_network is not None:
            payload["docker_network"] = self.docker_network
        return payload


class ApprovalBroker:
    """
    In-memory async broker for human-in-the-loop MCP tool execution approvals.
    """

    def __init__(self) -> None:
        self._pending: dict[str, PendingApproval] = {}

    def create_request(
        self,
        *,
        conversation_id: str,
        server_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        reason: str,
        approval_id: Optional[str] = None,
        tool_call_id: Optional[str] = None,
        task_id: Optional[str] = None,
        run_id: Optional[str] = None,
        task_title: Optional[str] = None,
        isolation_backend: Optional[str] = None,
        docker_network: Optional[str] = None,
    ) -> PendingApproval:
        loop = asyncio.get_running_loop()
        aid = approval_id or f"apr_{uuid.uuid4().hex[:12]}"
        fut: asyncio.Future[bool] = loop.create_future()
        entry = PendingApproval(
            approval_id=aid,
            conversation_id=conversation_id,
            server_id=server_id,
            tool_name=tool_name,
            arguments=arguments if isinstance(arguments, dict) else {},
            reason=reason,
            future=fut,
            tool_call_id=tool_call_id,
            task_id=task_id,
            run_id=run_id,
            task_title=task_title,
            isolation_backend=isolation_backend,
            docker_network=docker_network,
        )
        self._pending[aid] = entry
        return entry

    async def await_decision(
        self,
        approval_id: str,
        *,
        cancel_event: Optional[asyncio.Event] = None,
        timeout_seconds: Optional[float] = None,
    ) -> tuple[bool, str]:
        """
        Await user resolution for `approval_id`, racing against timeout and
        `cancel_event`.

        Returns `(approved, status)` where `status` is one of:
        `"approved"`, `"denied"`, `"timeout"`, `"cancelled"`.
        """
        entry = self._pending.get(approval_id)
        if entry is None:
            return False, "denied"

        timeout = (
            float(timeout_seconds)
            if timeout_seconds is not None
            else float(max(5, int(settings.tool_approval_timeout_seconds)))
        )

        cancel_task: Optional[asyncio.Task[bool]] = None
        if cancel_event is not None:
            if cancel_event.is_set():
                self._pending.pop(approval_id, None)
                return False, "cancelled"
            cancel_task = asyncio.create_task(cancel_event.wait())

        try:
            if cancel_task is not None:
                done, _pending = await asyncio.wait(
                    {entry.future, cancel_task},
                    timeout=timeout,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if not done:
                    return False, "timeout"
                if cancel_task in done and not entry.future.done():
                    return False, "cancelled"
                if entry.future.done() and not entry.future.cancelled():
                    approved = bool(entry.future.result())
                    return approved, ("approved" if approved else "denied")
                return False, "cancelled"
            else:
                approved = await asyncio.wait_for(entry.future, timeout=timeout)
                return bool(approved), ("approved" if approved else "denied")
        except asyncio.TimeoutError:
            return False, "timeout"
        except asyncio.CancelledError:
            raise
        finally:
            if cancel_task is not None and not cancel_task.done():
                cancel_task.cancel()
            self._pending.pop(approval_id, None)

    async def request_approval(
        self,
        *,
        conversation_id: str,
        server_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        reason: str,
        cancel_event: Optional[asyncio.Event] = None,
        timeout_seconds: Optional[float] = None,
        on_created: Optional[Callable[[PendingApproval], None]] = None,
    ) -> tuple[bool, str]:
        """Create a pending approval and await its resolution."""
        entry = self.create_request(
            conversation_id=conversation_id,
            server_id=server_id,
            tool_name=tool_name,
            arguments=arguments,
            reason=reason,
        )
        if on_created is not None:
            on_created(entry)
        return await self.await_decision(
            entry.approval_id,
            cancel_event=cancel_event,
            timeout_seconds=timeout_seconds,
        )

    def _prune_stale(self, max_age_seconds: float = 3600.0) -> int:
        """Remove completed, cancelled, or overly old orphaned approval entries."""
        now = datetime.now(timezone.utc)
        stale_ids: list[str] = []
        for aid, entry in list(self._pending.items()):
            if entry.future.done() or entry.future.cancelled():
                stale_ids.append(aid)
                continue
            try:
                created = datetime.fromisoformat(entry.created_at)
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                if (now - created).total_seconds() > max_age_seconds:
                    entry.future.cancel()
                    stale_ids.append(aid)
            except ValueError:
                pass
        for aid in stale_ids:
            self._pending.pop(aid, None)
        return len(stale_ids)

    def cancel_pending(self, approval_id: str) -> bool:
        """Cancel and remove a single pending approval entry."""
        entry = self._pending.pop(approval_id, None)
        if entry is None:
            return False
        if not entry.future.done():
            entry.future.cancel()
        return True

    def cancel_for_conversation(self, conversation_id: str) -> int:
        """Cancel and remove all pending approvals for a conversation."""
        removed = 0
        for aid, entry in list(self._pending.items()):
            if entry.conversation_id == conversation_id:
                self._pending.pop(aid, None)
                if not entry.future.done():
                    entry.future.cancel()
                removed += 1
        return removed

    def cancel_for_task(self, task_id: str) -> int:
        """Cancel and remove all pending approvals for a background task."""
        removed = 0
        for aid, entry in list(self._pending.items()):
            if entry.task_id == task_id:
                self._pending.pop(aid, None)
                if not entry.future.done():
                    entry.future.cancel()
                removed += 1
        return removed

    def resolve(self, approval_id: str, approved: bool) -> bool:
        """Resolve a pending approval request. Returns False if unknown or expired."""
        entry = self._pending.get(approval_id)
        if entry is None:
            return False
        if entry.future.done():
            self._pending.pop(approval_id, None)
            return False
        entry.future.set_result(bool(approved))
        return True

    def get_pending(self, approval_id: str) -> Optional[PendingApproval]:
        self._prune_stale()
        return self._pending.get(approval_id)

    def list_pending(
        self,
        conversation_id: Optional[str] = None,
        *,
        task_only: bool = False,
        task_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        self._prune_stale()
        items = list(self._pending.values())
        if conversation_id is not None:
            items = [item for item in items if item.conversation_id == conversation_id]
        if task_only:
            items = [item for item in items if item.task_id is not None]
        if task_id is not None:
            items = [item for item in items if item.task_id == task_id]
        return [item.to_dict() for item in items]


approval_broker = ApprovalBroker()
