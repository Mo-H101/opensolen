"""
Offline-safe tests for MCP tool-returned inline screenshots (v1.6 polish):
- ImageContent extraction from MCP CallToolResult without leaking base64 to LLM/FTS5
- SHA-256 deduplicated File Vault storage & message_images linking on assistant messages
- SSE streaming of captured images on tool_result and done events
- Graceful handling of corrupt base64 / disallowed MIME types without crashing the turn
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from app.database.database import get_connection
from app.main import app
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mcp.manager import (
    IMAGE_CAPTURED_PLACEHOLDER,
    _parse_tool_result,
    mcp_manager,
)
from app.services.notebooks import create_notebook

# Valid 1x1 transparent PNG
VALID_1X1_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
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


def test_parse_tool_result_extracts_image_and_strips_raw_base64():
    fake_result = SimpleNamespace(
        isError=False,
        content=[
            SimpleNamespace(type="text", text="Captured homepage screenshot."),
            SimpleNamespace(type="image", data=VALID_1X1_PNG_B64, mimeType="image/png"),
        ],
    )

    output, ok, images = _parse_tool_result(fake_result)
    assert ok is True
    assert "Captured homepage screenshot." in output
    assert IMAGE_CAPTURED_PLACEHOLDER in output
    assert VALID_1X1_PNG_B64 not in output
    assert len(images) == 1
    assert images[0]["mime_type"] == "image/png"
    assert images[0]["data"] == VALID_1X1_PNG_B64


def test_chat_stream_persists_and_streams_mcp_tool_screenshot(
    monkeypatch: pytest.MonkeyPatch,
):
    nb = create_notebook(name="Playwright Checks", description="", instructions="")

    # Stub MCP tool registry + call_tool_with_media returning a valid PNG screenshot
    monkeypatch.setattr(
        mcp_manager,
        "get_openai_tools",
        lambda: [
            {
                "type": "function",
                "function": {
                    "name": "playwright__browser_take_screenshot",
                    "description": "Take a screenshot",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
    )
    monkeypatch.setattr(
        mcp_manager,
        "resolve_tool",
        lambda name: ("playwright", "browser_take_screenshot", {}),
    )

    async def _fake_call_tool_with_media(name: str, arguments=None):
        return (
            f"Screenshot saved.\n{IMAGE_CAPTURED_PLACEHOLDER}",
            True,
            [{"data": VALID_1X1_PNG_B64, "mime_type": "image/png"}],
        )

    monkeypatch.setattr(mcp_manager, "call_tool_with_media", _fake_call_tool_with_media)

    round_counter = {"n": 0}

    async def _fake_achat_stream_messages(payload):
        round_counter["n"] += 1
        if round_counter["n"] == 1:
            yield {"type": "meta", "routed_via": "mock-model"}
            yield {
                "type": "delta",
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_shot_1",
                        "type": "function",
                        "function": {
                            "name": "playwright__browser_take_screenshot",
                            "arguments": "{}",
                        },
                    }
                ],
                "chunk": {"choices": [{"finish_reason": "tool_calls"}]},
            }
        else:
            # Verify raw base64 was NOT fed back into the LLM tool message
            tool_msgs = [m for m in payload["messages"] if m.get("role") == "tool"]
            assert len(tool_msgs) == 1
            assert VALID_1X1_PNG_B64 not in tool_msgs[0]["content"]
            assert IMAGE_CAPTURED_PLACEHOLDER in tool_msgs[0]["content"]

            yield {"type": "meta", "routed_via": "mock-model"}
            yield {"type": "delta", "content": "Here is the screenshot I captured."}

    monkeypatch.setattr(
        freellmapi_client,
        "achat_stream_messages",
        _fake_achat_stream_messages,
    )
    from app.api import chat as chat_api

    async def _fake_title(_seed: str, model: str = "auto") -> str:
        return "Playwright Screenshot"

    monkeypatch.setattr(chat_api, "generate_title", _fake_title)

    client = TestClient(app)
    resp = client.post(
        "/api/chat/stream",
        json={
            "message": "Take a screenshot of the page",
            "notebook_id": nb["id"],
            "model": "auto",
            "assistant": "general",
        },
    )
    assert resp.status_code == 200
    events = _parse_sse_events(resp.text)

    conv_event = next(data for name, data in events if name == "conversation")
    conv_id = conv_event["conversation_id"]

    tool_result_event = next(data for name, data in events if name == "tool_result")
    assert tool_result_event["ok"] is True
    assert len(tool_result_event.get("images", [])) == 1
    streamed_img = tool_result_event["images"][0]
    assert streamed_img["mime_type"] == "image/png"
    assert streamed_img["url"] == f"/api/files/{streamed_img['file_id']}/content"

    done_event = next(data for name, data in events if name == "done")
    assert len(done_event.get("images", [])) == 1
    assert done_event["images"][0]["file_id"] == streamed_img["file_id"]

    # Reload conversation via REST API and confirm image is persisted on the assistant message
    conv_resp = client.get(f"/api/conversations/{conv_id}")
    assert conv_resp.status_code == 200
    messages = conv_resp.json()["messages"]
    assistant_msgs = [m for m in messages if m["role"] == "assistant" and not m.get("tool_calls_json")]
    assert len(assistant_msgs) == 1
    assert len(assistant_msgs[0]["images"]) == 1
    assert assistant_msgs[0]["images"][0]["file_id"] == streamed_img["file_id"]

    # Confirm image content endpoint serves the exact PNG bytes
    img_resp = client.get(streamed_img["url"])
    assert img_resp.status_code == 200
    assert img_resp.headers["content-type"].startswith("image/png")
    assert img_resp.content == base64.b64decode(VALID_1X1_PNG_B64)

    # Confirm permanent retention for Notebook chat & zero raw base64 in messages_fts
    conn = get_connection()
    try:
        mi_row = conn.execute(
            "SELECT retention_policy, notebook_id FROM message_images WHERE file_id = ?",
            (streamed_img["file_id"],),
        ).fetchone()
        assert mi_row is not None
        assert mi_row["retention_policy"] == "permanent"
        assert mi_row["notebook_id"] == nb["id"]

        fts_hit = conn.execute(
            "SELECT COUNT(*) AS cnt FROM messages WHERE content LIKE ?",
            ("%iVBORw0KGgo%",),
        ).fetchone()
        assert fts_hit["cnt"] == 0
    finally:
        conn.close()


def test_chat_stream_gracefully_skips_corrupt_or_disallowed_tool_images(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        mcp_manager,
        "get_openai_tools",
        lambda: [
            {
                "type": "function",
                "function": {
                    "name": "playwright__browser_take_screenshot",
                    "description": "Take a screenshot",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
    )
    monkeypatch.setattr(
        mcp_manager,
        "resolve_tool",
        lambda name: ("playwright", "browser_take_screenshot", {}),
    )

    async def _fake_bad_images(name: str, arguments=None):
        return (
            f"{IMAGE_CAPTURED_PLACEHOLDER}",
            True,
            [
                {"data": "!!!not-valid-base64!!!", "mime_type": "image/png"},
                {
                    "data": base64.b64encode(b"<svg><script>alert(1)</script></svg>").decode(),
                    "mime_type": "image/svg+xml",
                },
            ],
        )

    monkeypatch.setattr(mcp_manager, "call_tool_with_media", _fake_bad_images)

    round_counter = {"n": 0}

    async def _fake_achat_stream_messages(payload):
        round_counter["n"] += 1
        if round_counter["n"] == 1:
            yield {
                "type": "delta",
                "tool_calls": [
                    {
                        "index": 0,
                        "id": "call_bad_1",
                        "type": "function",
                        "function": {
                            "name": "playwright__browser_take_screenshot",
                            "arguments": "{}",
                        },
                    }
                ],
                "chunk": {"choices": [{"finish_reason": "tool_calls"}]},
            }
        else:
            yield {"type": "delta", "content": "Completed safely despite bad image."}

    monkeypatch.setattr(
        freellmapi_client,
        "achat_stream_messages",
        _fake_achat_stream_messages,
    )
    from app.api import chat as chat_api

    async def _fake_title(_seed: str, model: str = "auto") -> str:
        return "Bad Image Check"

    monkeypatch.setattr(chat_api, "generate_title", _fake_title)

    client = TestClient(app)
    resp = client.post(
        "/api/chat/stream",
        json={"message": "Try screenshot", "model": "auto", "assistant": "general"},
    )
    assert resp.status_code == 200
    events = _parse_sse_events(resp.text)

    tool_result_event = next(data for name, data in events if name == "tool_result")
    assert "images" not in tool_result_event
    done_event = next(data for name, data in events if name == "done")
    assert "images" not in done_event
    assert done_event["message_id"] is not None


def test_stdio_server_params_resolves_cwd_and_output_dir_and_creates_folder(
    tmp_path: Path,
):
    from app.services.mcp.manager import _build_stdio_server_params

    fake_backend_dir = tmp_path / "backend"
    fake_backend_dir.mkdir(parents=True, exist_ok=True)
    expected_captures = (tmp_path / "data" / "browser-captures").resolve()
    assert not expected_captures.exists()

    params = _build_stdio_server_params(
        {
            "command": "npx",
            "cwd": "../data/browser-captures",
            "args": [
                "-y",
                "@playwright/mcp@latest",
                "--isolated",
                "--output-dir=../data/browser-captures",
            ],
        },
        server_id="playwright",
        base_dir=fake_backend_dir,
    )

    assert expected_captures.is_dir()
    assert params.cwd is not None
    assert Path(params.cwd).resolve() == expected_captures
    assert f"--output-dir={expected_captures}" in params.args
    assert "--isolated" in params.args

    # Also verify split `--output-dir <path>` syntax
    split_target = (tmp_path / "data" / "split-captures").resolve()
    assert not split_target.exists()
    params_split = _build_stdio_server_params(
        {
            "command": "npx",
            "args": ["@playwright/mcp@latest", "--output-dir", "../data/split-captures"],
        },
        server_id="playwright",
        base_dir=fake_backend_dir,
    )
    assert split_target.is_dir()
    assert str(split_target) in params_split.args

    # Confirm mcp_servers.json remains strictly disk-locked against API writes
    client = TestClient(app)
    assert client.post("/api/tools/servers", json={"id": "evil", "command": "cmd"}).status_code in (404, 405)
    assert client.put("/api/tools/servers/playwright", json={"cwd": "/tmp"}).status_code in (404, 405)
