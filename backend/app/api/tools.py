"""
REST API for managing configured MCP v2 connectors and resolving pending
human-in-the-loop tool approvals.

Security rule: Never accept or modify arbitrary stdio commands/args from UI
requests. Server definitions live exclusively in `backend/mcp_servers.json`.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.services.mcp.manager import mcp_manager
from app.services.mcp.policy import approval_broker

router = APIRouter(prefix="/api/tools", tags=["tools"])


class ToggleServerRequest(BaseModel):
    enabled: bool


class ApprovalDecisionRequest(BaseModel):
    approved: bool


class ApproveToolPinRequest(BaseModel):
    server_id: str
    tool_name: str


@router.get("/servers")
async def list_tool_servers():
    return {"servers": mcp_manager.list_servers()}


@router.get("/pins/quarantined")
async def list_quarantined_tool_pins():
    return {"quarantined": mcp_manager.list_quarantined_tools()}


@router.post("/pins/approve")
async def approve_mcp_tool_pin(body: ApproveToolPinRequest):
    try:
        pin = mcp_manager.approve_mcp_tool_pin(body.server_id, body.tool_name)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"approved": True, "pin": pin}


@router.post("/servers/{server_id}/toggle")
async def toggle_tool_server(server_id: str, body: ToggleServerRequest):
    try:
        server = await mcp_manager.toggle_server(server_id, body.enabled)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"MCP server '{server_id}' not found.")
    return {"server": server}


@router.post("/servers/{server_id}/reconnect")
async def reconnect_tool_server(server_id: str):
    try:
        server = await mcp_manager.reconnect_server(server_id)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"MCP server '{server_id}' not found.")
    return {"server": server}


@router.post("/approvals/{approval_id}")
async def resolve_tool_approval(approval_id: str, body: ApprovalDecisionRequest):
    resolved = approval_broker.resolve(approval_id, body.approved)
    if not resolved:
        raise HTTPException(
            status_code=404,
            detail="Approval request not found or already expired.",
        )
    return {
        "approval_id": approval_id,
        "approved": body.approved,
        "resolved": True,
    }
