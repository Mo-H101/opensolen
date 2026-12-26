"""Permanent regression tests for Task T fixes."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import pytest

from app.services.chat.smart_intent import (
    build_contextual_search_query,
    needs_auto_web_search,
)
from app.services.personal_intelligence import (
    PersonalIntelligenceStore,
    extract_and_consolidate_turn,
)
from app.services.research import (
    _extract_weather_location,
    _filter_search_noise,
    extract_pseudo_tool_query,
    is_raw_pseudo_tool_reply,
)
from app.services.settings_store import SettingsStore


def test_pseudo_tool_xml_detection_and_query_extraction():
    xml_attr = '<web_search query="NYC current weather and 3-day forecast">'
    assert is_raw_pseudo_tool_reply(xml_attr) is True
    assert extract_pseudo_tool_query(xml_attr) == "NYC current weather and 3-day forecast"

    xml_self_closing = '<search query="NYC weather" />'
    assert is_raw_pseudo_tool_reply(xml_self_closing) is True
    assert extract_pseudo_tool_query(xml_self_closing) == "NYC weather"

    xml_body = "<web_search>NYC 3-day forecast</web_search>"
    assert is_raw_pseudo_tool_reply(xml_body) is True
    assert extract_pseudo_tool_query(xml_body) == "NYC 3-day forecast"

    fn_style = '<web_search("nyc weather")>'
    assert is_raw_pseudo_tool_reply(fn_style) is True
    assert extract_pseudo_tool_query(fn_style) == "nyc weather"

    assert is_raw_pseudo_tool_reply("It is 52°F and sunny in New York City.") is False


def test_weather_auto_search_and_location_extraction():
    prompt = "Give me the NYC weather + 3-day forecast"
    assert needs_auto_web_search(prompt) is True
    assert _extract_weather_location(prompt) == "New York City"
    assert _extract_weather_location("NYC current weather and 3-day forecast") == "New York City"
    assert _extract_weather_location("weather in London + 3-day forecast") == "London"


def test_retry_followup_resolves_to_prior_nyc_weather_query():
    prior_msgs = [
        {"role": "user", "content": "Give me the NYC weather + 3-day forecast"},
        {
            "role": "assistant",
            "content": '<web_search query="NYC current weather and 3-day forecast">',
        },
    ]

    for retry_prompt in ("try aga", "try again", "retry", "again", "redo", "do it again", "search again"):
        assert needs_auto_web_search(retry_prompt, recent_messages=prior_msgs) is True
        resolved = build_contextual_search_query(retry_prompt, recent_messages=prior_msgs)
        assert "nyc" in resolved.lower()
        assert "weather" in resolved.lower()
        assert "try aga" not in resolved.lower()


def test_weather_search_filters_entertainment_and_song_noise():
    raw_results = [
        {
            "title": "Aaliyah - Try Again (Official Music Video)",
            "domain": "youtube.com",
            "url": "https://www.youtube.com/watch?v=abc123",
            "snippet": "Official video for Try Again",
        },
        {
            "title": "Try Again (Aaliyah song)",
            "domain": "en.wikipedia.org",
            "url": "https://en.wikipedia.org/wiki/Try_Again_(Aaliyah_song)",
            "snippet": "Try Again is a song by American singer Aaliyah",
        },
        {
            "title": "New York City Weather Forecast",
            "domain": "weather.gov",
            "url": "https://www.weather.gov/okx/",
            "snippet": "Current conditions for New York City",
        },
    ]
    cleaned = _filter_search_noise(raw_results, "NYC weather + 3-day forecast")
    assert len(cleaned) == 1
    assert cleaned[0]["domain"] == "weather.gov"


@pytest.mark.asyncio
async def test_cross_chat_memory_captures_name_and_flu_and_recalls_later(tmp_path: Path):
    store = PersonalIntelligenceStore(
        db_path=tmp_path / "personal_memory.db",
        memories_dir=tmp_path / "memories",
    )

    # Simulate Quick Model failing completely -> deterministic fallback must still capture both
    async def failing_llm(_messages):
        raise RuntimeError("HTTP 400 response_format json_schema unsupported")

    res = await extract_and_consolidate_turn(
        user_message="Hi, my name is Mohammad and I have the flu right now.",
        conversation_id="conv-1",
        store=store,
        cross_chat_memory_enabled=True,
        personal_intelligence_enabled=True,
        llm_fn=failing_llm,
    )

    assert res["skipped"] is False
    facts = res["captured_facts"]
    by_key = {f["entity_key"]: f for f in facts}
    assert "user.name" in by_key
    assert "Mohammad" in by_key["user.name"]["statement"]

    assert "health.flu" in by_key
    flu_fact = by_key["health.flu"]
    assert flu_fact["category"] == "life_context"
    assert flu_fact["expires_at"] is not None
    exp_dt = datetime.fromisoformat(flu_fact["expires_at"].replace("Z", "+00:00"))
    delta_days = (exp_dt - datetime.now(timezone.utc)).total_seconds() / 86400.0
    assert 19.0 <= delta_days <= 22.0

    # Later chat asks about flu medicine -> recalls the flu context cleanly
    ctx = store.retrieve_memory_context(
        query="What over-the-counter flu medicine helps with body aches?",
        active_persona="general",
        cross_chat_memory_enabled=True,
        personal_intelligence_enabled=True,
    )
    assert "flu" in ctx["untrusted_context"].lower()
    assert any("flu" in (m.get("statement") or "").lower() for m in ctx["applied_memories"])


@pytest.mark.asyncio
async def test_settings_store_exposes_and_persists_user_display_name(tmp_path: Path):
    store = SettingsStore(settings_path=tmp_path / "settings.json")
    initial = store.get_settings()
    assert initial["user_display_name"] == ""
    assert initial["general"]["user_display_name"] == ""

    patched = await store.patch_settings({"user_display_name": "Mohammad"})
    assert patched["settings"]["user_display_name"] == "Mohammad"
    assert patched["settings"]["general"]["user_display_name"] == "Mohammad"

    reloaded = store.get_settings()
    assert reloaded["user_display_name"] == "Mohammad"
