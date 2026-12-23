"""
Read-only Home Dashboard aggregation service for OpenSolen v1.5.

Collects SQLite and filesystem metrics off the asyncio event loop via
`asyncio.to_thread(...)`, combines them with read-only in-memory state from
`MCPManager` and `ApprovalBroker`, and probes FreeLLMAPI reachability with a
fast bounded timeout + short in-memory TTL cache.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from app.core.config import settings
from app.database.database import get_connection
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mcp.manager import mcp_manager
from app.services.mcp.policy import approval_broker
from app.services.redaction import redact_text
from app.services.terminal_tool import get_terminal_isolation_status

logger = logging.getLogger("opensolen.dashboard")

DASHBOARD_API_VERSION = "1.9.0"
ROUTER_PROBE_TIMEOUT_SECONDS = 1.5
ROUTER_PROBE_TTL_SECONDS = 15.0

_router_probe_cache: dict[str, Any] = {
    "status": None,
    "checked_at": 0.0,
}


def reset_router_health_cache() -> None:
    """Clear the in-memory router health probe cache (used in tests and manual refresh)."""
    _router_probe_cache["status"] = None
    _router_probe_cache["checked_at"] = 0.0


async def check_router_status(*, force_refresh: bool = False) -> str:
    """
    Probe FreeLLMAPI reachability with a fast bounded timeout (~1.5s) and
    short in-memory TTL cache (~15s). Never leaks raw tracebacks.
    """
    now = time.monotonic()
    cached_status = _router_probe_cache.get("status")
    checked_at = float(_router_probe_cache.get("checked_at") or 0.0)
    if (
        not force_refresh
        and cached_status in ("online", "offline")
        and (now - checked_at) < ROUTER_PROBE_TTL_SECONDS
    ):
        return str(cached_status)

    status = "offline"
    try:
        ok, _detail = await asyncio.wait_for(
            freellmapi_client.ahealth_check(),
            timeout=ROUTER_PROBE_TIMEOUT_SECONDS,
        )
        status = "online" if ok else "offline"
    except asyncio.TimeoutError:
        logger.debug("Dashboard router health probe timed out.")
        status = "offline"
    except Exception as exc:
        logger.debug(
            "Dashboard router health probe failed: %s",
            redact_text(str(exc)),
        )
        status = "offline"

    _router_probe_cache["status"] = status
    _router_probe_cache["checked_at"] = time.monotonic()
    return status


def _count_memory_notes_sync() -> int:
    """Count readable `.md` notes inside `MEMORIES_DIR` without mutating disk."""
    root = settings.memories_path
    if not root.exists() or not root.is_dir():
        return 0
    try:
        resolved_root = root.resolve()
    except OSError:
        return 0

    count = 0
    for path in resolved_root.rglob("*.md"):
        try:
            resolved = path.resolve()
            resolved.relative_to(resolved_root)
            if resolved.is_file():
                count += 1
        except (OSError, ValueError):
            continue
    return count


def _collect_dashboard_data_sync() -> dict[str, Any]:
    """Run all read-only SQLite and filesystem queries in a single worker-thread pass."""
    memory_notes = _count_memory_notes_sync()

    conn = get_connection()
    try:
        cursor = conn.cursor()

        conversations_count = int(
            cursor.execute("SELECT COUNT(*) AS cnt FROM conversations").fetchone()["cnt"]
        )
        notebooks_count = int(
            cursor.execute("SELECT COUNT(*) AS cnt FROM notebooks").fetchone()["cnt"]
        )
        vault_files_count = int(
            cursor.execute(
                "SELECT COUNT(*) AS cnt FROM knowledge_sources WHERE expired_at IS NULL"
            ).fetchone()["cnt"]
        )
        active_tasks_count = int(
            cursor.execute(
                "SELECT COUNT(*) AS cnt FROM tasks WHERE enabled = 1"
            ).fetchone()["cnt"]
        )

        notebook_rows = cursor.execute(
            """
            SELECT
                n.id,
                n.name,
                n.description,
                n.updated_at,
                (
                    SELECT COUNT(*)
                    FROM conversations c
                    WHERE c.notebook_id = n.id
                ) AS chat_count,
                (
                    SELECT COUNT(*)
                    FROM knowledge_sources ks
                    WHERE ks.notebook_id = n.id
                      AND ks.expired_at IS NULL
                ) AS file_count
            FROM notebooks n
            ORDER BY n.updated_at DESC, n.id DESC
            LIMIT 4
            """
        ).fetchall()

        conversation_rows = cursor.execute(
            """
            SELECT
                c.id,
                c.title,
                c.notebook_id,
                n.name AS notebook_name,
                COALESCE(c.last_activity_at, MAX(m.created_at), c.created_at) AS updated_at,
                COUNT(m.id) AS message_count
            FROM conversations c
            LEFT JOIN notebooks n ON n.id = c.notebook_id
            LEFT JOIN messages m ON m.conversation_id = c.id
            GROUP BY c.id
            ORDER BY updated_at DESC, c.rowid DESC
            LIMIT 5
            """
        ).fetchall()

        task_rows = cursor.execute(
            """
            SELECT
                t.id,
                t.title,
                t.schedule_type,
                t.enabled,
                t.status,
                t.next_run_at,
                t.last_run_at,
                (
                    SELECT tr.status
                    FROM task_runs tr
                    WHERE tr.task_id = t.id
                    ORDER BY tr.started_at DESC
                    LIMIT 1
                ) AS latest_run_status
            FROM tasks t
            ORDER BY t.updated_at DESC, t.created_at DESC
            LIMIT 4
            """
        ).fetchall()
    finally:
        conn.close()

    recent_notebooks = [
        {
            "id": int(row["id"]),
            "name": row["name"],
            "description": row["description"] or "",
            "chat_count": int(row["chat_count"]),
            "file_count": int(row["file_count"]),
            "updated_at": row["updated_at"],
        }
        for row in notebook_rows
    ]

    recent_conversations = [
        {
            "id": row["id"],
            "title": row["title"] or "New Conversation",
            "notebook_id": int(row["notebook_id"]) if row["notebook_id"] is not None else None,
            "notebook_name": row["notebook_name"],
            "updated_at": row["updated_at"],
            "message_count": int(row["message_count"]),
        }
        for row in conversation_rows
    ]

    recent_tasks = [
        {
            "id": row["id"],
            "name": row["title"],
            "schedule_type": row["schedule_type"],
            "enabled": bool(row["enabled"]),
            "last_status": row["latest_run_status"] or row["status"],
            "next_run_at": row["next_run_at"],
            "last_run_at": row["last_run_at"],
        }
        for row in task_rows
    ]

    return {
        "counts": {
            "conversations": conversations_count,
            "notebooks": notebooks_count,
            "memory_notes": memory_notes,
            "vault_files": vault_files_count,
            "active_tasks": active_tasks_count,
        },
        "recent_notebooks": recent_notebooks,
        "recent_conversations": recent_conversations,
        "recent_tasks": recent_tasks,
    }


async def get_dashboard_summary(*, force_refresh: bool = False) -> dict[str, Any]:
    """Build the complete read-only dashboard summary payload."""
    data_task = asyncio.to_thread(_collect_dashboard_data_sync)
    router_task = check_router_status(force_refresh=force_refresh)
    isolation_task = get_terminal_isolation_status(force_refresh=force_refresh)
    collected, router_status, isolation_status = await asyncio.gather(
        data_task, router_task, isolation_task
    )

    servers = mcp_manager.list_servers()
    mcp_summary = {
        "enabled": sum(1 for s in servers if s.get("enabled")),
        "connected": sum(1 for s in servers if s.get("connected")),
        "total": len(servers),
    }

    terminal_isolation_summary = {
        "configured_mode": isolation_status["configured_mode"],
        "effective_mode": isolation_status["effective_mode"],
        "docker_available": bool(isolation_status["docker_available"]),
        "wsl_available": bool(isolation_status["wsl_available"]),
    }

    pending_approvals = len(approval_broker.list_pending(task_only=False))

    counts = dict(collected["counts"])
    counts["pending_approvals"] = pending_approvals

    from app.services.system_resources import evaluate_chroma_ram_warning

    chroma_ram_warning = await asyncio.to_thread(evaluate_chroma_ram_warning)

    return {
        "counts": counts,
        "health": {
            "backend": "ok",
            "version": DASHBOARD_API_VERSION,
            "router": router_status,
            "mcp_servers": mcp_summary,
            "terminal_isolation": terminal_isolation_summary,
        },
        "chroma_ram_warning": chroma_ram_warning,
        "recent_notebooks": collected["recent_notebooks"],
        "recent_conversations": collected["recent_conversations"],
        "recent_tasks": collected["recent_tasks"],
    }
