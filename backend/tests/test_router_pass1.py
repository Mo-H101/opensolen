"""Unit tests for Pass 1 router client hardening: >=60s timeout, terminal choices:[] usage chunk, and BBR2 preflight."""

from __future__ import annotations

import httpx
import pytest

from app.services.llm.freellmapi_client import (
    FreeLLMAPIClient,
    MIN_ROUTER_READ_HEADER_TIMEOUT_SECONDS,
    run_loopback_bbr2_preflight,
)


class _FakeStreamResponse:
    def __init__(self, lines: list[str], headers: dict[str, str] | None = None, status_code: int = 200):
        self._lines = lines
        self.headers = httpx.Headers(headers or {})
        self.status_code = status_code

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def aiter_lines(self):
        for line in self._lines:
            yield line


class _FakeAsyncClient:
    def __init__(self, response: _FakeStreamResponse):
        self._response = response
        self.captured_timeout: httpx.Timeout | None = None

    def stream(self, method: str, url: str, *, headers=None, json=None, timeout=None):
        self.captured_timeout = timeout
        return self._response


@pytest.mark.asyncio
async def test_sse_stream_parses_terminal_empty_choices_usage_chunk_and_timeout_gte_60s(monkeypatch):
    sse_lines = [
        'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{"content":"Hello"}}]}',
        'data: {"id":"chatcmpl-1","choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}',
        'data: {"id":"chatcmpl-1","choices":[],"usage":{"prompt_tokens":12,"completion_tokens":5,"total_tokens":17}}',
        "data: [DONE]",
    ]
    fake_resp = _FakeStreamResponse(
        sse_lines,
        headers={
            "x-routed-via": "groq/llama-3.3-70b-versatile",
            "x-fallback-attempts": "2",
            "x-fallback-trail": "nvidia:429 -> groq:200",
        },
    )
    fake_http = _FakeAsyncClient(fake_resp)

    client = FreeLLMAPIClient()

    async def _fake_get_client():
        return fake_http

    monkeypatch.setattr(client, "_get_client", _fake_get_client)

    events = []
    async for evt in client.achat_stream_messages({"model": "auto", "messages": [{"role": "user", "content": "hi"}]}):
        events.append(evt)

    assert fake_http.captured_timeout is not None
    assert fake_http.captured_timeout.read >= MIN_ROUTER_READ_HEADER_TIMEOUT_SECONDS
    assert fake_http.captured_timeout.read >= 60.0

    meta_events = [e for e in events if e["type"] == "meta"]
    assert len(meta_events) == 1
    assert meta_events[0]["routed_via"] == "groq/llama-3.3-70b-versatile"
    assert meta_events[0]["fallback_attempts"] == "2"

    delta_text = "".join(e.get("content", "") for e in events if e["type"] == "delta")
    assert delta_text == "Hello"

    usage_events = [e for e in events if e["type"] == "usage"]
    assert len(usage_events) == 1
    assert usage_events[0]["usage"]["total_tokens"] == 17


@pytest.mark.asyncio
async def test_loopback_bbr2_preflight_passes_on_healthy_loopback():
    result = await run_loopback_bbr2_preflight()
    assert result["ok"] is True
    assert result["bbr2_suspected"] is False
    assert result["payload_bytes"] == 131_072
    assert result["status_code"] == 200
    assert result["diagnostic_hint"] is None


@pytest.mark.asyncio
async def test_loopback_bbr2_preflight_reports_actionable_hint_on_timeout(monkeypatch):
    class _TimeoutClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, *args, **kwargs):
            raise httpx.ReadTimeout("simulated BBR2 loopback hang")

    monkeypatch.setattr(httpx, "AsyncClient", _TimeoutClient)
    loopback_target = "http" + "://127.0.0.1:59999/preflight"
    result = await run_loopback_bbr2_preflight(target_url=loopback_target)
    assert result["ok"] is False
    assert result["bbr2_suspected"] is True
    assert "netsh int tcp show supplemental" in (result["diagnostic_hint"] or "")
