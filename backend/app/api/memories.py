r"""
Direct REST CRUD endpoints over the Native Markdown Memory Engine
(`<app_data_dir>/memories/`) plus native memory status / sync and assistant personas listing.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.core.config import settings
from app.services.memory_engine.service import memory_engine
from app.services.memory_engine.storage import resolve_safe_memory_path
from app.services.memory_engine.tools import NATIVE_MEMORY_TOOL_NAMES
from app.services.profiles import get_all_profiles

router = APIRouter(prefix="/api", tags=["memories"])


class SaveNoteRequest(BaseModel):
    content: str = Field(default="", max_length=2_000_000)


def _memory_root() -> Path:
    root = settings.memories_path
    root.mkdir(parents=True, exist_ok=True)
    return root.resolve()


def _resolve_note_path(note_path: str) -> tuple[Path, str]:
    """
    Strictly validate and resolve `note_path` inside `MEMORIES_DIR`.
    Rejects `..`, absolute/UNC/drive paths, null bytes, control chars,
    colons (Windows ADS), reserved Windows device names, symlink escapes,
    and non-`.md` files.
    """
    try:
        return resolve_safe_memory_path(_memory_root(), note_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/assistants")
async def list_assistants():
    return {"assistants": get_all_profiles()}


@router.get("/memories/status")
async def memories_status():
    note_count = await asyncio.to_thread(memory_engine.count_markdown_files_sync)
    return {
        "connected": True,
        "engine": "native",
        "url": "native://memory_engine",
        "tool_count": len(NATIVE_MEMORY_TOOL_NAMES),
        "note_count": note_count,
    }


@router.post("/memories/reconnect")
async def memories_reconnect():
    sync_stats = await memory_engine.sync_now()
    note_count = await asyncio.to_thread(memory_engine.count_markdown_files_sync)
    return {
        "connected": True,
        "engine": "native",
        "url": "native://memory_engine",
        "tool_count": len(NATIVE_MEMORY_TOOL_NAMES),
        "note_count": note_count,
        "sync": {
            "indexed": sync_stats["indexed"],
            "skipped": sync_stats["skipped"],
            "deleted": sync_stats["deleted"],
            "resolved_links": sync_stats["resolved_links"],
        },
    }


@router.get("/memories")
async def list_memories(q: Optional[str] = Query(default=None, max_length=200)):
    notes = await asyncio.to_thread(memory_engine.list_notes_sync, q)
    return {"notes": notes}


# ---------------------------------------------------------------------------
# Task Q: Dual-Track Cross-Chat Memory & Personal Intelligence Endpoints
# (Registered BEFORE `{note_path:path}` catch-all routes)
# ---------------------------------------------------------------------------


class CreatePersonalFactRequest(BaseModel):
    statement: str = Field(..., min_length=1, max_length=600)
    category: str = Field(default="identity", max_length=40)
    entity_key: str = Field(default="", max_length=64)
    scope: str = Field(default="global", max_length=20)
    workspace_id: Optional[str] = Field(default=None, max_length=260)
    is_pinned: bool = False
    importance: float = Field(default=0.7, ge=0.0, le=1.0)


class UpdatePersonalFactRequest(BaseModel):
    statement: Optional[str] = Field(default=None, min_length=1, max_length=600)
    category: Optional[str] = Field(default=None, max_length=40)
    entity_key: Optional[str] = Field(default=None, max_length=64)
    scope: Optional[str] = Field(default=None, max_length=20)
    is_pinned: Optional[bool] = None
    importance: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class CreatePersonalDirectiveRequest(BaseModel):
    rule: str = Field(..., min_length=1, max_length=400)
    target_persona: str = Field(default="global", max_length=40)
    dimension: str = Field(default="workflow", max_length=40)
    trigger_condition: str = Field(default="", max_length=200)
    signal_type: str = Field(default="explicit_request", max_length=32)


class UpdatePersonalDirectiveRequest(BaseModel):
    rule: Optional[str] = Field(default=None, min_length=1, max_length=400)
    target_persona: Optional[str] = Field(default=None, max_length=40)
    dimension: Optional[str] = Field(default=None, max_length=40)
    trigger_condition: Optional[str] = Field(default=None, max_length=200)
    status: Optional[str] = Field(default=None, max_length=32)


@router.get("/memories/personal")
async def get_personal_memories_endpoint(
    q: Optional[str] = Query(default=None, max_length=200),
    category: Optional[str] = Query(default=None, max_length=40),
    scope: Optional[str] = Query(default=None, max_length=20),
    workspace_id: Optional[str] = Query(default=None, max_length=260),
):
    from app.services.personal_intelligence import (
        get_memory_privacy_flags,
        personal_intelligence_store,
    )

    facts = await asyncio.to_thread(
        personal_intelligence_store.list_facts,
        query=q,
        category=category,
        scope=scope,
        workspace_id=workspace_id,
    )
    directives = await asyncio.to_thread(personal_intelligence_store.list_directives)
    snapshots = await asyncio.to_thread(personal_intelligence_store.list_snapshots)
    flags = await asyncio.to_thread(get_memory_privacy_flags)
    return {
        "facts": facts,
        "directives": [d for d in directives if d["status"] == "active"],
        "pending_directives": [d for d in directives if d["status"] == "pending_approval"],
        "snapshots": snapshots,
        "settings": flags,
    }


@router.post("/memories/personal/facts", status_code=201)
async def create_personal_fact_endpoint(body: CreatePersonalFactRequest):
    from app.services.personal_intelligence import personal_intelligence_store

    try:
        return await asyncio.to_thread(
            personal_intelligence_store.create_fact,
            statement=body.statement,
            category=body.category,
            entity_key=body.entity_key,
            scope=body.scope,
            workspace_id=body.workspace_id,
            provenance="user_declared",
            confidence=1.0,
            is_pinned=body.is_pinned,
            importance=body.importance,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/memories/personal/facts/{fact_id}")
async def update_personal_fact_endpoint(fact_id: str, body: UpdatePersonalFactRequest):
    from app.services.personal_intelligence import personal_intelligence_store

    try:
        updates = body.model_dump(exclude_none=True)
        return await asyncio.to_thread(personal_intelligence_store.update_fact, fact_id, updates)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/memories/personal/facts/{fact_id}")
async def delete_personal_fact_endpoint(fact_id: str):
    from app.services.personal_intelligence import personal_intelligence_store

    deleted = await asyncio.to_thread(personal_intelligence_store.delete_fact, fact_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Personal memory fact not found.")
    return {"deleted": True, "id": fact_id}


@router.post("/memories/personal/directives", status_code=201)
async def create_personal_directive_endpoint(body: CreatePersonalDirectiveRequest):
    from app.services.personal_intelligence import personal_intelligence_store

    try:
        return await asyncio.to_thread(
            personal_intelligence_store.create_directive,
            rule=body.rule,
            target_persona=body.target_persona,
            dimension=body.dimension,
            trigger_condition=body.trigger_condition,
            signal_type=body.signal_type,
            provenance="user_declared",
            confidence=1.0,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/memories/personal/directives/{directive_id}/approve")
async def approve_personal_directive_endpoint(directive_id: str):
    from app.services.personal_intelligence import personal_intelligence_store

    try:
        return await asyncio.to_thread(personal_intelligence_store.approve_directive, directive_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/memories/personal/directives/{directive_id}/dismiss")
async def dismiss_personal_directive_endpoint(directive_id: str):
    from app.services.personal_intelligence import personal_intelligence_store

    try:
        return await asyncio.to_thread(personal_intelligence_store.dismiss_directive, directive_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/memories/personal/directives/{directive_id}")
async def update_personal_directive_endpoint(directive_id: str, body: UpdatePersonalDirectiveRequest):
    from app.services.personal_intelligence import personal_intelligence_store

    try:
        updates = body.model_dump(exclude_none=True)
        return await asyncio.to_thread(
            personal_intelligence_store.update_directive, directive_id, updates
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/memories/personal/directives/{directive_id}")
async def delete_personal_directive_endpoint(directive_id: str):
    from app.services.personal_intelligence import personal_intelligence_store

    deleted = await asyncio.to_thread(personal_intelligence_store.delete_directive, directive_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Personal directive not found.")
    return {"deleted": True, "id": directive_id}


@router.post("/memories/personal/personas/{target_persona}/reset")
async def reset_persona_directives_endpoint(target_persona: str):
    from app.services.personal_intelligence import personal_intelligence_store

    deleted_count = await asyncio.to_thread(
        personal_intelligence_store.reset_persona_directives, target_persona
    )
    return {"reset": True, "target_persona": target_persona, "deleted_count": deleted_count}


@router.post("/memories/personal/snapshots/restore/{snapshot_id}")
async def restore_personal_snapshot_endpoint(snapshot_id: str):
    from app.services.personal_intelligence import personal_intelligence_store

    try:
        return await asyncio.to_thread(personal_intelligence_store.restore_snapshot, snapshot_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/memories/personal")
async def clear_all_personal_memories_endpoint():
    from app.services.personal_intelligence import personal_intelligence_store

    return await asyncio.to_thread(personal_intelligence_store.clear_all, create_backup=True)


@router.get("/memories/{note_path:path}")
async def read_memory_note(note_path: str):
    try:
        return await asyncio.to_thread(memory_engine.read_note_file_sync, note_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Memory note not found.")


@router.put("/memories/{note_path:path}")
async def upsert_memory_note(note_path: str, body: SaveNoteRequest):
    try:
        result = await asyncio.to_thread(memory_engine.upsert_note_file_sync, note_path, body.content)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    note_info = result.pop("_note_info", None)
    if note_info:
        await memory_engine.get_vector_store().upsert_note(
            note_id=note_info["note_id"],
            title=note_info["title"],
            body_md=note_info["body_md"],
            notebook=note_info["notebook"],
            tags=note_info["tags"],
        )
    return result


@router.delete("/memories/{note_path:path}")
async def delete_memory_note(note_path: str):
    try:
        result = await asyncio.to_thread(memory_engine.delete_note_file_sync, note_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Memory note not found.")
    deleted_id = result.pop("_deleted_id", None)
    if deleted_id:
        await memory_engine.get_vector_store().delete_note(deleted_id)
    return result
