def migrate(cursor):
    """
    Add a file_id column to knowledge_sources.
    """
    cursor.execute("""
        ALTER TABLE knowledge_sources
        ADD COLUMN file_id TEXT
    """)
