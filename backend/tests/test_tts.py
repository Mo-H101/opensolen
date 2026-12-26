from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
import numpy as np
import pytest

from app.core.config import settings
from app.main import app
from app.services import tts as tts_service


@pytest.fixture(autouse=True)
def isolated_tts_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from app.core.config import settings as _cfg
    for _attr in ("packs_path", "packs_dir"):
        if isinstance(getattr(type(_cfg), _attr, None), property):
            monkeypatch.setattr(type(_cfg), _attr, property(lambda self: tmp_path / "packs"))
        elif hasattr(_cfg, _attr):
            monkeypatch.setattr(_cfg, _attr, str(tmp_path / "packs") if _attr.endswith("_dir") else tmp_path / "packs")
    """Isolate TTS models directory, provider defaults, caches, and lazy engines."""
    models_dir = tmp_path / "tts_models"
    models_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "tts_provider", "local")
    monkeypatch.setattr(settings, "tts_models_dir", str(models_dir))
    monkeypatch.setattr(settings, "tts_default_en_voice", "af_heart")
    monkeypatch.setattr(settings, "tts_default_fa_voice", "fa_IR-amir-medium")
    monkeypatch.setattr(settings, "tts_piper_helper_path", "")
    monkeypatch.setattr(settings, "tts_piper_helper_sha256", "")
    tts_service.clear_tts_cache()
    tts_service.reset_tts_engines()
    yield models_dir
    tts_service.clear_tts_cache()
    tts_service.reset_tts_engines()


def _create_dummy_kokoro_weights(models_dir: Path, *, int8: bool = True) -> Path:
    kokoro_dir = models_dir / "kokoro"
    kokoro_dir.mkdir(parents=True, exist_ok=True)
    model_name = "model.int8.onnx" if int8 else "model.onnx"
    (kokoro_dir / model_name).write_bytes(b"fake-kokoro-onnx")
    (kokoro_dir / "voices.bin").write_bytes(b"fake-kokoro-voices")
    (kokoro_dir / "tokens.txt").write_text("a 1\n", encoding="utf-8")
    (kokoro_dir / "lexicon-us-en.txt").write_text("hello h ə l oʊ\n", encoding="utf-8")
    return kokoro_dir


def _create_dummy_piper_pack(models_dir: Path, voice_id: str = "fa_IR-amir-medium") -> Path:
    piper_dir = models_dir / "piper"
    piper_dir.mkdir(parents=True, exist_ok=True)
    (piper_dir / f"{voice_id}.onnx").write_bytes(b"fake-piper-onnx")
    (piper_dir / f"{voice_id}.onnx.json").write_text('{"audio": {"sample_rate": 22050}}', encoding="utf-8")
    (piper_dir / "piper-helper.exe").write_bytes(b"fake-helper-binary")
    return piper_dir


class _FakeSherpaKokoroEngine:
    num_speakers = 53

    def __init__(self):
        self.calls: list[dict[str, Any]] = []

    def generate(
        self,
        text: str,
        sid: int = 0,
        speed: float = 1.0,
    ) -> Any:
        self.calls.append({"text": text, "sid": sid, "speed": speed})
        samples = np.linspace(-0.25, 0.25, 480, dtype=np.float32)
        return SimpleNamespace(samples=samples, sample_rate=24000)


def test_get_tts_voices_returns_curated_local_catalog_and_models_ready(isolated_tts_env: Path):
    client = TestClient(app)

    res = client.get("/api/tts/voices")
    assert res.status_code == 200
    data = res.json()
    assert data["provider"] == "local"
    assert data["default_voice"] == "af_heart"
    assert data["default_voice_fa"] == "fa_IR-amir-medium"
    assert data["models_ready"] == {"kokoro": False, "piper_fa": False}

    voice_ids = {v["id"] for v in data["voices"]}
    assert {
        "af_heart",
        "af_bella",
        "am_michael",
        "bm_george",
        "fa_IR-amir-medium",
        "fa_IR-gyro-medium",
    }.issubset(voice_ids)
    assert all(v["available"] is False for v in data["voices"])
    assert all(v["engine"] != "edge" for v in data["voices"])

    # Create dummy weight files in tmp_path and verify availability flips cleanly
    _create_dummy_kokoro_weights(isolated_tts_env, int8=True)
    _create_dummy_piper_pack(isolated_tts_env, "fa_IR-amir-medium")

    res_ready = client.get("/api/tts/voices")
    assert res_ready.status_code == 200
    ready_data = res_ready.json()
    assert ready_data["models_ready"] == {"kokoro": True, "piper_fa": True}
    voices_by_id = {v["id"]: v for v in ready_data["voices"]}
    assert voices_by_id["af_heart"]["engine"] == "kokoro"
    assert voices_by_id["af_heart"]["available"] is True
    assert voices_by_id["fa_IR-amir-medium"]["engine"] == "piper"
    assert voices_by_id["fa_IR-amir-medium"]["available"] is True
    assert voices_by_id["fa_IR-gyro-medium"]["available"] is False


def test_kokoro_prefers_int8_model_over_fp32_when_both_exist(isolated_tts_env: Path):
    _create_dummy_kokoro_weights(isolated_tts_env, int8=False)
    _create_dummy_kokoro_weights(isolated_tts_env, int8=True)
    resolved = tts_service._resolve_kokoro_model_files()
    assert resolved is not None
    assert resolved.model.name == "model.int8.onnx"
    assert resolved.voices.name == "voices.bin"
    assert resolved.tokens.name == "tokens.txt"


def test_kokoro_engine_synthesizes_wav_and_uses_lru_cache(
    isolated_tts_env: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    _create_dummy_kokoro_weights(isolated_tts_env)
    fake_kokoro = _FakeSherpaKokoroEngine()
    monkeypatch.setattr(tts_service, "_get_kokoro_engine", lambda: fake_kokoro)

    client = TestClient(app)
    payload = {"text": "Hello **OpenSolen** with FastAPI!", "voice": "auto", "rate": 1.25}

    res1 = client.post("/api/tts/speak", json=payload)
    assert res1.status_code == 200
    assert res1.headers["content-type"].startswith("audio/wav")
    assert res1.headers["x-content-type-options"] == "nosniff"
    assert res1.headers["x-tts-voice"] == "af_heart"
    assert res1.headers["x-opensolen-tts-engine"] == "kokoro"
    assert res1.headers["cache-control"] == "private, max-age=3600"
    assert res1.content[:4] == b"RIFF"
    assert res1.content[8:12] == b"WAVE"
    assert len(fake_kokoro.calls) == 1
    assert fake_kokoro.calls[0] == {
        "text": "Hello Open Solen with Fast A P I!",
        "sid": 3,
        "speed": 1.25,
    }

    # Second identical request hits LRU cache without re-running Kokoro
    res2 = client.post("/api/tts/speak", json=payload)
    assert res2.status_code == 200
    assert res2.content == res1.content
    assert res2.headers["x-opensolen-tts-engine"] == "kokoro"
    assert len(fake_kokoro.calls) == 1


def test_piper_missing_pack_degrades_gracefully_with_pack_not_installed(isolated_tts_env: Path):
    client = TestClient(app)
    res = client.post(
        "/api/tts/speak",
        json={"text": "سلام! امروز چطور می‌تونم کمکت کنم؟", "voice": "auto", "rate": 1.0},
    )
    assert res.status_code == 503
    assert res.headers.get("x-opensolen-tts-status") == "pack_not_installed"
    assert "browser" in res.json()["detail"].lower()


def test_missing_local_weights_returns_clean_503(isolated_tts_env: Path):
    client = TestClient(app)
    res = client.post("/api/tts/speak", json={"text": "Offline weights missing", "voice": "auto"})
    assert res.status_code == 503
    assert res.headers.get("x-opensolen-tts-status") == "model_missing"
    detail = res.json()["detail"]
    assert "download_tts_models.py" in detail


def test_clean_text_for_speech_strips_code_urls_markdown_and_latex():
    raw = (
        "# Heading\n"
        "Check **bold**, [OpenSolen Docs](https://example.com/docs), "
        "raw https://example.com/secret, inline `code_var`, "
        "and formula $E = mc^2$ plus $$a^2 + b^2 = c^2$$.\n"
        "```python\nprint('should_be_removed')\n```\n"
        "- Bullet item"
    )
    cleaned = tts_service.clean_text_for_speech(raw)
    assert "should_be_removed" not in cleaned
    assert "https://" not in cleaned
    assert "**" not in cleaned
    assert "$" not in cleaned
    assert "`" not in cleaned
    assert "Heading" in cleaned
    assert "OpenSolen Docs" in cleaned
    assert "code_var" in cleaned
    assert "E = mc^2" in cleaned
    assert "Bullet item" in cleaned


def test_clean_text_trims_cleanly_at_sentence_boundary():
    text = "First sentence is short. Second sentence is also concise. Third sentence pushes past the limit easily."
    trimmed = tts_service.clean_text_for_speech(text, max_chars=65)
    assert len(trimmed) <= 65
    assert trimmed.endswith(".")


def test_speak_returns_400_when_cleaned_text_is_empty():
    client = TestClient(app)
    res = client.post(
        "/api/tts/speak",
        json={"text": "```python\nprint(123)\n``` https://example.com"},
    )
    assert res.status_code == 400


@pytest.mark.parametrize(
    "bad_voice",
    [
        "../../etc/passwd",
        "af_heart; rm -rf /",
        "not-a-valid-voice",
        "<script>alert(1)</script>",
        "af_heart\nInjected: header",
        "fa_IR-amir-medium/../../secret",
        "en-US-AndrewMultilingualNeural",
    ],
)
def test_invalid_voice_names_rejected(bad_voice: str):
    client = TestClient(app)
    res = client.post(
        "/api/tts/speak",
        json={"text": "Hello world", "voice": bad_voice},
    )
    assert res.status_code in (400, 422)


def test_browser_provider_returns_503(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "tts_provider", "browser")
    client = TestClient(app)
    res = client.post("/api/tts/speak", json={"text": "Offline mode"})
    assert res.status_code == 503
    assert "browser" in res.json()["detail"].lower()


def test_tts_timeout_returns_clean_503(isolated_tts_env: Path, monkeypatch: pytest.MonkeyPatch):
    _create_dummy_kokoro_weights(isolated_tts_env)
    monkeypatch.setattr(settings, "tts_timeout_seconds", 0.05)

    async def _raise_timeout(coro, *args, **kwargs):
        coro.close()
        raise asyncio.TimeoutError()

    monkeypatch.setattr(tts_service.asyncio, "wait_for", _raise_timeout)
    client = TestClient(app)
    res = client.post("/api/tts/speak", json={"text": "Timeout test"})
    assert res.status_code == 503
    assert "timed out" in res.json()["detail"].lower()
