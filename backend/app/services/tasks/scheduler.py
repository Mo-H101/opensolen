"""
APScheduler wrapper for OpenSolen recurring background tasks (`interval` and `cron`).
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from app.services.tasks.repository import (
    get_task,
    list_enabled_scheduled_tasks,
    mark_interrupted_runs_on_startup,
    update_task,
)
from app.services.tasks.runner import task_runner

logger = logging.getLogger("opensolen.tasks.scheduler")

VALID_SCHEDULE_TYPES: frozenset[str] = frozenset({"once", "interval", "cron"})


def validate_schedule(
    schedule_type: str,
    schedule_expr: Optional[str],
) -> tuple[str, Optional[str]]:
    """
    Validate and normalize `(schedule_type, schedule_expr)`.
    Raises `ValueError` on invalid input so API routes return a clean HTTP 400.
    """
    stype = (schedule_type or "once").strip().lower()
    if stype not in VALID_SCHEDULE_TYPES:
        raise ValueError(
            f"Invalid schedule_type '{schedule_type}'. Must be one of: once, interval, cron."
        )

    if stype == "once":
        return "once", None

    expr = (schedule_expr or "").strip()
    if not expr:
        raise ValueError(
            f"schedule_expr is required when schedule_type is '{stype}'."
        )

    if stype == "interval":
        try:
            minutes = int(expr)
        except ValueError as exc:
            raise ValueError(
                "Interval schedule_expr must be a positive integer number of minutes (e.g. '60')."
            ) from exc
        if minutes < 1 or minutes > 43200:
            raise ValueError(
                "Interval minutes must be between 1 and 43200 (30 days)."
            )
        return "interval", str(minutes)

    # cron (standard 5-field expression: minute hour day month day_of_week)
    fields = expr.split()
    if len(fields) != 5:
        raise ValueError(
            "Cron schedule_expr must be a standard 5-field cron expression (e.g. '0 8 * * *')."
        )
    from apscheduler.triggers.cron import CronTrigger

    try:
        CronTrigger.from_crontab(expr)
    except ValueError as exc:
        raise ValueError(f"Invalid cron expression '{expr}': {exc}") from exc

    return "cron", " ".join(fields)


def build_trigger(schedule_type: str, schedule_expr: Optional[str]):
    stype, expr = validate_schedule(schedule_type, schedule_expr)
    if stype == "interval" and expr is not None:
        from apscheduler.triggers.interval import IntervalTrigger

        return IntervalTrigger(minutes=int(expr))
    if stype == "cron" and expr is not None:
        from apscheduler.triggers.cron import CronTrigger

        return CronTrigger.from_crontab(expr)
    return None


DEFAULT_REMINDER_MISFIRE_GRACE_TIME = 60
DEFAULT_MAINTENANCE_MISFIRE_GRACE_TIME = 600


class TaskScheduler:
    """Manages APScheduler AsyncIOScheduler jobs synced with SQLite `tasks`."""

    def __init__(self) -> None:
        self._scheduler: Any = None

    @property
    def running(self) -> bool:
        return self._scheduler is not None and bool(self._scheduler.running)

    @staticmethod
    def resolve_misfire_grace_time(task: dict[str, Any]) -> int:
        """
        Return explicit `misfire_grace_time` in seconds:
        - 60s for reminders / standard user tasks
        - 300-3600s (default 600s) for maintenance / low-frequency jobs
        """
        explicit = task.get("misfire_grace_time")
        if isinstance(explicit, int) and explicit > 0:
            return explicit
        category = str(task.get("category") or task.get("kind") or "").strip().lower()
        title = str(task.get("title") or "").strip().lower()
        if category == "maintenance" or "maintenance" in title:
            return DEFAULT_MAINTENANCE_MISFIRE_GRACE_TIME
        return DEFAULT_REMINDER_MISFIRE_GRACE_TIME

    def startup(self) -> None:
        mark_interrupted_runs_on_startup()
        if self._scheduler is None:
            from apscheduler.schedulers.asyncio import AsyncIOScheduler

            self._scheduler = AsyncIOScheduler(
                job_defaults={
                    "coalesce": True,
                    "max_instances": 1,
                    "misfire_grace_time": DEFAULT_REMINDER_MISFIRE_GRACE_TIME,
                }
            )
        if not self._scheduler.running:
            self._scheduler.start()

        task_runner.set_on_run_finished(self._refresh_next_run_after_finish)

        for task in list_enabled_scheduled_tasks():
            try:
                self.sync_task(task)
            except Exception:
                logger.exception(
                    "Failed to schedule task %s (%s) on startup.",
                    task["id"],
                    task.get("title"),
                )

    def wakeup(self) -> bool:
        """Wake APScheduler after OS sleep/hibernate resume so due jobs re-evaluate immediately."""
        if self._scheduler is not None and self._scheduler.running:
            self._scheduler.wakeup()
            return True
        return False

    def shutdown(self, wait: bool = True) -> None:
        task_runner.set_on_run_finished(None)
        if self._scheduler is not None:
            if self._scheduler.running:
                try:
                    self._scheduler.shutdown(wait=wait)
                except Exception:
                    logger.debug("APScheduler shutdown raised while stopping.", exc_info=True)
            self._scheduler = None

    def get_job(self, task_id: str) -> Any:
        if self._scheduler is None:
            return None
        return self._scheduler.get_job(task_id)

    def get_next_run_at(self, task_id: str) -> Optional[str]:
        job = self.get_job(task_id)
        if job is None or job.next_run_time is None:
            return None
        return job.next_run_time.isoformat()

    def remove_task(self, task_id: str) -> None:
        if self._scheduler is not None and self._scheduler.get_job(task_id) is not None:
            self._scheduler.remove_job(task_id)

    def sync_task(self, task: dict[str, Any]) -> Optional[str]:
        """
        Add/update or remove the APScheduler job for `task` and persist its
        `next_run_at` timestamp into SQLite.
        """
        task_id = task["id"]
        stype = task.get("schedule_type", "once")
        expr = task.get("schedule_expr")
        enabled = bool(task.get("enabled", True))

        if not enabled or stype not in ("interval", "cron"):
            self.remove_task(task_id)
            update_task(task_id, next_run_at=None)
            return None

        trigger = build_trigger(stype, expr)
        if trigger is None:
            self.remove_task(task_id)
            update_task(task_id, next_run_at=None)
            return None

        if self._scheduler is None:
            # Scheduler not started yet (e.g., unit test without lifespan); still validate cleanly
            return None

        misfire_grace_time = self.resolve_misfire_grace_time(task)
        job = self._scheduler.add_job(
            self._on_scheduled_fire,
            trigger=trigger,
            id=task_id,
            args=[task_id],
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=misfire_grace_time,
        )
        next_run_iso = job.next_run_time.isoformat() if job.next_run_time else None
        update_task(task_id, next_run_at=next_run_iso)
        return next_run_iso

    def _refresh_next_run_after_finish(self, task_id: str) -> None:
        next_run_iso = self.get_next_run_at(task_id)
        if next_run_iso is not None:
            update_task(task_id, next_run_at=next_run_iso)

    async def _on_scheduled_fire(self, task_id: str) -> None:
        task = get_task(task_id)
        if task is None or not task["enabled"]:
            self.remove_task(task_id)
            return
        if task_runner.is_running(task_id):
            logger.info("Skipping scheduled trigger for task %s; already running.", task_id)
            return
        try:
            task_runner.run_task(task_id)
        except Exception:
            logger.exception("Scheduled execution failed to launch for task %s.", task_id)
        finally:
            self._refresh_next_run_after_finish(task_id)


task_scheduler = TaskScheduler()
