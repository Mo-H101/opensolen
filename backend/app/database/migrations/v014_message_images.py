"""
Phase 9 (v014): Message image attachments join table.

Links uploaded images stored in OpenSolen's SHA-256 deduplicated File Vault (`files`)
to chat messages (`messages`) without ever storing base64 payloads inside
`messages.content` or polluting `messages_fts`.
"""


def migrate(cursor):
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS message_images (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id INTEGER NOT NULL,
            file_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            notebook_id INTEGER,
            retention_policy TEXT NOT NULL DEFAULT 'ephemeral',
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE,
            FOREIGN KEY (file_id) REFERENCES files(id) ON DELETE CASCADE
        )
        """
    )

    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_message_images_message
        ON message_images(message_id, sort_order)
        """
    )

    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_message_images_file
        ON message_images(file_id)
        """
    )

    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_message_images_conv_retention
        ON message_images(conversation_id, retention_policy, notebook_id)
        """
    )
