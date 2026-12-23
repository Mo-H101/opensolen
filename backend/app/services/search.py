"""
Cross-chat SQLite FTS5 full-text search service for OpenSolen.

Safely sanitizes arbitrary user input (quotes, wildcards, hyphens, colons,
parentheses, boolean keywords) so FTS5 MATCH queries never raise SQLite
operational errors.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any, Optional

from app.database.database import get_connection

# Extract unicode word-like runs (letters, digits, underscores) so punctuation
# such as quotes, hyphens, colons, wildcards, or parentheses cannot break FTS5 syntax.
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def sanitize_fts5_query(raw_query: str) -> str:
    """
    Convert arbitrary user text into a safe FTS5 MATCH expression.

    Each extracted token is double-quoted and suffixed with `*` for prefix
    matching (e.g. `pyth` matches `python`), neutralizing FTS5 operators
    (`AND`, `OR`, `NOT`, `NEAR`, `:`, `-`, `*`, `"`, `(`, `)`, `^`).
    Returns an empty string when no searchable tokens remain.
    """
    if not raw_query or not raw_query.strip():
        return ""

    tokens = _TOKEN_RE.findall(raw_query)
    if not tokens:
        return ""

    # Cap token count to avoid overly complex FTS5 query plans
    safe_terms = []
    for tok in tokens[:24]:
        escaped = tok.replace('"', '""')
        safe_terms.append(f'"{escaped}"*')
    return " ".join(safe_terms)


def search_messages(
    query: str,
    *,
    limit: int = 20,
    notebook_id: Optional[int] = None,
) -> list[dict[str, Any]]:
    """
    Search user and assistant messages across conversations using FTS5 BM25 ranking.
    """
    fts_query = sanitize_fts5_query(query)
    if not fts_query:
        return []

    bounded_limit = max(1, min(int(limit), 100))

    sql_parts = [
        """
        SELECT
            m.id AS message_id,
            m.conversation_id AS conversation_id,
            COALESCE(c.title, 'New Conversation') AS conversation_title,
            c.notebook_id AS notebook_id,
            m.role AS role,
            m.created_at AS created_at,
            snippet(messages_fts, 0, '<mark>', '</mark>', '…', 24) AS snippet,
            bm25(messages_fts) AS rank
        FROM messages_fts
        JOIN messages m ON m.id = messages_fts.rowid
        JOIN conversations c ON c.id = m.conversation_id
        WHERE messages_fts MATCH ?
          AND m.role IN ('user', 'assistant')
        """
    ]
    params: list[Any] = [fts_query]

    if notebook_id is not None:
        sql_parts.append("AND c.notebook_id = ?")
        params.append(int(notebook_id))

    sql_parts.append("ORDER BY bm25(messages_fts), m.created_at DESC LIMIT ?")
    params.append(bounded_limit)

    sql = "\n".join(sql_parts)

    conn = get_connection()
    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()

    return [
        {
            "message_id": int(row["message_id"]),
            "conversation_id": str(row["conversation_id"]),
            "conversation_title": str(row["conversation_title"]),
            "notebook_id": row["notebook_id"],
            "role": str(row["role"]),
            "created_at": row["created_at"],
            "snippet": str(row["snippet"] or ""),
            "rank": float(row["rank"]) if row["rank"] is not None else 0.0,
        }
        for row in rows
    ]
