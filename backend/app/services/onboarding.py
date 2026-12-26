"""
Step 0 Host Probes, Live Provider Key Validation & Onboarding Completion (Milestone 4.1 / SPEC_02).

Provides:
1. Parallel 1,500 ms Host Probes (`run_host_probes()`):
   - Ollama (`GET http://127.0.0.1:11434/api/tags`)
   - LM Studio (`GET http://127.0.0.1:1234/v1/models`)
   - Docker Desktop (`docker info`)
   - WSL2 (`wsl.exe --status` + default distro)
   - Tailscale (`tailscale status --json`)
   Recommends `"local"` if Ollama or LM Studio has `>= 1` model, otherwise `"free_router"`.
2. Live Provider Key Auto-Detection & Validation (`validate_provider_key()`):
   - Auto-detects `gsk_` -> `groq`, `AIza` -> `google`, `sk-or-` -> `openrouter`,
     `sk-ant-` -> `anthropic`, or honors explicit `provider` + `base_url`.
   - For OpenRouter, runs a `:free` data-policy probe returning `policy_blocked: true`
     and `privacy_settings_url: "https://openrouter.ai/settings/privacy"` if blocked.
   - Returns structured privacy disclosure metadata per provider and scrubs keys via
     `SecretRedactor`.
3. Onboarding Completion (`complete_onboarding()` & `get_onboarding_status()`):
   - Persists keys strictly into DPAPI `secrets.vault`, non-secret prefs into `settings.json`,
     immediately auto-binds `default_model` + `quick_model`, and supports `skipped_demo: true`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.core.redaction import secret_redactor
from app.services.mode_router import resolve_quick_model
from app.services.settings_store import (
    SECRET_FIELD_TO_VAULT_KEY,
    settings_store,
    validate_custom_base_url,
)
from app.services.terminal_tool import build_sanitized_env

logger = logging.getLogger("opensolen.onboarding")

PROBE_TIMEOUT_SECONDS = 1.5
KEY_VALIDATION_TIMEOUT_SECONDS = 5.0
OPENROUTER_PRIVACY_SETTINGS_URL = "https://openrouter.ai/settings/privacy"

PROVIDER_PRIVACY_DISCLOSURES: dict[str, dict[str, Any]] = {
    "groq": {
        "provider": "groq",
        "label": "GroqCloud (Free Tier)",
        "data_locality": "cloud",
        "trains_on_free_tier": False,
        "summary": "Prompts are sent to GroqCloud API endpoints. Review Groq's current API data retention terms in your console.",
    },
    "google": {
        "provider": "google",
        "label": "Google AI Studio (Gemini Free Tier)",
        "data_locality": "cloud",
        "trains_on_free_tier": True,
        "summary": "Google AI Studio free-tier prompts may be used by Google to improve products unless upgraded to a paid billing tier.",
    },
    "openrouter": {
        "provider": "openrouter",
        "label": "OpenRouter (:free models)",
        "data_locality": "cloud",
        "trains_on_free_tier": True,
        "summary": "OpenRouter :free endpoints require enabling free-model prompt logging/publication in OpenRouter Privacy Settings.",
        "privacy_settings_url": OPENROUTER_PRIVACY_SETTINGS_URL,
    },
    "nvidia": {
        "provider": "nvidia",
        "label": "NVIDIA NIM (Free Tier)",
        "data_locality": "cloud",
        "trains_on_free_tier": False,
        "summary": "Prompts are sent to NVIDIA NIM API endpoints (integrate.api.nvidia.com). Review NVIDIA NIM terms in your account console.",
    },
    "local": {
        "provider": "local",
        "label": "Local Offline (Ollama / LM Studio)",
        "data_locality": "local_only",
        "trains_on_free_tier": False,
        "summary": "100% local on-device inference. Prompts and conversations never leave your PC.",
    },
    "openai": {
        "provider": "openai",
        "label": "OpenAI API",
        "data_locality": "cloud",
        "trains_on_free_tier": False,
        "summary": "Prompts are sent to OpenAI API endpoints under OpenAI's API data usage policy.",
    },
    "anthropic": {
        "provider": "anthropic",
        "label": "Anthropic API",
        "data_locality": "cloud",
        "trains_on_free_tier": False,
        "summary": "Prompts are sent to Anthropic API endpoints under Anthropic's commercial API terms.",
    },
    "deepseek": {
        "provider": "deepseek",
        "label": "DeepSeek API",
        "data_locality": "cloud",
        "trains_on_free_tier": False,
        "summary": "Prompts are sent to DeepSeek API endpoints. Review DeepSeek's API privacy policy.",
    },
    "custom": {
        "provider": "custom",
        "label": "Custom OpenAI-Compatible Endpoint",
        "data_locality": "custom",
        "trains_on_free_tier": False,
        "summary": "Prompts are sent to your configured custom OpenAI-compatible server.",
    },
}

PROVIDER_DEFAULT_MODELS: dict[str, str] = {
    "groq": "auto",
    "google": "auto",
    "openrouter": "auto",
    "nvidia": "auto",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-sonnet-latest",
    "deepseek": "deepseek/deepseek-chat",
    "custom": "auto",
    "local": "auto",
}


def detect_provider_from_key(api_key: str, explicit_provider: Optional[str] = None) -> str:
    """Auto-detect LLM provider from API key prefix unless explicitly specified."""
    cleaned_key = (api_key or "").strip()
    cleaned_explicit = (explicit_provider or "").strip().lower()

    if cleaned_explicit and cleaned_explicit != "auto":
        return cleaned_explicit

    if cleaned_key.startswith("gsk_"):
        return "groq"
    if cleaned_key.startswith("AIza"):
        return "google"
    if cleaned_key.startswith("sk-or-"):
        return "openrouter"
    if cleaned_key.startswith("nvapi-"):
        return "nvidia"
    if cleaned_key.startswith("sk-ant-"):
        return "anthropic"
    if cleaned_key.startswith("sk-"):
        return "openai"
    return "custom"


def get_privacy_disclosure(provider: str) -> dict[str, Any]:
    key = (provider or "custom").strip().lower()
    return dict(PROVIDER_PRIVACY_DISCLOSURES.get(key, PROVIDER_PRIVACY_DISCLOSURES["custom"]))


# ---------------------------------------------------------------------------
# 1. Parallel 1,500 ms Host Probes
# ---------------------------------------------------------------------------


_EMBEDDING_MODEL_MARKERS: tuple[str, ...] = (
    "text-embedding",
    "nomic-embed",
    "mxbai-embed",
    "bge-",
    "all-minilm",
    "snowflake-arctic-embed",
    "e5-small",
    "e5-base",
    "e5-large",
)


def _is_embedding_model(model_id: str, model_type: Optional[str] = None) -> bool:
    if model_type and str(model_type).strip().lower() in ("embeddings", "embedding"):
        return True
    lower = (model_id or "").strip().lower()
    if not lower:
        return True
    return any(marker in lower for marker in _EMBEDDING_MODEL_MARKERS)


async def probe_ollama(
    *,
    base_url: str = "http://127.0.0.1:11434",
    timeout: float = PROBE_TIMEOUT_SECONDS,
    http_client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    url = f"{base_url.rstrip('/')}/api/tags"
    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=timeout)
    try:
        resp = await asyncio.wait_for(client.get(url), timeout=timeout)
        if resp.status_code == 200:
            payload = resp.json()
            raw_models = payload.get("models") if isinstance(payload, dict) else []
            models: list[str] = []
            for m in raw_models or []:
                if not isinstance(m, dict):
                    continue
                mid = str(m.get("name") or m.get("model") or "").strip()
                if not mid or _is_embedding_model(mid):
                    continue
                models.append(mid)
            return {"available": True, "models": models, "base_url": base_url.rstrip("/")}
    except Exception:
        pass
    finally:
        if owns_client:
            await client.aclose()
    return {"available": False, "models": [], "base_url": base_url.rstrip("/")}


async def probe_lmstudio(
    *,
    base_url: str = "http://127.0.0.1:1234/v1",
    timeout: float = PROBE_TIMEOUT_SECONDS,
    http_client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    cleaned_base = base_url.rstrip("/")
    host_base = cleaned_base[:-3] if cleaned_base.lower().endswith("/v1") else cleaned_base
    v0_url = f"{host_base}/api/v0/models"
    v1_url = f"{host_base}/v1/models"
    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=timeout)
    offline_result: dict[str, Any] = {
        "available": False,
        "models": [],
        "model_details": [],
        "base_url": f"{host_base}/v1",
    }
    try:
        raw_models: list[dict[str, Any]] | None = None
        should_fallback = False
        # Prefer LM Studio /api/v0/models (exposes `type` and `state: "loaded"`)
        try:
            resp_v0 = await asyncio.wait_for(client.get(v0_url), timeout=timeout)
        except (httpx.ConnectError, httpx.TimeoutException, asyncio.TimeoutError, OSError):
            return offline_result

        if resp_v0.status_code == 200:
            try:
                payload = resp_v0.json()
                data = payload.get("data") if isinstance(payload, dict) else payload
                if isinstance(data, list):
                    raw_models = [m for m in data if isinstance(m, dict)]
                else:
                    should_fallback = True
            except ValueError:
                should_fallback = True
        elif resp_v0.status_code in {404, 405, 501}:
            should_fallback = True

        # Fallback to OpenAI-compatible /v1/models only when /api/v0/models is unsupported
        if raw_models is None and should_fallback:
            resp_v1 = await asyncio.wait_for(client.get(v1_url), timeout=timeout)
            if resp_v1.status_code == 200:
                payload = resp_v1.json()
                data = payload.get("data") if isinstance(payload, dict) else []
                if isinstance(data, list):
                    raw_models = [m for m in data if isinstance(m, dict)]

        if raw_models is not None:
            details: list[dict[str, Any]] = []
            seen: set[str] = set()
            for m in raw_models:
                mid = str(m.get("id") or "").strip()
                mtype = str(m.get("type") or "").strip().lower() or None
                if not mid or mid in seen or _is_embedding_model(mid, mtype):
                    continue
                seen.add(mid)
                state = str(m.get("state") or "").strip().lower()
                details.append(
                    {
                        "id": mid,
                        "loaded": state == "loaded",
                        "state": state or "available",
                        "type": mtype or "llm",
                    }
                )
            # Sort loaded models to the very top, preserving relative order otherwise
            details.sort(key=lambda item: (0 if item["loaded"] else 1))
            return {
                "available": True,
                "models": [d["id"] for d in details],
                "model_details": details,
                "base_url": f"{host_base}/v1",
            }
    except Exception:
        pass
    finally:
        if owns_client:
            await client.aclose()
    return offline_result


async def _run_probe_subprocess(*argv: str, timeout: float = PROBE_TIMEOUT_SECONDS) -> tuple[int, str]:
    proc: Optional[asyncio.subprocess.Process] = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            env=build_sanitized_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        return int(proc.returncode or 0), stdout_bytes.decode("utf-8", errors="replace")
    except asyncio.TimeoutError:
        if proc is not None and proc.returncode is None:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=0.5)
            except Exception:
                pass
        return -1, ""
    except Exception:
        return -1, ""


async def probe_docker(*, timeout: float = PROBE_TIMEOUT_SECONDS) -> dict[str, Any]:
    if not shutil.which("docker"):
        return {"available": False}
    rc, _out = await _run_probe_subprocess(
        "docker", "info", "--format", "{{.ServerVersion}}", timeout=timeout
    )
    return {"available": rc == 0}


async def probe_wsl2(*, timeout: float = PROBE_TIMEOUT_SECONDS) -> dict[str, Any]:
    if os.name != "nt":
        return {"available": False, "default_distro": None}
    if not shutil.which("wsl.exe"):
        return {"available": False, "default_distro": None}
    rc, out = await _run_probe_subprocess("wsl.exe", "--status", timeout=timeout)
    if rc != 0:
        return {"available": False, "default_distro": None}
    # Parse default distribution line if present (handles UTF-16LE NULs from wsl.exe)
    cleaned = out.replace("\x00", "")
    default_distro: Optional[str] = None
    for line in cleaned.splitlines():
        if "default distribution" in line.lower() and ":" in line:
            default_distro = line.split(":", 1)[1].strip() or None
            break
    return {"available": True, "default_distro": default_distro}


async def probe_tailscale(*, timeout: float = PROBE_TIMEOUT_SECONDS) -> dict[str, Any]:
    if not shutil.which("tailscale"):
        return {"available": False, "hostname": None, "https_ready": False}
    rc, out = await _run_probe_subprocess("tailscale", "status", "--json", timeout=timeout)
    if rc != 0 or not out.strip():
        return {"available": False, "hostname": None, "https_ready": False}
    try:
        data = json.loads(out)
        self_node = data.get("Self") if isinstance(data, dict) else None
        dns_name = str((self_node or {}).get("DNSName") or "").strip().rstrip(".") or None
        cert_domains = data.get("CertDomains") if isinstance(data, dict) else []
        https_ready = bool(cert_domains) or bool(dns_name and dns_name.endswith(".ts.net"))
        backend_state = str(data.get("BackendState") or "")
        running = backend_state.lower() in ("running", "")
        return {
            "available": running and bool(dns_name),
            "hostname": dns_name,
            "https_ready": bool(running and https_ready),
        }
    except Exception:
        return {"available": False, "hostname": None, "https_ready": False}


async def run_host_probes(*, timeout: float = PROBE_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Run all 5 Step 0 host probes concurrently with strict 1,500 ms per-probe timeout."""
    ollama_res, lmstudio_res, docker_res, wsl_res, ts_res = await asyncio.gather(
        probe_ollama(timeout=timeout),
        probe_lmstudio(timeout=timeout),
        probe_docker(timeout=timeout),
        probe_wsl2(timeout=timeout),
        probe_tailscale(timeout=timeout),
        return_exceptions=True,
    )

    def _safe(val: Any, fallback: dict[str, Any]) -> dict[str, Any]:
        return val if isinstance(val, dict) else dict(fallback)

    ollama = _safe(ollama_res, {"available": False, "models": [], "base_url": "http://127.0.0.1:11434"})
    lmstudio = _safe(lmstudio_res, {"available": False, "models": [], "base_url": "http://127.0.0.1:1234/v1"})
    docker = _safe(docker_res, {"available": False})
    wsl2 = _safe(wsl_res, {"available": False, "default_distro": None})
    tailscale = _safe(ts_res, {"available": False, "hostname": None, "https_ready": False})

    has_local_models = len(ollama.get("models") or []) >= 1 or len(lmstudio.get("models") or []) >= 1
    recommended_path = "local" if has_local_models else "free_router"

    return {
        "recommended_path": recommended_path,
        "probes": {
            "ollama": ollama,
            "lmstudio": lmstudio,
            "docker": docker,
            "wsl2": wsl2,
            "tailscale": tailscale,
        },
        "timeout_ms": int(timeout * 1000),
    }


# ---------------------------------------------------------------------------
# 2. Live Provider Key Auto-Detection & Validation
# ---------------------------------------------------------------------------


async def validate_provider_key(
    *,
    api_key: str,
    provider: Optional[str] = None,
    base_url: Optional[str] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    """
    Auto-detect provider from key prefix and validate against a lightweight `/models`
    endpoint. For OpenRouter, also runs a `:free` data-policy probe returning
    `policy_blocked: true` + `privacy_settings_url` remediation when blocked.
    """
    cleaned_key = (api_key or "").strip()
    if not cleaned_key:
        return {
            "valid": False,
            "provider": (provider or "unknown").strip().lower() or "unknown",
            "models": [],
            "policy_blocked": False,
            "message": "API key is required.",
            "privacy_disclosure": get_privacy_disclosure(provider or "custom"),
        }

    # Register key in SecretRedactor immediately so it can NEVER leak to logs or error strings
    secret_redactor.register(cleaned_key)

    detected_provider = detect_provider_from_key(cleaned_key, explicit_provider=provider)
    disclosure = get_privacy_disclosure(detected_provider)

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=KEY_VALIDATION_TIMEOUT_SECONDS)

    try:
        models: list[str] = []

        if detected_provider == "groq":
            resp = await client.get(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {cleaned_key}"},
            )
            if resp.status_code >= 400:
                return {
                    "valid": False,
                    "provider": "groq",
                    "models": [],
                    "policy_blocked": False,
                    "message": secret_redactor.redact_provider_error(cleaned_key, resp.status_code, resp.text),
                    "privacy_disclosure": disclosure,
                }
            data = resp.json()
            models = [f"groq/{m['id']}" for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
            return {
                "valid": True,
                "provider": "groq",
                "models": models[:25],
                "policy_blocked": False,
                "message": "Groq API key verified.",
                "privacy_disclosure": disclosure,
            }

        if detected_provider == "google":
            resp = await client.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                headers={"x-goog-api-key": cleaned_key},
            )
            if resp.status_code >= 400:
                return {
                    "valid": False,
                    "provider": "google",
                    "models": [],
                    "policy_blocked": False,
                    "message": secret_redactor.redact_provider_error(cleaned_key, resp.status_code, resp.text),
                    "privacy_disclosure": disclosure,
                }
            data = resp.json()
            for m in data.get("models") or []:
                if isinstance(m, dict) and m.get("name"):
                    short = str(m["name"]).replace("models/", "")
                    models.append(f"gemini/{short}")
            return {
                "valid": True,
                "provider": "google",
                "models": models[:25],
                "policy_blocked": False,
                "message": "Google AI Studio API key verified.",
                "privacy_disclosure": disclosure,
            }

        if detected_provider == "openrouter":
            resp = await client.get(
                "https://openrouter.ai/api/v1/models",
                headers={"Authorization": f"Bearer {cleaned_key}"},
            )
            if resp.status_code >= 400:
                return {
                    "valid": False,
                    "provider": "openrouter",
                    "models": [],
                    "policy_blocked": False,
                    "message": secret_redactor.redact_provider_error(cleaned_key, resp.status_code, resp.text),
                    "privacy_disclosure": disclosure,
                }
            data = resp.json()
            models = [
                f"openrouter/{m['id']}"
                for m in (data.get("data") or [])
                if isinstance(m, dict) and m.get("id")
            ]
            free_models = [m for m in models if ":free" in m]

            # Run lightweight :free data-policy probe
            probe_model = (
                free_models[0].replace("openrouter/", "", 1)
                if free_models
                else "google/gemini-2.0-flash-exp:free"
            )
            policy_resp = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {cleaned_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": probe_model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                },
            )
            if policy_resp.status_code in (403, 404):
                lower_body = (policy_resp.text or "").lower()
                if any(
                    marker in lower_body
                    for marker in ("data policy", "privacy", "free model publication", "no endpoints found")
                ):
                    return {
                        "valid": True,
                        "provider": "openrouter",
                        "models": (free_models or models)[:25],
                        "policy_blocked": True,
                        "privacy_settings_url": OPENROUTER_PRIVACY_SETTINGS_URL,
                        "message": (
                            "OpenRouter key is valid, but :free models are blocked by your OpenRouter data policy. "
                            "Enable free model publication in OpenRouter Privacy Settings."
                        ),
                        "privacy_disclosure": disclosure,
                    }

            return {
                "valid": True,
                "provider": "openrouter",
                "models": (free_models or models)[:25],
                "policy_blocked": False,
                "message": "OpenRouter API key and :free model policy verified.",
                "privacy_disclosure": disclosure,
            }

        if detected_provider == "nvidia":
            resp = await client.get(
                "https://integrate.api.nvidia.com/v1/models",
                headers={"Authorization": f"Bearer {cleaned_key}"},
            )
            if resp.status_code >= 400:
                return {
                    "valid": False,
                    "provider": "nvidia",
                    "models": [],
                    "policy_blocked": False,
                    "message": secret_redactor.redact_provider_error(cleaned_key, resp.status_code, resp.text),
                    "privacy_disclosure": disclosure,
                }
            data = resp.json()
            models = [
                f"nvidia/{m['id']}"
                for m in (data.get("data") or [])
                if isinstance(m, dict) and m.get("id")
            ]
            return {
                "valid": True,
                "provider": "nvidia",
                "models": models[:25],
                "policy_blocked": False,
                "message": "NVIDIA NIM API key verified.",
                "privacy_disclosure": disclosure,
            }

        if detected_provider == "anthropic":
            resp = await client.get(
                "https://api.anthropic.com/v1/models",
                headers={
                    "x-api-key": cleaned_key,
                    "anthropic-version": "2023-06-01",
                },
            )
            if resp.status_code >= 400:
                return {
                    "valid": False,
                    "provider": "anthropic",
                    "models": [],
                    "policy_blocked": False,
                    "message": secret_redactor.redact_provider_error(cleaned_key, resp.status_code, resp.text),
                    "privacy_disclosure": disclosure,
                }
            data = resp.json()
            models = [str(m["id"]) for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
            return {
                "valid": True,
                "provider": "anthropic",
                "models": models[:25],
                "policy_blocked": False,
                "message": "Anthropic API key verified.",
                "privacy_disclosure": disclosure,
            }

        # OpenAI, DeepSeek, or Custom OpenAI-compatible endpoint
        default_bases = {
            "openai": "https://api.openai.com/v1",
            "deepseek": "https://api.deepseek.com/v1",
        }
        effective_base = (base_url or default_bases.get(detected_provider, "")).strip().rstrip("/")
        if not effective_base:
            return {
                "valid": False,
                "provider": detected_provider,
                "models": [],
                "policy_blocked": False,
                "message": "base_url is required for custom provider validation.",
                "privacy_disclosure": disclosure,
            }

        models_url = effective_base if effective_base.endswith("/models") else f"{effective_base}/models"
        resp = await client.get(
            models_url,
            headers={"Authorization": f"Bearer {cleaned_key}"},
        )
        if resp.status_code >= 400:
            return {
                "valid": False,
                "provider": detected_provider,
                "models": [],
                "policy_blocked": False,
                "message": secret_redactor.redact_provider_error(cleaned_key, resp.status_code, resp.text),
                "privacy_disclosure": disclosure,
            }
        data = resp.json()
        models = [str(m["id"]) for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
        return {
            "valid": True,
            "provider": detected_provider,
            "models": models[:25],
            "policy_blocked": False,
            "message": f"{detected_provider.title()} API key verified.",
            "privacy_disclosure": disclosure,
        }
    except httpx.TimeoutException:
        return {
            "valid": False,
            "provider": detected_provider,
            "models": [],
            "policy_blocked": False,
            "message": f"Validation request for '{detected_provider}' timed out.",
            "privacy_disclosure": disclosure,
        }
    except Exception as exc:
        logger.warning(
            "Provider validation error (%s): %s",
            detected_provider,
            secret_redactor.redact(str(exc)),
        )
        return {
            "valid": False,
            "provider": detected_provider,
            "models": [],
            "policy_blocked": False,
            "message": secret_redactor.redact(str(exc)),
            "privacy_disclosure": disclosure,
        }
    finally:
        if owns_client:
            await client.aclose()


# ---------------------------------------------------------------------------
# 3. Onboarding Completion & Immediate Default + Quick Model Auto-Bind
# ---------------------------------------------------------------------------


def get_onboarding_status() -> dict[str, Any]:
    data = settings_store.get_settings()
    general = data.get("general") or {}
    models_cfg = data.get("models") or {}
    secrets_masked = data.get("secrets") or {}
    configured_providers = [
        k.replace("_api_key", "")
        for k, meta in secrets_masked.items()
        if k.endswith("_api_key") and isinstance(meta, dict) and meta.get("configured")
    ]
    return {
        "completed": bool(general.get("onboarding_completed", False)),
        "skipped_demo": bool(general.get("skipped_demo", False)),
        "onboarding_path": str(general.get("onboarding_path") or ""),
        "default_model": str(models_cfg.get("default_model") or settings.default_model or "auto"),
        "quick_model": str(models_cfg.get("quick_model") or settings.quick_model or "auto"),
        "configured_providers": sorted(configured_providers),
    }


async def complete_onboarding(payload: dict[str, Any]) -> dict[str, Any]:
    """
    Finalize First-Run Wizard:
    - Persist validated keys strictly into DPAPI `secrets.vault` (never `settings.json` or `.env`).
    - Persist non-secret provider, workspace, theme, density defaults into `settings.json`.
    - Auto-bind active `default_model` + `quick_model` immediately so initial chat is attached.
    - Support `skipped_demo: true` cleanly.
    """
    skipped_demo = bool(payload.get("skipped_demo", False))
    onboarding_path = str(payload.get("onboarding_path") or ("demo" if skipped_demo else "free_router")).strip()
    active_provider = str(payload.get("active_provider") or ("local" if onboarding_path == "local" else "free_router")).strip()
    available_models = [str(m).strip() for m in (payload.get("available_models") or []) if str(m).strip()]

    # Collect API keys -> secrets dict routed strictly to DPAPI vault
    secrets_patch: dict[str, str] = {}
    raw_keys = payload.get("api_keys")
    if isinstance(raw_keys, dict):
        for k, v in raw_keys.items():
            val = str(v or "").strip()
            if not val:
                continue
            field = k if k in SECRET_FIELD_TO_VAULT_KEY else f"{k.strip().lower()}_api_key"
            if field in SECRET_FIELD_TO_VAULT_KEY:
                secrets_patch[field] = val

    # Auto-bind default_model & quick_model immediately
    explicit_default = str(payload.get("default_model") or "").strip()
    if skipped_demo and not explicit_default:
        bound_default = "auto"
    elif explicit_default:
        bound_default = explicit_default
    elif available_models:
        bound_default = available_models[0]
    else:
        bound_default = PROVIDER_DEFAULT_MODELS.get(active_provider, "auto")

    explicit_quick = str(payload.get("quick_model") or "").strip()
    if explicit_quick and explicit_quick.lower() != "auto":
        bound_quick = explicit_quick
    else:
        quick_info = resolve_quick_model(
            available_models=available_models or ([bound_default] if bound_default != "auto" else None),
            explicit_override=None,
        )
        bound_quick = quick_info["model"]

    patch: dict[str, Any] = {
        "general": {
            "onboarding_completed": True,
            "skipped_demo": skipped_demo,
            "onboarding_path": onboarding_path,
        },
        "models": {
            "default_model": bound_default,
            "quick_model": bound_quick,
            "active_provider": active_provider,
        },
    }

    if payload.get("theme"):
        patch["general"]["theme"] = str(payload["theme"]).strip().lower()
    if payload.get("density"):
        patch["general"]["density"] = str(payload["density"]).strip().lower()
    if payload.get("language"):
        patch["general"]["language"] = str(payload["language"]).strip().lower()
    if payload.get("workspace_dir"):
        patch["general"]["workspace_dir"] = str(payload["workspace_dir"]).strip()
    if payload.get("custom_base_url"):
        patch["models"]["custom_base_url"] = validate_custom_base_url(payload["custom_base_url"])
    if payload.get("custom_provider_name"):
        patch["models"]["custom_provider_name"] = str(payload["custom_provider_name"]).strip()
    if secrets_patch:
        patch["secrets"] = secrets_patch

    save_result = await settings_store.patch_settings(patch)

    return {
        "completed": True,
        "skipped_demo": skipped_demo,
        "onboarding_path": onboarding_path,
        "default_model": bound_default,
        "quick_model": bound_quick,
        "restart_required": save_result["restart_required"],
        "restart_reasons": save_result["restart_reasons"],
        "settings": save_result["settings"],
    }
