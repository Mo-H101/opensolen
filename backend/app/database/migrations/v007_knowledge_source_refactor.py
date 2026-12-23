def migrate(cursor):
    """
    Refactor the knowledge_sources table:
    - Keep id, file_id
    - Rename name -> display_name
    - Remove type, path, file_hash
    """
    cursor.execute("""
        ALTER TABLE knowledge_sources
        RENAME TO knowledge_sources_old
    """)

    cursor.execute("""
        CREATE TABLE knowledge_sources (
            id TEXT PRIMARY KEY,
            file_id TEXT,
            display_name TEXT NOT NULL,
            page_count INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    cursor.execute("""
        INSERT INTO knowledge_sources (
            id,
            file_id,
            display_name,
            page_count,
            status,
            created_at
        )
        SELECT
            id,
            file_id,
            name,
            page_count,
            status,
            created_at
        FROM knowledge_sources_old
    """)

    cursor.execute("""
        DROP TABLE knowledge_sources_old
    """)
