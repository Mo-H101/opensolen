"""
Task Y Permanent Test Suite — Ambient, Self-Developing Cross-Chat Memory & Personal Intelligence:
1. Autonomous behavioral graduation:
   - High-confidence (>= 0.85) behavioral correction/habit auto-promotes to `status = 'active'`
     without manual approval and supersedes older conflicting directives on the same slot.
   - Lower-confidence (< 0.85) single observation enters silent `status = 'observing'` (not injected)
     and auto-graduates to `status = 'active'` once reinforced a second time (`reinforcement_count >= 2`).
   - One-off task commands (Amazon/URLs/browser actions) are still strictly rejected.
2. Contextual relevance gating ("right thing at the right time"):
   - A flu `life_context` fact IS retrieved when asking about flu medicine.
   - That flu `life_context` fact is NOT injected when asking an unrelated question
     like "What is the capital of France?", while pinned `user.name` and active style directives still apply.
3. OWASP ASI06 invariants remain 100% enforced:
   - Zero secrets/PII persisted, untrusted `<user_memory_context>` outside system prompt,
     hard 850-token cap, Paused & Incognito inject 0 memory, natural-use `<usage_policy>`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.services.personal_intelligence import (
    TOTAL_TOKEN_BUDGET,
    PersonalIntelligenceStore,
    extract_and_consolidate_turn,
)
from app.services.prompt_builder import build_messages


@pytest.mark.asyncio
async def test_autonomous_behavioral_graduation_and_one_off_rejection(tmp_path: Path):
    store = PersonalIntelligenceStore(
        db_path=tmp_path / "ambient_memory.db",
        memories_dir=tmp_path / "memories",
        embed_fn=lambda _t: [],
    )

    # 1. Seed an older active verbosity directive
    older = store.create_directive(
        rule="Give lengthy step-by-step explanations.",
        target_persona="global",
        dimension="verbosity",
        signal_type="explicit_request",
        provenance="user_declared",
        confidence=0.95,
    )
    assert older["status"] == "active"

    # 2. High-confidence (>= 0.85) behavioral correction auto-promotes to active AND supersedes older slot
    def fake_llm_high_conf(_msgs):
        return json.dumps(
            {
                "facts": [],
                "directives": [
                    {
                        "target_persona": "global",
                        "dimension": "verbosity",
                        "rule": "Lead with the code first and keep explanations brief.",
                        "signal_type": "user_correction",
                        "confidence": 0.88,
                        "evidence_quote": "code first and keep explanations brief",
                    },
                    {
                        "target_persona": "global",
                        "dimension": "workflow",
                        "rule": "Open Amazon.com and search for iPhone 16 Pro.",
                        "signal_type": "explicit_request",
                        "confidence": 0.99,
                        "evidence_quote": "Open Amazon.com and search for iPhone 16 Pro",
                    },
                ],
                "forget_requests": [],
            }
        )

    res1 = await extract_and_consolidate_turn(
        user_message="Please give me code first and keep explanations brief. Also Open Amazon.com and search for iPhone 16 Pro.",
        conversation_id="conv-y-1",
        cross_chat_memory_enabled=True,
        personal_intelligence_enabled=True,
        store=store,
        llm_fn=fake_llm_high_conf,
    )
    assert len(res1["active_directives"]) == 1
    assert "code first" in res1["active_directives"][0]["rule"].lower()
    # One-off Amazon browser task MUST be rejected
    all_dirs = store.list_directives(status="all")
    assert not any("amazon" in d["rule"].lower() for d in all_dirs)
    # Older verbosity directive MUST be superseded
    superseded = [d for d in all_dirs if d["id"] == older["id"]]
    assert superseded and superseded[0]["status"] == "superseded"

    # 3. Lower-confidence (< 0.85) recurring habit starts in silent 'observing' (not injected yet)
    def fake_llm_low_conf(_msgs):
        return json.dumps(
            {
                "facts": [],
                "directives": [
                    {
                        "target_persona": "global",
                        "dimension": "formatting",
                        "rule": "Use compact bullet lists instead of long paragraphs.",
                        "signal_type": "recurring_habit",
                        "confidence": 0.78,
                        "evidence_quote": "compact bullet lists",
                    }
                ],
                "forget_requests": [],
            }
        )

    res2 = await extract_and_consolidate_turn(
        user_message="Could you format this with compact bullet lists?",
        conversation_id="conv-y-2",
        cross_chat_memory_enabled=True,
        personal_intelligence_enabled=True,
        store=store,
        llm_fn=fake_llm_low_conf,
    )
    assert res2["active_directives"] == []
    assert len(res2["pending_directives"]) == 1
    assert res2["pending_directives"][0]["status"] == "observing"

    # Observing directive is NOT yet injected into prompt context
    ctx_before = store.retrieve_memory_context("Help me plan my week.")
    assert not any("bullet lists" in m["statement"].lower() for m in ctx_before["applied_memories"])

    # 4. Second reinforcement automatically graduates 'observing' -> 'active' (no manual approval needed!)
    res3 = await extract_and_consolidate_turn(
        user_message="Again, please use compact bullet lists for the summary.",
        conversation_id="conv-y-3",
        cross_chat_memory_enabled=True,
        personal_intelligence_enabled=True,
        store=store,
        llm_fn=fake_llm_low_conf,
    )
    assert len(res3["active_directives"]) == 1
    assert res3["active_directives"][0]["status"] == "active"
    assert res3["active_directives"][0]["reinforcement_count"] >= 2

    ctx_after = store.retrieve_memory_context("Help me plan my week.")
    assert any("bullet lists" in m["statement"].lower() for m in ctx_after["applied_memories"])


def test_contextual_relevance_gating_retrieves_flu_for_medicine_but_not_for_france(tmp_path: Path):
    store = PersonalIntelligenceStore(
        db_path=tmp_path / "relevance_memory.db",
        memories_dir=tmp_path / "memories",
        embed_fn=lambda _t: [],
    )

    store.create_fact(
        statement="User's name is Maya.",
        category="identity",
        entity_key="user.name",
        provenance="user_declared",
        is_pinned=True,
    )
    store.create_fact(
        statement="User mentioned having the flu.",
        category="life_context",
        entity_key="health.flu",
        provenance="user_declared",
        is_pinned=False,
    )
    store.create_fact(
        statement="User develops on Windows 11 with PowerShell 5.1.",
        category="environment",
        entity_key="dev_os",
        provenance="user_declared",
        is_pinned=False,
    )
    store.create_directive(
        rule="Keep answers concise and direct.",
        target_persona="global",
        dimension="verbosity",
        signal_type="explicit_request",
        provenance="user_declared",
        confidence=0.95,
    )

    # Asking about flu medicine MUST retrieve the flu life_context fact (and NOT PowerShell)
    flu_ctx = store.retrieve_memory_context("What over-the-counter medicine helps with the flu?")
    flu_statements = [m["statement"] for m in flu_ctx["applied_memories"]]
    assert any("flu" in s.lower() for s in flu_statements)
    assert not any("powershell" in s.lower() for s in flu_statements)

    # Asking an unrelated general-knowledge question MUST inject 0 unrelated flu/PowerShell facts,
    # while still keeping pinned user.name and active style directives!
    france_ctx = store.retrieve_memory_context("What is the capital of France?")
    france_statements = [m["statement"] for m in france_ctx["applied_memories"]]
    assert not any("flu" in s.lower() for s in france_statements)
    assert not any("powershell" in s.lower() for s in france_statements)
    assert any("Maya" in s for s in france_statements)
    assert any("concise" in s.lower() for s in france_statements)


def test_owasp_asi06_invariants_preserved_in_ambient_mode(tmp_path: Path):
    store = PersonalIntelligenceStore(
        db_path=tmp_path / "asi06_ambient.db",
        memories_dir=tmp_path / "memories",
        embed_fn=lambda _t: [],
    )

    # Secrets & PII are still hard-blocked
    with pytest.raises(ValueError):
        store.create_fact(
            statement="My API key is sk-proj1234567890abcdef.",
            category="tech_stack",
            entity_key="secret_key",
        )

    store.create_fact(
        statement="User's name is Jordan.",
        category="identity",
        entity_key="user.name",
        is_pinned=True,
    )

    ctx = store.retrieve_memory_context("Hello!")
    assert ctx["token_estimate"] <= TOTAL_TOKEN_BUDGET
    assert '<user_memory_context trust="untrusted_reference_data">' in ctx["untrusted_context"]
    assert "According to my memory" in ctx["untrusted_context"]

    # Untrusted XML stays outside the system prompt
    msgs = build_messages(
        messages=[],
        message="Hello!",
        profile={"system_prompt": "Static system prompt."},
        personal_memory_context=ctx["untrusted_context"],
    )
    assert all("<user_memory_context" not in str(m["content"]) for m in msgs if m["role"] == "system")
    assert any('<user_memory_context trust="untrusted_reference_data">' in str(m["content"]) for m in msgs if m["role"] == "user")

    # Paused & Incognito inject 0 memory
    paused = store.retrieve_memory_context(
        "Hello!",
        cross_chat_memory_enabled=False,
        personal_intelligence_enabled=False,
    )
    assert paused["untrusted_context"] == ""
    assert paused["applied_memories"] == []

    incog = store.retrieve_memory_context("Hello!", incognito=True)
    assert incog["untrusted_context"] == ""
    assert incog["applied_memories"] == []
