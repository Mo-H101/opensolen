"""
REST API for OpenSolen Phase 6 Background & Scheduled Tasks.
"""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.services.mcp.policy import approval_broker
from app.services.notebooks import get_notebook
from app.services.tasks.repository import (
    create_task,
    delete_task,
    get_task,
    list_task_runs,
    list_tasks,
    update_task,
)
from app.services.tasks.runner import task_runner
from app.services.tasks.scheduler import task_scheduler, validate_schedule

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


class CreateTaskRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    prompt: str = Field(..., min_length=1, max_length=32000)
    notebook_id: Optional[int] = None
    model: str = Field(default="auto", max_length=120)
    agent_mode: bool = True
    schedule_type: str = Field(default="once", max_length=32)
    schedule_expr: Optional[str] = Field(default=None, max_length=120)
    enabled: bool = True
    run_immediately: bool = True


class UpdateTaskRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    prompt: Optional[str] = Field(default=None, min_length=1, max_length=32000)
    notebook_id: Optional[int] = None
    clear_notebook: bool = False
    model: Optional[str] = Field(default=None, max_length=120)
    agent_mode: Optional[bool] = None
    schedule_type: Optional[str] = Field(default=None, max_length=32)
    schedule_expr: Optional[str] = Field(default=None, max_length=120)
    enabled: Optional[bool] = None


@router.get("")
async def get_tasks():
    return {"tasks": list_tasks()}


@router.get("/pending-approvals")
async def get_task_pending_approvals(
    conversation_id: Optional[str] = Query(default=None),
    include_chat: bool = Query(default=False),
):
    if conversation_id:
        all_pending = approval_broker.list_pending(task_only=False)
        return {
            "approvals": [
                item for item in all_pending if item.get("conversation_id") == conversation_id
            ]
        }
    return {"approvals": approval_broker.list_pending(task_only=not include_chat)}


@router.post("")
async def create_task_endpoint(body: CreateTaskRequest):
    try:
        stype, sexpr = validate_schedule(body.schedule_type, body.schedule_expr)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if body.notebook_id is not None and get_notebook(body.notebook_id) is None:
        raise HTTPException(status_code=404, detail="Target notebook not found.")

    initial_status = "idle" if body.enabled else "paused"
    task = create_task(
        title=body.title,
        prompt=body.prompt,
        notebook_id=body.notebook_id,
        model=body.model,
        agent_mode=body.agent_mode,
        schedule_type=stype,
        schedule_expr=sexpr,
        enabled=body.enabled,
        status=initial_status,
    )

    if stype in ("interval", "cron"):
        task_scheduler.sync_task(task)
        task = get_task(task["id"]) or task

    launched_run = None
    if stype == "once" and body.run_immediately and body.enabled:
        launched_run = task_runner.run_task(task["id"])
        task = get_task(task["id"]) or task

    return {"task": task, "run": launched_run}


@router.patch("/{task_id}")
async def update_task_endpoint(task_id: str, body: UpdateTaskRequest):
    existing = get_task(task_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Task not found.")

    next_stype = (
        body.schedule_type if body.schedule_type is not None else existing["schedule_type"]
    )
    next_sexpr = (
        body.schedule_expr
        if body.schedule_expr is not None
        else (None if next_stype == "once" else existing.get("schedule_expr"))
    )
    try:
        validated_stype, validated_sexpr = validate_schedule(next_stype, next_sexpr)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if body.notebook_id is not None and get_notebook(body.notebook_id) is None:
        raise HTTPException(status_code=404, detail="Target notebook not found.")

    kwargs: dict = {}
    if body.title is not None:
        kwargs["title"] = body.title
    if body.prompt is not None:
        kwargs["prompt"] = body.prompt
    if body.clear_notebook:
        kwargs["notebook_id"] = None
    elif body.notebook_id is not None:
        kwargs["notebook_id"] = body.notebook_id
    if body.model is not None:
        kwargs["model"] = body.model
    if body.agent_mode is not None:
        kwargs["agent_mode"] = body.agent_mode
    if body.schedule_type is not None or body.schedule_expr is not None:
        kwargs["schedule_type"] = validated_stype
        kwargs["schedule_expr"] = validated_sexpr
    if body.enabled is not None:
        kwargs["enabled"] = body.enabled
        if not task_runner.is_running(task_id):
            if not body.enabled:
                kwargs["status"] = "paused"
            elif existing["status"] == "paused":
                kwargs["status"] = "idle"

    updated = update_task(task_id, **kwargs)
    if updated is None:
        raise HTTPException(status_code=404, detail="Task not found.")

    task_scheduler.sync_task(updated)
    refreshed = get_task(task_id) or updated
    return {"task": refreshed}


@router.delete("/{task_id}")
async def delete_task_endpoint(task_id: str):
    existing = get_task(task_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Task not found.")

    if task_runner.is_running(task_id):
        await task_runner.cancel_task(task_id)
    task_scheduler.remove_task(task_id)
    deleted = delete_task(task_id)
    return {"deleted": deleted, "task_id": task_id}


@router.post("/{task_id}/run")
async def run_task_endpoint(task_id: str):
    existing = get_task(task_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    try:
        run = task_runner.run_task(task_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    task = get_task(task_id) or existing
    return {"task": task, "run": run}


@router.post("/{task_id}/cancel")
async def cancel_task_endpoint(task_id: str):
    existing = get_task(task_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    cancelled = await task_runner.cancel_task(task_id)
    task = get_task(task_id) or existing
    return {"cancelled": cancelled, "task": task}


@router.get("/{task_id}/runs")
async def get_task_runs_endpoint(
    task_id: str,
    limit: int = Query(default=30, ge=1, le=200),
):
    existing = get_task(task_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    return {"runs": list_task_runs(task_id, limit=limit)}
