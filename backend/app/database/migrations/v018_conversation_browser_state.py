def migrate(cursor) -> None:
    """
    Create the `conversation_browser_state` table for persisting per-chat
    Live Browser active URL, page title, navigation history stack, and
    open/closed pane state across chat switches and app restarts.
    """
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS conversation_browser_state (
            conversation_id TEXT PRIMARY KEY,
            current_url TEXT NOT NULL DEFAULT '',
            current_title TEXT NOT NULL DEFAULT '',
            history_json TEXT NOT NULL DEFAULT '[]',
            history_index INTEGER NOT NULL DEFAULT -1,
            is_open INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
        )
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_conversation_browser_state_updated
            ON conversation_browser_state(updated_at DESC)
        """
    )
