"""
SQLite repository for OpenSolen Background & Scheduled Tasks (`tasks` and `task_runs`).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from app.database.database import get_connection


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_plan(plan_json: Optional[str]) -> list[dict[str, str]]:
    if not plan_json:
        return []
    try:
        parsed = json.loads(plan_json)
        if isinstance(parsed, list):
            return parsed
    except json.JSONDecodeError:
        pass
    return []


def _serialize_run(row: Any) -> dict[str, Any]:
    data = dict(row)
    data["plan"] = _parse_plan(data.get("plan_json"))
    return data


def _serialize_task(
    row: Any,
    latest_run: Optional[dict[str, Any]] = None,
    run_count: int = 0,
) -> dict[str, Any]:
    data = dict(row)
    data["agent_mode"] = bool(data.get("agent_mode", 1))
    data["enabled"] = bool(data.get("enabled", 1))
    data["run_count"] = run_count
    data["latest_run"] = latest_run
    return data


def create_task(
    *,
    title: str,
    prompt: str,
    notebook_id: Optional[int] = None,
    model: str = "auto",
    agent_mode: bool = True,
    schedule_type: str = "once",
    schedule_expr: Optional[str] = None,
    enabled: bool = True,
    status: str = "idle",
    next_run_at: Optional[str] = None,
) -> dict[str, Any]:
    task_id = f"task_{uuid.uuid4().hex[:12]}"
    now = _utc_now()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO tasks (
                id, title, prompt, notebook_id, model, agent_mode,
                schedule_type, schedule_expr, enabled, status,
                last_run_at, next_run_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                task_id,
                title.strip(),
                prompt.strip(),
                notebook_id,
                (model or "auto").strip() or "auto",
                1 if agent_mode else 0,
                schedule_type,
                schedule_expr,
                1 if enabled else 0,
                status,
                next_run_at,
                now,
                now,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return get_task(task_id)  # type: ignore[return-value]


def get_task(task_id: str) -> Optional[dict[str, Any]]:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM tasks WHERE id = ?", (task_id,))
        row = cursor.fetchone()
        if row is None:
            return None

        cursor.execute(
            """
            SELECT * FROM task_runs
            WHERE task_id = ?
            ORDER BY started_at DESC
            LIMIT 1
            """,
            (task_id,),
        )
        latest_row = cursor.fetchone()
        latest_run = _serialize_run(latest_row) if latest_row else None

        cursor.execute(
            "SELECT COUNT(*) AS cnt FROM task_runs WHERE task_id = ?",
            (task_id,),
        )
        run_count = int(cursor.fetchone()["cnt"])
        return _serialize_task(row, latest_run=latest_run, run_count=run_count)
    finally:
        conn.close()


def list_tasks() -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT * FROM tasks
            ORDER BY updated_at DESC, created_at DESC
            """
        )
        task_rows = cursor.fetchall()
        if not task_rows:
            return []

        cursor.execute(
            """
            SELECT task_id, COUNT(*) AS cnt
            FROM task_runs
            GROUP BY task_id
            """
        )
        counts = {r["task_id"]: int(r["cnt"]) for r in cursor.fetchall()}

        # Fetch latest run per task
        cursor.execute(
            """
            SELECT r.*
            FROM task_runs r
            INNER JOIN (
                SELECT task_id, MAX(started_at) AS max_started
                FROM task_runs
                GROUP BY task_id
            ) latest
            ON r.task_id = latest.task_id AND r.started_at = latest.max_started
            """
        )
        latest_map: dict[str, dict[str, Any]] = {}
        for r in cursor.fetchall():
            latest_map[r["task_id"]] = _serialize_run(r)

        return [
            _serialize_task(
                row,
                latest_run=latest_map.get(row["id"]),
                run_count=counts.get(row["id"], 0),
            )
            for row in task_rows
        ]
    finally:
        conn.close()


def list_enabled_scheduled_tasks() -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT * FROM tasks
            WHERE enabled = 1 AND schedule_type IN ('interval', 'cron')
            ORDER BY created_at ASC
            """
        )
        return [_serialize_task(row) for row in cursor.fetchall()]
    finally:
        conn.close()


_UNSET = object()


def update_task(
    task_id: str,
    *,
    title: Any = _UNSET,
    prompt: Any = _UNSET,
    notebook_id: Any = _UNSET,
    model: Any = _UNSET,
    agent_mode: Any = _UNSET,
    schedule_type: Any = _UNSET,
    schedule_expr: Any = _UNSET,
    enabled: Any = _UNSET,
    status: Any = _UNSET,
    last_run_at: Any = _UNSET,
    next_run_at: Any = _UNSET,
) -> Optional[dict[str, Any]]:
    updates: list[str] = []
    params: list[Any] = []

    if title is not _UNSET:
        updates.append("title = ?")
        params.append(str(title).strip())
    if prompt is not _UNSET:
        updates.append("prompt = ?")
        params.append(str(prompt).strip())
    if notebook_id is not _UNSET:
        updates.append("notebook_id = ?")
        params.append(notebook_id)
    if model is not _UNSET:
        updates.append("model = ?")
        params.append((str(model) or "auto").strip() or "auto")
    if agent_mode is not _UNSET:
        updates.append("agent_mode = ?")
        params.append(1 if agent_mode else 0)
    if schedule_type is not _UNSET:
        updates.append("schedule_type = ?")
        params.append(schedule_type)
    if schedule_expr is not _UNSET:
        updates.append("schedule_expr = ?")
        params.append(schedule_expr)
    if enabled is not _UNSET:
        updates.append("enabled = ?")
        params.append(1 if enabled else 0)
    if status is not _UNSET:
        updates.append("status = ?")
        params.append(status)
    if last_run_at is not _UNSET:
        updates.append("last_run_at = ?")
        params.append(last_run_at)
    if next_run_at is not _UNSET:
        updates.append("next_run_at = ?")
        params.append(next_run_at)

    if not updates:
        return get_task(task_id)

    updates.append("updated_at = ?")
    params.append(_utc_now())
    params.append(task_id)

    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            f"UPDATE tasks SET {', '.join(updates)} WHERE id = ?",
            tuple(params),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return None
    finally:
        conn.close()
    return get_task(task_id)


def delete_task(task_id: str) -> bool:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        conn.commit()
        return cursor.rowcount > 0
    finally:
        conn.close()


def create_task_run(
    *,
    task_id: str,
    conversation_id: Optional[str],
    status: str = "running",
) -> dict[str, Any]:
    run_id = f"run_{uuid.uuid4().hex[:12]}"
    now = _utc_now()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO task_runs (
                id, task_id, conversation_id, status,
                plan_json, output_summary, error_message, started_at, finished_at
            )
            VALUES (?, ?, ?, ?, NULL, NULL, NULL, ?, NULL)
            """,
            (run_id, task_id, conversation_id, status, now),
        )
        conn.commit()
    finally:
        conn.close()
    return get_task_run(run_id)  # type: ignore[return-value]


def get_task_run(run_id: str) -> Optional[dict[str, Any]]:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM task_runs WHERE id = ?", (run_id,))
        row = cursor.fetchone()
        return _serialize_run(row) if row else None
    finally:
        conn.close()


def update_task_run(
    run_id: str,
    *,
    status: Any = _UNSET,
    plan: Any = _UNSET,
    plan_json: Any = _UNSET,
    output_summary: Any = _UNSET,
    error_message: Any = _UNSET,
    finished_at: Any = _UNSET,
) -> Optional[dict[str, Any]]:
    updates: list[str] = []
    params: list[Any] = []

    if status is not _UNSET:
        updates.append("status = ?")
        params.append(status)
    if plan is not _UNSET:
        updates.append("plan_json = ?")
        params.append(json.dumps(plan, ensure_ascii=False) if plan is not None else None)
    elif plan_json is not _UNSET:
        updates.append("plan_json = ?")
        params.append(plan_json)
    if output_summary is not _UNSET:
        updates.append("output_summary = ?")
        params.append(output_summary)
    if error_message is not _UNSET:
        updates.append("error_message = ?")
        params.append(error_message)
    if finished_at is not _UNSET:
        updates.append("finished_at = ?")
        params.append(finished_at)

    if not updates:
        return get_task_run(run_id)

    params.append(run_id)
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            f"UPDATE task_runs SET {', '.join(updates)} WHERE id = ?",
            tuple(params),
        )
        conn.commit()
        if cursor.rowcount == 0:
            return None
    finally:
        conn.close()
    return get_task_run(run_id)


def list_task_runs(task_id: str, limit: int = 30) -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT * FROM task_runs
            WHERE task_id = ?
            ORDER BY started_at DESC
            LIMIT ?
            """,
            (task_id, max(1, int(limit))),
        )
        return [_serialize_run(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def mark_interrupted_runs_on_startup() -> int:
    """
    Reset any runs left in `running` or `waiting_approval` from a previous
    server process so stale tasks never appear stuck after restart.
    """
    now = _utc_now()
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute(
            """
            UPDATE task_runs
            SET status = 'cancelled',
                error_message = COALESCE(error_message, 'Interrupted by server restart.'),
                finished_at = COALESCE(finished_at, ?)
            WHERE status IN ('running', 'waiting_approval')
            """,
            (now,),
        )
        affected = cursor.rowcount
        cursor.execute(
            """
            UPDATE tasks
            SET status = CASE WHEN enabled = 1 THEN 'idle' ELSE 'paused' END,
                updated_at = ?
            WHERE status IN ('running', 'waiting_approval')
            """,
            (now,),
        )
        conn.commit()
        return affected
    finally:
        conn.close()
