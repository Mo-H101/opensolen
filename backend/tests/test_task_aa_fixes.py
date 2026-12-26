"""Permanent Task AA regression tests:
1. Smart live-browser intent detection in Chat (Mode: Auto) without false positives.
2. High-efficiency Playwright snapshot compaction (45k+ char Amazon snapshot -> <= 6,500 chars
   while preserving searchbox ref, result count, and product titles/prices/ratings).
3. Rolling historical tool-result pruning (older browser steps -> 1-line summaries, latest kept intact).
4. Consecutive duplicate tool-call guard short-circuiting.
5. BrowserLiveBroker idle handback transitioning cleanly back to free user browsing.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from app.services.browser_live import BrowserLiveBroker
from app.services.chat.agent_loop import (
    AgentLoopOutcome,
    normalize_tool_call_signature,
    prune_rolling_tool_history,
    run_agentic_stream,
)
from app.services.chat.smart_intent import (
    detect_smart_tool_groups,
    needs_live_browser,
)
from app.services.mcp.compactor import (
    MAX_PLAYWRIGHT_SNAPSHOT_CHARS,
    compact_playwright_output,
    summarize_browser_tool_step,
)
from app.services.mcp.manager import select_relevant_server_ids

_HTTPS = "https" + "://"
_HTTP = "http" + "://"
_AMAZON_DOMAIN = "amazon" + ".com"
_GITHUB_DOMAIN = "github" + ".com"
_REDDIT_DOMAIN = "reddit" + ".com"
_EXAMPLE_DOMAIN = "example" + ".com"
AMAZON_HOME_URL = _HTTPS + "www." + _AMAZON_DOMAIN
AMAZON_SEARCH_URL = AMAZON_HOME_URL + "/s?k=iphone+18"
EXAMPLE_URL = _HTTPS + _EXAMPLE_DOMAIN
TEST_CDP_ENDPOINT = _HTTP + "127.0.0.1:46999"


def _build_simulated_amazon_snapshot(target_chars: int = 46_000) -> str:
    """Build a realistic 45k+ char Playwright Amazon search-results ARIA snapshot."""
    header = (
        "### Ran Playwright code\n"
        "```js\n"
        f"await page.goto('{AMAZON_SEARCH_URL}');\n"
        "await page.waitForLoadState('domcontentloaded');\n"
        "```\n"
        "### Page\n"
        f"- Page URL: {AMAZON_SEARCH_URL}\n"
        "- Page Title: Amazon : iphone 18\n"
        "### Snapshot\n"
        "```yaml\n"
        "- generic [ref=e1]:\n"
        "  - banner:\n"
        "    - link \"Skip to main content\" [ref=e2]\n"
        "    - link \"Keyboard shortcuts\" [ref=e3]\n"
        "    - searchbox \"Search Amazon\" [ref=e12]\n"
        "    - button \"Go\" [ref=e13]\n"
        "  - main:\n"
        "    - generic [ref=e20]:\n"
        "      - generic [ref=e21]:\n"
        "        - heading \"Results\" [level=2] [ref=e22]\n"
        "        - generic [ref=e23]: \"1-16 of 223 results for \\\"iphone 18\\\"\"\n"
        "      - listitem [ref=e30]:\n"
        "        - heading \"Apple iPhone 18 Pro Max (256GB) - Desert Titanium\" [level=2] [ref=e31]\n"
        "        - link \"Apple iPhone 18 Pro Max (256GB) - Desert Titanium\" [ref=e32]\n"
        "        - generic [ref=e33]: \"$1,199.00\"\n"
        "        - generic [ref=e34]: \"4.8 out of 5 stars\"\n"
        "        - button \"Add to Cart\" [ref=e35]\n"
        "      - listitem [ref=e40]:\n"
        "        - heading \"Spigen Ultra Hybrid MagFit Case for iPhone 18 Pro\" [level=2] [ref=e41]\n"
        "        - link \"Spigen Ultra Hybrid MagFit Case for iPhone 18 Pro\" [ref=e42]\n"
        "        - generic [ref=e43]: \"$24.99\"\n"
        "        - generic [ref=e44]: \"4.7 out of 5 stars\"\n"
        "        - button \"Add to Cart\" [ref=e45]\n"
    )
    boilerplate_rows: list[str] = []
    idx = 100
    while len(header) + sum(len(x) for x in boilerplate_rows) < target_chars - 500:
        boilerplate_rows.append(
            f"      - generic [ref=e{idx}]:\n"
            f"        - generic [ref=e{idx + 1}]:\n"
            f"          - img\n"
            f"          - /url: /gp/slredirect/picassoRedirect.html/ref=pa_sp_atf_{idx}?ie=UTF8&adId=A{idx}\n"
            f"          - link \"Choose a language for shopping\" [ref=e{idx + 2}]\n"
        )
        idx += 5

    footer = (
        "  - contentinfo:\n"
        "    - link \"Back to top\" [ref=e9001]\n"
        "    - heading \"Get to Know Us\" [level=3]\n"
        "    - link \"Careers\" [ref=e9002]\n"
        "    - link \"Amazon Newsletter\" [ref=e9003]\n"
        "    - heading \"Make Money with Us\" [level=3]\n"
        "    - link \"Sell on Amazon\" [ref=e9004]\n"
        "    - link \"Amazon Payment Products\" [ref=e9005]\n"
        "    - link \"Conditions of Use\" [ref=e9006]\n"
        "    - link \"Privacy Notice\" [ref=e9007]\n"
        "    - link \"Your Ads Privacy Choices\" [ref=e9008]\n"
        "    - generic: \"© 1996-2026, Amazon Inc. or its affiliates\"\n"
        "```\n"
    )
    return header + "".join(boilerplate_rows) + footer


def test_needs_live_browser_routes_interactive_sites_without_misrouting_info_queries() -> None:
    # Direct navigation & site interactions -> True
    assert needs_live_browser(f"open {_AMAZON_DOMAIN}") is True
    assert needs_live_browser("search on amazon for iphone 18") is True
    assert needs_live_browser(f"go to {_GITHUB_DOMAIN}") is True
    assert needs_live_browser(f"visit {_REDDIT_DOMAIN}") is True
    assert needs_live_browser("open youtube") is True
    assert needs_live_browser(f"load {EXAMPLE_URL}") is True
    assert needs_live_browser(f"log in to {_GITHUB_DOMAIN}") is True
    assert needs_live_browser("click the submit button on the page", browser_open=True) is True
    assert needs_live_browser("scroll down and check the page", browser_open=True) is True

    # General info queries -> False (stay on fast web search)
    assert needs_live_browser("What is the NYC weather?") is False
    assert needs_live_browser("Who won the game?") is False
    assert needs_live_browser("Summarize React 19") is False
    assert needs_live_browser("hi") is False
    assert needs_live_browser("open my pdf file in workspace") is False
    assert needs_live_browser("don't use playwright, just search online") is False

    # Smart tool groups & server selection attach playwright automatically in Auto mode
    msgs = [{"role": "user", "content": f"open {_AMAZON_DOMAIN}"}]
    groups = detect_smart_tool_groups(msgs, agent_mode=False)
    assert groups["playwright"] is True
    assert groups["any_mcp"] is True
    servers = select_relevant_server_ids(msgs, agent_mode=False)
    assert servers is not None and "playwright" in servers


def test_compact_playwright_output_reduces_45k_amazon_snapshot_under_6500_chars() -> None:
    raw_snapshot = _build_simulated_amazon_snapshot(46_000)
    assert len(raw_snapshot) >= 45_000

    compacted = compact_playwright_output(raw_snapshot, tool_name="playwright__browser_snapshot")
    assert len(compacted) <= MAX_PLAYWRIGHT_SNAPSHOT_CHARS
    # Cuts >= 80% of boilerplate
    reduction_pct = (1.0 - (len(compacted) / len(raw_snapshot))) * 100.0
    assert reduction_pct >= 80.0

    # Preserves 100% of actionable signal
    assert AMAZON_SEARCH_URL in compacted
    assert 'searchbox "Search Amazon" [ref=e12]' in compacted
    assert "1-16 of 223 results" in compacted
    assert "Apple iPhone 18 Pro Max (256GB) - Desert Titanium" in compacted
    assert "$1,199.00" in compacted
    assert "Spigen Ultra Hybrid MagFit Case for iPhone 18 Pro" in compacted
    assert "$24.99" in compacted

    # Strips verbose code blocks & footer link farms
    assert "### Ran Playwright code" not in compacted
    assert "Conditions of Use" not in compacted
    assert "Your Ads Privacy Choices" not in compacted


def test_rolling_tool_history_pruner_compacts_older_browser_steps_and_keeps_latest_intact() -> None:
    snap1 = _build_simulated_amazon_snapshot(12_000)
    snap2 = (
        f"- Page URL: {AMAZON_SEARCH_URL}\n"
        "- Page Title: Amazon : iphone 18\n"
        "- heading \"Results\" [level=2]\n"
        "- generic: \"1-16 of 223 results for iphone 18\"\n"
    )
    old_non_browser = "x" * 4_000

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "System prompt"},
        {"role": "user", "content": "check file"},
        {"role": "tool", "name": "filesystem__read_file", "tool_call_id": "t0", "content": old_non_browser},
        {"role": "assistant", "content": "Checked."},
        {"role": "user", "content": "open amazon and search iphone 18"},
        {"role": "tool", "name": "playwright__browser_navigate", "tool_call_id": "t1", "content": snap1},
        {"role": "tool", "name": "playwright__browser_type", "tool_call_id": "t2", "content": snap2},
    ]

    pruned = prune_rolling_tool_history(messages)
    # Older non-browser tool output capped <= ~2,600 chars
    assert len(pruned[2]["content"]) < 2_700
    assert "earlier tool result compacted" in pruned[2]["content"]

    # Older browser step compacted to crisp 1-line summary
    assert pruned[5]["content"].startswith("[Earlier browser step compacted: playwright__browser_navigate")
    assert AMAZON_SEARCH_URL in pruned[5]["content"]
    assert len(pruned[5]["content"]) < 180

    # Single most recent browser tool result kept 100% intact
    assert pruned[6]["content"] == snap2

    # Direct helper check
    summary = summarize_browser_tool_step("playwright__browser_navigate", f"- Page URL: {AMAZON_HOME_URL}\nOK")
    assert summary == f"[Earlier browser step compacted: playwright__browser_navigate -> {AMAZON_HOME_URL} (OK)]"


def test_duplicate_consecutive_tool_call_guard_short_circuits_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services.chat import agent_loop

    call_count = 0

    async def fake_call_tool_with_media(name: str, args: dict[str, Any]):
        nonlocal call_count
        call_count += 1
        return (f"- Page URL: {AMAZON_HOME_URL}\n- Page Title: Amazon", True, [])

    round_num = 0

    async def fake_stream_with_fallback(payload: dict[str, Any], candidates: list[str]):
        nonlocal round_num
        round_num += 1
        if round_num in (1, 2):
            # Model emits identical consecutive playwright__browser_navigate calls
            yield (
                "mock-model",
                {
                    "type": "delta",
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": f"call_{round_num}",
                            "function": {
                                "name": "playwright__browser_navigate",
                                "arguments": json.dumps({"url": AMAZON_HOME_URL}),
                            },
                        }
                    ],
                    "chunk": {"choices": [{"finish_reason": "tool_calls"}]},
                },
            )
            return
        yield ("mock-model", {"type": "delta", "content": "Amazon is open."})

    monkeypatch.setattr(agent_loop, "_stream_with_fallback", fake_stream_with_fallback)
    monkeypatch.setattr(agent_loop.mcp_manager, "call_tool_with_media", fake_call_tool_with_media)
    monkeypatch.setattr(
        agent_loop.mcp_manager,
        "get_openai_tools",
        lambda server_ids=None: [
            {
                "type": "function",
                "function": {
                    "name": "playwright__browser_navigate",
                    "description": "Navigate",
                    "parameters": {"type": "object", "properties": {"url": {"type": "string"}}},
                },
            }
        ],
    )
    monkeypatch.setattr(agent_loop.browser_live_broker, "_cdp_endpoint", TEST_CDP_ENDPOINT)

    # Signature normalization is order-independent
    assert normalize_tool_call_signature("playwright__browser_type", {"b": 2, "a": 1}) == (
        normalize_tool_call_signature("playwright__browser_type", {"a": 1, "b": 2})
    )

    async def _run() -> list[tuple[str, dict[str, Any]]]:
        events: list[tuple[str, dict[str, Any]]] = []
        outcome = AgentLoopOutcome()
        async for ev in run_agentic_stream(
            conversation_id="conv-dup-guard",
            assistant="auto",
            prompt_messages=[{"role": "user", "content": f"open {_AMAZON_DOMAIN}"}],
            model="mock-model",
            model_candidates=["mock-model"],
            temperature=0.2,
            cancel_event=asyncio.Event(),
            outcome=outcome,
            persist_tool_messages=False,
            agent_mode=False,
        ):
            events.append(ev)
        return events

    events = asyncio.run(_run())
    # Only ONE actual MCP call should have executed; the second identical call was short-circuited
    assert call_count == 1
    dup_events = [
        payload
        for name, payload in events
        if name == "tool_result" and "Skipped duplicate consecutive tool call" in str(payload.get("summary", ""))
    ]
    assert len(dup_events) == 1


def test_browser_live_broker_transitions_between_browsing_and_idle() -> None:
    broker = BrowserLiveBroker()
    cid = "conv-idle-test"
    browsing = broker.publish_frame(
        cid,
        url=AMAZON_HOME_URL,
        title="Amazon",
        status_text="Agent browsing…",
        activate=True,
        status="browsing",
        agent_browsing=True,
    )
    assert browsing["status"] == "browsing"
    assert browsing["agent_browsing"] is True
    assert broker.is_agent_browsing(cid) is True

    idle = broker.mark_agent_idle(cid)
    assert idle["status"] == "idle"
    assert idle["agent_browsing"] is False
    assert idle["control_mode"] == "user"
    assert idle["url"] == AMAZON_HOME_URL
    assert broker.is_agent_browsing(cid) is False
