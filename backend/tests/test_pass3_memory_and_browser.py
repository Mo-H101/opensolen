from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.database.migrations.manager import LATEST_DATABASE_VERSION, migrate
from app.main import app
from app.services.chat.browser_state_store import (
    MAX_BROWSER_HISTORY_ENTRIES,
    get_conversation_browser_state,
    is_valid_browser_url,
    record_navigation,
    save_conversation_browser_state,
)
from app.services.chat.conversation import create_conversation
from app.services.chat.smart_intent import detect_smart_tool_groups, needs_live_browser
from app.services.personal_intelligence import (
    PersonalIntelligenceStore,
    _is_one_off_task_instruction,
)
from app.services.prompt_builder import build_messages


# ---------------------------------------------------------------------------
# 1. Memory-to-Tool Hijacking Defenses & Personal Intelligence Hardening
# ---------------------------------------------------------------------------


def test_one_off_task_instruction_rejects_amazon_and_preserves_valid_preferences() -> None:
    polluted_cases = [
        'Open Amazon in the browser, navigate the main page, open the search bar, and search for "iphone 18 pro"',
        "I just said open amazon and look up iphone 18 pro",
        "Go to https://www.amazon.com and check price of MacBook Air",
        "Click on the buy button and add to cart",
        "Run command npm run build in C:\\Users\\dev\\repo",
        "Download the installer from github.com",
    ]
    for bad in polluted_cases:
        assert _is_one_off_task_instruction(bad), f"Expected one-off rejection for: {bad}"

    valid_preferences = [
        "Do not provide screenshots unless explicitly requested.",
        "Keep answers concise with bullet points first.",
        "Respond in Persian when I write in Persian.",
        "Always use pytest instead of unittest for Python tests.",
    ]
    for good in valid_preferences:
        assert not _is_one_off_task_instruction(good), f"Unexpected rejection for valid directive: {good}"


def test_startup_scrubber_retires_legacy_amazon_directive_and_preserves_valid_rows(tmp_path: Path) -> None:
    db_path = tmp_path / "personal_memory.db"
    memories_dir = tmp_path / "memories"

    # Pre-seed a legacy personal_memory.db with a polluted active workflow directive
    # alongside a valid directive and a valid identity fact.
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE pi_facts (
            id TEXT PRIMARY KEY,
            category TEXT NOT NULL,
            entity_key TEXT NOT NULL,
            statement TEXT NOT NULL,
            scope TEXT NOT NULL DEFAULT 'global',
            workspace_id TEXT,
            provenance TEXT NOT NULL DEFAULT 'user_declared',
            trust_tier INTEGER NOT NULL DEFAULT 2,
            confidence REAL NOT NULL DEFAULT 1.0,
            evidence_quote TEXT NOT NULL DEFAULT '',
            temporal_anchor TEXT,
            expires_at TEXT,
            is_pinned INTEGER NOT NULL DEFAULT 0,
            importance REAL NOT NULL DEFAULT 0.6,
            reinforcement_count INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'active',
            valid_until TEXT,
            superseded_by TEXT,
            source_conversation_id TEXT,
            embedding BLOB,
            created_at TEXT NOT NULL,
            last_confirmed_at TEXT NOT NULL
        );
        CREATE TABLE pi_directives (
            id TEXT PRIMARY KEY,
            target_persona TEXT NOT NULL DEFAULT 'global',
            dimension TEXT NOT NULL DEFAULT 'workflow',
            rule TEXT NOT NULL,
            trigger_condition TEXT NOT NULL DEFAULT '',
            signal_type TEXT NOT NULL DEFAULT 'explicit_request',
            provenance TEXT NOT NULL DEFAULT 'user_declared',
            confidence REAL NOT NULL DEFAULT 1.0,
            evidence_quote TEXT NOT NULL DEFAULT '',
            reinforcement_count INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'active',
            valid_until TEXT,
            superseded_by TEXT,
            source_conversation_id TEXT,
            created_at TEXT NOT NULL,
            last_confirmed_at TEXT NOT NULL
        );
        INSERT INTO pi_facts (
            id, category, entity_key, statement, is_pinned, status, created_at, last_confirmed_at
        ) VALUES (
            'fact_mohammad', 'identity', 'user.name', 'User''s name is Mohammad.', 1, 'active',
            '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
        );
        INSERT INTO pi_directives (
            id, target_persona, dimension, rule, status, created_at, last_confirmed_at
        ) VALUES (
            'dir_polluted_amazon', 'general', 'workflow',
            'Open Amazon in the browser, navigate the main page, open the search bar, and search for "iphone 18 pro"',
            'active', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
        );
        INSERT INTO pi_directives (
            id, target_persona, dimension, rule, status, created_at, last_confirmed_at
        ) VALUES (
            'dir_valid_screenshots', 'general', 'avoidance',
            'Do not provide screenshots unless explicitly requested.',
            'active', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z'
        );
        """
    )
    conn.commit()
    conn.close()

    # Initializing/accessing the store should idempotently scrub the polluted directive
    store = PersonalIntelligenceStore(
        db_path=db_path,
        memories_dir=memories_dir,
        embed_fn=lambda _t: [],
    )
    active_directives = store.list_directives(status="active")
    active_rules = [d["rule"] for d in active_directives]
    assert "Do not provide screenshots unless explicitly requested." in active_rules
    assert not any("amazon" in r.lower() or "iphone" in r.lower() for r in active_rules)

    retired_directives = store.list_directives(status="retired")
    assert any(d["id"] == "dir_polluted_amazon" for d in retired_directives)

    active_facts = store.list_facts(status="active")
    assert any("Mohammad" in f["statement"] for f in active_facts)

    # Personal Directives.md mirror must have been regenerated without Amazon
    directives_md = (memories_dir / "Personal Directives.md").read_text(encoding="utf-8")
    assert "Do not provide screenshots unless explicitly requested." in directives_md
    assert "amazon" not in directives_md.lower()


def test_bare_hello_injects_zero_workflow_directives_and_attaches_zero_tools(tmp_path: Path) -> None:
    store = PersonalIntelligenceStore(
        db_path=tmp_path / "greeting_memory.db",
        memories_dir=tmp_path / "memories",
        embed_fn=lambda _t: [],
    )
    store.create_fact(
        statement="User's name is Mohammad.",
        category="identity",
        entity_key="user.name",
        is_pinned=True,
        source_conversation_id="conv-1",
    )
    store.create_fact(
        statement="User uses Neovim.",
        category="tech_stack",
        entity_key="editor.primary",
        is_pinned=True,
        source_conversation_id="conv-1",
    )
    store.create_directive(
        rule="Always start coding replies with a minimal runnable snippet.",
        target_persona="general",
        dimension="workflow",
        source_conversation_id="conv-1",
    )
    store.create_directive(
        rule="Keep tone warm and concise.",
        target_persona="general",
        dimension="tone",
        source_conversation_id="conv-1",
    )

    for greeting in ("hello", "hi", "thanks", "سلام"):
        ctx = store.retrieve_memory_context(greeting, active_persona="general")
        applied_dims = {m.get("dimension") for m in ctx["applied_memories"] if m["kind"] == "directive"}
        assert "workflow" not in applied_dims
        assert "avoidance" not in applied_dims
        # Purely stylistic tone directive and user.name are allowed
        assert any("Mohammad" in m["statement"] for m in ctx["applied_memories"])
        assert not any("Neovim" in m["statement"] for m in ctx["applied_memories"])
        assert "PASSIVE BACKGROUND CONTEXT ONLY" in ctx["untrusted_context"]

        # Tool group detection must attach ZERO tools for bare greetings,
        # even when <user_memory_context> is prepended or prior tool turns exist.
        messages = [
            {"role": "tool", "name": "playwright__browser_navigate", "content": "ok"},
            {"role": "user", "content": f"{ctx['untrusted_context']}\n\n{greeting}"},
        ]
        groups = detect_smart_tool_groups(messages, agent_mode=False, browser_open=True)
        assert not any(groups.values()), f"Expected zero tools for greeting '{greeting}', got {groups}"
        assert not needs_live_browser(f"{ctx['untrusted_context']}\n\n{greeting}", browser_open=True)


def test_fact_reinforcement_count_only_increments_once_per_distinct_conversation(tmp_path: Path) -> None:
    store = PersonalIntelligenceStore(
        db_path=tmp_path / "reinforce.db",
        memories_dir=tmp_path / "memories",
        embed_fn=lambda _t: [],
    )
    f1 = store.create_fact(
        statement="I use Neovim.",
        category="tech_stack",
        entity_key="editor.primary",
        source_conversation_id="conv-a",
    )
    assert f1["reinforcement_count"] == 1

    # Repeated calls from the SAME conversation or with no conversation_id must NOT bump count
    f2 = store.create_fact(
        statement="I use Neovim.",
        category="tech_stack",
        entity_key="editor.primary",
        source_conversation_id="conv-a",
    )
    assert f2["reinforcement_count"] == 1

    f3 = store.create_fact(
        statement="I use Neovim.",
        category="tech_stack",
        entity_key="editor.primary",
        source_conversation_id=None,
    )
    assert f3["reinforcement_count"] == 1

    # A genuinely distinct conversation increments once
    f4 = store.create_fact(
        statement="I use Neovim.",
        category="tech_stack",
        entity_key="editor.primary",
        source_conversation_id="conv-b",
    )
    assert f4["reinforcement_count"] == 2

    # Repeating conv-b does not increment again
    f5 = store.create_fact(
        statement="I use Neovim.",
        category="tech_stack",
        entity_key="editor.primary",
        source_conversation_id="conv-b",
    )
    assert f5["reinforcement_count"] == 2


# ---------------------------------------------------------------------------
# 2. Persistent Live Browser State & Per-Chat History
# ---------------------------------------------------------------------------


def test_conversation_browser_state_crud_url_validation_and_history_cap() -> None:
    migrate()
    assert LATEST_DATABASE_VERSION >= 18

    conv_a = create_conversation(assistant="auto", title="Browser Chat A")
    conv_b = create_conversation(assistant="auto", title="Browser Chat B")

    assert is_valid_browser_url("https://www.amazon.com/dp/B001")
    assert is_valid_browser_url("http://localhost:3000/test")
    assert not is_valid_browser_url("javascript:alert(1)")
    assert not is_valid_browser_url("file:///C:/Windows/win.ini")
    assert not is_valid_browser_url("data:text/html,<h1>hi</h1>")

    # Agent navigation records history & persists per conversation
    st_a1 = record_navigation(
        conv_a["id"],
        url="https://www.amazon.com",
        title="Amazon",
        source="agent",
        is_open=True,
    )
    assert st_a1 is not None
    assert st_a1["current_url"] == "https://www.amazon.com"
    assert st_a1["is_open"] is True
    assert len(st_a1["history"]) == 1
    assert st_a1["history"][0]["source"] == "agent"

    st_a2 = record_navigation(
        conv_a["id"],
        url="https://www.amazon.com/s?k=keyboard",
        title="Amazon: keyboard",
        source="agent",
        is_open=True,
    )
    assert st_a2 is not None
    assert st_a2["history_index"] == 1
    assert len(st_a2["history"]) == 2

    # Chat B remains completely isolated
    st_b = get_conversation_browser_state(conv_b["id"])
    assert st_b["current_url"] == ""
    assert st_b["history"] == []
    assert st_b["is_open"] is False

    # Cap history to MAX_BROWSER_HISTORY_ENTRIES (50)
    many_entries = [
        {
            "url": f"https://example.com/page-{i}",
            "title": f"Page {i}",
            "visited_at": "2026-01-01T00:00:00Z",
            "source": "user",
        }
        for i in range(65)
    ]
    capped = save_conversation_browser_state(
        conv_a["id"],
        current_url="https://example.com/page-64",
        current_title="Page 64",
        history=many_entries,
        history_index=64,
        is_open=False,
    )
    assert len(capped["history"]) == MAX_BROWSER_HISTORY_ENTRIES
    assert capped["history"][0]["url"] == "https://example.com/page-15"
    assert capped["history_index"] == MAX_BROWSER_HISTORY_ENTRIES - 1
    assert capped["is_open"] is False

    # Unsafe URL scheme rejected via REST API with 400
    client = TestClient(app)
    resp_get = client.get(f"/api/conversations/{conv_a['id']}/browser-state")
    assert resp_get.status_code == 200
    assert resp_get.json()["current_url"] == "https://example.com/page-64"

    resp_bad = client.put(
        f"/api/conversations/{conv_a['id']}/browser-state",
        json={"current_url": "javascript:alert(1)", "is_open": True},
    )
    assert resp_bad.status_code == 400


def test_build_messages_injects_passive_active_browser_context() -> None:
    prompt = build_messages(
        messages=[],
        message="What is the price shown on this page?",
        profile={"system_prompt": "You are helpful."},
        active_browser_context="Amazon: Keyboard (https://www.amazon.com/s?k=keyboard)",
    )
    browser_msgs = [
        m["content"]
        for m in prompt
        if m.get("role") == "system" and "<live_browser_context>" in str(m.get("content") or "")
    ]
    assert len(browser_msgs) == 1
    assert "Active Live Browser tab: Amazon: Keyboard (https://www.amazon.com/s?k=keyboard)" in browser_msgs[0]
    assert "Passive reference context only" in browser_msgs[0]


# ---------------------------------------------------------------------------
# 3. Model Picker Backend Deduplication
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_models_endpoint_deduplicates_auto_router_aliases_when_real_provider_exists(monkeypatch) -> None:
    from app.api import models as models_api

    async def fake_local(*, refresh: bool = False):
        return []

    async def fake_v1_qualified():
        return [
            {"id": "openai/gpt-oss-120b", "owned_by": "Model Router", "execution_status": "ready"},
            {"id": "groq:openai/gpt-oss-120b", "platform": "groq", "execution_status": "ready"},
            {"id": "openrouter:openai/gpt-oss-120b:free", "platform": "openrouter", "execution_status": "ready"},
        ]

    async def fake_admin_models():
        return []

    async def fake_keys_health():
        return {"keys": []}

    monkeypatch.setattr(models_api, "_discover_local_models", fake_local)
    monkeypatch.setattr(models_api.router_admin_client, "alist_v1_qualified_models", fake_v1_qualified)
    monkeypatch.setattr(models_api.router_admin_client, "alist_admin_models", fake_admin_models)
    monkeypatch.setattr(models_api.router_admin_client, "aget_configured_keys_with_health", fake_keys_health)

    result = await models_api.list_models(refresh=False, ready_only=False, hide_invalid=False)
    ids = [m["id"] for m in result["models"]]
    assert "auto" in ids
    assert "groq:openai/gpt-oss-120b" in ids
    assert "openrouter:openai/gpt-oss-120b:free" in ids
    assert "openai/gpt-oss-120b" not in ids
