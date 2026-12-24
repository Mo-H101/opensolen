"""
Offline-safe tests for final pre-v1.6 reliability & efficiency pass:
- MCP schema compaction size reduction while preserving required fields & enums
- Smart intent-based per-turn MCP server scoping (Standard Chat vs. Agent Mode)
- Schema-guided argument coercion & screenshot filename path sanitization
- Live-catalog-aware model routing with safe empty-cache fallback
"""

from __future__ import annotations

import json

from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mcp.manager import (
    coerce_tool_arguments,
    compact_json_schema,
    compact_tool_description,
    select_relevant_server_ids,
)
from app.services.mode_router import resolve_model_for_mode


def test_schema_compaction_reduces_size_and_preserves_semantics():
    verbose_schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "title": "TakeScreenshotInput",
        "type": "object",
        "additionalProperties": False,
        "required": ["type"],
        "properties": {
            "type": {
                "title": "Image Type",
                "type": "string",
                "enum": ["png", "jpeg"],
                "description": (
                    "Image format for the captured screenshot. "
                    + "Verbose extra guidance repeated to bloat token usage. " * 6
                ),
                "examples": ["png", "jpeg"],
            },
            "fullPage": {
                "title": "Full Page",
                "type": "boolean",
                "description": (
                    "When true, takes a screenshot of the full scrollable page instead of the currently visible viewport. "
                    "Extra redundant details that should be trimmed."
                ),
            },
        },
    }

    compacted = compact_json_schema(verbose_schema, max_prop_desc=100)
    raw_len = len(json.dumps(verbose_schema))
    compact_len = len(json.dumps(compacted))

    assert compact_len < raw_len
    assert "$schema" not in compacted
    assert "additionalProperties" not in compacted
    assert "title" not in compacted
    assert compacted["required"] == ["type"]
    assert compacted["properties"]["type"]["enum"] == ["png", "jpeg"]
    assert "examples" not in compacted["properties"]["type"]
    assert len(compacted["properties"]["type"]["description"]) <= 100
    assert len(compacted["properties"]["fullPage"]["description"]) <= 100

    long_tool_desc = "Take a screenshot of the current page. " * 12
    short_desc = compact_tool_description(long_tool_desc, max_chars=160)
    assert len(short_desc) <= 160
    assert short_desc.endswith("…")


def test_smart_server_scoping_standard_chat_vs_intent_vs_agent_mode():
    # Plain 1-sentence general chat -> only core servers (web_search, memory)
    general_servers = select_relevant_server_ids(
        [{"role": "user", "content": "What is the capital of France?"}],
        agent_mode=False,
    )
    assert general_servers == {"web_search", "memory"}

    # Browser / URL / screenshot intent -> attaches playwright
    browser_servers = select_relevant_server_ids(
        [{"role": "user", "content": "Open https://example.com and take a screenshot"}],
        agent_mode=False,
    )
    assert browser_servers is not None
    assert "playwright" in browser_servers
    assert "web_search" in browser_servers
    assert "memory" in browser_servers
    assert "email" not in browser_servers

    # Filesystem intent -> attaches filesystem
    file_servers = select_relevant_server_ids(
        [{"role": "user", "content": "Read the report.csv file in my workspace folder"}],
        agent_mode=False,
    )
    assert file_servers is not None
    assert "filesystem" in file_servers
    assert "playwright" not in file_servers

    # Prior tool call in conversation history keeps that server attached on follow-ups
    followup_servers = select_relevant_server_ids(
        [
            {"role": "user", "content": "Check my open PRs"},
            {"role": "tool", "name": "github__list_pull_requests", "content": "[]"},
            {"role": "user", "content": "Thanks, check the next one too"},
        ],
        agent_mode=False,
    )
    assert followup_servers is not None
    assert "github" in followup_servers

    # Agent Mode ON -> None (attach all enabled servers)
    assert (
        select_relevant_server_ids(
            [{"role": "user", "content": "Hello"}],
            agent_mode=True,
        )
        is None
    )


def test_coerce_tool_arguments_drops_unknown_coerces_types_and_sanitizes_filename():
    screenshot_schema = {
        "type": "object",
        "properties": {
            "fullPage": {"type": "boolean"},
            "quality": {"type": "integer"},
            "filename": {"type": "string"},
        },
        "additionalProperties": False,
    }

    coerced, dropped = coerce_tool_arguments(
        "browser_take_screenshot",
        {
            "target": "https://amazon.com",
            "url": "https://amazon.com",
            "fullPage": "true",
            "quality": "85",
            "filename": "../../evil/../../shot.png",
        },
        screenshot_schema,
    )

    assert set(dropped) == {"target", "url"}
    assert "target" not in coerced
    assert "url" not in coerced
    assert coerced["fullPage"] is True
    assert coerced["quality"] == 85
    assert coerced["filename"] == "shot.png"

    # Dot-dot filename is stripped so Playwright auto-names safely
    coerced_bad, _ = coerce_tool_arguments(
        "browser_take_screenshot",
        {"filename": "..", "fullPage": "false"},
        screenshot_schema,
    )
    assert "filename" not in coerced_bad
    assert coerced_bad["fullPage"] is False


def test_live_catalog_routing_filters_stale_models_and_preserves_empty_cache(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(
        settings,
        "model_route_general",
        "groq/llama-3.1-8b-instant,gemini/gemini-2.0-flash,auto",
    )
    monkeypatch.setattr(
        settings,
        "model_route_coding",
        "deepseek/deepseek-chat,groq/llama-3.3-70b-versatile,gemini/gemini-2.5-flash,auto",
    )
    # Empty cache (offline tests) preserves configured candidates untouched
    freellmapi_client.reset_model_catalog_cache()
    offline_decision = resolve_model_for_mode("general")
    assert "groq/llama-3.1-8b-instant" in offline_decision["candidates"]
    assert offline_decision["candidates"][-1] == "auto"

    # Populated live catalog skips stale/removed models and keeps valid ones + auto
    freellmapi_client.set_cached_model_ids(
        ["deepseek/deepseek-chat", "gemini/gemini-2.5-flash", "auto"]
    )
    general_live = resolve_model_for_mode("general")
    assert "groq/llama-3.1-8b-instant" not in general_live["candidates"]
    assert "gemini/gemini-2.0-flash" not in general_live["candidates"]
    assert general_live["model"] == "auto"
    assert general_live["candidates"] == ["auto"]

    coding_live = resolve_model_for_mode("coding")
    assert coding_live["model"] == "deepseek/deepseek-chat"
    assert "groq/llama-3.3-70b-versatile" not in coding_live["candidates"]
    assert "gemini/gemini-2.5-flash" in coding_live["candidates"]
    assert coding_live["candidates"][-1] == "auto"
