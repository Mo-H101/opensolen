def migrate(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS message_regenerations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id INTEGER NOT NULL,
            version INTEGER NOT NULL,
            content TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (message_id)
                REFERENCES messages(id)
                ON DELETE CASCADE
        )
    """)
