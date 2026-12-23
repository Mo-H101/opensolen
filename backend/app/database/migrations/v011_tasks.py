def migrate(cursor):
    """
    Phase 6: Background & Scheduled Tasks (Gemini-Style Tasks).
    - Create `tasks` table for one-shot, interval, and cron background jobs.
    - Create `task_runs` table for run history, live plan state, and summaries.
    """
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            prompt TEXT NOT NULL,
            notebook_id INTEGER REFERENCES notebooks(id) ON DELETE SET NULL,
            model TEXT NOT NULL DEFAULT 'auto',
            agent_mode INTEGER NOT NULL DEFAULT 1,
            schedule_type TEXT NOT NULL DEFAULT 'once',
            schedule_expr TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL DEFAULT 'idle',
            last_run_at TEXT,
            next_run_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )

    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS task_runs (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
            status TEXT NOT NULL,
            plan_json TEXT,
            output_summary TEXT,
            error_message TEXT,
            started_at TEXT NOT NULL,
            finished_at TEXT
        )
        """
    )

    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_tasks_enabled_schedule
        ON tasks (enabled, schedule_type)
        """
    )
    cursor.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_task_runs_task_started
        ON task_runs (task_id, started_at DESC)
        """
    )
