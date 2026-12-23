from typing import Any

from app.database.database import get_connection


def create_file(
    file_id: str,
    filename: str,
    stored_path: str,
    mime_type: str,
    size: int,
    file_hash: str | None,
    created_at: str,
) -> None:
    conn = get_connection()
    try:
        conn.execute(
            """
            INSERT INTO files (
                id,
                filename,
                stored_path,
                mime_type,
                size,
                file_hash,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                file_id,
                filename,
                stored_path,
                mime_type,
                size,
                file_hash,
                created_at,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def get_file(file_id: str) -> dict[str, Any] | None:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM files WHERE id = ?",
            (file_id,),
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def get_file_by_hash(file_hash: str) -> dict[str, Any] | None:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT * FROM files WHERE file_hash = ?",
            (file_hash,),
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def list_files() -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM files ORDER BY created_at DESC"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def delete_file(file_id: str) -> None:
    conn = get_connection()
    try:
        conn.execute("DELETE FROM files WHERE id = ?", (file_id,))
        conn.commit()
    finally:
        conn.close()


def count_files_with_path(stored_path: str) -> int:
    conn = get_connection()
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM files WHERE stored_path = ?",
            (stored_path,),
        ).fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()


def count_files() -> int:
    conn = get_connection()
    try:
        row = conn.execute("SELECT COUNT(*) FROM files").fetchone()
        return int(row[0]) if row else 0
    finally:
        conn.close()
