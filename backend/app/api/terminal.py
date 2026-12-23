"""
Read-only Terminal Isolation Status REST API for OpenSolen v1.9.

Protected automatically by `AuthGateMiddleware` like all `/api/*` endpoints.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.services.terminal_tool import get_terminal_isolation_status

router = APIRouter(prefix="/api/terminal", tags=["terminal"])


@router.get("/status")
async def terminal_isolation_status(refresh: bool = False):
    """Return configured & effective terminal isolation status (TTL-cached)."""
    return await get_terminal_isolation_status(force_refresh=refresh)
