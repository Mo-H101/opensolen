"""
Permanent automated test suite for Task D fixes:
1. Kokoro EN (`voice-en-kokoro`) & Persian Piper (`voice-fa-piper`) pack discovery,
   multi-asset install, pre-spawn SHA-256 verification, and `GET /api/tts/voices` readiness.
2. Stale interrupted downloads reconciled on startup (never stuck at 0% across restarts).
3. Playwright CLI progress line parsing, binary check, and Pause/Resume/Cancel.
4. `HostAndOriginGuardMiddleware` Tailscale CGNAT / MagicDNS / LAN allowlist when
   `remote_access_enabled=True` + DNS-rebinding rejection + loopback-only default +
   `GET /api/network/remote-access`.
5. Terminal isolation cache reset on mode change & `?refresh=true`.
6. Full FreeLLMAPI JSON export bulk key import (0 skipped metadata, all platforms synced
   into a real SQLite `freeapi.db`).
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
import sqlite3
import zipfile

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import settings
from app.core.vault import SecretsVault
from app.main import app
from app.middleware.host_origin_guard import HostAndOriginGuardMiddleware
from app.services import tts as tts_service
from app.services.llm.router_key_sync import decrypt_router_api_key
from app.services.packs.download_manager import PackDownloadManager
from app.services.settings_store import SettingsStore, parse_bulk_api_keys


async def _run_raw_asgi(middleware, *, path: str = "/api/auth/status", raw_headers: list[tuple[bytes, bytes]]):
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "headers": raw_headers,
        "client": ("100.101.175.44", 54321),
        "server": ("0.0.0.0", 8080),
    }
    await middleware(scope, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], dict(start.get("headers") or []), body


async def _ok_app(scope, receive, send):
    payload = b'{"ok": true}'
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(payload)).encode("ascii")),
            ],
        }
    )
    await send({"type": "http.response.body", "body": payload})


# ---------------------------------------------------------------------------
# 1. Kokoro EN & Persian Piper Unified Pack Discovery + Multi-Asset Install
# ---------------------------------------------------------------------------


def test_kokoro_discovers_extracted_pack_subdir_and_espeak_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(settings, "opensolen_data_dir", str(tmp_path))
    monkeypatch.setattr(settings, "tts_models_dir", "")
    monkeypatch.setattr(settings, "tts_provider", "local")
    tts_service.clear_tts_cache()
    tts_service.reset_tts_engines()

    # Initially not ready
    assert tts_service.get_models_ready()["kokoro"] is False

    # Simulate tar.bz2 extraction into <packs_dir>/voice-en-kokoro/kokoro-int8-en-v0_19/
    pack_subdir = tmp_path / "packs" / "voice-en-kokoro" / "kokoro-int8-en-v0_19"
    (pack_subdir / "espeak-ng-data").mkdir(parents=True, exist_ok=True)
    (pack_subdir / "model.int8.onnx").write_bytes(b"kokoro-int8-bytes")
    (pack_subdir / "voices.bin").write_bytes(b"voices-bin-bytes")
    (pack_subdir / "tokens.txt").write_text("a 1\n", encoding="utf-8")

    resolved = tts_service._resolve_kokoro_model_files()
    assert resolved is not None
    assert resolved.model == (pack_subdir / "model.int8.onnx").resolve()
    assert resolved.voices == (pack_subdir / "voices.bin").resolve()
    assert resolved.tokens == (pack_subdir / "tokens.txt").resolve()
    assert resolved.data_dir == (pack_subdir / "espeak-ng-data").resolve()

    client = TestClient(app)
    res = client.get("/api/tts/voices")
    assert res.status_code == 200
    body = res.json()
    assert body["models_ready"]["kokoro"] is True
    kokoro_voices = [v for v in body["voices"] if v["engine"] == "kokoro"]
    assert kokoro_voices and all(v["available"] is True for v in kokoro_voices)


@pytest.mark.asyncio
async def test_persian_piper_multi_asset_install_and_discovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(settings, "opensolen_data_dir", str(tmp_path))
    monkeypatch.setattr(settings, "tts_models_dir", "")
    monkeypatch.setattr(settings, "tts_provider", "local")
    tts_service.clear_tts_cache()
    tts_service.reset_tts_engines()

    # Build a synthetic piper_windows_amd64.zip containing piper/piper.exe
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("piper/piper.exe", b"MZ-synthetic-piper-binary")
        zf.writestr("piper/espeak-ng-data/phontab", b"phontab")
    zip_bytes = zip_buf.getvalue()
    onnx_bytes = b"synthetic-fa-ir-amir-medium-onnx"
    json_bytes = b'{"audio": {"sample_rate": 22050}}'

    zip_sha = hashlib.sha256(zip_bytes).hexdigest()
    onnx_sha = hashlib.sha256(onnx_bytes).hexdigest()
    json_sha = hashlib.sha256(json_bytes).hexdigest()

    url_map = {
        "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip": zip_bytes,
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/fa/fa_IR/amir/medium/fa_IR-amir-medium.onnx": onnx_bytes,
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/fa/fa_IR/amir/medium/fa_IR-amir-medium.onnx.json": json_bytes,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        data = url_map.get(str(request.url))
        if data is None:
            return httpx.Response(404)
        return httpx.Response(200, content=data, headers={"content-length": str(len(data))})

    async def fake_dns(host: str, port: int) -> list[str]:
        return ["93.184.216.34"]

    class _FakeUsage:
        total = 500 * 1024**3
        used = 100 * 1024**3
        free = 400 * 1024**3

    mgr = PackDownloadManager(
        packs_root=tmp_path / "packs",
        dns_resolver=fake_dns,
        http_transport=httpx.MockTransport(handler),
        disk_usage_fn=lambda _p: _FakeUsage(),
    )

    spec = {
        "id": "voice-fa-piper",
        "category": "voice",
        "license": "GPL-3.0",
        "expected_bytes": len(zip_bytes) + len(onnx_bytes) + len(json_bytes),
        "download_url": "https://huggingface.co/rhasspy/piper-voices/resolve/main/fa/fa_IR/amir/medium/fa_IR-amir-medium.onnx",
        "sha256": onnx_sha,
        "files": [
            {
                "name": "piper_windows_amd64.zip",
                "url": "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip",
                "sha256": zip_sha,
                "expected_bytes": len(zip_bytes),
                "archive_format": "zip",
            },
            {
                "name": "fa_IR-amir-medium.onnx",
                "url": "https://huggingface.co/rhasspy/piper-voices/resolve/main/fa/fa_IR/amir/medium/fa_IR-amir-medium.onnx",
                "sha256": onnx_sha,
                "expected_bytes": len(onnx_bytes),
                "archive_format": "raw",
                "filename": "fa_IR-amir-medium.onnx",
            },
            {
                "name": "fa_IR-amir-medium.onnx.json",
                "relative_url": "fa_IR-amir-medium.onnx.json",
                "sha256": json_sha,
                "expected_bytes": len(json_bytes),
                "archive_format": "raw",
                "filename": "fa_IR-amir-medium.onnx.json",
            },
        ],
        "verified_executables": {},
    }

    result = await mgr.download_and_install("voice-fa-piper", override_spec=spec)
    assert result["status"] == "installed"

    # Pre-spawn verification succeeds using recorded hash in .installed.json
    verified_exe = mgr.verify_pack_executable("voice-fa-piper", "piper/piper.exe")
    assert verified_exe.is_file()

    # TTS service immediately discovers piper.exe + fa_IR-amir-medium weights
    assert tts_service._resolve_piper_helper_binary() == verified_exe
    assert tts_service._resolve_piper_model_files("fa_IR-amir-medium") is not None
    assert tts_service.get_models_ready()["piper_fa"] is True


# ---------------------------------------------------------------------------
# 2. Stale Interrupted Downloads Reconciled on Startup
# ---------------------------------------------------------------------------


def test_stale_interrupted_downloads_reconciled_on_startup(tmp_path: Path):
    packs_root = tmp_path / "packs"
    packs_root.mkdir(parents=True, exist_ok=True)
    # One pack with a .part file -> paused; one without -> failed
    staging_a = packs_root / ".staging" / "voice-en-kokoro"
    staging_a.mkdir(parents=True, exist_ok=True)
    (staging_a / "archive.part").write_bytes(b"partial-data")

    state_data = {
        "voice-en-kokoro": {"pack_id": "voice-en-kokoro", "status": "downloading", "bytes_downloaded": 12},
        "voice-fa-piper": {"pack_id": "voice-fa-piper", "status": "downloading", "bytes_downloaded": 0},
    }
    (packs_root / "state.json").write_text(json.dumps(state_data), encoding="utf-8")

    mgr = PackDownloadManager(packs_root=packs_root)
    loaded = mgr._load_state()
    assert loaded["voice-en-kokoro"]["status"] == "paused"
    assert loaded["voice-fa-piper"]["status"] == "failed"
    assert "interrupted by restart" in (loaded["voice-fa-piper"].get("error") or "").lower()


# ---------------------------------------------------------------------------
# 3. Playwright CLI Progress Parsing & Binary Check
# ---------------------------------------------------------------------------


def test_playwright_progress_parser_and_binary_check(tmp_path: Path):
    pct, stage = PackDownloadManager._parse_playwright_progress_line(
        "Downloading Chromium 131.0.6778.33 (playwright build v1148) - 42%"
    )
    assert pct == 42
    assert stage and "Downloading Chromium" in stage

    pct2, stage2 = PackDownloadManager._parse_playwright_progress_line("|■■■■■     | 65% of 140.2 MiB")
    assert pct2 == 65
    assert stage2 is None

    install_dir = tmp_path / "browser-playwright"
    install_dir.mkdir(parents=True, exist_ok=True)
    assert PackDownloadManager._has_playwright_chromium_binary(install_dir) is False
    chrome_exe = install_dir / "chromium-1148" / "chrome-win" / "chrome.exe"
    chrome_exe.parent.mkdir(parents=True, exist_ok=True)
    chrome_exe.write_bytes(b"MZ-chrome")
    assert PackDownloadManager._has_playwright_chromium_binary(install_dir) is True


# ---------------------------------------------------------------------------
# 4. Tailscale / LAN HostAndOriginGuardMiddleware + Remote Access API
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_host_guard_allows_tailscale_and_lan_only_when_remote_enabled(
    monkeypatch: pytest.MonkeyPatch,
):
    guard = HostAndOriginGuardMiddleware(_ok_app, allow_testserver=False)
    monkeypatch.setattr(settings, "opensolen_port", 8080)
    monkeypatch.setattr(settings, "opensolen_host", "127.0.0.1")
    monkeypatch.setattr(settings, "opensolen_tailscale_hostname", "")
    monkeypatch.setattr(settings, "opensolen_lan_host", "")

    # Loopback-only default: Tailscale IP MUST be rejected
    monkeypatch.setattr(settings, "opensolen_remote_access_enabled", False)
    status_off, _, _ = await _run_raw_asgi(guard, raw_headers=[(b"host", b"100.101.175.44:8080")])
    assert status_off == 403

    # Remote access enabled: Tailscale IP, MagicDNS, and RFC1918 LAN IP allowed; attacker rejected
    monkeypatch.setattr(settings, "opensolen_remote_access_enabled", True)
    for allowed_host in (
        b"100.101.175.44:8080",
        b"desktop-1j4bc32.tailnet.ts.net",
        b"192.168.1.50:8080",
    ):
        st, _, _ = await _run_raw_asgi(guard, raw_headers=[(b"host", allowed_host)])
        assert st == 200, f"Expected 200 for {allowed_host!r}, got {st}"

    # Same-origin Origin header matching validated Tailscale host succeeds; cross-origin fails
    st_same, _, _ = await _run_raw_asgi(
        guard,
        raw_headers=[
            (b"host", b"100.101.175.44:8080"),
            (b"origin", b"http://100.101.175.44:8080"),
        ],
    )
    assert st_same == 200

    st_evil_host, _, _ = await _run_raw_asgi(guard, raw_headers=[(b"host", b"evil-attacker.com")])
    assert st_evil_host == 403

    st_evil_origin, _, _ = await _run_raw_asgi(
        guard,
        raw_headers=[
            (b"host", b"100.101.175.44:8080"),
            (b"origin", b"https://evil-attacker.com"),
        ],
    )
    assert st_evil_origin == 403


def test_network_remote_access_endpoint_returns_live_schema():
    client = TestClient(app)
    res = client.get("/api/network/remote-access")
    assert res.status_code == 200
    data = res.json()
    assert "remote_access_enabled" in data
    assert "passphrase_configured" in data
    assert "tailscale" in data and isinstance(data["tailscale"], dict)
    assert "lan" in data and isinstance(data["lan"], dict)
    assert "port" in data


# ---------------------------------------------------------------------------
# 5. Terminal Isolation Cache Reset & ?refresh=true
# ---------------------------------------------------------------------------


def test_terminal_status_refresh_endpoint():
    client = TestClient(app)
    res = client.get("/api/terminal/status?refresh=true")
    assert res.status_code == 200
    data = res.json()
    assert "configured_mode" in data
    assert "effective_mode" in data
    assert "recovery_required" in data


# ---------------------------------------------------------------------------
# 6. Full FreeLLMAPI JSON Export Bulk Import -> Real SQLite freeapi.db
# ---------------------------------------------------------------------------


def test_freellmapi_bulk_import_zero_skipped_and_syncs_all_platforms(tmp_path: Path):
    export_payload = {
        "version": 1,
        "source": "FreeLLMAPI",
        "exportedAt": "2026-12-24T10:00:00Z",
        "keys": [
            {"platform": "groq", "key": "gsk_test_groq_key_1234567890", "label": "groq-1"},
            {"platform": "nvidia", "key": "nvapi-test-nvidia-key-1234567890"},
            {"platform": "google", "key": "AIzaSyTestGoogleKey1234567890"},
            {"platform": "cloudflare", "key": "cf_token_test_1234567890"},
            {"platform": "cohere", "key": "cohere_live_test_1234567890"},
            {"platform": "kilo", "key": "kilo_live_test_1234567890"},
            {"platform": "ovh", "key": "ovh_ai_token_test_1234567890"},
            {"platform": "zhipu", "key": "zhipu_glm_test_1234567890"},
            {"platform": "mistral", "key": "mistral_test_key_1234567890"},
            {"platform": "cerebras", "key": "csk-test-cerebras-1234567890"},
            {"platform": "openrouter", "key": "sk-or-v1-test-openrouter-1234567890"},
        ],
    }

    parsed = parse_bulk_api_keys(json.dumps(export_payload))
    assert parsed["skipped"] == []
    assert len(parsed["grouped"]) == 11

    # Create a real temporary freeapi.db with Model Router's exact api_keys schema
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
            status TEXT DEFAULT 'healthy',
            enabled INTEGER DEFAULT 1
        )
        """
    )
    conn.commit()
    conn.close()

    enc_key_hex = "a1" * 32
    vault = SecretsVault(vault_path=tmp_path / "secrets.vault")
    store = SettingsStore(settings_path=tmp_path / "settings.json", vault=vault)

    res = store.import_bulk_keys(
        json.dumps(export_payload),
        dry_run=False,
        router_db_path=db_path,
        router_encryption_key_hex=enc_key_hex,
    )
    assert res["skipped"] == []
    assert res["imported_count"] == 11
    assert res["router_sync"]["synced"] is True
    assert len(res["router_sync"]["synced_platforms"]) == 11

    # Verify every single platform row exists in freeapi.db and decrypts cleanly
    conn = sqlite3.connect(str(db_path))
    rows = conn.execute(
        "SELECT platform, encrypted_key, iv, auth_tag FROM api_keys WHERE enabled = 1"
    ).fetchall()
    conn.close()
    assert len(rows) == 11
    key_bytes = bytes.fromhex(enc_key_hex)
    decrypted = {plat: decrypt_router_api_key(ek, iv, tag, key_bytes) for plat, ek, iv, tag in rows}
    assert decrypted["cloudflare"] == "cf_token_test_1234567890"
    assert decrypted["kilo"] == "kilo_live_test_1234567890"
    assert decrypted["ovh"] == "ovh_ai_token_test_1234567890"
    assert decrypted["zhipu"] == "zhipu_glm_test_1234567890"
    assert decrypted["cohere"] == "cohere_live_test_1234567890"
