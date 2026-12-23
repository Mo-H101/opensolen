def migrate(cursor):
    """
    Add OpenSolen tool-calling and routing metadata columns to messages:
    - tool_calls_json TEXT
    - tool_call_id TEXT
    - name TEXT
    - routed_via TEXT
    - created_at TEXT
    """
    cursor.execute("PRAGMA table_info(messages)")
    existing_columns = {row["name"] for row in cursor.fetchall()}

    new_columns = [
        ("tool_calls_json", "TEXT"),
        ("tool_call_id", "TEXT"),
        ("name", "TEXT"),
        ("routed_via", "TEXT"),
        ("created_at", "TEXT"),
    ]

    for col_name, col_type in new_columns:
        if col_name not in existing_columns:
            cursor.execute(
                f"ALTER TABLE messages ADD COLUMN {col_name} {col_type}"
            )
