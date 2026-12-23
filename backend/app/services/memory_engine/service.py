"""
Native Markdown Memory Engine service orchestrator (SPEC_06).

Coordinates:
- Authoritative UTF-8 `.md` files under `<app_data_dir>/memories/`
- Derived SQLite `memory_index.db` (Persian-normalized FTS5 + wikilink graph)
- Hardened in-process ChromaDB 1.5.x vector store (with FTS5-only fallback)
- Deferred startup incremental sync (~850ms) and optional `watchfiles` watcher
- Read-only helper for optional one-time import from legacy `data/basic-memory/`
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
import sys
import threading
from typing import Any, Optional

from app.core.config import settings
from app.services.memory_engine.frontmatter import (
    derive_permalink,
    generate_uuidv7,
    parse_frontmatter,
    render_markdown,
    utc_now_iso_z,
)
from app.services.memory_engine.index_db import MemoryIndexDB
from app.services.memory_engine.parser import extract_links, extract_tags
from app.services.memory_engine.retrieval import hybrid_search_notes
from app.services.memory_engine.storage import (
    SelfEchoCache,
    atomic_write_text,
    resolve_safe_memory_path,
    sanitize_filename_segment,
    sanitize_rel_path,
)
from app.services.memory_engine.sync import (
    index_single_markdown_file_sync,
    incremental_sync_sync,
    run_incremental_sync,
    watch_memories_loop,
)
from app.services.memory_engine.vector_store import MemoryVectorStore

logger = logging.getLogger("opensolen.memory_engine")

_HEADING_LINE_RE = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")


def extract_markdown_section(body_md: str, section_heading: str) -> Optional[str]:
    """Extract a Markdown section (heading + content until next heading of same/higher level)."""
    target = (section_heading or "").strip().lstrip("#").strip().lower()
    if not target:
        return None
    lines = (body_md or "").splitlines()
    start_idx: Optional[int] = None
    start_level = 0
    end_idx = len(lines)

    for i, line in enumerate(lines):
        m = _HEADING_LINE_RE.match(line)
        if not m:
            continue
        level = len(m.group(1))
        heading_text = m.group(2).strip().lower()
        if start_idx is None:
            if heading_text == target:
                start_idx = i
                start_level = level
        else:
            if level <= start_level:
                end_idx = i
                break

    if start_idx is None:
        return None
    return "\n".join(lines[start_idx:end_idx]).strip()


def replace_markdown_section(body_md: str, section_heading: str, new_section_body: str) -> str:
    """
    Replace the body under `section_heading` (preserving the heading line), or
    append `## <section_heading>` + `new_section_body` if not found.
    """
    clean_heading = (section_heading or "").strip().lstrip("#").strip()
    if not clean_heading:
        raise ValueError("`section` heading is required for replace_section mode.")
    target = clean_heading.lower()
    lines = (body_md or "").splitlines()
    start_idx: Optional[int] = None
    start_level = 2
    end_idx = len(lines)

    for i, line in enumerate(lines):
        m = _HEADING_LINE_RE.match(line)
        if not m:
            continue
        level = len(m.group(1))
        heading_text = m.group(2).strip().lower()
        if start_idx is None:
            if heading_text == target:
                start_idx = i
                start_level = level
        else:
            if level <= start_level:
                end_idx = i
                break

    clean_new = (new_section_body or "").strip()
    if start_idx is None:
        base = (body_md or "").rstrip()
        sec_block = f"## {clean_heading}\n\n{clean_new}" if clean_new else f"## {clean_heading}"
        return f"{base}\n\n{sec_block}\n" if base else f"{sec_block}\n"

    heading_line = lines[start_idx]
    before = lines[:start_idx]
    after = lines[end_idx:]
    replacement_lines = [heading_line, ""]
    if clean_new:
        replacement_lines.extend(clean_new.splitlines())
    if after:
        replacement_lines.append("")
    merged = before + replacement_lines + after
    return "\n".join(merged).rstrip() + "\n"


class NativeMemoryEngine:
    """
    Built-in Apache-2.0 Native Markdown Memory Engine.
    Re-binds automatically if `settings.memories_path` or `settings.memory_index_path`
    changes (such as between isolated pytest runs).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._bound_memories_dir: Optional[Path] = None
        self._bound_index_path: Optional[Path] = None
        self._bound_chroma_dir: Optional[Path] = None
        self._index_db: Optional[MemoryIndexDB] = None
        self._vector_store: Optional[MemoryVectorStore] = None
        self._echo_cache = SelfEchoCache(ttl_seconds=2.0)

        self._startup_sync_task: Optional[asyncio.Task[None]] = None
        self._watcher_task: Optional[asyncio.Task[None]] = None
        self._watcher_stop_event: Optional[asyncio.Event] = None

    @property
    def memories_dir(self) -> Path:
        root = settings.memories_path.resolve()
        root.mkdir(parents=True, exist_ok=True)
        return root

    @property
    def index_db_path(self) -> Path:
        return settings.memory_index_path.resolve()

    @property
    def chroma_dir(self) -> Path:
        return (settings.vector_db_path.resolve() / "memory_chroma").resolve()

    @property
    def echo_cache(self) -> SelfEchoCache:
        return self._echo_cache

    def _ensure_bound(self) -> tuple[Path, MemoryIndexDB, MemoryVectorStore]:
        mem_dir = settings.memories_path.resolve()
        idx_path = settings.memory_index_path.resolve()
        chr_dir = (settings.vector_db_path.resolve() / "memory_chroma").resolve()

        with self._lock:
            if (
                self._index_db is None
                or self._bound_memories_dir != mem_dir
                or self._bound_index_path != idx_path
                or self._bound_chroma_dir != chr_dir
            ):
                mem_dir.mkdir(parents=True, exist_ok=True)
                self._index_db = MemoryIndexDB(idx_path)
                self._index_db.init_schema()
                self._vector_store = MemoryVectorStore(
                    chr_dir,
                    enabled=bool(settings.memory_vector_enabled),
                )
                self._bound_memories_dir = mem_dir
                self._bound_index_path = idx_path
                self._bound_chroma_dir = chr_dir
                self._echo_cache.clear()
            assert self._index_db is not None
            assert self._vector_store is not None
            return mem_dir, self._index_db, self._vector_store

    def reset(self) -> None:
        """Reset cached handles (used by test fixtures)."""
        with self._lock:
            if self._vector_store is not None:
                self._vector_store.reset()
            self._index_db = None
            self._vector_store = None
            self._bound_memories_dir = None
            self._bound_index_path = None
            self._bound_chroma_dir = None
            self._echo_cache.clear()

    def get_index_db(self) -> MemoryIndexDB:
        _, db, _ = self._ensure_bound()
        return db

    def get_vector_store(self) -> MemoryVectorStore:
        _, _, vs = self._ensure_bound()
        return vs

    # ------------------------------------------------------------------
    # FastAPI Lifespan: Deferred startup sync & optional live watcher
    # ------------------------------------------------------------------

    async def startup(self, *, defer_seconds: float = 0.85) -> None:
        """
        Schedule deferred startup incremental sync (~850ms) and optional live
        watchfiles watcher without blocking `/api/health`.
        """
        if "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules:
            return

        mem_dir, index_db, vector_store = self._ensure_bound()

        async def _deferred_boot() -> None:
            try:
                await asyncio.sleep(max(0.0, float(defer_seconds)))
                stats = await run_incremental_sync(
                    memories_root=mem_dir,
                    index_db=index_db,
                    vector_store=vector_store,
                )
                logger.info(
                    "Memory startup sync complete: indexed=%d skipped=%d deleted=%d resolved_links=%d",
                    stats["indexed"],
                    stats["skipped"],
                    stats["deleted"],
                    stats["resolved_links"],
                )
            except asyncio.CancelledError:
                return
            except Exception as exc:
                logger.warning("Deferred memory startup sync failed: %s", exc)

        self._startup_sync_task = asyncio.create_task(_deferred_boot())

        if settings.memory_watcher_enabled:
            self._watcher_stop_event = asyncio.Event()
            self._watcher_task = asyncio.create_task(
                watch_memories_loop(
                    memories_root=mem_dir,
                    index_db=index_db,
                    echo_cache=self._echo_cache,
                    vector_store=vector_store,
                    stop_event=self._watcher_stop_event,
                )
            )

    async def shutdown(self) -> None:
        """Cleanly cancel deferred sync and live watcher tasks on shutdown."""
        if self._watcher_stop_event is not None:
            self._watcher_stop_event.set()
        for task in (self._startup_sync_task, self._watcher_task):
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._startup_sync_task = None
        self._watcher_task = None
        self._watcher_stop_event = None
        if self._vector_store is not None:
            try:
                await asyncio.to_thread(self._vector_store.close)
            except Exception:
                logger.debug("Memory vector store close ignored error during shutdown.", exc_info=True)

    def sync_now_sync(self) -> dict[str, Any]:
        mem_dir, index_db, _ = self._ensure_bound()
        return incremental_sync_sync(memories_root=mem_dir, index_db=index_db)

    async def sync_now(self) -> dict[str, Any]:
        mem_dir, index_db, vector_store = self._ensure_bound()
        return await run_incremental_sync(
            memories_root=mem_dir,
            index_db=index_db,
            vector_store=vector_store,
        )

    # ------------------------------------------------------------------
    # Status & REST CRUD helpers (backing /api/memories)
    # ------------------------------------------------------------------

    def count_markdown_files_sync(self) -> int:
        root = self.memories_dir
        count = 0
        for p in root.rglob("*.md"):
            if p.name.startswith(".tmp.") or p.name.startswith("."):
                continue
            try:
                resolved = p.resolve()
                resolved.relative_to(root)
                if resolved.is_file():
                    count += 1
            except (OSError, ValueError):
                continue
        return count

    def list_notes_sync(self, q: Optional[str] = None) -> list[dict[str, Any]]:
        """List notes for `/api/memories`, using FTS5 when `q` is provided (with substring fallback)."""
        mem_dir, index_db, _ = self._ensure_bound()
        incremental_sync_sync(memories_root=mem_dir, index_db=index_db)

        needle = (q or "").strip()
        if needle:
            fts_notes = index_db.search_fts(needle, limit=100)
            matched_rel: set[str] = set()
            results: list[dict[str, Any]] = []
            for n in fts_notes:
                matched_rel.add(n["rel_path"])
                results.append(
                    {
                        "path": n["rel_path"],
                        "title": n["title"],
                        "size": n["size_bytes"],
                        "updated_at": n["updated_at"],
                        "permalink": n["permalink"],
                        "notebook": n["notebook"],
                        "tags": n["tags"],
                    }
                )
            # Substring fallback for partial path/slug queries not tokenized by FTS5
            low = needle.lower()
            for n in index_db.list_all_notes():
                if n["rel_path"] in matched_rel:
                    continue
                if (
                    low in n["rel_path"].lower()
                    or low in n["title"].lower()
                    or low in n["body_md"].lower()
                ):
                    results.append(
                        {
                            "path": n["rel_path"],
                            "title": n["title"],
                            "size": n["size_bytes"],
                            "updated_at": n["updated_at"],
                            "permalink": n["permalink"],
                            "notebook": n["notebook"],
                            "tags": n["tags"],
                        }
                    )
            return results

        all_notes = index_db.list_all_notes()
        return [
            {
                "path": n["rel_path"],
                "title": n["title"],
                "size": n["size_bytes"],
                "updated_at": n["updated_at"],
                "permalink": n["permalink"],
                "notebook": n["notebook"],
                "tags": n["tags"],
            }
            for n in all_notes
        ]

    def read_note_file_sync(self, note_path: str) -> dict[str, Any]:
        mem_dir, index_db, _ = self._ensure_bound()
        resolved, rel_path = resolve_safe_memory_path(mem_dir, note_path)
        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError("Memory note not found.")

        content = resolved.read_text(encoding="utf-8", errors="replace")
        stat = resolved.stat()
        parsed = parse_frontmatter(
            content,
            rel_path=rel_path,
            fallback_timestamp=datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        index_single_markdown_file_sync(
            memories_root=mem_dir,
            file_path=resolved,
            index_db=index_db,
        )
        return {
            "path": rel_path,
            "title": parsed.title,
            "content": content,
            "size": stat.st_size,
            "updated_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        }

    def upsert_note_file_sync(self, note_path: str, content: str) -> dict[str, Any]:
        mem_dir, index_db, _ = self._ensure_bound()
        resolved, rel_path = resolve_safe_memory_path(mem_dir, note_path)
        atomic_write_text(
            resolved,
            content,
            memories_root=mem_dir,
            echo_cache=self._echo_cache,
        )
        stat = resolved.stat()
        info = index_single_markdown_file_sync(
            memories_root=mem_dir,
            file_path=resolved,
            index_db=index_db,
        )
        title = info["title"] if info else Path(rel_path).stem
        return {
            "path": rel_path,
            "title": title,
            "content": content,
            "size": stat.st_size,
            "updated_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
            "_note_info": info,
        }

    def delete_note_file_sync(self, note_path: str) -> dict[str, Any]:
        mem_dir, index_db, _ = self._ensure_bound()
        resolved, rel_path = resolve_safe_memory_path(mem_dir, note_path)
        if not resolved.exists() or not resolved.is_file():
            raise FileNotFoundError("Memory note not found.")
        resolved.unlink()
        deleted_id = index_db.delete_note_by_rel_path(rel_path)
        return {"deleted": True, "path": rel_path, "_deleted_id": deleted_id}

    # ------------------------------------------------------------------
    # 4 Native Agent Tools (SPEC_06)
    # ------------------------------------------------------------------

    async def memory_search(
        self,
        query: str,
        *,
        notebook: Optional[str] = None,
        tags: Optional[list[str]] = None,
        limit: int = 6,
    ) -> dict[str, Any]:
        mem_dir, index_db, vector_store = self._ensure_bound()
        await asyncio.to_thread(incremental_sync_sync, memories_root=mem_dir, index_db=index_db)
        hits = await asyncio.to_thread(
            hybrid_search_notes,
            index_db=index_db,
            vector_store=vector_store,
            query=query,
            notebook=notebook,
            tags=tags,
            limit=limit,
        )
        return {
            "query": query,
            "count": len(hits),
            "results": [
                {
                    "id": h["id"],
                    "title": h["title"],
                    "permalink": h["permalink"],
                    "path": h["rel_path"],
                    "notebook": h["notebook"],
                    "tags": h["tags"],
                    "score": h.get("rrf_score", 0.0),
                    "retrieval_mode": h.get("retrieval_mode", "fts5_graph"),
                    "snippet": (h["body_md"] or "").strip()[:400],
                    "updated_at": h["updated_at"],
                }
                for h in hits
            ],
        }

    async def memory_read(
        self,
        identifier: str,
        *,
        section: Optional[str] = None,
    ) -> dict[str, Any]:
        mem_dir, index_db, _ = self._ensure_bound()
        await asyncio.to_thread(incremental_sync_sync, memories_root=mem_dir, index_db=index_db)
        note = await asyncio.to_thread(index_db.get_note_by_identifier, identifier)
        if note is None:
            return {"found": False, "identifier": identifier, "error": "Memory note not found."}

        body = note["body_md"]
        if section:
            extracted = extract_markdown_section(body, section)
            if extracted is None:
                return {
                    "found": True,
                    "id": note["id"],
                    "title": note["title"],
                    "permalink": note["permalink"],
                    "path": note["rel_path"],
                    "section": section,
                    "section_found": False,
                    "content": "",
                    "error": f"Section '{section}' not found in note '{note['title']}'.",
                }
            body = extracted

        return {
            "found": True,
            "id": note["id"],
            "title": note["title"],
            "permalink": note["permalink"],
            "path": note["rel_path"],
            "notebook": note["notebook"],
            "tags": note["tags"],
            "aliases": note["aliases"],
            "section": section,
            "section_found": True if section else None,
            "content": body,
            "created_at": note["created_at"],
            "updated_at": note["updated_at"],
        }

    async def memory_write(
        self,
        *,
        title: str,
        content: str,
        mode: str = "overwrite",
        section: Optional[str] = None,
        notebook: str = "",
        tags: Optional[list[str]] = None,
        permalink: Optional[str] = None,
    ) -> dict[str, Any]:
        mem_dir, index_db, vector_store = self._ensure_bound()
        clean_mode = (mode or "overwrite").strip().lower()
        if clean_mode not in ("overwrite", "append", "replace_section"):
            raise ValueError(f"Unsupported mode '{mode}'. Expected overwrite, append, or replace_section.")
        if clean_mode == "replace_section" and not (section or "").strip():
            raise ValueError("`section` is required when mode='replace_section'.")

        clean_title = (title or "").strip()
        if not clean_title:
            raise ValueError("`title` must not be empty.")
        clean_nb = sanitize_filename_segment(notebook, fallback="") if (notebook or "").strip() else ""

        def _write_sync() -> dict[str, Any]:
            incremental_sync_sync(memories_root=mem_dir, index_db=index_db)

            # Locate existing note by permalink or title (in same notebook if specified)
            existing: Optional[dict[str, Any]] = None
            if permalink:
                existing = index_db.get_note_by_identifier(permalink)
            if existing is None:
                candidate_perm = derive_permalink("", title=clean_title, notebook=clean_nb)
                existing = index_db.get_note_by_identifier(candidate_perm)
            if existing is None:
                by_title = index_db.get_note_by_identifier(clean_title)
                if by_title is not None and (not clean_nb or by_title["notebook"] == clean_nb):
                    existing = by_title

            now_iso = utc_now_iso_z()
            if existing is not None:
                rel_path = existing["rel_path"]
                target_path = (mem_dir / Path(*rel_path.split("/"))).resolve()
                note_id = existing["id"]
                note_permalink = existing["permalink"]
                note_type = existing.get("note_type") or "note"
                note_nb = existing["notebook"] or clean_nb
                note_aliases = list(existing.get("aliases") or [])
                custom_meta = dict(existing.get("custom_meta") or {})
                created_at = existing["created_at"]
                prev_tags = list(existing.get("tags") or [])
                prev_body = existing.get("body_md") or ""

                if clean_mode == "append":
                    new_body = (
                        f"{prev_body.rstrip()}\n\n{content.strip()}\n"
                        if prev_body.strip()
                        else f"{content.strip()}\n"
                    )
                elif clean_mode == "replace_section":
                    new_body = replace_markdown_section(prev_body, section or "", content)
                else:
                    new_body = content

                merged_tags = list(prev_tags)
                if tags is not None:
                    if clean_mode == "overwrite":
                        merged_tags = [str(t).strip().lstrip("#") for t in tags if str(t).strip()]
                    else:
                        seen = {t.lower() for t in merged_tags}
                        for t in tags:
                            ct = str(t).strip().lstrip("#")
                            if ct and ct.lower() not in seen:
                                seen.add(ct.lower())
                                merged_tags.append(ct)
            else:
                slug_base = (permalink or "").strip().lstrip("/")
                if slug_base:
                    rel_candidate = slug_base if slug_base.lower().endswith(".md") else f"{slug_base}.md"
                else:
                    perm = derive_permalink("", title=clean_title, notebook=clean_nb)
                    rel_candidate = f"{perm}.md"
                rel_path = sanitize_rel_path(rel_candidate)
                target_path = (mem_dir / Path(*rel_path.split("/"))).resolve()
                target_path.relative_to(mem_dir)

                note_id = generate_uuidv7()
                note_permalink = (permalink or "").strip().lstrip("/") or derive_permalink(
                    rel_path, title=clean_title, notebook=clean_nb
                )
                note_type = "note"
                note_nb = clean_nb
                note_aliases = []
                custom_meta = {}
                created_at = now_iso
                merged_tags = [str(t).strip().lstrip("#") for t in (tags or []) if str(t).strip()]
                if clean_mode == "replace_section":
                    new_body = replace_markdown_section("", section or "", content)
                else:
                    new_body = content

            rendered = render_markdown(
                note_id=note_id,
                title=clean_title,
                permalink=note_permalink,
                body_md=new_body,
                note_type=note_type,
                notebook=note_nb,
                tags=merged_tags,
                aliases=note_aliases,
                created_at=created_at,
                updated_at=now_iso,
                custom_meta=custom_meta,
            )

            atomic_write_text(
                target_path,
                rendered,
                memories_root=mem_dir,
                echo_cache=self._echo_cache,
            )
            info = index_single_markdown_file_sync(
                memories_root=mem_dir,
                file_path=target_path,
                index_db=index_db,
            )
            return {
                "ok": True,
                "id": note_id,
                "title": clean_title,
                "permalink": note_permalink,
                "path": rel_path,
                "notebook": note_nb,
                "mode": clean_mode,
                "tags": info["tags"] if info else merged_tags,
                "updated_at": now_iso,
                "_body_md": new_body,
            }

        result = await asyncio.to_thread(_write_sync)
        body_for_vec = result.pop("_body_md", "")
        await vector_store.upsert_note(
            note_id=result["id"],
            title=result["title"],
            body_md=body_for_vec,
            notebook=result["notebook"],
            tags=result["tags"],
        )
        return result

    async def memory_list_links(
        self,
        identifier: str,
        *,
        depth: int = 1,
    ) -> dict[str, Any]:
        mem_dir, index_db, _ = self._ensure_bound()
        await asyncio.to_thread(incremental_sync_sync, memories_root=mem_dir, index_db=index_db)
        note = await asyncio.to_thread(index_db.get_note_by_identifier, identifier)
        if note is None:
            return {"found": False, "identifier": identifier, "error": "Memory note not found."}
        links = await asyncio.to_thread(index_db.get_note_links, note["id"], depth=depth)
        links["found"] = True
        links["title"] = note["title"]
        links["permalink"] = note["permalink"]
        links["path"] = note["rel_path"]
        return links

    # ------------------------------------------------------------------
    # Optional Read-Only Legacy Basic Memory Import Helper
    # ------------------------------------------------------------------

    def import_legacy_basic_memory_sync(
        self,
        *,
        source_dir: Optional[Path] = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        """
        Read-only one-time migration helper that copies `.md` notes from
        `data/basic-memory/` into `memories/` without modifying or deleting
        any files in `data/basic-memory/`.
        """
        src_root = (source_dir or settings.basic_memory_path).resolve()
        mem_dir, index_db, _ = self._ensure_bound()
        if not src_root.exists() or not src_root.is_dir():
            return {"imported": 0, "skipped": 0, "source_dir": str(src_root)}
        if src_root == mem_dir:
            return {"imported": 0, "skipped": 0, "source_dir": str(src_root)}

        imported = 0
        skipped = 0
        for src_file in src_root.rglob("*.md"):
            try:
                resolved_src = src_file.resolve()
                rel_posix = resolved_src.relative_to(src_root).as_posix()
                if not resolved_src.is_file():
                    continue
            except (OSError, ValueError):
                continue

            safe_rel = sanitize_rel_path(rel_posix)
            dest_path = (mem_dir / Path(*safe_rel.split("/"))).resolve()
            if dest_path.exists() and not overwrite:
                skipped += 1
                continue

            raw_text = resolved_src.read_text(encoding="utf-8", errors="replace")
            atomic_write_text(
                dest_path,
                raw_text,
                memories_root=mem_dir,
                echo_cache=self._echo_cache,
            )
            index_single_markdown_file_sync(
                memories_root=mem_dir,
                file_path=dest_path,
                index_db=index_db,
            )
            imported += 1

        index_db.resolve_all_links()
        return {"imported": imported, "skipped": skipped, "source_dir": str(src_root)}


memory_engine = NativeMemoryEngine()
