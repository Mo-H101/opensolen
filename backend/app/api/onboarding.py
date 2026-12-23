"""
Authenticated First-Run Onboarding REST API (Milestone 4.1 / SPEC_02).

Routes:
- GET  /api/onboarding/status       — Current onboarding completion & auto-bound model status
- GET  /api/onboarding/probes       — Parallel 1,500 ms host probes (Ollama, LM Studio, Docker, WSL2, Tailscale)
- POST /api/onboarding/validate-key — Prefix auto-detection, live validation, OpenRouter :free policy probe & privacy disclosure
- POST /api/onboarding/complete     — Persist keys to DPAPI vault, prefs to settings.json, auto-bind default + quick model
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Body
from pydantic import BaseModel

from app.services.onboarding import (
    complete_onboarding,
    get_onboarding_status,
    run_host_probes,
    validate_provider_key,
)

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])


class ValidateKeyRequest(BaseModel):
    api_key: str
    provider: Optional[str] = None
    base_url: Optional[str] = None


@router.get("/status")
async def onboarding_status():
    """Return onboarding completion state, active defaults, and configured providers."""
    return get_onboarding_status()


@router.get("/probes")
async def onboarding_probes():
    """Run all 5 Step 0 host probes concurrently with strict 1,500 ms per-probe timeouts."""
    return await run_host_probes()


@router.post("/validate-key")
async def onboarding_validate_key(body: ValidateKeyRequest):
    """Auto-detect provider from key prefix, validate via live endpoint, and return privacy disclosure."""
    return await validate_provider_key(
        api_key=body.api_key,
        provider=body.provider,
        base_url=body.base_url,
    )


@router.post("/complete")
async def onboarding_complete(payload: dict[str, Any] = Body(default_factory=dict)):
    """Complete onboarding, persist secrets to DPAPI vault, save settings.json, and auto-bind default + Quick Model."""
    return await complete_onboarding(payload)
