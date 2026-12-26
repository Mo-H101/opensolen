"""Permanent regression tests for Task E fixes."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from app.api.chat import (
    SSE_RESPONSE_HEADERS,
    _needs_auto_title,
    _with_sse_keepalive,
)
from app.services.mcp.manager import _build_stdio_server_params
from app.services.tts import (
    KOKORO_VOICE_MAP,
    _prepare_piper_compat_config,
)


def test_kokoro_v1_speaker_ids_are_distinct():
    assert KOKORO_VOICE_MAP["af_heart"]["sid"] == 3
    assert KOKORO_VOICE_MAP["af_bella"]["sid"] == 2
    assert KOKORO_VOICE_MAP["am_michael"]["sid"] == 16
    assert KOKORO_VOICE_MAP["bm_george"]["sid"] == 26
    sids = {v["sid"] for v in KOKORO_VOICE_MAP.values()}
    assert len(sids) == len(KOKORO_VOICE_MAP)


def test_prepare_piper_compat_config_strips_multi_codepoint_keys(tmp_path: Path):
    cfg = tmp_path / "fa_IR-amir-medium.onnx.json"
    cfg.write_text(
        json.dumps(
            {
                "audio": {"sample_rate": 22050},
                "phoneme_id_map": {"a": [14], "b": [15], "a\u026a": [161], "o\u028a": [165]},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    effective, is_temp = _prepare_piper_compat_config(cfg)
    try:
        assert is_temp is True
        cleaned = json.loads(effective.read_text(encoding="utf-8"))
        assert set(cleaned["phoneme_id_map"].keys()) == {"a", "b"}
    finally:
        if is_temp:
            effective.unlink(missing_ok=True)


def test_sse_headers_include_anti_buffering_and_no_transform():
    assert SSE_RESPONSE_HEADERS["X-Accel-Buffering"] == "no"
    assert "no-cache" in SSE_RESPONSE_HEADERS["Cache-Control"]
    assert "no-transform" in SSE_RESPONSE_HEADERS["Cache-Control"]
    assert SSE_RESPONSE_HEADERS["Connection"] == "keep-alive"


def test_sse_keepalive_emits_comment_while_waiting():
    async def _slow_gen():
        await asyncio.sleep(0.12)
        yield "event: done\ndata: {}\n\n"

    async def _collect():
        chunks = []
        async for chunk in _with_sse_keepalive(_slow_gen(), interval=0.04):
            chunks.append(chunk)
        return chunks

    chunks = asyncio.run(_collect())
    assert any(c == ": keepalive\n\n" for c in chunks)
    assert chunks[-1] == "event: done\ndata: {}\n\n"


def test_needs_auto_title_handles_untitled_variants():
    assert _needs_auto_title({"title": "New Conversation"}) is True
    assert _needs_auto_title({"title": "New Chat"}) is True
    assert _needs_auto_title({"title": ""}) is True
    assert _needs_auto_title({"title": "Python Async Guide"}) is False


def test_playwright_stdio_params_use_env_bypass_and_headless(tmp_path: Path):
    params = _build_stdio_server_params(
        {
            "command": "npx",
            "args": ["-y", "@playwright/mcp@latest", "--isolated"],
        },
        server_id="playwright",
        base_dir=tmp_path,
        proxy_port=43210,
        quarantine_downloads_dir=tmp_path / "dl",
    )
    assert "--headless" in params.args
    assert "--isolated" in params.args
    assert not any("<-loopback>" in a for a in params.args)
    assert params.env is not None
    assert params.env.get("PLAYWRIGHT_MCP_PROXY_BYPASS") == "<-loopback>"
    assert "43210" in str(params.env.get("PLAYWRIGHT_MCP_PROXY_SERVER"))
