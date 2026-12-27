"""
Authenticated Settings, Diagnostics, Test Search & About REST API (Milestone 4.1 / SPEC_02).

Routes:
- GET   /api/settings             — Read 8-tab preferences + strictly masked secret statuses
- PATCH /api/settings             — Save non-secret prefs to settings.json, route secrets to DPAPI vault
- GET   /api/settings/diagnostics — Redacted diagnostic bundle via SecretRedactor
- POST  /api/settings/test-search — Probe DuckDuckGo / You / SearXNG (403/HTML detection) / Tavily / Brave
- GET   /api/about                — Version, Apache-2.0 license, zero telemetry, catalog sync & pack model cards
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel

from app.services.settings_store import (
    build_about_payload,
    build_diagnostics_bundle,
    check_for_release_update,
    settings_store,
    test_search_provider,
)

router = APIRouter(tags=["settings"])


class TestSearchRequest(BaseModel):
    provider: str = "duckduckgo"
    query: str = "OpenSolen local AI assistant"
    searxng_url: Optional[str] = None
    api_key: Optional[str] = None


class ImportKeysRequest(BaseModel):
    content: str
    dry_run: bool = False


@router.get("/api/settings")
async def get_settings_endpoint():
    """Return user preferences with strictly masked secret statuses."""
    return settings_store.get_settings()


@router.patch("/api/settings")
async def patch_settings_endpoint(payload: dict[str, Any] = Body(...)):
    """Persist non-secret settings to settings.json and route secrets exclusively to DPAPI secrets.vault."""
    try:
        return await settings_store.patch_settings(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/settings/import-keys")
async def import_keys_endpoint(body: ImportKeysRequest):
    """Bulk-import provider API keys from .json, .env, or multi-line text into DPAPI vault and Model Router."""
    try:
        return settings_store.import_bulk_keys(body.content, dry_run=body.dry_run)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/settings/diagnostics")
async def get_diagnostics_endpoint():
    """Return a SecretRedactor-scrubbed diagnostic bundle for troubleshooting."""
    return await build_diagnostics_bundle()


@router.post("/api/settings/test-search")
async def test_search_endpoint(body: TestSearchRequest):
    """Probe the selected web search provider with SearXNG JSON 403/HTML detection."""
    try:
        return await test_search_provider(
            provider=body.provider,
            query=body.query,
            searxng_url=body.searxng_url,
            api_key=body.api_key,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/about")
async def get_about_endpoint():
    """Return app version, license, creator, support links, zero-telemetry status, and pack model cards."""
    return build_about_payload()


@router.get("/api/updates/check")
async def check_updates_endpoint(current_version: Optional[str] = None):
    """Check GitHub Releases latest.json with zero user IDs or telemetry."""
    return await check_for_release_update(current_version=current_version)
