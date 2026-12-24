"""
Permanent Task G backend test suite:
1. Incremental token-by-token streaming latency (proves zero whole-response buffering
   across agent_loop -> ActiveStreamRegistry -> /api/chat/stream SSE).
2. Detached background generation for POST /api/chat/edit and POST /api/chat/regenerate:
   disconnecting the first SSE subscriber leaves the background task alive in
   ActiveStreamRegistry, allows reattaching via GET /api/chat/streams/{id}, and persists
   the final assistant message to SQLite.
3. Duplicate pending edit guard (reuses pending user branch instead of duplicating).
4. Open-Meteo live weather enrichment in run_fast_web_search + empty-snippet filtering.
"""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

import pytest

from app.api import chat as chat_api
from app.services.chat.conversation import (
    add_message,
    create_conversation,
    get_messages,
)
from app.services.chat.edit_message_service import prepare_edit_message
from app.services.chat.stream_buffer import active_stream_registry
from app.services.llm.freellmapi_client import freellmapi_client
from app.services import research as research_svc


class _DummyRequest:
    def __init__(self, disconnected: bool = False) -> None:
        self.disconnected = disconnected

    async def is_disconnected(self) -> bool:
        return self.disconnected


def _parse_sse_chunk(raw_chunk: str | bytes) -> list[tuple[str, dict[str, Any]]]:
    text = raw_chunk.decode("utf-8") if isinstance(raw_chunk, bytes) else str(raw_chunk)
    events: list[tuple[str, dict[str, Any]]] = []
    for block in text.split("\n\n"):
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


@pytest.mark.asyncio
async def test_incremental_token_streaming_no_buffering(monkeypatch):
    """
    Emit 5 tokens spaced 100ms apart from FreeLLMAPI and assert token #1 arrives
    at the StreamingResponse SSE iterator immediately (< 150ms, well BEFORE token #5
    finishes at ~400ms+), proving zero whole-response buffering.
    """
    active_stream_registry.clear()

    async def fake_stream(payload: dict[str, Any]):
        yield {"type": "meta", "routed_via": "mock-stream/fast"}
        for idx, word in enumerate(["Hello ", "from ", "true ", "token ", "streaming!"]):
            if idx > 0:
                await asyncio.sleep(0.10)
            yield {
                "type": "delta",
                "content": word,
                "reasoning": None,
                "tool_calls": None,
                "finish_reason": None,
                "chunk": {"choices": [{"delta": {"content": word}, "finish_reason": None}]},
            }

    async def fake_title(_seed: str, model: str | None = None) -> str:
        return "Streaming Latency Test"

    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", fake_stream)
    monkeypatch.setattr(
        freellmapi_client,
        "aget_cached_model_ids",
        lambda **kw: asyncio.sleep(0, result=["mock-fast"]),
    )
    monkeypatch.setattr(chat_api, "generate_title", fake_title)

    req = _DummyRequest()
    body = chat_api.ChatStreamRequest(message="Test incremental streaming", model="auto")
    t0 = time.monotonic()
    resp = await chat_api.chat_stream_endpoint(body, req)  # type: ignore[arg-type]

    token_timestamps: list[tuple[float, str]] = []
    async for raw_chunk in resp.body_iterator:
        for ev, payload in _parse_sse_chunk(raw_chunk):
            if ev == "delta" and payload.get("content"):
                token_timestamps.append((time.monotonic() - t0, payload["content"]))

    assert len(token_timestamps) == 5
    first_elapsed = token_timestamps[0][0]
    last_elapsed = token_timestamps[-1][0]
    assert first_elapsed < 0.25, f"First token delayed: {first_elapsed:.3f}s"
    assert last_elapsed - first_elapsed >= 0.30, (
        f"Tokens appeared buffered! first={first_elapsed:.3f}s, last={last_elapsed:.3f}s"
    )
    assert "".join(tok for _, tok in token_timestamps) == "Hello from true token streaming!"


@pytest.mark.asyncio
async def test_edit_stream_survives_disconnect_and_reattaches(monkeypatch):
    """
    Start POST /api/chat/edit, disconnect the first SSE subscriber mid-stream,
    verify the detached background task stays alive in ActiveStreamRegistry,
    reattach via GET /api/chat/streams/{conversation_id}, and confirm SQLite persistence.
    """
    active_stream_registry.clear()
    conv = create_conversation(assistant="auto", title="Edit Detach Test")
    conv_id = conv["id"]
    u_id = add_message(conv_id, "auto", "user", "Original prompt")
    add_message(conv_id, "auto", "assistant", "Original reply", parent_id=u_id)

    token_gate = asyncio.Event()

    async def fake_stream(payload: dict[str, Any]):
        yield {"type": "meta", "routed_via": "mock-edit/model"}
        yield {
            "type": "delta",
            "content": "Edited ",
            "reasoning": None,
            "tool_calls": None,
            "finish_reason": None,
            "chunk": {"choices": [{"delta": {"content": "Edited "}, "finish_reason": None}]},
        }
        await token_gate.wait()
        yield {
            "type": "delta",
            "content": "resumed reply!",
            "reasoning": None,
            "tool_calls": None,
            "finish_reason": "stop",
            "chunk": {"choices": [{"delta": {"content": "resumed reply!"}, "finish_reason": "stop"}]},
        }

    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", fake_stream)
    monkeypatch.setattr(
        freellmapi_client,
        "aget_cached_model_ids",
        lambda **kw: asyncio.sleep(0, result=["mock-edit"]),
    )

    req1 = _DummyRequest()
    edit_body = chat_api.EditMessageRequest(
        conversation_id=conv_id,
        message_id=u_id,
        content="Updated prompt",
        stream=True,
    )
    resp1 = await chat_api.chat_edit_endpoint(edit_body, req1)  # type: ignore[arg-type]

    # 1. Read until first delta, then simulate browser Ctrl+R disconnect
    ait1 = resp1.body_iterator.__aiter__()
    saw_first_delta = False
    while True:
        raw_chunk = await ait1.__anext__()
        for ev, payload in _parse_sse_chunk(raw_chunk):
            if ev == "delta" and payload.get("content") == "Edited ":
                saw_first_delta = True
                break
        if saw_first_delta:
            break
    req1.disconnected = True
    await ait1.aclose()

    # 2. Verify background stream is STILL alive in ActiveStreamRegistry
    assert conv_id in active_stream_registry.list_active_conversation_ids()

    # 3. Release gate and reattach via resume_chat_stream_endpoint
    token_gate.set()
    req2 = _DummyRequest()
    resp2 = await chat_api.resume_chat_stream_endpoint(conv_id, req2, after_seq=0)  # type: ignore[arg-type]
    replayed_text: list[str] = []
    saw_done = False
    async for raw_chunk in resp2.body_iterator:
        for ev, payload in _parse_sse_chunk(raw_chunk):
            if ev == "delta" and payload.get("content"):
                replayed_text.append(payload["content"])
            elif ev == "done":
                saw_done = True

    assert saw_done is True
    assert "".join(replayed_text) == "Edited resumed reply!"

    # 4. Confirm final assistant reply persisted to SQLite
    msgs = get_messages(conv_id)
    assert msgs[-2]["role"] == "user"
    assert msgs[-2]["content"] == "Updated prompt"
    assert msgs[-1]["role"] == "assistant"
    assert msgs[-1]["content"] == "Edited resumed reply!"


@pytest.mark.asyncio
async def test_regenerate_stream_survives_disconnect_and_reattaches(monkeypatch):
    """
    Start POST /api/chat/regenerate, disconnect mid-stream, verify background task
    stays alive in ActiveStreamRegistry, reattach, and confirm SQLite persistence.
    """
    active_stream_registry.clear()
    conv = create_conversation(assistant="auto", title="Regen Detach Test")
    conv_id = conv["id"]
    u_id = add_message(conv_id, "auto", "user", "Explain gravity")
    a_id = add_message(conv_id, "auto", "assistant", "Old reply", parent_id=u_id)

    token_gate = asyncio.Event()

    async def fake_stream(payload: dict[str, Any]):
        yield {"type": "meta", "routed_via": "mock-regen/model"}
        yield {
            "type": "delta",
            "content": "Fresh ",
            "reasoning": None,
            "tool_calls": None,
            "finish_reason": None,
            "chunk": {"choices": [{"delta": {"content": "Fresh "}, "finish_reason": None}]},
        }
        await token_gate.wait()
        yield {
            "type": "delta",
            "content": "regenerated answer.",
            "reasoning": None,
            "tool_calls": None,
            "finish_reason": "stop",
            "chunk": {"choices": [{"delta": {"content": "regenerated answer."}, "finish_reason": "stop"}]},
        }

    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", fake_stream)
    monkeypatch.setattr(
        freellmapi_client,
        "aget_cached_model_ids",
        lambda **kw: asyncio.sleep(0, result=["mock-regen"]),
    )

    req1 = _DummyRequest()
    regen_body = chat_api.RegenerateRequest(
        conversation_id=conv_id,
        message_id=a_id,
        stream=True,
    )
    resp1 = await chat_api.chat_regenerate_endpoint(regen_body, req1)  # type: ignore[arg-type]

    ait1 = resp1.body_iterator.__aiter__()
    while True:
        raw_chunk = await ait1.__anext__()
        if any(ev == "delta" and p.get("content") == "Fresh " for ev, p in _parse_sse_chunk(raw_chunk)):
            break
    req1.disconnected = True
    await ait1.aclose()

    assert conv_id in active_stream_registry.list_active_conversation_ids()

    token_gate.set()
    req2 = _DummyRequest()
    resp2 = await chat_api.resume_chat_stream_endpoint(conv_id, req2, after_seq=0)  # type: ignore[arg-type]
    replayed: list[str] = []
    async for raw_chunk in resp2.body_iterator:
        for ev, payload in _parse_sse_chunk(raw_chunk):
            if ev == "delta" and payload.get("content"):
                replayed.append(payload["content"])

    assert "".join(replayed) == "Fresh regenerated answer."
    msgs = get_messages(conv_id)
    assert msgs[-1]["role"] == "assistant"
    assert msgs[-1]["content"] == "Fresh regenerated answer."


@pytest.mark.asyncio
async def test_edit_duplicate_pending_user_message_guard():
    """Calling prepare_edit_message twice with the same pending content reuses the user message."""
    conv = create_conversation(assistant="auto", title="Dedup Edit Guard")
    conv_id = conv["id"]
    u_id = add_message(conv_id, "auto", "user", "First prompt")
    add_message(conv_id, "auto", "assistant", "First reply", parent_id=u_id)

    res1 = await prepare_edit_message(
        conversation_id=conv_id,
        message_id=u_id,
        new_content="Edited once",
    )
    res2 = await prepare_edit_message(
        conversation_id=conv_id,
        message_id=u_id,
        new_content="Edited once",
    )
    assert res1[0] == res2[0]


@pytest.mark.asyncio
async def test_open_meteo_weather_enrichment_in_fast_web_search(monkeypatch):
    """
    Verify run_fast_web_search enriches weather queries with structured Open-Meteo
    current conditions + high/low and strips empty link-only results when richer
    snippets are available.
    """
    assert research_svc._extract_weather_location("how's the weather in amsterdam?") == "amsterdam"
    assert research_svc._extract_weather_location("weather in tokyo today") == "tokyo"
    assert research_svc._extract_weather_location("Write a Python sort function") is None

    async def fake_fetch_weather(query: str, **kwargs):
        return {
            "title": "Live Weather — Amsterdam, North Holland, Netherlands",
            "domain": "open-meteo.com",
            "url": "https://open-meteo.com/",
            "snippet": (
                "Current weather in Amsterdam, North Holland, Netherlands: 8.5°C (47.3°F), "
                "feels like 5.2°C (41.4°F), Partly cloudy, humidity 78%, wind 16.0 km/h (9.9 mph), "
                "Today's high 10.2°C (50.4°F), low 4.1°C (39.4°F)."
            ),
        }

    async def fake_parallel_search(queries, **kwargs):
        return (
            [
                {
                    "index": 1,
                    "title": "Amsterdam Weather — AccuWeather",
                    "domain": "accuweather.com",
                    "url": "https://www.accuweather.com/en/nl/amsterdam/249758/weather-forecast/249758",
                    "snippet": "",
                },
                {
                    "index": 2,
                    "title": "Amsterdam Forecast",
                    "domain": "weather.com",
                    "url": "https://weather.com/weather/today/l/Amsterdam",
                    "snippet": "Partly cloudy skies with mild breeze across Amsterdam.",
                },
            ],
            [],
        )

    monkeypatch.setattr(research_svc, "fetch_live_weather_source", fake_fetch_weather)
    monkeypatch.setattr(research_svc, "execute_parallel_search", fake_parallel_search)

    sources, warnings = await research_svc.run_fast_web_search("how's the weather in amsterdam?")
    assert warnings == []
    assert len(sources) == 2
    assert sources[0]["domain"] == "open-meteo.com"
    assert "8.5°C" in sources[0]["snippet"]
    assert "47.3°F" in sources[0]["snippet"]
    assert "Partly cloudy" in sources[0]["snippet"]
    assert all(s["domain"] != "accuweather.com" for s in sources)
