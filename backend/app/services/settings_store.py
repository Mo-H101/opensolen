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
import os
from pathlib import Path
import platform
import re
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
from app.core.redaction import redact_user_paths_obj, secret_redactor
from app.core.vault import SecretsVault, atomic_write_bytes, get_vault
from app.services.auth import hash_passphrase_async
from app.services.llm.router_key_sync import (
    EXTRA_ROUTER_KEYS_VAULT_KEY,
    MANAGED_ROUTER_PLATFORMS,
    ROUTER_SYNCED_SECRET_FIELDS,
    get_router_active_platforms,
    load_extra_router_keys,
    sync_vault_keys_to_router,
)
from app.services.packs.download_manager import download_manager

logger = logging.getLogger("opensolen.settings")

APP_VERSION = get_brand().version
APP_LICENSE = "Apache-2.0"
APP_CREATOR = "Mo-H101"
APP_REPO_URL = "https://github.com/Mo-H101/opensolen"
APP_RELEASES_JSON_URL = "https://github.com/Mo-H101/opensolen/releases/latest/download/latest.json"
APP_CACHED_RELEASE_NOTES = (
    "## OpenSolen v2.1 — Flagship Desktop Edition\n\n"
    "- **Flagship 7-Tab Settings & Slide-Over Drawers:** Progressive disclosure with calm four-layer surfaces, keyboard-first Esc focus restoration, and quiet inline auto-save.\n"
    "- **In-App Signed Auto-Updates:** 6-state bottom-left update pill with Ed25519 signature verification, WAL-safe service shutdown, and active-work restart guard.\n"
    "- **Fast Startup & SSE Performance:** Lazy-loaded startup views, decoupled post-turn indexing, and circuit-breaker routing.\n"
    "- **Privacy First:** DPAPI-encrypted secret vault, zero telemetry, and redacted diagnostic exports."
)

DUCKDUCKGO_LABEL = "Experimental Keyless Search (unofficial; low-volume personal use)"
RUNTIME_BIND_FILENAME = "runtime-bind.json"
VALID_RUNTIME_BIND_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "0.0.0.0"})


def write_runtime_bind_host(bind_host: str, *, data_dir: Path | None = None) -> Path:
    """Atomically persist the validated runtime bind host (`127.0.0.1` or `0.0.0.0`) for Tauri."""
    cleaned = str(bind_host or "").strip()
    safe_host = "0.0.0.0" if cleaned == "0.0.0.0" else "127.0.0.1"
    target_dir = Path(data_dir).resolve() if data_dir is not None else settings.app_data_path
    target_path = target_dir / RUNTIME_BIND_FILENAME
    payload = json.dumps({"bind_host": safe_host}, indent=2, sort_keys=True).encode("utf-8")
    atomic_write_bytes(target_path, payload, apply_dacl=False)
    return target_path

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


def validate_workspace_dir(value: Any) -> str:
    """Validate a user-selected sandboxed Workspace Folder path and ensure it exists."""
    cleaned = str(value or "").strip().strip('"').strip("'")
    if not cleaned:
        raise ValueError("Workspace folder path cannot be empty.")
    if "\x00" in cleaned or "\n" in cleaned or "\r" in cleaned:
        raise ValueError("Workspace folder path contains invalid control characters.")
    raw_path = Path(cleaned).expanduser()
    if not raw_path.is_absolute():
        raise ValueError("Workspace folder path must be an absolute directory path.")
    if ".." in raw_path.parts:
        raise ValueError("Workspace folder path must not contain '..' traversal segments.")
    try:
        resolved = raw_path.resolve()
    except OSError as exc:
        raise ValueError(f"Invalid workspace folder path: {exc}") from exc
    # Refuse bare drive/filesystem roots (e.g. C:\ or /) to keep AI tools safely sandboxed
    if resolved == resolved.parent:
        raise ValueError(
            "Workspace folder cannot be a drive or filesystem root; choose a dedicated subfolder."
        )
    if resolved.exists() and not resolved.is_dir():
        raise ValueError("Workspace folder path points to a file, not a directory.")
    try:
        resolved.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(f"Cannot access or create workspace folder: {exc}") from exc
    return str(resolved)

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


def _merge_recent_workspace_folders(
    existing: Any,
    active_dir: str,
    *,
    max_items: int = 6,
) -> list[str]:
    """Return up to `max_items` deduplicated workspace folder paths with `active_dir` first."""
    merged: list[str] = []
    seen: set[str] = set()
    candidates: list[str] = []
    if isinstance(active_dir, str) and active_dir.strip():
        candidates.append(active_dir.strip())
    if isinstance(existing, list):
        for item in existing:
            if isinstance(item, str) and item.strip():
                candidates.append(item.strip())
    for path_str in candidates:
        key = path_str.lower() if os.name == "nt" else path_str
        if key in seen:
            continue
        seen.add(key)
        merged.append(path_str)
        if len(merged) >= max_items:
            break
    return merged


def default_settings_payload() -> dict[str, Any]:
    """Return canonical 8-tab default non-secret user preferences."""
    ws_str = str(settings.workspace_path)
    return {
        "schema_version": 1,
        "general": {
            "theme": "system",
            "density": "comfortable",
            "chat_width": "default",
            "font_scale": "md",
            "language": "auto",
            "user_display_name": "",
            "workspace_dir": ws_str,
            "recent_workspace_folders": [ws_str],
            "onboarding_completed": False,
            "skipped_demo": False,
            "onboarding_path": "",
            "simplify_chat_controls": True,
        },
        "models": {
            "default_model": settings.default_model or "auto",
            "quick_model": getattr(settings, "quick_model", "auto") or "auto",
            "model_routing_enabled": bool(settings.model_routing_enabled),
            "auto_check_cooldowns": True,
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
            "cross_chat_memory_enabled": True,
            "personal_intelligence_enabled": True,
            "memory_workspace_strict": False,
        },
        "data": {
            "chat_attachment_ttl_days": int(settings.chat_attachment_ttl_days),
            "memory_watcher_enabled": bool(settings.memory_watcher_enabled),
            "memory_vector_enabled": bool(settings.memory_vector_enabled),
            "memory_auto_approve_writes": bool(settings.memory_auto_approve_writes),
            "auto_backup_enabled": False,
        },
        "updates": {
            "auto_check": True,
            "auto_download": False,
            "last_checked_at": None,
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
        extra_map = load_extra_router_keys(vault_data)
        masked: dict[str, dict[str, Any]] = {}
        for field_name, vault_key in SECRET_FIELD_TO_VAULT_KEY.items():
            info = _mask_secret(vault_data.get(vault_key))
            platform = ROUTER_SYNCED_SECRET_FIELDS.get(field_name)
            if platform:
                primary_val = (vault_data.get(vault_key) or "").strip()
                extras = [k for k in extra_map.get(platform, []) if k != primary_val]
                total_keys = (1 if primary_val else 0) + len(extras)
                if total_keys > 1:
                    info["key_count"] = total_keys
            masked[field_name] = info
        return masked

    def get_settings(self) -> dict[str, Any]:
        data = self.load_raw()
        data["user_display_name"] = str((data.get("general") or {}).get("user_display_name") or "").strip()
        data["secrets"] = self.get_masked_secrets()
        data["router_sync"] = get_router_active_platforms()
        return data

    def set_user_display_name(self, name: str) -> str:
        """Synchronously persist `general.user_display_name` into settings.json."""
        cleaned = " ".join(re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).split()).strip()[:80]
        with self._lock:
            current = self.load_raw()
            current.setdefault("general", {})["user_display_name"] = cleaned
            encoded = json.dumps(current, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
            atomic_write_bytes(self.path, encoded, apply_dacl=False)
        return cleaned

    def _apply_live_runtime_settings(self, data: dict[str, Any]) -> None:
        """Apply runtime-safe settings immediately to the active `settings` singleton."""
        general_cfg = data.get("general") or {}
        if general_cfg.get("workspace_dir"):
            ws_str = str(general_cfg["workspace_dir"]).strip()
            if ws_str:
                settings.opensolen_workspace_dir = ws_str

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
            new_mode = validate_terminal_isolation_mode(
                str(conn_cfg["terminal_isolation_mode"])
            )
            if new_mode != settings.terminal_isolation_mode:
                settings.terminal_isolation_mode = new_mode
                try:
                    from app.services.terminal_tool import reset_terminal_isolation_cache

                    reset_terminal_isolation_cache()
                except Exception:
                    pass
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
        if "remote_access_enabled" in privacy_cfg:
            settings.opensolen_remote_access_enabled = bool(privacy_cfg["remote_access_enabled"])
        if "opensolen_tailscale_hostname" in privacy_cfg:
            settings.opensolen_tailscale_hostname = str(privacy_cfg.get("opensolen_tailscale_hostname") or "").strip()
        if "opensolen_lan_host" in privacy_cfg:
            settings.opensolen_lan_host = str(privacy_cfg.get("opensolen_lan_host") or "").strip()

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
        # Support top-level `user_display_name` alias as well as nested `general.user_display_name`
        if "user_display_name" in non_secret_patch:
            name_alias = non_secret_patch.pop("user_display_name")
            general_patch = dict(non_secret_patch.get("general") or {}) if isinstance(non_secret_patch.get("general"), dict) else {}
            general_patch["user_display_name"] = name_alias
            non_secret_patch["general"] = general_patch
        if isinstance(non_secret_patch.get("general"), dict) and "user_display_name" in non_secret_patch["general"]:
            raw_name = non_secret_patch["general"].get("user_display_name")
            cleaned_name = " ".join(re.sub(r"[\x00-\x1f\x7f]", "", str(raw_name or "")).split()).strip()[:80]
            non_secret_patch["general"]["user_display_name"] = cleaned_name

        # Support top-level `workspace_dir` alias as well as nested `general.workspace_dir`
        workspace_dir_requested = False
        if "workspace_dir" in non_secret_patch:
            ws_alias = non_secret_patch.pop("workspace_dir")
            general_patch = dict(non_secret_patch.get("general") or {}) if isinstance(non_secret_patch.get("general"), dict) else {}
            general_patch["workspace_dir"] = ws_alias
            non_secret_patch["general"] = general_patch
        if isinstance(non_secret_patch.get("general"), dict) and "workspace_dir" in non_secret_patch["general"]:
            raw_ws = non_secret_patch["general"].get("workspace_dir")
            if raw_ws is not None:
                workspace_dir_requested = True
                non_secret_patch["general"]["workspace_dir"] = validate_workspace_dir(raw_ws)
            else:
                non_secret_patch["general"].pop("workspace_dir", None)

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
        workspace_changed = False
        with self._lock:
            current = self.load_raw()
            old_workspace_dir = str((current.get("general") or {}).get("workspace_dir") or "").strip()
            existing_recent = (current.get("general") or {}).get("recent_workspace_folders")
            updated = _deep_merge(current, non_secret_patch)
            new_workspace_dir = str((updated.get("general") or {}).get("workspace_dir") or "").strip()
            if workspace_dir_requested and new_workspace_dir and new_workspace_dir != old_workspace_dir:
                workspace_changed = True
            if isinstance(updated.get("general"), dict):
                raw_recent = updated["general"].get("recent_workspace_folders")
                combined_recent = list(raw_recent) if isinstance(raw_recent, list) else []
                if isinstance(existing_recent, list):
                    combined_recent.extend(existing_recent)
                if old_workspace_dir:
                    combined_recent.append(old_workspace_dir)
                updated["general"]["recent_workspace_folders"] = _merge_recent_workspace_folders(
                    combined_recent,
                    new_workspace_dir or old_workspace_dir or str(settings.workspace_path),
                )
            if isinstance(updated.get("models"), dict):
                if "custom_base_url" in updated["models"]:
                    updated["models"]["custom_base_url"] = validate_custom_base_url(
                        updated["models"].get("custom_base_url")
                    )
                auto_check = bool(updated["models"].get("auto_check_cooldowns", True))
                updated["models"]["auto_check_cooldowns"] = auto_check
                os.environ["COOLDOWN_PROBE_DISABLED"] = "0" if auto_check else "1"
                os.environ["OPENSOLEN_COOLDOWN_PROBE_DISABLED"] = "0" if auto_check else "1"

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

            # Hard privacy invariants & update preferences
            updated["privacy"]["telemetry_enabled"] = False
            updated["about"]["telemetry_enabled"] = False
            updated["privacy"]["cross_chat_memory_enabled"] = bool(
                updated["privacy"].get("cross_chat_memory_enabled", True)
            )
            updated["privacy"]["personal_intelligence_enabled"] = bool(
                updated["privacy"].get("personal_intelligence_enabled", True)
            )
            updated["privacy"]["memory_workspace_strict"] = bool(
                updated["privacy"].get("memory_workspace_strict", False)
            )
            updates_cfg = updated.get("updates") if isinstance(updated.get("updates"), dict) else {}
            last_checked = updates_cfg.get("last_checked_at")
            updated["updates"] = {
                "auto_check": bool(updates_cfg.get("auto_check", True)),
                "auto_download": bool(updates_cfg.get("auto_download", False)),
                "last_checked_at": str(last_checked).strip()[:64] if isinstance(last_checked, str) and last_checked.strip() else None,
            }

            # Detect restart-required field changes
            for dotted, reason in RESTART_REQUIRED_PATHS.items():
                sec, key = dotted.split(".", 1)
                old_val = (current.get(sec) or {}).get(key)
                new_val = (updated.get(sec) or {}).get(key)
                if old_val != new_val and reason not in restart_reasons:
                    restart_reasons.append(reason)

            privacy_patch = non_secret_patch.get("privacy")
            if isinstance(privacy_patch, dict) and "remote_access_enabled" in privacy_patch:
                target_bind_host = (
                    "0.0.0.0" if bool(updated["privacy"].get("remote_access_enabled")) else "127.0.0.1"
                )
                updated["privacy"]["opensolen_host"] = target_bind_host
                write_runtime_bind_host(target_bind_host, data_dir=self.path.parent)

            encoded = json.dumps(updated, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")
            atomic_write_bytes(self.path, encoded, apply_dacl=False)
            self._apply_live_runtime_settings(updated)

        # Reconnect the filesystem MCP server cleanly when workspace_dir changes
        if workspace_changed:
            try:
                from app.services.mcp.manager import mcp_manager

                fs_cfg = mcp_manager.get_server_config("filesystem")
                if fs_cfg and fs_cfg.get("enabled", True):
                    await mcp_manager.reconnect_server("filesystem")
            except Exception as exc:
                logger.warning(
                    "Failed to reconnect filesystem MCP server after workspace change: %s",
                    exc,
                )

        result: dict[str, Any] = {
            "saved": True,
            "restart_required": bool(restart_reasons),
            "restart_reasons": restart_reasons,
            "settings": self.get_settings(),
        }
        if router_sync_result is not None:
            result["router_sync"] = router_sync_result
        return result

    def import_bulk_keys(
        self,
        raw_content: str,
        *,
        dry_run: bool = False,
        router_db_path: Path | None = None,
        router_encryption_key_hex: str | None = None,
    ) -> dict[str, Any]:
        """
        Parse and import multiple provider API keys from `.json`, `.env`, or plain
        multi-line text into DPAPI `secrets.vault` and sync ALL imported router keys
        (including multiple keys per provider for rotation/failover) into Model Router.

        NEVER logs or returns raw API keys — returns a strictly masked summary only.
        """
        parsed = parse_bulk_api_keys(raw_content)
        grouped: dict[str, list[str]] = parsed["grouped"]
        skipped: list[dict[str, Any]] = parsed["skipped"]

        if dry_run:
            preview_items: list[dict[str, Any]] = []
            for provider, keys in grouped.items():
                for key_val in keys:
                    preview_items.append(
                        {
                            "provider": provider,
                            "provider_label": BULK_PROVIDER_LABELS.get(provider, provider.title()),
                            "masked_key": mask_api_key_preview(key_val),
                            "status": "ready",
                        }
                    )
            return {
                "dry_run": True,
                "imported_count": 0,
                "detected_count": len(preview_items),
                "providers": sorted(grouped.keys()),
                "items": preview_items,
                "skipped": skipped,
            }

        vault_data = self.vault.load()
        extra_map = load_extra_router_keys(vault_data)
        vault_updates: dict[str, str] = {}
        touched_router_platforms: list[str] = []
        imported_items: list[dict[str, Any]] = []

        for provider, incoming_keys in grouped.items():
            if not incoming_keys:
                continue
            primary_vault_key = BULK_PROVIDER_TO_VAULT_KEY.get(provider)
            is_router_platform = provider in MANAGED_ROUTER_PLATFORMS
            if not primary_vault_key and not is_router_platform:
                continue

            if is_router_platform:
                existing_primary = (vault_data.get(primary_vault_key) or "").strip() if primary_vault_key else ""
                existing_extras = list(extra_map.get(provider, []))
                merged: list[str] = []
                for k in [existing_primary, *existing_extras, *incoming_keys]:
                    cleaned = (k or "").strip()
                    if cleaned and cleaned not in merged:
                        secret_redactor.register(cleaned)
                        merged.append(cleaned)
                if merged:
                    if primary_vault_key:
                        vault_updates[primary_vault_key] = merged[0]
                        if len(merged) > 1:
                            extra_map[provider] = merged[1:]
                        elif provider in extra_map:
                            del extra_map[provider]
                    else:
                        extra_map[provider] = merged
                    touched_router_platforms.append(provider)
            elif primary_vault_key:
                vault_updates[primary_vault_key] = incoming_keys[0]

            for key_val in incoming_keys:
                imported_items.append(
                    {
                        "provider": provider,
                        "provider_label": BULK_PROVIDER_LABELS.get(provider, provider.title()),
                        "masked_key": mask_api_key_preview(key_val),
                        "status": "imported",
                    }
                )

        if extra_map:
            vault_updates[EXTRA_ROUTER_KEYS_VAULT_KEY] = json.dumps(
                extra_map, sort_keys=True, ensure_ascii=False
            )
        elif EXTRA_ROUTER_KEYS_VAULT_KEY in vault_data:
            self.vault.delete(EXTRA_ROUTER_KEYS_VAULT_KEY)

        if vault_updates:
            self.vault.update_many(vault_updates)

        router_sync_result: dict[str, Any] | None = None
        if touched_router_platforms:
            router_sync_result = sync_vault_keys_to_router(
                vault=self.vault,
                db_path=router_db_path,
                encryption_key_hex=router_encryption_key_hex,
                platforms=touched_router_platforms,
            )

        logger.info(
            "Bulk imported %d API key(s) across providers=%s (skipped=%d).",
            len(imported_items),
            sorted(grouped.keys()),
            len(skipped),
        )

        return {
            "dry_run": False,
            "imported_count": len(imported_items),
            "detected_count": len(imported_items),
            "providers": sorted(grouped.keys()),
            "items": imported_items,
            "skipped": skipped,
            "router_sync": router_sync_result,
            "settings": self.get_settings(),
        }


MAX_BULK_IMPORT_BYTES = 64 * 1024  # 64 KB hard cap

BULK_PROVIDER_TO_VAULT_KEY: dict[str, str] = {
    "groq": "GROQ_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "google": "GOOGLE_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "cohere": "COHERE_API_KEY",
    "cerebras": "CEREBRAS_API_KEY",
    "huggingface": "HUGGINGFACE_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "you": "YOU_API_KEY",
    "tavily": "TAVILY_API_KEY",
    "brave": "BRAVE_API_KEY",
}

BULK_PROVIDER_LABELS: dict[str, str] = {
    "groq": "GroqCloud",
    "nvidia": "NVIDIA NIM",
    "google": "Google AI Studio",
    "openrouter": "OpenRouter",
    "mistral": "Mistral",
    "cohere": "Cohere",
    "cerebras": "Cerebras",
    "huggingface": "HuggingFace",
    "cloudflare": "Cloudflare Workers AI",
    "kilo": "Kilo",
    "ovh": "OVHcloud AI",
    "zhipu": "Zhipu AI (GLM)",
    "github": "GitHub Models",
    "ollama": "Ollama Cloud",
    "sambanova": "SambaNova",
    "together": "Together AI",
    "fireworks": "Fireworks AI",
    "xai": "xAI",
    "perplexity": "Perplexity",
    "hyperbolic": "Hyperbolic",
    "novita": "Novita AI",
    "chutes": "Chutes",
    "baseten": "Baseten",
    "llm7": "LLM7",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "deepseek": "DeepSeek",
    "you": "You.com",
    "tavily": "Tavily",
    "brave": "Brave Search",
}

_PROVIDER_ALIAS_MAP: dict[str, str] = {
    **{p: p for p in MANAGED_ROUTER_PLATFORMS},
    "groq": "groq",
    "groqcloud": "groq",
    "nvidia": "nvidia",
    "nvidia_nim": "nvidia",
    "nim": "nvidia",
    "google": "google",
    "google_ai": "google",
    "google_ai_studio": "google",
    "gemini": "google",
    "openrouter": "openrouter",
    "mistral": "mistral",
    "cohere": "cohere",
    "cerebras": "cerebras",
    "huggingface": "huggingface",
    "hf": "huggingface",
    "cloudflare": "cloudflare",
    "cf": "cloudflare",
    "cloudflare_ai": "cloudflare",
    "kilo": "kilo",
    "kilocode": "kilo",
    "ovh": "ovh",
    "ovhcloud": "ovh",
    "zhipu": "zhipu",
    "zhipuai": "zhipu",
    "glm": "zhipu",
    "github": "github",
    "github_models": "github",
    "ollama": "ollama",
    "sambanova": "sambanova",
    "together": "together",
    "togetherai": "together",
    "fireworks": "fireworks",
    "xai": "xai",
    "grok": "xai",
    "perplexity": "perplexity",
    "pplx": "perplexity",
    "hyperbolic": "hyperbolic",
    "novita": "novita",
    "chutes": "chutes",
    "baseten": "baseten",
    "llm7": "llm7",
    "openai": "openai",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "deepseek": "deepseek",
    "you": "you",
    "youcom": "you",
    "tavily": "tavily",
    "brave": "brave",
}

_SUPPORTED_BULK_PROVIDERS: frozenset[str] = frozenset(BULK_PROVIDER_TO_VAULT_KEY) | frozenset(MANAGED_ROUTER_PLATFORMS)

_IGNORED_JSON_METADATA_KEYS: frozenset[str] = frozenset(
    {
        "version",
        "source",
        "exportedat",
        "exported_at",
        "format",
        "schema_version",
        "schemaversion",
        "created_at",
        "createdat",
        "timestamp",
        "app",
        "label",
        "name",
        "enabled",
        "status",
        "notes",
        "proxyurl",
        "proxy_url",
        "modelscope",
        "model_scope",
        "grouplabel",
        "group_label",
        "monthlyrequestcap",
        "monthly_request_cap",
        "monthlytokencap",
        "monthly_token_cap",
        "id",
        "keyname",
        "baseurl",
        "base_url",
        "models",
    }
)

_PLACEHOLDER_KEY_TOKENS: frozenset[str] = frozenset(
    {
        "your-api-key",
        "your_api_key",
        "your-api-key-here",
        "your_api_key_here",
        "changeme",
        "replace_me",
        "replace-me",
        "none",
        "null",
        "todo",
        "xxx",
        "xxxx",
        "test",
    }
)


def mask_api_key_preview(raw_key: str) -> str:
    """Return a safe masked preview (never exposing raw secret)."""
    val = (raw_key or "").strip()
    if len(val) < 10:
        return "••••••••"
    prefix_match = re.match(r"^(gsk_|nvapi-|AIza|sk-or-|sk-ant-|sk-|hf_|csk_|tvly-)", val)
    if prefix_match:
        return f"{prefix_match.group(1)}••••{val[-4:]}"
    return f"••••{val[-4:]}"


def detect_provider_from_key(raw_key: str) -> Optional[str]:
    """Infer canonical provider slug from well-known API key prefixes."""
    val = (raw_key or "").strip()
    if not val:
        return None
    if val.startswith("gsk_"):
        return "groq"
    if val.startswith("nvapi-"):
        return "nvidia"
    if val.startswith("AIza"):
        return "google"
    if val.startswith("sk-or-"):
        return "openrouter"
    if val.startswith("hf_"):
        return "huggingface"
    if val.startswith("csk-"):
        return "cerebras"
    if val.startswith("sk-ant-"):
        return "anthropic"
    if val.startswith("tvly-"):
        return "tavily"
    if val.startswith("BSA") and len(val) >= 20:
        return "brave"
    if val.startswith("sk-") and len(val) >= 20:
        return "openai"
    return None


def _normalize_provider_name(raw_name: str) -> Optional[str]:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", str(raw_name or "").strip().lower()).strip("_")
    if not cleaned:
        return None
    # Strip trailing numeric suffixes (e.g. groq_api_key_2, nvidia_2) and _api_key / _token / _key
    cleaned = re.sub(r"(?:_keys?|_tokens?)?(?:_\d+)+$", "", cleaned)
    cleaned = re.sub(r"(?:_api_keys?|_api_tokens?|_keys?|_tokens?)$", "", cleaned)
    cleaned = re.sub(r"(?:_\d+)+$", "", cleaned)
    return _PROVIDER_ALIAS_MAP.get(cleaned)


def _is_plausible_api_key(val: str) -> bool:
    cleaned = (val or "").strip()
    if len(cleaned) < 8 or any(ch.isspace() for ch in cleaned):
        return False
    low = cleaned.lower()
    if low in _PLACEHOLDER_KEY_TOKENS or low.startswith(("your_", "your-", "<your", "example")):
        return False
    return True


def _strip_env_value(raw_val: str) -> str:
    val = (raw_val or "").strip()
    if not val:
        return ""
    if (val.startswith('"') and '"' in val[1:]) or (val.startswith("'") and "'" in val[1:]):
        quote = val[0]
        end_idx = val.find(quote, 1)
        return val[1:end_idx].strip()
    if " #" in val:
        val = val.split(" #", 1)[0].strip()
    return val.strip()


def parse_bulk_api_keys(raw_content: str) -> dict[str, Any]:
    """
    Parse bulk API keys from `.json`, `.env`, or plain multi-line text.
    Registers every detected key with `secret_redactor` immediately.
    """
    if not isinstance(raw_content, str):
        raise ValueError("Import content must be a text string.")
    encoded_size = len(raw_content.encode("utf-8", errors="ignore"))
    if encoded_size > MAX_BULK_IMPORT_BYTES:
        raise ValueError("Import payload exceeds 64 KB limit.")
    stripped = raw_content.strip()
    if not stripped:
        return {"grouped": {}, "skipped": []}

    grouped: dict[str, list[str]] = {}
    skipped: list[dict[str, Any]] = []

    def _add_key(provider_hint: Optional[str], raw_val: str, source_ref: str) -> None:
        val = (raw_val or "").strip()
        if not val:
            return
        if not _is_plausible_api_key(val):
            skipped.append({"source": source_ref, "reason": "Placeholder or too short"})
            return
        secret_redactor.register(val)
        provider = provider_hint or detect_provider_from_key(val)
        if not provider or provider not in _SUPPORTED_BULK_PROVIDERS:
            skipped.append({"source": source_ref, "reason": "Unrecognized provider"})
            return
        bucket = grouped.setdefault(provider, [])
        if val not in bucket:
            bucket.append(val)

    # 1. Try JSON format first
    if stripped.startswith(("{", "[")):
        try:
            parsed_json = json.loads(stripped)
        except json.JSONDecodeError:
            parsed_json = None

        if parsed_json is not None:
            def _walk_json(node: Any, provider_hint: Optional[str] = None, path_label: str = "json") -> None:
                if isinstance(node, str):
                    for part in [p.strip() for p in node.split(",") if p.strip()]:
                        _add_key(provider_hint, part, path_label)
                elif isinstance(node, list):
                    for idx, item in enumerate(node, start=1):
                        _walk_json(item, provider_hint, f"{path_label}[{idx}]")
                elif isinstance(node, dict):
                    raw_prov = node.get("provider") or node.get("platform") or node.get("service")
                    raw_key = (
                        node.get("key")
                        or node.get("keyValue")
                        or node.get("api_key")
                        or node.get("apiKey")
                        or node.get("token")
                        or node.get("value")
                    )
                    if raw_prov is not None and raw_key is not None:
                        p = _normalize_provider_name(str(raw_prov))
                        _walk_json(raw_key, p, f"{path_label}.{raw_prov}")
                        return
                    for k, v in node.items():
                        k_low = str(k).strip().lower()
                        if k_low in ("keys", "api_keys", "apikeys", "providers", "secrets", "tokens"):
                            _walk_json(v, provider_hint, f"{path_label}.{k}")
                        elif k_low in _IGNORED_JSON_METADATA_KEYS:
                            continue
                        else:
                            p = _normalize_provider_name(str(k))
                            if p is not None:
                                _walk_json(v, p, str(k))
                            elif isinstance(v, (dict, list)):
                                _walk_json(v, provider_hint, f"{path_label}.{k}")
                            elif isinstance(v, str):
                                detected = detect_provider_from_key(v)
                                if detected:
                                    _add_key(detected, v, str(k))
                                else:
                                    skipped.append({"source": str(k), "reason": "Unrecognized provider key"})

            _walk_json(parsed_json)
            return {"grouped": grouped, "skipped": skipped}

    # 2. Parse `.env` lines and plain multi-line keys
    for line_no, raw_line in enumerate(stripped.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("//"):
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()

        if "=" in line:
            lhs, rhs = line.split("=", 1)
            var_name = lhs.strip()
            val_str = _strip_env_value(rhs)
            if not val_str:
                continue
            prov_hint = _normalize_provider_name(var_name)
            parts = [p.strip() for p in val_str.split(",") if p.strip()]
            for part in parts:
                _add_key(prov_hint, part, var_name or f"line {line_no}")
        else:
            # Plain single-key-per-line (strip trailing commas/quotes)
            token = line.strip(" ,;\"'")
            if not token:
                continue
            _add_key(None, token, f"line {line_no}")

    return {"grouped": grouped, "skipped": skipped}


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
    return redact_user_paths_obj(secret_redactor.redact_obj(bundle))


def _parse_semver_tuple(raw: str) -> tuple[int, int, int]:
    cleaned = str(raw or "").strip().lstrip("vV").split("-", 1)[0]
    parts = cleaned.split(".")
    nums: list[int] = []
    for p in parts[:3]:
        try:
            nums.append(int(p))
        except ValueError:
            nums.append(0)
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


async def check_for_release_update(
    *, current_version: str | None = None, endpoint_url: str | None = None
) -> dict[str, Any]:
    """Check GitHub Releases `latest.json` with zero user IDs or telemetry."""
    cur = (current_version or APP_VERSION).strip().lstrip("vV") or APP_VERSION
    url = (endpoint_url or APP_RELEASES_JSON_URL).strip()
    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
            resp = await client.get(
                url,
                headers={"Accept": "application/json", "User-Agent": f"OpenSolen/{cur}"},
            )
        if resp.status_code == 404:
            return {
                "status": "up_to_date",
                "current_version": cur,
                "latest_version": cur,
                "release_notes": APP_CACHED_RELEASE_NOTES,
                "download_url": f"{APP_REPO_URL}/releases",
                "checked_at": checked_at,
                "message": "You're up to date.",
            }
        if resp.status_code >= 400:
            return {
                "status": "offline",
                "current_version": cur,
                "latest_version": None,
                "release_notes": None,
                "download_url": f"{APP_REPO_URL}/releases",
                "checked_at": checked_at,
                "message": "Unable to reach GitHub Releases.",
            }
        data = resp.json()
        latest_raw = str(data.get("version") or "").strip().lstrip("vV")
        notes = str(data.get("notes") or "").strip() or APP_CACHED_RELEASE_NOTES
        platforms = data.get("platforms") if isinstance(data.get("platforms"), dict) else {}
        win_plat = platforms.get("windows-x86_64") or platforms.get("windows-x86_64-nsis") or {}
        dl_url = str(win_plat.get("url") or f"{APP_REPO_URL}/releases/latest")
        if latest_raw and _parse_semver_tuple(latest_raw) > _parse_semver_tuple(cur):
            return {
                "status": "available",
                "current_version": cur,
                "latest_version": latest_raw,
                "release_notes": notes,
                "download_url": dl_url,
                "checked_at": checked_at,
                "message": f"Update v{latest_raw} available.",
            }
        return {
            "status": "up_to_date",
            "current_version": cur,
            "latest_version": latest_raw or cur,
            "release_notes": notes,
            "download_url": f"{APP_REPO_URL}/releases",
            "checked_at": checked_at,
            "message": "You're up to date.",
        }
    except Exception:
        return {
            "status": "offline",
            "current_version": cur,
            "latest_version": None,
            "release_notes": None,
            "download_url": f"{APP_REPO_URL}/releases",
            "checked_at": checked_at,
            "message": "Unable to reach GitHub Releases.",
        }


def build_about_payload() -> dict[str, Any]:
    """Return About tab metadata: version, license, creator, support links, zero telemetry, and pack model cards."""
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
        "creator": APP_CREATOR,
        "repo_url": APP_REPO_URL,
        "discussions_url": f"{APP_REPO_URL}/discussions",
        "issues_url": f"{APP_REPO_URL}/issues/new",
        "releases_url": f"{APP_REPO_URL}/releases",
        "release_notes": APP_CACHED_RELEASE_NOTES,
        "telemetry_enabled": False,
        "catalog_sync_disabled": bool((current.get("privacy") or {}).get("catalog_sync_disabled", True)),
        "installed_pack_model_cards": installed_cards,
        "licenses_summary": {
            "core": "Apache-2.0 (100% permissive Python & Node core; zero in-process copyleft dependencies)",
            "optional_packs": all_pack_licenses,
        },
    }
