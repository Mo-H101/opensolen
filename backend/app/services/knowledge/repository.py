from typing import Any, Optional

from app.database.database import get_connection

SOURCE_COLUMNS = """
    id,
    file_id,
    display_name,
    page_count,
    status,
    created_at,
    notebook_id,
    conversation_id,
    retention_policy,
    expired_at
"""


def add_source(
    *,
    source_id: str,
    file_id: str,
    display_name: str,
    page_count: int,
    status: str,
    created_at: str,
    notebook_id: Optional[int] = None,
    conversation_id: Optional[str] = None,
    retention_policy: str = "ephemeral",
) -> None:
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO knowledge_sources (
                id,
                file_id,
                display_name,
                page_count,
                status,
                created_at,
                notebook_id,
                conversation_id,
                retention_policy
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                source_id,
                file_id,
                display_name,
                page_count,
                status,
                created_at,
                notebook_id,
                conversation_id,
                retention_policy,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def list_sources(
    *,
    notebook_id: Optional[int] = None,
    conversation_id: Optional[str] = None,
    retention_policy: Optional[str] = None,
) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        clauses: list[str] = ["expired_at IS NULL"]
        params: list[Any] = []
        if notebook_id is not None:
            clauses.append("notebook_id = ?")
            params.append(int(notebook_id))
        if conversation_id is not None:
            clauses.append("conversation_id = ?")
            params.append(conversation_id)
        if retention_policy is not None:
            clauses.append("retention_policy = ?")
            params.append(retention_policy)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = conn.execute(
            f"""
            SELECT {SOURCE_COLUMNS}
            FROM knowledge_sources
            {where_sql}
            ORDER BY created_at DESC
            """,
            params,
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def list_sources_by_notebook(notebook_id: int) -> list[dict[str, Any]]:
    return list_sources(notebook_id=notebook_id)


def list_sources_by_conversation(conversation_id: str) -> list[dict[str, Any]]:
    if not conversation_id or not str(conversation_id).strip():
        return []
    return list_sources(conversation_id=str(conversation_id).strip())


def bind_sources_to_conversation(source_ids: list[str], conversation_id: str) -> int:
    """Attach standalone uploaded knowledge sources to `conversation_id` when unassigned."""
    cid = str(conversation_id or "").strip()
    cleaned = [str(sid).strip() for sid in (source_ids or []) if str(sid).strip()]
    if not cid or not cleaned:
        return 0
    conn = get_connection()
    try:
        placeholders = ",".join("?" for _ in cleaned)
        cursor = conn.execute(
            f"""
            UPDATE knowledge_sources
            SET conversation_id = ?
            WHERE id IN ({placeholders})
              AND conversation_id IS NULL
              AND notebook_id IS NULL
              AND expired_at IS NULL
            """,
            [cid, *cleaned],
        )
        conn.commit()
        return int(cursor.rowcount or 0)
    finally:
        conn.close()


def get_source(source_id: str) -> dict[str, Any] | None:
    conn = get_connection()
    try:
        row = conn.execute(
            f"""
            SELECT {SOURCE_COLUMNS}
            FROM knowledge_sources
            WHERE id = ?
            """,
            (source_id,),
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def get_source_by_file_id(file_id: str) -> dict[str, Any] | None:
    conn = get_connection()
    try:
        row = conn.execute(
            f"""
            SELECT {SOURCE_COLUMNS}
            FROM knowledge_sources
            WHERE file_id = ?
              AND expired_at IS NULL
            """,
            (file_id,),
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def get_source_for_scope(
    *,
    file_id: str,
    notebook_id: Optional[int] = None,
    conversation_id: Optional[str] = None,
    retention_policy: Optional[str] = None,
) -> dict[str, Any] | None:
    """
    Find an existing active knowledge_source matching the exact scope so
    uploading the same SHA-256 file in a Notebook vs. a standalone chat
    creates independent records with separate retention lifecycles.
    """
    conn = get_connection()
    try:
        clauses = ["file_id = ?", "expired_at IS NULL"]
        params: list[Any] = [file_id]

        if notebook_id is None:
            clauses.append("notebook_id IS NULL")
        else:
            clauses.append("notebook_id = ?")
            params.append(int(notebook_id))

        if conversation_id is None:
            clauses.append("conversation_id IS NULL")
        else:
            clauses.append("conversation_id = ?")
            params.append(conversation_id)

        if retention_policy is not None:
            clauses.append("retention_policy = ?")
            params.append(retention_policy)

        row = conn.execute(
            f"""
            SELECT {SOURCE_COLUMNS}
            FROM knowledge_sources
            WHERE {' AND '.join(clauses)}
            LIMIT 1
            """,
            params,
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def list_sources_by_file_id(file_id: str) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            f"""
            SELECT {SOURCE_COLUMNS}
            FROM knowledge_sources
            WHERE file_id = ?
            """,
            (file_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def count_sources_by_file_id(file_id: str) -> int:
    conn = get_connection()
    try:
        row = conn.execute(
            """
            SELECT COUNT(*)
            FROM knowledge_sources
            WHERE file_id = ?
              AND expired_at IS NULL
            """,
            (file_id,),
        ).fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def remove_source(source_id: str) -> None:
    conn = get_connection()
    try:
        conn.execute(
            "DELETE FROM knowledge_sources WHERE id = ?",
            (source_id,),
        )
        conn.commit()
    finally:
        conn.close()


def source_exists(source_id: str) -> bool:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT 1 FROM knowledge_sources WHERE id = ?",
            (source_id,),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def get_retention_counts() -> dict[str, int]:
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT retention_policy, COUNT(*) AS cnt
            FROM knowledge_sources
            WHERE expired_at IS NULL
            GROUP BY retention_policy
            """
        ).fetchall()
        counts = {"ephemeral": 0, "permanent": 0}
        for row in rows:
            policy = str(row["retention_policy"] or "ephemeral")
            counts[policy] = int(row["cnt"])
        return counts
    finally:
        conn.close()
