from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.database.database import get_connection
from app.database.migrations.v013_fts5_search import migrate as migrate_v013
from app.main import app
from app.services.chat.agent_loop import (
    achat_messages_with_fallback,
    _stream_with_fallback,
)
from app.services.chat.conversation import (
    add_message,
    create_conversation,
    delete_conversation,
    update_message,
)
from app.services.export import sanitize_export_filename
from app.services.llm.freellmapi_client import FreeLLMAPIHTTPError, freellmapi_client
from app.services.mode_router import resolve_model_for_mode
from app.services.notebooks import create_notebook
from app.services.search import sanitize_fts5_query, search_messages


# ---------------------------------------------------------------------------
# Step 3: Migration v013 & SQLite FTS5 Cross-Chat Full-Text Search
# ---------------------------------------------------------------------------


def test_v013_fts5_schema_triggers_and_idempotent_backfill():
    conv = create_conversation(title="Quantum Notes")
    add_message(conv["id"], "auto", "user", "Explain entanglement and Bell inequalities.")

    conn = get_connection()
    try:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "messages_fts" in tables

        triggers = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            ).fetchall()
        }
        assert {
            "trg_messages_fts_insert",
            "trg_messages_fts_update",
            "trg_messages_fts_delete",
        }.issubset(triggers)

        # Re-running migration v013 must be idempotent and never duplicate rows
        migrate_v013(conn.cursor())
        conn.commit()
    finally:
        conn.close()

    results = search_messages("entanglement")
    assert len(results) == 1
    assert results[0]["conversation_id"] == conv["id"]
    assert "<mark>" in results[0]["snippet"]


def test_fts5_trigger_sync_insert_update_delete():
    conv = create_conversation(title="Trigger Sync Chat")
    msg_id = add_message(conv["id"], "auto", "user", "Original xylophone signal")

    assert len(search_messages("xylophone")) == 1

    # Update message content -> old term gone, new term indexed
    update_message(msg_id, "Updated marimba cadence")
    assert search_messages("xylophone") == []
    updated_hits = search_messages("marimba")
    assert len(updated_hits) == 1
    assert updated_hits[0]["message_id"] == msg_id

    # Delete conversation -> cascades / deletes messages and removes from FTS5
    delete_conversation(conv["id"])
    assert search_messages("marimba") == []


@pytest.mark.parametrize(
    "raw_query",
    [
        '"unclosed quote',
        "foo*bar*",
        "a-b-c",
        "site:example.com",
        "(alpha OR beta) AND NOT gamma",
        "NEAR/3 test",
        "^start $end",
        '""',
        "---",
        "***",
        "   ",
        "():;\"'-*",
    ],
)
def test_fts5_special_character_queries_never_error(raw_query: str):
    conv = create_conversation(title="Special Chars")
    add_message(conv["id"], "auto", "assistant", "Alpha beta gamma foo bar site example")

    # Must never raise sqlite3.OperationalError
    results = search_messages(raw_query)
    assert isinstance(results, list)

    # Pure punctuation queries yield empty sanitized string
    if raw_query.strip() in {'""', "---", "***", "", "():;\"'-*"}:
        assert sanitize_fts5_query(raw_query) == ""


def test_fts5_notebook_scoped_filtering_and_api_endpoint():
    nb1 = create_notebook(name="Physics", description="Physics study")
    nb2 = create_notebook(name="History", description="World history")

    c1 = create_conversation(title="Relativity Chat", notebook_id=nb1["id"])
    c2 = create_conversation(title="Ancient Chat", notebook_id=nb2["id"])
    c3 = create_conversation(title="Standalone Chat")

    add_message(c1["id"], "auto", "user", "Spacetime curvature photon geodesic")
    add_message(c2["id"], "auto", "user", "Historical photon optics in antiquity")
    add_message(c3["id"], "auto", "assistant", "Standalone photon mention")

    # Tool role messages should not clutter user search results
    add_message(c1["id"], "auto", "tool", '{"raw_tool_photon": true}', name="fs__read")

    client = TestClient(app)
    res_all = client.get("/api/search/messages", params={"q": "photon", "limit": 10})
    assert res_all.status_code == 200
    data_all = res_all.json()
    assert data_all["count"] == 3
    assert all(r["role"] in ("user", "assistant") for r in data_all["results"])

    res_nb1 = client.get(
        "/api/search/messages",
        params={"q": "photon", "notebook_id": nb1["id"]},
    )
    assert res_nb1.status_code == 200
    data_nb1 = res_nb1.json()
    assert data_nb1["count"] == 1
    assert data_nb1["results"][0]["conversation_id"] == c1["id"]
    assert data_nb1["results"][0]["notebook_id"] == nb1["id"]
    assert data_nb1["results"][0]["conversation_title"] == "Relativity Chat"


# ---------------------------------------------------------------------------
# Step 4: Mode-Aware Model Routing, Heavy/Escalate, and Graceful Fallback
# ---------------------------------------------------------------------------


def test_mode_aware_model_routing_defaults_and_overrides(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "model_routing_enabled", True)
    monkeypatch.setattr(settings, "model_route_general", "fast-a,fast-b,auto")
    monkeypatch.setattr(settings, "model_route_coding", "coder-a,coder-b,auto")
    monkeypatch.setattr(settings, "model_route_research", "research-a,auto")
    monkeypatch.setattr(settings, "model_route_tutor", "tutor-a,auto")
    monkeypatch.setattr(settings, "model_route_agent", "agent-a,coder-a,auto")
    monkeypatch.setattr(settings, "model_route_heavy", "heavy-pro,heavy-reasoner,auto")

    gen = resolve_model_for_mode("general")
    assert gen["tier"] == "general"
    assert gen["model"] == "fast-a"
    assert gen["candidates"] == ["fast-a", "fast-b", "auto"]
    assert gen["escalated"] is False

    cod = resolve_model_for_mode("coding")
    assert cod["tier"] == "coding"
    assert cod["model"] == "coder-a"
    assert cod["candidates"][-1] == "auto"

    agt = resolve_model_for_mode("general", agent_mode=True)
    assert agt["tier"] == "agent"
    assert agt["model"] == "agent-a"

    # Heavy / Escalate upgrades routing tier
    heavy = resolve_model_for_mode("general", escalate=True)
    assert heavy["tier"] == "heavy"
    assert heavy["model"] == "heavy-pro"
    assert heavy["escalated"] is True

    # Manual explicit model is strictly honored over mode and escalate
    manual = resolve_model_for_mode(
        "coding",
        explicit_model="custom/pinned-model",
        escalate=True,
        agent_mode=True,
    )
    assert manual["tier"] == "manual"
    assert manual["model"] == "custom/pinned-model"
    assert manual["candidates"] == ["custom/pinned-model", "auto"]

    # Availability filtering falls back cleanly to auto if preferred models missing
    avail_partial = resolve_model_for_mode("coding", available_models=["coder-b", "other"])
    assert avail_partial["model"] == "coder-b"
    assert avail_partial["candidates"] == ["coder-b", "auto"]

    avail_none = resolve_model_for_mode("coding", available_models=["unrelated-model"])
    assert avail_none["model"] == "auto"
    assert avail_none["candidates"] == ["auto"]


@pytest.mark.asyncio
async def test_stream_and_chat_graceful_model_fallback(monkeypatch: pytest.MonkeyPatch):
    attempted_stream: list[str] = []

    async def fake_stream(payload):
        model = payload["model"]
        attempted_stream.append(model)
        if model == "preferred-unavailable":
            raise FreeLLMAPIHTTPError(503, "model unavailable")
        if model == "preferred-stream-err":
            yield {"type": "error", "error": "rate limit"}
            return
        yield {"type": "meta", "routed_via": f"pool:{model}"}
        yield {"type": "delta", "content": "Hello from fallback!"}

    monkeypatch.setattr(freellmapi_client, "achat_stream_messages", fake_stream)

    collected = []
    async for used_model, chunk in _stream_with_fallback(
        {"model": "preferred-unavailable", "messages": [], "stream": True},
        ["preferred-unavailable", "preferred-stream-err", "auto"],
    ):
        collected.append((used_model, chunk))

    assert attempted_stream == ["preferred-unavailable", "preferred-stream-err", "auto"]
    assert collected[0] == ("auto", {"type": "meta", "routed_via": "pool:auto"})
    assert collected[1] == ("auto", {"type": "delta", "content": "Hello from fallback!"})

    # Non-streaming fallback
    attempted_chat: list[str] = []

    async def fake_chat(payload):
        model = payload["model"]
        attempted_chat.append(model)
        if model != "auto":
            raise FreeLLMAPIHTTPError(429, "quota exhausted")
        return {"choices": [{"message": {"content": "ok"}}]}, "pool:auto"

    monkeypatch.setattr(freellmapi_client, "achat_messages", fake_chat)
    data, routed = await achat_messages_with_fallback(
        {"model": "heavy-pro", "messages": []},
        ["heavy-pro", "auto"],
    )
    assert attempted_chat == ["heavy-pro", "auto"]
    assert routed == "pool:auto"
    assert data["choices"][0]["message"]["content"] == "ok"


# ---------------------------------------------------------------------------
# Step 5: One-Click Markdown & PDF Export + Filename Sanitization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw_title,ext,forbidden_substrings",
    [
        ("../../etc/passwd", "md", ["..", "/", "\\"]),
        ("..\\..\\evil.txt", "pdf", ["..", "/", "\\"]),
        ('C:\\Windows\\System32\\bad:file*?"<>|', "md", [":", "*", "?", '"', "<", ">", "|", "\\"]),
        ("CON", "md", []),
        ("NUL", "pdf", []),
        ("   ", "md", []),
    ],
)
def test_export_filename_sanitization(
    raw_title: str,
    ext: str,
    forbidden_substrings: list[str],
):
    safe = sanitize_export_filename(raw_title, ext)
    assert safe.endswith(f".{ext}")
    for bad in forbidden_substrings:
        assert bad not in safe
    stem = safe[: -(len(ext) + 1)]
    assert stem
    assert stem.upper() not in {"CON", "PRN", "AUX", "NUL", "COM1", "LPT1"}


def test_conversation_and_notebook_markdown_and_pdf_export_endpoints():
    nb = create_notebook(
        name="AI Architecture: 2026/Q4",
        description="System design notes",
        instructions="Always cite trade-offs clearly.",
    )
    conv = create_conversation(title="SQLite FTS5 & Routing?", notebook_id=nb["id"])
    add_message(conv["id"], "coding", "user", "How does FTS5 BM25 ranking work?")
    add_message(
        conv["id"],
        "coding",
        "assistant",
        "FTS5 uses BM25 scoring.\n\n```sql\nSELECT bm25(messages_fts) FROM messages_fts;\n```\n\nمرحبا بالعالم",
        routed_via="groq/llama-3.3-70b-versatile",
    )

    client = TestClient(app)

    # Chat Markdown export
    r_chat_md = client.get(f"/api/conversations/{conv['id']}/export", params={"format": "md"})
    assert r_chat_md.status_code == 200
    assert "text/markdown" in r_chat_md.headers["content-type"]
    assert 'filename="SQLite-FTS5-&-Routing.md"' in r_chat_md.headers["content-disposition"]
    assert "# SQLite FTS5 & Routing?" in r_chat_md.text
    assert "How does FTS5 BM25 ranking work?" in r_chat_md.text
    assert "via groq/llama-3.3-70b-versatile" in r_chat_md.text

    # Chat print-ready HTML export (M1.3 -> M5 WebView2 PrintToPdf bridge)
    r_chat_pdf = client.get(f"/api/conversations/{conv['id']}/export", params={"format": "pdf"})
    assert r_chat_pdf.status_code == 200
    assert "text/html" in r_chat_pdf.headers["content-type"]
    assert r_chat_pdf.headers.get("x-opensolen-export-bridge") == "print-html-m5-webview2"
    assert "<!DOCTYPE html>" in r_chat_pdf.text
    assert "@page" in r_chat_pdf.text
    assert "unicode-bidi: plaintext" in r_chat_pdf.text
    assert 'dir="ltr"' in r_chat_pdf.text
    assert "مرحبا بالعالم" in r_chat_pdf.text

    # Notebook Markdown export
    r_nb_md = client.get(f"/api/notebooks/{nb['id']}/export", params={"format": "md"})
    assert r_nb_md.status_code == 200
    assert "# AI Architecture: 2026/Q4" in r_nb_md.text
    assert "## Custom Instructions" in r_nb_md.text
    assert "Always cite trade-offs clearly." in r_nb_md.text
    assert "## Attached Files" in r_nb_md.text
    assert "### SQLite FTS5 & Routing?" in r_nb_md.text

    # Notebook print-ready HTML export (M1.3 -> M5 WebView2 PrintToPdf bridge)
    r_nb_pdf = client.get(f"/api/notebooks/{nb['id']}/export", params={"format": "pdf"})
    assert r_nb_pdf.status_code == 200
    assert "text/html" in r_nb_pdf.headers["content-type"]
    assert r_nb_pdf.headers.get("x-opensolen-export-bridge") == "print-html-m5-webview2"
    assert "<!DOCTYPE html>" in r_nb_pdf.text
    assert "AI Architecture: 2026/Q4" in r_nb_pdf.text
    assert "Always cite trade-offs clearly." in r_nb_pdf.text
