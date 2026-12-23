"""
Notebooks (Projects) service for OpenSolen.

Groups related conversations under a Notebook with:
- Permanent shared knowledge files (`retention_policy = 'permanent'`)
- Scoped Basic Memory folder (`data/basic-memory/notebooks/<slug>/`)
- Optional custom Notebook instructions injected into system prompts
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.core.config import settings
from app.database.database import get_connection
from app.services.chat.conversation import get_conversation, set_conversation_notebook
from app.services.chat.conversation_list import get_conversations
from app.services.files.repository import (
    count_files_with_path,
    delete_file as delete_file_record,
    get_file,
)
from app.services.files.storage import storage
from app.services.knowledge.ingestion import delete_source
from app.services.knowledge.repository import (
    count_sources_by_file_id,
    list_sources_by_notebook,
)

logger = logging.getLogger("opensolen.notebooks")

_SLUG_SANITIZE_RE = re.compile(r"[^a-z0-9]+")
_WINDOWS_RESERVED_SLUGS: frozenset[str] = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _slugify(name: str) -> str:
    base = _SLUG_SANITIZE_RE.sub("-", (name or "").strip().lower()).strip("-")
    if not base or base in _WINDOWS_RESERVED_SLUGS:
        base = f"notebook-{base}" if base else "notebook"
    return base[:48].rstrip("-") or "notebook"


def _notebooks_memory_root() -> Path:
    root = (settings.memories_path / "notebooks").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _ensure_notebook_memory_dir(slug: str) -> Path:
    """
    Create `data/basic-memory/notebooks/<slug>/` with strict path validation
    preventing directory traversal.
    """
    if not re.fullmatch(r"[a-z0-9][a-z0-9\-]{0,63}", slug) or slug in _WINDOWS_RESERVED_SLUGS:
        raise ValueError(f"Invalid notebook slug: '{slug}'")

    root = _notebooks_memory_root()
    target = (root / slug).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise ValueError("Resolved notebook memory path escapes notebooks root.") from exc

    target.mkdir(parents=True, exist_ok=True)
    return target


def _unique_slug(cursor, name: str) -> str:
    base = _slugify(name)
    candidate = base
    suffix = 2
    while True:
        row = cursor.execute(
            "SELECT 1 FROM notebooks WHERE slug = ?",
            (candidate,),
        ).fetchone()
        if row is None:
            return candidate
        candidate = f"{base[:42]}-{suffix}"
        suffix += 1


def _row_to_notebook(row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "slug": row["slug"],
        "description": row["description"] or "",
        "instructions": row["instructions"] or "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_notebooks() -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                n.id,
                n.name,
                n.slug,
                n.description,
                n.instructions,
                n.created_at,
                n.updated_at,
                (
                    SELECT COUNT(*)
                    FROM conversations c
                    WHERE c.notebook_id = n.id
                ) AS conversation_count,
                (
                    SELECT COUNT(*)
                    FROM knowledge_sources ks
                    WHERE ks.notebook_id = n.id
                      AND ks.expired_at IS NULL
                ) AS file_count
            FROM notebooks n
            ORDER BY n.updated_at DESC, n.id DESC
            """
        ).fetchall()
    finally:
        conn.close()

    return [
        {
            **_row_to_notebook(row),
            "conversation_count": int(row["conversation_count"]),
            "file_count": int(row["file_count"]),
        }
        for row in rows
    ]


def get_notebook(notebook_id: int) -> Optional[dict[str, Any]]:
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT id, name, slug, description, instructions, created_at, updated_at
            FROM notebooks
            WHERE id = ?
            """,
            (int(notebook_id),),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return None
    return _row_to_notebook(row)


def get_notebook_detail(notebook_id: int) -> Optional[dict[str, Any]]:
    nb = get_notebook(notebook_id)
    if nb is None:
        return None
    conversations = get_conversations(notebook_id=notebook_id)
    sources = list_sources_by_notebook(notebook_id)
    return {
        **nb,
        "conversation_count": len(conversations),
        "file_count": len(sources),
        "conversations": conversations,
        "knowledge_sources": sources,
    }


def create_notebook(
    *,
    name: str,
    description: str = "",
    instructions: str = "",
) -> dict[str, Any]:
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Notebook name cannot be empty.")

    now_iso = _utc_now_iso()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        slug = _unique_slug(cursor, clean_name)
        _ensure_notebook_memory_dir(slug)

        cursor.execute(
            """
            INSERT INTO notebooks (name, slug, description, instructions, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                clean_name,
                slug,
                (description or "").strip(),
                (instructions or "").strip(),
                now_iso,
                now_iso,
            ),
        )
        notebook_id = int(cursor.lastrowid)
        conn.commit()
    finally:
        conn.close()

    return {
        "id": notebook_id,
        "name": clean_name,
        "slug": slug,
        "description": (description or "").strip(),
        "instructions": (instructions or "").strip(),
        "created_at": now_iso,
        "updated_at": now_iso,
        "conversation_count": 0,
        "file_count": 0,
    }


def update_notebook(
    notebook_id: int,
    *,
    name: Optional[str] = None,
    description: Optional[str] = None,
    instructions: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    existing = get_notebook(notebook_id)
    if existing is None:
        return None

    new_name = existing["name"] if name is None else name.strip()
    if not new_name:
        raise ValueError("Notebook name cannot be empty.")
    new_description = existing["description"] if description is None else description.strip()
    new_instructions = existing["instructions"] if instructions is None else instructions.strip()
    now_iso = _utc_now_iso()

    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE notebooks
            SET name = ?, description = ?, instructions = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_name, new_description, new_instructions, now_iso, int(notebook_id)),
        )
        conn.commit()
    finally:
        conn.close()

    return get_notebook_detail(notebook_id)


def move_conversation_to_notebook(
    conversation_id: str,
    notebook_id: Optional[int],
) -> dict[str, Any]:
    conv = get_conversation(conversation_id)
    if conv is None:
        raise ValueError("Conversation not found.")

    if notebook_id is not None:
        nb = get_notebook(notebook_id)
        if nb is None:
            raise ValueError("Notebook not found.")

    set_conversation_notebook(conversation_id, notebook_id)

    # Promote any chat-scoped ephemeral attachments into permanent Notebook files
    if notebook_id is not None:
        conn = get_connection()
        try:
            conn.execute(
                """
                UPDATE knowledge_sources
                SET notebook_id = ?, retention_policy = 'permanent'
                WHERE conversation_id = ?
                  AND notebook_id IS NULL
                  AND expired_at IS NULL
                """,
                (int(notebook_id), conversation_id),
            )
            conn.commit()
        finally:
            conn.close()

    updated = get_conversation(conversation_id)
    assert updated is not None
    return updated


def link_source_to_notebook(
    notebook_id: int,
    source_id: str,
) -> dict[str, Any]:
    """Attach an existing Library or chat knowledge source to a Notebook as permanent."""
    nb = get_notebook(notebook_id)
    if nb is None:
        raise ValueError("Notebook not found.")

    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT id, file_id, display_name, page_count, status, created_at,
                   notebook_id, conversation_id, retention_policy, expired_at
            FROM knowledge_sources
            WHERE id = ? AND expired_at IS NULL
            """,
            (source_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Knowledge source not found.")

        conn.execute(
            """
            UPDATE knowledge_sources
            SET notebook_id = ?, retention_policy = 'permanent'
            WHERE id = ?
            """,
            (int(notebook_id), source_id),
        )
        conn.commit()
        updated = conn.execute(
            """
            SELECT id, file_id, display_name, page_count, status, created_at,
                   notebook_id, conversation_id, retention_policy, expired_at
            FROM knowledge_sources
            WHERE id = ?
            """,
            (source_id,),
        ).fetchone()
        return dict(updated)
    finally:
        conn.close()


def delete_notebook(
    notebook_id: int,
    *,
    delete_conversations: bool = False,
) -> bool:
    """
    Delete a Notebook cleanly.
    - By default (`delete_conversations=False`), detaches its conversations to
      standalone chats (`notebook_id = NULL`) so no chat history is lost.
    - Removes Notebook-scoped knowledge sources and ChromaDB vectors (and
      reference-counted physical blobs if no other source references them).
    - NEVER deletes Basic Memory markdown notes in `data/basic-memory/`.
    """
    existing = get_notebook(notebook_id)
    if existing is None:
        return False

    # 1. Clean up Notebook knowledge sources & ChromaDB vectors first
    sources = list_sources_by_notebook(notebook_id)
    file_ids_to_check: set[str] = set()
    for src in sources:
        if src.get("file_id"):
            file_ids_to_check.add(str(src["file_id"]))
        delete_source(src["id"])

    # Reference-counted physical file cleanup for orphaned files
    for file_id in file_ids_to_check:
        if count_sources_by_file_id(file_id) == 0:
            file_rec = get_file(file_id)
            if file_rec is not None:
                delete_file_record(file_id)
                stored_path = file_rec.get("stored_path")
                if stored_path and count_files_with_path(stored_path) == 0:
                    storage.delete(Path(stored_path))

    # 2. Detach or delete conversations, then remove Notebook row
    conn = get_connection()
    try:
        cursor = conn.cursor()
        if delete_conversations:
            cursor.execute(
                """
                DELETE FROM messages
                WHERE conversation_id IN (
                    SELECT id FROM conversations WHERE notebook_id = ?
                )
                """,
                (int(notebook_id),),
            )
            cursor.execute(
                "DELETE FROM conversations WHERE notebook_id = ?",
                (int(notebook_id),),
            )
        else:
            cursor.execute(
                "UPDATE conversations SET notebook_id = NULL WHERE notebook_id = ?",
                (int(notebook_id),),
            )

        cursor.execute(
            "DELETE FROM notebooks WHERE id = ?",
            (int(notebook_id),),
        )
        deleted = cursor.rowcount > 0
        conn.commit()
        return deleted
    finally:
        conn.close()
