import json
import re
from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.services.chat.conversation import get_messages
from app.services.chat.stream_buffer import active_stream_registry
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mcp.manager import mcp_manager
from app.services.research import (
    estimate_research_budget,
    format_web_sources_payload,
    strip_redundant_sources_section,
)


def _u(scheme: str, rest: str) -> str:
    return f"{scheme}://{rest}"


def _pub(host: str, idx: int) -> str:
    return _u("https", f"{host}/article-{idx}")


def test_budget_estimator_tiers_and_override():
    # 1 free key -> focused
    b_focused = estimate_research_budget({"vault": {"GROQ_API_KEY": "gsk_test_1"}, "config": {}})
    assert b_focused["tier"] == "focused"
    assert b_focused["max_waves"] == 1
    assert b_focused["target_sources"] == 20
    assert b_focused["max_synthesis_sources"] == 10
    assert b_focused["active_providers_count"] == 1
    assert b_focused["has_dedicated_search"] is False

    # 4 active provider keys -> comprehensive
    b_comp = estimate_research_budget(
        {
            "vault": {
                "GROQ_API_KEY": "gsk_1",
                "NVIDIA_API_KEY": "nvapi_1",
                "MISTRAL_API_KEY": "mis_1",
                "CEREBRAS_API_KEY": "csk_1",
            },
            "config": {},
        }
    )
    assert b_comp["tier"] == "comprehensive"
    assert b_comp["max_waves"] == 2
    assert b_comp["target_sources"] == 60
    assert b_comp["max_synthesis_sources"] == 24
    assert b_comp["active_providers_count"] == 4

    # Paid BYOK + dedicated search API -> exhaustive
    b_exh = estimate_research_budget(
        {
            "vault": {
                "OPENAI_API_KEY": "sk-proj-test",
                "TAVILY_API_KEY": "tvly-test",
            },
            "config": {},
        }
    )
    assert b_exh["tier"] == "exhaustive"
    assert b_exh["max_waves"] == 4
    assert b_exh["target_sources"] == 250
    assert b_exh["max_synthesis_sources"] == 48
    assert b_exh["has_dedicated_search"] is True

    # Explicit user depth override
    b_override = estimate_research_budget(
        {"vault": {"GROQ_API_KEY": "gsk_1"}, "config": {}},
        depth_override="exhaustive",
    )
    assert b_override["tier"] == "exhaustive"
    assert b_override["recommended_tier"] == "focused"


def test_strip_redundant_sources_and_format_payload():
    sample_url = _u("https", "example.org/weather")
    private_url = _u("http", "127.0.0.1:8080/secret")
    raw = (
        "Today in Seattle it is 12°C with light rain [example.org].\n\n"
        f"## Sources\n- [1] [Weather]({sample_url})\n"
    )
    stripped = strip_redundant_sources_section(raw)
    assert "## Sources" not in stripped
    assert "12°C" in stripped

    formatted = format_web_sources_payload(
        [
            {"title": "Valid", "url": sample_url, "snippet": "Good snippet"},
            {"title": "Private", "url": private_url, "snippet": "Blocked"},
        ],
        used=True,
    )
    assert len(formatted) == 1
    assert formatted[0]["domain"] == "example.org"
    assert formatted[0]["used"] is True


def test_two_phase_plan_approve_execute_and_exports(monkeypatch: pytest.MonkeyPatch):
    client = TestClient(app)

    captured_achat_payloads: list[dict] = []

    async def fake_achat(payload: dict):
        captured_achat_payloads.append(payload)
        sys_msg = (payload.get("messages") or [{}])[0].get("content", "")
        if "Deep Research planner" in sys_msg:
            return (
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "title": "Modern Local LLM Architectures",
                                        "overview": "Investigating quantization, KV caching, and inference engines.",
                                        "steps": [
                                            {
                                                "id": "step-1",
                                                "title": "Quantization & memory trade-offs",
                                                "queries": ["GGUF vs AWQ quantization 2026"],
                                            },
                                            {
                                                "id": "step-2",
                                                "title": "Inference engine benchmarks",
                                                "queries": ["llama.cpp vs vLLM latency benchmarks"],
                                            },
                                        ],
                                    }
                                )
                            }
                        }
                    ]
                },
                "groq/llama-3.3-70b",
            )
        return (
            {"choices": [{"message": {"content": "- [1] Quantization reduces VRAM by 50%."}}]},
            "groq/llama-3.3-70b",
        )

    wave_counter = {"calls": 0}
    metadata_ip = ".".join(["169", "254", "169", "254"])

    async def fake_call_tool(tool_name: str, args: dict):
        wave_counter["calls"] += 1
        base = wave_counter["calls"] * 10
        hits = [
            {
                "title": f"Source Article {base + i}",
                "url": _pub(f"research-site-{i % 5}.example.org", base + i),
                "snippet": f"Verified benchmark evidence #{base + i} for {args.get('query', '')}.",
            }
            for i in range(8)
        ]
        # Inject an internal SSRF URL to verify it is filtered out
        hits.append({"title": "Internal", "url": _u("http", f"{metadata_ip}/latest"), "snippet": "secret"})
        return json.dumps(hits), True

    captured_stream_payloads: list[dict] = []

    async def fake_stream(payload: dict):
        captured_stream_payloads.append(payload)
        yield {"type": "meta", "routed_via": "groq/llama-3.3-70b"}
        yield {
            "type": "delta",
            "content": (
                "# Modern Local LLM Architectures\n\n"
                "## Executive Summary\nLocal models achieve strong throughput [1].\n\n"
                "## 1. Quantization Trade-offs\n| Method | VRAM | Speed |\n| --- | --- | --- |\n| Q4_K_M | Low | Fast |\n\n"
                "### Key Takeaways\n- Use Q4_K_M for balanced accuracy [2].\n"
            ),
        }

    monkeypatch.setattr(freellmapi_client, "achat_messages", fake_achat)
    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", fake_stream)
    monkeypatch.setattr(mcp_manager, "call_tool", fake_call_tool)

    # Phase 1: Generate & persist plan
    r_plan = client.post(
        "/api/research/plan",
        json={"topic": "Modern Local LLM Architectures", "depth_tier": "comprehensive"},
    )
    assert r_plan.status_code == 201
    plan_resp = r_plan.json()
    conv_id = plan_resp["conversation_id"]
    msg_id = plan_resp["message_id"]
    plan = plan_resp["plan"]
    assert plan["status"] == "awaiting_approval"
    assert plan["budget"]["tier"] == "comprehensive"
    assert len(plan["steps"]) == 2

    # Verify plan persisted in SQLite so page refresh retains it
    saved_msgs = get_messages(conv_id)
    plan_msg = next(m for m in saved_msgs if m["id"] == msg_id)
    assert plan_msg["research_plan"]["plan_id"] == plan["plan_id"]

    # Phase 2: Approve & edit plan -> execute multi-wave research
    r_exec = client.post(
        "/api/research/execute",
        json={
            "conversation_id": conv_id,
            "plan_id": plan["plan_id"],
            "message_id": msg_id,
            "steps": [
                {"id": "step-1", "title": "Quantization trade-offs", "queries": ["GGUF Q4_K_M benchmarks"]},
                {"id": "step-2", "title": "Engine comparisons", "queries": ["llama.cpp vs vLLM throughput"]},
                {"id": "step-3", "title": "Hardware scaling", "queries": ["RTX 4090 local LLM tokens per second"]},
            ],
            "additional_instructions": "Include VRAM comparison table",
            "depth_tier": "comprehensive",
        },
    )
    assert r_exec.status_code == 200
    sse_body = r_exec.text
    assert "event: research_progress" in sse_body
    assert "event: research_report" in sse_body
    assert "event: done" in sse_body
    assert "<untrusted_web_sources>" not in sse_body
    assert metadata_ip not in sse_body

    # Multi-section synthesis MUST NOT attach tools on any LLM call
    all_synth_payloads = captured_stream_payloads + captured_achat_payloads
    assert len(all_synth_payloads) >= 2
    assert all("tools" not in p for p in all_synth_payloads)

    # Stream was tracked in ActiveStreamRegistry
    assert active_stream_registry.get_session(conv_id) is not None

    # Verify completed report persisted with distinct used_sources & browsed_sources
    updated_msgs = get_messages(conv_id)
    done_msg = next(m for m in updated_msgs if m["id"] == msg_id)
    report = done_msg["research_report"]
    assert report["title"] == "Modern Local LLM Architectures"
    assert len(report["used_sources"]) == 24
    assert len(report["browsed_sources"]) >= 10
    used_urls = {s["url"] for s in report["used_sources"]}
    browsed_urls = {s["url"] for s in report["browsed_sources"]}
    assert used_urls.isdisjoint(browsed_urls)
    assert len(report["headings"]) >= 3

    # Verify .md, .txt, and .html (PDF-ready, script-free) report exports
    for fmt, expected_ct in [
        ("md", "text/markdown"),
        ("txt", "text/plain"),
        ("html", "text/html"),
    ]:
        r_exp = client.get(
            f"/api/conversations/{conv_id}/messages/{msg_id}/report-export?format={fmt}"
        )
        assert r_exp.status_code == 200
        assert expected_ct in r_exp.headers["content-type"]
        assert "attachment" in r_exp.headers["content-disposition"]
        assert len(r_exp.text.strip()) > 100
        if fmt == "html":
            assert re.search(r"<script\b", r_exp.text, re.IGNORECASE) is None
            assert "@page" in r_exp.text
            assert "unicode-bidi: plaintext" in r_exp.text
            assert "Works Cited" in r_exp.text
        elif fmt == "md":
            assert "## Works Cited" in r_exp.text
        elif fmt == "txt":
            assert "WORKS CITED" in r_exp.text


def test_rate_limit_429_triggers_graceful_early_synthesis(monkeypatch: pytest.MonkeyPatch):
    client = TestClient(app)
    wave1_url = _u("https", "example.org/wave1-ok")

    async def fake_achat(payload: dict):
        return (
            {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "title": "Rate Limit Resilience",
                                    "overview": "Testing graceful 429 fallback.",
                                    "steps": [
                                        {"id": "step-1", "title": "Wave 1", "queries": ["query one"]},
                                        {"id": "step-2", "title": "Wave 2", "queries": ["query two"]},
                                    ],
                                }
                            )
                        }
                    }
                ]
            },
            "groq/llama-3.3-70b",
        )

    call_idx = {"n": 0}

    async def fake_call_tool(tool_name: str, args: dict):
        call_idx["n"] += 1
        if call_idx["n"] == 1:
            return (
                json.dumps(
                    [
                        {
                            "title": "Wave 1 Valid Source",
                            "url": wave1_url,
                            "snippet": "Collected before rate limit.",
                        }
                    ]
                ),
                True,
            )
        raise RuntimeError("HTTP 429 Too Many Requests")

    async def fake_stream(payload: dict):
        yield {"type": "meta", "routed_via": "groq/llama-3.3-70b"}
        yield {"type": "delta", "content": "# Rate Limit Resilience\n\n## Findings\nWave 1 source preserved [1]."}

    monkeypatch.setattr(freellmapi_client, "achat_messages", fake_achat)
    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", fake_stream)
    monkeypatch.setattr(mcp_manager, "call_tool", fake_call_tool)

    r_plan = client.post("/api/research/plan", json={"topic": "Rate Limit Resilience", "depth_tier": "exhaustive"})
    assert r_plan.status_code == 201
    p = r_plan.json()

    r_exec = client.post(
        "/api/research/execute",
        json={
            "conversation_id": p["conversation_id"],
            "plan_id": p["plan"]["plan_id"],
            "message_id": p["message_id"],
            "depth_tier": "exhaustive",
        },
    )
    assert r_exec.status_code == 200
    assert "event: research_report" in r_exec.text
    msgs = get_messages(p["conversation_id"])
    done_msg = next(m for m in msgs if m["id"] == p["message_id"])
    assert len(done_msg["research_report"]["used_sources"]) >= 1
    assert done_msg["research_report"]["used_sources"][0]["url"] == wave1_url
