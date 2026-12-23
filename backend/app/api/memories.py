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
