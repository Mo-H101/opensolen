"""
Unified OpenSolen Providers, Keys, Cooldown Recovery & Directory REST API.

Wraps the embedded local Model Router's `/api/*` admin endpoints cleanly behind
OpenSolen language (never exposing upstream branding or internal port details):

- GET    /api/providers/keys               — All configured keys joined with health & 4-state capacity
- POST   /api/providers/keys               — Add a new key (rejects retired 'sambanova')
- PATCH  /api/providers/keys/{key_id}      — Non-destructive Pause / Enable (or label update)
- DELETE /api/providers/keys/{key_id}      — Permanently remove an invalid/unwanted key
- POST   /api/providers/keys/{key_id}/check — Check availability / test a specific key
- PATCH  /api/providers/platform/{platform} — Pause / Enable all keys for a provider platform
- GET    /api/providers/directory          — Full searchable 122-platform directory hydrated with live counts
- POST   /api/providers/check-availability — One-click "Check Availability Now" for all keys
- POST   /api/providers/reset-cooldown     — One-click "Reset Cooldown" clearing active penalties
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services.llm.platform_directory import VALID_PLATFORM_IDS
from app.services.llm.router_admin_client import RouterAdminError, router_admin_client

router = APIRouter(prefix="/api/providers", tags=["providers"])


class AddProviderKeyRequest(BaseModel):
    platform: str
    key: Optional[str] = None
    label: Optional[str] = None
    base_url: Optional[str] = None


class UpdateProviderKeyRequest(BaseModel):
    enabled: Optional[bool] = None
    label: Optional[str] = None


class TogglePlatformKeysRequest(BaseModel):
    enabled: bool


@router.get("/keys")
async def list_configured_provider_keys():
    """Return every configured key (never capped) joined with live health & 4-state capacity."""
    try:
        return await router_admin_client.aget_configured_keys_with_health()
    except RouterAdminError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/keys")
async def add_provider_key(body: AddProviderKeyRequest):
    """Add a provider API key to the local Model Router."""
    slug = body.platform.strip().lower()
    if slug == "sambanova" or slug not in VALID_PLATFORM_IDS:
        raise HTTPException(
            status_code=400,
            detail=f"Provider '{body.platform}' is not supported.",
        )
    try:
        result = await router_admin_client.aadd_key(
            platform=slug,
            key=body.key,
            label=body.label,
            base_url=body.base_url,
        )
        return result
    except RouterAdminError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.patch("/keys/{key_id}")
async def update_provider_key(key_id: int, body: UpdateProviderKeyRequest):
    """Non-destructively pause/enable or rename a configured key without deleting it."""
    if body.enabled is None and body.label is None:
        raise HTTPException(status_code=400, detail="Provide 'enabled' or 'label' to update.")
    try:
        return await router_admin_client.aupdate_key(
            key_id,
            enabled=body.enabled,
            label=body.label,
        )
    except RouterAdminError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.delete("/keys/{key_id}")
async def delete_provider_key(key_id: int):
    """Permanently remove an invalid or unwanted provider key."""
    try:
        return await router_admin_client.adelete_key(key_id)
    except RouterAdminError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/keys/{key_id}/check")
async def check_single_provider_key(key_id: int):
    """Run an immediate availability & health check on a single configured key."""
    try:
        return await router_admin_client.acheck_key_health(key_id)
    except RouterAdminError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.patch("/platform/{platform}")
async def toggle_platform_keys(platform: str, body: TogglePlatformKeysRequest):
    """Non-destructively pause or enable all configured keys for a provider platform."""
    try:
        return await router_admin_client.aupdate_platform_keys(
            platform,
            enabled=body.enabled,
        )
    except RouterAdminError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/directory")
async def get_provider_directory():
    """Return the searchable 122-platform directory hydrated with live runtime counts."""
    try:
        return await router_admin_client.aget_platform_directory()
    except RouterAdminError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/check-availability")
async def check_all_providers_availability():
    """One-click 'Check Availability Now' across all configured keys."""
    try:
        await router_admin_client.acheck_all_health()
        refreshed = await router_admin_client.aget_configured_keys_with_health()
        return {"ok": True, **refreshed}
    except RouterAdminError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("/reset-cooldown")
async def reset_all_provider_cooldowns():
    """One-click 'Reset Cooldown' clearing active router penalties and cooldowns."""
    try:
        result = await router_admin_client.areset_cooldowns()
        return {"ok": True, "result": result}
    except RouterAdminError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
