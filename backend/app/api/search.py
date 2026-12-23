import asyncio
from typing import Optional

from fastapi import APIRouter, Query

from app.services.search import search_messages

router = APIRouter(prefix="/api/search", tags=["search"])


@router.get("/messages")
async def search_messages_endpoint(
    q: str = Query(default="", max_length=500, description="Full-text search query"),
    limit: int = Query(default=20, ge=1, le=100),
    notebook_id: Optional[int] = Query(default=None),
):
    results = await asyncio.to_thread(
        search_messages,
        q,
        limit=limit,
        notebook_id=notebook_id,
    )
    return {
        "query": q,
        "count": len(results),
        "results": results,
    }
