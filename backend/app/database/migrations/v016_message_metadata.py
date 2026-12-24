"""
v016: Add `messages.metadata_json` for partial/incomplete message preservation
and `conversations.updated_at` synced with `last_activity_at` for strict recency ordering.
"""


def _column_exists(cursor, table: str, column: str) -> bool:
    rows = cursor.execute(f"PRAGMA table_info({table})").fetchall()
    return any(str(row["name"]) == column for row in rows)


def migrate(cursor):
    if not _column_exists(cursor, "messages", "metadata_json"):
        cursor.execute(
            """
            ALTER TABLE messages
            ADD COLUMN metadata_json TEXT
            """
        )

    if not _column_exists(cursor, "conversations", "updated_at"):
        cursor.execute(
            """
            ALTER TABLE conversations
            ADD COLUMN updated_at TEXT
            """
        )
        cursor.execute(
            """
            UPDATE conversations
            SET updated_at = COALESCE(last_activity_at, created_at)
            WHERE updated_at IS NULL
            """
        )
