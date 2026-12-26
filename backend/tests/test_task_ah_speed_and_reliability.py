"""
Task AH — Unmocked Automated Regression Gates:
  - G-01: Subprocess import purity & telemetry guard gate (`app.main`)
  - DPAPI-Vault `0.0.0.0` startup auth + unbrickable `127.0.0.1` fallback + strict mode
  - G-04: Live Uvicorn `< 250ms` SSE tail-latency gate with 5-second slow post-turn worker
  - Title truncation & `<think>` stripping regression test (`"Greeting and"`)
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import Any, AsyncIterator

import httpx
import pytest
import uvicorn

from app.api import chat as chat_api
from app.core.config import settings
from app.core.ipc import resolve_safe_bind_host
from app.core.vault import SecretsVault
from app.main import app
from app.services.auth import hash_passphrase, is_remote_auth_configured
from app.services.chat.agent_loop import AgentLoopOutcome
from app.services.chat.title_generator import _clean_generated_title, generate_title
from app.services.llm.freellmapi_client import freellmapi_client

BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_g01_import_purity_and_telemetry_subprocess_gate():
    """G-01: Importing `app.main` in a fresh subprocess must NOT load heavy native libraries."""
    probe = (
        "import json, os, sys, time; "
        "t0 = time.perf_counter(); "
        "import app.main; "
        "elapsed_ms = (time.perf_counter() - t0) * 1000.0; "
        "heavy = {'chromadb', 'onnxruntime', 'sherpa_onnx', 'pypdfium2', 'numpy'}; "
        "loaded = sorted(heavy & set(sys.modules)); "
        "print(json.dumps({"
        "'elapsed_ms': round(elapsed_ms, 1), "
        "'loaded_heavy': loaded, "
        "'ort': os.environ.get('ORT_DISABLE_TELEMETRY'), "
        "'chroma': os.environ.get('ANONYMIZED_TELEMETRY')"
        "}))"
    )
    env = os.environ.copy()
    env.pop("ORT_DISABLE_TELEMETRY", None)
    env.pop("ANONYMIZED_TELEMETRY", None)

    proc = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=str(BACKEND_DIR),
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["loaded_heavy"] == [], f"Heavy modules eagerly imported: {result['loaded_heavy']}"
    assert result["ort"] == "1"
    assert result["chroma"] == "False"
    assert result["elapsed_ms"] < 2500.0, f"app.main import too slow: {result['elapsed_ms']}ms"


def test_0_0_0_0_dpapi_vault_auth_and_safe_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """
    Verify:
      1. Zero env vars + Argon2id hash ONLY in `secrets.vault` -> `0.0.0.0` is permitted.
      2. Zero env vars + empty vault -> non-strict fallback safely downgrades to `127.0.0.1`
         and rewrites `runtime-bind.json` instead of crashing.
      3. Zero env vars + empty vault + `strict=True` -> raises `RuntimeError`.
    """
    vault_file = tmp_path / "secrets.vault"
    monkeypatch.setattr(settings, "opensolen_data_dir", str(tmp_path))
    monkeypatch.setattr(settings, "opensolen_vault_path", str(vault_file))
    monkeypatch.setattr(settings, "opensolen_access_passphrase_hash", "")
    monkeypatch.setattr(settings, "opensolen_access_token", "")

    # Seed runtime-bind.json with 0.0.0.0 while no passphrase exists anywhere
    runtime_bind = tmp_path / "runtime-bind.json"
    runtime_bind.write_text(json.dumps({"bind_host": "0.0.0.0"}), encoding="utf-8")

    assert is_remote_auth_configured() is False

    # Strict mode MUST still raise RuntimeError
    with pytest.raises(RuntimeError, match="Refusing to bind non-loopback host"):
        resolve_safe_bind_host("0.0.0.0", strict=True, data_dir=tmp_path)

    # Non-strict desktop mode MUST self-heal to 127.0.0.1 and rewrite runtime-bind.json
    effective_host, downgraded = resolve_safe_bind_host("0.0.0.0", strict=False, data_dir=tmp_path)
    assert effective_host == "127.0.0.1"
    assert downgraded is True
    assert json.loads(runtime_bind.read_text(encoding="utf-8"))["bind_host"] == "127.0.0.1"

    # Now store Argon2id hash ONLY in the DPAPI vault (zero env vars)
    vault = SecretsVault(vault_path=vault_file)
    vault.set("OPENSOLEN_ACCESS_PASSPHRASE_HASH", hash_passphrase("vault-only-passphrase-2026"))

    assert is_remote_auth_configured() is True
    effective_host_2, downgraded_2 = resolve_safe_bind_host("0.0.0.0", strict=True, data_dir=tmp_path)
    assert effective_host_2 == "0.0.0.0"
    assert downgraded_2 is False


@pytest.mark.asyncio
async def test_g04_live_uvicorn_sse_tail_latency_under_250ms(monkeypatch: pytest.MonkeyPatch):
    """
    G-04: Boot a real uvicorn.Server on 127.0.0.1:0 with a 5-second slow title & memory worker.
    Stream `/api/chat/stream` over real loopback TCP and assert:
      - (t_done - t_last_token) < 0.250s
      - (t_eof  - t_last_token) < 0.250s
    """
    async def _fast_agent_stream(**kwargs) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        outcome: AgentLoopOutcome = kwargs["outcome"]
        outcome.routed_via = "test/fast-model"
        yield "meta", {"routed_via": "test/fast-model"}
        yield "token", {"content": "Hello "}
        yield "token", {"content": "world!"}
        outcome.final_text = "Hello world!"

    async def _slow_generate_title(*args, **kwargs) -> str:
        await asyncio.sleep(5.0)
        return "Slow Async Title"

    async def _slow_extract_memory(*args, **kwargs) -> dict[str, Any]:
        await asyncio.sleep(5.0)
        return {"captured_facts": [], "pending_directives": [], "active_directives": []}

    monkeypatch.setattr(chat_api, "run_agentic_stream", _fast_agent_stream)
    monkeypatch.setattr(chat_api, "generate_title", _slow_generate_title)
    monkeypatch.setattr(
        "app.services.personal_intelligence.extract_and_consolidate_turn",
        _slow_extract_memory,
    )

    async def _fake_cached_models(*args, **kwargs):
        return ["auto"]

    monkeypatch.setattr(freellmapi_client, "aget_cached_model_ids", _fake_cached_models)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]

    from app.core.ipc import ipc_state
    ipc_state.set_bound_port(port)

    config = uvicorn.Config(app=app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config=config)
    server_task = asyncio.create_task(server.serve(sockets=[sock]))

    try:
        # Wait until live Uvicorn is accepting connections
        deadline = time.perf_counter() + 10.0
        while not server.started and time.perf_counter() < deadline:
            await asyncio.sleep(0.02)
        assert server.started, "Live Uvicorn server failed to start"

        t_last_token: float | None = None
        t_done: float | None = None
        current_event: str | None = None

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=15.0) as client:
            async with client.stream(
                "POST",
                "/api/chat/stream",
                headers={"Origin": f"http://127.0.0.1:{port}"},
                json={"message": "Hello there!", "assistant": "general", "model": "auto"},
            ) as resp:
                assert resp.status_code == 200
                assert "no-cache" in resp.headers.get("cache-control", "").lower()
                assert resp.headers.get("x-accel-buffering", "").lower() == "no"
                async for line in resp.aiter_lines():
                    if line.startswith("event:"):
                        current_event = line.split(":", 1)[1].strip()
                    elif line.startswith("data:"):
                        now = time.perf_counter()
                        if current_event == "token":
                            t_last_token = now
                        elif current_event == "done":
                            t_done = now
            t_eof = time.perf_counter()

        assert t_last_token is not None, "Expected at least one SSE token event"
        assert t_done is not None, "Expected SSE done event"
        done_delta = t_done - t_last_token
        eof_delta = t_eof - t_last_token
        print(
            f"\n[G-04 LIVE UVICORN] t_done - t_last_token = {done_delta * 1000:.2f}ms | "
            f"t_eof - t_last_token = {eof_delta * 1000:.2f}ms"
        )
        assert done_delta < 0.250, f"SSE done tail latency too high: {done_delta * 1000:.1f}ms"
        assert eof_delta < 0.250, f"SSE EOF tail latency too high: {eof_delta * 1000:.1f}ms"
    finally:
        server.should_exit = True
        try:
            await asyncio.wait_for(server_task, timeout=5.0)
        except Exception:
            server_task.cancel()
        try:
            sock.close()
        except OSError:
            pass


@pytest.mark.asyncio
async def test_title_generator_max_tokens_think_stripping_and_no_truncation(
    monkeypatch: pytest.MonkeyPatch,
):
    """Assert `generate_title` uses >= 40 max_tokens, strips <think>, and rejects 'Greeting and'."""
    captured_payloads: list[dict[str, Any]] = []

    async def _fake_chat(payload: dict[str, Any]):
        captured_payloads.append(payload)
        return (
            {"choices": [{"message": {"content": "<think>thinking...</think>\nGreeting and"}}]},
            "test/model",
        )

    monkeypatch.setattr(freellmapi_client, "is_under_rate_pressure", lambda: False)
    monkeypatch.setattr(freellmapi_client, "achat_messages", _fake_chat)

    # Direct cleaner check: "Greeting and" must be rejected (returns "")
    assert _clean_generated_title("Greeting and") == ""
    assert _clean_generated_title("<think>reasoning</think>\nPython Async Guide") == "Python Async Guide"

    # End-to-end generate_title check: falls back cleanly instead of returning "Greeting and"
    title = await generate_title("Hello, how are you doing today?", assistant_reply="I am doing great!")
    assert captured_payloads, "Expected LLM title call"
    assert int(captured_payloads[0]["max_tokens"]) >= 40
    assert title != "Greeting and"
    assert not title.lower().endswith(" and")
