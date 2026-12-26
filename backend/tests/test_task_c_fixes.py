"""
Permanent regression suite for Task C fixes:
1. Optional pack CDN host allowlist (ea.aws.cdn.hf.co allowed, lookalikes blocked) & async .onnx finalize.
2. Bulk multi-key import (.json / .env / multi-line paste) + multi-key AES-256-GCM Model Router sync.
3. Fast Web Search direct Python fallback when MCP DuckDuckGo is quarantined/offline.
4. Chat title generator reasoning-leak guard ("The user says 'hello'...").
5. Agent filesystem MCP relative path resolution + traversal rejection, and transient 429 backoff.
"""

from __future__ import annotations

import asyncio
from collections import namedtuple
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any
from urllib.parse import quote

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.ipc import ipc_state
from app.core.vault import SecretsVault
from app.main import app
from app.services.chat.agent_loop import AgentLoopOutcome, run_agentic_stream
from app.services.chat.title_generator import _clean_generated_title, generate_title
from app.services.llm.freellmapi_client import FreeLLMAPIError
from app.services.llm.router_key_sync import (
    decrypt_router_api_key,
    get_router_active_platforms,
)
from app.services.mcp.manager import resolve_filesystem_tool_arguments
from app.services.packs.download_manager import (
    PackDownloadManager,
    PackIntegrityError,
    PackSecurityError,
    is_allowed_pack_host,
    validate_pack_url,
)
from app.services.research import _parse_ddg_html_results, run_fast_web_search
from app.services.settings_store import SettingsStore, parse_bulk_api_keys


def _init_router_db(db_path: Path) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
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
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 1. Optional Pack CDN Allowlist & Async ONNX Finalize
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pack_cdn_allowlist_permits_hf_regional_cdn_and_blocks_lookalikes():
    async def fake_dns(host: str, _port: int) -> list[str]:
        return ["52.84.125.10"]

    assert is_allowed_pack_host("ea.aws.cdn.hf.co") is True
    assert is_allowed_pack_host("us.aws.cdn.hf.co") is True
    assert is_allowed_pack_host("cas-bridge.xethub.hf.co") is True
    assert is_allowed_pack_host("cdn-lfs.huggingface.co") is True

    assert is_allowed_pack_host("ea.aws.cdn.hf.co.attacker.invalid") is False
    assert is_allowed_pack_host("evil-cdn.hf.co.attacker.invalid") is False
    assert is_allowed_pack_host("evil-hf.co") is False
    assert is_allowed_pack_host("hf.co.attacker.invalid") is False

    allowed_host = "ea.aws.cdn.hf.co"
    scheme, host, port, ip = await validate_pack_url(
        f"https://{allowed_host}/repos/onnx/model.onnx",
        dns_resolver=fake_dns,
    )
    assert (scheme, host, port, ip) == ("https", allowed_host, 443, "52.84.125.10")

    for bad_host in (
        "ea.aws.cdn.hf.co.attacker.invalid",
        "evil-cdn.hf.co.attacker.invalid",
        "evil-hf.co",
    ):
        with pytest.raises(PackSecurityError):
            await validate_pack_url(f"https://{bad_host}/model.onnx", dns_resolver=fake_dns)

    with pytest.raises(PackSecurityError):
        await validate_pack_url(f"http://{allowed_host}/model.onnx", dns_resolver=fake_dns)


@pytest.mark.asyncio
async def test_pack_onnx_download_transitions_cleanly_to_installed_and_reports_sha_mismatch(tmp_path: Path):
    Usage = namedtuple("Usage", ["total", "used", "free"])
    payload_bytes = b"ONNX-MOCK-WEIGHTS-" * 1024
    good_sha = hashlib.sha256(payload_bytes).hexdigest()

    async def fake_dns(_host: str, _port: int) -> list[str]:
        return ["52.84.125.10"]

    cdn_host = "ea.aws.cdn.hf.co"
    hf_host = "huggingface.co"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == hf_host:
            return httpx.Response(
                302,
                headers={"Location": f"https://{cdn_host}/files/model_quantized.onnx"},
            )
        return httpx.Response(
            200,
            content=payload_bytes,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": str(len(payload_bytes)),
            },
        )

    mgr = PackDownloadManager(
        packs_root=tmp_path / "packs",
        dns_resolver=fake_dns,
        http_transport=httpx.MockTransport(handler),
        disk_usage_fn=lambda _p: Usage(total=10**12, used=10**10, free=500 * 1024**3),
    )

    spec = {
        "id": "voice-en-kokoro",
        "name": "Kokoro Test",
        "license": "Apache-2.0",
        "expected_bytes": len(payload_bytes),
        "archive_format": "onnx",
        "download_url": f"https://{hf_host}/onnx-community/Kokoro-82M-v1.0-ONNX/resolve/main/onnx/model_quantized.onnx",
        "sha256": good_sha,
        "verified_executables": {},
    }

    final_state = await mgr.download_and_install("voice-en-kokoro", override_spec=spec)
    assert final_state["status"] == "installed"
    assert (tmp_path / "packs" / "voice-en-kokoro" / "model_quantized.onnx").is_file()
    assert (tmp_path / "packs" / "voice-en-kokoro" / ".installed.json").is_file()

    # Mismatched SHA-256 must fail cleanly (never hang at 100%)
    bad_spec = {**spec, "id": "rag-bge-small", "sha256": "0" * 64}
    with pytest.raises(PackIntegrityError):
        await mgr.download_and_install("rag-bge-small", override_spec=bad_spec)
    st = mgr._load_state()["rag-bge-small"]
    assert st["status"] == "failed"
    assert "SHA-256 mismatch" in (st.get("error") or "")


# ---------------------------------------------------------------------------
# 2. Bulk Multi-Key Import (.json / .env / Multi-Line) + Multi-Key Router Sync
# ---------------------------------------------------------------------------


def test_bulk_key_import_env_json_multiline_and_multi_key_router_sync(tmp_path: Path):
    vault = SecretsVault(tmp_path / "secrets.vault")
    store = SettingsStore(settings_path=tmp_path / "settings.json", vault=vault)
    router_db = tmp_path / "freeapi.db"
    _init_router_db(router_db)
    enc_hex = "a1b2c3d4" * 8  # 64 hex chars (32 bytes)

    groq_1 = "gsk_test_primary_key_1111111111"
    groq_2 = "gsk_test_backup_key_2222222222"
    nvidia_1 = "nvapi-test-nvidia-key-3333333333"
    google_1 = "AIzaSyTestGoogleKey444444444444"

    env_payload = (
        f"GROQ_API_KEY={groq_1}\n"
        f"GROQ_API_KEY_2={groq_2}\n"
        f"NVIDIA_API_KEY={nvidia_1}\n"
        f"GEMINI_API_KEY={google_1}\n"
        "# comment line\n"
        "UNKNOWN_THING=short\n"
    )

    # Dry-run preview returns masked keys only
    preview = store.import_bulk_keys(env_payload, dry_run=True)
    assert preview["dry_run"] is True
    assert preview["detected_count"] == 4
    preview_json = json.dumps(preview)
    for raw in (groq_1, groq_2, nvidia_1, google_1):
        assert raw not in preview_json

    # Commit import + sync to temp freeapi.db
    res = store.import_bulk_keys(
        env_payload,
        dry_run=False,
        router_db_path=router_db,
        router_encryption_key_hex=enc_hex,
    )
    assert res["imported_count"] == 4
    assert res["router_sync"]["synced"] is True
    assert res["router_sync"]["synced_key_counts"]["groq"] == 2
    assert res["router_sync"]["synced_key_counts"]["nvidia"] == 1
    assert res["router_sync"]["synced_key_counts"]["google"] == 1

    # Response must NEVER contain raw keys
    res_json = json.dumps(res)
    for raw in (groq_1, groq_2, nvidia_1, google_1):
        assert raw not in res_json

    # Verify both Groq keys are encrypted and decryptable in freeapi.db
    conn = sqlite3.connect(str(router_db))
    rows = conn.execute(
        "SELECT platform, label, encrypted_key, iv, auth_tag FROM api_keys WHERE platform = 'groq' ORDER BY label"
    ).fetchall()
    conn.close()
    assert len(rows) == 2
    assert rows[0][1] == "opensolen-vault:groq"
    assert rows[1][1] == "opensolen-vault:groq:2"
    key_bytes = bytes.fromhex(enc_hex)
    decrypted = {decrypt_router_api_key(r[2], r[3], r[4], key_bytes) for r in rows}
    assert decrypted == {groq_1, groq_2}

    active = get_router_active_platforms(db_path=router_db)
    assert active["available"] is True
    assert active["platform_counts"]["groq"] == 2

    # Verify JSON nested format + multi-line prefix auto-detection
    json_payload = json.dumps(
        {
            "keys": {
                "openrouter": ["sk-or-v1-testkey555555555555"],
                "groq": ["gsk_test_third_key_6666666666"],
            }
        }
    )
    parsed_json = parse_bulk_api_keys(json_payload)
    assert "openrouter" in parsed_json["grouped"]
    assert "groq" in parsed_json["grouped"]

    multiline = "gsk_plain_line_7777777777\nnvapi-plain-line-8888888888\nAIzaSyPlainLine999999999999\n"
    parsed_ml = parse_bulk_api_keys(multiline)
    assert set(parsed_ml["grouped"].keys()) == {"groq", "nvidia", "google"}


def test_import_keys_rest_endpoint_masks_secrets(tmp_path: Path, monkeypatch):
    vault = SecretsVault(tmp_path / "api_secrets.vault")
    test_store = SettingsStore(settings_path=tmp_path / "api_settings.json", vault=vault)
    monkeypatch.setattr("app.api.settings.settings_store", test_store)

    ipc_state.configure(ipc_token="task-c-test-ipc-token-123456")
    try:
        client = TestClient(app, client=("127.0.0.1", 50000))
        raw_key = "nvapi-endpoint-secret-9988776655"
        resp = client.post(
            "/api/settings/import-keys",
            headers={"X-OpenSolen-IPC-Token": "task-c-test-ipc-token-123456"},
            json={"content": f"NVIDIA_API_KEY={raw_key}\n", "dry_run": False},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["imported_count"] == 1
        assert body["providers"] == ["nvidia"]
        assert raw_key not in resp.text
    finally:
        ipc_state.reset()


# ---------------------------------------------------------------------------
# 3. Title Generator Reasoning-Leak Guard
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_title_generator_rejects_reasoning_leaks(monkeypatch):
    assert _clean_generated_title("The user says 'hello'. The user wants a greeting.") == ""
    assert _clean_generated_title("Okay, let's generate a short title for this.") == ""
    assert _clean_generated_title("Here is a title: Hello Greeting") == ""
    assert _clean_generated_title("I need to summarize this chat.") == ""
    assert _clean_generated_title("<think>The user says hello</think>Friendly Greeting") == "Friendly Greeting"

    async def fake_chat(_payload: dict[str, Any]):
        return (
            {
                "choices": [
                    {
                        "message": {
                            "content": "The user says 'hello'. The dialogue is a simple greeting."
                        }
                    }
                ]
            },
            "groq",
        )

    monkeypatch.setattr("app.services.chat.title_generator.freellmapi_client.achat_messages", fake_chat)
    title = await generate_title("hello")
    assert title == "Hello"


# ---------------------------------------------------------------------------
# 4. Filesystem Relative Path Coercion + Traversal Rejection
# ---------------------------------------------------------------------------


def test_filesystem_relative_path_resolution_and_traversal_rejection(tmp_path: Path):
    workspace = (tmp_path / "workspace").resolve()
    workspace.mkdir(parents=True, exist_ok=True)

    resolved = resolve_filesystem_tool_arguments(
        {"path": "agent-test/report.py", "paths": ["notes.md", "sub/data.json"]},
        workspace_dir=workspace,
    )
    assert resolved["path"] == str((workspace / "agent-test" / "report.py").resolve())
    assert resolved["paths"] == [
        str((workspace / "notes.md").resolve()),
        str((workspace / "sub" / "data.json").resolve()),
    ]

    with pytest.raises(ValueError, match="escapes workspace"):
        resolve_filesystem_tool_arguments(
            {"path": "../../Windows/System32"},
            workspace_dir=workspace,
        )

    with pytest.raises(ValueError, match="escapes workspace"):
        resolve_filesystem_tool_arguments(
            {"paths": ["ok.txt", "../outside.txt"]},
            workspace_dir=workspace,
        )


# ---------------------------------------------------------------------------
# 5. Fast Web Search Fallback When MCP Is Quarantined & Agent 429 Backoff
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_fast_web_search_falls_back_to_direct_python_when_mcp_quarantined(monkeypatch):
    async def fake_mcp_call(_name: str, _args: dict[str, Any]):
        return "Blocked: tool 'search' on 'duckduckgo' is quarantined.", False

    sample_domain = "example.org"
    sample_url = f"https://{sample_domain}/weather/amsterdam"

    async def fake_direct_search(query: str, **_kwargs):
        return [
            {
                "title": "Amsterdam Weather Forecast",
                "domain": sample_domain,
                "url": sample_url,
                "snippet": "Partly cloudy, 12C in Amsterdam.",
            }
        ]

    monkeypatch.setattr("app.services.research.mcp_manager.call_tool", fake_mcp_call)
    monkeypatch.setattr("app.services.research.direct_python_web_search", fake_direct_search)
    async def fake_no_weather(_q: str, **_kwargs):
        return None
    monkeypatch.setattr("app.services.research.fetch_live_weather_source", fake_no_weather)

    sources, warnings = await run_fast_web_search("weather in Amsterdam")
    assert len(sources) == 1
    assert sources[0]["domain"] == sample_domain
    assert warnings == []

    ddg_host = "duckduckgo.com"
    target_url = f"https://{sample_domain}/weather"
    sample_html = (
        f'<a class="result__a" href="//{ddg_host}/l/?uddg={quote(target_url, safe="")}">Amsterdam Weather</a>'
        '<a class="result__snippet">Current temperature is 12C.</a>'
    )
    parsed = _parse_ddg_html_results(sample_html, max_results=3)
    assert len(parsed) == 1
    assert parsed[0]["url"] == target_url


@pytest.mark.asyncio
async def test_agent_loop_retries_transient_429_with_backoff(monkeypatch):
    attempts = {"count": 0}

    async def fake_stream_with_fallback(_payload, _candidates):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise FreeLLMAPIError("HTTP 429 Too Many Requests: rate limit exceeded")
        yield ("auto", {"type": "meta", "routed_via": "groq"})
        yield (
            "auto",
            {
                "type": "delta",
                "content": "Recovered after brief backoff.",
                "chunk": {"choices": [{"finish_reason": "stop"}]},
            },
        )

    async def fast_wait_for(coro, timeout):
        coro.close()
        raise asyncio.TimeoutError()

    monkeypatch.setattr("app.services.chat.agent_loop._stream_with_fallback", fake_stream_with_fallback)
    monkeypatch.setattr("app.services.chat.agent_loop.asyncio.wait_for", fast_wait_for)
    monkeypatch.setattr("app.services.chat.agent_loop.mcp_manager.get_openai_tools", lambda **_kw: [])

    outcome = AgentLoopOutcome()
    events = []
    async for ev in run_agentic_stream(
        conversation_id="conv-429-test",
        assistant="opensolen",
        prompt_messages=[{"role": "user", "content": "Hello"}],
        model="auto",
        temperature=0.2,
        cancel_event=asyncio.Event(),
        outcome=outcome,
        persist_tool_messages=False,
        agent_mode=True,
    ):
        events.append(ev)

    assert attempts["count"] == 2
    assert outcome.error is None
    assert "Recovered after brief backoff." in outcome.final_text
