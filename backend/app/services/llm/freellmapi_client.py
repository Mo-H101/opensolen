"""
Async OpenAI-compatible client for a local FreeLLMAPI router.

Adapted from Relay's OpenAICompatibleClient:
- Uses a single shared/pooled httpx.AsyncClient managed in FastAPI's lifespan.
- Connects to FREELLMAPI_BASE_URL (default http://localhost:3001/v1) with
  Bearer authentication when configured.
- Supports achat_messages, achat_stream_messages, and alist_models.
- Handles client disconnect (asyncio.CancelledError), usage chunks, and
  mid-stream error chunks cleanly.
- Captures the X-Routed-Via response header (if present) and yields a
  meta event before content deltas.
"""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, AsyncIterator, Optional

import httpx

from app.core.config import settings
from app.services.redaction import redact_provider_error


class FreeLLMAPIError(Exception):
    """Base error for FreeLLMAPI upstream failures."""


class FreeLLMAPITimeout(FreeLLMAPIError):
    """Raised when FreeLLMAPI does not respond within the timeout."""


class FreeLLMAPIHTTPError(FreeLLMAPIError):
    """Raised when FreeLLMAPI returns an HTTP >= 400 or transport error."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


async def _stream_error_text_async(response: httpx.Response) -> str:
    try:
        await response.aread()
    except Exception:
        pass
    return response.text


_VIRTUAL_ALIAS_MODELS: frozenset[str] = frozenset(
    {
        "fusion",
        "opus",
        "sonnet",
        "haiku",
        "claude-opus-4-5",
        "claude-sonnet-4-5",
        "claude-haiku-4-5",
        "claude-opus-4-1",
        "claude-sonnet-4-0",
        "claude-3-7-sonnet",
        "claude-3-5-sonnet",
        "claude-3-5-haiku",
    }
)

_PROVIDER_PREFIX_ALIASES: dict[str, str] = {
    "gemini": "google",
    "google-ai": "google",
    "google_ai": "google",
}

_HEALTHY_FAILOVER_PROVIDER_ORDER: tuple[str, ...] = (
    "google",
    "groq",
    "cohere",
    "mistral",
    "cerebras",
    "nvidia",
    "openrouter",
)

_HEALTHY_FAILOVER_PREFERRED_MODELS: tuple[str, ...] = (
    "google/gemini-2.5-flash",
    "google/gemini-2.5-pro",
    "google/gemini-2.0-flash",
    "groq/llama-3.3-70b-versatile",
    "groq/qwen/qwen3-32b",
    "groq/llama-3.1-8b-instant",
    "cohere/command-a-03-2025",
    "cohere/command-r-plus-08-2024",
    "mistral/mistral-large-latest",
    "mistral/mistral-small-latest",
)

_DEAD_MODEL_TRAIL_RE = re.compile(
    r"([a-z0-9_-]+/[A-Za-z0-9._:/-]+)\s*(?:[:(]\s*(?:404|410|model_not_found|not_found|retired))",
    re.IGNORECASE,
)

_GROQ_PREFERRED_ORDER: tuple[str, ...] = (
    "groq/llama-3.3-70b-versatile",
    "groq/qwen/qwen3-32b",
    "groq/meta-llama/llama-4-scout-17b-16e-instruct",
    "groq/llama-3.1-8b-instant",
)

MAX_FALLBACK_CANDIDATES = 6
MIN_ROUTER_READ_HEADER_TIMEOUT_SECONDS = 60.0
LOOPBACK_BBR2_PREFLIGHT_BYTES = 131_072  # 128 KiB (> 64 KiB Windows 11 BBR2 hang threshold #2663)
LOOPBACK_BBR2_DIAGNOSTIC_HINT = (
    "Windows 11 BBR2 loopback hang suspected (#2663): a 128 KB local loopback POST timed out. "
    "Run `netsh int tcp show supplemental` in an elevated PowerShell; if CongestionProvider is "
    "`bbr2`, switch back to CUBIC (`netsh int tcp set supplemental template=internet "
    "congestionprovider=cubic` and `template=datacenter congestionprovider=cubic`)."
)


def extract_model_platform(model_id: str) -> Optional[str]:
    """Return normalized provider platform prefix (e.g. 'groq/...' -> 'groq'), or None."""
    raw = str(model_id or "").strip()
    if not raw or raw.lower() == "auto" or "/" not in raw:
        return None
    prefix = raw.split("/", 1)[0].strip().lower()
    if not prefix:
        return None
    return _PROVIDER_PREFIX_ALIASES.get(prefix, prefix)


def _humanize_failure_reason(raw_reason: str) -> str:
    low = raw_reason.strip().lower()
    if not low:
        return "unavailable"
    if any(tok in low for tok in ("429", "rate", "limit", "quota", "cooldown", "throttl")):
        return "rate-limited"
    if any(tok in low for tok in ("timeout", "timed out", "504", "408")):
        return "timed out"
    if any(tok in low for tok in ("401", "403", "auth", "key", "unauthorized")):
        return "key rejected"
    if any(tok in low for tok in ("404", "410", "not found", "retired")):
        return "model unavailable"
    if any(tok in low for tok in ("500", "502", "503", "overload", "upstream")):
        return "temporarily unavailable"
    return "unavailable"


def parse_routing_provenance(
    routed_via: Optional[str],
    fallback_attempts: Optional[str] = None,
    fallback_trail: Optional[str] = None,
) -> dict[str, Any]:
    """
    Convert raw router provenance headers (`X-Routed-Via`, `X-Fallback-Attempts`,
    `X-Fallback-Trail`) into clean, human-readable OpenSolen metadata.
    """
    from app.services.llm.platform_directory import format_provider_label

    cleaned_via = (routed_via or "").strip() or None
    served_provider: Optional[str] = None
    served_model: Optional[str] = None
    if cleaned_via:
        if "/" in cleaned_via:
            plat_part, model_part = cleaned_via.split("/", 1)
            served_provider = format_provider_label(plat_part)
            served_model = model_part.strip() or cleaned_via
        elif ":" in cleaned_via:
            plat_part, model_part = cleaned_via.split(":", 1)
            served_provider = format_provider_label(plat_part)
            served_model = model_part.strip() or cleaned_via
        else:
            served_provider = format_provider_label(cleaned_via)
            served_model = cleaned_via

    attempts_int = 0
    if fallback_attempts is not None and str(fallback_attempts).strip():
        try:
            attempts_int = max(0, int(str(fallback_attempts).strip()))
        except ValueError:
            attempts_int = 0

    trail_raw = (fallback_trail or "").strip() or None
    trail_steps: list[str] = []
    if trail_raw:
        raw_parts = [p.strip() for p in trail_raw.replace("->", ",").replace(";", ",").split(",") if p.strip()]
        for part in raw_parts:
            # Formats seen in router: "openrouter/model:429", "openrouter:rate_limit", "google (429)"
            if "(" in part and ")" in part:
                head, rest = part.split("(", 1)
                reason = _humanize_failure_reason(rest.rstrip(")").strip())
                plat = head.strip().split("/", 1)[0].split(":", 1)[0].strip()
                trail_steps.append(f"{format_provider_label(plat)} {reason}")
            elif ":" in part:
                head, reason_raw = part.rsplit(":", 1)
                plat = head.strip().split("/", 1)[0].strip()
                reason = _humanize_failure_reason(reason_raw)
                trail_steps.append(f"{format_provider_label(plat)} {reason}")
            else:
                plat = part.split("/", 1)[0].strip()
                trail_steps.append(f"{format_provider_label(plat)} unavailable")
        if attempts_int == 0 and trail_steps:
            attempts_int = len(trail_steps)

    fallback_trail_summary: Optional[str] = None
    if attempts_int > 0:
        if trail_steps:
            deduped = list(dict.fromkeys(trail_steps))
            if served_provider:
                fallback_trail_summary = f"{' → '.join(deduped)} → served by {served_provider}"
            else:
                fallback_trail_summary = " → ".join(deduped)
        elif served_provider:
            plural = "attempt" if attempts_int == 1 else "attempts"
            fallback_trail_summary = f"Auto-switched after {attempts_int} fallback {plural} → served by {served_provider}"

    return {
        "routed_via": cleaned_via,
        "served_provider": served_provider,
        "served_model": served_model,
        "fallback_attempts": attempts_int,
        "fallback_trail": trail_raw,
        "fallback_trail_summary": fallback_trail_summary,
    }


def is_virtual_alias_model(model_id: str) -> bool:
    """Return True for router virtual aliases (`fusion`, `opus`, `sonnet`, `haiku`, `claude-*`, `auto:*`) not backed by a single model."""
    low = str(model_id or "").strip().lower()
    if not low:
        return True
    if low in _VIRTUAL_ALIAS_MODELS:
        return True
    if low.startswith("auto:") or low.startswith("fusion:") or low.startswith("claude-"):
        return True
    return False


def is_virtual_route_target(model_id: str) -> bool:
    """Return True for virtual routing targets (`auto`, `fusion`, `opus`, `sonnet`, `haiku`, `auto:*`, `claude-*`)."""
    low = str(model_id or "").strip().lower()
    return low == "auto" or is_virtual_alias_model(low)


def filter_configured_candidates(
    candidates: list[str],
    *,
    active_platforms: Optional[set[str]] = None,
    max_concrete: int = MAX_FALLBACK_CANDIDATES,
    include_auto_fallback: bool = True,
) -> list[str]:
    """
    Filter and cap model fallback candidates strictly to configured providers:
    - Never includes models from unconfigured providers when `active_platforms` is known.
    - Strips router virtual aliases (`fusion`, `claude-opus-4-5`, etc.) from fallback pools.
    - Prefers high-TPM, tool-capable models first (e.g. Groq Llama 3.3 70B / Qwen3 32B / Llama 3.1 8B).
    - Caps distinct concrete candidates to `max_concrete` (default 6) to prevent 270-call storms.
    """
    platforms = active_platforms
    if platforms is None:
        try:
            from app.services.llm.router_key_sync import get_router_active_platforms

            info = get_router_active_platforms()
            if info.get("available") and info.get("platforms"):
                platforms = {
                    _PROVIDER_PREFIX_ALIASES.get(str(p).strip().lower(), str(p).strip().lower())
                    for p in info["platforms"]
                    if str(p).strip()
                }
        except Exception:
            platforms = None

    normalized_platforms = (
        {_PROVIDER_PREFIX_ALIASES.get(p.strip().lower(), p.strip().lower()) for p in platforms if p.strip()}
        if platforms
        else None
    )

    concrete: list[str] = []
    has_auto = False
    for raw in candidates:
        cand = str(raw or "").strip()
        if not cand:
            continue
        if cand.lower() == "auto":
            has_auto = True
            continue
        if is_virtual_alias_model(cand):
            continue
        plat = extract_model_platform(cand)
        # Always allow direct local endpoints (lmstudio/*, ollama/*)
        if plat not in ("lmstudio", "ollama") and normalized_platforms is not None:
            if plat is None or plat not in normalized_platforms:
                continue
        if cand not in concrete:
            concrete.append(cand)

    # Prioritize proven high-TPM tool-capable Groq models ahead of lower-TPM/compound ones
    if normalized_platforms == {"groq"} or (concrete and all(extract_model_platform(m) == "groq" for m in concrete)):
        preferred_rank = {m: idx for idx, m in enumerate(_GROQ_PREFERRED_ORDER)}
        concrete.sort(key=lambda m: (0 if m in preferred_rank else 1, preferred_rank.get(m, 999)))

    capped = concrete[: max(1, int(max_concrete))] if concrete else []
    if (include_auto_fallback and (has_auto or not capped)) and "auto" not in capped:
        capped.append("auto")
    return capped or ["auto"]


class FreeLLMAPIClient:
    """Pooled async HTTP client for FreeLLMAPI's OpenAI-compatible API."""

    def __init__(self) -> None:
        self._client: Optional[httpx.AsyncClient] = None
        self._client_loop: Optional[asyncio.AbstractEventLoop] = None
        self._catalog_ids: list[str] = []
        self._catalog_fetched_at: float = 0.0
        self._catalog_ttl_seconds: float = 300.0
        self._discovered_router_key: str = ""
        self._discovered_router_key_db_path: str = ""
        self._first_token_timeout_seconds: float = MIN_ROUTER_READ_HEADER_TIMEOUT_SECONDS
        self._rate_pressure_until: float = 0.0
        self._benched_models: set[str] = set()

    def bench_model(self, model_id: str) -> None:
        """Bench a dead (404/410) model in-memory so failover avoids it immediately."""
        cleaned = str(model_id or "").strip().lower()
        if cleaned and not is_virtual_route_target(cleaned):
            self._benched_models.add(cleaned)

    def is_model_benched(self, model_id: str) -> bool:
        cleaned = str(model_id or "").strip().lower()
        if not cleaned:
            return False
        if cleaned in self._benched_models:
            return True
        if "/" in cleaned and cleaned.split("/", 1)[1] in self._benched_models:
            return True
        return False

    def reset_benched_models(self) -> None:
        """Clear in-memory benched dead models (used in tests)."""
        self._benched_models.clear()

    def mark_rate_pressure(self, seconds: float = 30.0) -> None:
        """Record transient provider rate pressure so background tasks defer gracefully."""
        self._rate_pressure_until = max(
            self._rate_pressure_until,
            time.monotonic() + max(1.0, float(seconds)),
        )

    def is_under_rate_pressure(self) -> bool:
        """Return True when the primary provider recently returned a 429 / cooldown."""
        return time.monotonic() < self._rate_pressure_until

    def reset_rate_pressure(self) -> None:
        """Clear transient rate-pressure state (used in tests)."""
        self._rate_pressure_until = 0.0

    def get_cached_model_ids(self) -> list[str]:
        """Return cached live model IDs if fresh (within 5-min TTL), else empty list."""
        if not self._catalog_ids:
            return []
        if (time.monotonic() - self._catalog_fetched_at) > self._catalog_ttl_seconds:
            return []
        return list(self._catalog_ids)

    def set_cached_model_ids(self, model_ids: list[str]) -> None:
        """Populate the live model catalog cache with normalized model IDs."""
        cleaned = [
            str(m).strip()
            for m in model_ids
            if str(m).strip() and not is_virtual_alias_model(str(m))
        ]
        self._catalog_ids = list(dict.fromkeys(cleaned))
        self._catalog_fetched_at = time.monotonic() if self._catalog_ids else 0.0

    def reset_model_catalog_cache(self) -> None:
        """Clear the live model catalog cache (used in tests and shutdown)."""
        self._catalog_ids = []
        self._catalog_fetched_at = 0.0

    async def aget_cached_model_ids(self, *, refresh_if_stale: bool = True) -> list[str]:
        """Return cached live model IDs, optionally refreshing non-blockingly if stale."""
        cached = self.get_cached_model_ids()
        if cached or not refresh_if_stale:
            return cached
        try:
            models = await asyncio.wait_for(self.alist_models(), timeout=2.5)
            return [m["id"] for m in models if isinstance(m, dict) and m.get("id")]
        except Exception:
            return []

    async def startup(self) -> None:
        """Create the shared pooled AsyncClient (called in FastAPI lifespan)."""
        current_loop = asyncio.get_running_loop()
        loop_changed = (
            self._client_loop is not None
            and (self._client_loop is not current_loop or self._client_loop.is_closed())
        )
        if self._client is None or self._client.is_closed or loop_changed:
            effective_read_timeout = max(
                MIN_ROUTER_READ_HEADER_TIMEOUT_SECONDS,
                float(settings.request_timeout),
            )
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=10.0,
                    read=effective_read_timeout,
                    write=30.0,
                    pool=10.0,
                ),
                limits=httpx.Limits(
                    max_connections=50,
                    max_keepalive_connections=20,
                ),
            )
            self._client_loop = current_loop

    async def aclose(self) -> None:
        """Close the shared AsyncClient cleanly on shutdown."""
        client = self._client
        client_loop = self._client_loop
        self._client = None
        self._client_loop = None
        if client is not None and not client.is_closed:
            try:
                current_loop = asyncio.get_running_loop()
                if client_loop is None or (
                    client_loop is current_loop and not client_loop.is_closed()
                ):
                    await client.aclose()
            except RuntimeError:
                pass

    async def recycle_pool(self) -> None:
        """Close stale HTTP connections and recreate the pooled AsyncClient (e.g. after sleep/hibernate)."""
        await self.aclose()
        await self.startup()

    async def _get_client(self) -> httpx.AsyncClient:
        current_loop = asyncio.get_running_loop()
        if (
            self._client is None
            or self._client.is_closed
            or self._client_loop is not current_loop
        ):
            await self.startup()
        assert self._client is not None
        return self._client

    def _read_local_router_unified_key(self, *, force_refresh: bool = False) -> str:
        """Read FreeLLMAPI's persisted unified_api_key from FREEAPI_DB_PATH (read-only)."""
        raw_db_path = (os.environ.get("FREEAPI_DB_PATH") or "").strip()
        if not raw_db_path:
            return ""
        if (
            not force_refresh
            and self._discovered_router_key
            and self._discovered_router_key_db_path == raw_db_path
        ):
            return self._discovered_router_key

        db_path = Path(raw_db_path)
        if not db_path.is_file():
            return ""
        conn: sqlite3.Connection | None = None
        try:
            conn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, timeout=1.0)
            row = conn.execute(
                "SELECT value FROM settings WHERE key = 'unified_api_key'"
            ).fetchone()
            if row and isinstance(row[0], str) and row[0].strip():
                key = row[0].strip()
                self._discovered_router_key = key
                self._discovered_router_key_db_path = raw_db_path
                from app.core.redaction import secret_redactor

                secret_redactor.register(key)
                return key
        except Exception:
            return ""
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass
        return ""

    def _effective_api_key(self) -> str:
        # When supervised with a local FreeLLMAPI SQLite DB, prefer its unified_api_key
        # so fresh desktop installs authenticate cleanly out of the box.
        local_unified = self._read_local_router_unified_key()
        if local_unified:
            return local_unified

        from app.core.ipc import ipc_state

        router_token = ipc_state.get_router_token()
        if router_token:
            return router_token
        return (settings.freellmapi_api_key or "").strip()

    def _headers(
        self,
        include_content_type: bool = True,
        session_id: Optional[str] = None,
    ) -> dict[str, str]:
        headers: dict[str, str] = {}
        if include_content_type:
            headers["Content-Type"] = "application/json"
        api_key = self._effective_api_key()
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        cleaned_session = str(session_id or "").strip()
        if cleaned_session:
            headers["x-session-id"] = cleaned_session
        return headers

    def _parse_router_error_payload(self, body: str) -> tuple[str | None, str | None]:
        """Extract `(code, message)` from a Model Router JSON error payload if present."""
        raw = (body or "").strip()
        if not raw or not raw.startswith("{"):
            return None, None
        try:
            parsed = json.loads(raw)
        except Exception:
            return None, None
        if not isinstance(parsed, dict):
            return None, None
        err_obj = parsed.get("error")
        if isinstance(err_obj, dict):
            code = str(err_obj.get("code") or "").strip() or None
            msg = str(err_obj.get("message") or "").strip() or None
            return code, msg
        if isinstance(err_obj, str) and err_obj.strip():
            return None, err_obj.strip()
        return None, None

    @staticmethod
    def _is_stale_model_error(status_code: int, body: str) -> bool:
        lower = (body or "").lower()
        return status_code in (400, 404, 410) and any(
            marker in lower
            for marker in (
                "model not found",
                "removed upstream",
                "catalog entry looks stale",
                "model_not_found",
                "does not exist",
                "retired",
                "410",
            )
        )

    @staticmethod
    def _is_upstream_exhaustion_error(status_code: int, body: str) -> bool:
        lower = (body or "").lower()
        if "no_providers_configured" in lower:
            return False
        if status_code not in (400, 404, 410, 429, 500, 502, 503, 504):
            return False
        return any(
            marker in lower
            for marker in (
                "routed attempt",
                "upstream provider error",
                "model_not_found",
                "empty_completion",
                "out_of_credits",
                "upstream_error",
                "retry time budget",
                "stopped early",
                "all fallback",
                "no healthy",
            )
        )

    @staticmethod
    def _extract_dead_model_slugs(
        status_code: int,
        body: str,
        fallback_trail: Optional[str],
        requested_model: str,
    ) -> list[str]:
        dead: list[str] = []
        seen: set[str] = set()

        def _add(slug: str) -> None:
            cleaned = str(slug or "").strip()
            if not cleaned or is_virtual_route_target(cleaned):
                return
            key = cleaned.lower()
            if key not in seen:
                seen.add(key)
                dead.append(cleaned)

        if fallback_trail:
            raw_parts = [
                p.strip()
                for p in fallback_trail.replace("->", ",").replace(";", ",").split(",")
                if p.strip()
            ]
            for part in raw_parts:
                low_part = part.lower()
                if any(tok in low_part for tok in ("404", "410", "model_not_found", "not_found", "retired")):
                    if "(" in part:
                        _add(part.split("(", 1)[0].strip())
                    elif ":" in part:
                        _add(part.rsplit(":", 1)[0].strip())

        for match in _DEAD_MODEL_TRAIL_RE.finditer(body or ""):
            _add(match.group(1))

        raw = (body or "").strip()
        if raw.startswith("{"):
            try:
                parsed = json.loads(raw)
                err_obj = parsed.get("error") if isinstance(parsed, dict) else None
                if isinstance(err_obj, dict):
                    for list_key in ("attempts", "failed_models", "trail", "errors"):
                        items = err_obj.get(list_key)
                        if isinstance(items, list):
                            for item in items:
                                if isinstance(item, dict):
                                    st = str(item.get("status") or item.get("code") or item.get("reason") or "").lower()
                                    if any(tok in st for tok in ("404", "410", "model_not_found", "not_found", "retired")):
                                        _add(str(item.get("model") or item.get("model_id") or item.get("id") or ""))
            except Exception:
                pass

        lower_body = (body or "").lower()
        if (
            status_code in (404, 410)
            or any(tok in lower_body for tok in ("model_not_found", "model not found", "removed upstream", "does not exist"))
        ) and not is_virtual_route_target(requested_model):
            _add(requested_model)

        return dead

    def _schedule_disable_dead_models(self, dead_models: list[str], *, reason: str) -> None:
        if not dead_models:
            return
        for slug in dead_models:
            self.bench_model(slug)
        try:
            from app.services.llm.router_admin_client import router_admin_client

            asyncio.create_task(router_admin_client.adisable_dead_models(dead_models, reason=reason))
        except RuntimeError:
            pass

    async def _pick_healthy_failover_model(
        self,
        *,
        exclude_models: Optional[set[str]] = None,
    ) -> Optional[str]:
        """
        Select the highest-priority known-ready concrete model across healthy,
        non-cooling configured providers (preferring google / groq / cohere / mistral).
        """
        from app.services.llm.router_admin_client import router_admin_client

        excluded = {str(m).strip().lower() for m in (exclude_models or set()) if str(m).strip()}
        try:
            keys_health = await asyncio.wait_for(
                router_admin_client.aget_configured_keys_with_health(),
                timeout=2.5,
            )
        except Exception:
            return None

        ready_platforms: set[str] = set()
        for key_row in (keys_health or {}).get("keys") or []:
            if not isinstance(key_row, dict):
                continue
            if str(key_row.get("capacity_status") or "").strip().lower() == "ready":
                plat = str(key_row.get("platform") or "").strip().lower()
                if plat:
                    ready_platforms.add(_PROVIDER_PREFIX_ALIASES.get(plat, plat))
        if not ready_platforms:
            return None

        candidate_ids = list(self.get_cached_model_ids())
        if not candidate_ids:
            try:
                admin_models = await asyncio.wait_for(
                    router_admin_client.alist_admin_models(),
                    timeout=2.5,
                )
                for row in admin_models:
                    if row.get("enabled", True) is False:
                        continue
                    plat = str(row.get("platform") or "").strip().lower()
                    mid = str(row.get("modelId") or row.get("model_id") or "").strip()
                    if plat and mid:
                        norm_plat = _PROVIDER_PREFIX_ALIASES.get(plat, plat)
                        candidate_ids.append(f"{norm_plat}/{mid}")
            except Exception:
                candidate_ids = []
        if not candidate_ids:
            candidate_ids = await self.aget_cached_model_ids(refresh_if_stale=True)

        provider_rank = {p: i for i, p in enumerate(_HEALTHY_FAILOVER_PROVIDER_ORDER)}
        preferred_model_rank = {m.lower(): i for i, m in enumerate(_HEALTHY_FAILOVER_PREFERRED_MODELS)}

        eligible: list[tuple[int, int, int, str]] = []
        for idx, raw_mid in enumerate(candidate_ids):
            mid = str(raw_mid or "").strip()
            if not mid or is_virtual_route_target(mid):
                continue
            low_mid = mid.lower()
            if low_mid in excluded or self.is_model_benched(mid):
                continue
            plat = extract_model_platform(mid)
            if not plat or plat not in ready_platforms:
                continue
            p_rank = provider_rank.get(plat, 100)
            m_rank = preferred_model_rank.get(low_mid, 1000)
            eligible.append((p_rank, m_rank, idx, mid))

        if not eligible:
            return None
        eligible.sort(key=lambda item: (item[0], item[1], item[2]))
        return eligible[0][3]

    @staticmethod
    def _is_rate_limit_or_cooldown_error(status_code: int, body: str) -> bool:
        lower = (body or "").lower()
        return status_code == 429 or any(
            marker in lower
            for marker in (
                "paused by provider free limits",
                "rate limit",
                "too many requests",
                "tokens per minute",
                "cooldown",
                "free limits",
            )
        )

    def _safe_error(self, status_code: int, body: str) -> str:
        code, parsed_msg = self._parse_router_error_payload(body)
        if code == "no_providers_configured":
            return (
                "No AI provider key is active in Model Router yet. "
                "Open Settings -> AI Models & Providers to save and verify a Groq, "
                "NVIDIA NIM, Google AI Studio, or OpenRouter API key."
            )
        effective_body = parsed_msg if parsed_msg else body
        if self._is_rate_limit_or_cooldown_error(status_code, effective_body):
            return (
                "Your active free-tier provider hit a temporary rate limit / cooldown. "
                "Wait a moment and retry, or add a second free provider key (such as "
                "NVIDIA NIM, Google AI Studio, or OpenRouter) in Settings -> AI Models & Providers "
                "for automatic failover."
            )
        if self._is_upstream_exhaustion_error(status_code, effective_body):
            return "All attempted AI providers returned temporary errors — try again or switch models."
        return redact_provider_error(
            self._effective_api_key() or None,
            status_code,
            effective_body,
        )

    async def ahealth_check(self) -> tuple[bool, str]:
        """Lightweight reachability check against FreeLLMAPI /v1/models."""
        url = f"{settings.normalized_freellmapi_base_url}/models"
        try:
            client = await self._get_client()
            response = await client.get(
                url,
                headers=self._headers(include_content_type=False),
                timeout=5.0,
            )
            if response.status_code == 401 and self._read_local_router_unified_key(force_refresh=True):
                response = await client.get(
                    url,
                    headers=self._headers(include_content_type=False),
                    timeout=5.0,
                )
            if response.status_code < 400:
                return True, f"HTTP {response.status_code}"
            return False, f"HTTP {response.status_code}: {self._safe_error(response.status_code, response.text)}"
        except httpx.TimeoutException:
            return False, "timeout"
        except httpx.HTTPError as exc:
            return False, str(exc)

    async def alist_models(self, *, only_available: bool = True) -> list[dict[str, Any]]:
        """Fetch available models from FreeLLMAPI GET /v1/models?available=true."""
        url = f"{settings.normalized_freellmapi_base_url}/models"
        req_params = {"available": "true"} if only_available else None
        try:
            client = await self._get_client()
            response = await client.get(
                url,
                headers=self._headers(include_content_type=False),
                params=req_params,
                timeout=15.0,
            )
            if response.status_code == 401 and self._read_local_router_unified_key(force_refresh=True):
                response = await client.get(
                    url,
                    headers=self._headers(include_content_type=False),
                    params=req_params,
                    timeout=15.0,
                )
        except httpx.TimeoutException as exc:
            raise FreeLLMAPITimeout("Model Router model discovery timed out.") from exc
        except httpx.HTTPError as exc:
            raise FreeLLMAPIHTTPError(0, str(exc)) from exc

        if response.status_code >= 400:
            raise FreeLLMAPIHTTPError(
                response.status_code,
                self._safe_error(response.status_code, response.text),
            )

        data = response.json()
        raw_models = data.get("data", []) if isinstance(data, dict) else []
        models: list[dict[str, Any]] = []
        for item in raw_models:
            if isinstance(item, dict) and item.get("id"):
                if only_available:
                    if item.get("available") is False:
                        continue
                    exec_status = str(item.get("execution_status") or item.get("executionStatus") or "").strip().lower()
                    if exec_status == "needskey":
                        continue
                models.append(
                    {
                        "id": str(item["id"]),
                        "owned_by": str(item.get("owned_by", "freellmapi")),
                    }
                )
            elif isinstance(item, str):
                models.append({"id": item, "owned_by": "freellmapi"})
        self.set_cached_model_ids([m["id"] for m in models])
        return models

    @staticmethod
    def resolve_direct_local_target(model_id: str) -> Optional[tuple[str, str, str]]:
        """
        Resolve `lmstudio/<id>` or `ollama/<id>` to a direct loopback OpenAI-compatible
        endpoint, bypassing Model Router for 100% offline local inference.
        Returns `(completions_url, upstream_model_id, routed_via)` or `None`.
        """
        raw = str(model_id or "").strip()
        lower = raw.lower()
        if lower.startswith("lmstudio/"):
            upstream = raw[len("lmstudio/"):].strip()
            if upstream:
                return (
                    "http://127.0.0.1:1234/v1/chat/completions",
                    upstream,
                    "lmstudio-local",
                )
        if lower.startswith("ollama/"):
            upstream = raw[len("ollama/"):].strip()
            if upstream:
                return (
                    "http://127.0.0.1:11434/v1/chat/completions",
                    upstream,
                    "ollama-local",
                )
        return None

    async def achat_messages(
        self,
        payload: dict[str, Any],
        *,
        session_id: Optional[str] = None,
    ) -> tuple[dict[str, Any], Optional[str]]:
        """
        Send a non-streaming OpenAI chat-completions payload to FreeLLMAPI
        (or directly to local LM Studio / Ollama for `lmstudio/*` and `ollama/*`).
        Returns (response_json, routed_via).
        """
        request_payload = dict(payload)
        effective_session_id = session_id or request_payload.pop("_session_id", None)
        request_payload["stream"] = False
        local_target = self.resolve_direct_local_target(str(request_payload.get("model") or ""))

        if local_target is not None:
            url, upstream_model, local_routed_via = local_target
            request_payload["model"] = upstream_model
            headers = {
                "Content-Type": "application/json",
                "Authorization": "Bearer local",
            }
            try:
                client = await self._get_client()
                response = await client.post(url, headers=headers, json=request_payload)
            except httpx.TimeoutException as exc:
                raise FreeLLMAPITimeout("Local model server request timed out.") from exc
            except httpx.HTTPError as exc:
                raise FreeLLMAPIHTTPError(0, str(exc)) from exc

            if response.status_code >= 400:
                raise FreeLLMAPIHTTPError(
                    response.status_code,
                    self._safe_error(response.status_code, response.text),
                )
            return response.json(), local_routed_via

        url = f"{settings.normalized_freellmapi_base_url}/chat/completions"
        original_model = str(request_payload.get("model") or "").strip()
        failover_model_used: Optional[str] = None

        try:
            client = await self._get_client()
            response = await client.post(
                url,
                headers=self._headers(include_content_type=True, session_id=effective_session_id),
                json=request_payload,
            )
            if response.status_code == 401 and self._read_local_router_unified_key(force_refresh=True):
                response = await client.post(
                    url,
                    headers=self._headers(include_content_type=True, session_id=effective_session_id),
                    json=request_payload,
                )
            if response.status_code == 503:
                err_code, _ = self._parse_router_error_payload(response.text)
                if err_code == "no_providers_configured":
                    from app.services.llm.router_key_sync import sync_vault_keys_to_router

                    sync_res = await asyncio.to_thread(sync_vault_keys_to_router)
                    if sync_res.get("synced") and sync_res.get("synced_platforms"):
                        response = await client.post(
                            url,
                            headers=self._headers(include_content_type=True, session_id=effective_session_id),
                            json=request_payload,
                        )
            if response.status_code >= 400:
                dead_models = self._extract_dead_model_slugs(
                    response.status_code,
                    response.text,
                    response.headers.get("x-fallback-trail"),
                    str(request_payload.get("model") or ""),
                )
                if dead_models:
                    self._schedule_disable_dead_models(dead_models, reason="chat_404")

            if (
                response.status_code >= 400
                and not is_virtual_route_target(str(request_payload.get("model") or ""))
                and self._is_stale_model_error(response.status_code, response.text)
            ):
                self.reset_model_catalog_cache()
                request_payload = {**request_payload, "model": "auto"}
                response = await client.post(
                    url,
                    headers=self._headers(include_content_type=True, session_id=effective_session_id),
                    json=request_payload,
                )

            if (
                response.status_code >= 400
                and is_virtual_route_target(str(request_payload.get("model") or original_model))
                and self._is_upstream_exhaustion_error(response.status_code, response.text)
            ):
                dead_models = self._extract_dead_model_slugs(
                    response.status_code,
                    response.text,
                    response.headers.get("x-fallback-trail"),
                    str(request_payload.get("model") or ""),
                )
                if dead_models:
                    self._schedule_disable_dead_models(dead_models, reason="chat_virtual_exhausted")
                failover_candidate = await self._pick_healthy_failover_model(
                    exclude_models={m.lower() for m in dead_models}
                )
                if failover_candidate:
                    failover_model_used = failover_candidate
                    request_payload = {**request_payload, "model": failover_candidate}
                    response = await client.post(
                        url,
                        headers=self._headers(include_content_type=True, session_id=effective_session_id),
                        json=request_payload,
                    )
        except httpx.TimeoutException as exc:
            raise FreeLLMAPITimeout("Model Router request timed out.") from exc
        except httpx.HTTPError as exc:
            raise FreeLLMAPIHTTPError(0, str(exc)) from exc

        if response.status_code >= 400:
            dead_models = self._extract_dead_model_slugs(
                response.status_code,
                response.text,
                response.headers.get("x-fallback-trail"),
                str(request_payload.get("model") or ""),
            )
            if dead_models:
                self._schedule_disable_dead_models(dead_models, reason="chat_final_error")
            if self._is_rate_limit_or_cooldown_error(response.status_code, response.text):
                self.mark_rate_pressure()
                from app.services.llm.router_admin_client import router_admin_client

                asyncio.create_task(router_admin_client.maybe_trigger_early_recovery(reason="chat_429"))
            raise FreeLLMAPIHTTPError(
                response.status_code,
                self._safe_error(response.status_code, response.text),
            )

        routed_via = response.headers.get("x-routed-via") or failover_model_used or None
        return response.json(), routed_via

    async def achat_stream_messages(
        self,
        payload: dict[str, Any],
        *,
        session_id: Optional[str] = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """
        Stream an OpenAI chat-completions payload from FreeLLMAPI
        (or directly from local LM Studio / Ollama for `lmstudio/*` and `ollama/*`).

        Yields structured dicts:
        - {"type": "meta", "routed_via": str, "served_provider": str, "served_model": str, "fallback_attempts": int, "fallback_trail_summary": str | None}
        - {"type": "delta", "content": str, "reasoning": str | None, "tool_calls": list | None, "chunk": dict}
        - {"type": "usage", "usage": dict}
        - {"type": "error", "error": str}
        """
        request_payload = dict(payload)
        effective_session_id = session_id or request_payload.pop("_session_id", None)
        request_payload["stream"] = True
        local_target = self.resolve_direct_local_target(str(request_payload.get("model") or ""))
        if local_target is not None:
            url, upstream_model, local_routed_via = local_target
            request_payload["model"] = upstream_model
            is_direct_local = True
        else:
            url = f"{settings.normalized_freellmapi_base_url}/chat/completions"
            local_routed_via = None
            is_direct_local = False

        # Keep local router read-header timeout >= 60s (> FALLBACK_TIME_BUDGET_MS=45s) so
        # STREAM_KEEPALIVE_MS=0 preserves X-Routed-Via / X-Fallback-* headers without timing out.
        min_read = 30.0 if is_direct_local else MIN_ROUTER_READ_HEADER_TIMEOUT_SECONDS
        first_byte_timeout = max(min_read, float(self._first_token_timeout_seconds))
        stream_timeout = httpx.Timeout(
            connect=10.0,
            read=max(min_read, float(settings.request_timeout), first_byte_timeout),
            write=30.0,
            pool=10.0,
        )

        try:
            client = await self._get_client()
            max_attempts = 1 if is_direct_local else 3
            failover_used = False
            failover_model_used: Optional[str] = None
            for attempt in range(max_attempts):
                retry_after_sync = False
                req_headers = (
                    {"Content-Type": "application/json", "Authorization": "Bearer local"}
                    if is_direct_local
                    else self._headers(include_content_type=True, session_id=effective_session_id)
                )
                async with client.stream(
                    "POST",
                    url,
                    headers=req_headers,
                    json=request_payload,
                    timeout=stream_timeout,
                ) as response:
                    if response.status_code >= 400:
                        err_body = await _stream_error_text_async(response)
                        dead_models = (
                            []
                            if is_direct_local
                            else self._extract_dead_model_slugs(
                                response.status_code,
                                err_body,
                                response.headers.get("x-fallback-trail"),
                                str(request_payload.get("model") or ""),
                            )
                        )
                        if dead_models:
                            self._schedule_disable_dead_models(dead_models, reason="chat_stream_404")

                        if not is_direct_local and attempt == 0 and response.status_code == 401 and self._read_local_router_unified_key(force_refresh=True):
                            retry_after_sync = True
                        elif not is_direct_local and attempt == 0 and response.status_code == 503:
                            err_code, _ = self._parse_router_error_payload(err_body)
                            if err_code == "no_providers_configured":
                                from app.services.llm.router_key_sync import sync_vault_keys_to_router

                                sync_res = await asyncio.to_thread(sync_vault_keys_to_router)
                                if sync_res.get("synced") and sync_res.get("synced_platforms"):
                                    retry_after_sync = True
                        elif (
                            not is_direct_local
                            and attempt == 0
                            and not is_virtual_route_target(str(request_payload.get("model") or ""))
                            and self._is_stale_model_error(response.status_code, err_body)
                        ):
                            self.reset_model_catalog_cache()
                            request_payload = {**request_payload, "model": "auto"}
                            retry_after_sync = True
                        elif (
                            not is_direct_local
                            and not failover_used
                            and is_virtual_route_target(str(request_payload.get("model") or ""))
                            and self._is_upstream_exhaustion_error(response.status_code, err_body)
                        ):
                            failover_used = True
                            failover_candidate = await self._pick_healthy_failover_model(
                                exclude_models={m.lower() for m in dead_models}
                            )
                            if failover_candidate:
                                failover_model_used = failover_candidate
                                request_payload = {**request_payload, "model": failover_candidate}
                                retry_after_sync = True

                        if not retry_after_sync:
                            if self._is_rate_limit_or_cooldown_error(response.status_code, err_body):
                                self.mark_rate_pressure()
                                from app.services.llm.router_admin_client import router_admin_client

                                asyncio.create_task(router_admin_client.maybe_trigger_early_recovery(reason="chat_stream_429"))
                            raise FreeLLMAPIHTTPError(
                                response.status_code,
                                self._safe_error(response.status_code, err_body),
                            )
                    else:
                        routed_via = response.headers.get("x-routed-via") or failover_model_used or local_routed_via
                        fallback_attempts = response.headers.get("x-fallback-attempts")
                        if not fallback_attempts and failover_model_used:
                            fallback_attempts = "1"
                        fallback_trail = response.headers.get("x-fallback-trail")
                        if routed_via or fallback_attempts or fallback_trail:
                            prov = parse_routing_provenance(
                                routed_via,
                                fallback_attempts,
                                fallback_trail,
                            )
                            meta_evt: dict[str, Any] = {
                                "type": "meta",
                                **prov,
                                "fallback_attempts_count": prov["fallback_attempts"],
                            }
                            if fallback_attempts is not None and fallback_attempts.strip():
                                meta_evt["fallback_attempts"] = fallback_attempts.strip()
                            yield meta_evt

                        lines_iter = response.aiter_lines().__aiter__()
                        received_first_event = False
                        while True:
                            try:
                                if not received_first_event:
                                    line = await asyncio.wait_for(
                                        lines_iter.__anext__(),
                                        timeout=first_byte_timeout,
                                    )
                                else:
                                    line = await lines_iter.__anext__()
                            except StopAsyncIteration:
                                break
                            except asyncio.TimeoutError as exc:
                                raise FreeLLMAPITimeout(
                                    f"Model Router timed out waiting for first token ({int(first_byte_timeout)}s)."
                                ) from exc
                            if not line:
                                continue
                            if not line.startswith("data:"):
                                continue
                            received_first_event = True
                            data_str = line[5:].strip()
                            if not data_str:
                                continue
                            if data_str == "[DONE]":
                                break

                            try:
                                chunk = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue

                            if not isinstance(chunk, dict):
                                continue

                            # Handle mid-stream error chunks cleanly
                            if "error" in chunk and chunk["error"]:
                                err_obj = chunk["error"]
                                if isinstance(err_obj, dict):
                                    err_msg = err_obj.get("message") or str(err_obj)
                                else:
                                    err_msg = str(err_obj)
                                yield {
                                    "type": "error",
                                    "error": self._safe_error(500, err_msg),
                                }
                                break

                            # Handle usage chunks (final or standalone)
                            if chunk.get("usage"):
                                yield {"type": "usage", "usage": chunk["usage"]}

                            choices = chunk.get("choices")
                            if not choices or not isinstance(choices, list):
                                continue
                            first_choice = choices[0]
                            if not isinstance(first_choice, dict):
                                continue

                            delta = first_choice.get("delta") or {}
                            if not isinstance(delta, dict):
                                delta = {}
                            finish_reason = first_choice.get("finish_reason") or None
                            content = delta.get("content") or ""
                            reasoning = (
                                delta.get("reasoning_content")
                                or delta.get("reasoning")
                                or None
                            )
                            tool_calls = delta.get("tool_calls") or None

                            if content or reasoning or tool_calls or finish_reason:
                                yield {
                                    "type": "delta",
                                    "content": content,
                                    "reasoning": reasoning,
                                    "tool_calls": tool_calls,
                                    "finish_reason": finish_reason,
                                    "chunk": chunk,
                                }
                        return
                if not retry_after_sync:
                    return

        except asyncio.CancelledError:
            # Propagate cancellation cleanly on client disconnect or stop request
            raise
        except httpx.TimeoutException as exc:
            raise FreeLLMAPITimeout("Model Router stream timed out.") from exc
        except httpx.HTTPError as exc:
            raise FreeLLMAPIHTTPError(0, str(exc)) from exc


async def run_loopback_bbr2_preflight(
    *,
    target_url: Optional[str] = None,
    payload_bytes: int = LOOPBACK_BBR2_PREFLIGHT_BYTES,
    timeout_seconds: float = 5.0,
) -> dict[str, Any]:
    """
    Execute a lightweight 128 KB loopback POST round-trip to detect Windows 11 BBR2
    loopback hangs (#2663) where POST bodies > 64 KB stall indefinitely.
    When `target_url` is omitted, spins up an ephemeral loopback receiver on 127.0.0.1:0
    so the diagnostic works even before the router is running.
    """
    size = max(65_536, int(payload_bytes))
    body = b"x" * size
    started = time.monotonic()

    if target_url:
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(connect=2.0, read=timeout_seconds, write=timeout_seconds, pool=2.0)
            ) as probe_client:
                resp = await probe_client.post(
                    target_url,
                    content=body,
                    headers={"Content-Type": "application/octet-stream"},
                )
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
            return {
                "ok": True,
                "bbr2_suspected": False,
                "payload_bytes": size,
                "elapsed_ms": elapsed_ms,
                "status_code": resp.status_code,
                "diagnostic_hint": None,
            }
        except (httpx.TimeoutException, asyncio.TimeoutError):
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
            return {
                "ok": False,
                "bbr2_suspected": True,
                "payload_bytes": size,
                "elapsed_ms": elapsed_ms,
                "status_code": None,
                "diagnostic_hint": LOOPBACK_BBR2_DIAGNOSTIC_HINT,
            }
        except Exception as exc:
            elapsed_ms = round((time.monotonic() - started) * 1000.0, 2)
            return {
                "ok": False,
                "bbr2_suspected": False,
                "payload_bytes": size,
                "elapsed_ms": elapsed_ms,
                "status_code": None,
                "diagnostic_hint": str(exc),
            }

    async def _handle_echo(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            header_blob = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=timeout_seconds)
            content_len = 0
            for line in header_blob.decode("latin1", errors="ignore").split("\r\n"):
                if line.lower().startswith("content-length:"):
                    try:
                        content_len = int(line.split(":", 1)[1].strip())
                    except ValueError:
                        content_len = 0
            received = 0
            while received < content_len:
                chunk = await asyncio.wait_for(
                    reader.read(min(65_536, content_len - received)),
                    timeout=timeout_seconds,
                )
                if not chunk:
                    break
                received += len(chunk)
            resp_body = json.dumps({"received": received}).encode("utf-8")
            writer.write(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                + f"Content-Length: {len(resp_body)}\r\n".encode("ascii")
                + b"Connection: close\r\n\r\n"
                + resp_body
            )
            await writer.drain()
        except Exception:
            pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    server = await asyncio.start_server(_handle_echo, host="127.0.0.1", port=0)
    try:
        sock = server.sockets[0]
        ephemeral_port = int(sock.getsockname()[1])
        probe_url = f"http://127.0.0.1:{ephemeral_port}/preflight"
        return await run_loopback_bbr2_preflight(
            target_url=probe_url,
            payload_bytes=size,
            timeout_seconds=timeout_seconds,
        )
    finally:
        server.close()
        await server.wait_closed()


freellmapi_client = FreeLLMAPIClient()
