from typing import Any, Optional

from app.database.database import get_connection


def get_conversations(
    *,
    notebook_id: Optional[int] = None,
    standalone_only: bool = False,
) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        where_clauses: list[str] = []
        params: list[Any] = []

        if notebook_id is not None:
            where_clauses.append("c.notebook_id = ?")
            params.append(int(notebook_id))
        elif standalone_only:
            where_clauses.append("c.notebook_id IS NULL")

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        cursor.execute(
            f"""
            SELECT
                c.id,
                c.assistant,
                c.title,
                c.created_at,
                c.notebook_id,
                COALESCE(c.updated_at, c.last_activity_at, MAX(m.created_at), c.created_at) AS last_activity_at,
                COALESCE(c.updated_at, c.last_activity_at, MAX(m.created_at), c.created_at) AS updated_at,
                COUNT(m.id) AS message_count
            FROM conversations c
            LEFT JOIN messages m ON m.conversation_id = c.id
            {where_sql}
            GROUP BY c.id
            ORDER BY COALESCE(c.updated_at, c.last_activity_at, MAX(m.created_at), c.created_at) DESC, c.rowid DESC
            """,
            params,
        )
        rows = cursor.fetchall()
    finally:
        conn.close()

    return [
        {
            "id": row["id"],
            "assistant": row["assistant"],
            "title": row["title"] or "New Conversation",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "last_activity_at": row["last_activity_at"],
            "notebook_id": row["notebook_id"],
            "message_count": row["message_count"],
        }
        for row in rows
    ]
