"""
Live Playwright Browser REST & SSE API endpoints (Task P).

Endpoints:
- GET  /api/browser/state?conversation_id=...
- GET  /api/browser/stream?conversation_id=...
- POST /api/browser/control
- POST /api/browser/input
- POST /api/browser/close
- POST /api/browser/register-cdp
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.services.browser_live import browser_live_broker

router = APIRouter(prefix="/api/browser", tags=["browser-live"])


class BrowserControlRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=200)
    mode: Literal["user", "agent"]


class BrowserInputRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=200)
    action: Literal["navigate", "back", "forward", "reload", "click", "type", "key", "scroll"]
    url: Optional[str] = None
    x_ratio: Optional[float] = None
    y_ratio: Optional[float] = None
    text: Optional[str] = None
    submit: Optional[bool] = False
    key: Optional[str] = None
    delta_x: Optional[int] = 0
    delta_y: Optional[int] = 320
    standalone: Optional[bool] = False


class BrowserCloseRequest(BaseModel):
    conversation_id: str = Field(..., min_length=1, max_length=200)


class BrowserRegisterCdpRequest(BaseModel):
    cdp_url: str = Field(..., min_length=1, max_length=256)


def _format_sse(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


@router.get("/state")
async def get_browser_state(
    conversation_id: str = Query(..., min_length=1, max_length=200),
) -> dict[str, Any]:
    return browser_live_broker.get_state(conversation_id, include_frame=True)


@router.get("/stream")
async def stream_browser_events(
    request: Request,
    conversation_id: str = Query(..., min_length=1, max_length=200),
):
    queue = browser_live_broker.subscribe(conversation_id)

    async def event_generator():
        try:
            initial = browser_live_broker.get_state(conversation_id, include_frame=True)
            yield _format_sse("frame" if initial.get("active") else "control", initial)

            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    event_name = str(item.get("event") or "frame")
                    data = item.get("data") if isinstance(item.get("data"), dict) else {}
                    yield _format_sse(event_name, data)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        except asyncio.CancelledError:
            return
        finally:
            browser_live_broker.unsubscribe(conversation_id, queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post("/control")
async def set_browser_control(body: BrowserControlRequest) -> dict[str, Any]:
    try:
        state = await browser_live_broker.set_control_mode(
            body.conversation_id,
            body.mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "state": state}


@router.post("/input")
async def send_browser_input(body: BrowserInputRequest) -> dict[str, Any]:
    try:
        result = await browser_live_broker.handle_user_input(
            body.conversation_id,
            body.model_dump(exclude_none=True),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return result


@router.post("/close")
async def close_browser_live(body: BrowserCloseRequest) -> dict[str, Any]:
    state = browser_live_broker.close_session(body.conversation_id)
    return {"ok": True, "state": state}


@router.post("/register-cdp")
async def register_browser_cdp(body: BrowserRegisterCdpRequest) -> dict[str, Any]:
    try:
        return await browser_live_broker.register_cdp_endpoint(body.cdp_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
