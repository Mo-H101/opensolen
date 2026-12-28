"""
Pass 3.1 Pre-Release Smoke-Test Hotfix tests:
1. Auto Router dead 404/410 auto-disable + healthy-provider direct failover safety net + clean error copy.
2. Deep Research query deduplication & concise subject extraction (no raw prompt repetition).
3. Strict virtual-only AUTO ROUTING in /api/models (zero concrete models under Auto Router).
"""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.api.models import list_models, reset_local_models_cache
from app.services.llm.freellmapi_client import (
    FreeLLMAPIClient,
    FreeLLMAPIHTTPError,
    MIN_ROUTER_READ_HEADER_TIMEOUT_SECONDS,
    is_virtual_route_target,
)
from app.services.llm.router_admin_client import RouterAdminClient
from app.services.research import (
    _collect_plan_queries,
    _dedupe_planned_queries,
    _extract_concise_search_subject,
    _generate_followup_wave_queries,
    _parse_plan_json,
)


# ---------------------------------------------------------------------------
# Fix 1: Auto Router dead-model disable, healthy failover safety net & copy
# ---------------------------------------------------------------------------


def test_min_router_read_header_timeout_exceeds_45s_budget():
    assert MIN_ROUTER_READ_HEADER_TIMEOUT_SECONDS >= 60.0
    assert is_virtual_route_target("auto")
    assert is_virtual_route_target("opus")
    assert is_virtual_route_target("sonnet")
    assert is_virtual_route_target("haiku")
    assert is_virtual_route_target("fusion")
    assert is_virtual_route_target("auto:fast")
    assert not is_virtual_route_target("groq/llama-3.3-70b-versatile")


def test_safe_error_returns_clean_non_truncated_exhaustion_copy():
    client = FreeLLMAPIClient()
    raw_exhaust = json.dumps(
        {
            "error": {
                "message": (
                    "All 7 routed attempt(s) failed with upstream provider errors "
                    "(model_not_found ×6, upstream_error ×1) (stopped early: retry time budget 30s exceeded)"
                )
            }
        }
    )
    msg = client._safe_error(502, raw_exhaust)
    assert msg == "All attempted AI providers returned temporary errors — try again or switch models."
    assert "Could not reach Model Router" not in msg
    assert not msg.endswith("...")


@pytest.mark.asyncio
async def test_router_admin_adisable_dead_models_patches_enabled_false():
    admin = RouterAdminClient()
    admin.alist_admin_models = AsyncMock(
        return_value=[
            {"id": 101, "platform": "openrouter", "modelId": "dead-model-v1", "enabled": True},
            {"id": 102, "platform": "groq", "modelId": "llama-3.3-70b-versatile", "enabled": True},
            {"id": 103, "platform": "mistral", "modelId": "already-off", "enabled": False},
        ]
    )
    admin.aupdate_model = AsyncMock(return_value={"success": True})

    disabled = await admin.adisable_dead_models(
        ["openrouter/dead-model-v1", "mistral/already-off"],
        reason="test_404",
    )
    assert disabled == [101]
    admin.aupdate_model.assert_awaited_once_with(101, enabled=False)


@pytest.mark.asyncio
async def test_achat_messages_virtual_route_triggers_healthy_failover_and_benches_dead():
    client = FreeLLMAPIClient()
    client.set_cached_model_ids(
        [
            "openrouter/retired-404",
            "google/gemini-2.5-flash",
            "groq/llama-3.3-70b-versatile",
        ]
    )

    fail_resp = httpx.Response(
        502,
        json={
            "error": {
                "message": (
                    "All 7 routed attempt(s) failed with upstream provider errors "
                    "(model_not_found ×6, upstream_error ×1) (stopped early: retry time budget 30s exceeded)"
                )
            }
        },
        headers={"x-fallback-trail": "openrouter/retired-404:404"},
    )
    ok_resp = httpx.Response(
        200,
        json={"choices": [{"message": {"content": "Recovered via Gemini!"}}]},
        headers={"x-routed-via": "google/gemini-2.5-flash"},
    )

    mock_http = MagicMock()
    mock_http.post = AsyncMock(side_effect=[fail_resp, ok_resp])
    client._get_client = AsyncMock(return_value=mock_http)

    with patch(
        "app.services.llm.router_admin_client.router_admin_client.aget_configured_keys_with_health",
        new=AsyncMock(
            return_value={
                "keys": [
                    {"platform": "google", "capacity_status": "ready"},
                    {"platform": "groq", "capacity_status": "ready"},
                ]
            }
        ),
    ), patch(
        "app.services.llm.router_admin_client.router_admin_client.adisable_dead_models",
        new=AsyncMock(return_value=[101]),
    ) as mock_disable:
        data, routed_via = await client.achat_messages(
            {"model": "opus", "messages": [{"role": "user", "content": "hi"}]}
        )
        await asyncio.sleep(0)

    assert data["choices"][0]["message"]["content"] == "Recovered via Gemini!"
    assert routed_via == "google/gemini-2.5-flash"
    assert client.is_model_benched("openrouter/retired-404")
    assert mock_http.post.await_count == 2
    assert mock_http.post.await_args_list[1].kwargs["json"]["model"] == "google/gemini-2.5-flash"
    mock_disable.assert_awaited()


@pytest.mark.asyncio
async def test_achat_stream_messages_virtual_route_fails_over_to_healthy_concrete_model():
    client = FreeLLMAPIClient()
    client.set_cached_model_ids(["groq/llama-3.3-70b-versatile", "mistral/mistral-large-latest"])

    class _FakeStreamCtx:
        def __init__(self, status_code: int, body: str = "", headers: dict | None = None, lines: list[str] | None = None):
            self.status_code = status_code
            self.text = body
            self.headers = headers or {}
            self._lines = lines or []

        async def aread(self):
            return self.text.encode("utf-8")

        async def aiter_lines(self):
            for ln in self._lines:
                yield ln

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    exhausted_ctx = _FakeStreamCtx(
        502,
        body=json.dumps(
            {
                "error": {
                    "message": "All 6 routed attempt(s) failed with upstream provider errors (model_not_found ×6)"
                }
            }
        ),
        headers={"x-fallback-trail": "openrouter/ghost:404"},
    )
    ok_ctx = _FakeStreamCtx(
        200,
        headers={"x-routed-via": "groq/llama-3.3-70b-versatile"},
        lines=[
            'data: {"choices":[{"delta":{"content":"Hello from failover"}}]}',
            "data: [DONE]",
        ],
    )

    seen_models: list[str] = []

    def _fake_stream(method, url, headers=None, json=None, timeout=None):
        seen_models.append(json["model"])
        return exhausted_ctx if len(seen_models) == 1 else ok_ctx

    mock_http = MagicMock()
    mock_http.stream = MagicMock(side_effect=_fake_stream)
    client._get_client = AsyncMock(return_value=mock_http)

    with patch(
        "app.services.llm.router_admin_client.router_admin_client.aget_configured_keys_with_health",
        new=AsyncMock(return_value={"keys": [{"platform": "groq", "capacity_status": "ready"}]}),
    ), patch(
        "app.services.llm.router_admin_client.router_admin_client.adisable_dead_models",
        new=AsyncMock(return_value=[]),
    ):
        events = [
            ev
            async for ev in client.achat_stream_messages(
                {"model": "auto", "messages": [{"role": "user", "content": "ping"}]}
            )
        ]

    assert seen_models == ["auto", "groq/llama-3.3-70b-versatile"]
    deltas = [e["content"] for e in events if e.get("type") == "delta"]
    assert "".join(deltas) == "Hello from failover"


@pytest.mark.asyncio
async def test_achat_messages_exhaustion_without_healthy_keys_raises_clean_message():
    client = FreeLLMAPIClient()
    fail_resp = httpx.Response(
        502,
        json={
            "error": {
                "message": "All 7 routed attempt(s) failed with upstream provider errors (model_not_found ×6, upstream_error ×1)"
            }
        },
    )
    mock_http = MagicMock()
    mock_http.post = AsyncMock(return_value=fail_resp)
    client._get_client = AsyncMock(return_value=mock_http)

    with patch(
        "app.services.llm.router_admin_client.router_admin_client.aget_configured_keys_with_health",
        new=AsyncMock(return_value={"keys": []}),
    ):
        with pytest.raises(FreeLLMAPIHTTPError) as exc_info:
            await client.achat_messages(
                {"model": "auto", "messages": [{"role": "user", "content": "hi"}]}
            )

    assert str(exc_info.value) == "All attempted AI providers returned temporary errors — try again or switch models."


# ---------------------------------------------------------------------------
# Fix 2: Deep Research query deduplication & concise subject extraction
# ---------------------------------------------------------------------------


def test_deep_research_query_deduplication_prevents_raw_prompt_repetition():
    raw_prompt = (
        "I need you to do a research on this github repo acme/hyper-router "
        "and explain its architecture, routing algorithm, benchmarks, and deployment caveats in detail"
    )
    subject = _extract_concise_search_subject(raw_prompt)
    assert "I need you to do a research" not in subject
    assert "acme/hyper-router" in subject

    # Simulate repeated raw prompt strings across waves
    deduped = _dedupe_planned_queries(
        [
            raw_prompt,
            raw_prompt.upper(),
            f"{raw_prompt}   ",
            "acme/hyper-router benchmarks",
            "ACME/HYPER-ROUTER BENCHMARKS",
        ],
        raw_prompt=raw_prompt,
    )
    assert len(deduped) == 2
    assert all("I need you to do a research on this github repo" not in q for q in deduped)

    # Fallback plan & multi-wave expansion produce unique, concise queries
    plan = _parse_plan_json("", raw_prompt, {"max_output_sections": 5, "queries_per_wave": 5})
    wave1 = _collect_plan_queries(plan["steps"], raw_prompt)
    seen = {q.lower() for q in wave1}
    wave2 = _generate_followup_wave_queries(raw_prompt, 2, seen, plan["steps"], 5)
    wave3 = _generate_followup_wave_queries(raw_prompt, 3, seen, plan["steps"], 5)
    all_q = wave1 + wave2 + wave3
    assert len(all_q) == len({q.lower() for q in all_q})
    assert all("I need you to do a research" not in q for q in all_q)


# ---------------------------------------------------------------------------
# Fix 3: Strict virtual-only AUTO ROUTING in /api/models
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_list_models_keeps_concrete_models_out_of_auto_routing():
    reset_local_models_cache()
    v1_models = [
        {"id": "auto", "owned_by": "freellmapi"},
        {"id": "fusion", "owned_by": "freellmapi"},
        {"id": "opus", "owned_by": "freellmapi"},
        {"id": "kimi-k2.5", "owned_by": "freellmapi"},
        {"id": "llama-3.3-70b-versatile", "owned_by": "freellmapi"},
        {"id": "compound-mini", "owned_by": "freellmapi"},
        {"id": "gpt-oss-20b", "owned_by": "freellmapi"},
        {"id": "gemini-3.1-pro", "owned_by": "freellmapi"},
        {"id": "orphan-unowned-concrete", "owned_by": "freellmapi"},
        {"id": "groq/llama-3.3-70b-versatile", "platform": "groq", "owned_by": "Groq"},
    ]
    admin_models = [
        {"id": 1, "platform": "nvidia", "modelId": "moonshotai/kimi-k2.5", "displayName": "Kimi K2.5", "enabled": True},
        {"id": 2, "platform": "groq", "modelId": "llama-3.3-70b-versatile", "displayName": "Llama 3.3 70B", "enabled": True},
        {"id": 3, "platform": "groq", "modelId": "groq/compound-mini", "displayName": "Compound Mini", "enabled": True},
        {"id": 4, "platform": "openrouter", "modelId": "openai/gpt-oss-20b", "displayName": "GPT-OSS 20B", "enabled": True},
        {"id": 5, "platform": "google", "modelId": "gemini-3.1-pro", "displayName": "Gemini 3.1 Pro", "enabled": True},
    ]
    keys_health = {
        "keys": [
            {"id": 10, "platform": "nvidia", "capacity_status": "ready"},
            {"id": 11, "platform": "groq", "capacity_status": "ready"},
            {"id": 12, "platform": "openrouter", "capacity_status": "ready"},
            {"id": 13, "platform": "google", "capacity_status": "ready"},
        ],
        "cooldown_count": 0,
    }

    with patch(
        "app.api.models._discover_local_models",
        new=AsyncMock(return_value=[]),
    ), patch(
        "app.api.models.router_admin_client.alist_v1_qualified_models",
        new=AsyncMock(return_value=v1_models),
    ), patch(
        "app.api.models.router_admin_client.alist_admin_models",
        new=AsyncMock(return_value=admin_models),
    ), patch(
        "app.api.models.router_admin_client.aget_configured_keys_with_health",
        new=AsyncMock(return_value=keys_health),
    ):
        resp = await list_models(refresh=True, ready_only=False, hide_invalid=False)

    models = resp["models"]
    auto_group = [m for m in models if m["platform"] == "auto" or m["provider_label"] == "Auto Router"]
    auto_ids = {m["id"] for m in auto_group}
    assert auto_ids == {"auto", "fusion", "opus"}

    # Concrete models resolved to their real owning providers, never Auto Router
    by_id = {m["id"]: m for m in models}
    assert by_id["kimi-k2.5"]["platform"] == "nvidia"
    assert by_id["compound-mini"]["platform"] == "groq"
    assert by_id["gpt-oss-20b"]["platform"] == "openrouter"
    assert by_id["gemini-3.1-pro"]["platform"] == "google"
    assert "orphan-unowned-concrete" not in by_id
