"""
Lightweight host resource & ChromaDB 50k-chunk 8 GB RAM guard (SPEC_06 §4).

Zero external dependencies:
- Windows: Win32 `GlobalMemoryStatusEx` via `ctypes`.
- Linux/macOS fallback: `/proc/meminfo` or `os.sysconf`.
- Counts indexed ChromaDB chunks across knowledge + memory stores without
  eagerly importing `chromadb` (reads already-loaded collections in memory or
  falls back to lightweight read-only SQLite queries on `chroma.sqlite3`).
"""

from __future__ import annotations

import ctypes
import logging
import os
from pathlib import Path
import sqlite3
import sys
from typing import Any

from app.core.config import settings

logger = logging.getLogger("opensolen.system_resources")

CHROMA_RAM_WARNING_MAX_HOST_GB: float = 8.5
CHROMA_RAM_WARNING_CHUNK_THRESHOLD: int = 50_000


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_uint32),
        ("dwMemoryLoad", ctypes.c_uint32),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    ]


def get_host_ram_gb() -> float | None:
    """Return total physical host RAM in GiB (rounded to 2 decimals), or None if unavailable."""
    if sys.platform == "win32":
        try:
            status = _MEMORYSTATUSEX()
            status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                total_bytes = int(status.ullTotalPhys)
                if total_bytes > 0:
                    return round(total_bytes / (1024 ** 3), 2)
        except Exception:
            logger.debug("GlobalMemoryStatusEx failed.", exc_info=True)
            return None

    # Linux / WSL fallback via /proc/meminfo
    meminfo = Path("/proc/meminfo")
    if meminfo.is_file():
        try:
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        kb = int(parts[1])
                        if kb > 0:
                            return round(kb / (1024 ** 2), 2)
        except Exception:
            logger.debug("Reading /proc/meminfo failed.", exc_info=True)

    # POSIX sysconf fallback
    if hasattr(os, "sysconf"):
        try:
            page_size = int(os.sysconf("SC_PAGE_SIZE"))
            phys_pages = int(os.sysconf("SC_PHYS_PAGES"))
            if page_size > 0 and phys_pages > 0:
                return round((page_size * phys_pages) / (1024 ** 3), 2)
        except (ValueError, OSError):
            pass

    return None


def _count_chroma_sqlite_embeddings(chroma_dir: Path) -> int:
    """Count rows in ChromaDB's `chroma.sqlite3` `embeddings` table without importing chromadb."""
    db_file = Path(chroma_dir) / "chroma.sqlite3"
    if not db_file.is_file():
        return 0
    try:
        uri = f"file:{db_file.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=1.0)
        try:
            row = conn.execute("SELECT COUNT(*) FROM embeddings").fetchone()
            return int(row[0]) if row and row[0] is not None else 0
        finally:
            conn.close()
    except sqlite3.Error:
        return 0


def get_total_chroma_chunks(
    *,
    knowledge_dir: Path | None = None,
    memory_chroma_dir: Path | None = None,
) -> int:
    """
    Return total indexed ChromaDB chunks across knowledge + memory collections
    without eagerly importing `chromadb`.
    """
    total = 0

    # 1. Knowledge vector store (prefer in-memory collection only if already initialized)
    knowledge_counted = False
    if knowledge_dir is None:
        try:
            from app.services.knowledge import vector_store as knowledge_vs

            loaded_count = knowledge_vs.get_loaded_chunk_count()
            if loaded_count is not None:
                total += loaded_count
                knowledge_counted = True
        except Exception:
            pass

    if not knowledge_counted:
        k_dir = Path(knowledge_dir) if knowledge_dir is not None else settings.vector_db_path
        total += _count_chroma_sqlite_embeddings(k_dir)

    # 2. Memory engine vector store (prefer in-memory collection only if already initialized)
    memory_counted = False
    if memory_chroma_dir is None:
        try:
            from app.services.memory_engine import memory_engine

            vs = getattr(memory_engine, "_vector_store", None)
            if vs is not None:
                loaded_count = vs.get_loaded_chunk_count()
                if loaded_count is not None:
                    total += loaded_count
                    memory_counted = True
        except Exception:
            pass

    if not memory_counted:
        if memory_chroma_dir is not None:
            m_dir = Path(memory_chroma_dir)
        else:
            try:
                from app.services.memory_engine import memory_engine

                m_dir = memory_engine.chroma_dir
            except Exception:
                m_dir = settings.memory_index_path.parent / "memory_chroma"
        total += _count_chroma_sqlite_embeddings(m_dir)

    return max(0, int(total))


def evaluate_chroma_ram_warning(
    *,
    total_chunks: int | None = None,
    host_ram_gb: float | None = None,
    ram_threshold_gb: float = CHROMA_RAM_WARNING_MAX_HOST_GB,
    chunk_threshold: int = CHROMA_RAM_WARNING_CHUNK_THRESHOLD,
) -> dict[str, Any]:
    """
    Evaluate SPEC_06 §4 ChromaDB 50k-chunk warning on <= 8 GB RAM hosts.

    Returns a structured dictionary suitable for `GET /api/health` and
    `GET /api/dashboard/summary`.
    """
    ram_gb = get_host_ram_gb() if host_ram_gb is None else float(host_ram_gb)
    chunks = get_total_chroma_chunks() if total_chunks is None else max(0, int(total_chunks))
    threshold = max(1, int(chunk_threshold))

    active = ram_gb is not None and ram_gb <= float(ram_threshold_gb) and chunks >= threshold
    message: str | None = None
    if active and ram_gb is not None:
        message = (
            f"ChromaDB has {chunks:,} indexed chunks on a {ram_gb:.1f} GB RAM host "
            f"(threshold: {threshold:,} chunks on <= {ram_threshold_gb:.1f} GB RAM). "
            "Consider removing unused Knowledge Vault documents to keep RAM usage low."
        )
        logger.warning("SPEC_06 ChromaDB RAM guard triggered: %s", message)

    return {
        "active": active,
        "total_chunks": chunks,
        "host_ram_gb": round(ram_gb, 2) if ram_gb is not None else None,
        "threshold_chunks": threshold,
        "message": message,
    }
