"""
Persistent per-conversation Live Browser state & navigation history store.

Stores active URL, page title, ordered history stack (capped at 50 entries),
history cursor index, and open/closed pane state in `conversation_browser_state`
inside the main SQLite database so closing the pane, switching chats, or
restarting OpenSolen restores the exact page and trail.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import sqlite3
from typing import Any, Literal, Optional
from urllib.parse import urlparse

from app.database.database import get_connection

MAX_BROWSER_HISTORY_ENTRIES = 50
_ALLOWED_SCHEMES = frozenset({"http", "https"})
_ALLOWED_SOURCES = frozenset({"user", "agent"})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_valid_browser_url(raw_url: str) -> bool:
    """Return True strictly for safe `http://` or `https://` URLs with a non-empty host."""
    cleaned = str(raw_url or "").strip()
    if not cleaned or len(cleaned) > 4096:
        return False
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return False
    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_SCHEMES:
        return False
    if not parsed.netloc or not (parsed.hostname or "").strip():
        return False
    return True


def _validate_optional_url(raw_url: str, *, field_name: str = "url") -> str:
    cleaned = str(raw_url or "").strip()
    if not cleaned:
        return ""
    if not is_valid_browser_url(cleaned):
        raise ValueError(f"Invalid {field_name}: only http:// and https:// URLs are allowed.")
    return cleaned


def sanitize_history_entries(
    entries: list[dict[str, Any]] | None,
    *,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """
    Validate and normalize browser history entries, capping to the most recent
    `MAX_BROWSER_HISTORY_ENTRIES` items.
    """
    if not entries:
        return []
    cleaned: list[dict[str, Any]] = []
    for item in entries:
        if not isinstance(item, dict):
            if strict:
                raise ValueError("Each history entry must be an object.")
            continue
        raw_url = str(item.get("url") or "").strip()
        if not is_valid_browser_url(raw_url):
            if strict:
                raise ValueError(
                    f"Invalid history URL '{raw_url[:80]}': only http:// and https:// URLs are allowed."
                )
            continue
        title = str(item.get("title") or "").strip()[:300]
        visited_at = str(item.get("visited_at") or "").strip() or _utc_now_iso()
        source_raw = str(item.get("source") or "user").strip().lower()
        source: Literal["user", "agent"] = "agent" if source_raw == "agent" else "user"
        cleaned.append(
            {
                "url": raw_url,
                "title": title,
                "visited_at": visited_at,
                "source": source,
            }
        )
    if len(cleaned) > MAX_BROWSER_HISTORY_ENTRIES:
        cleaned = cleaned[-MAX_BROWSER_HISTORY_ENTRIES:]
    return cleaned


def _default_state(conversation_id: str) -> dict[str, Any]:
    return {
        "conversation_id": conversation_id,
        "current_url": "",
        "current_title": "",
        "history": [],
        "history_index": -1,
        "is_open": False,
        "updated_at": "",
    }


def _ensure_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS conversation_browser_state (
            conversation_id TEXT PRIMARY KEY,
            current_url TEXT NOT NULL DEFAULT '',
            current_title TEXT NOT NULL DEFAULT '',
            history_json TEXT NOT NULL DEFAULT '[]',
            history_index INTEGER NOT NULL DEFAULT -1,
            is_open INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
        )
        """
    )


def _row_to_state(row: sqlite3.Row) -> dict[str, Any]:
    try:
        raw_hist = json.loads(row["history_json"] or "[]")
        history = sanitize_history_entries(raw_hist if isinstance(raw_hist, list) else [], strict=False)
    except (json.JSONDecodeError, TypeError, ValueError):
        history = []

    raw_idx = int(row["history_index"]) if row["history_index"] is not None else -1
    if not history:
        idx = -1
    else:
        idx = max(0, min(raw_idx, len(history) - 1))

    current_url = str(row["current_url"] or "").strip()
    if current_url and not is_valid_browser_url(current_url):
        current_url = ""
    if not current_url and 0 <= idx < len(history):
        current_url = history[idx]["url"]

    return {
        "conversation_id": str(row["conversation_id"]),
        "current_url": current_url,
        "current_title": str(row["current_title"] or "").strip()[:300],
        "history": history,
        "history_index": idx,
        "is_open": bool(int(row["is_open"] or 0)),
        "updated_at": str(row["updated_at"] or ""),
    }


def get_conversation_browser_state(conversation_id: str) -> dict[str, Any]:
    cid = str(conversation_id or "").strip()
    if not cid:
        return _default_state("")
    conn = get_connection()
    try:
        _ensure_table(conn)
        row = conn.execute(
            """
            SELECT conversation_id, current_url, current_title,
                   history_json, history_index, is_open, updated_at
            FROM conversation_browser_state
            WHERE conversation_id = ?
            """,
            (cid,),
        ).fetchone()
        if row is None:
            return _default_state(cid)
        return _row_to_state(row)
    finally:
        conn.close()


def save_conversation_browser_state(
    conversation_id: str,
    *,
    current_url: Optional[str] = None,
    current_title: Optional[str] = None,
    history: Optional[list[dict[str, Any]]] = None,
    history_index: Optional[int] = None,
    is_open: Optional[bool] = None,
) -> dict[str, Any]:
    cid = str(conversation_id or "").strip()
    if not cid:
        raise ValueError("conversation_id is required.")

    existing = get_conversation_browser_state(cid)

    next_url = (
        _validate_optional_url(current_url, field_name="current_url")
        if current_url is not None
        else existing["current_url"]
    )
    next_title = (
        str(current_title or "").strip()[:300]
        if current_title is not None
        else existing["current_title"]
    )
    next_history = (
        sanitize_history_entries(history, strict=True)
        if history is not None
        else list(existing["history"])
    )

    if history_index is not None:
        next_idx = int(history_index)
    elif history is not None:
        next_idx = len(next_history) - 1 if next_history else -1
    else:
        next_idx = existing["history_index"]

    if not next_history:
        next_idx = -1
    else:
        next_idx = max(0, min(next_idx, len(next_history) - 1))

    next_open = bool(is_open) if is_open is not None else bool(existing["is_open"])
    now = _utc_now_iso()

    conn = get_connection()
    try:
        _ensure_table(conn)
        conv_row = conn.execute(
            "SELECT id FROM conversations WHERE id = ?",
            (cid,),
        ).fetchone()
        if conv_row is None:
            return {
                "conversation_id": cid,
                "current_url": next_url,
                "current_title": next_title,
                "history": next_history,
                "history_index": next_idx,
                "is_open": next_open,
                "updated_at": now,
            }

        conn.execute(
            """
            INSERT INTO conversation_browser_state (
                conversation_id, current_url, current_title,
                history_json, history_index, is_open, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(conversation_id) DO UPDATE SET
                current_url = excluded.current_url,
                current_title = excluded.current_title,
                history_json = excluded.history_json,
                history_index = excluded.history_index,
                is_open = excluded.is_open,
                updated_at = excluded.updated_at
            """,
            (
                cid,
                next_url,
                next_title,
                json.dumps(next_history, ensure_ascii=False),
                next_idx,
                1 if next_open else 0,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "conversation_id": cid,
        "current_url": next_url,
        "current_title": next_title,
        "history": next_history,
        "history_index": next_idx,
        "is_open": next_open,
        "updated_at": now,
    }


def record_navigation(
    conversation_id: str,
    *,
    url: str,
    title: str = "",
    source: Literal["user", "agent"] = "agent",
    is_open: bool = True,
) -> Optional[dict[str, Any]]:
    """
    Append or update a navigation entry in `conversation_browser_state` for
    `conversation_id`, trimming any forward stack if the cursor was in the middle,
    deduplicating identical consecutive URLs, and capping to 50 entries.
    """
    cleaned_url = str(url or "").strip()
    if not is_valid_browser_url(cleaned_url):
        return None
    cleaned_title = str(title or "").strip()[:300]
    src: Literal["user", "agent"] = "agent" if source == "agent" else "user"
    now = _utc_now_iso()

    existing = get_conversation_browser_state(conversation_id)
    history = list(existing["history"])
    idx = int(existing["history_index"])

    if 0 <= idx < len(history) and history[idx]["url"] == cleaned_url:
        # Update title/timestamp in place without duplicating consecutive entry
        if cleaned_title:
            history[idx]["title"] = cleaned_title
        history[idx]["visited_at"] = now
        next_idx = idx
    else:
        if 0 <= idx < len(history) - 1:
            history = history[: idx + 1]
        history.append(
            {
                "url": cleaned_url,
                "title": cleaned_title,
                "visited_at": now,
                "source": src,
            }
        )
        if len(history) > MAX_BROWSER_HISTORY_ENTRIES:
            history = history[-MAX_BROWSER_HISTORY_ENTRIES:]
        next_idx = len(history) - 1

    return save_conversation_browser_state(
        conversation_id,
        current_url=cleaned_url,
        current_title=cleaned_title or (history[next_idx]["title"] if 0 <= next_idx < len(history) else ""),
        history=history,
        history_index=next_idx,
        is_open=is_open,
    )
