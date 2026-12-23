"""
Phase 10 (v015): Tree-structured message branching (`< 1 / 2 >`).

Adds:
- `messages.parent_id` (nullable self-referencing FK to `messages(id)`)
- `conversations.active_leaf_id` (nullable pointer to the active branch leaf)
- `idx_messages_conv_parent` index on `(conversation_id, parent_id, id)`

Safely and idempotently backfills every existing linear conversation so that
`msg[i].parent_id = msg[i - 1].id` ordered by `(created_at ASC, id ASC)` and
sets `conversations.active_leaf_id` to the latest message, with zero lost or
orphaned rows.
"""


def _column_exists(cursor, table: str, column: str) -> bool:
    rows = cursor.execute(f"PRAGMA table_info({table})").fetchall()
    return any(str(row["name"]) == column for row in rows)


def migrate(cursor):
    if not _column_exists(cursor, "messages", "parent_id"):
        cursor.execute(
            """
            ALTER TABLE messages
            ADD COLUMN parent_id INTEGER REFERENCES messages(id) ON DELETE CASCADE
            """
        )

    if not _column_exists(cursor, "conversations", "active_leaf_id"):
        cursor.execute(
            """
            ALTER TABLE conversations
            ADD COLUMN active_leaf_id INTEGER
            """
        )

    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_messages_conv_parent
        ON messages(conversation_id, parent_id, id)
        """
    )

    # Idempotent linear backfill for existing conversations
    conv_rows = cursor.execute(
        "SELECT id, active_leaf_id FROM conversations"
    ).fetchall()

    for conv_row in conv_rows:
        conv_id = conv_row["id"]
        current_leaf = conv_row["active_leaf_id"]

        msg_rows = cursor.execute(
            """
            SELECT id, parent_id
            FROM messages
            WHERE conversation_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (conv_id,),
        ).fetchall()

        if not msg_rows:
            continue

        has_any_parent = any(row["parent_id"] is not None for row in msg_rows)
        if not has_any_parent and len(msg_rows) > 1:
            prev_id = int(msg_rows[0]["id"])
            for row in msg_rows[1:]:
                msg_id = int(row["id"])
                cursor.execute(
                    """
                    UPDATE messages
                    SET parent_id = ?
                    WHERE id = ?
                    """,
                    (prev_id, msg_id),
                )
                prev_id = msg_id

        if current_leaf is None:
            latest_id = int(msg_rows[-1]["id"])
            cursor.execute(
                """
                UPDATE conversations
                SET active_leaf_id = ?
                WHERE id = ?
                """,
                (latest_id, conv_id),
            )
