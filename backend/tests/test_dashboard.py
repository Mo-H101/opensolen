from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.core.config import settings
from app.database.database import get_connection
from app.main import app
from app.services import dashboard as dashboard_service
from app.services.chat.conversation import add_message, create_conversation
from app.services.knowledge.repository import add_source
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mcp.manager import mcp_manager
from app.services.mcp.policy import approval_broker
from app.services.notebooks import create_notebook
from app.services.tasks.repository import create_task


@pytest.fixture(autouse=True)
def _reset_dashboard_cache():
    dashboard_service.reset_router_health_cache()
    yield
    dashboard_service.reset_router_health_cache()


def test_dashboard_summary_empty_db(monkeypatch: pytest.MonkeyPatch):
    async def _fake_health_check():
        return True, "HTTP 200"

    monkeypatch.setattr(freellmapi_client, "ahealth_check", _fake_health_check)
    monkeypatch.setattr(
        mcp_manager,
        "list_servers",
        lambda: [
            {"id": "memory", "enabled": True, "connected": True},
            {"id": "web_search", "enabled": True, "connected": False},
            {"id": "github", "enabled": False, "connected": False},
        ],
    )

    client = TestClient(app)
    resp = client.get("/api/dashboard/summary")
    assert resp.status_code == 200
    data = resp.json()

    assert data["counts"] == {
        "conversations": 0,
        "notebooks": 0,
        "memory_notes": 0,
        "vault_files": 0,
        "active_tasks": 0,
        "pending_approvals": 0,
    }
    assert data["health"] == {
        "backend": "ok",
        "version": "1.9.0",
        "router": "online",
        "mcp_servers": {
            "enabled": 2,
            "connected": 1,
            "total": 3,
        },
        "terminal_isolation": {
            "configured_mode": "local",
            "effective_mode": "local",
            "docker_available": False,
            "wsl_available": False,
        },
    }
    assert data["recent_notebooks"] == []
    assert data["recent_conversations"] == []
    assert data["recent_tasks"] == []


def test_dashboard_summary_populated_and_sorted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    async def _fake_health_check():
        return True, "HTTP 200"

    monkeypatch.setattr(freellmapi_client, "ahealth_check", _fake_health_check)
    monkeypatch.setattr(
        mcp_manager,
        "list_servers",
        lambda: [{"id": "memory", "enabled": True, "connected": True}],
    )

    # Create 2 notebooks with deterministic updated_at ordering
    nb_old = create_notebook(name="Archive Notes", description="Older project")
    nb_new = create_notebook(name="OpenSolen Research", description="Active AI work")

    now = datetime.now(timezone.utc)
    older_ts = (now - timedelta(hours=3)).isoformat()
    newer_ts = (now - timedelta(minutes=10)).isoformat()

    conn = get_connection()
    try:
        conn.execute(
            "UPDATE notebooks SET updated_at = ? WHERE id = ?",
            (older_ts, nb_old["id"]),
        )
        conn.execute(
            "UPDATE notebooks SET updated_at = ? WHERE id = ?",
            (newer_ts, nb_new["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    # Add a knowledge source linked to nb_new and one standalone
    add_source(
        source_id="src-nb-1",
        file_id="file-nb-1",
        display_name="architecture.pdf",
        page_count=4,
        status="ready",
        created_at=newer_ts,
        notebook_id=nb_new["id"],
        retention_policy="permanent",
    )
    add_source(
        source_id="src-standalone-1",
        file_id="file-standalone-1",
        display_name="notes.md",
        page_count=1,
        status="ready",
        created_at=older_ts,
        notebook_id=None,
        retention_policy="ephemeral",
    )

    # Create 2 conversations (one in nb_new, one standalone)
    conv_old = create_conversation(title="Older Standalone Chat")
    add_message(conv_old["id"], "auto", "user", "Hello")

    conv_new = create_conversation(title="OpenSolen v1.5 Planning", notebook_id=nb_new["id"])
    add_message(conv_new["id"], "auto", "user", "Let's plan v1.5")
    add_message(conv_new["id"], "auto", "assistant", "Sounds great!")

    conn = get_connection()
    try:
        conn.execute(
            "UPDATE conversations SET last_activity_at = ?, created_at = ? WHERE id = ?",
            (older_ts, older_ts, conv_old["id"]),
        )
        conn.execute(
            "UPDATE conversations SET last_activity_at = ?, created_at = ? WHERE id = ?",
            (newer_ts, newer_ts, conv_new["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    # Create 2 Basic Memory markdown notes (one nested)
    mem_root = settings.basic_memory_path
    (mem_root / "projects").mkdir(parents=True, exist_ok=True)
    (mem_root / "profile.md").write_text("# Profile\n\nBuilder.", encoding="utf-8")
    (mem_root / "projects" / "opensolen.md").write_text("# OpenSolen\n\nLocal AI.", encoding="utf-8")
    (mem_root / "ignored.txt").write_text("Not markdown", encoding="utf-8")

    # Create 2 tasks (one enabled, one paused/disabled)
    task_active = create_task(
        title="Morning Briefing",
        prompt="Summarize updates",
        schedule_type="cron",
        schedule_expr="0 8 * * *",
        enabled=True,
        status="idle",
        next_run_at=(now + timedelta(hours=12)).isoformat(),
    )
    task_paused = create_task(
        title="Weekly Cleanup",
        prompt="Clean up notes",
        schedule_type="interval",
        schedule_expr="1440",
        enabled=False,
        status="paused",
    )

    conn = get_connection()
    try:
        conn.execute(
            "UPDATE tasks SET updated_at = ? WHERE id = ?",
            (older_ts, task_paused["id"]),
        )
        conn.execute(
            "UPDATE tasks SET updated_at = ? WHERE id = ?",
            (newer_ts, task_active["id"]),
        )
        conn.commit()
    finally:
        conn.close()

    # Inject a live pending approval into ApprovalBroker
    loop = asyncio.new_event_loop()
    try:
        fut = loop.create_future()
        from app.services.mcp.policy import PendingApproval

        approval_broker._pending["apr_test_1"] = PendingApproval(
            approval_id="apr_test_1",
            conversation_id=conv_new["id"],
            server_id="terminal",
            tool_name="opensolen_run_command",
            arguments={"command": "pytest"},
            reason="Requires approval",
            future=fut,
            task_id=task_active["id"],
            task_title=task_active["title"],
        )

        client = TestClient(app)
        resp = client.get("/api/dashboard/summary")
        assert resp.status_code == 200
        data = resp.json()
    finally:
        approval_broker._pending.clear()
        loop.close()

    assert data["counts"] == {
        "conversations": 2,
        "notebooks": 2,
        "memory_notes": 2,
        "vault_files": 2,
        "active_tasks": 1,
        "pending_approvals": 1,
    }

    assert [nb["name"] for nb in data["recent_notebooks"]] == [
        "OpenSolen Research",
        "Archive Notes",
    ]
    assert data["recent_notebooks"][0]["chat_count"] == 1
    assert data["recent_notebooks"][0]["file_count"] == 1

    assert [c["title"] for c in data["recent_conversations"]] == [
        "OpenSolen v1.5 Planning",
        "Older Standalone Chat",
    ]
    assert data["recent_conversations"][0]["notebook_id"] == nb_new["id"]
    assert data["recent_conversations"][0]["notebook_name"] == "OpenSolen Research"
    assert data["recent_conversations"][0]["message_count"] == 2
    assert data["recent_conversations"][1]["notebook_id"] is None
    assert data["recent_conversations"][1]["notebook_name"] is None

    assert [t["name"] for t in data["recent_tasks"]] == [
        "Morning Briefing",
        "Weekly Cleanup",
    ]
    assert data["recent_tasks"][0]["enabled"] is True
    assert data["recent_tasks"][0]["last_status"] == "idle"
    assert data["recent_tasks"][1]["enabled"] is False
    assert data["recent_tasks"][1]["last_status"] == "paused"


def test_dashboard_summary_router_offline_and_cache(monkeypatch: pytest.MonkeyPatch):
    calls = {"count": 0}

    async def _failing_health_check():
        calls["count"] += 1
        raise RuntimeError("Connection refused to http://localhost:3001/v1")

    monkeypatch.setattr(freellmapi_client, "ahealth_check", _failing_health_check)
    monkeypatch.setattr(mcp_manager, "list_servers", lambda: [])

    client = TestClient(app)

    # First call probes and gracefully returns router: offline (no HTTP 500)
    resp1 = client.get("/api/dashboard/summary")
    assert resp1.status_code == 200
    assert resp1.json()["health"]["router"] == "offline"
    assert calls["count"] == 1

    # Second immediate call uses the 15s TTL cache
    resp2 = client.get("/api/dashboard/summary")
    assert resp2.status_code == 200
    assert resp2.json()["health"]["router"] == "offline"
    assert calls["count"] == 1

    # Manual refresh bypasses the cache
    async def _online_health_check():
        calls["count"] += 1
        return True, "HTTP 200"

    monkeypatch.setattr(freellmapi_client, "ahealth_check", _online_health_check)
    resp3 = client.get("/api/dashboard/summary?refresh=true")
    assert resp3.status_code == 200
    assert resp3.json()["health"]["router"] == "online"
    assert calls["count"] == 2
