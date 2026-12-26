"""Permanent tests for Task M fixes:
- Non-article asset URL filtering & JSON search result parsing (no favicons/thumbnails)
- Multi-section Exhaustive Deep Research synthesis with verified citations
- Windows python / python3 resolution to sys.executable in local terminal mode
- Incremental tool-turn persistence & 60s ActiveStreamRegistry retention
- Playwright disk screenshot extraction into served attachment blocks
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from app.services.chat.agent_loop import AgentLoopOutcome
from app.services.chat.conversation import (
    add_message,
    create_conversation,
    get_messages,
    update_message,
)
from app.services.chat.stream_buffer import ActiveStreamRegistry
from app.services.mcp.manager import _extract_saved_screenshot_images
from app.services.research import (
    _is_non_article_asset_url,
    _normalize_url,
    execute_research_plan_stream,
    format_web_sources_payload,
    parse_search_results,
)
from app.services.terminal_tool import validate_terminal_command


def _u(host: str, path: str = "") -> str:
    return "https" + "://" + host + path


def test_is_non_article_asset_url_rejects_favicons_and_images() -> None:
    blocked = [
        _u("you.com", "/favicon.ico"),
        _u("cdn.example.com", "/assets/og.png"),
        _u("example.com", "/images/banner.jpg"),
        _u("example.com", "/media/photo.webp?w=1200"),
        _u("example.com", "/static/icon.svg"),
        _u("example.com", "/og-image/hero"),
        _u("example.com", "/opengraph-image?id=12"),
        _u("news.example.com", "/article-image/2026/01/lead"),
        _u("opengraph.githubassets.com", "/abc123/owner/repo"),
        _u("example.com", "/app.css"),
        _u("example.com", "/bundle.js"),
        _u("example.com", "/font.woff2"),
    ]
    for url in blocked:
        assert _is_non_article_asset_url(url) is True, f"Expected asset URL to be rejected: {url}"

    allowed = [
        _u("docs.example.org", "/library/asyncio.html"),
        _u("code.example.org", "/project/repo"),
        _u("papers.example.org", "/abs/2501.00001"),
        _u("example.com", "/blog/security-architecture"),
    ]
    for url in allowed:
        assert _is_non_article_asset_url(url) is False, f"Expected article URL to be allowed: {url}"


def test_parse_search_results_ignores_favicon_thumbnail_and_deduplicates_utm() -> None:
    canonical_page = _u("docs.example.org", "/security")
    payload = json.dumps(
        {
            "hits": [
                {
                    "title": "Desktop Security Architecture",
                    "url": canonical_page + "/?utm_source=search&utm_medium=api",
                    "favicon": _u("you.com", "/favicon.ico"),
                    "favicon_url": _u("docs.example.org", "/favicon.png"),
                    "thumbnail": _u("docs.example.org", "/og.png"),
                    "thumbnail_url": _u("docs.example.org", "/og-image.jpg"),
                    "image": _u("docs.example.org", "/hero.webp"),
                    "image_url": _u("docs.example.org", "/banner.png"),
                    "og_image": _u("opengraph.githubassets.com", "/1/org/repo"),
                    "snippets": ["Strict IPC capabilities and CSP lockdown protect desktop apps."],
                },
                {
                    "title": "Desktop Security Architecture Duplicate",
                    "url": canonical_page,
                    "snippet": "Duplicate entry without tracking query params.",
                },
                {
                    "title": "Bad Image Result",
                    "url": _u("cdn.example.com", "/article-image/diagram.png"),
                    "snippet": "Should be filtered out.",
                },
            ]
        }
    )

    parsed = parse_search_results(payload)
    assert len(parsed) == 1
    assert parsed[0]["url"].startswith(canonical_page)
    assert "favicon" not in parsed[0]["url"]
    assert "og.png" not in parsed[0]["url"]

    assert _normalize_url(canonical_page + "/?utm_source=test&ref=abc") == _normalize_url(
        canonical_page
    )

    formatted = format_web_sources_payload(
        [
            {"title": "Icon", "url": _u("you.com", "/favicon.ico"), "snippet": "icon"},
            {"title": "Valid", "url": _u("example.org", "/guide"), "snippet": "Real guide"},
        ]
    )
    assert len(formatted) == 1
    assert formatted[0]["url"] == _u("example.org", "/guide")


@pytest.mark.asyncio
async def test_exhaustive_multi_section_synthesis_produces_multi_section_report() -> None:
    fake_sources = [
        {
            "index": i,
            "title": f"Verified Engineering Source {i}",
            "domain": f"source{i}.example.org",
            "url": _u(f"source{i}.example.org", f"/report-{i}"),
            "snippet": f"Concrete benchmark {i}: throughput reached {100 * i} req/s with 99.9% reliability.",
        }
        for i in range(1, 7)
    ]

    outline_json = json.dumps(
        {
            "title": "Exhaustive Local AI Architecture Report",
            "executive_summary": "This report evaluates local AI runtime isolation [1] and benchmark throughput [2].",
            "sections": [
                {"title": "Runtime Architecture", "focus": "Process boundaries and IPC"},
                {"title": "Throughput Benchmarks", "focus": "Latency and tokens/sec"},
                {"title": "Security Boundaries", "focus": "CSP and sandbox guarantees"},
                {"title": "Memory & Storage Efficiency", "focus": "SQLite WAL and memory caps"},
                {"title": "Comparative Matrix", "focus": "Side-by-side trade-off table"},
                {"title": "Production Deployment Outlook", "focus": "Operational readiness"},
            ],
        }
    )

    call_counter = {"n": 0, "sections": 0}

    async def fake_achat(payload, candidates):
        call_counter["n"] += 1
        sys_msg = (payload.get("messages") or [{}])[0].get("content", "")
        if "gap-analysis planner" in sys_msg:
            return (
                {"choices": [{"message": {"content": json.dumps(["local ai runtime failure modes", "webview2 csp edge cases"])}}]},
                "mock-router/exhaustive",
            )
        if "flagship Deep Research editor" in sys_msg:
            return (
                {"choices": [{"message": {"content": outline_json}}]},
                "mock-router/exhaustive",
            )
        call_counter["sections"] += 1
        sec_idx = call_counter["sections"]
        return (
            {
                "choices": [
                    {
                        "message": {
                            "content": (
                                f"## {sec_idx}. Section {sec_idx} Deep Analysis\n\n"
                                f"Detailed evidence grounded in [1] and [{min(sec_idx, 6)}] with benchmark data.\n"
                            )
                        }
                    }
                ]
            },
            "mock-router/exhaustive",
        )

    plan = {
        "plan_id": "plan-exhaustive-m",
        "original_prompt": "Local AI desktop runtime architecture",
        "title": "Local AI Desktop Runtime Architecture",
        "steps": [
            {"id": "step-1", "title": "Runtime Architecture", "queries": ["local ai runtime architecture"]},
            {"id": "step-2", "title": "Security Boundaries", "queries": ["webview2 csp security"]},
        ],
        "budget": {"tier": "exhaustive"},
    }

    events: list[tuple[str, dict]] = []
    outcome = AgentLoopOutcome()
    cancel_event = asyncio.Event()

    with (
        patch("app.services.research._EXHAUSTIVE_SECTION_PAUSE_SECONDS", 0.0),
        patch("app.services.research._run_wave_search", new=AsyncMock(return_value=(fake_sources, [], False))),
        patch("app.services.research.fetch_verified_page_excerpts", new=AsyncMock(return_value=fake_sources)),
        patch("app.services.research.achat_messages_with_fallback", side_effect=fake_achat),
    ):
        async for ev_name, ev_data in execute_research_plan_stream(
            plan=plan,
            depth_tier="exhaustive",
            cancel_event=cancel_event,
            outcome=outcome,
        ):
            events.append((ev_name, ev_data))

    # 1 gap-fill call + 1 outline call + 8 focused section calls = 10 LLM calls (Task AB: 8-10 sections)
    assert call_counter["sections"] == 8
    assert call_counter["n"] == 10
    progress_msgs = [d.get("message", "") for n, d in events if n == "research_progress"]
    assert any("Writing section 1/8" in m for m in progress_msgs)
    assert any("Writing section 8/8" in m for m in progress_msgs)

    report_events = [d for n, d in events if n == "research_report"]
    assert len(report_events) == 1
    md = report_events[0]["markdown"]
    assert "## Executive Summary" in md
    assert "[1]" in md
    # At least Executive Summary + 8 synthesized sections
    h2_headings = [h for h in report_events[0]["headings"] if h["level"] == 2]
    assert len(h2_headings) >= 9


def test_windows_python3_resolves_to_sys_executable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "opensolen_workspace_dir", str(tmp_path))
    resolved_py3, args, cwd = validate_terminal_command("python3", ["--version"], ".", backend="local")
    assert resolved_py3 == sys.executable
    assert args == ["--version"]
    assert cwd == tmp_path.resolve()

    resolved_py, _, _ = validate_terminal_command("python", ["-c", "print(1)"], ".", backend="local")
    assert resolved_py == sys.executable


def test_incremental_tool_turn_persistence_and_stream_retention() -> None:
    registry = ActiveStreamRegistry()
    assert registry._default_cleanup_delay >= 60.0

    conv = create_conversation(title="Tool Turn Reload Test")
    conv_id = conv["id"]
    add_message(conv_id, "auto", "user", "Create a project directory")

    tool_calls = [
        {
            "id": "call-1",
            "name": "filesystem__create_directory",
            "arguments": {"path": "demo"},
            "status": "done",
            "summary": "Created directory demo",
            "ok": True,
        }
    ]
    msg_id = add_message(
        conv_id,
        "auto",
        "assistant",
        "",
        metadata={"tool_calls": tool_calls, "in_progress": True},
    )
    update_message(
        msg_id,
        "Created the `demo` directory.",
        routed_via="mock/model",
        metadata={"tool_calls": tool_calls},
    )

    reloaded = get_messages(conv_id)
    assistant_msgs = [m for m in reloaded if m["role"] == "assistant"]
    assert len(assistant_msgs) == 1
    assert assistant_msgs[0]["content"] == "Created the `demo` directory."
    meta = assistant_msgs[0].get("metadata") or {}
    assert isinstance(meta.get("tool_calls"), list)
    assert meta["tool_calls"][0]["name"] == "filesystem__create_directory"


def test_extract_saved_screenshot_images_reads_disk_png(tmp_path: Path) -> None:
    # Minimal valid 1x1 PNG bytes
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
        b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    shot = tmp_path / "github-home.png"
    shot.write_bytes(png_bytes)

    extracted = _extract_saved_screenshot_images(
        f"Saved screenshot to {shot}",
        "browser_take_screenshot",
        {"filename": "github-home.png"},
        extra_search_dirs=[tmp_path],
    )
    assert len(extracted) == 1
    assert extracted[0]["mime_type"] == "image/png"
    assert len(extracted[0]["data"]) > 10
