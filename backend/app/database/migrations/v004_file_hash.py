def migrate(cursor):
    """
    Add a file hash column to support duplicate document detection.
    """
    cursor.execute("""
        ALTER TABLE knowledge_sources
        ADD COLUMN file_hash TEXT
    """)
