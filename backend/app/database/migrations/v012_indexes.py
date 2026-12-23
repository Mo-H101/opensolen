def migrate(cursor):
    """
    Phase 7: Composite indexes for hot conversation, message, Notebook,
    and sliding-window retention queries.
    """
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_messages_conv_created
        ON messages (conversation_id, created_at)
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_conversations_notebook_activity
        ON conversations (notebook_id, last_activity_at DESC)
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_knowledge_sources_notebook_retention
        ON knowledge_sources (notebook_id, retention_policy)
        """
    )
