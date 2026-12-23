"""
Two-way incremental filesystem sync and optional `watchfiles` live watcher (SPEC_06).
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Any, Optional

from app.services.memory_engine.frontmatter import parse_frontmatter
from app.services.memory_engine.index_db import MemoryIndexDB
from app.services.memory_engine.parser import extract_links, extract_tags
from app.services.memory_engine.storage import SelfEchoCache, compute_sha256
from app.services.memory_engine.vector_store import MemoryVectorStore

logger = logging.getLogger("opensolen.memory_engine.sync")


def _is_ignored_path(path: Path) -> bool:
    name = path.name
    if not name.lower().endswith(".md"):
        return True
    if name.startswith(".tmp.") or name.startswith("."):
        return True
    return False


def index_single_markdown_file_sync(
    *,
    memories_root: Path,
    file_path: Path,
    index_db: MemoryIndexDB,
    echo_cache: Optional[SelfEchoCache] = None,
    check_echo: bool = False,
) -> Optional[dict[str, Any]]:
    """Read, parse, and upsert one Markdown file into `memory_index.db`."""
    root = memories_root.resolve()
    try:
        resolved = file_path.resolve()
        rel_path = resolved.relative_to(root).as_posix()
    except (OSError, ValueError):
        return None

    if _is_ignored_path(resolved) or not resolved.is_file():
        return None

    try:
        stat = resolved.stat()
        raw_text = resolved.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None

    sha256 = compute_sha256(raw_text)
    if check_echo and echo_cache is not None and echo_cache.is_self_echo(rel_path, sha256):
        return None

    fallback_ts = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    parsed = parse_frontmatter(raw_text, rel_path=rel_path, fallback_timestamp=fallback_ts)
    inline_tags = extract_tags(raw_text)
    links = extract_links(raw_text) if parsed.parse_semantics else []

    note_id = index_db.upsert_note(
        parsed=parsed,
        rel_path=rel_path,
        mtime_ns=stat.st_mtime_ns,
        size_bytes=stat.st_size,
        sha256=sha256,
        inline_tags=inline_tags,
        links=links,
    )
    return {
        "note_id": note_id,
        "rel_path": rel_path,
        "title": parsed.title,
        "body_md": parsed.body_md,
        "notebook": parsed.notebook,
        "tags": list(dict.fromkeys(parsed.tags + inline_tags)),
    }


def incremental_sync_sync(
    *,
    memories_root: Path,
    index_db: MemoryIndexDB,
) -> dict[str, Any]:
    """
    Scan `memories_root` comparing `(mtime_ns, size_bytes)` against `notes`.
    Re-indexes only new/changed files, prunes deleted notes, and resolves forward links.
    """
    root = memories_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    index_db.ensure_initialized()

    manifest = index_db.get_sync_manifest()
    seen_rel_paths: set[str] = set()
    indexed_notes: list[dict[str, Any]] = []
    deleted_ids: list[str] = []
    skipped = 0

    for candidate in root.rglob("*.md"):
        if _is_ignored_path(candidate):
            continue
        try:
            resolved = candidate.resolve()
            rel_path = resolved.relative_to(root).as_posix()
            if not resolved.is_file():
                continue
            stat = resolved.stat()
        except (OSError, ValueError):
            continue

        seen_rel_paths.add(rel_path)
        prev = manifest.get(rel_path)
        if prev is not None and prev[1] == stat.st_mtime_ns and prev[2] == stat.st_size:
            skipped += 1
            continue

        info = index_single_markdown_file_sync(
            memories_root=root,
            file_path=resolved,
            index_db=index_db,
        )
        if info is not None:
            indexed_notes.append(info)

    for rel_path in list(manifest.keys()):
        if rel_path not in seen_rel_paths:
            deleted_id = index_db.delete_note_by_rel_path(rel_path)
            if deleted_id is not None:
                deleted_ids.append(deleted_id)

    resolved_links = index_db.resolve_all_links()
    return {
        "indexed": len(indexed_notes),
        "skipped": skipped,
        "deleted": len(deleted_ids),
        "resolved_links": resolved_links,
        "indexed_notes": indexed_notes,
        "deleted_ids": deleted_ids,
    }


async def run_incremental_sync(
    *,
    memories_root: Path,
    index_db: MemoryIndexDB,
    vector_store: Optional[MemoryVectorStore] = None,
) -> dict[str, Any]:
    """Run incremental sync off the event loop and update ChromaDB vectors if available."""
    stats = await asyncio.to_thread(
        incremental_sync_sync,
        memories_root=memories_root,
        index_db=index_db,
    )
    if vector_store is not None:
        if vector_store.needs_rebuild:
            all_notes = await asyncio.to_thread(index_db.list_all_notes)
            await vector_store.rebuild_from_notes(all_notes)
        else:
            for item in stats["indexed_notes"]:
                await vector_store.upsert_note(
                    note_id=item["note_id"],
                    title=item["title"],
                    body_md=item["body_md"],
                    notebook=item["notebook"],
                    tags=item["tags"],
                )
            for del_id in stats["deleted_ids"]:
                await vector_store.delete_note(del_id)
    return stats


async def watch_memories_loop(
    *,
    memories_root: Path,
    index_db: MemoryIndexDB,
    echo_cache: SelfEchoCache,
    vector_store: Optional[MemoryVectorStore] = None,
    stop_event: Optional[asyncio.Event] = None,
) -> None:
    """
    Background live watcher using `watchfiles.awatch(debounce=400, step=100)`.
    Filters strictly to `*.md`, ignoring `.tmp.*` files and 2s self-echoes.
    """
    try:
        from watchfiles import Change, awatch
    except ImportError:
        logger.info("watchfiles not installed; live memory watcher disabled.")
        return

    root = memories_root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    local_stop = stop_event or asyncio.Event()

    def _watch_filter(_change: Change, path_str: str) -> bool:
        p = Path(path_str)
        return not _is_ignored_path(p)

    try:
        async for changes in awatch(
            root,
            debounce=400,
            step=100,
            watch_filter=_watch_filter,
            stop_event=local_stop,
        ):
            for change, raw_path in changes:
                p = Path(raw_path)
                if _is_ignored_path(p):
                    continue
                if change == Change.deleted or not p.exists():
                    try:
                        rel_path = p.resolve().relative_to(root).as_posix()
                    except ValueError:
                        continue
                    deleted_id = await asyncio.to_thread(index_db.delete_note_by_rel_path, rel_path)
                    if deleted_id and vector_store is not None:
                        await vector_store.delete_note(deleted_id)
                else:
                    info = await asyncio.to_thread(
                        index_single_markdown_file_sync,
                        memories_root=root,
                        file_path=p,
                        index_db=index_db,
                        echo_cache=echo_cache,
                        check_echo=True,
                    )
                    if info and vector_store is not None:
                        await vector_store.upsert_note(
                            note_id=info["note_id"],
                            title=info["title"],
                            body_md=info["body_md"],
                            notebook=info["notebook"],
                            tags=info["tags"],
                        )
    except asyncio.CancelledError:
        local_stop.set()
        raise
    except Exception as exc:
        logger.warning("Memory live watcher stopped with error: %s", exc)
