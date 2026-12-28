import asyncio
import time
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.services.llm.freellmapi_client import (
    FreeLLMAPIError,
    extract_model_platform,
    freellmapi_client,
)
from app.services.llm.platform_directory import format_provider_label
from app.services.llm.router_admin_client import RouterAdminError, router_admin_client
from app.services.onboarding import probe_lmstudio, probe_ollama

router = APIRouter(prefix="/api", tags=["models"])

DEFAULT_AUTO_MODEL: dict[str, Any] = {
    "id": "auto",
    "name": "Auto Router",
    "owned_by": "OpenSolen Auto Router",
    "platform": "auto",
    "provider": "auto",
    "provider_label": "Auto Router",
    "qualified_model_id": "auto",
    "source": "auto",
    "execution_status": "ready",
}

_LOCAL_MODELS_CACHE_TTL_SECONDS = 15.0
_local_models_cache: list[dict[str, Any]] = []
_local_models_cached_at: float = 0.0


class UpdateModelRequest(BaseModel):
    enabled: bool


def reset_local_models_cache() -> None:
    """Clear the short-TTL local provider model cache (used in tests and Rescan)."""
    global _local_models_cache, _local_models_cached_at
    _local_models_cache = []
    _local_models_cached_at = 0.0


async def _discover_local_models(*, refresh: bool = False) -> list[dict[str, Any]]:
    global _local_models_cache, _local_models_cached_at
    now = time.monotonic()
    if (
        not refresh
        and _local_models_cached_at > 0.0
        and (now - _local_models_cached_at) < _LOCAL_MODELS_CACHE_TTL_SECONDS
    ):
        return list(_local_models_cache)

    lmstudio_res, ollama_res = await asyncio.gather(
        probe_lmstudio(timeout=1.5),
        probe_ollama(timeout=1.5),
        return_exceptions=True,
    )

    discovered: list[dict[str, Any]] = []

    if isinstance(lmstudio_res, dict) and lmstudio_res.get("available"):
        details = lmstudio_res.get("model_details")
        if isinstance(details, list) and details:
            for item in details:
                mid = str(item.get("id") or "").strip()
                if not mid:
                    continue
                discovered.append(
                    {
                        "id": f"lmstudio/{mid}",
                        "name": mid,
                        "owned_by": "LM Studio (Local)",
                        "platform": "lmstudio",
                        "provider": "lmstudio",
                        "provider_label": "LM Studio (Local)",
                        "qualified_model_id": f"lmstudio/{mid}",
                        "source": "local",
                        "execution_status": "ready",
                        "loaded": bool(item.get("loaded")),
                    }
                )
        else:
            for mid in lmstudio_res.get("models") or []:
                cleaned = str(mid).strip()
                if not cleaned:
                    continue
                discovered.append(
                    {
                        "id": f"lmstudio/{cleaned}",
                        "name": cleaned,
                        "owned_by": "LM Studio (Local)",
                        "platform": "lmstudio",
                        "provider": "lmstudio",
                        "provider_label": "LM Studio (Local)",
                        "qualified_model_id": f"lmstudio/{cleaned}",
                        "source": "local",
                        "execution_status": "ready",
                        "loaded": False,
                    }
                )

    if isinstance(ollama_res, dict) and ollama_res.get("available"):
        for mid in ollama_res.get("models") or []:
            cleaned = str(mid).strip()
            if not cleaned:
                continue
            discovered.append(
                {
                    "id": f"ollama/{cleaned}",
                    "name": cleaned,
                    "owned_by": "Local Ollama",
                    "platform": "local_ollama",
                    "provider": "ollama",
                    "provider_label": "Local Ollama",
                    "qualified_model_id": f"ollama/{cleaned}",
                    "source": "local_ollama",
                    "execution_status": "ready",
                }
            )

    _local_models_cache = discovered
    _local_models_cached_at = time.monotonic()
    return list(discovered)


def _normalize_execution_status(raw: Any, *, key_status: Optional[str] = None, enabled: bool = True) -> str:
    if not enabled:
        return "paused"
    s = str(raw or "").strip().lower().replace("_", "").replace("-", "")
    if s in ("ready", "available", "healthy"):
        base = "ready"
    elif s in ("cooldown", "ratelimited", "cooling", "throttled"):
        base = "cooldown"
    elif s in ("paused", "disabled"):
        base = "paused"
    elif s in ("invalid", "error", "unroutable", "retired", "broken", "unavailable"):
        base = "invalid"
    elif s in ("needskey", "nokey", "unconfigured"):
        base = "needs_key"
    else:
        base = "ready"

    if key_status:
        if key_status == "paused" and base == "ready":
            return "paused"
        if key_status == "cooldown" and base == "ready":
            return "cooldown"
        if key_status == "invalid" and base in ("ready", "cooldown"):
            return "invalid"
    return base


_VIRTUAL_SLOT_IDS: frozenset[str] = frozenset({"auto", "fusion", "opus", "sonnet", "haiku"})


def _is_virtual_routing_model(model_id: str) -> bool:
    low = str(model_id or "").strip().lower()
    if not low or "/" in low:
        return False
    return (
        low in _VIRTUAL_SLOT_IDS
        or low.startswith("auto:")
        or low.startswith("fusion:")
        or low.startswith("claude-")
    )


def _canonical_model_slug(model_id: str, platform: str = "") -> str:
    raw = str(model_id or "").strip().lower()
    plat = str(platform or "").strip().lower()
    if plat and plat != "auto":
        for sep in (":", "/"):
            prefix = f"{plat}{sep}"
            if raw.startswith(prefix):
                raw = raw[len(prefix):]
                break
    elif ":" in raw:
        head, tail = raw.split(":", 1)
        if head and "/" not in head and head not in ("http", "https"):
            raw = tail
    if raw.endswith(":free"):
        raw = raw[:-5]
    return raw.strip()


def _leaf_model_slug(model_id: str, platform: str = "") -> str:
    canonical = _canonical_model_slug(model_id, platform)
    return canonical.rsplit("/", 1)[-1].strip()


def _resolve_platform_from_item(item: dict[str, Any], model_id: str) -> str:
    for key in ("platform", "provider", "owned_by"):
        val = str(item.get(key) or "").strip().lower()
        if val and val not in ("freellmapi", "model router", "router", "auto router", "opensolen auto router"):
            return "google" if val in ("gemini", "google-ai", "google_ai") else val
    extracted = extract_model_platform(model_id)
    if extracted:
        return extracted
    return "auto"


@router.get("/models")
async def list_models(
    refresh: bool = Query(default=False),
    ready_only: bool = Query(default=False),
    hide_invalid: bool = Query(default=False),
):
    """
    Merge live discovered local Ollama & LM Studio chat models with enriched
    Model Router models (`GET /v1/models?provider_qualified=true` + `GET /api/models`
    + live key health/cooldowns), keeping `auto` as the default first option.

    Supports `ready_only=true|false` and `hide_invalid=true|false`.
    """
    upstream_models: list[dict[str, Any]] = []
    admin_models: list[dict[str, Any]] = []
    keys_health: dict[str, Any] = {}
    online = True
    error_detail: str | None = None

    local_task = asyncio.create_task(_discover_local_models(refresh=refresh))

    async def _fetch_v1_qualified() -> list[dict[str, Any]]:
        try:
            q_models = await router_admin_client.alist_v1_qualified_models()
            if q_models:
                return q_models
        except Exception:
            pass
        return await freellmapi_client.alist_models()

    v1_res, admin_res, keys_res = await asyncio.gather(
        _fetch_v1_qualified(),
        router_admin_client.alist_admin_models(),
        router_admin_client.aget_configured_keys_with_health(),
        return_exceptions=True,
    )

    if isinstance(v1_res, list):
        upstream_models = v1_res
    elif isinstance(v1_res, FreeLLMAPIError):
        online = False
        error_detail = str(v1_res)
    elif isinstance(v1_res, Exception):
        online = False
        error_detail = str(v1_res)

    if isinstance(admin_res, list):
        admin_models = admin_res
    if isinstance(keys_res, dict):
        keys_health = keys_res

    local_models = await local_task

    # Build per-platform key health rollup (best status wins if multiple keys exist for a platform)
    platform_status_rank = {"ready": 0, "cooldown": 1, "paused": 2, "invalid": 3}
    platform_best_status: dict[str, str] = {}
    platform_cooldown_label: dict[str, str] = {}
    platform_key_id: dict[str, int] = {}

    for k in keys_health.get("keys") or []:
        plat = str(k.get("platform") or "").strip().lower()
        c_status = str(k.get("capacity_status") or "ready")
        if not plat:
            continue
        prev = platform_best_status.get(plat)
        if prev is None or platform_status_rank.get(c_status, 9) < platform_status_rank.get(prev, 9):
            platform_best_status[plat] = c_status
            if k.get("id") is not None:
                platform_key_id[plat] = int(k["id"])
        if c_status == "cooldown" and k.get("cooldown_label") and plat not in platform_cooldown_label:
            platform_cooldown_label[plat] = str(k["cooldown_label"])

    # Index admin models by qualified id, raw id, canonical slug, leaf slug, and display name
    # so unqualified concrete /v1/models entries resolve to their true owning provider.
    admin_by_qualified: dict[str, dict[str, Any]] = {}
    admin_by_raw: dict[str, dict[str, Any]] = {}
    admin_by_canonical: dict[str, dict[str, Any]] = {}
    admin_by_leaf: dict[str, dict[str, Any]] = {}
    admin_by_name: dict[str, dict[str, Any]] = {}
    for am in admin_models:
        a_plat = str(am.get("platform") or "").strip().lower()
        if a_plat in ("gemini", "google-ai", "google_ai"):
            a_plat = "google"
        a_mid = str(am.get("modelId") or am.get("model_id") or am.get("id") or "").strip()
        if a_plat and a_mid:
            admin_by_qualified[f"{a_plat}/{a_mid}".lower()] = am
        if a_mid:
            low_mid = a_mid.lower()
            if low_mid not in admin_by_raw:
                admin_by_raw[low_mid] = am
            c_slug = _canonical_model_slug(a_mid, a_plat)
            if c_slug and c_slug not in admin_by_canonical:
                admin_by_canonical[c_slug] = am
            l_slug = _leaf_model_slug(a_mid, a_plat)
            if l_slug and l_slug not in admin_by_leaf:
                admin_by_leaf[l_slug] = am
        a_name = str(am.get("displayName") or am.get("display_name") or "").strip().lower()
        if a_name and a_name not in admin_by_name:
            admin_by_name[a_name] = am

    seen = {"auto"}
    ordered: list[dict[str, Any]] = [dict(DEFAULT_AUTO_MODEL)]

    for local_model in local_models:
        model_id = local_model.get("id")
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        ordered.append(local_model)

    for model in upstream_models:
        model_id = str(model.get("id") or "").strip()
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)

        is_virtual = _is_virtual_routing_model(model_id)
        plat = "auto" if is_virtual else _resolve_platform_from_item(model, model_id)
        raw_mid = model_id.split("/", 1)[1] if "/" in model_id and model_id.lower().startswith(f"{plat}/") else model_id
        qualified_id = model_id if "/" in model_id else (f"{plat}/{model_id}" if plat != "auto" else model_id)
        model_name_low = str(model.get("name") or "").strip().lower()
        admin_match = (
            admin_by_qualified.get(qualified_id.lower())
            or admin_by_raw.get(raw_mid.lower())
            or admin_by_canonical.get(_canonical_model_slug(model_id, plat))
            or admin_by_leaf.get(_leaf_model_slug(model_id, plat))
            or (admin_by_name.get(model_name_low) if model_name_low else None)
            or {}
        )
        if plat == "auto" and not is_virtual:
            admin_plat = str(admin_match.get("platform") or "").strip().lower()
            if admin_plat and admin_plat not in ("auto", "freellmapi", "router"):
                plat = "google" if admin_plat in ("gemini", "google-ai", "google_ai") else admin_plat
                qualified_id = f"{plat}/{raw_mid}"

        router_model_id: Optional[int] = None
        if isinstance(admin_match.get("id"), int):
            router_model_id = admin_match["id"]
        elif isinstance(model.get("router_model_id"), int):
            router_model_id = model["router_model_id"]

        enabled_flag = admin_match.get("enabled", True) is not False
        raw_exec = (
            model.get("execution_status")
            or model.get("executionStatus")
            or ("invalid" if model.get("available") is False else None)
            or admin_match.get("execution_status")
            or admin_match.get("executionStatus")
        )
        key_status = platform_best_status.get(plat)
        if (
            plat == "ollama"
            and plat not in platform_best_status
            and isinstance(keys_res, dict)
            and "keys" in keys_res
        ):
            exec_status = "needs_key"
        else:
            exec_status = _normalize_execution_status(raw_exec, key_status=key_status, enabled=enabled_flag)

        display_name = str(
            model.get("name")
            or admin_match.get("displayName")
            or admin_match.get("display_name")
            or raw_mid
        ).strip()

        raw_owned = str(model.get("owned_by") or "").strip()
        is_generic_raw_owner = (
            not raw_owned
            or raw_owned.lower()
            in ("freellmapi", "model router", "router", "auto", "auto router", "opensolen auto router")
        )
        effective_owned = (
            format_provider_label(plat)
            if (is_generic_raw_owner and (bool(admin_match) or plat == "auto"))
            else (raw_owned or format_provider_label(plat))
        )

        source = str(model.get("source") or admin_match.get("source") or "router").strip() or "router"
        ordered.append(
            {
                "id": model_id,
                "name": display_name,
                "owned_by": effective_owned,
                "platform": plat,
                "provider": plat,
                "provider_label": format_provider_label(plat),
                "qualified_model_id": qualified_id,
                "source": source,
                "execution_status": exec_status,
                "router_model_id": router_model_id,
                "key_id": platform_key_id.get(plat),
                "cooldown_label": platform_cooldown_label.get(plat) if exec_status == "cooldown" else None,
            }
        )

    # Also include any admin models that were disabled/invalid/cooling and omitted from /v1/models
    for am in admin_models:
        a_plat = str(am.get("platform") or "").strip().lower()
        a_mid = str(am.get("modelId") or am.get("model_id") or "").strip()
        if not a_plat or not a_mid:
            continue
        qualified_id = f"{a_plat}/{a_mid}"
        if qualified_id in seen or a_mid in seen:
            continue
        if a_plat not in platform_best_status:
            continue
        seen.add(qualified_id)
        enabled_flag = am.get("enabled", True) is not False
        key_status = platform_best_status.get(a_plat)
        exec_status = _normalize_execution_status(
            am.get("execution_status") or am.get("executionStatus") or am.get("probeStatus"),
            key_status=key_status,
            enabled=enabled_flag,
        )
        ordered.append(
            {
                "id": qualified_id,
                "name": str(am.get("displayName") or am.get("display_name") or a_mid).strip(),
                "owned_by": format_provider_label(a_plat),
                "platform": a_plat,
                "provider": a_plat,
                "provider_label": format_provider_label(a_plat),
                "qualified_model_id": qualified_id,
                "source": str(am.get("source") or "router"),
                "execution_status": exec_status,
                "router_model_id": am.get("id") if isinstance(am.get("id"), int) else None,
                "key_id": platform_key_id.get(a_plat),
                "cooldown_label": platform_cooldown_label.get(a_plat) if exec_status == "cooldown" else None,
            }
        )

    # Deduplicate generic unqualified catalog aliases (platform='auto' or generic
    # router-owned unqualified IDs like 'openai/gpt-oss-120b' without a provider prefix)
    # whenever a real provider-qualified entry already owns that canonical model slug.
    _GENERIC_OWNERS = {"", "auto", "freellmapi", "model router", "router", "auto router", "opensolen auto router"}

    def _is_generic_alias(entry: dict[str, Any]) -> bool:
        mid = str(entry.get("id") or "").strip()
        if _is_virtual_routing_model(mid):
            return False
        plat_val = str(entry.get("platform") or "auto").strip().lower()
        if plat_val == "auto":
            return True
        owned_val = str(entry.get("owned_by") or "").strip().lower()
        if owned_val in _GENERIC_OWNERS and ":" not in mid:
            return True
        return False

    # Restrict AUTO ROUTING strictly to true virtual routing targets: drop any
    # unresolved concrete model that still has platform='auto' or generic router
    # ownership (and deduplicate any generic alias already owned by a real provider).
    real_provider_slugs: set[str] = set()
    for m in ordered:
        mid_str = str(m.get("id") or "")
        if _is_virtual_routing_model(mid_str) or _is_generic_alias(m):
            continue
        plat_str = str(m.get("platform") or "")
        real_provider_slugs.add(_canonical_model_slug(mid_str, plat_str))
        real_provider_slugs.add(_leaf_model_slug(mid_str, plat_str))
    ordered = [
        m
        for m in ordered
        if _is_virtual_routing_model(str(m.get("id") or ""))
        or (
            str(m.get("platform") or "").strip().lower() != "auto"
            and not (
                _is_generic_alias(m)
                and (
                    _canonical_model_slug(str(m.get("id") or ""), "auto") in real_provider_slugs
                    or _leaf_model_slug(str(m.get("id") or ""), "auto") in real_provider_slugs
                )
            )
        )
    ]

    concrete_models = [m for m in ordered if not _is_virtual_routing_model(str(m.get("id") or ""))]
    ready_count = sum(1 for m in concrete_models if m.get("execution_status") == "ready")
    cooling_count = int(keys_health.get("cooldown_count") or 0) or sum(
        1 for m in concrete_models if m.get("execution_status") == "cooldown"
    )
    invalid_count = sum(1 for m in concrete_models if m.get("execution_status") in ("invalid", "needs_key"))

    # Active-use early recovery: if ready models drop to 0 while cooled-down keys exist,
    # trigger a lightweight rate-limited cooldown probe in the background.
    if ready_count == 0 and cooling_count > 0:
        asyncio.create_task(router_admin_client.maybe_trigger_early_recovery(reason="zero_ready_models"))

    filtered = ordered
    if hide_invalid:
        filtered = [
            m for m in filtered
            if m.get("id") == "auto" or m.get("execution_status") not in ("invalid", "needs_key")
        ]
    if ready_only:
        filtered = [
            m for m in filtered
            if m.get("id") == "auto" or m.get("execution_status") == "ready"
        ]

    return {
        "default": "auto",
        "online": online or bool(local_models),
        "error": error_detail,
        "ready_count": ready_count,
        "cooling_count": cooling_count,
        "invalid_count": invalid_count,
        "models": filtered,
    }


@router.patch("/models/{model_db_id}")
async def update_router_model(model_db_id: int, body: UpdateModelRequest):
    """One-click Mute / Disable (or re-enable) a retired or broken model in the Model Router."""
    try:
        return await router_admin_client.aupdate_model(model_db_id, enabled=body.enabled)
    except RouterAdminError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
