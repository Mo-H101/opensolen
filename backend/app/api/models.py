import asyncio
import time
from typing import Any

from fastapi import APIRouter, Query

from app.services.llm.freellmapi_client import (
    FreeLLMAPIError,
    freellmapi_client,
)
from app.services.onboarding import probe_lmstudio, probe_ollama

router = APIRouter(prefix="/api", tags=["models"])

DEFAULT_AUTO_MODEL = {
    "id": "auto",
    "owned_by": "freellmapi",
}

_LOCAL_MODELS_CACHE_TTL_SECONDS = 15.0
_local_models_cache: list[dict[str, Any]] = []
_local_models_cached_at: float = 0.0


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
                        "provider": "lmstudio",
                        "provider_label": "LM Studio (Local)",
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
                        "provider": "lmstudio",
                        "provider_label": "LM Studio (Local)",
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
                    "owned_by": "Ollama (Local)",
                    "provider": "ollama",
                    "provider_label": "Ollama (Local)",
                }
            )

    _local_models_cache = discovered
    _local_models_cached_at = time.monotonic()
    return list(discovered)


@router.get("/models")
async def list_models(refresh: bool = Query(default=False)):
    """
    Merge live discovered local Ollama & LM Studio chat models with FreeLLMAPI
    /v1/models, keeping `auto` as the default first option. Degrades gracefully
    when FreeLLMAPI is offline.
    """
    upstream_models: list[dict[str, Any]] = []
    online = True
    error_detail: str | None = None

    local_task = asyncio.create_task(_discover_local_models(refresh=refresh))
    try:
        upstream_models = await freellmapi_client.alist_models()
    except FreeLLMAPIError as exc:
        online = False
        error_detail = str(exc)

    local_models = await local_task

    seen = {"auto"}
    ordered: list[dict[str, Any]] = [DEFAULT_AUTO_MODEL]

    for local_model in local_models:
        model_id = local_model.get("id")
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        ordered.append(local_model)

    for model in upstream_models:
        model_id = model.get("id")
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        ordered.append(
            {
                "id": model_id,
                "owned_by": model.get("owned_by", "freellmapi"),
            }
        )

    return {
        "default": "auto",
        "online": online or bool(local_models),
        "error": error_detail,
        "models": ordered,
    }
