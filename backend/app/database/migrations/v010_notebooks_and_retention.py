def migrate(cursor):
    """
    Phase 5: Notebooks (Projects) & Sliding-Window Attachment Retention.
    - Create `notebooks` table.
    - Add `notebook_id` and `last_activity_at` to `conversations` (backfilled).
    - Add `notebook_id`, `conversation_id`, `retention_policy`, and `expired_at`
      to `knowledge_sources`.
    """
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS notebooks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            slug TEXT NOT NULL UNIQUE,
            description TEXT NOT NULL DEFAULT '',
            instructions TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )

    # 1. Alter conversations
    cursor.execute("PRAGMA table_info(conversations)")
    conv_columns = {row["name"] for row in cursor.fetchall()}

    if "notebook_id" not in conv_columns:
        cursor.execute(
            """
            ALTER TABLE conversations
            ADD COLUMN notebook_id INTEGER REFERENCES notebooks(id) ON DELETE SET NULL
            """
        )

    if "last_activity_at" not in conv_columns:
        cursor.execute(
            """
            ALTER TABLE conversations
            ADD COLUMN last_activity_at TEXT
            """
        )

    # Backfill last_activity_at from latest message timestamp or conversation created_at
    cursor.execute(
        """
        UPDATE conversations
        SET last_activity_at = COALESCE(
            (
                SELECT MAX(m.created_at)
                FROM messages m
                WHERE m.conversation_id = conversations.id
                  AND m.created_at IS NOT NULL
            ),
            conversations.created_at
        )
        WHERE last_activity_at IS NULL
        """
    )

    # 2. Alter knowledge_sources
    cursor.execute("PRAGMA table_info(knowledge_sources)")
    ks_columns = {row["name"] for row in cursor.fetchall()}

    if "notebook_id" not in ks_columns:
        cursor.execute(
            """
            ALTER TABLE knowledge_sources
            ADD COLUMN notebook_id INTEGER REFERENCES notebooks(id) ON DELETE CASCADE
            """
        )

    if "conversation_id" not in ks_columns:
        cursor.execute(
            """
            ALTER TABLE knowledge_sources
            ADD COLUMN conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL
            """
        )

    if "retention_policy" not in ks_columns:
        cursor.execute(
            """
            ALTER TABLE knowledge_sources
            ADD COLUMN retention_policy TEXT NOT NULL DEFAULT 'ephemeral'
            """
        )
        # Pre-existing Phase 3 Library uploads had no conversation_id and should remain permanent
        cursor.execute(
            """
            UPDATE knowledge_sources
            SET retention_policy = 'permanent'
            WHERE conversation_id IS NULL
            """
        )

    if "expired_at" not in ks_columns:
        cursor.execute(
            """
            ALTER TABLE knowledge_sources
            ADD COLUMN expired_at TEXT
            """
        )

    # Helpful indexes for Notebook & retention queries
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_conversations_notebook_id
        ON conversations (notebook_id)
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_knowledge_sources_notebook_id
        ON knowledge_sources (notebook_id)
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_knowledge_sources_retention
        ON knowledge_sources (retention_policy, conversation_id)
        """
    )
