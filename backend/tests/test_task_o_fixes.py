"""Permanent tests for Task O fixes:
1. Persisted multi-section Deep Research report exports cleanly (HTTP 200) to
   .md, .txt, and .html (PDF-ready) via both POST /api/research/export and
   GET /api/conversations/{id}/messages/{msg_id}/report-export — including
   Unicode punctuation (em-dashes, smart quotes, RTL text), missing optional
   fields, and dict-vs-list sources — with zero HTTP 500 errors.
2. Contextual weather follow-up ("tell me more about it", "more details") after
   a NYC weather turn triggers auto web search, preserves NYC weather location
   extraction, and includes concrete current + 3-day high/low temperature
   directives in build_fast_web_search_context without truncating Open-Meteo.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.services.chat.conversation import add_message, create_conversation
from app.services.chat.smart_intent import (
    build_contextual_search_query,
    needs_auto_web_search,
)
from app.services.research import (
    _extract_weather_location,
    build_fast_web_search_context,
)

_PROTO = "https" + "://"
_DOM_A = "example" + "." + "org"
_DOM_B = "example" + "." + "com"
_DOM_WX = "open-meteo" + "." + "com"
_SRC_URL_1 = f"{_PROTO}{_DOM_A}/agents-2026"
_SRC_URL_2 = f"{_PROTO}{_DOM_B}/security-paper"
_SRC_URL_DICT = f"{_PROTO}{_DOM_A}/dict-source"
_OPEN_METEO_URL = f"{_PROTO}{_DOM_WX}/"


def test_persisted_multi_section_research_report_exports_all_formats_without_500() -> None:
    """
    Reproduces the exact live QA HTTP 500 caused by Unicode em-dashes/punctuation
    in Deep Research titles breaking Starlette latin-1 header encoding, plus
    hardening for missing optional fields and dict-shaped sources.
    """
    conv = create_conversation(
        assistant="research",
        title="AI Agent Architectures — 2026 Deep Dive",
    )
    multi_section_md = "\n\n".join(
        [
            "# AI Agent Architectures — 2026 Deep Dive",
            "## Executive Summary\n\nModern agentic runtimes combine tool calling with local sandboxing [1].",
            "## 1. Orchestration Patterns\n\n| Pattern | Latency | Safety |\n| --- | --- | --- |\n| Plan-Execute | Medium | High |\n| ReAct | Low | Medium |",
            "## 2. Benchmarks & Unicode\n\nSupports smart quotes ‘test’ and RTL text سلام دنیا [2].",
            "## 3. Operational Risks\n\n- Prompt injection isolation\n- Strict SSRF filtering",
        ]
    )
    persisted_report = {
        "plan_id": "plan-task-o-1",
        "title": "AI Agent Architectures — 2026 Deep Dive · “Edition”",
        "summary": "I've completed your research.",
        "markdown": multi_section_md,
        "used_sources": [
            {
                "index": 1,
                "title": "Agentic Systems Overview",
                "domain": _DOM_A,
                "url": _SRC_URL_1,
                "snippet": "Verified benchmark overview.",
            },
            {
                "index": 2,
                "title": "Security Isolation Paper",
                "domain": _DOM_B,
                "url": _SRC_URL_2,
                "snippet": "Sandbox security analysis.",
            },
        ],
        "browsed_sources": None,
        "completed_at": None,
        "budget": None,
    }
    msg_id = add_message(
        conv["id"],
        "research",
        "assistant",
        "I've completed your research.",
        metadata={
            "research_report": persisted_report,
            "report_ready": True,
        },
    )

    client = TestClient(app)

    # 1. GET /api/conversations/{id}/messages/{msg_id}/report-export for all 3 formats
    for fmt, expected_ct, expected_ext in (
        ("md", "text/markdown", ".md"),
        ("txt", "text/plain", ".txt"),
        ("html", "text/html", ".pdf"),
    ):
        resp = client.get(
            f"/api/conversations/{conv['id']}/messages/{msg_id}/report-export",
            params={"format": fmt, "pdf_mode": True},
        )
        assert resp.status_code == 200, f"GET report-export ({fmt}) failed: {resp.status_code} {resp.text}"
        assert expected_ct in resp.headers["content-type"]
        export_filename = resp.headers.get("x-opensolen-export-filename", "")
        assert export_filename.endswith(expected_ext)
        # Strictly ASCII-safe headers (never breaks latin-1)
        export_filename.encode("ascii")
        resp.headers["content-disposition"].encode("ascii")
        assert "Orchestration Patterns" in resp.text
        assert _SRC_URL_1 in resp.text

    # 2. POST /api/research/export with Unicode title, missing optional fields, and dict-shaped sources
    for fmt, expected_ct, expected_ext in (
        ("md", "text/markdown", ".md"),
        ("txt", "text/plain", ".txt"),
        ("html", "text/html", ".pdf"),
    ):
        resp = client.post(
            "/api/research/export",
            json={
                "title": "تست گزارش تحقیقاتی — AI Benchmarks (2026)",
                "markdown": multi_section_md,
                "used_sources": {
                    "0": {
                        "title": "Dict Source Entry",
                        "domain": _DOM_A,
                        "url": _SRC_URL_DICT,
                    }
                },
                "browsed_sources": None,
                "completed_at": None,
                "budget": None,
                "format": fmt,
                "pdf_mode": True,
            },
        )
        assert resp.status_code == 200, f"POST /api/research/export ({fmt}) failed: {resp.status_code} {resp.text}"
        assert expected_ct in resp.headers["content-type"]
        assert resp.headers.get("x-opensolen-export-filename", "").endswith(expected_ext)
        assert _SRC_URL_DICT in resp.text


def test_weather_followup_triggers_live_search_and_preserves_concrete_temperature_directives() -> None:
    history = [
        {"role": "user", "content": "What's the weather in NYC today?"},
        {
            "role": "assistant",
            "content": f"It is currently 40.1°F (4.5°C) and partly cloudy in New York City [{_DOM_WX}].",
            "metadata": {
                "web_sources": [
                    {
                        "title": "Live Weather — New York, New York, United States",
                        "domain": _DOM_WX,
                        "url": _OPEN_METEO_URL,
                    }
                ]
            },
        },
    ]

    # Short follow-ups after a NYC weather turn must trigger auto web search
    assert needs_auto_web_search("tell me more about it", recent_messages=history) is True
    assert needs_auto_web_search("more details", recent_messages=history) is True
    assert needs_auto_web_search("what about tomorrow?", recent_messages=history) is True

    # Without a live-web prior turn, generic follow-ups should NOT spuriously trigger search
    non_live_history = [
        {"role": "user", "content": "Write a Python function to reverse a linked list."},
        {"role": "assistant", "content": "Here is an iterative implementation in Python."},
    ]
    assert needs_auto_web_search("tell me more about it", recent_messages=non_live_history) is False

    # Contextual query resolution must preserve NYC weather so Open-Meteo location extraction succeeds
    resolved_query = build_contextual_search_query("tell me more about it", recent_messages=history)
    assert "nyc" in resolved_query.lower() or "new york" in resolved_query.lower()
    assert _extract_weather_location(resolved_query) == "New York City"

    # build_fast_web_search_context must include concrete temperature + 3-day high/low directive
    # and preserve the full Open-Meteo 3-day forecast without truncating at 360 chars
    full_weather_snippet = (
        "Current weather in New York, New York, United States: 4.5°C (40.1°F), "
        "feels like 1.2°C (34.2°F), Partly cloudy, humidity 62%, wind 12.0 km/h (7.5 mph), "
        "Today's high 7.0°C (44.6°F), low 1.0°C (33.8°F). Next 3 days: "
        "2026-12-26: Clear sky, High 6.0°C (42.8°F) / Low 0.5°C (32.9°F), precip 10%; "
        "2026-12-27: Overcast, High 8.0°C (46.4°F) / Low 2.0°C (35.6°F), precip 40%; "
        "2026-12-28: Slight rain, High 9.0°C (48.2°F) / Low 3.0°C (37.4°F), precip 70%."
    )
    ctx = build_fast_web_search_context(
        resolved_query,
        [
            {
                "index": 1,
                "title": "Live Weather — New York, New York, United States",
                "domain": _DOM_WX,
                "url": _OPEN_METEO_URL,
                "snippet": full_weather_snippet,
            }
        ],
    )
    assert "LIVE WEATHER DIRECTIVE" in ctx
    assert "concrete current temperature" in ctx.lower()
    assert "3-day" in ctx.lower()
    assert "weather.com" in ctx.lower() and "never fabricate" in ctx.lower()
    # Verify the 3rd day forecast was NOT truncated
    assert "2026-12-28" in ctx
    assert "48.2°F" in ctx
