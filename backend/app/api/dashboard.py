"""
Read-only REST API endpoint for OpenSolen's v1.5 Interactive Home Dashboard.
"""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.services.dashboard import get_dashboard_summary

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/summary")
async def dashboard_summary(
    refresh: bool = Query(
        default=False,
        description="Bypass the short router health probe cache when true.",
    ),
):
    return await get_dashboard_summary(force_refresh=refresh)
