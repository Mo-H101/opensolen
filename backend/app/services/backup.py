"""
Hardened One-Click Backup & Restore for OpenSolen v2.0 (Milestone 2.2 / SPEC_04).

Security guarantees:
1. Secret-scrubbed export:
   - Snapshots `opensolen.db` cleanly via SQLite `VACUUM INTO` (safe under WAL mode).
   - Packages `app.db`, `memories/` Markdown files, `notebooks/` metadata,
     sanitized `mcp_servers.json` (scrubbed via `SecretRedactor`), and
     `backup-manifest.json`.
   - NEVER exports `secrets.vault`, `.env`, `*.key`, or DPAPI blobs.
2. Hardened `.zip` extraction guard:
   - Exact top-level path allowlist (`backup-manifest.json`, `app.db`,
     `mcp_servers.json`, `memories/...`, `notebooks/...`).
   - Rejects `..` path traversal, absolute paths, drive letters (`C:`), colons `:`
     (NTFS Alternate Data Streams like `note.md:evil.exe`), Windows reserved
     device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`), and Info-ZIP
     symlinks (`stat.S_IFLNK` in `external_attr >> 16`).
   - Streaming 64 KB chunk reader (NEVER trusting `ZipInfo.file_size`) enforcing:
     * 50,000 max entries
     * 256 MB max per regular file
     * 1 GB max for `app.db`
     * 2 GB max total uncompressed bytes
     * 50:1 max compression ratio
   - Forces every external MCP server in restored `mcp_servers.json` to
     `"enabled": false`.
3. Weaponized SQLite `app.db` defense (`restore_sqlite_safely`):
   - Creates a pre-restore safety snapshot of the live DB before swapping.
   - Opens untrusted `app.db` read-only (`mode=ro`) with `SQLITE_DBCONFIG_DEFENSIVE`,
     `PRAGMA trusted_schema = OFF`, `PRAGMA mmap_size = 0`, `PRAGMA cell_size_check = ON`,
     `set_progress_handler` (50,000 VM ops cap), and deny-by-default `set_authorizer`
     allowing ONLY `SQLITE_SELECT`/`SQLITE_READ` on allowlisted tables/columns
     (explicitly blocking `SQLITE_ATTACH`, `SQLITE_DETACH`, DDL, triggers/views).
   - Audits `sqlite_schema` (rejecting unexpected triggers, views, virtual tables,
     or tables) and runs `PRAGMA integrity_check;`.
   - Copies allowlisted tables/columns row-by-row into a freshly migrated clean DB,
     rebuilds FTS5 (`messages_fts`), and rebuilds `memory_index.db` from restored
     Markdown files.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import stat
import tempfile
from typing import Any
from urllib.parse import quote as url_quote
import uuid
import zipfile

from app.brand import get_brand
from app.core.config import settings
from app.core.redaction import secret_redactor
from app.core.vault import atomic_write_bytes
from app.database.migrations.manager import (
    LATEST_DATABASE_VERSION,
    MIGRATIONS,
    get_database_version,
    set_database_version,
)
from app.database.sqlite_tuning import (
    open_tuned_sqlite_connection,
    run_sqlite_shutdown_checkpoint,
)
from app.services.memory_engine.index_db import MemoryIndexDB
from app.services.memory_engine.storage import WINDOWS_RESERVED_NAMES
from app.services.memory_engine.sync import incremental_sync_sync

logger = logging.getLogger("opensolen.backup")

BACKUP_SCHEMA_VERSION = 1
APP_VERSION = get_brand().version

# Streaming Zip-Bomb protection caps (SPEC_04)
ZIP_CHUNK_SIZE = 64 * 1024  # 64 KB
MAX_ZIP_ENTRIES = 50_000
MAX_REGULAR_FILE_BYTES = 256 * 1024 * 1024  # 256 MB
MAX_APP_DB_BYTES = 1 * 1024 * 1024 * 1024  # 1 GB
MAX_TOTAL_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB
MAX_COMPRESSION_RATIO = 50.0
RATIO_CHECK_MIN_BYTES = 16 * 1024  # Avoid false positives on tiny (<16 KB) metadata files

# SQLite defensive caps
SQLITE_PROGRESS_STEP = 1000
SQLITE_MAX_VM_OPS = 50_000

# Exact top-level allowlist for backup `.zip` archives
ALLOWED_TOP_LEVEL_FILES: frozenset[str] = frozenset(
    {
        "backup-manifest.json",
        "app.db",
        "mcp_servers.json",
    }
)
ALLOWED_TOP_LEVEL_DIRS: frozenset[str] = frozenset(
    {
        "memories",
        "notebooks",
    }
)
FORBIDDEN_FILENAMES: frozenset[str] = frozenset(
    {
        "secrets.vault",
        ".env",
        ".env.bak",
        "remote_session.key",
    }
)

# Exact allowlisted OpenSolen SQLite tables & columns (ordered for clean copy)
ALLOWED_TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "notebooks": (
        "id",
        "name",
        "slug",
        "description",
        "instructions",
        "created_at",
        "updated_at",
    ),
    "files": (
        "id",
        "filename",
        "stored_path",
        "mime_type",
        "size",
        "file_hash",
        "created_at",
    ),
    "conversations": (
        "id",
        "assistant",
        "title",
        "created_at",
        "notebook_id",
        "last_activity_at",
        "active_leaf_id",
    ),
    "messages": (
        "id",
        "conversation_id",
        "role",
        "content",
        "tool_calls_json",
        "tool_call_id",
        "name",
        "routed_via",
        "created_at",
        "parent_id",
    ),
    "message_regenerations": (
        "id",
        "message_id",
        "version",
        "content",
        "created_at",
    ),
    "knowledge_sources": (
        "id",
        "file_id",
        "display_name",
        "page_count",
        "status",
        "created_at",
        "notebook_id",
        "conversation_id",
        "retention_policy",
        "expired_at",
    ),
    "message_images": (
        "id",
        "message_id",
        "file_id",
        "conversation_id",
        "notebook_id",
        "retention_policy",
        "sort_order",
        "created_at",
    ),
    "tasks": (
        "id",
        "title",
        "prompt",
        "notebook_id",
        "model",
        "agent_mode",
        "schedule_type",
        "schedule_expr",
        "enabled",
        "status",
        "last_run_at",
        "next_run_at",
        "created_at",
        "updated_at",
    ),
    "task_runs": (
        "id",
        "task_id",
        "conversation_id",
        "status",
        "plan_json",
        "output_summary",
        "error_message",
        "started_at",
        "finished_at",
    ),
    "conversation_browser_state": (
        "conversation_id",
        "current_url",
        "current_title",
        "history_json",
        "history_index",
        "is_open",
        "updated_at",
    ),
}

ALLOWED_TABLES_ORDER: tuple[str, ...] = tuple(ALLOWED_TABLE_COLUMNS.keys())

KNOWN_SCHEMA_TABLES: frozenset[str] = frozenset(
    {
        *ALLOWED_TABLES_ORDER,
        "schema_version",
        "sqlite_sequence",
        "messages_fts",
        "messages_fts_config",
        "messages_fts_data",
        "messages_fts_docsize",
        "messages_fts_idx",
    }
)

KNOWN_SCHEMA_TRIGGERS: frozenset[str] = frozenset(
    {
        "trg_messages_fts_insert",
        "trg_messages_fts_delete",
        "trg_messages_fts_update",
    }
)

_SAFE_SQLITE_FUNCTIONS: frozenset[str] = frozenset(
    {
        "coalesce",
        "count",
        "length",
        "typeof",
        "ifnull",
        "nullif",
        "lower",
        "upper",
        "min",
        "max",
    }
)


class BackupError(Exception):
    """Base error for backup/restore operations."""


class BackupSecurityError(BackupError):
    """Raised when a backup archive or restored SQLite DB violates security checks."""


# ---------------------------------------------------------------------------
# 1. Secret-Scrubbed Backup Export
# ---------------------------------------------------------------------------


def _vacuum_into_snapshot(source_db: Path, dest_db: Path) -> None:
    """Create a consistent WAL-safe SQLite snapshot via `VACUUM INTO`."""
    resolved_src = Path(source_db).resolve()
    resolved_dest = Path(dest_db).resolve()
    resolved_dest.parent.mkdir(parents=True, exist_ok=True)
    if resolved_dest.exists():
        resolved_dest.unlink()

    conn = open_tuned_sqlite_connection(resolved_src, initialize_fresh=False)
    try:
        conn.execute("VACUUM INTO ?", (str(resolved_dest),))
    finally:
        conn.close()


def _sanitize_mcp_servers_dict(raw_data: Any, *, force_disable_all: bool = False) -> dict[str, Any]:
    """Scrub secrets from `mcp_servers.json` and optionally force all servers disabled."""
    if not isinstance(raw_data, dict):
        return {"servers": []}
    scrubbed = secret_redactor.redact_obj(raw_data)
    servers = scrubbed.get("servers")
    if not isinstance(servers, list):
        return {"servers": []}

    cleaned_servers: list[dict[str, Any]] = []
    for item in servers:
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        if force_disable_all:
            entry["enabled"] = False
        # Never export inline env secret values
        if isinstance(entry.get("env"), dict):
            entry["env"] = {
                str(k): "<redacted>" for k in entry["env"].keys()
            }
        cleaned_servers.append(entry)
    return {"servers": cleaned_servers}


def _extract_notebooks_metadata(db_path: Path) -> list[dict[str, Any]]:
    if not db_path.is_file():
        return []
    conn = sqlite3.connect(f"file:{url_quote(str(db_path.resolve()), safe=':/\\')}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='notebooks' LIMIT 1"
        ).fetchone()
        if not exists:
            return []
        rows = conn.execute(
            "SELECT id, name, slug, description, created_at, updated_at FROM notebooks ORDER BY id"
        ).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error:
        return []
    finally:
        conn.close()


def export_backup_zip(
    output_path: Path | None = None,
    *,
    db_path: Path | None = None,
    memories_dir: Path | None = None,
    mcp_config_path: Path | None = None,
) -> Path:
    """Create a secret-scrubbed `.zip` backup containing `VACUUM INTO` `app.db`,
    `memories/` Markdown files, `notebooks/metadata.json`, sanitized `mcp_servers.json`,
    and `backup-manifest.json`. NEVER includes `secrets.vault`, `.env`, or DPAPI blobs.
    """
    src_db = Path(db_path).resolve() if db_path is not None else settings.database_path
    src_memories = Path(memories_dir).resolve() if memories_dir is not None else settings.memories_path
    src_mcp = Path(mcp_config_path).resolve() if mcp_config_path is not None else settings.mcp_servers_config_path

    now = datetime.now(timezone.utc)
    if output_path is None:
        backups_dir = settings.backups_path
        backups_dir.mkdir(parents=True, exist_ok=True)
        stamp = now.strftime("%Y%m%d-%H%M%S")
        target_zip = (backups_dir / f"{get_brand().slug}-backup-{stamp}.zip").resolve()
    else:
        target_zip = Path(output_path).resolve()
        target_zip.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="opensolen_backup_export_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        snapshot_db = tmp_dir / "app.db"
        has_db = False
        if src_db.is_file() and src_db.stat().st_size > 0:
            _vacuum_into_snapshot(src_db, snapshot_db)
            has_db = True

        notebooks_meta = _extract_notebooks_metadata(snapshot_db) if has_db else []

        memory_files: list[tuple[Path, str]] = []
        if src_memories.is_dir():
            for candidate in sorted(src_memories.rglob("*.md")):
                if candidate.is_symlink() or not candidate.is_file():
                    continue
                if candidate.name.startswith(".") or candidate.name.startswith(".tmp."):
                    continue
                try:
                    rel = candidate.resolve().relative_to(src_memories).as_posix()
                except ValueError:
                    continue
                memory_files.append((candidate, f"memories/{rel}"))

        sanitized_mcp_bytes: bytes | None = None
        if src_mcp.is_file():
            try:
                raw_mcp = json.loads(src_mcp.read_text(encoding="utf-8"))
                sanitized_mcp = _sanitize_mcp_servers_dict(raw_mcp, force_disable_all=False)
                sanitized_mcp_bytes = json.dumps(sanitized_mcp, indent=2, ensure_ascii=False).encode("utf-8")
            except Exception as exc:
                logger.warning("Skipping invalid mcp_servers.json during backup export: %s", exc)

        manifest = {
            "schema_version": BACKUP_SCHEMA_VERSION,
            "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "app_version": APP_VERSION,
            "brand": get_brand().slug,
            "db_schema_version": LATEST_DATABASE_VERSION,
            "includes_db": has_db,
            "memory_file_count": len(memory_files),
            "notebook_count": len(notebooks_meta),
            "includes_mcp_servers": sanitized_mcp_bytes is not None,
        }

        staged_zip = tmp_dir / f".tmp.{uuid.uuid4().hex}.zip"
        with zipfile.ZipFile(staged_zip, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            zf.writestr("backup-manifest.json", json.dumps(manifest, indent=2, sort_keys=True))
            if has_db:
                zf.write(snapshot_db, arcname="app.db")
            zf.writestr(
                "notebooks/metadata.json",
                json.dumps({"notebooks": notebooks_meta}, indent=2, ensure_ascii=False),
            )
            if sanitized_mcp_bytes is not None:
                zf.writestr("mcp_servers.json", sanitized_mcp_bytes)
            for abs_path, arcname in memory_files:
                zf.write(abs_path, arcname=arcname)

        atomic_write_bytes(target_zip, staged_zip.read_bytes(), apply_dacl=False)

    return target_zip


# ---------------------------------------------------------------------------
# 2. Hardened `.zip` Extraction Guard
# ---------------------------------------------------------------------------


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    return stat.S_ISLNK(mode)


def validate_zip_member_path(raw_name: str) -> str:
    """Validate and normalize a backup archive member path.

    Rejects:
    - Empty names, control bytes, null bytes
    - Leading `/` or `\\`, drive letters (`C:`), ANY colon `:` (blocks NTFS ADS)
    - `..` or `.` segments (Zip-Slip)
    - Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`)
    - Non-allowlisted top-level paths or forbidden secret files (`secrets.vault`, `.env`)
    """
    if not raw_name or "\x00" in raw_name or any(ord(ch) < 32 for ch in raw_name):
        raise BackupSecurityError(f"Invalid archive member path: {raw_name!r}")

    if raw_name.startswith(("/", "\\")):
        raise BackupSecurityError(f"Absolute archive path rejected: {raw_name!r}")

    if ":" in raw_name:
        raise BackupSecurityError(
            f"Colon / NTFS Alternate Data Stream / drive path rejected: {raw_name!r}"
        )

    normalized = raw_name.replace("\\", "/")
    if normalized.endswith("/"):
        normalized = normalized.rstrip("/")
        if not normalized:
            raise BackupSecurityError("Empty directory entry rejected.")

    parts = normalized.split("/")
    for part in parts:
        if not part or part in (".", ".."):
            raise BackupSecurityError(f"Path traversal segment rejected: {raw_name!r}")
        if part.endswith((" ", ".")):
            raise BackupSecurityError(f"Trailing dot/space segment rejected: {raw_name!r}")
        stem = part.split(".", 1)[0].strip().lower()
        if stem in WINDOWS_RESERVED_NAMES:
            raise BackupSecurityError(f"Windows reserved device name rejected: {raw_name!r}")
        if part.lower() in FORBIDDEN_FILENAMES or part.lower().endswith(".vault"):
            raise BackupSecurityError(f"Forbidden secret artifact rejected in backup: {raw_name!r}")

    posix_path = PurePosixPath(*parts).as_posix()
    top = parts[0]

    if len(parts) == 1:
        if top not in ALLOWED_TOP_LEVEL_FILES and top not in ALLOWED_TOP_LEVEL_DIRS:
            raise BackupSecurityError(f"Disallowed top-level backup entry: {posix_path!r}")
    else:
        if top not in ALLOWED_TOP_LEVEL_DIRS:
            raise BackupSecurityError(f"Disallowed backup directory prefix: {posix_path!r}")
        if top == "memories" and not posix_path.lower().endswith(".md"):
            raise BackupSecurityError(f"Only .md files are allowed under memories/: {posix_path!r}")
        if top == "notebooks" and not posix_path.lower().endswith(".json"):
            raise BackupSecurityError(f"Only .json metadata files are allowed under notebooks/: {posix_path!r}")

    return posix_path


def validate_and_extract_backup_zip(
    zip_path: Path,
    extract_dir: Path,
    *,
    max_entries: int = MAX_ZIP_ENTRIES,
    max_regular_file_bytes: int = MAX_REGULAR_FILE_BYTES,
    max_app_db_bytes: int = MAX_APP_DB_BYTES,
    max_total_bytes: int = MAX_TOTAL_UNCOMPRESSED_BYTES,
    max_compression_ratio: float = MAX_COMPRESSION_RATIO,
    ratio_min_bytes: int = RATIO_CHECK_MIN_BYTES,
) -> dict[str, Any]:
    """Stream-validate and extract a backup `.zip` into *extract_dir* without trusting `ZipInfo.file_size`."""
    resolved_zip = Path(zip_path).resolve()
    resolved_root = Path(extract_dir).resolve()
    resolved_root.mkdir(parents=True, exist_ok=True)

    if not zipfile.is_zipfile(resolved_zip):
        raise BackupSecurityError("Uploaded file is not a valid ZIP archive.")

    extracted_files: list[str] = []
    total_bytes = 0

    with zipfile.ZipFile(resolved_zip, mode="r") as zf:
        infos = zf.infolist()
        if len(infos) > max_entries:
            raise BackupSecurityError(
                f"Backup archive exceeds maximum entry count ({len(infos)} > {max_entries})."
            )

        for info in infos:
            if _is_zip_symlink(info):
                raise BackupSecurityError(f"Symlink entry rejected in backup archive: {info.filename!r}")

            rel_posix = validate_zip_member_path(info.filename)
            if info.is_dir():
                target_dir = (resolved_root / Path(*rel_posix.split("/"))).resolve()
                if not target_dir.is_relative_to(resolved_root):
                    raise BackupSecurityError(f"Extracted directory escapes target root: {rel_posix!r}")
                target_dir.mkdir(parents=True, exist_ok=True)
                continue

            dest_path = (resolved_root / Path(*rel_posix.split("/"))).resolve()
            if not dest_path.is_relative_to(resolved_root):
                raise BackupSecurityError(f"Extracted file escapes target root: {rel_posix!r}")

            per_file_cap = max_app_db_bytes if rel_posix == "app.db" else max_regular_file_bytes
            dest_path.parent.mkdir(parents=True, exist_ok=True)

            entry_bytes = 0
            compressed_size = int(info.compress_size)
            try:
                with zf.open(info, mode="r") as src_stream, dest_path.open("wb") as dst_stream:
                    while True:
                        chunk = src_stream.read(ZIP_CHUNK_SIZE)
                        if not chunk:
                            break
                        chunk_len = len(chunk)
                        entry_bytes += chunk_len
                        total_bytes += chunk_len

                        if entry_bytes > per_file_cap:
                            raise BackupSecurityError(
                                f"Zip-bomb guard: '{rel_posix}' exceeded per-file cap ({per_file_cap} bytes)."
                            )
                        if total_bytes > max_total_bytes:
                            raise BackupSecurityError(
                                f"Zip-bomb guard: archive exceeded total uncompressed cap ({max_total_bytes} bytes)."
                            )
                        if (
                            info.compress_type != zipfile.ZIP_STORED
                            and entry_bytes >= ratio_min_bytes
                        ):
                            if compressed_size <= 0 or (entry_bytes / compressed_size) > max_compression_ratio:
                                raise BackupSecurityError(
                                    f"Zip-bomb guard: '{rel_posix}' exceeded max compression ratio ({max_compression_ratio}:1)."
                                )

                        dst_stream.write(chunk)
            except zipfile.BadZipFile as exc:
                raise BackupSecurityError(f"Corrupted or tampered ZIP member '{rel_posix}': {exc}") from exc

            extracted_files.append(rel_posix)

    return {
        "extracted_files": extracted_files,
        "total_bytes": total_bytes,
    }


# ---------------------------------------------------------------------------
# 3. Weaponized SQLite `app.db` Defense (`restore_sqlite_safely`)
# ---------------------------------------------------------------------------


def _build_strict_sqlite_authorizer(*, allow_schema_pragmas: bool = False):
    """Build a deny-by-default SQLite authorizer allowing ONLY SELECT/READ on allowlisted tables/columns."""

    def _authorizer(
        action: int,
        arg1: str | None,
        arg2: str | None,
        db_name: str | None,
        trigger_name: str | None,
    ) -> int:
        # Block any statement originating from a trigger or view
        if trigger_name:
            return sqlite3.SQLITE_DENY

        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK

        if action == sqlite3.SQLITE_READ:
            table = (arg1 or "").lower()
            col = (arg2 or "").lower()
            if table in ("sqlite_master", "sqlite_schema"):
                return sqlite3.SQLITE_OK
            if allow_schema_pragmas and table in (
                "messages_fts",
                "messages_fts_config",
                "messages_fts_data",
                "messages_fts_docsize",
                "messages_fts_idx",
                "schema_version",
                "sqlite_sequence",
            ):
                return sqlite3.SQLITE_OK
            allowed_cols = ALLOWED_TABLE_COLUMNS.get(table)
            if allowed_cols is not None and (not col or col in allowed_cols):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        if action == sqlite3.SQLITE_FUNCTION:
            fn = (arg2 or "").lower()
            if fn in _SAFE_SQLITE_FUNCTIONS:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        if action == sqlite3.SQLITE_PRAGMA and allow_schema_pragmas:
            pragma = (arg1 or "").lower()
            if pragma in ("integrity_check", "table_info", "data_version"):
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        # Explicitly deny ATTACH, DETACH, DDL, DML, and everything else
        return sqlite3.SQLITE_DENY

    return _authorizer


def open_defensive_readonly_sqlite(
    db_path: Path,
    *,
    max_vm_ops: int = SQLITE_MAX_VM_OPS,
) -> sqlite3.Connection:
    """Open an untrusted SQLite DB read-only with SPEC_04 defensive hardening applied."""
    resolved = Path(db_path).resolve()
    uri = f"file:{url_quote(str(resolved), safe=':/\\')}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        if hasattr(conn, "setconfig") and hasattr(sqlite3, "SQLITE_DBCONFIG_DEFENSIVE"):
            conn.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
        conn.execute("PRAGMA trusted_schema = OFF;")
        conn.execute("PRAGMA mmap_size = 0;")
        conn.execute("PRAGMA cell_size_check = ON;")

        ops_budget = max(SQLITE_PROGRESS_STEP, int(max_vm_ops))
        state = {"ticks": 0}
        max_ticks = max(1, ops_budget // SQLITE_PROGRESS_STEP)

        def _progress_handler() -> int:
            state["ticks"] += 1
            return 1 if state["ticks"] > max_ticks else 0

        conn.set_progress_handler(_progress_handler, SQLITE_PROGRESS_STEP)
        return conn
    except Exception:
        conn.close()
        raise


def audit_untrusted_sqlite_schema(conn: sqlite3.Connection) -> None:
    """Audit `sqlite_schema` first, then run `PRAGMA integrity_check;` on an untrusted read-only DB."""
    conn.set_authorizer(_build_strict_sqlite_authorizer(allow_schema_pragmas=True))
    try:
        schema_rows = conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_schema"
        ).fetchall()
    except sqlite3.DatabaseError as exc:
        raise BackupSecurityError(f"Restored SQLite database failed security audit: {exc}") from exc

    for row in schema_rows:
        obj_type = str(row["type"] or "").lower()
        name = str(row["name"] or "")
        sql = str(row["sql"] or "")

        if obj_type == "view":
            raise BackupSecurityError(f"Unexpected SQLite VIEW rejected in restored DB: {name!r}")

        if obj_type == "trigger":
            if name not in KNOWN_SCHEMA_TRIGGERS:
                raise BackupSecurityError(
                    f"Unexpected SQLite TRIGGER rejected in restored DB: {name!r}"
                )
            continue

        if obj_type == "table":
            if name not in KNOWN_SCHEMA_TABLES:
                raise BackupSecurityError(
                    f"Unexpected SQLite TABLE rejected in restored DB: {name!r}"
                )
            if "virtual table" in sql.lower() and name != "messages_fts":
                raise BackupSecurityError(
                    f"Unexpected SQLite VIRTUAL TABLE rejected in restored DB: {name!r}"
                )
            continue

        if obj_type == "index":
            tbl_name = str(row["tbl_name"] or "")
            if tbl_name not in KNOWN_SCHEMA_TABLES:
                raise BackupSecurityError(
                    f"Unexpected SQLite INDEX on unknown table rejected: {name!r} ({tbl_name!r})"
                )
            continue

        raise BackupSecurityError(f"Unexpected SQLite schema object type rejected: {obj_type!r} ({name!r})")

    try:
        integrity_rows = conn.execute("PRAGMA integrity_check;").fetchall()
        if not integrity_rows or [tuple(r) for r in integrity_rows] != [("ok",)]:
            raise BackupSecurityError(
                f"Restored SQLite database failed integrity_check: {[tuple(r) for r in integrity_rows]}"
            )
    except sqlite3.DatabaseError as exc:
        raise BackupSecurityError(f"Restored SQLite database failed integrity_check: {exc}") from exc


def _create_fresh_migrated_db(dest_path: Path) -> sqlite3.Connection:
    conn = open_tuned_sqlite_connection(dest_path, initialize_fresh=True)
    try:
        cur = conn.cursor()
        get_database_version(cur)
        for version, migration in MIGRATIONS:
            migration(cur)
            set_database_version(cur, version)
        conn.commit()
        return conn
    except Exception:
        conn.close()
        raise


def _remove_wal_sidecars(db_path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{db_path}{suffix}")
        if sidecar.exists():
            try:
                sidecar.unlink()
            except OSError:
                pass


def restore_sqlite_safely(
    untrusted_db_path: Path,
    live_db_path: Path,
    *,
    backups_dir: Path | None = None,
    max_vm_ops: int = SQLITE_MAX_VM_OPS,
) -> dict[str, Any]:
    """Defensively audit an untrusted SQLite DB, snapshot the live DB, copy only allowlisted
    tables & columns into a freshly migrated DB, rebuild FTS5, and atomically swap.
    """
    src_path = Path(untrusted_db_path).resolve()
    dst_path = Path(live_db_path).resolve()
    dst_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Pre-restore safety snapshot of current live DB
    snapshot_path: Path | None = None
    if dst_path.is_file() and dst_path.stat().st_size > 0:
        snap_root = Path(backups_dir).resolve() if backups_dir is not None else settings.backups_path
        snap_root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        snapshot_path = (snap_root / f"pre-restore-{stamp}-{uuid.uuid4().hex[:6]}.db").resolve()
        try:
            _vacuum_into_snapshot(dst_path, snapshot_path)
        except Exception:
            shutil.copy2(dst_path, snapshot_path)

    # 2. Open untrusted DB read-only + defensive PRAGMAs + progress handler + authorizer
    src_conn = open_defensive_readonly_sqlite(src_path, max_vm_ops=max_vm_ops)
    rows_copied: dict[str, int] = {}

    with tempfile.TemporaryDirectory(prefix="opensolen_sqlite_restore_") as tmp_dir_str:
        staged_clean_db = Path(tmp_dir_str) / "clean.db"
        try:
            audit_untrusted_sqlite_schema(src_conn)

            # Discover existing columns per allowlisted table while table_info pragma is permitted
            table_columns_to_copy: dict[str, list[str]] = {}
            for table in ALLOWED_TABLES_ORDER:
                info_rows = src_conn.execute(f'PRAGMA table_info("{table}")').fetchall()
                present_cols = {str(r["name"]) for r in info_rows}
                if not present_cols:
                    continue
                safe_cols = [c for c in ALLOWED_TABLE_COLUMNS[table] if c in present_cols]
                if safe_cols:
                    table_columns_to_copy[table] = safe_cols

            # Tighten authorizer further: pure SELECT/READ only (no PRAGMAs at all)
            src_conn.set_authorizer(_build_strict_sqlite_authorizer(allow_schema_pragmas=False))

            # 3. Create freshly migrated clean DB and copy allowlisted rows
            dst_conn = _create_fresh_migrated_db(staged_clean_db)
            try:
                dst_conn.execute("PRAGMA foreign_keys = OFF;")
                with dst_conn:
                    for table in ALLOWED_TABLES_ORDER:
                        cols = table_columns_to_copy.get(table)
                        if not cols:
                            rows_copied[table] = 0
                            continue
                        col_list = ", ".join(f'"{c}"' for c in cols)
                        placeholders = ", ".join("?" for _ in cols)
                        select_sql = f'SELECT {col_list} FROM "{table}"'
                        insert_sql = f'INSERT INTO "{table}" ({col_list}) VALUES ({placeholders})'

                        count = 0
                        cur = src_conn.execute(select_sql)
                        while True:
                            batch = cur.fetchmany(500)
                            if not batch:
                                break
                            dst_conn.executemany(
                                insert_sql,
                                [tuple(row[c] for c in cols) for row in batch],
                            )
                            count += len(batch)
                        rows_copied[table] = count

                    # Rebuild FTS5 index cleanly from copied messages
                    dst_conn.execute("INSERT INTO messages_fts(messages_fts) VALUES ('rebuild')")

                dst_conn.execute("PRAGMA foreign_keys = ON;")
                run_sqlite_shutdown_checkpoint(dst_conn)
            finally:
                dst_conn.close()
        except BackupSecurityError:
            raise
        except sqlite3.DatabaseError as exc:
            raise BackupSecurityError(f"Defensive SQLite restore rejected untrusted DB: {exc}") from exc
        finally:
            src_conn.close()

        # 4. Atomically swap staged clean DB into live_db_path
        _remove_wal_sidecars(dst_path)
        atomic_write_bytes(dst_path, staged_clean_db.read_bytes(), apply_dacl=False)
        _remove_wal_sidecars(dst_path)

    return {
        "pre_restore_snapshot": str(snapshot_path) if snapshot_path is not None else None,
        "rows_copied": rows_copied,
        "fts5_rebuilt": True,
    }


# ---------------------------------------------------------------------------
# 4. End-to-End Hardened Restore Orchestrator
# ---------------------------------------------------------------------------


def restore_backup_zip(
    zip_path: Path,
    *,
    live_db_path: Path | None = None,
    memories_dir: Path | None = None,
    memory_index_path: Path | None = None,
    mcp_config_path: Path | None = None,
    backups_dir: Path | None = None,
    max_entries: int = MAX_ZIP_ENTRIES,
    max_regular_file_bytes: int = MAX_REGULAR_FILE_BYTES,
    max_app_db_bytes: int = MAX_APP_DB_BYTES,
    max_total_bytes: int = MAX_TOTAL_UNCOMPRESSED_BYTES,
    max_compression_ratio: float = MAX_COMPRESSION_RATIO,
) -> dict[str, Any]:
    """Validate and restore a `.zip` backup:
    1. Hardened streaming extraction with Zip-Slip, ADS, reserved-name, symlink, and Zip-Bomb guards.
    2. Defensive SQLite restore of `app.db` (pre-restore snapshot + schema audit + FTS5 rebuild).
    3. Safe restore of `memories/*.md` and full rebuild of `memory_index.db`.
    4. Sanitized restore of `mcp_servers.json` with EVERY external MCP server forced to `"enabled": false`.
    """
    target_db = Path(live_db_path).resolve() if live_db_path is not None else settings.database_path
    target_memories = Path(memories_dir).resolve() if memories_dir is not None else settings.memories_path
    target_mem_index = (
        Path(memory_index_path).resolve()
        if memory_index_path is not None
        else settings.memory_index_path
    )
    target_mcp = (
        Path(mcp_config_path).resolve()
        if mcp_config_path is not None
        else settings.mcp_servers_config_path
    )

    with tempfile.TemporaryDirectory(prefix="opensolen_backup_restore_") as tmp_dir_str:
        extract_root = Path(tmp_dir_str)
        extract_info = validate_and_extract_backup_zip(
            zip_path,
            extract_root,
            max_entries=max_entries,
            max_regular_file_bytes=max_regular_file_bytes,
            max_app_db_bytes=max_app_db_bytes,
            max_total_bytes=max_total_bytes,
            max_compression_ratio=max_compression_ratio,
        )

        # Validate manifest if present
        manifest_file = extract_root / "backup-manifest.json"
        manifest: dict[str, Any] = {}
        if manifest_file.is_file():
            try:
                parsed_manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
                if not isinstance(parsed_manifest, dict):
                    raise BackupSecurityError("backup-manifest.json must be a JSON object.")
                manifest = parsed_manifest
            except BackupSecurityError:
                raise
            except Exception as exc:
                raise BackupSecurityError(f"Invalid backup-manifest.json: {exc}") from exc

        # 1. Restore SQLite DB defensively if present
        sqlite_result: dict[str, Any] | None = None
        staged_db = extract_root / "app.db"
        if staged_db.is_file():
            sqlite_result = restore_sqlite_safely(
                staged_db,
                target_db,
                backups_dir=backups_dir,
            )

        # 2. Restore memories Markdown files & rebuild memory_index.db
        restored_memories = 0
        staged_memories = extract_root / "memories"
        if staged_memories.is_dir():
            target_memories.mkdir(parents=True, exist_ok=True)
            for md_file in sorted(staged_memories.rglob("*.md")):
                if not md_file.is_file() or md_file.is_symlink():
                    continue
                rel = md_file.relative_to(staged_memories)
                dest_md = (target_memories / rel).resolve()
                if not dest_md.is_relative_to(target_memories.resolve()):
                    raise BackupSecurityError(f"Memory file escapes memories dir: {rel}")
                dest_md.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_bytes(dest_md, md_file.read_bytes(), apply_dacl=False)
                restored_memories += 1

        # Rebuild memory_index.db cleanly from restored Markdown files
        memory_index_rebuilt = False
        if target_memories.is_dir():
            if target_mem_index.exists():
                try:
                    target_mem_index.unlink()
                except OSError:
                    pass
                _remove_wal_sidecars(target_mem_index)
            index_db = MemoryIndexDB(target_mem_index)
            incremental_sync_sync(memories_root=target_memories, index_db=index_db)
            memory_index_rebuilt = True

        # 3. Restore sanitized mcp_servers.json with ALL servers forced to enabled=false
        mcp_restored = False
        staged_mcp = extract_root / "mcp_servers.json"
        if staged_mcp.is_file():
            try:
                raw_mcp = json.loads(staged_mcp.read_text(encoding="utf-8"))
            except Exception as exc:
                raise BackupSecurityError(f"Invalid mcp_servers.json in backup: {exc}") from exc
            sanitized_mcp = _sanitize_mcp_servers_dict(raw_mcp, force_disable_all=True)
            atomic_write_bytes(
                target_mcp,
                json.dumps(sanitized_mcp, indent=2, ensure_ascii=False).encode("utf-8"),
                apply_dacl=False,
            )
            mcp_restored = True

    return {
        "restored": True,
        "manifest": manifest,
        "extracted_count": len(extract_info["extracted_files"]),
        "total_bytes": extract_info["total_bytes"],
        "sqlite": sqlite_result,
        "restored_memories": restored_memories,
        "memory_index_rebuilt": memory_index_rebuilt,
        "mcp_servers_restored": mcp_restored,
    }
