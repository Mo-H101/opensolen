"""
Full-system audit tests covering Phases 1 through 8 (Pre-v1.2 Gate).
All tests run against the isolated temporary directories provided by conftest.py.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.database.migrations.manager import LATEST_DATABASE_VERSION, migrate
from app.main import app
from app.services.chat.agent_loop import AgentLoopOutcome, run_agentic_stream
from app.services.chat.conversation import (
    add_message,
    create_conversation,
    get_messages,
)
from app.services.chat.title_generator import _clean_generated_title
from app.services.export import (
    _markdown_block_to_html,
    render_conversation_print_html,
    render_notebook_markdown,
    render_notebook_print_html,
)
from app.services.files.service import save_file
from app.services.knowledge.repository import add_source
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mcp.manager import mcp_manager
from app.services.mcp.policy import approval_broker
from app.services.notebooks import create_notebook, get_notebook_detail
from app.services.retention import sweep_expired_chat_attachments
from app.services.search import search_messages
from app.services.tasks.repository import create_task, create_task_run, get_task_run
from app.services.tasks.runner import TaskRunner


# ---------------------------------------------------------------------------
# Phase 1: Migrations idempotency, Conversation CRUD, Title reasoning strip
# ---------------------------------------------------------------------------


def test_migrations_idempotent_and_conversation_crud():
    assert LATEST_DATABASE_VERSION == 15
    # Re-running migrate() on an already-migrated DB must succeed cleanly
    migrate()

    client = TestClient(app)
    r_create = client.post("/api/conversations", json={"title": "Audit Chat", "assistant": "coding"})
    assert r_create.status_code == 201
    conv = r_create.json()
    conv_id = conv["id"]

    r_get = client.get(f"/api/conversations/{conv_id}")
    assert r_get.status_code == 200
    assert r_get.json()["title"] == "Audit Chat"

    r_patch = client.patch(f"/api/conversations/{conv_id}", json={"title": "Renamed Audit Chat"})
    assert r_patch.status_code == 200
    assert r_patch.json()["title"] == "Renamed Audit Chat"

    r_del = client.delete(f"/api/conversations/{conv_id}")
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True

    assert client.get(f"/api/conversations/{conv_id}").status_code == 404


def test_title_generator_strips_reasoning_blocks_and_prefixes():
    assert _clean_generated_title("<think>Let me analyze...</think>\nSQLite FTS5 Search") == "SQLite FTS5 Search"
    assert _clean_generated_title("<thinking>internal chain</thinking>OpenSolen Routing") == "OpenSolen Routing"
    assert _clean_generated_title("Thinking Process:\nFastAPI Streaming Guide") == "FastAPI Streaming Guide"
    assert _clean_generated_title("<think>unclosed reasoning only") == ""


# ---------------------------------------------------------------------------
# Phase 2: Memory Drawer CRUD
# ---------------------------------------------------------------------------


def test_memory_drawer_crud_endpoints():
    client = TestClient(app)

    r_put = client.put(
        "/api/memories/projects/audit-note.md",
        json={"content": "# Audit Note\nVerified locally."},
    )
    assert r_put.status_code == 200
    assert "Verified locally." in r_put.json()["content"]

    r_get = client.get("/api/memories/projects/audit-note.md")
    assert r_get.status_code == 200
    assert r_get.json()["content"].startswith("# Audit Note")

    r_list = client.get("/api/memories", params={"q": "audit"})
    assert r_list.status_code == 200
    assert any(n["path"] == "projects/audit-note.md" for n in r_list.json()["notes"])

    r_del = client.delete("/api/memories/projects/audit-note.md")
    assert r_del.status_code == 200
    assert client.get("/api/memories/projects/audit-note.md").status_code == 404


# ---------------------------------------------------------------------------
# Phase 3: SHA-256 File Deduplication
# ---------------------------------------------------------------------------


def test_file_vault_sha256_deduplication():
    payload = b"Identical OpenSolen document content for SHA-256 dedup check.\n"
    first = save_file(filename="doc-a.txt", data=payload, mime_type="text/plain")
    second = save_file(filename="doc-b.txt", data=payload, mime_type="text/plain")

    assert first.file_hash == second.file_hash
    assert first.stored_path == second.stored_path


# ---------------------------------------------------------------------------
# Phase 4: Disk-locked mcp_servers.json
# ---------------------------------------------------------------------------


def test_mcp_servers_api_is_strictly_disk_locked():
    client = TestClient(app)
    # No route exists to create or inject arbitrary MCP server commands/URLs
    r_post_root = client.post(
        "/api/tools/servers",
        json={"id": "evil", "command": "cmd.exe", "args": ["/c", "whoami"]},
    )
    assert r_post_root.status_code in (404, 405)

    r_put = client.put(
        "/api/tools/servers/evil",
        json={"command": "cmd.exe", "args": ["/c", "whoami"]},
    )
    assert r_put.status_code in (404, 405)


# ---------------------------------------------------------------------------
# Phase 5: Retention preserves Basic Memory notes & Notebook files & transcripts
# ---------------------------------------------------------------------------


def test_retention_never_deletes_memory_notes_or_transcripts():
    mem_file = settings.basic_memory_path / "keep-me.md"
    mem_file.parent.mkdir(parents=True, exist_ok=True)
    mem_file.write_text("# Important Memory\nNever auto-delete.", encoding="utf-8")

    conv = create_conversation(title="Preserved Transcript")
    add_message(conv["id"], "auto", "user", "Important chat message")

    sweep_expired_chat_attachments()

    assert mem_file.exists()
    assert len(get_messages(conv["id"])) == 1


# ---------------------------------------------------------------------------
# Phase 6: Background Task Policy Gate & ApprovalBroker enforcement
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_background_task_enforces_policy_and_never_auto_approves_mutating_tools(
    monkeypatch: pytest.MonkeyPatch,
):
    """
    Verify that a background task:
    1. Hard-denies `*_unsafe` tools immediately without calling mcp_manager.call_tool.
    2. Pauses in `waiting_approval` via ApprovalBroker for mutating tools (never auto-approves).
    3. Cleanly denies execution if the user denies the approval request.
    """
    executed_tools: list[str] = []
    call_round = 0

    async def fake_stream(payload):
        nonlocal call_round
        call_round += 1
        if call_round == 1:
            # Round 1: model attempts both a hard-denied unsafe tool and a mutating write tool
            yield {
                "type": "delta",
                "content": "",
                "reasoning": None,
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_unsafe_1",
                        "type": "function",
                        "function": {
                            "name": "playwright__browser_run_code_unsafe",
                            "arguments": '{"code": "alert(1)"}',
                        },
                    },
                    {
                        "index": 1,
                        "id": "call_write_1",
                        "type": "function",
                        "function": {
                            "name": "filesystem__write_file",
                            "arguments": '{"path": "test.txt", "content": "hi"}',
                        },
                    },
                ],
                "finish_reason": "tool_calls",
                "chunk": {"choices": [{"finish_reason": "tool_calls"}]},
            }
        else:
            yield {"type": "meta", "routed_via": "test/mock"}
            yield {"type": "delta", "content": "Task respected policy.", "reasoning": None, "tool_calls": None, "chunk": {}}

    async def fake_call_tool(tool_name: str, args: dict):
        executed_tools.append(tool_name)
        return "executed", True

    def fake_resolve_tool(tool_name: str):
        if "__" in tool_name:
            srv, raw = tool_name.split("__", 1)
            return srv, raw, None
        return "default", tool_name, None

    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", fake_stream)
    monkeypatch.setattr(mcp_manager, "call_tool", fake_call_tool)
    monkeypatch.setattr(mcp_manager, "resolve_tool", fake_resolve_tool)
    monkeypatch.setattr(mcp_manager, "get_openai_tools", lambda: [])

    task = create_task(title="Policy Audit Task", prompt="Run unsafe and write tools", agent_mode=True)
    conv = create_conversation(title="[Task] Policy Audit Task")
    run = create_task_run(task_id=task["id"], conversation_id=conv["id"], status="running")

    runner = TaskRunner()
    cancel_event = asyncio.Event()

    async def deny_when_pending():
        for _ in range(100):
            pending = approval_broker.list_pending()
            if pending:
                # Confirm the task actually paused and entered waiting_approval
                current_run = get_task_run(run["id"])
                assert current_run is not None
                assert current_run["status"] == "waiting_approval"
                approval_broker.resolve(pending[0]["approval_id"], False)
                return
            await asyncio.sleep(0.02)
        raise AssertionError("Background task never paused for ApprovalBroker!")

    deny_watcher = asyncio.create_task(deny_when_pending())
    await runner._execute_run(task, run, conv["id"], cancel_event)
    await deny_watcher

    # Neither the hard-denied unsafe tool nor the user-denied mutating tool may have executed
    assert executed_tools == []
    final_run = get_task_run(run["id"])
    assert final_run is not None
    assert final_run["status"] == "completed"


# ---------------------------------------------------------------------------
# Phase 8: FTS5 Delete Cascade + XSS Payloads + Notebook Export with Files & RTL
# ---------------------------------------------------------------------------


def test_fts5_delete_endpoint_removes_stale_hits_and_handles_xss_content():
    client = TestClient(app)
    r_create = client.post("/api/conversations", json={"title": "XSS & Delete Test"})
    conv_id = r_create.json()["id"]

    add_message(
        conv_id,
        "auto",
        "user",
        'Payload <script>alert("xss")</script> <img src=x onerror=alert(1)> sentinelword',
    )

    hits_before = search_messages("sentinelword")
    assert len(hits_before) == 1

    # Deleting via REST API must remove messages and leave zero stale FTS5 hits
    r_del = client.delete(f"/api/conversations/{conv_id}")
    assert r_del.status_code == 200
    assert search_messages("sentinelword") == []


def test_export_html_escaping_rtl_persian_and_notebook_attached_files():
    # Verify code blocks containing HTML/script tags are escaped cleanly
    raw_html = _markdown_block_to_html(
        'Check this:\n```html\n<div class="x"><script>alert(1)</script></div>\n```\nسلام دنیا — تست فارسی'
    )
    assert "<script>" not in raw_html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in raw_html
    assert 'dir="rtl"' in raw_html

    # Verify Notebook export includes permanent attached knowledge_sources (display_name)
    nb = create_notebook(
        name="Persian & Code Research",
        description="پژوهش معماری",
        instructions="Keep examples concise.",
    )
    stored = save_file(filename="architecture-spec.txt", data=b"Spec body", mime_type="text/plain")
    add_source(
        source_id="src-audit-1",
        file_id=stored.id,
        display_name="architecture-spec.txt",
        page_count=3,
        status="ready",
        created_at="2026-12-19T00:00:00+00:00",
        notebook_id=nb["id"],
        retention_policy="permanent",
    )

    detail = get_notebook_detail(nb["id"])
    assert detail is not None

    md = render_notebook_markdown(detail, [])
    assert "architecture-spec.txt (3 pages)" in md
    assert "Attached Files:** 1" in md

    nb_html = render_notebook_print_html(detail, [])
    assert "<!DOCTYPE html>" in nb_html
    assert "architecture-spec.txt" in nb_html
    assert "unicode-bidi: plaintext" in nb_html

    conv = create_conversation(title="تست فارسی", notebook_id=nb["id"])
    add_message(conv["id"], "auto", "user", "سلام! <script>alert(1)</script>")
    chat_html = render_conversation_print_html(conv, get_messages(conv["id"]), notebook_name=nb["name"])
    assert "<!DOCTYPE html>" in chat_html
    assert "<script>alert(1)</script>" not in chat_html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in chat_html
