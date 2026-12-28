"""
Authenticated admin client for OpenSolen's embedded local Model Router (`/api/*`).

Authenticates via DPAPI-provisioned `router_admin_email` + `router_admin_password`
passed over ephemeral IPC (`ipc_state`) to `POST /api/auth/login`, caches the
session bearer token in memory (redacted from logs), and transparently refreshes
once on HTTP 401.

Never exposes upstream port numbers or raw FreeLLMAPI jargon in user-facing errors.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import math
import os
import time
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.core.ipc import ipc_state
from app.core.redaction import secret_redactor
from app.services.llm.platform_directory import (
    SEARCH_PLATFORM_IDS,
    VALID_PLATFORM_IDS,
    build_static_platform_directory,
    format_provider_label,
)

logger = logging.getLogger("opensolen.router_admin")

_EARLY_RECOVERY_MIN_INTERVAL_SECONDS = 20.0


class RouterAdminError(Exception):
    """Raised when an internal router admin call fails."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def format_cooldown_countdown(resume_at: Any, now_ms: Optional[float] = None) -> tuple[Optional[str], Optional[str]]:
    """
    Convert a cooldown timestamp (ISO string or epoch ms/seconds) into
    `(resume_at_iso, human_label)` such as `("2026-12-28T11:30:00Z", "Resets in 8m")`.
    """
    if resume_at is None or resume_at == "":
        return None, None

    now_sec = (now_ms / 1000.0) if now_ms is not None else time.time()
    target_sec: Optional[float] = None
    iso_str: Optional[str] = None

    if isinstance(resume_at, (int, float)):
        val = float(resume_at)
        target_sec = val / 1000.0 if val > 1e11 else val
        try:
            iso_str = datetime.fromtimestamp(target_sec, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        except Exception:
            iso_str = None
    elif isinstance(resume_at, str):
        raw = resume_at.strip()
        if raw.isdigit():
            val = float(raw)
            target_sec = val / 1000.0 if val > 1e11 else val
            try:
                iso_str = datetime.fromtimestamp(target_sec, tz=timezone.utc).isoformat().replace("+00:00", "Z")
            except Exception:
                iso_str = None
        else:
            try:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                target_sec = dt.timestamp()
                iso_str = dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
            except Exception:
                return None, None

    if target_sec is None:
        return iso_str, None

    remaining_sec = target_sec - now_sec
    if remaining_sec <= 0:
        return iso_str, "Recovering now"
    if remaining_sec < 60:
        return iso_str, "Resets in <1m"
    if remaining_sec < 3600:
        mins = max(1, int(math.ceil(remaining_sec / 60.0)))
        return iso_str, f"Resets in {mins}m"
    hours = int(remaining_sec // 3600)
    mins = int(math.ceil((remaining_sec % 3600) / 60.0))
    if mins == 60:
        hours += 1
        mins = 0
    if mins > 0:
        return iso_str, f"Resets in {hours}h {mins}m"
    return iso_str, f"Resets in {hours}h"


def _extract_earliest_cooldown(cooldowns: Any) -> tuple[Optional[str], Optional[str]]:
    """Extract the soonest active cooldown timestamp from a key's cooldown list/object."""
    if not cooldowns:
        return None, None
    candidates: list[Any] = []
    if isinstance(cooldowns, list):
        for item in cooldowns:
            if isinstance(item, dict):
                ts = (
                    item.get("expiresAt")
                    or item.get("expires_at")
                    or item.get("resumeAt")
                    or item.get("resume_at")
                    or item.get("until")
                    or item.get("resetAt")
                )
                if ts is not None:
                    candidates.append(ts)
            elif isinstance(item, (int, float, str)):
                candidates.append(item)
    elif isinstance(cooldowns, dict):
        for val in cooldowns.values():
            if isinstance(val, dict):
                ts = val.get("expiresAt") or val.get("expires_at") or val.get("until")
                if ts is not None:
                    candidates.append(ts)
            elif isinstance(val, (int, float, str)):
                candidates.append(val)
    elif isinstance(cooldowns, (int, float, str)):
        candidates.append(cooldowns)

    if not candidates:
        return None, None

    parsed: list[tuple[float, str, str]] = []
    now_sec = time.time()
    for raw in candidates:
        iso_str, label = format_cooldown_countdown(raw)
        if not iso_str:
            continue
        try:
            dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
            ts = dt.timestamp()
            if ts > now_sec - 5:
                parsed.append((ts, iso_str, label or "Cooldown active"))
        except Exception:
            continue
    if not parsed:
        return None, None
    parsed.sort(key=lambda item: item[0])
    return parsed[0][1], parsed[0][2]


class RouterAdminClient:
    """Async client for FreeLLMAPI `/api/*` admin endpoints with cached session auth."""

    def __init__(self) -> None:
        self._session_token: Optional[str] = None
        self._login_lock: Optional[asyncio.Lock] = None
        self._login_lock_loop: Optional[asyncio.AbstractEventLoop] = None
        self._last_early_recovery_at: float = 0.0
        self._disabled_dead_models: set[str] = set()

    def _get_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._login_lock is None or self._login_lock_loop is not loop:
            self._login_lock = asyncio.Lock()
            self._login_lock_loop = loop
        return self._login_lock

    def reset_session(self) -> None:
        """Clear cached admin session token (used in tests or on logout)."""
        self._session_token = None
        self._last_early_recovery_at = 0.0
        self._disabled_dead_models.clear()

    def get_router_root_url(self) -> str:
        """Resolve the router base root URL (without trailing `/v1`)."""
        ipc_url = ipc_state.get_router_base_url()
        raw = (ipc_url or settings.normalized_freellmapi_base_url or "").strip().rstrip("/")
        if raw.endswith("/v1"):
            raw = raw[:-3].rstrip("/")
        return raw

    def _get_admin_credentials(self) -> tuple[Optional[str], Optional[str]]:
        email, password = ipc_state.get_router_admin_credentials()
        if email and password:
            return email, password
        env_email = (os.environ.get("FREEAPI_ADMIN_EMAIL") or "").strip() or None
        env_password = (os.environ.get("FREEAPI_ADMIN_PASSWORD") or "").strip() or None
        return env_email, env_password

    async def _get_http_client(self) -> httpx.AsyncClient:
        from app.services.llm.freellmapi_client import freellmapi_client

        return await freellmapi_client._get_client()

    async def _login(self, *, force: bool = False) -> Optional[str]:
        """Authenticate against POST /api/auth/login and cache the session token."""
        if self._session_token and not force:
            return self._session_token

        lock = self._get_lock()
        async with lock:
            if self._session_token and not force:
                return self._session_token
            email, password = self._get_admin_credentials()
            if not email or not password:
                return None

            root = self.get_router_root_url()
            url = f"{root}/api/auth/login"
            client = await self._get_http_client()
            try:
                resp = await client.post(
                    url,
                    json={"email": email, "password": password},
                    headers={"Content-Type": "application/json"},
                    timeout=10.0,
                )
            except httpx.HTTPError as exc:
                raise RouterAdminError(503, f"Model Router is currently unreachable: {exc}") from exc

            if resp.status_code >= 400:
                raise RouterAdminError(
                    resp.status_code,
                    "Unable to authenticate with the local Model Router.",
                )

            data = resp.json() if resp.content else {}
            token = str(data.get("token") or "").strip() if isinstance(data, dict) else ""
            if not token:
                raise RouterAdminError(502, "Model Router did not return a session token.")
            secret_redactor.register(token)
            self._session_token = token
            return token

    async def _admin_request(
        self,
        method: str,
        path: str,
        *,
        json_body: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
        timeout: float = 15.0,
    ) -> Any:
        """Issue an authenticated request to a router `/api/*` endpoint with 401 auto-refresh."""
        root = self.get_router_root_url()
        url = f"{root}{path if path.startswith('/') else '/' + path}"
        client = await self._get_http_client()

        token = await self._login(force=False)
        for attempt in range(2):
            headers: dict[str, str] = {}
            if json_body is not None:
                headers["Content-Type"] = "application/json"
            if token:
                headers["Authorization"] = f"Bearer {token}"

            try:
                resp = await client.request(
                    method,
                    url,
                    headers=headers,
                    json=json_body,
                    params=params,
                    timeout=timeout,
                )
            except httpx.TimeoutException as exc:
                raise RouterAdminError(504, "Model Router request timed out.") from exc
            except httpx.HTTPError as exc:
                raise RouterAdminError(503, f"Model Router is currently unreachable: {exc}") from exc

            if resp.status_code == 401 and attempt == 0:
                self._session_token = None
                token = await self._login(force=True)
                if token:
                    continue

            if resp.status_code >= 400:
                detail = "Model Router request failed."
                try:
                    err_json = resp.json()
                    if isinstance(err_json, dict):
                        err_obj = err_json.get("error")
                        if isinstance(err_obj, dict) and err_obj.get("message"):
                            detail = str(err_obj["message"])
                        elif isinstance(err_obj, str) and err_obj.strip():
                            detail = err_obj.strip()
                        elif err_json.get("message"):
                            detail = str(err_json["message"])
                except Exception:
                    pass
                raise RouterAdminError(resp.status_code, detail)

            if not resp.content:
                return {}
            try:
                return resp.json()
            except Exception:
                return {"raw": resp.text}

        raise RouterAdminError(401, "Model Router session expired.")

    async def _v1_get(
        self,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        timeout: float = 10.0,
    ) -> Any:
        """Issue a unified-key GET request to `/v1/*`."""
        from app.services.llm.freellmapi_client import freellmapi_client

        root = self.get_router_root_url()
        url = f"{root}{path if path.startswith('/') else '/' + path}"
        client = await self._get_http_client()
        try:
            resp = await client.get(
                url,
                headers=freellmapi_client._headers(include_content_type=False),
                params=params,
                timeout=timeout,
            )
            if resp.status_code == 401 and freellmapi_client._read_local_router_unified_key(force_refresh=True):
                resp = await client.get(
                    url,
                    headers=freellmapi_client._headers(include_content_type=False),
                    params=params,
                    timeout=timeout,
                )
        except httpx.HTTPError as exc:
            raise RouterAdminError(503, f"Model Router is currently unreachable: {exc}") from exc
        if resp.status_code >= 400:
            raise RouterAdminError(resp.status_code, f"Model Router returned HTTP {resp.status_code}.")
        return resp.json() if resp.content else {}

    # ------------------------------------------------------------------
    # Raw Admin & Runtime Endpoints
    # ------------------------------------------------------------------

    async def alist_keys(self) -> list[dict[str, Any]]:
        data = await self._admin_request("GET", "/api/keys")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict) and isinstance(data.get("keys"), list):
            return [item for item in data["keys"] if isinstance(item, dict)]
        return []

    async def aget_health(self) -> dict[str, Any]:
        data = await self._admin_request("GET", "/api/health")
        return data if isinstance(data, dict) else {}

    async def aget_penalty_inspector(self) -> dict[str, Any]:
        data = await self._admin_request("GET", "/api/fallback/penalty-inspector")
        return data if isinstance(data, dict) else {}

    async def alist_admin_models(self) -> list[dict[str, Any]]:
        data = await self._admin_request("GET", "/api/models")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            for key in ("models", "data"):
                if isinstance(data.get(key), list):
                    return [item for item in data[key] if isinstance(item, dict)]
        return []

    async def alist_v1_qualified_models(self) -> list[dict[str, Any]]:
        data = await self._v1_get("/v1/models", params={"provider_qualified": "true"})
        if isinstance(data, dict) and isinstance(data.get("data"), list):
            return [item for item in data["data"] if isinstance(item, dict)]
        return []

    async def aget_keyless_available(self) -> list[dict[str, Any]]:
        data = await self._admin_request("GET", "/api/keys/keyless-available")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            for key in ("providers", "available", "platforms"):
                if isinstance(data.get(key), list):
                    return [item for item in data[key] if isinstance(item, dict)]
        return []

    async def aget_search_engines(self) -> list[dict[str, Any]]:
        data = await self._v1_get("/v1/search/engines")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            for key in ("engines", "data"):
                if isinstance(data.get(key), list):
                    return [item for item in data[key] if isinstance(item, dict)]
        return []

    async def aget_decision_models(self) -> list[dict[str, Any]]:
        data = await self._v1_get("/v1/decisions/models")
        if isinstance(data, list):
            return [item for item in data if isinstance(item, dict)]
        if isinstance(data, dict):
            for key in ("models", "data"):
                if isinstance(data.get(key), list):
                    return [item for item in data[key] if isinstance(item, dict)]
        return []

    async def aadd_key(
        self,
        *,
        platform: str,
        key: Optional[str] = None,
        label: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> dict[str, Any]:
        slug = platform.strip().lower()
        if slug not in VALID_PLATFORM_IDS:
            raise RouterAdminError(400, f"Unsupported provider platform '{platform}'.")
        payload: dict[str, Any] = {"platform": slug}
        if key is not None and key.strip():
            payload["key"] = key.strip()
        if label is not None and label.strip():
            payload["label"] = label.strip()
        if base_url is not None and base_url.strip():
            payload["baseUrl"] = base_url.strip()
        data = await self._admin_request("POST", "/api/keys", json_body=payload)
        return data if isinstance(data, dict) else {"success": True}

    async def aupdate_key(self, key_id: int, *, enabled: Optional[bool] = None, label: Optional[str] = None) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if enabled is not None:
            payload["enabled"] = bool(enabled)
        if label is not None:
            payload["label"] = label.strip()
        if not payload:
            raise RouterAdminError(400, "No key fields provided to update.")
        data = await self._admin_request("PATCH", f"/api/keys/{int(key_id)}", json_body=payload)
        return data if isinstance(data, dict) else {"success": True}

    async def aupdate_platform_keys(self, platform: str, *, enabled: bool) -> dict[str, Any]:
        slug = platform.strip().lower()
        data = await self._admin_request(
            "PATCH",
            f"/api/keys/platform/{slug}",
            json_body={"enabled": bool(enabled)},
        )
        return data if isinstance(data, dict) else {"success": True, "platform": slug, "enabled": bool(enabled)}

    async def adelete_key(self, key_id: int) -> dict[str, Any]:
        data = await self._admin_request("DELETE", f"/api/keys/{int(key_id)}")
        return data if isinstance(data, dict) else {"success": True, "id": int(key_id)}

    async def acheck_all_health(self) -> dict[str, Any]:
        data = await self._admin_request("POST", "/api/health/check-all", timeout=30.0)
        return data if isinstance(data, dict) else {"success": True}

    async def acheck_key_health(self, key_id: int) -> dict[str, Any]:
        data = await self._admin_request("POST", f"/api/health/check/{int(key_id)}", timeout=20.0)
        return data if isinstance(data, dict) else {"keyId": int(key_id), "status": "unknown"}

    async def areset_cooldowns(self) -> dict[str, Any]:
        data = await self._admin_request("DELETE", "/api/fallback/penalty-inspector")
        from app.services.llm.freellmapi_client import freellmapi_client

        freellmapi_client.reset_rate_pressure()
        return data if isinstance(data, dict) else {"success": True}

    async def aupdate_model(self, model_db_id: int, *, enabled: bool) -> dict[str, Any]:
        data = await self._admin_request(
            "PATCH",
            f"/api/models/{int(model_db_id)}",
            json_body={"enabled": bool(enabled)},
        )
        from app.services.llm.freellmapi_client import freellmapi_client

        freellmapi_client.reset_model_catalog_cache()
        return data if isinstance(data, dict) else {"success": True, "id": int(model_db_id), "enabled": bool(enabled)}

    async def adisable_dead_models(
        self,
        model_identifiers: list[str],
        *,
        reason: str = "model_not_found",
    ) -> list[int]:
        """
        Asynchronously disable retired/missing (404/410) router models via
        `PATCH /api/models/:id {"enabled": false}` so virtual routes (`auto`, `opus`)
        stop retrying dead models on subsequent turns.
        """
        targets: set[str] = set()
        for raw in model_identifiers or []:
            cleaned = str(raw or "").strip().lower()
            if not cleaned or cleaned in self._disabled_dead_models:
                continue
            targets.add(cleaned)
        if not targets:
            return []

        try:
            admin_models = await self.alist_admin_models()
        except Exception as exc:
            logger.debug("Could not list admin models to disable dead slugs (%s): %s", reason, exc)
            return []

        disabled_ids: list[int] = []
        for row in admin_models:
            if row.get("enabled", True) is False:
                continue
            row_id = row.get("id")
            if not isinstance(row_id, int):
                continue
            plat = str(row.get("platform") or "").strip().lower()
            mid = str(row.get("modelId") or row.get("model_id") or "").strip().lower()
            if not mid:
                continue
            candidates = {mid}
            if plat:
                candidates.add(f"{plat}/{mid}")
                candidates.add(f"{plat}:{mid}")
                if plat == "google":
                    candidates.add(f"gemini/{mid}")
                    candidates.add(f"gemini:{mid}")
            if not (candidates & targets):
                continue
            try:
                await self.aupdate_model(row_id, enabled=False)
                disabled_ids.append(row_id)
                self._disabled_dead_models.update(candidates & targets)
                logger.info("Auto-disabled dead router model id=%s (%s/%s, reason=%s).", row_id, plat, mid, reason)
            except Exception as exc:
                logger.debug("Failed to auto-disable dead model id=%s: %s", row_id, exc)

        self._disabled_dead_models.update(targets)
        return disabled_ids

    # ------------------------------------------------------------------
    # Active-Use Early Cooldown Recovery (Rate-Limited)
    # ------------------------------------------------------------------

    def _is_auto_check_cooldowns_enabled(self) -> bool:
        try:
            from app.services.settings_store import settings_store

            current = settings_store.get_settings()
            models_cfg = current.get("models") if isinstance(current, dict) else None
            if isinstance(models_cfg, dict) and "auto_check_cooldowns" in models_cfg:
                return bool(models_cfg["auto_check_cooldowns"])
        except Exception:
            pass
        return os.environ.get("COOLDOWN_PROBE_DISABLED", "0").strip() != "1"

    async def maybe_trigger_early_recovery(self, *, reason: str = "exhaustion") -> bool:
        """
        Trigger a lightweight, rate-limited availability check when active use hits
        exhaustion (429/cooldown) or ready models drop to 0 while cooled-down keys exist.
        Returns True if a probe was dispatched, False if skipped/rate-limited/disabled.
        """
        if not self._is_auto_check_cooldowns_enabled():
            return False
        now = time.monotonic()
        if (now - self._last_early_recovery_at) < _EARLY_RECOVERY_MIN_INTERVAL_SECONDS:
            return False
        self._last_early_recovery_at = now
        try:
            await self.acheck_all_health()
            logger.info("Triggered active-use early cooldown recovery probe (reason=%s).", reason)
            return True
        except Exception as exc:
            logger.debug("Active-use early cooldown recovery probe skipped (%s): %s", reason, exc)
            return False

    # ------------------------------------------------------------------
    # High-Level Aggregations for OpenSolen UI
    # ------------------------------------------------------------------

    async def aget_configured_keys_with_health(self) -> dict[str, Any]:
        """
        Join `GET /api/keys` with `GET /api/health` by `key.id` so OpenSolen returns
        EVERY configured key (never capped or truncated) with explicit 4-state capacity:
        `ready` | `paused` | `cooldown` | `invalid`.
        """
        keys_res, health_res = await asyncio.gather(
            self.alist_keys(),
            self.aget_health(),
            return_exceptions=True,
        )
        if isinstance(keys_res, Exception):
            raise keys_res
        health_data: dict[str, Any] = health_res if isinstance(health_res, dict) else {}
        health_by_id: dict[int, dict[str, Any]] = {}
        for hk in health_data.get("keys") or []:
            if isinstance(hk, dict) and hk.get("id") is not None:
                try:
                    health_by_id[int(hk["id"])] = hk
                except (TypeError, ValueError):
                    continue

        enriched: list[dict[str, Any]] = []
        counts = {"ready": 0, "paused": 0, "cooldown": 0, "invalid": 0}

        for row in keys_res:
            raw_id = row.get("id")
            if raw_id is None:
                continue
            try:
                key_id = int(raw_id)
            except (TypeError, ValueError):
                continue

            h_row = health_by_id.get(key_id, {})
            platform = str(row.get("platform") or h_row.get("platform") or "custom").strip().lower()
            enabled_val = row.get("enabled")
            if enabled_val is None:
                enabled_val = h_row.get("enabled", True)
            enabled = bool(enabled_val)

            raw_status = str(h_row.get("status") or row.get("status") or "unknown").strip().lower()
            last_error = h_row.get("lastHealthError") or row.get("lastHealthError") or row.get("last_health_error")
            model_count = row.get("modelCount")
            if model_count is None:
                model_count = row.get("model_count")
            if model_count is None and isinstance(row.get("customModels"), list):
                model_count = len(row["customModels"])
            model_count_int = int(model_count) if isinstance(model_count, (int, float)) else None

            cooldowns = row.get("cooldowns") or row.get("activeCooldowns") or []
            resume_at, cooldown_label = _extract_earliest_cooldown(cooldowns)

            # Determine 4-state capacity_status
            unroutable = (
                model_count_int == 0
                and platform not in SEARCH_PLATFORM_IDS
                and platform != "custom"
            )
            if not enabled:
                capacity_status = "paused"
            elif raw_status in ("invalid", "error") or unroutable:
                capacity_status = "invalid"
            elif raw_status == "rate_limited" or resume_at is not None:
                capacity_status = "cooldown"
                if not cooldown_label:
                    cooldown_label = "Cooldown active"
            else:
                capacity_status = "ready"

            counts[capacity_status] += 1
            enriched.append(
                {
                    "id": key_id,
                    "platform": platform,
                    "provider_label": format_provider_label(platform),
                    "label": str(row.get("label") or h_row.get("label") or "").strip(),
                    "masked_key": str(row.get("maskedKey") or row.get("masked_key") or "****"),
                    "enabled": enabled,
                    "raw_status": raw_status,
                    "capacity_status": capacity_status,
                    "unroutable": unroutable,
                    "resume_at": resume_at,
                    "cooldown_label": cooldown_label,
                    "last_checked_at": h_row.get("lastCheckedAt") or row.get("lastCheckedAt") or row.get("last_checked_at"),
                    "last_healthy_at": h_row.get("lastHealthyAt") or row.get("lastHealthyAt") or row.get("last_healthy_at"),
                    "last_health_error": str(last_error) if last_error else None,
                    "model_count": model_count_int,
                    "base_url": row.get("baseUrl") or row.get("base_url"),
                }
            )

        return {
            "keys": enriched,
            "total_keys": len(enriched),
            "ready_count": counts["ready"],
            "paused_count": counts["paused"],
            "cooldown_count": counts["cooldown"],
            "invalid_count": counts["invalid"],
            "any_cooling": counts["cooldown"] > 0,
            "auto_check_cooldowns": self._is_auto_check_cooldowns_enabled(),
        }

    async def aget_platform_directory(self) -> dict[str, Any]:
        """
        Return the full 122-platform directory (no 'sambanova') hydrated with live
        runtime counts from `/api/models`, `/api/keys`, `/api/keys/keyless-available`,
        `/v1/search/engines`, and `/v1/decisions/models`.
        """
        directory = build_static_platform_directory()
        by_id = {entry["id"]: entry for entry in directory}

        models_res, keys_res, keyless_res, search_res, decisions_res = await asyncio.gather(
            self.alist_admin_models(),
            self.alist_keys(),
            self.aget_keyless_available(),
            self.aget_search_engines(),
            self.aget_decision_models(),
            return_exceptions=True,
        )

        if isinstance(models_res, list):
            for m in models_res:
                plat = str(m.get("platform") or "").strip().lower()
                if plat in by_id and m.get("enabled", True) is not False:
                    by_id[plat]["model_count"] += 1

        if isinstance(keys_res, list):
            for k in keys_res:
                plat = str(k.get("platform") or "").strip().lower()
                if plat in by_id:
                    by_id[plat]["configured_key_count"] += 1

        if isinstance(keyless_res, list):
            for item in keyless_res:
                plat = str(item.get("platform") or item.get("id") or "").strip().lower()
                if plat in by_id:
                    by_id[plat]["keyless_available"] = True

        if isinstance(search_res, list):
            for eng in search_res:
                plat = str(eng.get("platform") or eng.get("provider") or eng.get("id") or "").strip().lower()
                if plat in by_id:
                    by_id[plat]["search_engines_count"] += 1

        if isinstance(decisions_res, list):
            for dec in decisions_res:
                plat = str(dec.get("platform") or dec.get("provider") or "").strip().lower()
                if plat in by_id:
                    by_id[plat]["decision_models_count"] += 1

        return {
            "total": len(directory),
            "platforms": directory,
        }


router_admin_client = RouterAdminClient()
