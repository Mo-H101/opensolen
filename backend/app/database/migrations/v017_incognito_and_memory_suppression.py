"""
v017: Add `conversations.incognito` (ephemeral/incognito chat flag locked before first message)
and `conversations.suppressed_memory_ids_json` (per-thread suppressed memory IDs).
"""


def _column_exists(cursor, table: str, column: str) -> bool:
    rows = cursor.execute(f"PRAGMA table_info({table})").fetchall()
    return any(str(row["name"]) == column for row in rows)


def migrate(cursor):
    if not _column_exists(cursor, "conversations", "incognito"):
        cursor.execute(
            """
            ALTER TABLE conversations
            ADD COLUMN incognito INTEGER NOT NULL DEFAULT 0
            """
        )

    if not _column_exists(cursor, "conversations", "suppressed_memory_ids_json"):
        cursor.execute(
            """
            ALTER TABLE conversations
            ADD COLUMN suppressed_memory_ids_json TEXT
            """
        )
