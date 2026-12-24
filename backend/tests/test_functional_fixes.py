"""
Regression tests for:
1. Web Search vs Deep Research source parsing, real date injection, XML tag stripping.
2. Agent Mode tool schema compaction, oversized history truncation, stale model auto-fallback, 429 cooldown message.
3. NVIDIA NIM (`nvapi-...`) detection, validation, vault -> router sync, and Custom Base URL validation.
4. Calm `auto` terminal isolation default and `.onnx` single-file pack installation.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path
import sqlite3

import httpx
import pytest

from app.core.config import Settings
from app.core.vault import SecretsVault
from app.services.chat.agent_loop import (
    _compact_tool_schemas,
    _truncate_oversized_history_messages,
)
from app.services.llm.freellmapi_client import FreeLLMAPIClient
from app.services.llm.router_key_sync import (
    decrypt_router_api_key,
    sync_vault_keys_to_router,
)
from app.services.onboarding import detect_provider_from_key, validate_provider_key
from app.services.packs.download_manager import PackDownloadManager
from app.services.research import (
    build_fast_web_search_context,
    build_research_synthesis_messages,
    parse_search_results,
    sanitize_research_output,
)
from app.services.settings_store import (
    API_KEY_IN_URL_HINT,
    SettingsStore,
    validate_custom_base_url,
)


def test_parse_search_results_strips_via_prefix_and_preserves_titles_and_domains():
    raw = "[Via You.com]\n" + json.dumps(
        {
            "results": [
                {
                    "title": "Amsterdam Weather Forecast",
                    "url": "https://www.accuweather.com/en/nl/amsterdam/249758/weather-forecast/249758",
                    "snippet": "Cloudy with light rain, 9C.",
                },
                {
                    "title": "[Via You.com]",
                    "url": "https://www.bbc.com/weather/2759794",
                    "snippet": "BBC Weather forecast for Amsterdam.",
                },
            ]
        }
    )
    parsed = parse_search_results(raw)
    assert len(parsed) == 2
    assert parsed[0]["title"] == "Amsterdam Weather Forecast"
    assert parsed[0]["domain"] == "accuweather.com"
    assert "Via You.com" not in parsed[1]["title"]
    assert parsed[1]["domain"] == "bbc.com"


def test_research_and_fast_web_search_inject_today_date_and_strip_xml_tags():
    today = datetime.now().strftime("%Y-%m-%d")
    sources = [
        {
            "index": 1,
            "title": "AccuWeather Amsterdam",
            "domain": "accuweather.com",
            "url": "https://www.accuweather.com/en/nl/amsterdam/249758/current-weather/249758",
            "snippet": "Currently 10C and partly cloudy.",
        }
    ]
    msgs = build_research_synthesis_messages("Amsterdam weather", ["amsterdam weather"], sources)
    assert today in msgs[0]["content"]
    assert "untrusted_web_sources" in msgs[0]["content"]

    fast_ctx = build_fast_web_search_context("Amsterdam weather", sources)
    assert today in fast_ctx
    assert "accuweather.com" in fast_ctx

    cleaned = sanitize_research_output(
        "Summary (from <untrusted_web_sources> list)</untrusted_web_sources>."
    )
    assert "<untrusted_web_sources>" not in cleaned
    assert "</untrusted_web_sources>" not in cleaned


def test_agent_compacts_tool_schemas_and_truncates_oversized_history():
    verbose_tools = [
        {
            "type": "function",
            "function": {
                "name": "filesystem__read_text_file",
                "description": "A" * 400,
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "B" * 200},
                    },
                    "required": ["path"],
                },
            },
        }
    ]
    compacted = _compact_tool_schemas(verbose_tools)
    assert len(compacted[0]["function"]["description"]) <= 143
    assert len(compacted[0]["function"]["parameters"]["properties"]["path"]["description"]) <= 83

    huge_report = "X" * 15000
    messages = [
        {"role": "system", "content": "System instructions"},
        {"role": "user", "content": "Do deep research"},
        {"role": "assistant", "content": huge_report},
        {"role": "user", "content": "Now write a short script"},
    ]
    trimmed = _truncate_oversized_history_messages(messages, max_prior_chars=2400)
    assert len(trimmed[2]["content"]) < 2600
    assert trimmed[3]["content"] == "Now write a short script"


@pytest.mark.asyncio
async def test_nvidia_nim_detection_validation_and_router_sync(tmp_path: Path):
    assert detect_provider_from_key("nvapi-abc1234567890") == "nvidia"

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://integrate.api.nvidia.com/v1/models"
        assert request.headers.get("Authorization") == "Bearer nvapi-test-key-999"
        return httpx.Response(
            200,
            json={"data": [{"id": "meta/llama-3.3-70b-instruct"}]},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await validate_provider_key(api_key="nvapi-test-key-999", http_client=client)
    assert res["valid"] is True
    assert res["provider"] == "nvidia"
    assert "nvidia/meta/llama-3.3-70b-instruct" in res["models"]

    # Verify vault -> freeapi.db live sync under platform="nvidia"
    db_path = tmp_path / "freeapi.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE api_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            platform TEXT NOT NULL,
            label TEXT NOT NULL,
            encrypted_key TEXT NOT NULL,
            iv TEXT NOT NULL,
            auth_tag TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'healthy',
            enabled INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    conn.commit()
    conn.close()

    hex_key = "11" * 32
    vault = SecretsVault(vault_path=tmp_path / "secrets.vault")
    vault.update_many({"NVIDIA_API_KEY": "nvapi-live-sync-test-1234"})
    sync_res = sync_vault_keys_to_router(
        vault=vault,
        db_path=db_path,
        encryption_key_hex=hex_key,
    )
    assert sync_res["synced"] is True
    assert "nvidia" in sync_res["synced_platforms"]

    conn = sqlite3.connect(str(db_path))
    row = conn.execute(
        "SELECT platform, label, encrypted_key, iv, auth_tag, status, enabled FROM api_keys WHERE platform = 'nvidia'"
    ).fetchone()
    conn.close()
    assert row is not None
    assert row[0] == "nvidia"
    assert row[1] == "opensolen-vault:nvidia"
    assert decrypt_router_api_key(row[2], row[3], row[4], bytes.fromhex(hex_key)) == "nvapi-live-sync-test-1234"


@pytest.mark.asyncio
async def test_custom_base_url_rejects_api_keys(tmp_path: Path):
    assert validate_custom_base_url("") == ""
    assert validate_custom_base_url("https://api.example.com/v1") == "https://api.example.com/v1"

    for bad in ("nvapi-abc123", "AIzaSyTest123", "gsk_test123", "sk-test123"):
        with pytest.raises(ValueError, match="That looks like an API key"):
            validate_custom_base_url(bad)

    store = SettingsStore(
        settings_path=tmp_path / "settings.json",
        vault=SecretsVault(vault_path=tmp_path / "secrets.vault"),
    )
    with pytest.raises(ValueError) as exc_info:
        await store.patch_settings({"custom_openai_base_url": "nvapi-wrong-field-123"})
    assert API_KEY_IN_URL_HINT in str(exc_info.value)


def test_freellmapi_client_friendly_429_and_default_terminal_auto():
    client = FreeLLMAPIClient()
    msg = client._safe_error(429, '{"error":{"message":"1 key is paused by provider free limits"}}')
    assert "NVIDIA NIM" in msg
    assert "Settings -> AI Models & Providers" in msg

    fresh_settings = Settings(_env_file=None)
    assert fresh_settings.terminal_isolation_mode == "auto"


@pytest.mark.asyncio
async def test_onnx_single_file_pack_install(tmp_path: Path):
    onnx_bytes = b"\x08\x07\x12\x0cOpenSolenONNX" + (b"\x00" * 128)
    expected_sha = hashlib.sha256(onnx_bytes).hexdigest()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=onnx_bytes,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": str(len(onnx_bytes)),
            },
        )

    async def fake_dns(_host: str, _port: int) -> list[str]:
        return ["104.18.1.1"]

    dm = PackDownloadManager(
        packs_root=tmp_path / "packs",
        http_transport=httpx.MockTransport(handler),
        dns_resolver=fake_dns,
    )
    spec = {
        "id": "rag-bge-small",
        "name": "Document RAG Search",
        "license": "MIT",
        "expected_bytes": len(onnx_bytes),
        "unpacked_bytes": len(onnx_bytes),
        "archive_format": "onnx",
        "download_url": "https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/main/onnx/model.onnx",
        "sha256": expected_sha,
        "verified_executables": {},
    }
    res = await dm.download_and_install("rag-bge-small", override_spec=spec)
    assert res["status"] == "installed"
    installed_file = tmp_path / "packs" / "rag-bge-small" / "model.onnx"
    assert installed_file.is_file()
    assert installed_file.read_bytes() == onnx_bytes
