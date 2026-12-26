import asyncio
import json
import re

import pytest

from app.services import research as research_mod
from app.services.chat.agent_loop import AgentLoopOutcome
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mcp.manager import mcp_manager
from app.services.research import (
    _build_compact_prior_context,
    _html_to_clean_text,
    _parse_outline_sections,
    _summarize_section_compact,
    estimate_research_budget,
    execute_research_plan_stream,
    extract_markdown_headings,
    render_research_report_print_html,
    validate_report_citations,
)


def _u(scheme: str, rest: str) -> str:
    return f"{scheme}://{rest}"


def test_exhaustive_profile_upgraded_while_focused_and_comprehensive_unchanged():
    focused = estimate_research_budget(
        {"vault": {"GROQ_API_KEY": "gsk_1"}, "config": {}},
        depth_override="focused",
    )
    comprehensive = estimate_research_budget(
        {"vault": {"GROQ_API_KEY": "gsk_1"}, "config": {}},
        depth_override="comprehensive",
    )
    exhaustive = estimate_research_budget(
        {"vault": {"GROQ_API_KEY": "gsk_1"}, "config": {}},
        depth_override="exhaustive",
    )

    # Focused unchanged & fast
    assert focused["max_waves"] == 1
    assert focused["queries_per_wave"] == 5
    assert focused["target_sources"] == 20
    assert focused["max_synthesis_sources"] == 10
    assert focused["max_output_sections"] == 5
    assert focused["max_excerpt_pages"] == 6
    assert focused["max_excerpt_chars"] == 6000
    assert focused["gap_filling_wave"] is False

    # Comprehensive unchanged & lean
    assert comprehensive["max_waves"] == 2
    assert comprehensive["queries_per_wave"] == 6
    assert comprehensive["target_sources"] == 60
    assert comprehensive["max_synthesis_sources"] == 24
    assert comprehensive["min_output_sections"] == 5
    assert comprehensive["max_output_sections"] == 7
    assert comprehensive["max_excerpt_pages"] == 10
    assert comprehensive["max_excerpt_chars"] == 6000
    assert comprehensive["gap_filling_wave"] is False

    # Exhaustive upgraded per Task AB
    assert exhaustive["max_waves"] >= 4
    assert exhaustive["gap_filling_wave"] is True
    assert 24 <= exhaustive["max_excerpt_pages"] <= 30
    assert exhaustive["max_excerpt_chars"] >= 14_000
    assert 8 <= exhaustive["min_output_sections"] <= 10
    assert 8 <= exhaustive["max_output_sections"] <= 10
    assert exhaustive["section_word_target_min"] >= 1100
    assert exhaustive["section_word_target_max"] >= 1800
    assert exhaustive["section_max_tokens"] >= 4096
    assert "4 research waves" in exhaustive["description"]


def test_html_to_clean_text_retains_14kb_main_content_and_strips_boilerplate():
    body_para = "Distributed consensus protocols rely on quorum intersection and monotonic term numbers. " * 220
    raw_html = (
        "<html><head><title>Spec</title><script>var evil = 1;</script></head>"
        "<body>"
        "<nav>Home Pricing Docs Login Sign Up</nav>"
        "<aside>Related sidebar links and ads</aside>"
        f"<main><article><h1>Raft Consensus Deep Dive</h1><p>{body_para}</p>"
        "<p>We use cookies to personalize ads and analyze traffic. Accept all cookies.</p>"
        "</article></main>"
        "<footer>Copyright 2026 Example Corp Privacy Terms</footer>"
        "</body></html>"
    )
    cleaned = _html_to_clean_text(raw_html, max_chars=14_000)
    assert len(cleaned) <= 14_000
    assert len(cleaned) > 12_000
    assert "Raft Consensus Deep Dive" in cleaned
    assert "Distributed consensus protocols" in cleaned
    assert "var evil" not in cleaned
    assert "Home Pricing Docs" not in cleaned
    assert "Related sidebar links" not in cleaned
    assert "Copyright 2026 Example Corp" not in cleaned
    assert "We use cookies" not in cleaned


def test_outline_parser_enforces_8_to_10_sections_for_exhaustive():
    title, exec_summary, sections = _parse_outline_sections(
        json.dumps(
            {
                "title": "Zero-Trust Service Mesh Analysis",
                "executive_summary": "Verified verdict [1].",
                "sections": [
                    {"title": "Architecture Overview", "focus": "Control & data planes"},
                    {"title": "mTLS Handshake Overhead", "focus": "Latency benchmarks"},
                ],
            }
        ),
        topic="Zero-Trust Service Mesh",
        plan_title="Zero-Trust Service Mesh",
        effective_steps=[{"id": "step-1", "title": "Sidecar vs Ambient Mode", "queries": ["ambient mesh"]}],
        min_sections=8,
        max_sections=10,
    )
    assert title == "Zero-Trust Service Mesh Analysis"
    assert "Verified verdict" in exec_summary
    assert 8 <= len(sections) <= 10
    titles = [s["title"].lower() for s in sections]
    assert len(titles) == len(set(titles))


def test_compact_prior_section_context_prevents_bloat():
    outline = [f"Section {i} Analytical Topic" for i in range(1, 10)]
    huge_body = "## 1. Architecture\n\n### Control Plane\n### Data Plane\n\n" + ("Detailed prose sentence. " * 200)
    summaries = [_summarize_section_compact(f"Section {i}", huge_body) for i in range(1, 9)]
    compact_ctx = _build_compact_prior_context(outline, summaries, max_total_chars=1200)
    assert "Full report outline" in compact_ctx
    assert "Already-written sections" in compact_ctx
    assert len(compact_ctx) < 1600


def test_citation_referential_integrity_and_zero_remote_image_leaks():
    sources = [
        {"index": 1, "title": "Official Spec", "domain": "spec.example.org", "url": _u("https", "spec.example.org/v2")},
        {"index": 2, "title": "Benchmark Report", "domain": "bench.example.org", "url": _u("https", "bench.example.org/2026")},
    ]
    tracker_url = _u("https", "tracker.example.org/favicon.ico")
    pixel_url = _u("https", "tracker.example.org/pixel.png")
    raw_md = (
        "# Report\n\n"
        "## 1. Findings\n"
        "Verified claim [1] and comparative metric [2, 99] with hallucinated ref [42] and zero [0].\n"
        f"![tracker]({tracker_url})\n"
        f'<img src="{pixel_url}" alt="leak" />\n\n'
        "```python\n"
        "values = items[99]  # code index must be preserved\n"
        "```\n"
        "Inline code `buf[42]` must also stay intact.\n"
    )
    validated, stats = validate_report_citations(raw_md, sources)
    assert "[1]" in validated
    assert "[2]" in validated
    assert "[99]" not in validated.split("```python")[0]
    assert "[42]" not in validated.split("```python")[0]
    assert "[0]" not in validated
    assert "tracker.example.org" not in validated
    assert "<img" not in validated.lower()
    assert "items[99]" in validated
    assert "`buf[42]`" in validated
    assert stats["valid_citations_count"] == 2
    assert stats["stripped_invalid_citations"] == 3


def test_unique_toc_heading_slugs_for_english_and_persian():
    md = (
        "# گزارش جامع\n\n"
        "## Executive Summary\n"
        "## خلاصه اجرایی\n"
        "### معماری سیستم\n"
        "## تحلیل کارایی و بنچمارک\n"
        "## خلاصه اجرایی\n"
        "## Failure Modes & Edge Cases\n"
    )
    headings = extract_markdown_headings(md)
    ids = [h["id"] for h in headings]
    assert len(ids) == 6
    assert len(set(ids)) == 6
    assert ids[0] == "executive-summary"
    assert ids[1] == "خلاصه-اجرایی"
    assert ids[2] == "معماری-سیستم"
    assert ids[3] == "تحلیل-کارایی-و-بنچمارک"
    assert ids[4] == "خلاصه-اجرایی-2"
    assert ids[5] == "failure-modes-edge-cases"


def test_print_html_has_page_break_rules_for_tables_callouts_and_headings():
    report = {
        "title": "Exhaustive Architecture Brief",
        "markdown": (
            "# Exhaustive Architecture Brief\n\n"
            "## 1. Benchmarks\n\n"
            "> Key architectural verdict: prefer bounded queues under burst load [1].\n\n"
            "| Engine | P99 Latency | Throughput |\n"
            "| --- | --- | --- |\n"
            "| Alpha | 12 ms | 4,200 req/s |\n"
        ),
        "used_sources": [
            {"index": 1, "title": "Alpha Docs", "domain": "alpha.example.org", "url": _u("https", "alpha.example.org/docs")}
        ],
        "browsed_sources": [],
        "budget": {"label": "Exhaustive"},
    }
    html_out = render_research_report_print_html(report, pdf_mode=True)
    assert re.search(r"<script\b", html_out, re.IGNORECASE) is None
    assert "break-after: avoid" in html_out
    assert "break-inside: avoid" in html_out
    assert '<blockquote class="callout"' in html_out
    assert "<table>" in html_out


def test_exhaustive_end_to_end_4_wave_gap_fill_14kb_excerpts_and_8_to_10_sections(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(research_mod, "_EXHAUSTIVE_SECTION_PAUSE_SECONDS", 0.0)

    captured_excerpt_calls: list[dict] = []

    async def fake_fetch_excerpts(
        sources,
        *,
        max_pages=12,
        timeout_seconds=5.0,
        max_chars_per_page=6000,
        max_concurrency=4,
        http_client=None,
    ):
        captured_excerpt_calls.append({"max_pages": max_pages, "max_chars_per_page": max_chars_per_page})
        out = []
        for s in sources:
            item = dict(s)
            item["page_excerpt"] = f"Verified 14KB technical excerpt for {s['title']} with concrete benchmark numbers."
            out.append(item)
        return out

    monkeypatch.setattr(research_mod, "fetch_verified_page_excerpts", fake_fetch_excerpts)

    search_call_count = {"n": 0}

    async def fake_call_tool(tool_name: str, args: dict):
        search_call_count["n"] += 1
        base = search_call_count["n"] * 10
        hits = [
            {
                "title": f"Verified Source {base + i}",
                "url": _u("https", f"docs-{i % 4}.example.org/page-{base + i}"),
                "snippet": f"Technical evidence #{base + i} for {args.get('query', '')}.",
            }
            for i in range(4)
        ]
        return json.dumps(hits), True

    monkeypatch.setattr(mcp_manager, "call_tool", fake_call_tool)

    captured_section_payloads: list[dict] = []
    gap_fill_called = {"flag": False}

    async def fake_achat(payload: dict):
        sys_msg = (payload.get("messages") or [{}])[0].get("content", "")
        if "gap-analysis planner" in sys_msg:
            gap_fill_called["flag"] = True
            return (
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    ["missing edge case latency benchmark", "counter-evidence failure analysis"]
                                )
                            }
                        }
                    ]
                },
                "groq/llama-3.3-70b",
            )
        if "flagship Deep Research editor" in sys_msg:
            sections = [
                {"title": f"Analytical Dimension {i}", "focus": f"Deep dive on dimension {i}"}
                for i in range(1, 10)
            ]
            return (
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "title": "Exhaustive Distributed Systems Benchmark",
                                        "executive_summary": "Grounded executive summary [1][2].",
                                        "sections": sections,
                                    }
                                )
                            }
                        }
                    ]
                },
                "groq/llama-3.3-70b",
            )
        captured_section_payloads.append(payload)
        user_msg = (payload.get("messages") or [{}, {}])[1].get("content", "")
        m = re.search(r"Current Section \((\d+)/(\d+)\): ([^\n]+)", user_msg)
        idx = int(m.group(1)) if m else len(captured_section_payloads)
        sec_title = m.group(3).strip() if m else f"Section {idx}"
        content = (
            f"## {idx}. {sec_title}\n\n"
            f"### Key Findings\nConcrete verified metric for section {idx} [1] with bogus ref [999].\n\n"
            "| Metric | Baseline | Optimized |\n"
            "| --- | --- | --- |\n"
            f"| Latency (S{idx}) | 45 ms | 11 ms [2] |\n"
        )
        return {"choices": [{"message": {"content": content}}]}, "groq/llama-3.3-70b"

    monkeypatch.setattr(freellmapi_client, "achat_messages", fake_achat)

    plan = {
        "plan_id": "plan-ab-test",
        "original_prompt": "Distributed Consensus Engine Comparison",
        "title": "Distributed Consensus Engine Comparison",
        "steps": [
            {"id": "step-1", "title": "Core Architecture", "queries": ["raft vs paxos architecture"]},
            {"id": "step-2", "title": "Benchmarks", "queries": ["etcd vs consul latency benchmark"]},
        ],
        "budget": estimate_research_budget(
            {"vault": {"GROQ_API_KEY": "gsk_1"}, "config": {}},
            depth_override="exhaustive",
        ),
    }

    async def _collect():
        events = []
        outcome = AgentLoopOutcome()
        cancel_event = asyncio.Event()
        async for ev_name, ev_data in execute_research_plan_stream(
            plan=plan,
            depth_tier="exhaustive",
            cancel_event=cancel_event,
            outcome=outcome,
        ):
            events.append((ev_name, ev_data))
        return events, outcome

    events, _outcome = asyncio.run(_collect())

    # 1. Verify 4 waves executed including targeted Wave-4 gap filling
    search_waves = {
        ev_data.get("wave")
        for ev_name, ev_data in events
        if ev_name == "research_progress" and ev_data.get("stage") == "searching"
    }
    assert search_waves == {1, 2, 3, 4}
    assert gap_fill_called["flag"] is True

    # 2. Verify 14,000-char excerpt budget and 28-page pool requested
    assert len(captured_excerpt_calls) == 1
    assert captured_excerpt_calls[0]["max_chars_per_page"] == 14_000
    assert captured_excerpt_calls[0]["max_pages"] == 28

    # 3. Verify 9 sections synthesized (within 8..10) with max_tokens >= 4096 and compact prior context
    assert 8 <= len(captured_section_payloads) <= 10
    assert all(p.get("max_tokens", 0) >= 4096 for p in captured_section_payloads)
    assert all("tools" not in p for p in captured_section_payloads)
    later_user_prompt = captured_section_payloads[-1]["messages"][1]["content"]
    assert "Full report outline" in later_user_prompt
    assert "Already-written sections" in later_user_prompt

    # 4. Verify final report has 0 ungrounded [999] citations, 0 remote images, and valid headings
    report_events = [d for name, d in events if name == "research_report"]
    assert len(report_events) == 1
    report = report_events[0]
    assert "[999]" not in report["markdown"]
    assert "[1]" in report["markdown"]
    assert "[2]" in report["markdown"]
    assert "<img" not in report["markdown"].lower()
    h2_headings = [h for h in report["headings"] if h["level"] == 2]
    assert len(h2_headings) >= 9
