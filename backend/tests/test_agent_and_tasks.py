from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient
import pytest

from app.main import app as opensolen_app
from app.services.chat import agent_loop
from app.services.chat.agent_loop import (
    AgentLoopOutcome,
    MAX_TOOL_OUTPUT_CHARS,
    _bound_tool_output,
    _finalize_tool_calls,
    _parse_tool_arguments,
    run_agentic_stream,
)
from app.services.chat.conversation import create_conversation
from app.services.mcp.policy import ApprovalBroker


# ---------------------------------------------------------------------------
# 1. Agent Loop Parsing, Deduplication & Output Bounds
# ---------------------------------------------------------------------------

def test_parse_tool_arguments_resilient_to_malformed_and_fenced_json():
    assert _parse_tool_arguments("") == {}
    assert _parse_tool_arguments(None) == {}
    assert _parse_tool_arguments('{"a": 1}') == {"a": 1}
    assert _parse_tool_arguments('```json\n{"a": 2}\n```') == {"a": 2}
    malformed = _parse_tool_arguments('{"broken": ')
    assert malformed == {"raw": '{"broken": '}


def test_finalize_tool_calls_deduplicates_duplicate_ids():
    acc = {
        0: {"id": "call_dup", "type": "function", "function": {"name": "tool_a", "arguments": "{}"}},
        1: {"id": "call_dup", "type": "function", "function": {"name": "tool_b", "arguments": "{}"}},
    }
    calls = _finalize_tool_calls(acc)
    assert len(calls) == 2
    assert calls[0]["id"] != calls[1]["id"]


def test_bound_tool_output_truncates_oversized_text():
    huge = "A" * (MAX_TOOL_OUTPUT_CHARS + 5000)
    bounded = _bound_tool_output(huge)
    assert len(bounded) < len(huge)
    assert "truncated 5000 characters" in bounded


@pytest.mark.asyncio
async def test_opensolen_update_plan_is_isolated_from_mcp_manager(monkeypatch: pytest.MonkeyPatch):
    """opensolen_update_plan must emit plan_update and NEVER forward to mcp_manager.call_tool."""
    conv = create_conversation(title="Agent Plan Test")
    call_round = {"n": 0}
    mcp_called = {"called": False}

    async def fake_stream(payload):
        call_round["n"] += 1
        if call_round["n"] == 1:
            yield {
                "type": "delta",
                "content": "",
                "reasoning": None,
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_plan_1",
                        "type": "function",
                        "function": {
                            "name": "opensolen_update_plan",
                            "arguments": json.dumps(
                                {
                                    "steps": [
                                        {"id": "1", "title": "Inspect files", "status": "completed"},
                                        {"id": "2", "title": "Write report", "status": "in_progress"},
                                    ]
                                }
                            ),
                        },
                    }
                ],
                "chunk": {"choices": [{"finish_reason": "tool_calls"}]},
            }
        else:
            yield {
                "type": "delta",
                "content": "Plan executed.",
                "reasoning": None,
                "tool_calls": None,
                "chunk": {"choices": [{"finish_reason": "stop"}]},
            }

    async def fail_if_called(*args, **kwargs):
        mcp_called["called"] = True
        return "should not run", False

    monkeypatch.setattr(agent_loop.freellmapi_client, "achat_stream_messages", fake_stream)
    monkeypatch.setattr(agent_loop.mcp_manager, "get_openai_tools", lambda: [])
    monkeypatch.setattr(agent_loop.mcp_manager, "call_tool", fail_if_called)

    outcome = AgentLoopOutcome()
    cancel_event = asyncio.Event()
    events = []
    async for ev_name, ev_data in run_agentic_stream(
        conversation_id=conv["id"],
        assistant="auto",
        prompt_messages=[{"role": "user", "content": "Run a multi-step plan"}],
        model="auto",
        temperature=0.2,
        cancel_event=cancel_event,
        outcome=outcome,
        agent_mode=True,
    ):
        events.append((ev_name, ev_data))

    assert mcp_called["called"] is False
    plan_events = [data for name, data in events if name == "plan_update"]
    assert len(plan_events) == 1
    assert len(outcome.plan_steps) == 2
    assert outcome.plan_steps[0]["title"] == "Inspect files"
    assert outcome.final_text == "Plan executed."


# ---------------------------------------------------------------------------
# 2. ApprovalBroker (Approve, Deny, Timeout, Cancel & Leak Cleanup)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_approval_broker_approve_deny_timeout_and_cancel():
    broker = ApprovalBroker()

    # Approve
    entry = broker.create_request(
        conversation_id="c1",
        server_id="filesystem",
        tool_name="write_file",
        arguments={"path": "a.txt"},
        reason="Writes file",
    )
    assert broker.resolve(entry.approval_id, True) is True
    approved, status = await broker.await_decision(entry.approval_id, timeout_seconds=1.0)
    assert (approved, status) == (True, "approved")
    assert broker.list_pending() == []

    # Deny
    entry2 = broker.create_request(
        conversation_id="c1",
        server_id="email",
        tool_name="send_email",
        arguments={},
        reason="Sends email",
    )
    assert broker.resolve(entry2.approval_id, False) is True
    approved, status = await broker.await_decision(entry2.approval_id, timeout_seconds=1.0)
    assert (approved, status) == (False, "denied")
    assert broker.list_pending() == []

    # Timeout
    entry3 = broker.create_request(
        conversation_id="c2",
        server_id="email",
        tool_name="send_email",
        arguments={},
        reason="Sends email",
    )
    approved, status = await broker.await_decision(entry3.approval_id, timeout_seconds=0.05)
    assert (approved, status) == (False, "timeout")
    assert broker.list_pending() == []

    # Cancel via cancel_event
    entry4 = broker.create_request(
        conversation_id="c3",
        server_id="email",
        tool_name="send_email",
        arguments={},
        reason="Sends email",
        task_id="task_xyz",
    )
    ev = asyncio.Event()
    ev.set()
    approved, status = await broker.await_decision(entry4.approval_id, cancel_event=ev, timeout_seconds=1.0)
    assert (approved, status) == (False, "cancelled")
    assert broker.list_pending() == []

    # Orphan cleanup via cancel_for_conversation / cancel_for_task
    broker.create_request(
        conversation_id="c_orphan",
        server_id="filesystem",
        tool_name="write_file",
        arguments={},
        reason="Writes file",
        task_id="t_orphan",
    )
    assert len(broker.list_pending()) == 1
    assert broker.cancel_for_task("t_orphan") == 1
    assert broker.list_pending() == []


# ---------------------------------------------------------------------------
# 3. Tasks API CRUD & 400 Schedule Validation
# ---------------------------------------------------------------------------

def test_tasks_crud_and_schedule_validation():
    client = TestClient(opensolen_app)

    # Invalid schedule_type -> 400
    bad_type = client.post(
        "/api/tasks",
        json={"title": "Bad", "prompt": "Hi", "schedule_type": "weekly", "run_immediately": False},
    )
    assert bad_type.status_code == 400

    # Invalid interval -> 400
    bad_int = client.post(
        "/api/tasks",
        json={"title": "Bad Int", "prompt": "Hi", "schedule_type": "interval", "schedule_expr": "0"},
    )
    assert bad_int.status_code == 400

    # Invalid cron -> 400
    bad_cron = client.post(
        "/api/tasks",
        json={"title": "Bad Cron", "prompt": "Hi", "schedule_type": "cron", "schedule_expr": "not a cron"},
    )
    assert bad_cron.status_code == 400

    # Valid cron task CRUD
    created = client.post(
        "/api/tasks",
        json={
            "title": "Morning Digest",
            "prompt": "Summarize today's updates",
            "schedule_type": "cron",
            "schedule_expr": "0 8 * * *",
            "run_immediately": False,
        },
    )
    assert created.status_code == 200
    task = created.json()["task"]
    task_id = task["id"]
    assert task["schedule_type"] == "cron"
    assert task["schedule_expr"] == "0 8 * * *"

    listed = client.get("/api/tasks")
    assert listed.status_code == 200
    assert any(t["id"] == task_id for t in listed.json()["tasks"])

    patched = client.patch(f"/api/tasks/{task_id}", json={"enabled": False})
    assert patched.status_code == 200
    assert patched.json()["task"]["enabled"] is False
    assert patched.json()["task"]["status"] == "paused"

    deleted = client.delete(f"/api/tasks/{task_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
