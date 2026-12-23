"""
Standardized SQLite WAL & FTS5 runtime PRAGMAs, periodic idle maintenance,
and graceful shutdown checkpointing (SPEC_06).

Shared by both the main relational database (`opensolen.db`) and the derived
Markdown memory index (`memory_index.db`).
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
import sqlite3
from typing import Any, Callable, Sequence

from app.core.config import settings

logger = logging.getLogger("opensolen.sqlite_tuning")

SQLITE_IDLE_MAINTENANCE_INTERVAL_SECONDS = 30 * 60  # 30 minutes
SQLITE_INCREMENTAL_VACUUM_PAGES = 200
SQLITE_FTS5_MERGE_PAGES = 100

# Strict allowlist of FTS5 virtual table names eligible for gradual merge.
_ALLOWED_FTS5_TABLES: frozenset[str] = frozenset({"messages_fts", "notes_fts"})


def apply_fresh_db_pragmas(conn: sqlite3.Connection) -> None:
    """
    Apply one-time structural PRAGMAs to a brand-new empty SQLite database.

    Must run BEFORE `PRAGMA journal_mode = WAL;` and before creating any tables.
    Never forces a blocking full `VACUUM` on existing user databases.
    """
    conn.execute("PRAGMA page_size = 4096;")
    conn.execute("PRAGMA auto_vacuum = INCREMENTAL;")


def apply_sqlite_runtime_pragmas(conn: sqlite3.Connection) -> None:
    """Apply SPEC_06 runtime WAL, memory ceiling, and safety PRAGMAs on every connection open."""
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA temp_store = MEMORY;")
    conn.execute("PRAGMA cache_size = -16000;")
    conn.execute("PRAGMA wal_autocheckpoint = 1000;")
    conn.execute("PRAGMA mmap_size = 0;")


def open_tuned_sqlite_connection(
    db_path: Path,
    *,
    timeout: float = 5.0,
    initialize_fresh: bool = True,
) -> sqlite3.Connection:
    """Open a `sqlite3.Connection` with `sqlite3.Row` and SPEC_06 PRAGMAs applied."""
    resolved = Path(db_path).resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    is_new = initialize_fresh and (not resolved.exists() or resolved.stat().st_size == 0)

    conn = sqlite3.connect(str(resolved), timeout=timeout)
    conn.row_factory = sqlite3.Row
    try:
        if is_new:
            apply_fresh_db_pragmas(conn)
        apply_sqlite_runtime_pragmas(conn)
        return conn
    except Exception:
        conn.close()
        raise


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def maintain_sqlite_database(
    db_path: Path,
    *,
    fts_tables: Sequence[str] = (),
    vacuum_pages: int = SQLITE_INCREMENTAL_VACUUM_PAGES,
    fts_merge_pages: int = SQLITE_FTS5_MERGE_PAGES,
) -> dict[str, Any]:
    """
    Run lightweight idle maintenance on a single SQLite database:
      1. `PRAGMA incremental_vacuum(200);` (only when `PRAGMA auto_vacuum == 2`)
      2. Gradual FTS5 merge `INSERT INTO <table>(<table>, rank) VALUES('merge', 100);`
         for each existing table in `fts_tables`.
    """
    resolved = Path(db_path).resolve()
    result: dict[str, Any] = {
        "db_path": str(resolved),
        "skipped": False,
        "auto_vacuum": None,
        "incremental_vacuum_ran": False,
        "fts_merged": [],
        "errors": [],
    }
    if not resolved.exists() or resolved.stat().st_size == 0:
        result["skipped"] = True
        return result

    conn = open_tuned_sqlite_connection(resolved, initialize_fresh=False)
    try:
        av_row = conn.execute("PRAGMA auto_vacuum;").fetchone()
        auto_vacuum_mode = int(av_row[0]) if av_row is not None else 0
        result["auto_vacuum"] = auto_vacuum_mode

        if auto_vacuum_mode == 2:
            pages = max(1, int(vacuum_pages))
            conn.execute(f"PRAGMA incremental_vacuum({pages});")
            result["incremental_vacuum_ran"] = True

        merge_budget = max(1, int(fts_merge_pages))
        for table_name in fts_tables:
            if table_name not in _ALLOWED_FTS5_TABLES:
                continue
            try:
                if _table_exists(conn, table_name):
                    conn.execute(
                        f"INSERT INTO {table_name}({table_name}, rank) VALUES('merge', ?);",
                        (merge_budget,),
                    )
                    result["fts_merged"].append(table_name)
            except Exception as exc:
                logger.warning("FTS5 gradual merge failed on %s (%s): %s", table_name, resolved.name, exc)
                result["errors"].append(f"{table_name}: {exc}")

        conn.commit()
    except sqlite3.OperationalError as exc:
        logger.warning("SQLite idle maintenance skipped due to lock/operational error on %s: %s", resolved.name, exc)
        result["errors"].append(str(exc))
    finally:
        conn.close()

    return result


def run_sqlite_idle_maintenance_sync(
    *,
    main_db_path: Path | None = None,
    memory_index_path: Path | None = None,
) -> dict[str, Any]:
    """Synchronous implementation of periodic idle maintenance for both SQLite databases."""
    main_path = Path(main_db_path) if main_db_path is not None else settings.database_path
    mem_path = Path(memory_index_path) if memory_index_path is not None else settings.memory_index_path

    main_res = maintain_sqlite_database(main_path, fts_tables=("messages_fts",))
    memory_res = maintain_sqlite_database(mem_path, fts_tables=("notes_fts",))
    return {
        "main_db": main_res,
        "memory_index_db": memory_res,
    }


async def run_sqlite_idle_maintenance(
    *,
    main_db_path: Path | None = None,
    memory_index_path: Path | None = None,
    is_busy: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """
    Async 30-minute periodic idle maintenance helper for both `opensolen.db` and `memory_index.db`.

    Skips gracefully if `is_busy()` reports active chat/indexing writes.
    """
    if is_busy is not None and is_busy():
        return {"skipped_busy": True}

    return await asyncio.to_thread(
        run_sqlite_idle_maintenance_sync,
        main_db_path=main_db_path,
        memory_index_path=memory_index_path,
    )


def run_sqlite_shutdown_checkpoint(conn: sqlite3.Connection) -> dict[str, Any]:
    """
    Execute graceful shutdown optimization and WAL truncation on an open connection:
      - `PRAGMA optimize;`
      - `PRAGMA wal_checkpoint(TRUNCATE);`
    """
    conn.execute("PRAGMA optimize;")
    row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE);").fetchone()
    if row is not None:
        return {
            "busy": int(row[0]),
            "log": int(row[1]),
            "checkpointed": int(row[2]),
        }
    return {"busy": 0, "log": 0, "checkpointed": 0}


def checkpoint_sqlite_database(db_path: Path) -> dict[str, Any]:
    """Open, optimize, WAL-checkpoint (TRUNCATE), and cleanly close a SQLite database file."""
    resolved = Path(db_path).resolve()
    if not resolved.exists() or resolved.stat().st_size == 0:
        return {"db_path": str(resolved), "skipped": True}

    conn = open_tuned_sqlite_connection(resolved, initialize_fresh=False)
    try:
        stats = run_sqlite_shutdown_checkpoint(conn)
        return {"db_path": str(resolved), "skipped": False, **stats}
    finally:
        conn.close()


def run_all_sqlite_shutdown_checkpoints(
    *,
    main_db_path: Path | None = None,
    memory_index_path: Path | None = None,
) -> dict[str, Any]:
    """Checkpoint both the main relational database and `memory_index.db` on shutdown."""
    main_path = Path(main_db_path) if main_db_path is not None else settings.database_path
    mem_path = Path(memory_index_path) if memory_index_path is not None else settings.memory_index_path

    results: dict[str, Any] = {}
    for key, target in (("main_db", main_path), ("memory_index_db", mem_path)):
        try:
            results[key] = checkpoint_sqlite_database(target)
        except Exception as exc:
            logger.warning("SQLite shutdown checkpoint failed for %s (%s): %s", key, target, exc)
            results[key] = {"db_path": str(target), "error": str(exc)}
    return results
