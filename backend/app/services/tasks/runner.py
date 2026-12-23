"""
Async background task runner for OpenSolen Phase 6.

Executes one-shot and scheduled tasks in the background while reusing OpenSolen's
real prompt builder, Notebook/RAG grounding, MCP tools, Agent Mode loop, and
Policy Gate (`policy.py` + `ApprovalBroker`). Never auto-approves mutating or
dangerous tools in the background.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from app.core.config import settings
from app.services.chat.agent_loop import AgentLoopOutcome, run_agentic_stream
from app.services.chat.conversation import add_message, create_conversation
from app.services.knowledge.rag import abuild_rag_context
from app.services.knowledge.repository import list_sources_by_notebook
from app.services.mcp.manager import mcp_manager
from app.services.mcp.policy import approval_broker
from app.services.notebooks import get_notebook
from app.services.profiles import resolve_mode_and_profile
from app.services.prompt_builder import build_messages
from app.services.redaction import redact_text
from app.services.tasks.repository import (
    create_task_run,
    get_task,
    update_task,
    update_task_run,
)

logger = logging.getLogger("opensolen.tasks.runner")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _summarize_output(text: str, max_len: int = 500) -> str:
    cleaned = (text or "").strip()
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 3].rstrip() + "..."


class TaskRunner:
    """Tracks and executes background OpenSolen tasks with live cancellation."""

    def __init__(self) -> None:
        self._active_tasks: dict[str, asyncio.Task[Any]] = {}
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._active_run_ids: dict[str, str] = {}
        self._on_run_finished: Optional[Callable[[str], None]] = None

    def set_on_run_finished(self, callback: Optional[Callable[[str], None]]) -> None:
        self._on_run_finished = callback

    def is_running(self, task_id: str) -> bool:
        handle = self._active_tasks.get(task_id)
        return handle is not None and not handle.done()

    def get_active_handle(self, task_id: str) -> Optional[asyncio.Task[Any]]:
        return self._active_tasks.get(task_id)

    def run_task(self, task_id: str) -> dict[str, Any]:
        """
        Launch a background run for `task_id` immediately and return the
        created `task_runs` record.
        """
        task = get_task(task_id)
        if task is None:
            raise KeyError(f"Task '{task_id}' not found.")

        if self.is_running(task_id):
            raise ValueError(f"Task '{task_id}' is already running.")

        conv = create_conversation(
            assistant="auto",
            title=f"[Task] {task['title']}",
            notebook_id=task.get("notebook_id"),
        )
        run = create_task_run(
            task_id=task_id,
            conversation_id=conv["id"],
            status="running",
        )
        now = _utc_now()
        update_task(task_id, status="running", last_run_at=now)

        cancel_event = asyncio.Event()
        self._cancel_events[task_id] = cancel_event
        self._active_run_ids[task_id] = run["id"]

        handle = asyncio.create_task(
            self._execute_run(task, run, conv["id"], cancel_event),
            name=f"opensolen-task-{task_id}",
        )
        self._active_tasks[task_id] = handle
        return run

    async def _execute_run(
        self,
        task: dict[str, Any],
        run: dict[str, Any],
        conversation_id: str,
        cancel_event: asyncio.Event,
    ) -> None:
        task_id = task["id"]
        run_id = run["id"]
        notebook_id = task.get("notebook_id")
        prompt_text = task["prompt"]
        use_agent_mode = bool(task.get("agent_mode", True))
        outcome = AgentLoopOutcome()
        final_status = "completed"
        error_msg: Optional[str] = None

        try:
            add_message(conversation_id, "auto", "user", prompt_text)

            notebook = get_notebook(notebook_id) if notebook_id is not None else None
            knowledge_context = ""
            rag_sources: list[dict[str, Any]] = []
            if notebook_id is not None:
                nb_sources = list_sources_by_notebook(notebook_id)
                source_ids = [str(s["id"]) for s in nb_sources if s.get("id")]
                if source_ids:
                    try:
                        rag_res = await abuild_rag_context(
                            prompt_text,
                            source_ids=source_ids,
                        )
                        knowledge_context = rag_res.get("context") or ""
                        rag_sources = rag_res.get("sources") or []
                    except Exception:
                        logger.exception(
                            "RAG retrieval failed for task %s; continuing without document context.",
                            task_id,
                        )

            profile, _resolved_mode, _is_auto, _reason = resolve_mode_and_profile(
                "auto",
                message=prompt_text,
                recent_messages=[],
                has_attachments=bool(rag_sources),
            )
            prompt_messages = build_messages(
                messages=[],
                message=prompt_text,
                profile=profile,
                knowledge_context=knowledge_context,
                deep_think=False,
                memory_connected=True,
                notebook=notebook,
                agent_mode=use_agent_mode,
            )

            selected_model = (
                task.get("model") or profile.get("model") or settings.default_model
            )
            temperature = float(profile.get("temperature", 0.4))

            def _on_plan_update(steps: list[dict[str, str]]) -> None:
                update_task_run(run_id, plan=steps)

            def _on_approval_status(
                waiting: bool, _pending_info: Optional[dict[str, Any]]
            ) -> None:
                if cancel_event.is_set():
                    return
                next_state = "waiting_approval" if waiting else "running"
                update_task_run(run_id, status=next_state)
                update_task(task_id, status=next_state)

            async for _event_name, _event_data in run_agentic_stream(
                conversation_id=conversation_id,
                assistant="auto",
                prompt_messages=prompt_messages,
                model=selected_model,
                temperature=temperature,
                cancel_event=cancel_event,
                request=None,
                outcome=outcome,
                persist_tool_messages=True,
                agent_mode=use_agent_mode,
                on_plan_update=_on_plan_update,
                on_approval_status=_on_approval_status,
                task_id=task_id,
                run_id=run_id,
                task_title=task["title"],
                approval_timeout_seconds=float(
                    max(5, int(settings.task_approval_timeout_seconds))
                ),
            ):
                if cancel_event.is_set():
                    outcome.stopped = True
                    break

            if outcome.final_text:
                add_message(
                    conversation_id,
                    "auto",
                    "assistant",
                    outcome.final_text,
                    routed_via=outcome.routed_via,
                )

            if outcome.stopped or cancel_event.is_set():
                final_status = "cancelled"
            elif outcome.error:
                final_status = "failed"
                error_msg = outcome.error
            else:
                final_status = "completed"

        except asyncio.CancelledError:
            final_status = "cancelled"
            outcome.stopped = True
        except Exception as exc:
            logger.exception("Background task %s (run %s) failed.", task_id, run_id)
            final_status = "failed"
            error_msg = redact_text(str(exc))
        finally:
            finished_at = _utc_now()
            summary = _summarize_output(outcome.final_text) if outcome.final_text else None
            update_task_run(
                run_id,
                status=final_status,
                plan=outcome.plan_steps if outcome.plan_steps else None,
                output_summary=summary,
                error_message=error_msg,
                finished_at=finished_at,
            )

            latest_task = get_task(task_id)
            if latest_task is not None:
                next_task_status = final_status
                if not latest_task["enabled"] and final_status in ("completed", "cancelled"):
                    next_task_status = "paused"
                update_task(task_id, status=next_task_status)

            approval_broker.cancel_for_task(task_id)
            self._active_tasks.pop(task_id, None)
            self._cancel_events.pop(task_id, None)
            self._active_run_ids.pop(task_id, None)

            if self._on_run_finished is not None:
                try:
                    self._on_run_finished(task_id)
                except Exception:
                    logger.exception("on_run_finished callback failed for %s", task_id)

    async def cancel_task(self, task_id: str) -> bool:
        """Cancel an active background task run cleanly."""
        cancel_event = self._cancel_events.get(task_id)
        handle = self._active_tasks.get(task_id)
        run_id = self._active_run_ids.get(task_id)

        if cancel_event is None and handle is None:
            return False

        approval_broker.cancel_for_task(task_id)
        if cancel_event is not None:
            cancel_event.set()

        if handle is not None and not handle.done():
            handle.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(handle), timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass

        if run_id:
            update_task_run(run_id, status="cancelled", finished_at=_utc_now())
        latest = get_task(task_id)
        if latest is not None and latest["status"] in ("running", "waiting_approval"):
            update_task(
                task_id,
                status="cancelled" if latest["enabled"] else "paused",
            )
        return True

    async def shutdown(self) -> None:
        """Gracefully cancel all running background tasks on FastAPI shutdown."""
        for event in list(self._cancel_events.values()):
            event.set()
        handles = list(self._active_tasks.values())
        for handle in handles:
            if not handle.done():
                handle.cancel()
        if handles:
            await asyncio.gather(*handles, return_exceptions=True)
        self._active_tasks.clear()
        self._cancel_events.clear()
        self._active_run_ids.clear()


task_runner = TaskRunner()
