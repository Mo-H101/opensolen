from fastapi import APIRouter

from app.services.llm.freellmapi_client import (
    FreeLLMAPIError,
    freellmapi_client,
)

router = APIRouter(prefix="/api", tags=["models"])

DEFAULT_AUTO_MODEL = {
    "id": "auto",
    "owned_by": "freellmapi",
}


@router.get("/models")
async def list_models():
    """
    Proxy FreeLLMAPI /v1/models with `auto` always present as the default
    first option. Degrades gracefully when FreeLLMAPI is offline.
    """
    upstream_models: list[dict] = []
    online = True
    error_detail: str | None = None

    try:
        upstream_models = await freellmapi_client.alist_models()
    except FreeLLMAPIError as exc:
        online = False
        error_detail = str(exc)

    seen = {"auto"}
    ordered = [DEFAULT_AUTO_MODEL]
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
        "online": online,
        "error": error_detail,
        "models": ordered,
    }
