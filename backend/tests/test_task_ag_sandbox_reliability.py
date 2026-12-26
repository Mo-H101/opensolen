"""Permanent Task AG end-to-end & stress regression tests for Windows Sandbox reliability:
1. Kokoro EN pack manifest SHA-256 & staging cleanup on integrity failure.
2. Piper MSVC CRT DLL PATH injection on Windows.
3. Remote-Access `runtime-bind.json` path parity (Dev vs Installed) & `restart_required_for_bind` clearing.
4. Tailscale CGNAT (100.64.0.0/10) vs LAN (172.30.x.x) IP separation.
5. Single-provider (Groq-only) candidate filtering, per-model fallback, bounded retries (<=12, never 270),
   and rate-pressure deferral of background Quick-Model calls.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.api import network as network_api
from app.core.config import is_source_repo_root, resolve_app_data_dir, settings
from app.core.ipc import ipc_state
from app.services.chat.agent_loop import (
    AgentLoopOutcome,
    _stream_with_fallback,
    run_agentic_stream,
)
from app.services.chat.title_generator import generate_title
from app.services.llm.freellmapi_client import (
    FreeLLMAPIHTTPError,
    filter_configured_candidates,
    freellmapi_client,
)
from app.services.packs.download_manager import (
    PackDownloadManager,
    PackIntegrityError,
    load_packs_manifest,
)
from app.services.settings_store import RUNTIME_BIND_FILENAME, write_runtime_bind_host
from app.services.tts import _build_piper_subprocess_env, _synthesize_piper_cli_sync


# ---------------------------------------------------------------------------
# 1. Kokoro EN Pack SHA-256 & Staging Cleanup
# ---------------------------------------------------------------------------


def test_kokoro_manifest_sha256_matches_verified_upstream():
    manifest = load_packs_manifest()
    packs = {p["id"]: p for p in manifest["packs"]}
    assert "voice-en-kokoro" in packs
    kokoro = packs["voice-en-kokoro"]
    sha = str(kokoro["sha256"]).strip().lower()
    assert re.fullmatch(r"[0-9a-f]{64}", sha), f"Invalid SHA-256 format: {sha}"
    assert sha == "986f8279096a8feeba7debbb229c9d878cb52caed46ad53279b2a0557bf121d7"
    assert int(kokoro["expected_bytes"]) == 132371493


@pytest.mark.asyncio
async def test_pack_integrity_failure_cleans_staging_dir_for_clean_retry(tmp_path: Path):
    packs_root = tmp_path / "packs"
    mgr = PackDownloadManager(packs_root=packs_root)
    staging_dir = (mgr.staging_root / "voice-en-kokoro").resolve()
    staging_dir.mkdir(parents=True, exist_ok=True)
    stale_part = staging_dir / "voice-en-kokoro.part"
    stale_part.write_bytes(b"corrupt-partial-archive")

    async def _fake_stream(pack_id, url, part_path, **kwargs):
        part_path.parent.mkdir(parents=True, exist_ok=True)
        part_path.write_bytes(b"wrong-content-for-sha256")
        return "completed", 24

    with (
        patch.object(mgr, "check_disk_space", return_value={"free_bytes": 10**10}),
        patch.object(mgr, "_resolve_and_stream_download", side_effect=_fake_stream),
    ):
        with pytest.raises(PackIntegrityError):
            await mgr.download_and_install("voice-en-kokoro")

    assert not staging_dir.exists(), "Failed integrity check must wipe partial .staging directory"
    state = mgr._load_state().get("voice-en-kokoro") or {}
    assert state.get("status") == "failed"
    assert int(state.get("bytes_downloaded") or 0) == 0


# ---------------------------------------------------------------------------
# 2. Piper MSVC CRT DLL PATH Injection
# ---------------------------------------------------------------------------


def test_piper_subprocess_env_prepends_bundled_msvc_crt_dir(tmp_path: Path):
    crt_dir = tmp_path / "runtime" / "python"
    crt_dir.mkdir(parents=True, exist_ok=True)
    (crt_dir / "msvcp140.dll").write_bytes(b"MZ")
    (crt_dir / "vcruntime140.dll").write_bytes(b"MZ")
    fake_python = crt_dir / "python.exe"
    fake_python.write_bytes(b"MZ")
    fake_piper = tmp_path / "packs" / "voice-fa-piper" / "piper.exe"
    fake_piper.parent.mkdir(parents=True, exist_ok=True)
    fake_piper.write_bytes(b"MZ")

    with patch("app.services.tts.sys.executable", str(fake_python)):
        env = _build_piper_subprocess_env(fake_piper, base_env={"PATH": r"C:\Windows\System32"})

    path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
    path_entries = [p for p in env[path_key].split(os.pathsep) if p]
    assert Path(path_entries[0]).resolve() == crt_dir.resolve()
    assert sum(1 for k in env if k.upper() == "PATH") == 1


def test_synthesize_piper_cli_passes_crt_path_env(tmp_path: Path):
    crt_dir = tmp_path / "runtime" / "python"
    crt_dir.mkdir(parents=True, exist_ok=True)
    (crt_dir / "msvcp140.dll").write_bytes(b"MZ")
    fake_python = crt_dir / "python.exe"
    fake_python.write_bytes(b"MZ")

    piper_dir = tmp_path / "piper"
    piper_dir.mkdir(parents=True, exist_ok=True)
    exe_path = piper_dir / "piper.exe"
    exe_path.write_bytes(b"MZ")
    model_path = piper_dir / "fa_IR-amir-medium.onnx"
    model_path.write_bytes(b"onnx")
    config_path = piper_dir / "fa_IR-amir-medium.onnx.json"
    config_path.write_text(json.dumps({"audio": {"sample_rate": 22050}}), encoding="utf-8")

    captured_kwargs: dict = {}

    def _fake_run(cmd, **kwargs):
        captured_kwargs.update(kwargs)
        return SimpleNamespace(returncode=0, stdout=b"\x00\x01" * 100, stderr=b"")

    with (
        patch("app.services.tts.sys.executable", str(fake_python)),
        patch("app.services.tts._piper_client._verify_binary_sha256"),
        patch("app.services.tts.subprocess.run", side_effect=_fake_run),
    ):
        wav_bytes = _synthesize_piper_cli_sync(
            exe_path=exe_path,
            cleaned_text="سلام دنیا",
            voice_id="fa_IR-amir-medium",
            model_path=model_path,
            config_path=config_path,
            length_scale=1.0,
        )

    assert wav_bytes.startswith(b"RIFF")
    env = captured_kwargs.get("env") or {}
    path_key = next((k for k in env if k.upper() == "PATH"), "PATH")
    first_entry = env[path_key].split(os.pathsep)[0]
    assert Path(first_entry).resolve() == crt_dir.resolve()


# ---------------------------------------------------------------------------
# 3. Remote-Access `runtime-bind.json` Path Parity & Restart Banner Clearing
# ---------------------------------------------------------------------------


def test_runtime_bind_path_parity_dev_and_installed_layouts(tmp_path: Path):
    # A. Dev source-repo checkout: <repo>/backend/app/main.py -> <repo>/data/runtime-bind.json
    dev_repo = tmp_path / "dev-repo"
    (dev_repo / "backend" / "app").mkdir(parents=True, exist_ok=True)
    (dev_repo / "backend" / "app" / "main.py").write_text("# dev\n", encoding="utf-8")
    assert is_source_repo_root(dev_repo) is True
    dev_data_dir = resolve_app_data_dir(runtime_root=dev_repo, env={}, platform="win32")
    assert dev_data_dir == (dev_repo / "data").resolve()
    dev_bind = write_runtime_bind_host("0.0.0.0", data_dir=dev_data_dir)
    assert dev_bind == (dev_repo / "data" / RUNTIME_BIND_FILENAME).resolve()
    assert json.loads(dev_bind.read_text(encoding="utf-8")) == {"bind_host": "0.0.0.0"}

    # B. Installed packaged layout: <install>/runtime/python/python.exe + <install>/runtime/backend/app/main.py
    # Python's REPO_ROOT is <install>/runtime -> MUST NOT match source repo root; resolves to %LOCALAPPDATA%\OpenSolen
    install_runtime = tmp_path / "ProgramFiles" / "OpenSolen" / "runtime"
    (install_runtime / "python").mkdir(parents=True, exist_ok=True)
    (install_runtime / "python" / "python.exe").write_bytes(b"MZ")
    (install_runtime / "backend" / "app").mkdir(parents=True, exist_ok=True)
    (install_runtime / "backend" / "app" / "main.py").write_text("# packaged\n", encoding="utf-8")
    local_app_data = tmp_path / "LocalAppData"
    assert is_source_repo_root(install_runtime) is False
    installed_data_dir = resolve_app_data_dir(
        runtime_root=install_runtime,
        env={"LOCALAPPDATA": str(local_app_data)},
        platform="win32",
    )
    assert installed_data_dir == (local_app_data / "OpenSolen").resolve()
    installed_bind = write_runtime_bind_host("0.0.0.0", data_dir=installed_data_dir)
    assert installed_bind == (local_app_data / "OpenSolen" / RUNTIME_BIND_FILENAME).resolve()


def test_remote_access_restart_required_clears_when_bound_to_all_interfaces(monkeypatch):
    monkeypatch.setenv("OPENSOLEN_BIND_HOST", "0.0.0.0")
    prev_bound_host = ipc_state.bound_host
    ipc_state.set_bound_host("0.0.0.0")
    try:
        with (
            patch.object(
                network_api.settings_store,
                "load_raw",
                return_value={"privacy": {"remote_access_enabled": True, "opensolen_host": "0.0.0.0"}},
            ),
            patch.object(
                network_api.settings_store,
                "get_masked_secrets",
                return_value={"remote_passphrase": {"configured": True}},
            ),
            patch.object(
                network_api,
                "_probe_tailscale_status",
                return_value={
                    "installed": True,
                    "connected": True,
                    "ip": "100.100.175.44",
                    "ip_url": "http://100.100.175.44:8080",
                    "dns_name": None,
                    "https_url": None,
                    "serve_active": False,
                },
            ),
            patch.object(network_api, "_detect_lan_ipv4", return_value="172.30.70.170"),
        ):
            payload = network_api._build_remote_access_payload()
    finally:
        ipc_state.set_bound_host(prev_bound_host)

    assert payload["active_bind_host"] == "0.0.0.0"
    assert payload["restart_required_for_bind"] is False
    assert payload["tailscale_ip"] == "100.100.175.44"
    assert payload["tailscale_url"] == "http://100.100.175.44:8080"
    assert payload["lan_ip"] == "172.30.70.170"
    assert payload["lan_url"] == "http://172.30.70.170:8080"


# ---------------------------------------------------------------------------
# 4. Tailscale IPv4 Separation (`100.64.0.0/10` vs LAN `172.30.x.x`)
# ---------------------------------------------------------------------------


def test_tailscale_probe_extracts_cgnat_ip_and_rejects_lan_ip():
    # Even if `tailscale status --json` fails, `tailscale ip -4` extracts 100.100.175.44 cleanly
    def _fake_cli(argv, timeout=1.5):
        if "status" in argv:
            return False, None, "status failed"
        if "ip" in argv:
            return True, "172.30.70.170\n100.100.175.44\n", ""
        return False, None, "unexpected"

    with (
        patch.object(network_api, "_find_tailscale_binary", return_value=r"C:\Program Files\Tailscale\tailscale.exe"),
        patch.object(network_api, "_run_cli_json", side_effect=_fake_cli),
    ):
        ts = network_api._probe_tailscale_status(8080)

    assert ts["connected"] is True
    assert ts["ip"] == "100.100.175.44"
    assert ts["ip_url"] == "http://100.100.175.44:8080"

    # Never accept LAN IPv4 addresses as Tailscale IPs
    assert network_api._is_tailscale_ipv4("172.30.70.170") is None
    assert network_api._is_tailscale_ipv4("192.168.1.50") is None
    assert network_api._is_tailscale_ipv4("100.100.175.44") == "100.100.175.44"


# ---------------------------------------------------------------------------
# 5. Single-Provider (Groq-Only) Cooldown & 90-Model Storm Stress Tests
# ---------------------------------------------------------------------------


def _build_90_unconfigured_catalog() -> list[str]:
    unconfigured_providers = [
        "nvidia", "google", "openrouter", "cerebras", "cloudflare",
        "cohere", "mistral", "deepseek", "openai", "anthropic",
        "huggingface", "sambanova", "together", "fireworks",
    ]
    models: list[str] = ["fusion", "claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-4-5"]
    for plat in unconfigured_providers:
        for i in range(6):
            models.append(f"{plat}/model-{i}")
    models.extend([
        "groq/compound",
        "groq/llama-3.3-70b-versatile",
        "groq/qwen/qwen3-32b",
        "groq/llama-3.1-8b-instant",
    ])
    return models


@pytest.mark.asyncio
async def test_single_provider_groq_fallback_zero_unconfigured_calls_and_per_model_recovery():
    catalog_90 = _build_90_unconfigured_catalog()
    freellmapi_client.reset_model_catalog_cache()
    freellmapi_client.reset_rate_pressure()
    freellmapi_client.set_cached_model_ids(catalog_90)

    called_models: list[str] = []

    async def _fake_stream(payload: dict):
        model = str(payload.get("model") or "")
        called_models.append(model)
        # First Groq model returns 429 -> second Groq model succeeds immediately
        if model == "groq/llama-3.3-70b-versatile":
            raise FreeLLMAPIHTTPError(429, "Rate limit exceeded for groq/llama-3.3-70b-versatile")
        yield {"type": "meta", "routed_via": model}
        yield {"type": "delta", "content": "Hello from fallback Groq model!", "reasoning": None, "tool_calls": None, "chunk": {}}

    with (
        patch(
            "app.services.llm.router_key_sync.get_router_active_platforms",
            return_value={"available": True, "platforms": ["groq"]},
        ),
        patch.object(freellmapi_client, "achat_stream_messages", side_effect=_fake_stream),
    ):
        chunks = []
        async for used_model, chunk in _stream_with_fallback(
            {"messages": [{"role": "user", "content": "hi"}]},
            catalog_90 + ["auto"],
        ):
            chunks.append((used_model, chunk))

    assert called_models[0] == "groq/llama-3.3-70b-versatile"
    assert called_models[1] == "groq/qwen/qwen3-32b"
    assert len(called_models) == 2
    assert all(m.startswith("groq/") for m in called_models), f"Unconfigured provider called: {called_models}"
    assert any(c.get("content") == "Hello from fallback Groq model!" for _, c in chunks)
    freellmapi_client.reset_model_catalog_cache()


@pytest.mark.asyncio
async def test_all_groq_models_rate_limited_is_bounded_and_defers_title_generation():
    catalog_90 = _build_90_unconfigured_catalog()
    freellmapi_client.reset_model_catalog_cache()
    freellmapi_client.reset_rate_pressure()
    freellmapi_client.set_cached_model_ids(catalog_90)

    called_models: list[str] = []

    async def _always_429(payload: dict):
        model = str(payload.get("model") or "")
        called_models.append(model)
        freellmapi_client.mark_rate_pressure(30.0)
        raise FreeLLMAPIHTTPError(429, "Rate limit / cooldown active")
        yield  # pragma: no cover

    outcome = AgentLoopOutcome()
    with (
        patch(
            "app.services.llm.router_key_sync.get_router_active_platforms",
            return_value={"available": True, "platforms": ["groq"]},
        ),
        patch.object(freellmapi_client, "achat_stream_messages", side_effect=_always_429),
        patch("app.services.chat.agent_loop.compact_chat_history", new=AsyncMock(side_effect=lambda msgs, **kw: msgs)),
    ):
        events = []
        with pytest.raises(FreeLLMAPIHTTPError):
            async for ev_name, ev_payload in run_agentic_stream(
                conversation_id="conv-ag-stress",
                assistant="solen",
                prompt_messages=[{"role": "user", "content": "hello"}],
                model="auto",
                model_candidates=["auto"],
                temperature=0.3,
                cancel_event=asyncio.Event(),
                outcome=outcome,
                persist_tool_messages=False,
            ):
                events.append((ev_name, ev_payload))

    # Must NEVER spam 270 calls or touch unconfigured providers
    assert len(called_models) <= 12, f"Expected bounded attempts <= 12, got {len(called_models)}: {called_models}"
    assert all(m.startswith("groq/") or m == "auto" for m in called_models), (
        f"Unconfigured provider model attempted: {called_models}"
    )
    assert freellmapi_client.is_under_rate_pressure() is True

    # Background title generation must defer gracefully without hitting the router while under rate pressure
    with patch.object(freellmapi_client, "achat_messages", new=AsyncMock()) as mock_chat:
        title = await generate_title(
            "Explain Python decorators",
            assistant_reply="Decorators wrap functions to extend behavior.",
        )
        assert mock_chat.await_count == 0
        assert title

    freellmapi_client.reset_model_catalog_cache()
    freellmapi_client.reset_rate_pressure()
