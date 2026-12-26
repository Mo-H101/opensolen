"""
Permanent regression tests for Task J fixes:
1. Weather location stop-word rejection, abbreviation expansion, contextual ordering,
   and mismatched-city generic weather portal filtering.
2. Raw `<web_search(...)>` pseudo-tool reply interception in `run_agentic_stream`
   and explicit "already executed" guidance in `build_fast_web_search_context`.
3. `workspace_dir` validation, persistence in `settings.json`, runtime settings update,
   and `filesystem` MCP server reconnection.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from app.core.config import settings
from app.core.vault import SecretsVault
from app.services.chat.agent_loop import AgentLoopOutcome, run_agentic_stream
from app.services.research import (
    _extract_weather_location,
    _filter_mismatched_weather_results,
    build_fast_web_search_context,
    fetch_live_weather_source,
    is_raw_pseudo_tool_reply,
    run_fast_web_search,
)
from app.services.settings_store import SettingsStore, validate_workspace_dir


def test_weather_location_rejects_stopwords_and_meta_prompts():
    """Meta-search follow-ups and stop-words must NEVER geocode 'is' -> Is, Sverdlovsk Oblast."""
    assert _extract_weather_location("try a web search on this") is None
    assert _extract_weather_location("try a web search on this weather") is None
    assert _extract_weather_location("what is the weather in is") is None
    assert _extract_weather_location("check weather for this today") is None
    assert _extract_weather_location("live weather forecast here now") is None
    assert _extract_weather_location("weather in a") is None


def test_weather_location_expands_common_abbreviations():
    assert _extract_weather_location("what's the weather in nyc today?") == "New York City"
    assert _extract_weather_location("weather in LA") == "Los Angeles"
    assert _extract_weather_location("SF forecast") == "San Francisco"
    assert _extract_weather_location("weather in UK right now") == "London"
    assert _extract_weather_location("How is the weather in Tokyo?") == "Tokyo"


def test_filter_mismatched_weather_results_drops_atlanta_default_for_nyc():
    results = [
        {
            "title": "Atlanta, GA Weather Forecast",
            "domain": "weather.com",
            "url": "https://weather.com/weather/today/l/Atlanta+GA",
            "snippet": "Current conditions in Atlanta, Georgia: 72°F Sunny.",
        },
        {
            "title": "AccuWeather Atlanta Current Weather",
            "domain": "accuweather.com",
            "url": "https://www.accuweather.com/en/us/atlanta/30303/weather-forecast/348181",
            "snippet": "Atlanta weather radar and hourly forecast.",
        },
        {
            "title": "New York, NY Weather Forecast",
            "domain": "weather.com",
            "url": "https://weather.com/weather/today/l/New+York+NY",
            "snippet": "Current conditions in New York City: 48°F Partly Cloudy.",
        },
        {
            "title": "Live Weather — New York, New York, United States",
            "domain": "open-meteo.com",
            "url": "https://open-meteo.com/",
            "snippet": "Current weather in New York, United States: 8.9°C (48.0°F).",
        },
    ]

    filtered = _filter_mismatched_weather_results(results, "New York City")
    urls = [r["url"] for r in filtered]
    assert "https://weather.com/weather/today/l/Atlanta+GA" not in urls
    assert "https://www.accuweather.com/en/us/atlanta/30303/weather-forecast/348181" not in urls
    assert "https://weather.com/weather/today/l/New+York+NY" in urls
    assert "https://open-meteo.com/" in urls


@pytest.mark.asyncio
async def test_run_fast_web_search_contextualizes_before_weather_extraction():
    captured_queries: list[str] = []

    async def fake_weather(q: str, **kwargs):
        captured_queries.append(q)
        return None

    async def fake_parallel(queries, **kwargs):
        return (
            [
                {
                    "index": 1,
                    "title": "NYC Weather",
                    "domain": "example.com",
                    "url": "https://example.com/nyc-weather",
                    "snippet": "48°F and breezy in New York City.",
                }
            ],
            [],
        )

    history = [{"role": "user", "content": "What is the weather in NYC today?"}]
    with (
        patch("app.services.research.fetch_live_weather_source", side_effect=fake_weather),
        patch("app.services.research.execute_parallel_search", side_effect=fake_parallel),
    ):
        sources, _warnings = await run_fast_web_search(
            "try a web search on this",
            recent_messages=history,
        )

    assert len(captured_queries) == 1
    assert "nyc" in captured_queries[0].lower() or "weather" in captured_queries[0].lower()
    assert "try a web search" not in captured_queries[0].lower()
    assert len(sources) == 1


@pytest.mark.asyncio
async def test_fetch_live_weather_source_includes_three_day_forecast():
    captured_params: list[dict] = []

    class FakeResponse:
        def __init__(self, payload: dict):
            self.status_code = 200
            self._payload = payload

        def json(self) -> dict:
            return self._payload

    class FakeAsyncClient:
        async def get(self, url: str, params: dict | None = None):
            captured_params.append({"url": url, "params": params or {}})
            if "geocoding-api.open-meteo.com" in url:
                return FakeResponse(
                    {
                        "results": [
                            {
                                "name": "New York",
                                "admin1": "New York",
                                "country": "United States",
                                "latitude": 40.7143,
                                "longitude": -74.006,
                            }
                        ]
                    }
                )
            return FakeResponse(
                {
                    "current": {
                        "temperature_2m": 8.0,
                        "apparent_temperature": 5.5,
                        "relative_humidity_2m": 62,
                        "weather_code": 2,
                        "wind_speed_10m": 14.0,
                    },
                    "daily": {
                        "time": ["2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"],
                        "weather_code": [2, 0, 61, 3],
                        "temperature_2m_max": [10.0, 12.5, 9.0, 7.5],
                        "temperature_2m_min": [3.0, 4.0, 2.5, 1.0],
                        "precipitation_probability_max": [10, 5, 80, 20],
                    },
                }
            )

    source = await fetch_live_weather_source(
        "what's the weather in NYC for the next 3 days?",
        http_client=FakeAsyncClient(),
    )
    assert source is not None
    assert source["domain"] == "open-meteo.com"
    geo_call = next(c for c in captured_params if "geocoding-api.open-meteo.com" in c["url"])
    assert geo_call["params"].get("name") == "New York City"
    forecast_call = next(c for c in captured_params if "/v1/forecast" in c["url"])
    assert forecast_call["params"].get("forecast_days") == 4
    assert "weather_code" in forecast_call["params"].get("daily", "")
    assert "precipitation_probability_max" in forecast_call["params"].get("daily", "")

    snippet = source["snippet"]
    assert "Next 3 days:" in snippet
    assert "2026-12-26: Clear sky, High 12.5°C" in snippet
    assert "2026-12-27: Slight rain, High 9.0°C" in snippet
    assert "2026-12-28: Overcast, High 7.5°C" in snippet
    assert "precip 80%" in snippet


def test_build_fast_web_search_context_forbids_raw_web_search_tags():
    ctx = build_fast_web_search_context(
        "New York City weather",
        [
            {
                "index": 1,
                "title": "Live Weather — New York",
                "domain": "open-meteo.com",
                "url": "https://open-meteo.com/",
                "snippet": "Current weather in New York: 9.0°C (48.2°F).",
            }
        ],
    )
    assert "Web search has ALREADY been executed for you" in ctx
    assert "<web_search(...)>" in ctx


def test_is_raw_pseudo_tool_reply_detection():
    assert is_raw_pseudo_tool_reply('<web_search("nyc weather")>') is True
    assert is_raw_pseudo_tool_reply('  <web_search(query="latest news")>  ') is True
    assert is_raw_pseudo_tool_reply('web_search("nyc weather")') is True
    assert is_raw_pseudo_tool_reply("It is currently 48°F and partly cloudy in NYC.") is False


@pytest.mark.asyncio
async def test_agent_loop_intercepts_raw_web_search_pseudo_tool_reply():
    async def fake_stream_with_fallback(payload, candidates):
        yield "test-model", {"type": "meta", "routed_via": "test/model"}
        yield "test-model", {"type": "delta", "content": '<web_search("nyc '}
        yield "test-model", {"type": "delta", "content": 'weather")>'}

    web_sources = [
        {
            "index": 1,
            "title": "Live Weather — New York, New York, United States",
            "domain": "open-meteo.com",
            "url": "https://open-meteo.com/",
            "snippet": "Current weather in New York, United States: 9.0°C (48.2°F), Clear sky.",
        }
    ]
    outcome = AgentLoopOutcome()
    cancel_event = asyncio.Event()
    emitted_deltas: list[str] = []

    with (
        patch("app.services.chat.agent_loop._stream_with_fallback", side_effect=fake_stream_with_fallback),
        patch("app.services.chat.agent_loop.compact_chat_history", new=AsyncMock(side_effect=lambda msgs, **kw: msgs)),
    ):
        async for ev, data in run_agentic_stream(
            conversation_id="conv-task-j",
            assistant="auto",
            prompt_messages=[{"role": "user", "content": "What is the weather in NYC?"}],
            model="auto",
            temperature=0.3,
            cancel_event=cancel_event,
            outcome=outcome,
            persist_tool_messages=False,
            web_search_sources=web_sources,
            web_search_query="weather in NYC",
        ):
            if ev == "delta" and data.get("content"):
                emitted_deltas.append(data["content"])

    full_streamed = "".join(emitted_deltas)
    assert "<web_search" not in full_streamed
    assert "<web_search" not in outcome.final_text
    assert "48.2°F" in full_streamed
    assert "48.2°F" in outcome.final_text


def test_validate_workspace_dir_rejects_invalid_paths(tmp_path: Path):
    with pytest.raises(ValueError, match="empty"):
        validate_workspace_dir("   ")
    with pytest.raises(ValueError, match="absolute"):
        validate_workspace_dir("relative/workspace")
    with pytest.raises(ValueError, match="traversal"):
        validate_workspace_dir(str(tmp_path / "a" / ".." / "b"))

    # Drive/filesystem root must be rejected
    drive_root = Path(tmp_path.anchor)
    with pytest.raises(ValueError, match="root"):
        validate_workspace_dir(str(drive_root))

    # Existing regular file must be rejected
    regular_file = tmp_path / "not_a_dir.txt"
    regular_file.write_text("hi", encoding="utf-8")
    with pytest.raises(ValueError, match="file"):
        validate_workspace_dir(str(regular_file))

    # Valid new subfolder is created & returned resolved
    target = tmp_path / "my_sandbox_workspace"
    validated = validate_workspace_dir(str(target))
    assert Path(validated).is_dir()
    assert Path(validated) == target.resolve()


@pytest.mark.asyncio
async def test_settings_store_persists_workspace_dir_and_reconnects_filesystem(tmp_path: Path):
    settings_file = tmp_path / "settings.json"
    vault = SecretsVault(vault_path=tmp_path / "secrets.vault")
    store = SettingsStore(settings_path=settings_file, vault=vault)

    new_ws = tmp_path / "custom_workspace"
    orig_ws = settings.opensolen_workspace_dir
    reconnect_mock = AsyncMock(return_value={"id": "filesystem", "connected": True})

    try:
        with (
            patch(
                "app.services.mcp.manager.mcp_manager.get_server_config",
                return_value={"id": "filesystem", "enabled": True},
            ),
            patch(
                "app.services.mcp.manager.mcp_manager.reconnect_server",
                new=reconnect_mock,
            ),
        ):
            res = await store.patch_settings({"general": {"workspace_dir": str(new_ws)}})

        assert res["saved"] is True
        assert Path(res["settings"]["general"]["workspace_dir"]) == new_ws.resolve()
        assert Path(settings.opensolen_workspace_dir) == new_ws.resolve()
        assert new_ws.is_dir()

        saved_disk = json.loads(settings_file.read_text(encoding="utf-8"))
        assert Path(saved_disk["general"]["workspace_dir"]) == new_ws.resolve()
        reconnect_mock.assert_awaited_once_with("filesystem")
    finally:
        settings.opensolen_workspace_dir = orig_ws
