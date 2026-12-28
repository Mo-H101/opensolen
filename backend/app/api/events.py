"""
Lightweight `/api/events` SSE endpoint for out-of-band notifications
(e.g. `title_updated`, `memory_captured`) decoupled from `/api/chat/stream`.
"""

from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.services.chat.post_turn_worker import event_broadcaster

router = APIRouter(prefix="/api", tags=["events"])

_EVENTS_SSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}

KEEPALIVE_INTERVAL_SECONDS = 25.0


@router.get("/events")
async def global_events_stream(request: Request) -> StreamingResponse:
    async def _gen() -> AsyncIterator[str]:
        yield ": connected\n\n"
        with event_broadcaster.subscribe_queue() as queue:
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.wait_for(
                            queue.get(),
                            timeout=KEEPALIVE_INTERVAL_SECONDS,
                        )
                        event_type = str(event.get("type") or "message")
                        payload = json.dumps(event, ensure_ascii=False)
                        yield f"event: {event_type}\ndata: {payload}\n\n"
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
            except asyncio.CancelledError:
                return

    return StreamingResponse(
        _gen(),
        media_type="text/event-stream",
        headers=_EVENTS_SSE_HEADERS,
    )
