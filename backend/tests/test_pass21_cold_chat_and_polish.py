"""
Pass 2.1 unit tests:
1. Cold-chat speed fix: trivial greetings skip vector loading, offline HF flags +
   local_files_only=True are enforced, and cold embedding load never blocks chat.
2. Separate Local Ollama vs. Ollama Cloud in /api/models & platform_directory.
3. Title generator non-reasoning quick model preference & >= 256 max_tokens floor.
4. /api/events SSE keepalive stays open across timeouts without reconnect loops.
"""

from __future__ import annotations

import asyncio
import os
import sys
import types
from unittest.mock import AsyncMock

import pytest

from app.api import events as events_api
from app.api import models as models_api
from app.services.chat.post_turn_worker import EventBroadcaster
from app.services.chat.title_generator import generate_title
from app.services.knowledge import retrieval as rag_retrieval
from app.services.knowledge import sentence_transformer as st_mod
from app.services.llm.platform_directory import (
    LOCAL_PLATFORM_IDS,
    build_static_platform_directory,
    format_provider_label,
)
from app.services.mode_router import is_reasoning_model, resolve_quick_model
from app.services.personal_intelligence import (
    PersonalIntelligenceStore,
    is_trivial_smalltalk,
    try_embed_text,
)


def test_trivial_smalltalk_detection_and_skip_vector_loading(monkeypatch):
    for greeting in ("hello", "Hi!", "thanks", "سلام", "مرسی!", "مرحبا", "ok", "bye"):
        assert is_trivial_smalltalk(greeting) is True, f"Expected trivial smalltalk: {greeting!r}"

    for substantive in (
        "Summarize my PDF report on Q3 revenue",
        "How do I configure SQLite WAL mode in FastAPI?",
        "What is in my memory about Python?",
        "سلام، لطفاً این فایل را خلاصه کن",
    ):
        assert is_trivial_smalltalk(substantive) is False, f"Should not be trivial: {substantive!r}"

    called = {"embed": 0, "warm": 0}

    def _boom_embed(*args, **kwargs):
        called["embed"] += 1
        raise AssertionError("embed_texts should never be called for trivial greetings")

    def _boom_warm():
        called["warm"] += 1
        return True

    monkeypatch.setattr(st_mod, "embed_texts", _boom_embed)
    monkeypatch.setattr(st_mod, "warm_model_in_background", _boom_warm)
    monkeypatch.setattr(rag_retrieval, "embed_texts", _boom_embed)

    assert try_embed_text("hello", non_blocking=True) is None
    assert try_embed_text("سلام", non_blocking=True) is None
    assert rag_retrieval.retrieve("hello") == []
    assert called["embed"] == 0
    assert called["warm"] == 0


def test_sentence_transformer_enforces_offline_env_and_local_files_only(monkeypatch):
    captured: dict = {}

    class _FakeST:
        def __init__(self, model_name, **kwargs):
            captured["model_name"] = model_name
            captured["kwargs"] = kwargs
            captured["HF_HUB_OFFLINE"] = os.environ.get("HF_HUB_OFFLINE")
            captured["TRANSFORMERS_OFFLINE"] = os.environ.get("TRANSFORMERS_OFFLINE")
            captured["HF_HUB_DISABLE_TELEMETRY"] = os.environ.get("HF_HUB_DISABLE_TELEMETRY")

    fake_pkg = types.ModuleType("sentence_transformers")
    fake_pkg.SentenceTransformer = _FakeST  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_pkg)
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("TRANSFORMERS_OFFLINE", raising=False)

    st_mod._load_sentence_transformer()
    assert captured["kwargs"].get("local_files_only") is True
    assert captured["HF_HUB_OFFLINE"] == "1"
    assert captured["TRANSFORMERS_OFFLINE"] == "1"
    assert captured["HF_HUB_DISABLE_TELEMETRY"] == "1"


def test_cold_embedding_load_does_not_block_and_falls_back_to_fts5(monkeypatch, tmp_path):
    warm_triggered = {"count": 0}

    monkeypatch.setattr(st_mod, "is_model_loaded", lambda: False)
    monkeypatch.setattr(
        st_mod,
        "warm_model_in_background",
        lambda: (warm_triggered.__setitem__("count", warm_triggered["count"] + 1) or True),
    )

    def _slow_embed(*args, **kwargs):
        raise AssertionError("Cold embed_texts must not be called synchronously on hot chat path")

    monkeypatch.setattr(st_mod, "embed_texts", _slow_embed)

    # Non-blocking helper returns None immediately and triggers background warmup
    assert st_mod.embed_texts_if_warm(["explain fastapi dependency injection"]) is None
    assert warm_triggered["count"] == 1

    # PersonalIntelligenceStore still returns FTS5 BM25 matches instantaneously when cold
    store = PersonalIntelligenceStore(db_path=tmp_path / "pi.db")
    store.create_fact(
        entity_key="python.framework",
        statement="User builds APIs with FastAPI and SQLite WAL mode.",
        category="preference",
        scope="global",
    )
    res = store.retrieve_memory_context("How should I configure FastAPI SQLite WAL?")
    assert "FastAPI" in (res.get("untrusted_context") or "")


@pytest.mark.asyncio
async def test_local_ollama_separated_from_ollama_cloud_in_models_api(monkeypatch):
    assert "ollama" not in LOCAL_PLATFORM_IDS
    assert format_provider_label("ollama") == "Ollama Cloud"
    assert format_provider_label("local_ollama") == "Local Ollama"
    directory = {e["id"]: e for e in build_static_platform_directory()}
    ollama_entry = directory["ollama"]
    assert ollama_entry["category"] == "chat"
    assert ollama_entry["display_name"] == "Ollama Cloud"
    assert ollama_entry["requires_key"] is True

    models_api.reset_local_models_cache()
    monkeypatch.setattr(
        models_api,
        "probe_lmstudio",
        AsyncMock(return_value={"available": False, "models": []}),
    )
    monkeypatch.setattr(
        models_api,
        "probe_ollama",
        AsyncMock(return_value={"available": True, "models": ["llama3.2:3b"]}),
    )
    monkeypatch.setattr(
        models_api.router_admin_client,
        "alist_v1_qualified_models",
        AsyncMock(
            return_value=[
                {
                    "id": "ollama/qwen3-coder:480b",
                    "name": "Qwen3-Coder 480B (Ollama)",
                    "platform": "ollama",
                    "source": "router",
                },
                {
                    "id": "groq/llama-3.3-70b-versatile",
                    "name": "Llama 3.3 70B",
                    "platform": "groq",
                    "source": "router",
                },
            ]
        ),
    )
    monkeypatch.setattr(
        models_api.router_admin_client,
        "alist_admin_models",
        AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        models_api.router_admin_client,
        "aget_configured_keys_with_health",
        AsyncMock(
            return_value={
                "keys": [
                    {"id": 1, "platform": "groq", "capacity_status": "ready"},
                ],
                "cooldown_count": 0,
            }
        ),
    )

    resp = await models_api.list_models(refresh=True, ready_only=False, hide_invalid=False)
    by_id = {m["id"]: m for m in resp["models"]}

    local_m = by_id["ollama/llama3.2:3b"]
    assert local_m["platform"] == "local_ollama"
    assert local_m["source"] == "local_ollama"
    assert local_m["provider_label"] == "Local Ollama"
    assert local_m["execution_status"] == "ready"

    cloud_m = by_id["ollama/qwen3-coder:480b"]
    assert cloud_m["platform"] == "ollama"
    assert cloud_m["source"] == "router"
    assert cloud_m["provider_label"] == "Ollama Cloud"
    assert cloud_m["execution_status"] == "needs_key"

    # Ready-only filter excludes unconfigured Ollama Cloud while keeping Local Ollama & Groq
    ready_resp = await models_api.list_models(refresh=False, ready_only=True, hide_invalid=False)
    ready_ids = {m["id"] for m in ready_resp["models"]}
    assert "ollama/llama3.2:3b" in ready_ids
    assert "groq/llama-3.3-70b-versatile" in ready_ids
    assert "ollama/qwen3-coder:480b" not in ready_ids


@pytest.mark.asyncio
async def test_quick_model_avoids_reasoning_and_title_generator_sets_max_tokens_floor(monkeypatch):
    assert is_reasoning_model("groq/openai/gpt-oss-120b") is True
    assert is_reasoning_model("deepseek/deepseek-r1") is True
    assert is_reasoning_model("groq/llama-3.1-8b-instant") is False

    # Avoids reasoning model even when it appears first in available models
    monkeypatch.setattr(
        "app.services.llm.freellmapi_client.filter_configured_candidates",
        lambda models, **kwargs: list(models),
    )
    resolved = resolve_quick_model(
        available_models=[
            "groq/openai/gpt-oss-120b",
            "groq/llama-3.3-70b-versatile",
        ]
    )
    assert resolved["model"] == "groq/llama-3.3-70b-versatile"

    captured_payload: dict = {}

    async def _fake_chat(payload):
        captured_payload.update(payload)
        return (
            {"choices": [{"message": {"content": "Python Async Debugging"}}]},
            {},
        )

    monkeypatch.setattr(
        "app.services.chat.title_generator.freellmapi_client.is_under_rate_pressure",
        lambda: False,
    )
    monkeypatch.setattr(
        "app.services.chat.title_generator.freellmapi_client.achat_messages",
        _fake_chat,
    )

    title = await generate_title("Help me debug Python async timeouts")
    assert title == "Python Async Debugging"
    assert captured_payload["max_tokens"] >= 256


@pytest.mark.asyncio
async def test_events_sse_survives_keepalive_timeouts_without_closing(monkeypatch):
    broadcaster = EventBroadcaster()
    monkeypatch.setattr(events_api, "event_broadcaster", broadcaster)
    monkeypatch.setattr(events_api, "KEEPALIVE_INTERVAL_SECONDS", 0.02)

    class _FakeRequest:
        def __init__(self):
            self.disconnected = False

        async def is_disconnected(self) -> bool:
            return self.disconnected

    req = _FakeRequest()
    resp = await events_api.global_events_stream(req)  # type: ignore[arg-type]
    gen = resp.body_iterator

    # Initial connected comment
    chunk0 = await gen.__anext__()
    assert ": connected" in chunk0

    # Two consecutive keepalive timeouts must NOT terminate the stream
    ka1 = await gen.__anext__()
    ka2 = await gen.__anext__()
    assert ": keepalive" in ka1
    assert ": keepalive" in ka2

    # Publishing an event AFTER keepalive timeouts must still be delivered on the SAME stream
    broadcaster.publish("title_updated", {"conversation_id": "c1", "title": "Clean SSE Stream"})
    ev_chunk = await gen.__anext__()
    assert "event: title_updated" in ev_chunk
    assert "Clean SSE Stream" in ev_chunk

    req.disconnected = True
    await gen.aclose()
