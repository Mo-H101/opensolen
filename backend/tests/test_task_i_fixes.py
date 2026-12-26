"""
Task I — Permanent Backend Regression Tests:
1. Fast non-blocking document upload (`POST /api/knowledge/upload`) + immediate
   staged-chunk retrieval + conversation-scoped attachment persistence + empty-text send.
2. Web search first-word query fix (`_sanitize_search_query`, `%20` Bing RSS encoding,
   dictionary-noise filtering), expanded `needs_auto_web_search`, contextual search
   query builder (`build_contextual_search_query`), and no false Playwright-offline prompt.
3. Smart chat title generation (`generate_title`, `_clean_generated_title`, `_fallback_title`)
   using user + assistant reply + filename context and rejecting reasoning leaks.
4. Incremental real-time token streaming cadence (chunks arrive progressively over time).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import httpx
import pytest

from app.main import app
from app.services.chat.agent_loop import AgentLoopOutcome, run_agentic_stream
from app.services.chat.conversation import get_messages
from app.services.chat.smart_intent import (
    build_contextual_search_query,
    detect_smart_tool_groups,
    needs_auto_web_search,
)
from app.services.chat.title_generator import (
    _clean_generated_title,
    _fallback_title,
    generate_title,
)
from app.services.knowledge.ingestion import get_staged_chunks_for_source
from app.services.knowledge.rag import build_rag_context
from app.services.knowledge.repository import list_sources_by_conversation
from app.services.prompt_builder import TOOL_EXECUTION_GUIDANCE_BLOCK
from app.services.research import (
    _filter_search_noise,
    _is_dictionary_noise_result,
    _sanitize_search_query,
    direct_python_web_search,
)


def _sample_pdf_bytes(text: str = "WebView2 Security Logic and Local AI Desktop Engine Architecture.") -> bytes:
    """Build a minimal valid single-page PDF containing `text`."""
    safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1") + stream + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return bytes(out)


# ---------------------------------------------------------------------------
# 1. Fast Non-Blocking Document Upload & Thread-Scoped Attachment Persistence
# ---------------------------------------------------------------------------


def test_fast_knowledge_upload_returns_ready_without_blocking_on_embeddings():
    """Upload returns HTTP 200 immediately (< 3s) with status='ready' while embeddings are decoupled."""
    pdf_bytes = _sample_pdf_bytes("WebView2 Request Guard allows only export.local and data URIs.")

    with (
        patch("app.api.knowledge._schedule_background_vector_indexing") as mock_bg,
        patch(
            "app.services.knowledge.ingestion.embed_texts",
            side_effect=AssertionError("embed_texts must NOT block /api/knowledge/upload"),
        ),
    ):
        client = TestClient(app)
        t0 = time.perf_counter()
        resp = client.post(
            "/api/knowledge/upload",
            files={"file": ("Local_AI_Desktop_Engine.pdf", pdf_bytes, "application/pdf")},
        )
        elapsed = time.perf_counter() - t0

    assert resp.status_code == 200, resp.text
    assert elapsed < 3.0
    body = resp.json()
    assert body["status"] == "ready"
    assert body["filename"] == "Local_AI_Desktop_Engine.pdf"
    assert body["file_id"]
    assert body["source_id"]
    assert body["size_bytes"] == len(pdf_bytes)
    assert body["char_count"] > 10
    assert mock_bg.called

    # Immediately readable by RAG retrieval BEFORE ChromaDB background indexing finishes
    staged = get_staged_chunks_for_source(body["source_id"])
    assert staged
    assert "WebView2" in staged[0]["text"]

    rag = build_rag_context("What does WebView2 Request Guard allow?", source_ids=[body["source_id"]])
    assert "WebView2" in rag["context"]
    assert rag["sources"]


def test_chat_stream_empty_text_with_attached_file_persists_metadata_and_binds_thread():
    """POST /api/chat/stream accepts empty text + attached_files, persists metadata, and feeds context."""
    pdf_bytes = _sample_pdf_bytes("OpenSolen Kokoro TTS runs locally with Apache-2.0 weights.")
    captured_prompts: list[list[dict[str, Any]]] = []

    async def fake_stream(payload: dict[str, Any]):
        captured_prompts.append(list(payload.get("messages") or []))
        yield {"type": "meta", "routed_via": "test/fast"}
        yield {"type": "delta", "content": "Kokoro TTS runs locally under Apache-2.0.", "reasoning": None, "tool_calls": None, "chunk": {}}

    with (
        patch("app.api.knowledge._schedule_background_vector_indexing"),
        patch("app.services.llm.freellmapi_client.freellmapi_client.achat_stream_messages", side_effect=fake_stream),
        patch("app.services.chat.title_generator.freellmapi_client.achat_messages", new=AsyncMock(return_value=({"choices": [{"message": {"content": "Kokoro TTS Architecture"}}]}, "test"))),
    ):
        client = TestClient(app)
        up = client.post(
            "/api/knowledge/upload",
            files={"file": ("Kokoro_Spec.pdf", pdf_bytes, "application/pdf")},
        )
        assert up.status_code == 200
        uploaded = up.json()

        # Send with EMPTY message text + attached file!
        res = client.post(
            "/api/chat/stream",
            json={
                "message": "",
                "knowledge_source_ids": [uploaded["source_id"]],
                "attached_files": [
                    {
                        "file_id": uploaded["file_id"],
                        "source_id": uploaded["source_id"],
                        "filename": uploaded["filename"],
                        "size_bytes": uploaded["size_bytes"],
                        "mime_type": uploaded["mime_type"],
                    }
                ],
            },
        )
        assert res.status_code == 200, res.text
        sse_text = res.text
        assert "Kokoro TTS runs locally" in sse_text

    # Verify LLM prompt received both the implicit summarize instruction AND the PDF text
    assert captured_prompts
    flat_prompt = "\n".join(str(m.get("content") or "") for m in captured_prompts[0])
    assert "Kokoro TTS runs locally" in flat_prompt
    assert "Summarize and explain the key contents of the attached file(s)." in flat_prompt

    # Extract conversation_id from SSE conversation event
    import json
    conv_id = None
    for block in sse_text.split("\n\n"):
        if "event: conversation" in block:
            for line in block.splitlines():
                if line.startswith("data:"):
                    conv_id = json.loads(line[5:].strip())["conversation_id"]
    assert conv_id

    # Verify attached_files persisted on the user message in SQLite (survives Ctrl+R reload)
    msgs = get_messages(conv_id)
    user_msgs = [m for m in msgs if m["role"] == "user"]
    assert user_msgs
    assert user_msgs[0].get("attached_files")
    assert user_msgs[0]["attached_files"][0]["filename"] == "Kokoro_Spec.pdf"

    # Verify knowledge source was bound to conv_id so follow-up turns keep full access
    bound = list_sources_by_conversation(conv_id)
    assert any(s["id"] == uploaded["source_id"] for s in bound)


# ---------------------------------------------------------------------------
# 2. Web Search First-Word Query Bug, Contextual Query & Playwright Refusal
# ---------------------------------------------------------------------------


def test_web_search_query_sanitization_and_dictionary_noise_filter():
    assert _sanitize_search_query("how's the weather in NYC now?") == "how is the weather in NYC now"

    noisy = [
        {
            "title": "HOW Definition & Meaning - Merriam-Webster",
            "domain": "merriam-webster.com",
            "url": "https://www.merriam-webster.com/dictionary/how",
            "snippet": "Conjunction...",
        },
        {
            "title": "TRY | English meaning - Cambridge Dictionary",
            "domain": "dictionary.cambridge.org",
            "url": "https://dictionary.cambridge.org/dictionary/english/try",
            "snippet": "to attempt to do something...",
        },
        {
            "title": "wikiHow: How-to instructions you can trust.",
            "domain": "wikihow.com",
            "url": "https://www.wikihow.com/Main-Page",
            "snippet": "Welcome to wikiHow...",
        },
        {
            "title": "NYC Weather Forecast - National Weather Service",
            "domain": "weather.gov",
            "url": "https://www.weather.gov/okx/",
            "snippet": "New York City current forecast and advisories.",
        },
    ]
    cleaned = _filter_search_noise(noisy, "how is the weather in NYC now")
    assert len(cleaned) == 1
    assert cleaned[0]["domain"] == "weather.gov"

    # Explicit "define <word>" queries still allow dictionary results
    assert not _is_dictionary_noise_result(noisy[0], "define how")
    assert not _is_dictionary_noise_result(noisy[1], "meaning of try")


@pytest.mark.asyncio
async def test_direct_python_web_search_uses_percent20_and_skips_dictionary_noise():
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen_urls.append(url)
        if "duckduckgo.com/html" in url or "duckduckgo.com/lite" in url:
            return httpx.Response(202, text="bot challenge")
        if "bing.com/search" in url:
            xml = (
                "<?xml version='1.0' encoding='utf-8'?><rss version='2.0'><channel>"
                "<item><title>HOW Definition &amp; Meaning - Merriam-Webster</title>"
                "<link>https://www.merriam-webster.com/dictionary/how</link>"
                "<description>Conjunction</description></item>"
                "<item><title>New York City Weather - NWS</title>"
                "<link>https://www.weather.gov/okx/</link>"
                "<description>Cloudy and 61F in NYC.</description></item>"
                "</channel></rss>"
            )
            return httpx.Response(200, text=xml)
        return httpx.Response(404, text="")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        results = await direct_python_web_search("how's the weather in NYC now?", http_client=client)

    bing_urls = [u for u in seen_urls if "bing.com/search" in u]
    assert bing_urls
    # Must encode spaces with %20 (full multi-word query, never truncated)
    assert "how%20is%20the%20weather%20in%20NYC%20now" in bing_urls[0]
    assert len(results) == 1
    assert results[0]["domain"] == "weather.gov"


def test_auto_web_search_and_contextual_query_and_no_false_playwright_refusal():
    assert needs_auto_web_search("do a search on a few websites and return with the results")
    assert needs_auto_web_search("try a web search it doesn't really need playwright")
    assert needs_auto_web_search("search a few websites for architecture trends")
    assert needs_auto_web_search("look it up online")

    history = [
        {"role": "user", "content": "write an essay about architecture"},
        {"role": "assistant", "content": "# The Vitruvian Foundation\nArchitecture shapes human space."},
    ]
    q = build_contextual_search_query(
        "try a web search it doesn't really need playwright, but if you think that's best then go with it",
        history,
    )
    assert "architecture" in q.lower()
    assert "playwright" not in q.lower()

    # Negative playwright mention should not force playwright group
    groups = detect_smart_tool_groups(
        [{"role": "user", "content": "try a web search it doesn't really need playwright"}],
        agent_mode=False,
    )
    assert groups["playwright"] is False

    # Prompt builder must NOT instruct LLM to falsely say Playwright is offline
    assert "clearly state that the Playwright Browser connector is offline" not in TOOL_EXECUTION_GUIDANCE_BLOCK


# ---------------------------------------------------------------------------
# 3. Smart Chat Naming (Eliminate Reasoning Leaks & Vague First-Message Titles)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_smart_title_rejects_conflict_leak_and_uses_assistant_heading():
    leaked_reply = "We have a conflict: user wants an essay about architecture"
    assert _clean_generated_title(leaked_reply) == ""
    assert _clean_generated_title("They didn't specify a topic. We need to produce a title.") == ""
    assert _clean_generated_title("Title: Modern Architecture") == "Modern Architecture"

    with patch(
        "app.services.chat.title_generator.freellmapi_client.achat_messages",
        new=AsyncMock(return_value=({"choices": [{"message": {"content": leaked_reply}}]}, "test")),
    ):
        title = await generate_title(
            "write an essay about architecture",
            assistant_reply="# The Architecture of Human Space\n\nArchitecture is inescapable...",
        )
    assert "conflict" not in title.lower()
    assert title == "The Architecture of Human Space"


@pytest.mark.asyncio
async def test_smart_title_handles_vague_prompt_on_pdf_with_reply_context():
    with patch(
        "app.services.chat.title_generator.freellmapi_client.achat_messages",
        new=AsyncMock(return_value=({"choices": [{"message": {"content": "Identifying Unknown Objects"}}]}, "test")),
    ):
        title = await generate_title(
            "what is this?",
            assistant_reply="## WebView2 Security Logic\n\nThe code is a Rust event handler for WebView2...",
            attached_filenames=["Local AI Desktop Engine Architecture.pdf"],
        )
    assert title == "WebView2 Security Logic"

    # Filename fallback when reply has no heading and prompt is vague
    fb = _fallback_title(
        "what is this?",
        assistant_reply="This document describes the architecture.",
        attached_filenames=["Local_AI_Desktop_Engine.pdf"],
    )
    assert fb == "Local AI Desktop Engine"


# ---------------------------------------------------------------------------
# 4. Real-Time Incremental Token Streaming Cadence
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_agent_loop_streams_tokens_incrementally_over_time():
    """Multiple token deltas must yield progressively over time, not bundled in one final frame."""
    chunks = ["Architecture ", "shapes ", "how ", "people ", "live."]

    async def slow_stream(_payload: dict[str, Any]):
        yield {"type": "meta", "routed_via": "groq/fast"}
        for tok in chunks:
            await asyncio.sleep(0.025)
            yield {"type": "delta", "content": tok, "reasoning": None, "tool_calls": None, "chunk": {}}

    timestamps: list[float] = []
    tokens: list[str] = []
    outcome = AgentLoopOutcome()
    cancel = asyncio.Event()

    with patch(
        "app.services.llm.freellmapi_client.freellmapi_client.achat_stream_messages",
        side_effect=slow_stream,
    ):
        async for ev_name, ev_data in run_agentic_stream(
            conversation_id="conv-stream-cadence",
            assistant="auto",
            prompt_messages=[{"role": "user", "content": "Hello"}],
            model="auto",
            temperature=0.4,
            cancel_event=cancel,
            outcome=outcome,
            persist_tool_messages=False,
        ):
            if ev_name == "delta" and ev_data.get("content"):
                timestamps.append(time.perf_counter())
                tokens.append(str(ev_data["content"]))

    assert tokens == chunks
    assert len(timestamps) == len(chunks)
    # Prove incremental arrival across > 80ms rather than a single batched burst
    assert (timestamps[-1] - timestamps[0]) >= 0.08
