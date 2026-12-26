"""
Offline pytest suite for Milestone 4.1 (SPEC_02):
- Step 0 parallel 1,500 ms host probes (Ollama, LM Studio, Docker, WSL2, Tailscale)
- Live provider key auto-detection (`gsk_`, `AIza`, `sk-or-`), OpenRouter `:free`
  data-policy remediation, privacy disclosures, and onboarding completion -> DPAPI vault
- Unified 8-Tab Settings Store, masked secrets, restart-required tracking, diagnostics, About
- Starter Personas (7 built-in editable) + custom CRUD
- Quick Model resolution + wiring into title generation & memory extraction
- Search provider `[Test Search]` (DuckDuckGo guardrail + SearXNG 403/HTML detection)
- Graceful degradation: PDF <= 12k token direct-read fallback & fail-closed Docker/WSL terminal guard
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import settings
from app.core.vault import SecretsVault
from app.main import app
from app.services import onboarding as onboarding_svc
from app.services import terminal_tool
from app.services.chat.title_generator import generate_title
from app.services.files.service import StoredFile
from app.services.knowledge.ingestion import (
    PDF_DIRECT_READ_MAX_TOKENS,
    extract_pdf_direct_read,
    ingest_document,
)
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.mode_router import resolve_quick_model
from app.services.personas import STARTER_PERSONAS, persona_store
from app.services.settings_store import (
    DUCKDUCKGO_LABEL,
    settings_store,
    test_search_provider as run_search_probe,
)


@pytest.fixture(autouse=True)
def _isolate_m4_app_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Ensure settings.json, personas.json, packs/, and secrets.vault live strictly in tmp_path."""
    monkeypatch.setattr(settings, "opensolen_data_dir", str(tmp_path))
    monkeypatch.setattr(settings, "opensolen_vault_path", str(tmp_path / "secrets.vault"))
    monkeypatch.setattr(settings, "default_model", "auto")
    monkeypatch.setattr(settings, "quick_model", "auto")
    monkeypatch.setattr(settings, "catalog_sync_disabled", True)
    test_vault = SecretsVault(tmp_path / "secrets.vault")
    monkeypatch.setattr(settings_store, "_explicit_vault", test_vault)
    monkeypatch.setattr(settings_store, "_explicit_path", tmp_path / "settings.json")
    monkeypatch.setattr(persona_store, "_explicit_path", tmp_path / "personas.json")
    yield test_vault


# ---------------------------------------------------------------------------
# 1. Step 0 Parallel 1,500 ms Host Probes
# ---------------------------------------------------------------------------


def test_onboarding_probes_recommend_local_when_ollama_has_models(monkeypatch: pytest.MonkeyPatch):
    async def _fake_ollama(**_kw):
        return {"available": True, "models": ["llama3.2:3b", "qwen2.5:7b"], "base_url": "http://127.0.0.1:11434"}

    async def _fake_lmstudio(**_kw):
        return {"available": False, "models": [], "base_url": "http://127.0.0.1:1234/v1"}

    async def _fake_docker(**_kw):
        return {"available": True}

    async def _fake_wsl(**_kw):
        return {"available": True, "default_distro": "Ubuntu"}

    async def _fake_ts(**_kw):
        return {"available": True, "hostname": "opensolen-pc.tailnet.ts.net", "https_ready": True}

    monkeypatch.setattr(onboarding_svc, "probe_ollama", _fake_ollama)
    monkeypatch.setattr(onboarding_svc, "probe_lmstudio", _fake_lmstudio)
    monkeypatch.setattr(onboarding_svc, "probe_docker", _fake_docker)
    monkeypatch.setattr(onboarding_svc, "probe_wsl2", _fake_wsl)
    monkeypatch.setattr(onboarding_svc, "probe_tailscale", _fake_ts)

    client = TestClient(app)
    resp = client.get("/api/onboarding/probes")
    assert resp.status_code == 200
    data = resp.json()
    assert data["recommended_path"] == "local"
    assert data["timeout_ms"] == 1500
    assert data["probes"]["ollama"]["available"] is True
    assert "llama3.2:3b" in data["probes"]["ollama"]["models"]
    assert data["probes"]["docker"]["available"] is True
    assert data["probes"]["wsl2"]["default_distro"] == "Ubuntu"
    assert data["probes"]["tailscale"]["https_ready"] is True


def test_onboarding_probes_recommend_free_router_when_no_local_models(monkeypatch: pytest.MonkeyPatch):
    async def _none_ollama(**_kw):
        return {"available": False, "models": [], "base_url": "http://127.0.0.1:11434"}

    async def _none_lm(**_kw):
        return {"available": False, "models": [], "base_url": "http://127.0.0.1:1234/v1"}

    async def _none_docker(**_kw):
        return {"available": False}

    async def _none_wsl(**_kw):
        return {"available": False, "default_distro": None}

    async def _none_ts(**_kw):
        return {"available": False, "hostname": None, "https_ready": False}

    monkeypatch.setattr(onboarding_svc, "probe_ollama", _none_ollama)
    monkeypatch.setattr(onboarding_svc, "probe_lmstudio", _none_lm)
    monkeypatch.setattr(onboarding_svc, "probe_docker", _none_docker)
    monkeypatch.setattr(onboarding_svc, "probe_wsl2", _none_wsl)
    monkeypatch.setattr(onboarding_svc, "probe_tailscale", _none_ts)

    client = TestClient(app)
    resp = client.get("/api/onboarding/probes")
    assert resp.status_code == 200
    assert resp.json()["recommended_path"] == "free_router"


# ---------------------------------------------------------------------------
# 2. Key Prefix Auto-Detection, OpenRouter :free Policy Remediation & Onboarding Complete
# ---------------------------------------------------------------------------


def test_key_prefix_auto_detection():
    assert onboarding_svc.detect_provider_from_key("gsk_test1234567890") == "groq"
    assert onboarding_svc.detect_provider_from_key("AIzaSyTest1234567890123456") == "google"
    assert onboarding_svc.detect_provider_from_key("sk-or-v1-test1234567890") == "openrouter"
    assert onboarding_svc.detect_provider_from_key("sk-ant-api03-test1234") == "anthropic"
    assert onboarding_svc.detect_provider_from_key("sk-proj-test1234", explicit_provider="deepseek") == "deepseek"


@pytest.mark.asyncio
async def test_validate_openrouter_free_policy_blocked_remediation():
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(
                200,
                json={"data": [{"id": "google/gemini-2.0-flash-exp:free"}]},
            )
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(
                404,
                json={"error": {"message": "No endpoints found matching your data policy (Free model publication)"}},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as mock_client:
        res = await onboarding_svc.validate_provider_key(
            api_key="sk-or-v1-secretkey99998888",
            http_client=mock_client,
        )

    assert res["valid"] is True
    assert res["provider"] == "openrouter"
    assert res["policy_blocked"] is True
    assert res["privacy_settings_url"] == "https://openrouter.ai/settings/privacy"
    assert "sk-or-v1-secretkey99998888" not in json.dumps(res)


@pytest.mark.asyncio
async def test_validate_groq_and_google_keys_with_privacy_disclosure():
    def _handler(request: httpx.Request) -> httpx.Response:
        if "groq.com" in str(request.url):
            return httpx.Response(200, json={"data": [{"id": "llama-3.1-8b-instant"}]})
        if "googleapis.com" in str(request.url):
            return httpx.Response(200, json={"models": [{"name": "models/gemini-2.5-flash"}]})
        return httpx.Response(401, text="Unauthorized")

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as mock_client:
        groq_res = await onboarding_svc.validate_provider_key(
            api_key="gsk_1234567890abcdef",
            http_client=mock_client,
        )
        google_res = await onboarding_svc.validate_provider_key(
            api_key="AIzaSyDummyKey1234567890123456789",
            http_client=mock_client,
        )

    assert groq_res["valid"] is True
    assert groq_res["provider"] == "groq"
    assert "groq/llama-3.1-8b-instant" in groq_res["models"]
    assert groq_res["privacy_disclosure"]["data_locality"] == "cloud"

    assert google_res["valid"] is True
    assert google_res["provider"] == "google"
    assert "gemini/gemini-2.5-flash" in google_res["models"]
    assert google_res["privacy_disclosure"]["trains_on_free_tier"] is True


def test_onboarding_complete_writes_secrets_to_vault_not_settings_json(tmp_path: Path, _isolate_m4_app_data: SecretsVault):
    client = TestClient(app)
    secret_key = "gsk_super_secret_onboarding_key_9876"

    resp = client.post(
        "/api/onboarding/complete",
        json={
            "onboarding_path": "free_router",
            "active_provider": "groq",
            "theme": "dark",
            "density": "compact",
            "available_models": ["groq/llama-3.3-70b-versatile", "groq/llama-3.1-8b-instant"],
            "api_keys": {"groq": secret_key},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["completed"] is True
    assert body["default_model"] == "groq/llama-3.3-70b-versatile"
    assert body["quick_model"] == "groq/llama-3.1-8b-instant"

    # Secrets MUST be in DPAPI vault, NEVER in settings.json
    assert _isolate_m4_app_data.get("GROQ_API_KEY") == secret_key
    raw_settings_text = (tmp_path / "settings.json").read_text(encoding="utf-8")
    assert secret_key not in raw_settings_text
    assert "GROQ_API_KEY" not in raw_settings_text

    # Response & GET /api/settings MUST return strictly masked secret status
    assert body["settings"]["secrets"]["groq_api_key"] == {"configured": True, "last4": "9876"}
    assert secret_key not in json.dumps(body)

    status_resp = client.get("/api/onboarding/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["completed"] is True
    assert "groq" in status_resp.json()["configured_providers"]


def test_onboarding_skipped_demo_mode():
    client = TestClient(app)
    resp = client.post("/api/onboarding/complete", json={"skipped_demo": True})
    assert resp.status_code == 200
    data = resp.json()
    assert data["completed"] is True
    assert data["skipped_demo"] is True
    assert data["default_model"] == "auto"


# ---------------------------------------------------------------------------
# 3. Settings PATCH Restart Tracking, Masked Secrets, Diagnostics & About
# ---------------------------------------------------------------------------


def test_settings_patch_tracks_restart_required_and_masks_secrets(tmp_path: Path):
    client = TestClient(app)

    # Non-restart change (theme & density)
    r1 = client.patch("/api/settings", json={"general": {"theme": "light", "density": "compact"}})
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["saved"] is True
    assert d1["restart_required"] is False
    assert d1["restart_reasons"] == []

    # Restart-required changes (port, catalog_sync_disabled, API key)
    r2 = client.patch(
        "/api/settings",
        json={
            "privacy": {"opensolen_port": 9090, "catalog_sync_disabled": False},
            "secrets": {"openrouter_api_key": "sk-or-v1-masktest4321"},
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["saved"] is True
    assert d2["restart_required"] is True
    assert len(d2["restart_reasons"]) >= 2
    assert d2["settings"]["secrets"]["openrouter_api_key"] == {"configured": True, "last4": "4321"}
    assert "sk-or-v1-masktest4321" not in (tmp_path / "settings.json").read_text(encoding="utf-8")

    # Diagnostics bundle is scrubbed and leaks zero raw secrets
    diag = client.get("/api/settings/diagnostics")
    assert diag.status_code == 200
    assert "sk-or-v1-masktest4321" not in diag.text

    # About endpoint reflects Apache-2.0, zero telemetry, and pack licenses
    about = client.get("/api/about")
    assert about.status_code == 200
    about_data = about.json()
    assert about_data["license"] == "Apache-2.0"
    assert about_data["telemetry_enabled"] is False
    assert len(about_data["licenses_summary"]["optional_packs"]) == 4


# ---------------------------------------------------------------------------
# 4. Starter Personas CRUD
# ---------------------------------------------------------------------------


def test_starter_personas_and_custom_crud():
    client = TestClient(app)

    list_resp = client.get("/api/personas")
    assert list_resp.status_code == 200
    personas = list_resp.json()["personas"]
    assert len(personas) == len(STARTER_PERSONAS) == 7
    ids = {p["id"] for p in personas}
    assert "bilingual-en-fa-translator" in ids
    assert "code-architect" in ids

    # Create custom persona
    create_resp = client.post(
        "/api/personas",
        json={
            "name": "SQLite Tuning Guru",
            "description": "Focuses on WAL, PRAGMA tuning, and FTS5.",
            "system_prompt": "Always optimize SQLite queries for WAL mode.",
            "temperature": 0.1,
            "tags": ["sqlite", "perf"],
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    pid = created["id"]
    assert created["builtin"] is False

    # Edit custom persona
    upd_resp = client.put(f"/api/personas/{pid}", json={"name": "SQLite Perf Expert"})
    assert upd_resp.status_code == 200
    assert upd_resp.json()["name"] == "SQLite Perf Expert"

    # Built-in persona is editable but cannot be deleted
    edit_builtin = client.put("/api/personas/concise-tutor", json={"temperature": 0.6})
    assert edit_builtin.status_code == 200
    assert edit_builtin.json()["temperature"] == 0.6

    del_builtin = client.delete("/api/personas/concise-tutor")
    assert del_builtin.status_code == 400

    reset_builtin = client.post("/api/personas/concise-tutor/reset")
    assert reset_builtin.status_code == 200
    assert reset_builtin.json()["temperature"] == 0.4

    # Delete custom persona
    del_custom = client.delete(f"/api/personas/{pid}")
    assert del_custom.status_code == 200
    assert del_custom.json()["deleted"] is True


# ---------------------------------------------------------------------------
# 5. Quick Model Resolution & Title Generator Wiring
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_quick_model_resolution_and_title_generation(monkeypatch: pytest.MonkeyPatch):
    # Auto-detects fastest lightweight model from available catalog
    res = resolve_quick_model(
        available_models=["gemini/gemini-2.5-pro", "groq/llama-3.1-8b-instant", "deepseek/deepseek-reasoner"]
    )
    assert res["model"] == "groq/llama-3.1-8b-instant"
    assert res["source"] == "auto_detected"

    # Explicit override wins
    monkeypatch.setattr(settings, "quick_model", "gemini/gemini-2.0-flash-lite")
    res_override = resolve_quick_model(available_models=["groq/llama-3.1-8b-instant"])
    assert res_override["model"] == "gemini/gemini-2.0-flash-lite"
    assert res_override["source"] == "override"

    # Verify generate_title passes Quick Model to freellmapi_client
    captured: dict[str, Any] = {}

    async def _fake_achat(payload: dict[str, Any]):
        captured["model"] = payload.get("model")
        return {"choices": [{"message": {"content": "Quick Title"}}]}, "mock"

    monkeypatch.setattr(freellmapi_client, "achat_messages", _fake_achat)
    title = await generate_title("Explain SQLite WAL checkpoints")
    assert title == "Quick Title"
    assert captured["model"] == "gemini/gemini-2.0-flash-lite"


# ---------------------------------------------------------------------------
# 6. Search Provider [Test Search] (DuckDuckGo Label & SearXNG JSON 403/HTML)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_provider_duckduckgo_label_and_searxng_403_detection():
    def _handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "duckduckgo.com" in url_str:
            return httpx.Response(200, json={"Heading": "OpenSolen"})
        if "searx-403.local" in url_str:
            return httpx.Response(403, text="Forbidden")
        if "searx-html.local" in url_str:
            return httpx.Response(
                200,
                text="<!DOCTYPE html><html><body>SearXNG HTML</body></html>",
                headers={"content-type": "text/html; charset=utf-8"},
            )
        if "searx-ok.local" in url_str:
            return httpx.Response(200, json={"results": [{"title": "OpenSolen"}]})
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as mock_client:
        ddg = await run_search_probe(provider="duckduckgo", http_client=mock_client)
        assert ddg["ok"] is True
        assert ddg["label"] == DUCKDUCKGO_LABEL

        sx_403 = await run_search_probe(
            provider="searxng",
            searxng_url="http://searx-403.local",
            http_client=mock_client,
        )
        assert sx_403["ok"] is False
        assert sx_403["error_code"] == "searxng_json_forbidden"
        assert "settings.yml" in sx_403["fix_hint"]

        sx_html = await run_search_probe(
            provider="searxng",
            searxng_url="http://searx-html.local",
            http_client=mock_client,
        )
        assert sx_html["ok"] is False
        assert sx_html["error_code"] == "searxng_html_instead_of_json"
        assert "search.formats" in sx_html["fix_hint"]

        sx_ok = await run_search_probe(
            provider="searxng",
            searxng_url="http://searx-ok.local",
            http_client=mock_client,
        )
        assert sx_ok["ok"] is True
        assert sx_ok["result_count"] == 1


# ---------------------------------------------------------------------------
# 7. Graceful Degradation: PDF <= 12k Direct-Read Fallback & Fail-Closed Docker/WSL
# ---------------------------------------------------------------------------


def test_pdf_direct_read_fallback_when_rag_pack_not_installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    dummy_pdf = tmp_path / "report.pdf"
    dummy_pdf.write_bytes(b"%PDF-1.4\n%mock\n")

    # Mock pypdfium2 extraction returning > 12,000 tokens (~60,000 chars)
    long_text = "Quarterly architecture summary. " * 2200
    monkeypatch.setattr(
        "app.services.knowledge.ingestion.read_pdf",
        lambda _path: {
            "page_count": 12,
            "pages": [{"page": 1, "text": long_text}],
            "full_text": long_text,
            "truncated": False,
        },
    )

    stored = StoredFile(
        id="file-pdf-1",
        filename="report.pdf",
        stored_path=str(dummy_pdf),
        mime_type="application/pdf",
        size=dummy_pdf.stat().st_size,
        file_hash="abc123",
        created_at="2026-12-23T00:00:00Z",
    )

    # Direct helper enforces <= 12,000 token budget
    direct = extract_pdf_direct_read(stored)
    assert direct["mode"] == "direct_read_fallback"
    assert direct["upgrade_pack"] == "rag-bge-small"
    assert direct["estimated_tokens"] <= PDF_DIRECT_READ_MAX_TOKENS
    assert direct["truncated"] is True

    # ingest_document with require_rag_pack=True degrades cleanly instead of raising
    fallback = ingest_document(stored, require_rag_pack=True)
    assert fallback["mode"] == "direct_read_fallback"
    assert fallback["upgrade_pack"] == "rag-bge-small"
    assert fallback["status"] == "direct_read"


@pytest.mark.asyncio
async def test_fail_closed_docker_and_wsl_terminal_modes(monkeypatch: pytest.MonkeyPatch):
    # Explicit docker mode with Docker offline -> MUST fail closed with recovery_required=True
    monkeypatch.setattr(settings, "terminal_isolation_mode", "docker")
    terminal_tool.reset_terminal_isolation_cache()
    docker_status = await terminal_tool.get_terminal_isolation_status(force_refresh=True)
    assert docker_status["effective_mode"] == "unavailable"
    assert docker_status["recovery_required"] is True
    assert docker_status["requested_mode"] == "docker"
    assert docker_status["degraded_to_local"] is False

    with pytest.raises(terminal_tool.TerminalPolicyError) as exc_info:
        await terminal_tool.execute_terminal_command(executable="echo", args=["hi"])
    assert exc_info.value.recovery_payload is not None
    assert exc_info.value.recovery_payload["recovery_required"] is True
    assert exc_info.value.recovery_payload["requested_mode"] == "docker"

    # Explicit wsl mode with WSL2 offline -> MUST fail closed with recovery_required=True
    monkeypatch.setattr(settings, "terminal_isolation_mode", "wsl")
    wsl_status = await terminal_tool.get_terminal_isolation_status(force_refresh=True)
    assert wsl_status["effective_mode"] == "unavailable"
    assert wsl_status["recovery_required"] is True
    assert wsl_status["requested_mode"] == "wsl"

    # Auto mode with both offline -> explicitly degrades to local with amber-badge flag
    monkeypatch.setattr(settings, "terminal_isolation_mode", "auto")
    auto_status = await terminal_tool.get_terminal_isolation_status(force_refresh=True)
    assert auto_status["effective_mode"] == "local"
    assert auto_status["recovery_required"] is False
    assert auto_status["degraded_to_local"] is True


def test_simplify_chat_controls_defaults_true_and_respects_false_override():
    client = TestClient(app)

    initial = client.get("/api/settings")
    assert initial.status_code == 200
    assert initial.json()["general"]["simplify_chat_controls"] is True

    updated = client.patch(
        "/api/settings",
        json={"general": {"simplify_chat_controls": False}},
    )
    assert updated.status_code == 200

    reloaded = client.get("/api/settings")
    assert reloaded.status_code == 200
    assert reloaded.json()["general"]["simplify_chat_controls"] is False

