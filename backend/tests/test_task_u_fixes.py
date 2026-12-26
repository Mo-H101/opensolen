"""Permanent regression tests for Task U backend fixes:
1. Search query conversational lead-in stripping & dictionary/NGO noise filtering.
2. LM Studio (/api/v0/models loaded-first + embedding filter) & Ollama model merging into GET /api/models.
3. Direct offline routing of lmstudio/* and ollama/* to :1234/v1 and :11434/v1.
"""

from __future__ import annotations

import json
import httpx
import pytest

from app.api import models as models_api
from app.services.llm.freellmapi_client import FreeLLMAPIClient
from app.services.onboarding import probe_lmstudio
from app.services.research import (
    _filter_mismatched_weather_results,
    _is_dictionary_noise_result,
    _sanitize_search_query,
)


def _https(host: str, path: str = "") -> str:
    return "https" + "://" + host + path


def test_sanitize_search_query_strips_conversational_lead_ins_and_plus():
    cleaned = _sanitize_search_query("Give me the NYC weather + 3-day forecast")
    assert cleaned == "NYC weather 3-day forecast"

    assert _sanitize_search_query("Tell me the Tokyo weather forecast") == "Tokyo weather forecast"
    assert _sanitize_search_query("Can you find latest Python 3.13 release notes") == "latest Python 3.13 release notes"
    assert _sanitize_search_query("What's the Boston 5-day weather forecast?") == "Boston 5-day weather forecast"


def test_dictionary_and_ngo_noise_rejected_for_weather_queries():
    query = "NYC weather 3-day forecast"
    noise_items = [
        {
            "url": _https("www.merriam-webster.com", "/dictionary/give"),
            "domain": "merriam-webster.com",
            "title": "Give Definition & Meaning - Merriam-Webster",
            "snippet": "The meaning of GIVE is to make a present of.",
        },
        {
            "url": _https("www.dictionary.com", "/browse/give"),
            "domain": "dictionary.com",
            "title": "GIVE Definition & Meaning | Dictionary.com",
            "snippet": "Give definition...",
        },
        {
            "url": _https("www.vocabulary.com", "/dictionary/forecast"),
            "domain": "vocabulary.com",
            "title": "Forecast - Definition",
            "snippet": "A prediction about how something will develop.",
        },
        {
            "url": _https("www.givevolunteers.org", "/trips"),
            "domain": "givevolunteers.org",
            "title": "GIVE Volunteers — Travel Abroad",
            "snippet": "Volunteer trips around the world.",
        },
    ]
    for item in noise_items:
        assert _is_dictionary_noise_result(item, query) is True

    valid_weather = {
        "url": _https("weather.com", "/weather/today/l/New+York+NY"),
        "domain": "weather.com",
        "title": "New York, NY Weather Forecast",
        "snippet": "NYC 3-day forecast: 54F partly cloudy.",
    }
    assert _is_dictionary_noise_result(valid_weather, query) is False

    kept = _filter_mismatched_weather_results([*noise_items, valid_weather], "NYC")
    assert len(kept) == 1
    assert kept[0]["domain"] == "weather.com"


@pytest.mark.asyncio
async def test_probe_lmstudio_filters_embeddings_and_sorts_loaded_first():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v0/models":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"id": "text-embedding-nomic-embed-text-v1.5", "type": "embeddings", "state": "loaded"},
                        {"id": "meta-llama-3.1-8b-instruct", "type": "llm", "state": "not-loaded"},
                        {"id": "qwen/qwen3.5-4b", "type": "llm", "state": "loaded"},
                        {"id": "bge-small-en-v1.5", "type": "llm", "state": "not-loaded"},
                    ]
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        res = await probe_lmstudio(http_client=client)

    assert res["available"] is True
    assert res["models"] == ["qwen/qwen3.5-4b", "meta-llama-3.1-8b-instruct"]
    assert res["model_details"][0]["id"] == "qwen/qwen3.5-4b"
    assert res["model_details"][0]["loaded"] is True
    assert res["model_details"][1]["loaded"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda req: httpx.ConnectError("Connection refused", request=req),
        lambda req: httpx.ReadTimeout("Timed out", request=req),
        lambda _req: OSError("Network unreachable"),
    ],
    ids=["connect_error", "timeout_exception", "os_error"],
)
async def test_probe_lmstudio_short_circuits_on_connection_or_timeout_errors(exc_factory):
    call_count = 0
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        seen_paths.append(request.url.path)
        raise exc_factory(request)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        res = await probe_lmstudio(http_client=client)

    assert res["available"] is False
    assert res["models"] == []
    assert call_count == 1
    assert seen_paths == ["/api/v0/models"]


@pytest.mark.asyncio
@pytest.mark.parametrize("v0_response", [httpx.Response(404), httpx.Response(200, text="<html>old</html>")])
async def test_probe_lmstudio_falls_back_to_v1_when_v0_unsupported(v0_response):
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_paths.append(request.url.path)
        if request.url.path == "/api/v0/models":
            return v0_response
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "qwen/qwen3.5-4b"}]})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        res = await probe_lmstudio(http_client=client)

    assert res["available"] is True
    assert res["models"] == ["qwen/qwen3.5-4b"]
    assert seen_paths == ["/api/v0/models", "/v1/models"]


@pytest.mark.asyncio
async def test_list_models_merges_lmstudio_and_ollama_and_supports_refresh(monkeypatch):
    models_api.reset_local_models_cache()

    async def fake_lmstudio(timeout: float = 1.5):
        return {
            "available": True,
            "models": ["qwen/qwen3.5-4b"],
            "model_details": [{"id": "qwen/qwen3.5-4b", "loaded": True, "state": "loaded", "type": "llm"}],
            "base_url": "http://127.0.0.1:1234/v1",
        }

    async def fake_ollama(timeout: float = 1.5):
        return {
            "available": True,
            "models": ["llama3.2:latest"],
            "base_url": "http://127.0.0.1:11434",
        }

    async def fake_router_models():
        return [{"id": "llama-3.3-70b-versatile", "owned_by": "groq"}]

    monkeypatch.setattr(models_api, "probe_lmstudio", fake_lmstudio)
    monkeypatch.setattr(models_api, "probe_ollama", fake_ollama)
    monkeypatch.setattr(models_api.freellmapi_client, "alist_models", fake_router_models)

    resp = await models_api.list_models(refresh=True)
    ids = [m["id"] for m in resp["models"]]
    assert ids[0] == "auto"
    assert "lmstudio/qwen/qwen3.5-4b" in ids
    assert "ollama/llama3.2:latest" in ids
    assert "llama-3.3-70b-versatile" in ids

    lm_entry = next(m for m in resp["models"] if m["id"] == "lmstudio/qwen/qwen3.5-4b")
    assert lm_entry["name"] == "qwen/qwen3.5-4b"
    assert lm_entry["provider"] == "lmstudio"
    assert lm_entry["provider_label"] == "LM Studio (Local)"
    assert lm_entry["loaded"] is True

    ol_entry = next(m for m in resp["models"] if m["id"] == "ollama/llama3.2:latest")
    assert ol_entry["name"] == "llama3.2:latest"
    assert ol_entry["provider"] == "ollama"
    assert ol_entry["provider_label"] == "Ollama (Local)"


@pytest.mark.asyncio
async def test_freellmapi_client_routes_lmstudio_and_ollama_directly_offline():
    captured_requests: list[tuple[str, dict, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append((str(request.url), body, request.headers.get("authorization", "")))
        if body.get("stream"):
            sse = (
                'data: {"id":"chatcmpl-1","choices":[{"delta":{"content":"Hello from local!"}}]}\n\n'
                "data: [DONE]\n\n"
            )
            return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-local",
                "choices": [{"message": {"role": "assistant", "content": "OK local"}}],
            },
        )

    client = FreeLLMAPIClient()
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        # 1. Non-streaming LM Studio
        data, routed_via = await client.achat_messages(
            {"model": "lmstudio/qwen/qwen3.5-4b", "messages": [{"role": "user", "content": "hi"}]}
        )
        assert routed_via == "lmstudio-local"
        assert data["choices"][0]["message"]["content"] == "OK local"
        assert captured_requests[-1][0] == "http://127.0.0.1:1234/v1/chat/completions"
        assert captured_requests[-1][1]["model"] == "qwen/qwen3.5-4b"
        assert captured_requests[-1][2] == "Bearer local"

        # 2. Streaming Ollama
        chunks = []
        async for evt in client.achat_stream_messages(
            {"model": "ollama/llama3.2:latest", "messages": [{"role": "user", "content": "hi"}]}
        ):
            chunks.append(evt)
        assert any(e.get("type") == "meta" and e.get("routed_via") == "ollama-local" for e in chunks)
        assert any(e.get("type") == "delta" and e.get("content") == "Hello from local!" for e in chunks)
        assert captured_requests[-1][0] == "http://127.0.0.1:11434/v1/chat/completions"
        assert captured_requests[-1][1]["model"] == "llama3.2:latest"
        assert captured_requests[-1][2] == "Bearer local"
    finally:
        await client.aclose()
