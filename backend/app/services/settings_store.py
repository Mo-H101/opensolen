"""
Unified Settings Store, Diagnostics, About & Search Provider Probe (Milestone 4.1 / SPEC_02).

Security Invariants:
- Non-secret preferences are persisted atomically in `<app_data_dir>/settings.json`.
- User-entered API keys & remote passphrases are NEVER written to `settings.json` or `.env`;
  they go exclusively into DPAPI `secrets.vault` (M2.2), and are returned strictly masked
  (`configured: bool`, `last4: str | None`).
- `backend/mcp_servers.json` remains disk-locked (read-only inspection only).
- `CATALOG_SYNC_DISABLED` defaults to `True` (opt-in only) and `telemetry_enabled` is always `False`.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import platform
import sys
import threading
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from app.brand import get_brand
from app.core.config import (
    settings,
    validate_terminal_docker_image,
    validate_terminal_docker_network,
    validate_terminal_isolation_mode,
    validate_terminal_wsl_distro,
)
from app.core.redaction import secret_redactor
from app.core.vault import SecretsVault, atomic_write_bytes, get_vault
from app.services.auth import hash_passphrase_async
from app.services.llm.router_key_sync import (
    ROUTER_SYNCED_SECRET_FIELDS,
    get_router_active_platforms,
    sync_vault_keys_to_router,
)
from app.services.packs.download_manager import download_manager

logger = logging.getLogger("opensolen.settings")

APP_VERSION = "2.0.0"
APP_LICENSE = "Apache-2.0"

DUCKDUCKGO_LABEL = "Experimental Keyless Search (unofficial; low-volume personal use)"

# Map logical setting secret field names -> canonical DPAPI secrets.vault key names
SECRET_FIELD_TO_VAULT_KEY: dict[str, str] = {
    "groq_api_key": "GROQ_API_KEY",
    "google_api_key": "GOOGLE_API_KEY",
    "openrouter_api_key": "OPENROUTER_API_KEY",
    "nvidia_api_key": "NVIDIA_API_KEY",
    "openai_api_key": "OPENAI_API_KEY",
    "anthropic_api_key": "ANTHROPIC_API_KEY",
    "deepseek_api_key": "DEEPSEEK_API_KEY",
    "custom_api_key": "CUSTOM_PROVIDER_API_KEY",
    "you_api_key": "YOU_API_KEY",
    "tavily_api_key": "TAVILY_API_KEY",
    "brave_api_key": "BRAVE_API_KEY",
    "remote_passphrase": "OPENSOLEN_ACCESS_PASSPHRASE_HASH",
}

_API_KEY_PREFIXES: tuple[str, ...] = (
    "nvapi-",
    "AIza",
    "gsk_",
    "sk-or-",
    "sk-ant-",
    "sk-",
)

API_KEY_IN_URL_HINT = (
    "That looks like an API key — paste it into the matching provider key field "
    "above (or the Custom API Key field) instead."
)


def validate_custom_base_url(value: Any) -> str:
    """Validate Custom OpenAI-Compatible Base URL (empty or http(s)://host, rejecting API keys)."""
    cleaned = str(value or "").strip()
    if not cleaned:
        return ""
    if any(cleaned.startswith(prefix) for prefix in _API_KEY_PREFIXES):
        raise ValueError(API_KEY_IN_URL_HINT)
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not (parsed.hostname or "").strip():
        raise ValueError(
            "Custom OpenAI-Compatible Base URL must be empty or a valid http:// or https:// URL."
        )
    return cleaned

# Changes to these dotted paths or secret fields require a backend/router service restart
RESTART_REQUIRED_PATHS: dict[str, str] = {
    "privacy.opensolen_host": "Bind host changed (requires server restart).",
    "privacy.opensolen_port": "Server port changed (requires server restart).",
    "privacy.remote_access_enabled": "Remote access listener mode changed (requires server restart).",
    "privacy.opensolen_tailscale_hostname": "Tailscale hostname allowlist changed (requires server restart).",
    "privacy.opensolen_lan_host": "LAN host allowlist changed (requires server restart).",
    "privacy.catalog_sync_disabled": "CATALOG_SYNC_DISABLED changed (requires router restart).",
    "about.catalog_sync_disabled": "CATALOG_SYNC_DISABLED changed (requires router restart).",
    "models.custom_base_url": "Custom provider base URL changed (requires router reload/restart).",
}

RESTART_REQUIRED_SECRETS: dict[str, str] = {
    "groq_api_key": "Groq API key updated in vault (router restart required to pick up new key).",
    "google_api_key": "Google AI Studio API key updated in vault (router restart required).",
    "openrouter_api_key": "OpenRouter API key updated in vault (router restart required).",
    "nvidia_api_key": "NVIDIA NIM API key updated in vault (router restart required).",
    "openai_api_key": "OpenAI API key updated in vault (router restart required).",
    "anthropic_api_key": "Anthropic API key updated in vault (router restart required).",
    "deepseek_api_key": "DeepSeek API key updated in vault (router restart required).",
    "custom_api_key": "Custom provider API key updated in vault (router restart required).",
}


def default_settings_payload() -> dict[str, Any]:
    """Return canonical 8-tab default non-secret user preferences."""
    return {
        "schema_version": 1,
        "general": {
            "theme": "system",
            "density": "comfortable",
            "language": "auto",
            "workspace_dir": str(settings.workspace_path),
            "onboarding_completed": False,
            "skipped_demo": False,
            "onboarding_path": "",
        },
        "models": {
            "default_model": settings.default_model or "auto",
            "quick_model": getattr(settings, "quick_model", "auto") or "auto",
            "model_routing_enabled": bool(settings.model_routing_enabled),
            "active_provider": "free_router",
            "ollama_base_url": "http://127.0.0.1:11434",
            "lmstudio_base_url": "http://127.0.0.1:1234/v1",
            "custom_provider_name": "",
            "custom_base_url": "",
            "model_routes": {
                "general": settings.model_route_general,
                "coding": settings.model_route_coding,
                "research": settings.model_route_research,
                "tutor": settings.model_route_tutor,
                "agent": settings.model_route_agent,
                "heavy": settings.model_route_heavy,
                "vision": settings.model_route_vision,
                "vision_heavy": settings.model_route_vision_heavy,
            },
        },
        "voice": {
            "tts_provider": settings.tts_provider,
            "tts_default_en_voice": settings.tts_default_en_voice,
            "tts_default_fa_voice": settings.tts_default_fa_voice,
            "tts_idle_ttl_seconds": float(settings.tts_idle_ttl_seconds),
            "tts_auto_read": False,
        },
        "packs": {
            "rag_enabled": True,
            "rag_top_k": int(settings.rag_top_k),
            "rag_max_distance": float(settings.rag_max_distance),
            "playwright_enabled": False,
            "pdf_direct_read_max_tokens": 12000,
        },
        "connectors": {
            "search_provider": "duckduckgo",
            "duckduckgo_label": DUCKDUCKGO_LABEL,
            "searxng_url": "",
            "terminal_isolation_mode": settings.terminal_isolation_mode,
            "terminal_docker_image": settings.terminal_docker_image,
            "terminal_docker_network": settings.terminal_docker_network,
            "terminal_wsl_distro": settings.terminal_wsl_distro,
            "mcp_servers_readonly": True,
        },
        "privacy": {
            "remote_access_enabled": bool(settings.opensolen_access_passphrase_hash or settings.opensolen_access_token),
            "opensolen_host": settings.opensolen_host,
            "opensolen_port": int(settings.opensolen_port),
            "opensolen_tailscale_hostname": settings.opensolen_tailscale_hostname,
            "opensolen_lan_host": settings.opensolen_lan_host,
            "opensolen_auth_localhost_bypass": bool(settings.opensolen_auth_localhost_bypass),
            "telemetry_enabled": False,
            "catalog_sync_disabled": bool(getattr(settings, "catalog_sync_disabled", True)),
        },
        "data": {
            "chat_attachment_ttl_days": int(settings.chat_attachment_ttl_days),
            "memory_watcher_enabled": bool(settings.memory_watcher_enabled),
            "memory_vector_enabled": bool(settings.memory_vector_enabled),
            "memory_auto_approve_writes": bool(settings.memory_auto_approve_writes),
            "auto_backup_enabled": False,
        },
        "about": {
            "catalog_sync_disabled": bool(getattr(settings, "catalog_sync_disabled", True)),
            "telemetry_enabled": False,
        },
    }


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = deepcopy(v)
    return merged


def _mask_secret(raw: Optional[str]) -> dict[str, Any]:
    val = (raw or "").strip()
    if not val:
        return {"configured": False, "last4": None}
    # Never expose last4 of Argon2id/scrypt hash strings
    if val.startswith(("$argon2", "$scrypt$")):
        return {"configured": True, "last4": None}
    last4 = val[-4:] if len(val) >= 8 else None
    return {"configured": True, "last4": last4}


def _strip_secret_keys_from_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Defense-in-depth: guarantee no raw secret field ever lands in settings.json."""
    cleaned: dict[str, Any] = {}
    for k, v in data.items():
        if k == "secrets" or k in SECRET_FIELD_TO_VAULT_KEY:
            continue
        if isinstance(v, dict):
            cleaned[k] = _strip_secret_keys_from_dict(v)
        else:
            cleaned[k] = v
    return cleaned


class SettingsStore:
    """Atomic `<app_data_dir>/settings.json` store with DPAPI vault secret routing."""

    def __init__(
        self,
        *,
        settings_path: Path | None = None,
        vault: SecretsVault | None = None,
    ) -> None:
        self._explicit_path = Path(settings_path).resolve() if settings_path is not None else None
        self._explicit_vault = vault
        self._lock = threading.RLock()

    @property
    def path(self) -> Path:
        if self._explicit_path is not None:
            return self._explicit_path
        return settings.settings_file_path

    @property
    def vault(self) -> SecretsVault:
        return self._explicit_vault if self._explicit_vault is not None else get_vault()

    def load_raw(self) -> dict[str, Any]:
        with self._lock:
            defaults = default_settings_payload()
            if not self.path.is_file():
                return defaults
            try:
                stored = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(stored, dict):
                    return defaults
                merged = _deep_merge(defaults, _strip_secret_keys_from_dict(stored))
                # Hard invariants
                merged["privacy"]["telemetry_enabled"] = False
                merged["about"]["telemetry_enabled"] = False
                merged["connectors"]["mcp_servers_readonly"] = True
                merged["connectors"]["duckduckgo_label"] = DUCKDUCKGO_LABEL
                return merged
            except Exception as exc:
                logger.warning("Failed to parse settings.json, returning defaults: %s", exc)
                return defaults

    def get_masked_secrets(self) -> dict[str, dict[str, Any]]:
        vault_data = self.vault.load()
        masked: dict[str, dict[str, Any]] = {}
        for field_name, vault_key in SECRET_FIELD_TO_VAULT_KEY.items():
            masked[field_name] = _mask_secret(vault_data.get(vault_key))
        return masked

    def get_settings(self) -> dict[str, Any]:
        data = self.load_raw()
        data["secrets"] = self.get_masked_secrets()
        data["router_sync"] = get_router_active_platforms()
        return data

    def _apply_live_runtime_settings(self, data: dict[str, Any]) -> None:
        """Apply runtime-safe settings immediately to the active `settings` singleton."""
        models_cfg = data.get("models") or {}
        if models_cfg.get("default_model"):
            settings.default_model = str(models_cfg["default_model"]).strip() or "auto"
        if models_cfg.get("quick_model"):
            settings.quick_model = str(models_cfg["quick_model"]).strip() or "auto"
        if "model_routing_enabled" in models_cfg:
            settings.model_routing_enabled = bool(models_cfg["model_routing_enabled"])

        voice_cfg = data.get("voice") or {}
        if voice_cfg.get("tts_provider"):
            settings.tts_provider = str(voice_cfg["tts_provider"]).strip().lower()
        if voice_cfg.get("tts_default_en_voice"):
            settings.tts_default_en_voice = str(voice_cfg["tts_default_en_voice"]).strip()
        if voice_cfg.get("tts_default_fa_voice"):
            settings.tts_default_fa_voice = str(voice_cfg["tts_default_fa_voice"]).strip()

        conn_cfg = data.get("connectors") or {}
        if conn_cfg.get("terminal_isolation_mode"):
            settings.terminal_isolation_mode = validate_terminal_isolation_mode(
                str(conn_cfg["terminal_isolation_mode"])
            )
        if conn_cfg.get("terminal_docker_image"):
            settings.terminal_docker_image = validate_terminal_docker_image(
                str(conn_cfg["terminal_docker_image"])
            )
        if conn_cfg.get("terminal_docker_network"):
            settings.terminal_docker_network = validate_terminal_docker_network(
                str(conn_cfg["terminal_docker_network"])
            )
        if "terminal_wsl_distro" in conn_cfg:
            settings.terminal_wsl_distro = validate_terminal_wsl_distro(
                str(conn_cfg.get("terminal_wsl_distro") or "")
            )

        privacy_cfg = data.get("privacy") or {}
        if "catalog_sync_disabled" in privacy_cfg:
            settings.catalog_sync_disabled = bool(privacy_cfg["catalog_sync_disabled"])

    async def patch_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Validate, persist non-secret preferences to settings.json, route secrets to DPAPI vault."""
        if not isinstance(patch, dict):
            raise ValueError("Settings patch must be a JSON object.")

        # Extract secrets from nested `secrets` dict or top-level known secret keys
        incoming_secrets: dict[str, Optional[str]] = {}
        raw_secrets = patch.get("secrets")
        if isinstance(raw_secrets, dict):
            for k, v in raw_secrets.items():
                if k in SECRET_FIELD_TO_VAULT_KEY:
                    incoming_secrets[k] = None if v is None else str(v)
        for k in list(patch.keys()):
            if k in SECRET_FIELD_TO_VAULT_KEY:
                v = patch[k]
                incoming_secrets[k] = None if v is None else str(v)

        restart_reasons: list[str] = []

        # 1. Persist secrets strictly into DPAPI secrets.vault and live-sync router keys
        router_sync_result: dict[str, Any] | None = None
        if incoming_secrets:
            vault_updates: dict[str, str] = {}
            vault_deletes: list[str] = []
            touched_router_platforms: list[str] = []
            for field_name, raw_val in incoming_secrets.items():
                vault_key = SECRET_FIELD_TO_VAULT_KEY[field_name]
                cleaned = (raw_val or "").strip()
                if not cleaned:
                    vault_deletes.append(vault_key)
                elif field_name == "remote_passphrase":
                    hashed = await hash_passphrase_async(cleaned)
                    vault_updates[vault_key] = hashed
                    settings.opensolen_access_passphrase_hash = hashed
                else:
                    vault_updates[vault_key] = cleaned
                    secret_redactor.register(cleaned)

                if field_name in ROUTER_SYNCED_SECRET_FIELDS:
                    touched_router_platforms.append(ROUTER_SYNCED_SECRET_FIELDS[field_name])

            if vault_updates:
                self.vault.update_many(vault_updates)
            for dk in vault_deletes:
                self.vault.delete(dk)

            if touched_router_platforms:
                router_sync_result = sync_vault_keys_to_router(
                    vault=self.vault,
                    platforms=touched_router_platforms,
                )

            for field_name in incoming_secrets:
                if field_name in RESTART_REQUIRED_SECRETS:
                    if (
                        field_name in ROUTER_SYNCED_SECRET_FIELDS
                        and router_sync_result is not None
                        and router_sync_result.get("synced")
                    ):
                        # Key was synced live into Model Router's freeapi.db — no restart needed
                        continue
                    restart_reasons.append(RESTART_REQUIRED_SECRETS[field_name])

        # 2. Merge & validate non-secret preferences into settings.json
        non_secret_patch = _strip_secret_keys_from_dict(patch)
        # Support top-level or nested `custom_openai_base_url` alias and validate strictly
        if "custom_openai_base_url" in non_secret_patch:
            alias_val = non_secret_patch.pop("custom_openai_base_url")
            models_patch = dict(non_secret_patch.get("models") or {}) if isinstance(non_secret_patch.get("models"), dict) else {}
            models_patch["custom_base_url"] = alias_val
            non_secret_patch["models"] = models_patch
        if isinstance(non_secret_patch.get("models"), dict):
            models_patch = non_secret_patch["models"]
            if "custom_openai_base_url" in models_patch:
                models_patch["custom_base_url"] = models_patch.pop("custom_openai_base_url")
            if "custom_base_url" in models_patch:
                models_patch["custom_base_url"] = validate_custom_base_url(
                    models_patch.get("custom_base_url")
                )
        with self._lock:
            current = self.load_raw()
            updated = _deep_merge(current, non_secret_patch)
            if isinstance(updated.get("models"), dict) and "custom_base_url" in updated["models"]:
                updated["models"]["custom_base_url"] = validate_custom_base_url(
                    updated["models"].get("custom_base_url")
                )

            # Sync catalog_sync_disabled across privacy & about tabs
            if "about" in non_secret_patch and isinstance(non_secret_patch["about"], dict):
                if "catalog_sync_disabled" in non_secret_patch["about"]:
                    updated["privacy"]["catalog_sync_disabled"] = bool(
                        non_secret_patch["about"]["catalog_sync_disabled"]
                    )
            if "privacy" in non_secret_patch and isinstance(non_secret_patch["privacy"], dict):
                if "catalog_sync_disabled" in non_secret_patch["privacy"]:
                    updated["about"]["catalog_sync_disabled"] = bool(
                        non_secret_patch["privacy"]["catalog_sync_disabled"]
                    )

            # Validate terminal isolation settings strictly before saving
            conn = updated.get("connectors") or {}
            conn["terminal_isolation_mode"] = validate_terminal_isolation_mode(
                str(conn.get("terminal_isolation_mode") or "local")
            )
            conn["terminal_docker_image"] = validate_terminal_docker_image(
                str(conn.get("terminal_docker_image") or "python:3.12-slim")
            )
            conn["terminal_docker_network"] = validate_terminal_docker_network(
                str(conn.get("terminal_docker_network") or "none")
            )
            conn["terminal_wsl_distro"] = validate_terminal_wsl_distro(
                str(conn.get("terminal_wsl_distro") or "")
            )
            conn["mcp_servers_readonly"] = True
            conn["duckduckgo_label"] = DUCKDUCKGO_LABEL
            updated["connectors"] = conn

            # Hard privacy invariants
            updated["privacy"]["telemetry_enabled"] = False
            updated["about"]["telemetry_enabled"] = False

            # Detect restart-required field changes
            for dotted, reason in RESTART_REQUIRED_PATHS.items():
                sec, key = dotted.split(".", 1)
                old_val = (current.get(sec) or {}).get(key)
                new_val = (updated.get(sec) or {}).get(key)
                if old_val != new_val and reason not in restart_reasons:
                    restart_reasons.append(reason)

            encoded = json.dumps(updated, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
            atomic_write_bytes(self.path, encoded, apply_dacl=False)
            self._apply_live_runtime_settings(updated)

        result: dict[str, Any] = {
            "saved": True,
            "restart_required": bool(restart_reasons),
            "restart_reasons": restart_reasons,
            "settings": self.get_settings(),
        }
        if router_sync_result is not None:
            result["router_sync"] = router_sync_result
        return result


settings_store = SettingsStore()


# ---------------------------------------------------------------------------
# Search Provider [Test Search] & DuckDuckGo / SearXNG Guardrails
# ---------------------------------------------------------------------------


async def test_search_provider(
    *,
    provider: str,
    query: str = "OpenSolen local AI assistant",
    searxng_url: Optional[str] = None,
    api_key: Optional[str] = None,
    http_client: Optional[httpx.AsyncClient] = None,
) -> dict[str, Any]:
    """
    Probe a configured web search provider (`duckduckgo`, `you`, `searxng`, `tavily`, `brave`).

    - Explicitly labels DuckDuckGo as `"Experimental Keyless Search (unofficial; low-volume personal use)"`.
    - For SearXNG, explicitly detects HTTP 403 or HTML-instead-of-JSON when `format=json` is
      disabled on the instance and returns an actionable `fix_hint`.
    """
    clean_provider = (provider or "duckduckgo").strip().lower()
    valid_providers = {"duckduckgo", "you", "searxng", "tavily", "brave"}
    if clean_provider not in valid_providers:
        raise ValueError(f"Unsupported search provider '{provider}'. Allowed: {sorted(valid_providers)}")

    if api_key:
        secret_redactor.register(api_key)

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=httpx.Timeout(connect=3.0, read=5.0, write=3.0, pool=3.0))

    try:
        if clean_provider == "duckduckgo":
            resp = await client.get(
                "https://api.duckduckgo.com/",
                params={"q": query, "format": "json", "no_html": "1"},
                headers={"User-Agent": "OpenSolen/2.0"},
            )
            ok = resp.status_code == 200
            return {
                "ok": ok,
                "provider": "duckduckgo",
                "label": DUCKDUCKGO_LABEL,
                "status_code": resp.status_code,
                "message": (
                    "DuckDuckGo experimental keyless search responded cleanly."
                    if ok
                    else f"DuckDuckGo returned HTTP {resp.status_code} (rate-limited or unavailable)."
                ),
            }

        if clean_provider == "searxng":
            base = (searxng_url or "").strip().rstrip("/")
            if not base:
                return {
                    "ok": False,
                    "provider": "searxng",
                    "error_code": "missing_url",
                    "message": "SearXNG base URL is required.",
                }
            search_endpoint = f"{base}/search" if not base.endswith("/search") else base
            resp = await client.get(
                search_endpoint,
                params={"q": query, "format": "json"},
                headers={"Accept": "application/json", "User-Agent": "OpenSolen/2.0"},
            )
            content_type = (resp.headers.get("content-type") or "").lower()
            body_preview = (resp.text or "")[:300].strip()

            if resp.status_code == 403:
                return {
                    "ok": False,
                    "provider": "searxng",
                    "status_code": 403,
                    "error_code": "searxng_json_forbidden",
                    "message": "SearXNG returned HTTP 403 Forbidden for format=json.",
                    "fix_hint": (
                        "Enable JSON output on your SearXNG instance by adding 'json' under "
                        "`search.formats:` in `settings.yml` (e.g., `formats: [html, json]`) and restarting SearXNG."
                    ),
                }

            looks_like_html = "text/html" in content_type or body_preview.lower().startswith(("<!doctype html", "<html"))
            if resp.status_code == 200 and looks_like_html:
                return {
                    "ok": False,
                    "provider": "searxng",
                    "status_code": 200,
                    "error_code": "searxng_html_instead_of_json",
                    "message": "SearXNG returned HTML instead of JSON for `format=json`.",
                    "fix_hint": (
                        "JSON format appears disabled on this SearXNG instance. Add `json` to "
                        "`search.formats` in your SearXNG `settings.yml` and restart SearXNG."
                    ),
                }

            if resp.status_code == 200:
                try:
                    payload = resp.json()
                    if isinstance(payload, dict) and "results" in payload:
                        return {
                            "ok": True,
                            "provider": "searxng",
                            "status_code": 200,
                            "result_count": len(payload.get("results") or []),
                            "message": "SearXNG JSON API responded cleanly.",
                        }
                except Exception:
                    pass
                return {
                    "ok": False,
                    "provider": "searxng",
                    "status_code": 200,
                    "error_code": "searxng_invalid_json",
                    "message": "SearXNG returned an unexpected non-JSON payload.",
                    "fix_hint": "Verify `search.formats` includes `json` in SearXNG `settings.yml`.",
                }

            return {
                "ok": False,
                "provider": "searxng",
                "status_code": resp.status_code,
                "message": f"SearXNG returned HTTP {resp.status_code}.",
            }

        # Keyed API search providers (You, Tavily, Brave)
        vault_key_name = SECRET_FIELD_TO_VAULT_KEY.get(f"{clean_provider}_api_key", "")
        effective_key = (api_key or (settings_store.vault.get(vault_key_name) if vault_key_name else "") or "").strip()
        if not effective_key:
            return {
                "ok": False,
                "provider": clean_provider,
                "error_code": "missing_api_key",
                "message": f"No API key configured for {clean_provider}.",
            }
        secret_redactor.register(effective_key)

        if clean_provider == "you":
            resp = await client.get(
                "https://ydc-index.io/v1/search",
                params={"query": query},
                headers={"X-API-Key": effective_key},
            )
        elif clean_provider == "tavily":
            resp = await client.post(
                "https://api.tavily.com/search",
                json={"api_key": effective_key, "query": query, "max_results": 1},
            )
        else:  # brave
            resp = await client.get(
                "https://api.search.brave.com/res/v1/web/search",
                params={"q": query, "count": 1},
                headers={"X-Subscription-Token": effective_key, "Accept": "application/json"},
            )

        if resp.status_code < 400:
            return {
                "ok": True,
                "provider": clean_provider,
                "status_code": resp.status_code,
                "message": f"{clean_provider.title()} Search API key verified.",
            }
        return {
            "ok": False,
            "provider": clean_provider,
            "status_code": resp.status_code,
            "message": secret_redactor.redact_provider_error(effective_key, resp.status_code, resp.text),
        }
    except httpx.TimeoutException:
        return {
            "ok": False,
            "provider": clean_provider,
            "error_code": "timeout",
            "message": f"Search probe for '{clean_provider}' timed out.",
        }
    except Exception as exc:
        return {
            "ok": False,
            "provider": clean_provider,
            "error_code": "transport_error",
            "message": secret_redactor.redact(str(exc)),
        }
    finally:
        if owns_client:
            await client.aclose()


# ---------------------------------------------------------------------------
# Diagnostics Bundle & About Endpoint Helpers
# ---------------------------------------------------------------------------


async def build_diagnostics_bundle() -> dict[str, Any]:
    """Build a strictly redacted diagnostic summary via `SecretRedactor` (zero raw secrets)."""
    from app.services.terminal_tool import get_terminal_isolation_status

    terminal_status = await get_terminal_isolation_status()
    packs_info = download_manager.list_packs()
    current_settings = settings_store.get_settings()
    vault_meta = settings_store.vault.status()

    bundle = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "app": {
            "brand": get_brand().display_name,
            "version": APP_VERSION,
            "license": APP_LICENSE,
            "python_version": sys.version.split()[0],
            "platform": platform.platform(),
        },
        "vault": vault_meta,
        "terminal": terminal_status,
        "packs": {
            "installed": [p["id"] for p in packs_info["packs"] if p["installed"]],
            "disk": packs_info["disk"],
        },
        "settings": current_settings,
    }
    return secret_redactor.redact_obj(bundle)


def build_about_payload() -> dict[str, Any]:
    """Return About tab metadata: version, license, zero telemetry, catalog sync status, and pack model cards."""
    current = settings_store.load_raw()
    packs_info = download_manager.list_packs()
    installed_cards: list[dict[str, Any]] = []
    all_pack_licenses: list[dict[str, Any]] = []

    for pack in packs_info["packs"]:
        all_pack_licenses.append(
            {
                "id": pack["id"],
                "name": pack["name"],
                "license": pack["license"],
                "installed": pack["installed"],
                "license_notice": pack.get("license_notice"),
                "provenance_notice": pack.get("provenance_notice"),
            }
        )
        if pack["installed"] and pack.get("model_card"):
            installed_cards.append(
                {
                    "pack_id": pack["id"],
                    "name": pack["name"],
                    "model_card": pack["model_card"],
                    "provenance_notice": pack.get("provenance_notice"),
                }
            )

    return {
        "name": get_brand().display_name,
        "version": APP_VERSION,
        "license": APP_LICENSE,
        "telemetry_enabled": False,
        "catalog_sync_disabled": bool((current.get("privacy") or {}).get("catalog_sync_disabled", True)),
        "installed_pack_model_cards": installed_cards,
        "licenses_summary": {
            "core": "Apache-2.0 (100% permissive Python & Node core; zero in-process copyleft dependencies)",
            "optional_packs": all_pack_licenses,
        },
    }
