"""
M3.3 Backend Tests — Keyset Pagination, Out-of-Band SSE Metadata & Resumable Active Streams.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.chat.conversation import add_message, create_conversation
from app.services.chat.stream_buffer import ActiveStreamRegistry, active_stream_registry


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


def test_keyset_pagination_returns_deterministic_slices_and_has_more():
    client = TestClient(app)
    conv = create_conversation(assistant="auto", title="Long Thread")
    conv_id = conv["id"]

    ids: list[int] = []
    for i in range(12):
        role = "user" if i % 2 == 0 else "assistant"
        mid = add_message(conv_id, "auto", role, f"Message #{i}")
        ids.append(mid)

    # Backward-compatible default (no pagination params) returns all 12
    full_resp = client.get(f"/api/conversations/{conv_id}")
    assert full_resp.status_code == 200
    full_data = full_resp.json()
    assert len(full_data["messages"]) == 12
    assert "has_more" not in full_data

    # Page 1: latest 5 messages (Message #7..#11)
    p1 = client.get(f"/api/conversations/{conv_id}?limit=5").json()
    assert [m["id"] for m in p1["messages"]] == ids[7:12]
    assert p1["has_more"] is True
    assert p1["next_before_id"] == ids[7]

    # Page 2: next 5 older messages via /messages?before_id=...
    p2 = client.get(
        f"/api/conversations/{conv_id}/messages?before_id={p1['next_before_id']}&limit=5"
    ).json()
    assert [m["id"] for m in p2["messages"]] == ids[2:7]
    assert p2["has_more"] is True
    assert p2["next_before_id"] == ids[2]

    # Page 3: final 2 oldest messages via before_seq alias
    p3 = client.get(
        f"/api/conversations/{conv_id}/messages?before_seq={p2['next_before_id']}&limit=5"
    ).json()
    assert [m["id"] for m in p3["messages"]] == ids[0:2]
    assert p3["has_more"] is False
    assert p3["next_before_id"] is None


def test_out_of_band_sse_metadata_events(monkeypatch):
    async def fake_agentic_stream(
        *,
        conversation_id,
        assistant,
        prompt_messages,
        model,
        model_candidates,
        temperature,
        cancel_event,
        request,
        outcome,
        persist_tool_messages=True,
        agent_mode=False,
    ):
        outcome.routed_via = "test/mock-model"
        outcome.final_text = "Got it, I saved your preference."
        yield ("meta", {"routed_via": "test/mock-model"})
        yield (
            "memory_updated",
            {
                "conversation_id": conversation_id,
                "tool": "memory_write",
                "title": "Preferred Editor",
                "summary": "Saved preference: Neovim",
            },
        )
        yield ("delta", {"content": "Got it, I saved your preference."})

    async def fake_generate_title(seed: str, model=None) -> str:
        return "Editor Preference Saved"

    monkeypatch.setattr("app.api.chat.run_agentic_stream", fake_agentic_stream)
    monkeypatch.setattr("app.api.chat.generate_title", fake_generate_title)

    client = TestClient(app)
    resp = client.post(
        "/api/chat/stream",
        json={"message": "Remember that I use Neovim"},
    )
    assert resp.status_code == 200
    events = _parse_sse_events(resp.text)
    event_names = [name for name, _ in events]

    assert "new_thread_created" in event_names
    assert "memory_updated" in event_names
    assert "done" in event_names

    new_thread_payload = next(data for name, data in events if name == "new_thread_created")
    memory_payload = next(data for name, data in events if name == "memory_updated")

    assert new_thread_payload["conversation_id"]
    assert memory_payload["tool"] == "memory_write"
    assert memory_payload["title"] == "Preferred Editor"

    # Title generation now runs asynchronously out-of-band via post_turn_worker so
    # `/api/chat/stream` emits `done` without waiting for title LLM latency.
    from app.services.chat.conversation import get_conversation
    import time

    conv_id = new_thread_payload["conversation_id"]
    deadline = time.perf_counter() + 2.0
    conv = get_conversation(conv_id)
    while time.perf_counter() < deadline and (not conv or conv.get("title") != "Editor Preference Saved"):
        time.sleep(0.02)
        conv = get_conversation(conv_id)
    assert conv is not None
    assert conv["title"] == "Editor Preference Saved"


@pytest.mark.asyncio
async def test_active_stream_registry_replays_buffered_and_streams_live_and_cleans_up():
    registry = ActiveStreamRegistry(default_cleanup_delay=0.05)
    conv_id = "conv-resume-unit"
    registry.start_stream(conv_id)

    # Publish buffered tokens before subscriber attaches
    registry.publish(conv_id, "delta", {"content": "Hello "})
    registry.publish(conv_id, "delta", {"content": "world"})

    received: list[tuple[int, str, dict[str, Any]]] = []

    async def reader():
        async for item in registry.subscribe(conv_id):
            received.append(item)

    task = asyncio.create_task(reader())
    await asyncio.sleep(0.01)

    # Publish live token after subscriber attached, then finish
    registry.publish(conv_id, "delta", {"content": "!"})
    registry.publish(conv_id, "done", {"conversation_id": conv_id, "stopped": False})
    registry.finish_stream(conv_id, cleanup_delay=0.05)

    await asyncio.wait_for(task, timeout=2.0)

    assert [(e, d) for _, e, d in received] == [
        ("delta", {"content": "Hello "}),
        ("delta", {"content": "world"}),
        ("delta", {"content": "!"}),
        ("done", {"conversation_id": conv_id, "stopped": False}),
    ]

    # Automatic cleanup removes session shortly after completion
    await asyncio.sleep(0.09)
    assert registry.get_session(conv_id) is None

    # Cancel cleans up immediately
    registry.start_stream("conv-cancel-unit")
    assert registry.has_active_stream("conv-cancel-unit") is True
    registry.cancel_stream("conv-cancel-unit")
    assert registry.get_session("conv-cancel-unit") is None


def test_resume_stream_http_endpoint_replays_events_and_404s_when_missing():
    active_stream_registry.clear()
    client = TestClient(app)

    missing = client.get("/api/chat/streams/non-existent-conv")
    assert missing.status_code == 404

    conv_id = "conv-http-resume"
    active_stream_registry.start_stream(conv_id)
    active_stream_registry.publish(conv_id, "delta", {"content": "Buffered chunk 1. "})
    active_stream_registry.publish(conv_id, "delta", {"content": "Buffered chunk 2."})
    active_stream_registry.publish(conv_id, "done", {"conversation_id": conv_id, "stopped": False})
    active_stream_registry.finish_stream(conv_id, cleanup_delay=5.0)

    try:
        res = client.get(f"/api/chat/streams/{conv_id}")
        assert res.status_code == 200
        events = _parse_sse_events(res.text)
        assert events == [
            ("delta", {"content": "Buffered chunk 1. "}),
            ("delta", {"content": "Buffered chunk 2."}),
            ("done", {"conversation_id": conv_id, "stopped": False}),
        ]
    finally:
        active_stream_registry.clear()
