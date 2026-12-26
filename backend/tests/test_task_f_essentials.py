"""
Permanent Task F backend test suite:
1. Auto-web-search heuristic (`needs_auto_web_search`) & smart tool scoping (`detect_smart_tool_groups`)
2. Plain-English 1-sentence approval summaries (`describe_tool_action_plain_english`)
3. Seamless mid-stream model handoff on 429 rate limit
4. All-models-exhausted partial preservation + `POST /api/chat/continue` + `"continue"` prompt awareness
5. Refresh-proof background generation surviving client disconnect + `GET /api/chat/streams/active` + `GET /api/chat/streams/{id}` replay
6. Strict `updated_at DESC` conversation ordering
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import chat as chat_api
from app.main import app
from app.services.chat.conversation import (
    add_message,
    create_conversation,
    get_messages,
)
from app.services.chat.smart_intent import (
    detect_smart_tool_groups,
    needs_auto_web_search,
)
from app.services.chat.stream_buffer import active_stream_registry
from app.services.llm.freellmapi_client import FreeLLMAPIHTTPError, freellmapi_client
from app.services.mcp.approval_broker import describe_tool_action_plain_english


def _parse_sse(raw: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw.split("\n\n"):
        block = block.strip()
        if not block or block.startswith(":"):
            continue
        ev_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event:"):
                ev_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].strip())
        if data_lines:
            try:
                events.append((ev_name, json.loads("\n".join(data_lines))))
            except json.JSONDecodeError:
                pass
    return events


def test_auto_web_search_heuristic_and_smart_tool_scoping():
    # Live/freshness queries -> True
    assert needs_auto_web_search("What's the weather in Tokyo today?") is True
    assert needs_auto_web_search("Latest Tauri release news") is True
    assert needs_auto_web_search("Bitcoin price right now") is True
    assert needs_auto_web_search("Look up the OpenAI API changelog online") is True

    # Casual / coding / conceptual queries -> False
    assert needs_auto_web_search("Hello") is False
    assert needs_auto_web_search("Thanks!") is False
    assert needs_auto_web_search("Write a Python Fibonacci function") is False
    assert needs_auto_web_search("Explain recursion") is False

    # Smart tool scoping: casual chat -> 0 tool groups
    casual = detect_smart_tool_groups([{"role": "user", "content": "Hello"}], agent_mode=False)
    assert not any(casual.values())

    # Workspace file intent -> filesystem only
    fs_groups = detect_smart_tool_groups(
        [{"role": "user", "content": "Read the report.csv file in my workspace"}],
        agent_mode=False,
    )
    assert fs_groups["filesystem"] is True
    assert fs_groups["terminal"] is False
    assert fs_groups["playwright"] is False

    # Terminal intent -> terminal group
    term_groups = detect_smart_tool_groups(
        [{"role": "user", "content": "Run a python script to parse data.json"}],
        agent_mode=False,
    )
    assert term_groups["terminal"] is True

    # Memory intent -> memory group
    mem_groups = detect_smart_tool_groups(
        [{"role": "user", "content": "What do you remember about my preferred stack?"}],
        agent_mode=False,
    )
    assert mem_groups["memory"] is True


def test_plain_english_approval_summaries():
    term = describe_tool_action_plain_english(
        "terminal",
        "opensolen_run_command",
        {"executable": "python", "args": ["script.py", "--dry-run"]},
    )
    assert term == "Run the terminal command 'python script.py --dry-run' inside your workspace."

    mkdir = describe_tool_action_plain_english(
        "filesystem",
        "create_directory",
        {"path": "reports/2026"},
    )
    assert mkdir == "Create the folder 'reports/2026' inside your workspace."

    wf = describe_tool_action_plain_english(
        "filesystem",
        "write_file",
        {"path": "notes/todo.md", "content": "hi"},
    )
    assert wf == "Write changes to 'notes/todo.md' in your workspace."

    mem = describe_tool_action_plain_english(
        "memory",
        "memory_write",
        {"title": "Project Preferences"},
    )
    assert mem == "Save a note titled 'Project Preferences' to your local memory."

    nav = describe_tool_action_plain_english(
        "playwright",
        "browser_navigate",
        {"url": "https://example.com"},
    )
    assert nav == "Open 'https://example.com' in the headless browser."

    shot = describe_tool_action_plain_english(
        "playwright",
        "browser_take_screenshot",
        {},
    )
    assert shot == "Take a screenshot of the current browser page."

    generic = describe_tool_action_plain_english(
        "custom_crm",
        "sync_contacts",
        {"limit": 10},
    )
    assert "sync_contacts" in generic and "custom_crm" in generic


def test_mid_stream_model_handoff_on_429(monkeypatch: pytest.MonkeyPatch):
    freellmapi_client.set_cached_model_ids(["model-a", "model-b"])

    async def _fake_title(_seed: str, model: str = "auto") -> str:
        return "Handoff Test"

    monkeypatch.setattr(chat_api, "generate_title", _fake_title)

    async def _fake_stream(payload: dict[str, Any]):
        m = payload.get("model")
        if m == "model-a":
            yield {"type": "meta", "routed_via": "provider-a/model-a"}
            yield {"type": "delta", "content": "Part 1 of the answer. "}
            raise FreeLLMAPIHTTPError(429, "HTTP 429 rate limit exceeded")
        yield {"type": "meta", "routed_via": "provider-b/model-b"}
        yield {"type": "delta", "content": "Part 2 seamlessly continued."}

    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", _fake_stream)

    client = TestClient(app)
    resp = client.post(
        "/api/chat/stream",
        json={"message": "Explain clean architecture", "model": "model-a", "assistant": "general"},
    )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)

    switch_events = [d for name, d in events if name == "model_switch"]
    assert len(switch_events) == 1
    assert switch_events[0]["from_model"] == "model-a"
    assert switch_events[0]["to_model"] == "model-b"

    done_ev = next(d for name, d in events if name == "done")
    assert done_ev["incomplete"] is False
    conv_id = done_ev["conversation_id"]

    msgs = get_messages(conv_id)
    assistant_msgs = [m for m in msgs if m["role"] == "assistant"]
    assert len(assistant_msgs) == 1
    assert assistant_msgs[0]["content"] == "Part 1 of the answer. Part 2 seamlessly continued."
    freellmapi_client.reset_model_catalog_cache()


def test_all_models_exhausted_partial_preservation_and_continue(monkeypatch: pytest.MonkeyPatch):
    freellmapi_client.set_cached_model_ids(["only-model"])

    async def _fake_title(_seed: str, model: str = "auto") -> str:
        return "Partial Save Test"

    monkeypatch.setattr(chat_api, "generate_title", _fake_title)

    phase = {"step": "fail"}

    async def _fake_stream(payload: dict[str, Any]):
        if phase["step"] == "fail":
            yield {"type": "meta", "routed_via": "provider/only-model"}
            yield {"type": "delta", "content": "Draft section 1..."}
            raise FreeLLMAPIHTTPError(429, "HTTP 429 rate limit exceeded")
        yield {"type": "meta", "routed_via": "provider/only-model"}
        yield {"type": "delta", "content": " and section 2."}

    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", _fake_stream)

    client = TestClient(app)
    resp1 = client.post(
        "/api/chat/stream",
        json={"message": "Write a two-part draft", "model": "only-model", "assistant": "general"},
    )
    assert resp1.status_code == 200
    events1 = _parse_sse(resp1.text)
    partial_ev = next(d for name, d in events1 if name == "partial_saved")
    assert partial_ev["incomplete"] is True
    assert partial_ev["incomplete_reason"] == "rate_limit"

    done1 = next(d for name, d in events1 if name == "done")
    conv_id = done1["conversation_id"]
    msg_id = done1["message_id"]
    assert done1["incomplete"] is True
    assert msg_id is not None

    saved_before = [m for m in get_messages(conv_id) if m["role"] == "assistant"]
    assert len(saved_before) == 1
    assert saved_before[0]["content"] == "Draft section 1..."
    assert saved_before[0].get("incomplete") is True

    # Now model recovers -> call POST /api/chat/continue
    phase["step"] = "recover"
    resp2 = client.post(
        "/api/chat/continue",
        json={"conversation_id": conv_id, "message_id": msg_id, "model": "only-model"},
    )
    assert resp2.status_code == 200
    events2 = _parse_sse(resp2.text)
    done2 = next(d for name, d in events2 if name == "done")
    assert done2["incomplete"] is False
    assert done2["message_id"] == msg_id

    saved_after = [m for m in get_messages(conv_id) if m["role"] == "assistant"]
    assert len(saved_after) == 1
    assert saved_after[0]["content"] == "Draft section 1... and section 2."
    assert not saved_after[0].get("incomplete")
    freellmapi_client.reset_model_catalog_cache()


@pytest.mark.asyncio
async def test_background_stream_survives_client_disconnect_and_reattaches(
    monkeypatch: pytest.MonkeyPatch,
):
    active_stream_registry.clear()
    freellmapi_client.set_cached_model_ids(["slow-model"])

    async def _fake_title(_seed: str, model: str = "auto") -> str:
        return "Disconnect Resume Test"

    monkeypatch.setattr(chat_api, "generate_title", _fake_title)

    release_second_half = asyncio.Event()

    async def _slow_stream(payload: dict[str, Any]):
        yield {"type": "meta", "routed_via": "provider/slow-model"}
        yield {"type": "delta", "content": "Chunk A. "}
        await release_second_half.wait()
        yield {"type": "delta", "content": "Chunk B complete."}

    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", _slow_stream)

    conv = create_conversation(assistant="general", title="Refresh Test")
    conv_id = conv["id"]

    # 1. Start stream via endpoint handler directly, read Chunk A, then close first reader
    #    (simulating browser refresh / TCP socket disconnect mid-stream).
    from starlette.requests import Request as StarletteRequest

    fake_req = StarletteRequest(
        {"type": "http", "method": "POST", "path": "/api/chat/stream", "headers": []}
    )
    body = chat_api.ChatStreamRequest(
        conversation_id=conv_id,
        message="Stream slowly",
        model="slow-model",
    )
    streaming_resp = await chat_api.chat_stream_endpoint(body, fake_req)
    first_iter = streaming_resp.body_iterator.__aiter__()
    seen_chunk_a = False
    while not seen_chunk_a:
        chunk = await asyncio.wait_for(first_iter.__anext__(), timeout=3.0)
        text_chunk = chunk.decode("utf-8") if isinstance(chunk, bytes) else str(chunk)
        if "Chunk A." in text_chunk:
            seen_chunk_a = True
    # Close first reader mid-stream (simulate browser refresh)
    await first_iter.aclose()
    assert seen_chunk_a is True

    # 2. Verify background task is STILL active in ActiveStreamRegistry & /streams/active
    active_payload = await chat_api.list_active_streams_endpoint()
    assert conv_id in active_payload["active_conversation_ids"]
    assert active_stream_registry.has_active_stream(conv_id) is True

    # 3. Reattach via GET /api/chat/streams/{conversation_id}, then release Chunk B
    fake_resume_req = StarletteRequest(
        {"type": "http", "method": "GET", "path": f"/api/chat/streams/{conv_id}", "headers": []}
    )

    async def _never_disconnected() -> bool:
        return False

    fake_resume_req.is_disconnected = _never_disconnected  # type: ignore[method-assign]
    resume_resp = await chat_api.resume_chat_stream_endpoint(conv_id, fake_resume_req, after_seq=0)

    async def _release_later():
        await asyncio.sleep(0.05)
        release_second_half.set()

    releaser = asyncio.create_task(_release_later())
    replayed_chunks: list[str] = []
    async for raw_chunk in resume_resp.body_iterator:
        replayed_chunks.append(
            raw_chunk.decode("utf-8") if isinstance(raw_chunk, bytes) else str(raw_chunk)
        )
    await releaser
    replayed_text = "".join(replayed_chunks)

    assert "Chunk A." in replayed_text
    assert "Chunk B complete." in replayed_text
    assert "event: done" in replayed_text

    msgs = get_messages(conv_id)
    assistant_msgs = [m for m in msgs if m["role"] == "assistant"]
    assert len(assistant_msgs) == 1
    assert assistant_msgs[0]["content"] == "Chunk A. Chunk B complete."
    freellmapi_client.reset_model_catalog_cache()


def test_conversation_updated_at_recency_ordering():
    c_old = create_conversation(assistant="general", title="Older Thread")
    time.sleep(0.02)
    c_new = create_conversation(assistant="general", title="Newer Thread")

    client = TestClient(app)
    r1 = client.get("/api/conversations")
    assert r1.status_code == 200
    ids1 = [c["id"] for c in r1.json()["conversations"]]
    assert ids1.index(c_new["id"]) < ids1.index(c_old["id"])

    # Send a new message to the older thread -> must jump to index 0
    time.sleep(0.02)
    add_message(c_old["id"], "general", "user", "Bumping this thread to the top!")

    r2 = client.get("/api/conversations")
    assert r2.status_code == 200
    ids2 = [c["id"] for c in r2.json()["conversations"]]
    assert ids2[0] == c_old["id"]
