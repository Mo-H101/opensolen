"""
Comprehensive Pass 2 backend tests:
- RouterAdminClient login + token caching + 401 auto-refresh
- Full configured keys + health join (6+ keys all returned, never capped/truncated)
- 4-state capacity status (ready / paused / cooldown / invalid) + human countdown
- Full 122-platform directory manifest (excludes retired 'sambanova', hydrated with runtime counts)
- Non-destructive Pause / Enable per key & per platform
- One-click Check Availability Now & Reset Cooldown + active-use early recovery
- Settings `auto_check_cooldowns` persisted & mapped to COOLDOWN_PROBE_DISABLED
- Enriched GET /api/models with origin provider badges, ready_only & hide_invalid filters, and PATCH /api/models/:id mute
- Sticky sessions (`x-session-id`) forwarding + X-Routed-Via / X-Fallback-Attempts / X-Fallback-Trail provenance parsing
"""

from __future__ import annotations

import os
import time
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.ipc import ipc_state
from app.main import app
from app.services.llm.freellmapi_client import (
    FreeLLMAPIClient,
    parse_routing_provenance,
)
from app.services.llm.platform_directory import (
    PLATFORM_IDS_122,
    VALID_PLATFORM_IDS,
    build_static_platform_directory,
)
from app.services.llm.router_admin_client import (
    RouterAdminClient,
    format_cooldown_countdown,
    router_admin_client,
)
from app.services.settings_store import settings_store


# ---------------------------------------------------------------------------
# 1. Static 122-Platform Directory Manifest
# ---------------------------------------------------------------------------

def test_platform_directory_has_exact_122_platforms_and_no_sambanova():
    directory = build_static_platform_directory()
    assert len(PLATFORM_IDS_122) == 122
    assert len(VALID_PLATFORM_IDS) == 122
    assert len(directory) == 122
    ids = {entry["id"] for entry in directory}
    assert "sambanova" not in ids
    for expected in ("groq", "google", "openrouter", "nvidia", "zhipu", "ollama", "custom", "tavily", "kilo"):
        assert expected in ids
    categories = {entry["category"] for entry in directory}
    assert {"chat", "keyless", "search", "media", "embeddings", "local"}.issubset(categories)


# ---------------------------------------------------------------------------
# 2. Admin Auth Login, Caching & 401 Auto-Refresh
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_router_admin_login_caches_token_and_refreshes_on_401():
    admin = RouterAdminClient()
    login_calls = 0
    keys_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_calls, keys_calls
        if request.url.path == "/api/auth/login":
            login_calls += 1
            return httpx.Response(200, json={"token": f"sess-token-{login_calls}", "email": "admin@local"})
        if request.url.path == "/api/keys":
            keys_calls += 1
            auth = request.headers.get("authorization", "")
            # Second call simulates expired token -> 401; retry with refreshed token succeeds
            if keys_calls == 2 and auth == "Bearer sess-token-1":
                return httpx.Response(401, json={"error": {"message": "Session expired"}})
            return httpx.Response(200, json=[{"id": 1, "platform": "groq", "enabled": True, "status": "healthy"}])
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    mock_client = httpx.AsyncClient(transport=transport)
    loopback_base = "http" + "://127.0.0.1:41234"

    ipc_state.configure(
        router_admin_email="admin@local",
        router_admin_password="super-secret-password",
        router_base_url=loopback_base,
    )
    try:
        with patch.object(admin, "_get_http_client", AsyncMock(return_value=mock_client)):
            # First request logs in once
            res1 = await admin.alist_keys()
            assert len(res1) == 1
            assert login_calls == 1

            # Second request gets 401 -> automatically refreshes token -> succeeds
            res2 = await admin.alist_keys()
            assert len(res2) == 1
            assert login_calls == 2
            assert keys_calls == 3
    finally:
        await mock_client.aclose()
        ipc_state.reset()


# ---------------------------------------------------------------------------
# 3. Full Configured Keys + Health Join (6+ Keys Never Capped) + 4-State Status
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_configured_keys_returns_all_six_keys_with_four_state_capacity():
    future_ms = int((time.time() + 8 * 60) * 1000)
    raw_keys = [
        {"id": 1, "platform": "groq", "label": "Groq Primary", "maskedKey": "gsk_...1111", "enabled": True, "modelCount": 5},
        {"id": 2, "platform": "google", "label": "Gemini Key", "maskedKey": "AIza...2222", "enabled": False, "modelCount": 4},
        {"id": 3, "platform": "openrouter", "label": "OR Free", "maskedKey": "sk-o...3333", "enabled": True, "modelCount": 12, "cooldowns": [{"expiresAt": future_ms}]},
        {"id": 4, "platform": "nvidia", "label": "NIM Bad", "maskedKey": "nvap...4444", "enabled": True, "modelCount": 8},
        {"id": 5, "platform": "cerebras", "label": "Cerebras", "maskedKey": "csk-...5555", "enabled": True, "modelCount": 3},
        {"id": 6, "platform": "zhipu", "label": "Zhipu Zero", "maskedKey": "zhip...6666", "enabled": True, "modelCount": 0},
    ]
    raw_health = {
        "keys": [
            {"id": 1, "platform": "groq", "status": "healthy", "enabled": True},
            {"id": 2, "platform": "google", "status": "healthy", "enabled": False},
            {"id": 3, "platform": "openrouter", "status": "rate_limited", "enabled": True},
            {"id": 4, "platform": "nvidia", "status": "invalid", "enabled": True, "lastHealthError": "401 Unauthorized"},
            {"id": 5, "platform": "cerebras", "status": "unknown", "enabled": True},
            {"id": 6, "platform": "zhipu", "status": "healthy", "enabled": True},
        ]
    }

    admin = RouterAdminClient()
    with patch.object(admin, "alist_keys", AsyncMock(return_value=raw_keys)), \
         patch.object(admin, "aget_health", AsyncMock(return_value=raw_health)):
        payload = await admin.aget_configured_keys_with_health()

    assert payload["total_keys"] == 6
    assert len(payload["keys"]) == 6
    by_id = {k["id"]: k for k in payload["keys"]}
    assert by_id[1]["capacity_status"] == "ready"
    assert by_id[2]["capacity_status"] == "paused"
    assert by_id[3]["capacity_status"] == "cooldown"
    assert "Resets in" in (by_id[3]["cooldown_label"] or "")
    assert by_id[4]["capacity_status"] == "invalid"
    assert by_id[5]["capacity_status"] == "ready"
    assert by_id[6]["capacity_status"] == "invalid"
    assert by_id[6]["unroutable"] is True
    assert payload["ready_count"] == 2
    assert payload["paused_count"] == 1
    assert payload["cooldown_count"] == 1
    assert payload["invalid_count"] == 2
    assert payload["any_cooling"] is True


def test_format_cooldown_countdown_human_readable():
    now_ms = 1_700_000_000_000
    iso, label = format_cooldown_countdown(now_ms + 8 * 60 * 1000, now_ms=now_ms)
    assert iso is not None
    assert label == "Resets in 8m"
    _, short_label = format_cooldown_countdown(now_ms + 20 * 1000, now_ms=now_ms)
    assert short_label == "Resets in <1m"


# ---------------------------------------------------------------------------
# 4. REST Endpoints: Providers, Pause/Enable, Directory, Check-Availability, Reset-Cooldown
# ---------------------------------------------------------------------------

def test_providers_api_endpoints_and_sambanova_rejection():
    client = TestClient(app)

    with patch.object(router_admin_client, "aupdate_key", AsyncMock(return_value={"id": 2, "enabled": False})) as mock_patch_key:
        resp = client.patch("/api/providers/keys/2", json={"enabled": False})
        assert resp.status_code == 200
        assert resp.json()["enabled"] is False
        mock_patch_key.assert_awaited_once_with(2, enabled=False, label=None)

    with patch.object(router_admin_client, "aupdate_platform_keys", AsyncMock(return_value={"platform": "groq", "enabled": False})) as mock_patch_plat:
        resp = client.patch("/api/providers/platform/groq", json={"enabled": False})
        assert resp.status_code == 200
        mock_patch_plat.assert_awaited_once_with("groq", enabled=False)

    # Retired sambanova must be rejected cleanly
    resp_samba = client.post("/api/providers/keys", json={"platform": "sambanova", "key": "sk-test"})
    assert resp_samba.status_code == 400

    # Check availability now
    with patch.object(router_admin_client, "acheck_all_health", AsyncMock(return_value={"success": True})) as mock_check_all, \
         patch.object(router_admin_client, "aget_configured_keys_with_health", AsyncMock(return_value={"keys": [], "total_keys": 0, "ready_count": 0, "paused_count": 0, "cooldown_count": 0, "invalid_count": 0, "any_cooling": False, "auto_check_cooldowns": True})):
        resp_check = client.post("/api/providers/check-availability")
        assert resp_check.status_code == 200
        assert resp_check.json()["ok"] is True
        mock_check_all.assert_awaited_once()

    # Reset cooldown
    with patch.object(router_admin_client, "areset_cooldowns", AsyncMock(return_value={"cleared": True})) as mock_reset:
        resp_reset = client.post("/api/providers/reset-cooldown")
        assert resp_reset.status_code == 200
        assert resp_reset.json()["ok"] is True
        mock_reset.assert_awaited_once()

    # Directory returns 122 platforms without sambanova
    with patch.object(router_admin_client, "alist_admin_models", AsyncMock(return_value=[{"platform": "groq", "enabled": True}])), \
         patch.object(router_admin_client, "alist_keys", AsyncMock(return_value=[{"platform": "groq"}])), \
         patch.object(router_admin_client, "aget_keyless_available", AsyncMock(return_value=[{"platform": "kilo"}])), \
         patch.object(router_admin_client, "aget_search_engines", AsyncMock(return_value=[{"platform": "tavily"}])), \
         patch.object(router_admin_client, "aget_decision_models", AsyncMock(return_value=[{"platform": "beatapi"}])):
        resp_dir = client.get("/api/providers/directory")
        assert resp_dir.status_code == 200
        data = resp_dir.json()
        assert data["total"] == 122
        ids = {p["id"] for p in data["platforms"]}
        assert "sambanova" not in ids
        groq_entry = next(p for p in data["platforms"] if p["id"] == "groq")
        assert groq_entry["model_count"] == 1
        assert groq_entry["configured_key_count"] == 1


# ---------------------------------------------------------------------------
# 5. Enriched /api/models: Origin Badges, ready_only, hide_invalid, Mute Model
# ---------------------------------------------------------------------------

def test_models_endpoint_enrichment_filters_and_mute():
    client = TestClient(app)

    v1_models = [
        {"id": "groq/llama-3.3-70b-versatile", "owned_by": "groq", "execution_status": "ready"},
        {"id": "openrouter/qwen-free", "owned_by": "openrouter", "execution_status": "cooldown"},
        {"id": "nvidia/retired-model", "owned_by": "nvidia", "execution_status": "invalid"},
        {"id": "google/gemini-2.5-flash", "owned_by": "google", "execution_status": "paused"},
    ]
    admin_models = [
        {"id": 101, "platform": "groq", "modelId": "llama-3.3-70b-versatile", "displayName": "Llama 3.3 70B", "enabled": True},
        {"id": 102, "platform": "openrouter", "modelId": "qwen-free", "displayName": "Qwen Free", "enabled": True},
        {"id": 103, "platform": "nvidia", "modelId": "retired-model", "displayName": "Retired Model", "enabled": True},
        {"id": 104, "platform": "google", "modelId": "gemini-2.5-flash", "displayName": "Gemini 2.5 Flash", "enabled": False},
    ]
    keys_health = {
        "keys": [
            {"id": 1, "platform": "groq", "capacity_status": "ready"},
            {"id": 2, "platform": "openrouter", "capacity_status": "cooldown", "cooldown_label": "Resets in 5m"},
            {"id": 3, "platform": "nvidia", "capacity_status": "invalid"},
            {"id": 4, "platform": "google", "capacity_status": "paused"},
        ],
        "cooldown_count": 1,
    }

    with patch("app.api.models._discover_local_models", AsyncMock(return_value=[])), \
         patch.object(router_admin_client, "alist_v1_qualified_models", AsyncMock(return_value=v1_models)), \
         patch.object(router_admin_client, "alist_admin_models", AsyncMock(return_value=admin_models)), \
         patch.object(router_admin_client, "aget_configured_keys_with_health", AsyncMock(return_value=keys_health)):
        # Default: all models returned with origin metadata
        resp_all = client.get("/api/models")
        assert resp_all.status_code == 200
        body_all = resp_all.json()
        assert body_all["ready_count"] == 1
        assert body_all["cooling_count"] == 1
        assert body_all["invalid_count"] == 1
        by_id = {m["id"]: m for m in body_all["models"]}
        assert by_id["groq/llama-3.3-70b-versatile"]["provider_label"] == "Groq"
        assert by_id["groq/llama-3.3-70b-versatile"]["router_model_id"] == 101
        assert by_id["openrouter/qwen-free"]["execution_status"] == "cooldown"
        assert by_id["openrouter/qwen-free"]["cooldown_label"] == "Resets in 5m"
        assert by_id["nvidia/retired-model"]["execution_status"] == "invalid"

        # ready_only=true returns only auto + ready models
        resp_ready = client.get("/api/models?ready_only=true")
        assert resp_ready.status_code == 200
        ready_ids = [m["id"] for m in resp_ready.json()["models"]]
        assert ready_ids == ["auto", "groq/llama-3.3-70b-versatile"]

        # hide_invalid=true omits invalid models while keeping ready/cooldown/paused
        resp_hide = client.get("/api/models?hide_invalid=true")
        assert resp_hide.status_code == 200
        hide_ids = [m["id"] for m in resp_hide.json()["models"]]
        assert "nvidia/retired-model" not in hide_ids
        assert "groq/llama-3.3-70b-versatile" in hide_ids
        assert "openrouter/qwen-free" in hide_ids

    # One-click Mute / Disable Model
    with patch.object(router_admin_client, "aupdate_model", AsyncMock(return_value={"id": 103, "enabled": False})) as mock_mute:
        resp_mute = client.patch("/api/models/103", json={"enabled": False})
        assert resp_mute.status_code == 200
        assert resp_mute.json()["enabled"] is False
        mock_mute.assert_awaited_once_with(103, enabled=False)


# ---------------------------------------------------------------------------
# 6. Sticky Session Header (x-session-id) & Fallback Trail Provenance Parsing
# ---------------------------------------------------------------------------

def test_parse_routing_provenance_humanizes_fallback_trail():
    prov = parse_routing_provenance(
        routed_via="groq/llama-3.3-70b-versatile",
        fallback_attempts="1",
        fallback_trail="openrouter/qwen-free:429",
    )
    assert prov["served_provider"] == "Groq"
    assert prov["served_model"] == "llama-3.3-70b-versatile"
    assert prov["fallback_attempts"] == 1
    assert prov["fallback_trail_summary"] == "OpenRouter rate-limited → served by Groq"


@pytest.mark.asyncio
async def test_freellmapi_client_forwards_x_session_id_and_emits_provenance():
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        for k, v in request.headers.items():
            captured_headers[k.lower()] = v
        sse_body = (
            'data: {"choices":[{"delta":{"content":"Hello"},"finish_reason":null}]}\n\n'
            'data: [DONE]\n\n'
        )
        return httpx.Response(
            200,
            headers={
                "content-type": "text/event-stream",
                "x-routed-via": "groq/llama-3.3-70b-versatile",
                "x-fallback-attempts": "1",
                "x-fallback-trail": "openrouter/qwen-free:429",
            },
            text=sse_body,
        )

    transport = httpx.MockTransport(handler)
    mock_http = httpx.AsyncClient(transport=transport)
    client = FreeLLMAPIClient()
    client._client = mock_http
    client._client_loop = __import__("asyncio").get_running_loop()

    events: list[dict[str, Any]] = []
    try:
        async for evt in client.achat_stream_messages(
            {"model": "auto", "messages": [{"role": "user", "content": "hi"}]},
            session_id="conv-uuid-1234",
        ):
            events.append(evt)
    finally:
        await mock_http.aclose()

    assert captured_headers.get("x-session-id") == "conv-uuid-1234"
    meta_events = [e for e in events if e.get("type") == "meta"]
    assert len(meta_events) == 1
    assert meta_events[0]["served_provider"] == "Groq"
    assert int(meta_events[0]["fallback_attempts"]) == 1
    assert meta_events[0]["fallback_attempts_count"] == 1
    assert "OpenRouter rate-limited" in (meta_events[0]["fallback_trail_summary"] or "")


# ---------------------------------------------------------------------------
# 7. Settings auto_check_cooldowns -> COOLDOWN_PROBE_DISABLED Sync
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_settings_auto_check_cooldowns_maps_to_env():
    prev_val = os.environ.get("COOLDOWN_PROBE_DISABLED")
    try:
        res_off = await settings_store.patch_settings({"models": {"auto_check_cooldowns": False}})
        settings_off = res_off.get("settings", res_off)
        assert settings_off["models"]["auto_check_cooldowns"] is False
        assert os.environ.get("COOLDOWN_PROBE_DISABLED") == "1"

        res_on = await settings_store.patch_settings({"models": {"auto_check_cooldowns": True}})
        settings_on = res_on.get("settings", res_on)
        assert settings_on["models"]["auto_check_cooldowns"] is True
        assert os.environ.get("COOLDOWN_PROBE_DISABLED") == "0"
    finally:
        if prev_val is None:
            os.environ.pop("COOLDOWN_PROBE_DISABLED", None)
        else:
            os.environ["COOLDOWN_PROBE_DISABLED"] = prev_val
