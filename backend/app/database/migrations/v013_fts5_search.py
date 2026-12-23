"""
Phase 8 (v013): SQLite FTS5 cross-chat full-text search index for messages.

Creates an external-content FTS5 virtual table (`messages_fts`) synchronized
automatically via AFTER INSERT / AFTER UPDATE / AFTER DELETE triggers on
`messages`, and safely backfills existing rows via FTS5's idempotent `rebuild`
command.
"""


def migrate(cursor):
    cursor.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
            content,
            content='messages',
            content_rowid='id',
            tokenize='unicode61'
        )
        """
    )

    cursor.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_messages_fts_insert
        AFTER INSERT ON messages
        BEGIN
            INSERT INTO messages_fts(rowid, content)
            VALUES (new.id, COALESCE(new.content, ''));
        END
        """
    )

    cursor.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_messages_fts_delete
        AFTER DELETE ON messages
        BEGIN
            INSERT INTO messages_fts(messages_fts, rowid, content)
            VALUES ('delete', old.id, COALESCE(old.content, ''));
        END
        """
    )

    cursor.execute(
        """
        CREATE TRIGGER IF NOT EXISTS trg_messages_fts_update
        AFTER UPDATE ON messages
        BEGIN
            INSERT INTO messages_fts(messages_fts, rowid, content)
            VALUES ('delete', old.id, COALESCE(old.content, ''));
            INSERT INTO messages_fts(rowid, content)
            VALUES (new.id, COALESCE(new.content, ''));
        END
        """
    )

    # Idempotent backfill of any existing messages
    cursor.execute("INSERT INTO messages_fts(messages_fts) VALUES ('rebuild')")
