"""
Sliding-Window Attachment Retention Service for OpenSolen.

Rules:
- Normal (standalone) chats keep their `conversations` and `messages` forever.
- Standalone chat attachments (`retention_policy = 'ephemeral'` AND
  `notebook_id IS NULL`) expire `ttl_days` after the conversation's
  `last_activity_at` (default 7 days).
- Active chats reset `last_activity_at` on every message, edit, or regeneration.
- Notebook files (`notebook_id IS NOT NULL`), Library files
  (`retention_policy = 'permanent'`), and `data/basic-memory/` notes are
  **permanent** and NEVER auto-deleted.
- Physical files in `data/uploads/` are deleted ONLY if no other active chat
  or permanent Notebook/Library source references that file.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from app.core.config import settings
from app.database.database import get_connection
from app.services.files.repository import (
    count_files_with_path,
    delete_file as delete_file_record,
    get_file,
)
from app.services.files.storage import storage
from app.services.knowledge.ingestion import delete_source
from app.services.knowledge.repository import (
    count_sources_by_file_id,
    get_retention_counts,
)

logger = logging.getLogger("opensolen.retention")


def _parse_utc(raw: Optional[str]) -> Optional[datetime]:
    if not raw or not str(raw).strip():
        return None
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        # Handle SQLite CURRENT_TIMESTAMP format: "YYYY-MM-DD HH:MM:SS"
        try:
            dt = datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_retention_status() -> dict[str, Any]:
    counts = get_retention_counts()
    ephemeral_count = counts.get("ephemeral", 0)
    permanent_count = counts.get("permanent", 0)
    return {
        "ttl_days": int(settings.chat_attachment_ttl_days),
        "sweep_interval_minutes": int(settings.retention_sweep_interval_minutes),
        "ephemeral_count": ephemeral_count,
        "permanent_count": permanent_count,
        "total_count": ephemeral_count + permanent_count,
    }


def sweep_expired_chat_attachments(
    ttl_days: Optional[int] = None,
) -> dict[str, Any]:
    """
    Sweep ephemeral standalone-chat attachments whose linked conversation has
    been idle longer than `ttl_days`.
    """
    effective_ttl = (
        int(ttl_days)
        if ttl_days is not None
        else max(1, int(settings.chat_attachment_ttl_days))
    )
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=effective_ttl)

    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT
                ks.id AS source_id,
                ks.file_id AS file_id,
                ks.display_name AS display_name,
                ks.conversation_id AS conversation_id,
                ks.created_at AS source_created_at,
                c.last_activity_at AS last_activity_at,
                c.created_at AS conv_created_at,
                c.notebook_id AS conv_notebook_id
            FROM knowledge_sources ks
            LEFT JOIN conversations c ON c.id = ks.conversation_id
            WHERE ks.retention_policy = 'ephemeral'
              AND ks.notebook_id IS NULL
              AND ks.expired_at IS NULL
            """
        ).fetchall()
    finally:
        conn.close()

    swept_sources = 0
    deleted_files = 0
    kept_ephemeral = 0
    swept_source_ids: list[str] = []

    for row in rows:
        # Extra safeguard: if the conversation was moved into a Notebook, never sweep it
        if row["conv_notebook_id"] is not None:
            kept_ephemeral += 1
            continue

        # Only sweep attachments linked to a standalone conversation (or orphaned ephemeral rows)
        anchor_raw = (
            row["last_activity_at"]
            or row["conv_created_at"]
            or row["source_created_at"]
        )
        anchor_dt = _parse_utc(anchor_raw)
        if anchor_dt is None or anchor_dt >= cutoff:
            kept_ephemeral += 1
            continue

        source_id = str(row["source_id"])
        file_id = row["file_id"]

        if delete_source(source_id):
            swept_sources += 1
            swept_source_ids.append(source_id)

            # Reference-counted physical file cleanup (check both knowledge_sources and message_images)
            from app.services.chat.conversation import count_message_images_by_file_id

            if (
                file_id
                and count_sources_by_file_id(str(file_id)) == 0
                and count_message_images_by_file_id(str(file_id)) == 0
            ):
                file_rec = get_file(str(file_id))
                if file_rec is not None:
                    delete_file_record(str(file_id))
                    stored_path = file_rec.get("stored_path")
                    if stored_path and count_files_with_path(stored_path) == 0:
                        if storage.delete(Path(stored_path)):
                            deleted_files += 1

    # Also sweep expired ephemeral message_images from idle standalone chats
    swept_images = 0
    conn = get_connection()
    try:
        img_rows = conn.execute(
            """
            SELECT
                mi.id AS link_id,
                mi.file_id AS file_id,
                mi.created_at AS link_created_at,
                c.last_activity_at AS last_activity_at,
                c.created_at AS conv_created_at,
                c.notebook_id AS conv_notebook_id
            FROM message_images mi
            LEFT JOIN conversations c ON c.id = mi.conversation_id
            WHERE mi.retention_policy = 'ephemeral'
              AND mi.notebook_id IS NULL
            """
        ).fetchall()
    finally:
        conn.close()

    from app.services.chat.conversation import count_message_images_by_file_id

    for row in img_rows:
        if row["conv_notebook_id"] is not None:
            continue
        anchor_raw = (
            row["last_activity_at"]
            or row["conv_created_at"]
            or row["link_created_at"]
        )
        anchor_dt = _parse_utc(anchor_raw)
        if anchor_dt is None or anchor_dt >= cutoff:
            continue

        link_id = int(row["link_id"])
        file_id = str(row["file_id"])
        conn = get_connection()
        try:
            conn.execute("DELETE FROM message_images WHERE id = ?", (link_id,))
            conn.commit()
        finally:
            conn.close()
        swept_images += 1

        if (
            count_sources_by_file_id(file_id) == 0
            and count_message_images_by_file_id(file_id) == 0
        ):
            file_rec = get_file(file_id)
            if file_rec is not None:
                delete_file_record(file_id)
                stored_path = file_rec.get("stored_path")
                if stored_path and count_files_with_path(stored_path) == 0:
                    if storage.delete(Path(stored_path)):
                        deleted_files += 1

    counts = get_retention_counts()
    stats = {
        "ttl_days": effective_ttl,
        "swept_sources": swept_sources,
        "swept_images": swept_images,
        "deleted_files": deleted_files,
        "kept_ephemeral": kept_ephemeral,
        "permanent_sources": counts.get("permanent", 0),
        "swept_source_ids": swept_source_ids,
    }
    if swept_sources > 0 or swept_images > 0:
        logger.info(
            "Retention sweep removed %d expired chat attachment(s), %d expired image link(s), and %d unreferenced file(s).",
            swept_sources,
            swept_images,
            deleted_files,
        )
    return stats
