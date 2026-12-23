from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from app.database.database import get_connection
from app.database.migrations.manager import LATEST_DATABASE_VERSION
from app.services.chat.conversation import add_message, create_conversation, get_messages
from app.services.tasks.repository import create_task, list_tasks


def test_clean_migrations_tables_and_hot_indexes():
    conn = get_connection()
    try:
        version_row = conn.execute("SELECT version FROM schema_version LIMIT 1").fetchone()
        assert version_row is not None
        assert int(version_row["version"]) == LATEST_DATABASE_VERSION

        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        expected_tables = {
            "conversations",
            "messages",
            "message_regenerations",
            "files",
            "knowledge_sources",
            "notebooks",
            "tasks",
            "task_runs",
        }
        assert expected_tables.issubset(tables)

        indexes = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
        expected_indexes = {
            "idx_messages_conv_created",
            "idx_conversations_notebook_activity",
            "idx_knowledge_sources_notebook_retention",
        }
        assert expected_indexes.issubset(indexes)
    finally:
        conn.close()


def test_sqlite_wal_foreign_keys_and_busy_timeout_pragmas():
    conn = get_connection()
    try:
        journal = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
        fk = int(conn.execute("PRAGMA foreign_keys;").fetchone()[0])
        busy = int(conn.execute("PRAGMA busy_timeout;").fetchone()[0])
        assert journal == "wal"
        assert fk == 1
        assert busy >= 5000
    finally:
        conn.close()


def test_concurrent_sqlite_writes_never_lock():
    conv = create_conversation(title="Concurrent Chat")

    def _worker(idx: int) -> int:
        msg_id = add_message(conv["id"], "auto", "user", f"Concurrent message {idx}")
        create_task(title=f"Concurrent Task {idx}", prompt=f"Prompt {idx}")
        return msg_id

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_worker, range(24)))

    assert len(results) == 24
    assert len(get_messages(conv["id"])) == 24
    assert len(list_tasks()) == 24
