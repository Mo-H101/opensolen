from datetime import datetime, timezone
import json
from typing import Any, Optional
import uuid

from app.database.database import get_connection

_AUTO_PARENT = object()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_conversation(
    assistant: str = "auto",
    title: str = "New Conversation",
    conversation_id: Optional[str] = None,
    notebook_id: Optional[int] = None,
    incognito: bool = False,
) -> dict[str, Any]:
    conv_id = conversation_id or str(uuid.uuid4())
    created_at = _utc_now_iso()
    incognito_int = 1 if incognito else 0
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cols = {str(r["name"]) for r in cursor.execute("PRAGMA table_info(conversations)").fetchall()}
        if "incognito" in cols:
            cursor.execute(
                """
                INSERT INTO conversations (
                    id,
                    assistant,
                    title,
                    created_at,
                    notebook_id,
                    last_activity_at,
                    updated_at,
                    active_leaf_id,
                    incognito
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
                """,
                (conv_id, assistant, title, created_at, notebook_id, created_at, created_at, incognito_int),
            )
        else:
            cursor.execute(
                """
                INSERT INTO conversations (
                    id,
                    assistant,
                    title,
                    created_at,
                    notebook_id,
                    last_activity_at,
                    updated_at,
                    active_leaf_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (conv_id, assistant, title, created_at, notebook_id, created_at, created_at),
            )
        conn.commit()
    finally:
        conn.close()

    return {
        "id": conv_id,
        "assistant": assistant,
        "title": title,
        "created_at": created_at,
        "updated_at": created_at,
        "notebook_id": notebook_id,
        "last_activity_at": created_at,
        "active_leaf_id": None,
        "incognito": bool(incognito),
        "suppressed_memory_ids": [],
    }


def get_conversation(conversation_id: str) -> Optional[dict[str, Any]]:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cols = {str(r["name"]) for r in cursor.execute("PRAGMA table_info(conversations)").fetchall()}
        select_extra = ""
        if "incognito" in cols:
            select_extra += ", incognito"
        if "suppressed_memory_ids_json" in cols:
            select_extra += ", suppressed_memory_ids_json"
        cursor.execute(
            f"""
            SELECT id, assistant, title, created_at, notebook_id, last_activity_at, updated_at, active_leaf_id{select_extra}
            FROM conversations
            WHERE id = ?
            """,
            (conversation_id,),
        )
        row = cursor.fetchone()
    finally:
        conn.close()

    if row is None:
        return None

    row_keys = set(row.keys())
    resolved_updated = row["updated_at"] or row["last_activity_at"] or row["created_at"]
    suppressed_ids: list[str] = []
    if "suppressed_memory_ids_json" in row_keys and row["suppressed_memory_ids_json"]:
        try:
            parsed = json.loads(row["suppressed_memory_ids_json"])
            if isinstance(parsed, list):
                suppressed_ids = [str(x) for x in parsed if str(x).strip()]
        except Exception:
            pass
    return {
        "id": row["id"],
        "assistant": row["assistant"],
        "title": row["title"],
        "created_at": row["created_at"],
        "updated_at": resolved_updated,
        "notebook_id": row["notebook_id"],
        "last_activity_at": resolved_updated,
        "active_leaf_id": int(row["active_leaf_id"]) if row["active_leaf_id"] is not None else None,
        "incognito": bool(row["incognito"]) if "incognito" in row_keys else False,
        "suppressed_memory_ids": suppressed_ids,
    }


def suppress_memory_for_conversation(conversation_id: str, memory_id: str) -> list[str]:
    """Add `memory_id` to the per-thread suppressed list so it is never injected in this chat."""
    clean_id = (memory_id or "").strip()
    if not clean_id:
        return []
    conn = get_connection()
    try:
        cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(conversations)").fetchall()}
        if "suppressed_memory_ids_json" not in cols:
            return []
        row = conn.execute(
            "SELECT suppressed_memory_ids_json FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Conversation '{conversation_id}' not found.")
        current: list[str] = []
        if row["suppressed_memory_ids_json"]:
            try:
                parsed = json.loads(row["suppressed_memory_ids_json"])
                if isinstance(parsed, list):
                    current = [str(x) for x in parsed if str(x).strip()]
            except Exception:
                pass
        if clean_id not in current:
            current.append(clean_id)
        conn.execute(
            "UPDATE conversations SET suppressed_memory_ids_json = ? WHERE id = ?",
            (json.dumps(current, ensure_ascii=False), conversation_id),
        )
        conn.commit()
        return current
    finally:
        conn.close()


def touch_conversation_activity(
    conversation_id: str,
    timestamp: Optional[str] = None,
) -> None:
    ts = timestamp or _utc_now_iso()
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE conversations
            SET last_activity_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (ts, ts, conversation_id),
        )
        conn.commit()
    finally:
        conn.close()


def set_conversation_notebook(
    conversation_id: str,
    notebook_id: Optional[int],
) -> bool:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE conversations
            SET notebook_id = ?
            WHERE id = ?
            """,
            (notebook_id, conversation_id),
        )
        updated = cursor.rowcount > 0
        conn.commit()
        return updated
    finally:
        conn.close()


def add_message(
    conversation_id: str,
    assistant: str,
    role: str,
    content: str,
    *,
    routed_via: Optional[str] = None,
    tool_calls_json: Optional[str] = None,
    tool_call_id: Optional[str] = None,
    name: Optional[str] = None,
    created_at: Optional[str] = None,
    parent_id: Any = _AUTO_PARENT,
    metadata: Optional[dict[str, Any]] = None,
) -> int:
    timestamp = created_at or _utc_now_iso()
    metadata_json = (
        json.dumps(metadata, ensure_ascii=False)
        if isinstance(metadata, dict) and metadata
        else None
    )
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT OR IGNORE INTO conversations (
                id,
                assistant,
                title,
                created_at,
                last_activity_at,
                updated_at,
                active_leaf_id
            )
            VALUES (?, ?, ?, ?, ?, ?, NULL)
            """,
            (conversation_id, assistant, "New Conversation", timestamp, timestamp, timestamp),
        )

        resolved_parent_id: Optional[int]
        if parent_id is _AUTO_PARENT:
            conv_row = cursor.execute(
                "SELECT active_leaf_id FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if conv_row is not None and conv_row["active_leaf_id"] is not None:
                resolved_parent_id = int(conv_row["active_leaf_id"])
            else:
                last_row = cursor.execute(
                    """
                    SELECT id
                    FROM messages
                    WHERE conversation_id = ?
                    ORDER BY id DESC
                    LIMIT 1
                    """,
                    (conversation_id,),
                ).fetchone()
                resolved_parent_id = int(last_row["id"]) if last_row is not None else None
        else:
            resolved_parent_id = int(parent_id) if parent_id is not None else None

        cursor.execute(
            """
            INSERT INTO messages (
                conversation_id,
                role,
                content,
                tool_calls_json,
                tool_call_id,
                name,
                routed_via,
                created_at,
                parent_id,
                metadata_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                conversation_id,
                role,
                content,
                tool_calls_json,
                tool_call_id,
                name,
                routed_via,
                timestamp,
                resolved_parent_id,
                metadata_json,
            ),
        )
        message_id = int(cursor.lastrowid)
        cursor.execute(
            """
            UPDATE conversations
            SET last_activity_at = ?, updated_at = ?, active_leaf_id = ?
            WHERE id = ?
            """,
            (timestamp, timestamp, message_id, conversation_id),
        )
        conn.commit()
        return message_id
    finally:
        conn.close()


def _row_to_message(
    row,
    images: Optional[list[dict[str, Any]]] = None,
    *,
    branch_index: Optional[int] = None,
    branch_count: Optional[int] = None,
    sibling_ids: Optional[list[int]] = None,
) -> dict[str, Any]:
    row_keys = set(row.keys())
    parent_val = row["parent_id"] if "parent_id" in row_keys else None
    msg: dict[str, Any] = {
        "id": int(row["id"]),
        "conversation_id": row["conversation_id"],
        "role": row["role"],
        "content": row["content"] or "",
        "tool_calls_json": row["tool_calls_json"],
        "tool_call_id": row["tool_call_id"],
        "name": row["name"],
        "routed_via": row["routed_via"],
        "created_at": row["created_at"],
        "parent_id": int(parent_val) if parent_val is not None else None,
    }
    raw_meta = row["metadata_json"] if "metadata_json" in row_keys else None
    if raw_meta:
        try:
            parsed_meta = json.loads(raw_meta)
            if isinstance(parsed_meta, dict):
                msg["metadata"] = parsed_meta
                if "incomplete" in parsed_meta:
                    msg["incomplete"] = bool(parsed_meta["incomplete"])
                if parsed_meta.get("incomplete_reason"):
                    msg["incomplete_reason"] = str(parsed_meta["incomplete_reason"])
                if "resume_available" in parsed_meta:
                    msg["resume_available"] = bool(parsed_meta["resume_available"])
                if isinstance(parsed_meta.get("web_sources"), list):
                    msg["web_sources"] = parsed_meta["web_sources"]
                if isinstance(parsed_meta.get("research_plan"), dict):
                    msg["research_plan"] = parsed_meta["research_plan"]
                if isinstance(parsed_meta.get("research_report"), dict):
                    msg["research_report"] = parsed_meta["research_report"]
                if isinstance(parsed_meta.get("attached_files"), list):
                    msg["attached_files"] = parsed_meta["attached_files"]
                if isinstance(parsed_meta.get("applied_memories"), list):
                    msg["applied_memories"] = parsed_meta["applied_memories"]
                if isinstance(parsed_meta.get("captured_memories"), dict):
                    msg["captured_memories"] = parsed_meta["captured_memories"]
        except Exception:
            pass
    if branch_index is not None:
        msg["branch_index"] = branch_index
    if branch_count is not None:
        msg["branch_count"] = branch_count
    if sibling_ids is not None:
        msg["sibling_ids"] = sibling_ids
    if images:
        msg["images"] = images
    return msg


def link_message_images(
    message_id: int,
    file_ids: list[str],
    conversation_id: str,
    notebook_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """Link uploaded image files to a chat message with inherited retention policy."""
    if not file_ids:
        return []
    retention_policy = "permanent" if notebook_id is not None else "ephemeral"
    now_iso = _utc_now_iso()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        for idx, fid in enumerate(file_ids):
            cursor.execute(
                """
                INSERT INTO message_images (
                    message_id,
                    file_id,
                    conversation_id,
                    notebook_id,
                    retention_policy,
                    sort_order,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (message_id, fid, conversation_id, notebook_id, retention_policy, idx, now_iso),
            )
        conn.commit()
    finally:
        conn.close()
    return get_images_for_messages([message_id]).get(message_id, [])


def copy_message_images(
    source_message_id: int,
    target_message_id: int,
    conversation_id: str,
    notebook_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """
    Preserve `message_images` attachments across edited branches by linking the
    existing `file_id`s onto `target_message_id` without duplicating disk blobs.
    """
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT file_id
            FROM message_images
            WHERE message_id = ?
            ORDER BY sort_order ASC, id ASC
            """,
            (int(source_message_id),),
        ).fetchall()
    finally:
        conn.close()

    file_ids = [str(r["file_id"]) for r in rows]
    if not file_ids:
        return []
    return link_message_images(
        target_message_id,
        file_ids,
        conversation_id,
        notebook_id=notebook_id,
    )


def get_image_records_for_messages(
    message_ids: list[int],
) -> dict[int, list[dict[str, Any]]]:
    """Internal helper returning linked image metadata including `stored_path`."""
    if not message_ids:
        return {}
    placeholders = ",".join("?" for _ in message_ids)
    conn = get_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT
                mi.message_id,
                mi.file_id,
                mi.retention_policy,
                mi.sort_order,
                f.filename,
                f.mime_type,
                f.size,
                f.stored_path
            FROM message_images mi
            JOIN files f ON f.id = mi.file_id
            WHERE mi.message_id IN ({placeholders})
            ORDER BY mi.message_id ASC, mi.sort_order ASC, mi.id ASC
            """,
            tuple(message_ids),
        ).fetchall()
    finally:
        conn.close()

    by_msg: dict[int, list[dict[str, Any]]] = {}
    for r in rows:
        mid = int(r["message_id"])
        by_msg.setdefault(mid, []).append(
            {
                "file_id": r["file_id"],
                "filename": r["filename"],
                "mime_type": r["mime_type"],
                "size": int(r["size"]),
                "url": f"/api/files/{r['file_id']}/content",
                "retention_policy": r["retention_policy"],
                "stored_path": r["stored_path"],
            }
        )
    return by_msg


def get_images_for_messages(
    message_ids: list[int],
) -> dict[int, list[dict[str, Any]]]:
    """Return public-safe image metadata (without disk `stored_path`) keyed by message_id."""
    internal = get_image_records_for_messages(message_ids)
    public: dict[int, list[dict[str, Any]]] = {}
    for mid, items in internal.items():
        public[mid] = [
            {
                "file_id": item["file_id"],
                "filename": item["filename"],
                "mime_type": item["mime_type"],
                "size": item["size"],
                "url": item["url"],
            }
            for item in items
        ]
    return public


def count_message_images_by_file_id(file_id: str) -> int:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM message_images WHERE file_id = ?",
            (file_id,),
        ).fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def _build_branch_maps(rows) -> tuple[dict[int, Any], dict[Optional[int], list[int]]]:
    by_id: dict[int, Any] = {}
    children_by_parent: dict[Optional[int], list[int]] = {}
    for row in rows:
        mid = int(row["id"])
        pid = int(row["parent_id"]) if row["parent_id"] is not None else None
        by_id[mid] = row
        children_by_parent.setdefault(pid, []).append(mid)
    return by_id, children_by_parent


def get_messages(
    conversation_id: str,
    *,
    include_all_branches: bool = False,
) -> list[dict[str, Any]]:
    """
    Return the active branch message path for `conversation_id` (ordered root -> leaf),
    with sibling branch metadata (`parent_id`, `branch_index`, `branch_count`, `sibling_ids`).
    Pass `include_all_branches=True` to return every message row across all branches.
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        conv_row = cursor.execute(
            "SELECT active_leaf_id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        rows = cursor.execute(
            """
            SELECT
                id,
                conversation_id,
                role,
                content,
                tool_calls_json,
                tool_call_id,
                name,
                routed_via,
                created_at,
                parent_id,
                metadata_json
            FROM messages
            WHERE conversation_id = ?
            ORDER BY id ASC
            """,
            (conversation_id,),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return []

    by_id, children_by_parent = _build_branch_maps(rows)

    if include_all_branches:
        selected_rows = list(rows)
    else:
        active_leaf_id = (
            int(conv_row["active_leaf_id"])
            if conv_row is not None and conv_row["active_leaf_id"] is not None
            else None
        )
        if active_leaf_id is None or active_leaf_id not in by_id:
            active_leaf_id = int(rows[-1]["id"])

        path_rows = []
        visited: set[int] = set()
        curr: Optional[int] = active_leaf_id
        while curr is not None and curr in by_id and curr not in visited:
            visited.add(curr)
            row = by_id[curr]
            path_rows.append(row)
            curr = int(row["parent_id"]) if row["parent_id"] is not None else None
        path_rows.reverse()
        selected_rows = path_rows

    msg_ids = [int(row["id"]) for row in selected_rows]
    images_map = get_images_for_messages(msg_ids) if msg_ids else {}

    result: list[dict[str, Any]] = []
    for row in selected_rows:
        mid = int(row["id"])
        pid = int(row["parent_id"]) if row["parent_id"] is not None else None
        siblings = children_by_parent.get(pid, [mid])
        b_index = siblings.index(mid) + 1 if mid in siblings else 1
        result.append(
            _row_to_message(
                row,
                images=images_map.get(mid),
                branch_index=b_index,
                branch_count=len(siblings),
                sibling_ids=list(siblings),
            )
        )
    return result


def get_conversation_messages(conversation_id: str) -> list[dict[str, Any]]:
    return get_messages(conversation_id)


def get_messages_paginated(
    conversation_id: str,
    *,
    before_id: Optional[int] = None,
    limit: int = 50,
) -> dict[str, Any]:
    """
    Keyset-paginated message fetch for `conversation_id`.
    Uses `WHERE conversation_id = ? AND id < ? ORDER BY id DESC LIMIT ?`
    (with `limit + 1` lookahead to compute `has_more`) and returns messages in
    chronological order (`ASC`).
    """
    safe_limit = max(1, min(int(limit), 200))
    fetch_limit = safe_limit + 1

    conn = get_connection()
    try:
        cursor = conn.cursor()
        if before_id is not None:
            rows = cursor.execute(
                """
                SELECT
                    id,
                    conversation_id,
                    role,
                    content,
                    tool_calls_json,
                    tool_call_id,
                    name,
                    routed_via,
                    created_at,
                    parent_id,
                    metadata_json
                FROM messages
                WHERE conversation_id = ? AND id < ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (conversation_id, int(before_id), fetch_limit),
            ).fetchall()
        else:
            rows = cursor.execute(
                """
                SELECT
                    id,
                    conversation_id,
                    role,
                    content,
                    tool_calls_json,
                    tool_call_id,
                    name,
                    routed_via,
                    created_at,
                    parent_id,
                    metadata_json
                FROM messages
                WHERE conversation_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (conversation_id, fetch_limit),
            ).fetchall()
    finally:
        conn.close()

    has_more = len(rows) > safe_limit
    page_rows = list(rows[:safe_limit])
    page_rows.reverse()  # chronological ASC

    msg_ids = [int(row["id"]) for row in page_rows]
    images_map = get_images_for_messages(msg_ids) if msg_ids else {}
    messages = [
        _row_to_message(row, images=images_map.get(int(row["id"])))
        for row in page_rows
    ]
    next_before_id = messages[0]["id"] if (has_more and messages) else None
    return {
        "messages": messages,
        "has_more": has_more,
        "next_before_id": next_before_id,
    }


def select_branch(conversation_id: str, message_id: int) -> dict[str, Any]:
    """
    Switch `conversation_id`'s active branch to the branch containing `message_id`.
    Walks downward from `message_id` via the latest descendant at each level to
    determine the new `active_leaf_id`, persists it, and returns the active path.
    """
    conn = get_connection()
    try:
        conv_row = conn.execute(
            "SELECT id FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if conv_row is None:
            raise ValueError("Conversation not found.")

        rows = conn.execute(
            """
            SELECT id, parent_id
            FROM messages
            WHERE conversation_id = ?
            ORDER BY id ASC
            """,
            (conversation_id,),
        ).fetchall()

        by_id, children_by_parent = _build_branch_maps(rows)
        target_id = int(message_id)
        if target_id not in by_id:
            raise ValueError("Message not found in this conversation.")

        # Descend to the latest leaf under `target_id`
        leaf_id = target_id
        visited: set[int] = {leaf_id}
        while True:
            children = children_by_parent.get(leaf_id)
            if not children:
                break
            next_id = children[-1]
            if next_id in visited:
                break
            visited.add(next_id)
            leaf_id = next_id

        conn.execute(
            """
            UPDATE conversations
            SET active_leaf_id = ?
            WHERE id = ?
            """,
            (leaf_id, conversation_id),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "conversation_id": conversation_id,
        "active_leaf_id": leaf_id,
        "messages": get_messages(conversation_id),
    }


def set_active_leaf(conversation_id: str, leaf_id: Optional[int]) -> None:
    """Directly update `conversations.active_leaf_id` (used internally when branching)."""
    conn = get_connection()
    try:
        conn.execute(
            """
            UPDATE conversations
            SET active_leaf_id = ?
            WHERE id = ?
            """,
            (leaf_id, conversation_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_message(message_id: int) -> Optional[dict[str, Any]]:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT
                id,
                conversation_id,
                role,
                content,
                tool_calls_json,
                tool_call_id,
                name,
                routed_via,
                created_at,
                parent_id,
                metadata_json
            FROM messages
            WHERE id = ?
            """,
            (message_id,),
        )
        row = cursor.fetchone()
    finally:
        conn.close()

    if row is None:
        return None

    images_map = get_images_for_messages([int(row["id"])])
    return _row_to_message(row, images=images_map.get(int(row["id"])))


def get_last_assistant_message(conversation_id: str) -> Optional[dict[str, Any]]:
    """Return the last assistant message along the currently active branch."""
    active_messages = get_messages(conversation_id)
    for msg in reversed(active_messages):
        if msg["role"] == "assistant" and not msg.get("tool_calls_json"):
            return msg
    for msg in reversed(active_messages):
        if msg["role"] == "assistant":
            return msg
    return None


def update_title(conversation_id: str, title: str) -> bool:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE conversations
            SET title = ?
            WHERE id = ?
            """,
            (title, conversation_id),
        )
        updated = cursor.rowcount > 0
        conn.commit()
        return updated
    finally:
        conn.close()


def rename_conversation(conversation_id: str, title: str) -> bool:
    return update_title(conversation_id, title)


def delete_conversation(conversation_id: str) -> bool:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            "DELETE FROM messages WHERE conversation_id = ?",
            (conversation_id,),
        )
        cursor.execute(
            "DELETE FROM conversations WHERE id = ?",
            (conversation_id,),
        )
        deleted = cursor.rowcount > 0
        conn.commit()
        return deleted
    finally:
        conn.close()


# ----------------------------
# Regeneration helpers
# ----------------------------

def get_next_regeneration_version(message_id: int) -> int:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT MAX(version)
            FROM message_regenerations
            WHERE message_id = ?
            """,
            (message_id,),
        )
        row = cursor.fetchone()
    finally:
        conn.close()

    if row is None or row[0] is None:
        return 1
    return int(row[0]) + 1


def save_regeneration(message_id: int, version: int, content: str) -> None:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO message_regenerations (message_id, version, content)
            VALUES (?, ?, ?)
            """,
            (message_id, version, content),
        )
        conn.commit()
    finally:
        conn.close()


def get_regenerations(message_id: int) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT version, content, created_at
            FROM message_regenerations
            WHERE message_id = ?
            ORDER BY version ASC
            """,
            (message_id,),
        )
        rows = cursor.fetchall()
    finally:
        conn.close()

    return [
        {
            "version": row["version"],
            "content": row["content"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


# ----------------------------
# Message helpers
# ----------------------------

def update_message(
    message_id: int,
    content: str,
    *,
    routed_via: Optional[str] = None,
    metadata: Optional[dict[str, Any]] = None,
    clear_metadata: bool = False,
) -> None:
    now_iso = _utc_now_iso()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        set_clauses = ["content = ?"]
        params: list[Any] = [content]
        if routed_via is not None:
            set_clauses.append("routed_via = ?")
            params.append(routed_via)
        if clear_metadata:
            set_clauses.append("metadata_json = NULL")
        elif metadata is not None:
            set_clauses.append("metadata_json = ?")
            params.append(json.dumps(metadata, ensure_ascii=False) if metadata else None)
        params.append(message_id)
        cursor.execute(f"UPDATE messages SET {', '.join(set_clauses)} WHERE id = ?", tuple(params))
        cursor.execute(
            """
            UPDATE conversations
            SET last_activity_at = ?, updated_at = ?
            WHERE id = (SELECT conversation_id FROM messages WHERE id = ?)
            """,
            (now_iso, now_iso, message_id),
        )
        conn.commit()
    finally:
        conn.close()


def delete_messages_after(conversation_id: str, message_id: int) -> None:
    now_iso = _utc_now_iso()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            DELETE FROM messages
            WHERE conversation_id = ?
              AND id > ?
            """,
            (conversation_id, message_id),
        )
        cursor.execute(
            """
            UPDATE conversations
            SET last_activity_at = ?, updated_at = ?, active_leaf_id = ?
            WHERE id = ?
            """,
            (now_iso, now_iso, message_id, conversation_id),
        )
        conn.commit()
    finally:
        conn.close()
