from __future__ import annotations

import pytest

from app.services.mode_router import route_mode
from app.services.profiles import load_agent_mode_prompt, load_core_voice, load_profile
from app.services.prompt_builder import build_messages


@pytest.mark.parametrize("mode_id", ["general", "coding", "research", "tutor"])
def test_core_voice_always_injected(mode_id: str):
    core_voice = load_core_voice()
    assert core_voice, "core_voice.md must be non-empty"

    profile = load_profile(mode_id)
    msgs = build_messages(messages=[], message="Hello OpenSolen", profile=profile)
    assert msgs[0]["role"] == "system"
    assert core_voice[:80] in msgs[0]["content"]


def test_mode_router_classifications():
    code_res = route_mode(
        "Fix this FastAPI endpoint traceback:\n```python\ndef foo(): pass\n```"
    )
    assert code_res["mode"] == "coding"

    tutor_res = route_mode(
        "Teach me backpropagation step by step like I'm a beginner and quiz me."
    )
    assert tutor_res["mode"] == "tutor"

    research_res = route_mode(
        "Compare PostgreSQL vs SQLite trade-offs and pros and cons in a decision matrix."
    )
    assert research_res["mode"] == "research"

    general_res = route_mode("Draft a short thank-you note to my neighbor.")
    assert general_res["mode"] == "general"


def test_notebook_scoping_and_document_context_injection():
    profile = load_profile("general")
    notebook = {
        "id": 7,
        "name": "Quantum Notes",
        "slug": "quantum-notes",
        "description": "Quantum computing study workspace",
        "instructions": "Use Dirac notation where appropriate.",
    }
    msgs = build_messages(
        messages=[],
        message="Summarize the attached paper.",
        profile=profile,
        knowledge_context="[paper.pdf p.1] Entanglement overview.",
        memory_connected=True,
        notebook=notebook,
        agent_mode=False,
    )
    sys_content = msgs[0]["content"]
    assert "Quantum Notes" in sys_content
    assert "Use Dirac notation where appropriate." in sys_content
    assert "notebooks/quantum-notes/" in sys_content

    # Second system message carries Retrieved Document Context
    assert len(msgs) >= 3
    assert msgs[1]["role"] == "system"
    assert "## Retrieved Document Context" in msgs[1]["content"]
    assert "Entanglement overview." in msgs[1]["content"]


def test_agent_mode_prompt_injected_only_when_enabled():
    profile = load_profile("general")
    agent_text = load_agent_mode_prompt()
    assert agent_text, "agent_mode.md must be non-empty"

    off_msgs = build_messages(messages=[], message="Hi", profile=profile, agent_mode=False)
    on_msgs = build_messages(messages=[], message="Hi", profile=profile, agent_mode=True)

    assert "opensolen_update_plan" not in off_msgs[0]["content"]
    assert "opensolen_update_plan" in on_msgs[0]["content"]
