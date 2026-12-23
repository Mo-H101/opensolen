from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3

from app.core.config import settings
from app.database.database import get_connection
from app.database.init_db import init_db
from app.database.sqlite_tuning import (
    maintain_sqlite_database,
    open_tuned_sqlite_connection,
    run_all_sqlite_shutdown_checkpoints,
    run_sqlite_idle_maintenance,
    run_sqlite_shutdown_checkpoint,
)
from app.services.memory_engine.frontmatter import ParsedNote
from app.services.memory_engine.index_db import MemoryIndexDB


def _read_pragmas(conn: sqlite3.Connection) -> dict[str, object]:
    return {
        "journal_mode": str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower(),
        "synchronous": int(conn.execute("PRAGMA synchronous;").fetchone()[0]),
        "busy_timeout": int(conn.execute("PRAGMA busy_timeout;").fetchone()[0]),
        "foreign_keys": int(conn.execute("PRAGMA foreign_keys;").fetchone()[0]),
        "temp_store": int(conn.execute("PRAGMA temp_store;").fetchone()[0]),
        "cache_size": int(conn.execute("PRAGMA cache_size;").fetchone()[0]),
        "wal_autocheckpoint": int(conn.execute("PRAGMA wal_autocheckpoint;").fetchone()[0]),
        "mmap_size": int(conn.execute("PRAGMA mmap_size;").fetchone()[0]),
        "page_size": int(conn.execute("PRAGMA page_size;").fetchone()[0]),
        "auto_vacuum": int(conn.execute("PRAGMA auto_vacuum;").fetchone()[0]),
    }


def _assert_spec06_pragmas(pragmas: dict[str, object], *, expect_incremental_vacuum: bool = True) -> None:
    assert pragmas["journal_mode"] == "wal"
    assert pragmas["synchronous"] == 1  # NORMAL
    assert pragmas["busy_timeout"] == 5000
    assert pragmas["foreign_keys"] == 1
    assert pragmas["temp_store"] == 2  # MEMORY
    assert pragmas["cache_size"] == -16000
    assert pragmas["wal_autocheckpoint"] == 1000
    assert pragmas["mmap_size"] == 0
    if expect_incremental_vacuum:
        assert pragmas["page_size"] == 4096
        assert pragmas["auto_vacuum"] == 2  # INCREMENTAL


def test_main_db_applies_all_spec06_pragmas_on_fresh_db(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "opensolen.db"
    monkeypatch.setattr(settings, "opensolen_db_path", str(db_path))

    init_db()

    conn = get_connection()
    try:
        pragmas = _read_pragmas(conn)
    finally:
        conn.close()

    _assert_spec06_pragmas(pragmas, expect_incremental_vacuum=True)


def test_memory_index_db_applies_all_spec06_pragmas_on_fresh_db(tmp_path: Path) -> None:
    idx_path = tmp_path / "memory_index.db"
    idx_db = MemoryIndexDB(idx_path)
    idx_db.init_schema()

    conn = idx_db.connect()
    try:
        pragmas = _read_pragmas(conn)
    finally:
        conn.close()

    _assert_spec06_pragmas(pragmas, expect_incremental_vacuum=True)


def test_existing_db_without_incremental_auto_vacuum_is_not_vacuumed(tmp_path: Path) -> None:
    legacy_db = tmp_path / "legacy.db"
    raw = sqlite3.connect(str(legacy_db))
    try:
        raw.execute("PRAGMA auto_vacuum = NONE;")
        raw.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, body TEXT);")
        raw.execute("INSERT INTO items (body) VALUES ('hello');")
        raw.commit()
    finally:
        raw.close()

    conn = open_tuned_sqlite_connection(legacy_db, initialize_fresh=True)
    try:
        pragmas = _read_pragmas(conn)
    finally:
        conn.close()

    _assert_spec06_pragmas(pragmas, expect_incremental_vacuum=False)
    assert pragmas["auto_vacuum"] == 0

    maint = maintain_sqlite_database(legacy_db, fts_tables=("messages_fts",))
    assert maint["skipped"] is False
    assert maint["auto_vacuum"] == 0
    assert maint["incremental_vacuum_ran"] is False
    assert maint["fts_merged"] == []
    assert maint["errors"] == []


def test_run_sqlite_idle_maintenance_on_populated_dbs(tmp_path: Path, monkeypatch) -> None:
    main_db_path = tmp_path / "opensolen.db"
    mem_db_path = tmp_path / "memory_index.db"
    monkeypatch.setattr(settings, "opensolen_db_path", str(main_db_path))
    monkeypatch.setattr(settings, "memory_index_db_path", str(mem_db_path))

    # Populate main DB (including messages_fts via migration triggers)
    init_db()
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO conversations (id, title) VALUES (?, ?)",
            ("conv-1", "SQLite Tuning Test"),
        )
        for i in range(5):
            conn.execute(
                "INSERT INTO messages (conversation_id, role, content) VALUES (?, ?, ?)",
                ("conv-1", "user", f"Message payload {i} for FTS5 merge test " + ("x" * 200)),
            )
        conn.commit()
    finally:
        conn.close()

    # Populate memory_index.db (including notes_fts)
    idx_db = MemoryIndexDB(mem_db_path)
    idx_db.init_schema()
    for i in range(3):
        parsed = ParsedNote(
            id=f"note-{i}",
            title=f"Memory Note {i}",
            permalink=f"memory-note-{i}",
            notebook="general",
            tags=["sqlite", "tuning"],
            aliases=[],
            note_type="note",
            parse_semantics=True,
            created_at="2026-12-22T00:00:00Z",
            updated_at="2026-12-22T00:00:00Z",
            body_md=f"Body content for note {i} with searchable keywords.",
            custom_meta={},
        )
        idx_db.upsert_note(
            parsed=parsed,
            rel_path=f"memory-note-{i}.md",
            mtime_ns=1_000_000 + i,
            size_bytes=128,
            sha256=f"hash-{i}",
            inline_tags=[],
            links=[],
        )

    # Busy guard check
    busy_res = asyncio.run(
        run_sqlite_idle_maintenance(
            main_db_path=main_db_path,
            memory_index_path=mem_db_path,
            is_busy=lambda: True,
        )
    )
    assert busy_res == {"skipped_busy": True}

    # Full idle maintenance pass
    res = asyncio.run(
        run_sqlite_idle_maintenance(
            main_db_path=main_db_path,
            memory_index_path=mem_db_path,
        )
    )
    assert res["main_db"]["skipped"] is False
    assert res["main_db"]["auto_vacuum"] == 2
    assert res["main_db"]["incremental_vacuum_ran"] is True
    assert res["main_db"]["fts_merged"] == ["messages_fts"]
    assert res["main_db"]["errors"] == []

    assert res["memory_index_db"]["skipped"] is False
    assert res["memory_index_db"]["auto_vacuum"] == 2
    assert res["memory_index_db"]["incremental_vacuum_ran"] is True
    assert res["memory_index_db"]["fts_merged"] == ["notes_fts"]
    assert res["memory_index_db"]["errors"] == []


def test_run_sqlite_shutdown_checkpoint_truncates_wal(tmp_path: Path, monkeypatch) -> None:
    main_db_path = tmp_path / "opensolen.db"
    mem_db_path = tmp_path / "memory_index.db"
    monkeypatch.setattr(settings, "opensolen_db_path", str(main_db_path))
    monkeypatch.setattr(settings, "memory_index_db_path", str(mem_db_path))

    init_db()
    idx_db = MemoryIndexDB(mem_db_path)
    idx_db.init_schema()

    # Perform writes so WAL frames exist
    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO conversations (id, title) VALUES (?, ?)",
            ("conv-wal", "WAL Checkpoint Test"),
        )
        conn.execute(
            "INSERT INTO messages (conversation_id, role, content) VALUES (?, ?, ?)",
            ("conv-wal", "user", "Checkpointing WAL content " * 50),
        )
        conn.commit()
        stats = run_sqlite_shutdown_checkpoint(conn)
        assert stats["busy"] == 0
    finally:
        conn.close()

    # Write to memory_index.db and run combined shutdown checkpoint helper
    parsed = ParsedNote(
        id="note-wal",
        title="WAL Memory Note",
        permalink="wal-memory-note",
        notebook="",
        tags=["wal"],
        aliases=[],
        note_type="note",
        parse_semantics=True,
        created_at="2026-12-22T00:00:00Z",
        updated_at="2026-12-22T00:00:00Z",
        body_md="Shutdown checkpoint verification body " * 40,
        custom_meta={},
    )
    idx_db.upsert_note(
        parsed=parsed,
        rel_path="wal-memory-note.md",
        mtime_ns=2_000_000,
        size_bytes=256,
        sha256="hash-wal",
        inline_tags=[],
        links=[],
    )

    all_res = run_all_sqlite_shutdown_checkpoints(
        main_db_path=main_db_path,
        memory_index_path=mem_db_path,
    )
    assert all_res["main_db"]["skipped"] is False
    assert all_res["main_db"]["busy"] == 0
    assert all_res["memory_index_db"]["skipped"] is False
    assert all_res["memory_index_db"]["busy"] == 0

    for db_file in (main_db_path, mem_db_path):
        wal_file = Path(f"{db_file}-wal")
        assert (not wal_file.exists()) or wal_file.stat().st_size == 0
