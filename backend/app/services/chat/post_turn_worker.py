"""
Lifespan-managed out-of-band post-turn housekeeping worker & event broadcaster.

Decouples title generation and personal-memory extraction completely from
`/api/chat/stream` so SSE responses emit `done` and close in < 250ms after
the final token regardless of how slow title/memory LLM calls are.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import logging
from typing import Any, AsyncIterator, Optional

from app.core.config import settings
from app.services.chat.conversation import (
    get_conversation,
    update_message,
    update_title,
)
from app.services.chat.title_generator import generate_title

logger = logging.getLogger("opensolen.post_turn_worker")


@dataclass(slots=True)
class TitleJob:
    conversation_id: str
    title_seed: str
    model: Optional[str] = None
    assistant_reply: str = ""
    attached_filenames: Optional[list[str]] = None
    title_fn: Any = None


@dataclass(slots=True)
class MemoryExtractionJob:
    conversation_id: str
    user_message_id: Optional[int]
    user_message: str
    prior_assistant: str
    user_metadata: dict[str, Any]
    workspace_id: str
    incognito: bool = False


from contextlib import contextmanager
from typing import Iterator


class EventBroadcaster:
    """Lightweight in-process pub/sub fan-out for `/api/events` SSE clients."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        event = {"type": event_type, **payload}
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass

    @contextmanager
    def subscribe_queue(self) -> Iterator[asyncio.Queue[dict[str, Any]]]:
        """Register an asyncio.Queue safely so wait_for(q.get(), timeout=...) never closes the stream."""
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=128)
        self._subscribers.add(q)
        try:
            yield q
        finally:
            self._subscribers.discard(q)

    async def subscribe(self) -> AsyncIterator[dict[str, Any]]:
        with self.subscribe_queue() as q:
            while True:
                item = await q.get()
                yield item


event_broadcaster = EventBroadcaster()


class PostTurnWorker:
    """Single-queue async background worker for post-answer title & memory tasks."""

    def __init__(self) -> None:
        self._queue: Optional[asyncio.Queue[Any]] = None
        self._worker_task: Optional[asyncio.Task[None]] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def _ensure_started_on_current_loop(self) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if (
            self._worker_task is not None
            and not self._worker_task.done()
            and self._loop is loop
        ):
            return
        self._loop = loop
        self._queue = asyncio.Queue(maxsize=256)
        self._worker_task = loop.create_task(self._run_loop(), name="post_turn_worker")

    async def startup(self) -> None:
        self._ensure_started_on_current_loop()

    async def shutdown(self, *, drain_timeout: float = 1.0) -> None:
        task = self._worker_task
        self._worker_task = None
        self._queue = None
        self._loop = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await asyncio.wait_for(task, timeout=drain_timeout)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass

    def enqueue_title(
        self,
        *,
        conversation_id: str,
        title_seed: str,
        model: Optional[str] = None,
        assistant_reply: str = "",
        attached_filenames: Optional[list[str]] = None,
        title_fn: Any = None,
    ) -> None:
        self._ensure_started_on_current_loop()
        if self._queue is None:
            return
        job = TitleJob(
            conversation_id=conversation_id,
            title_seed=title_seed,
            model=model,
            assistant_reply=assistant_reply,
            attached_filenames=attached_filenames,
            title_fn=title_fn,
        )
        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull:
            logger.debug("PostTurnWorker queue full; dropping title job for %s", conversation_id)

    def enqueue_memory_extraction(
        self,
        *,
        conversation_id: str,
        user_message_id: Optional[int],
        user_message: str,
        prior_assistant: str,
        user_metadata: dict[str, Any],
        workspace_id: Optional[str] = None,
        incognito: bool = False,
    ) -> None:
        if incognito or not (user_message or "").strip():
            return
        self._ensure_started_on_current_loop()
        if self._queue is None:
            return
        job = MemoryExtractionJob(
            conversation_id=conversation_id,
            user_message_id=user_message_id,
            user_message=user_message,
            prior_assistant=prior_assistant,
            user_metadata=dict(user_metadata or {}),
            workspace_id=workspace_id or str(settings.workspace_path),
            incognito=incognito,
        )
        try:
            self._queue.put_nowait(job)
        except asyncio.QueueFull:
            logger.debug("PostTurnWorker queue full; dropping memory job for %s", conversation_id)

    async def _run_loop(self) -> None:
        assert self._queue is not None
        queue = self._queue
        try:
            while True:
                job = await queue.get()
                try:
                    if isinstance(job, TitleJob):
                        await self._handle_title_job(job)
                    elif isinstance(job, MemoryExtractionJob):
                        await self._handle_memory_job(job)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.debug("PostTurnWorker job failed.", exc_info=True)
                finally:
                    queue.task_done()
        except asyncio.CancelledError:
            return

    async def _handle_title_job(self, job: TitleJob) -> None:
        conv = get_conversation(job.conversation_id)
        if conv is None:
            return
        fn = job.title_fn or generate_title
        try:
            try:
                title = await fn(
                    job.title_seed,
                    model=job.model,
                    assistant_reply=job.assistant_reply,
                    attached_filenames=job.attached_filenames or None,
                )
            except TypeError:
                title = await fn(job.title_seed, model=job.model)
            if not title:
                return
            update_title(job.conversation_id, title)
            event_broadcaster.publish(
                "title_updated",
                {
                    "conversation_id": job.conversation_id,
                    "title": title,
                },
            )
        except Exception:
            logger.debug("Async title generation failed for %s.", job.conversation_id, exc_info=True)

    async def _handle_memory_job(self, job: MemoryExtractionJob) -> None:
        try:
            from app.services.personal_intelligence import extract_and_consolidate_turn

            cap = await extract_and_consolidate_turn(
                user_message=job.user_message,
                prior_assistant=job.prior_assistant,
                conversation_id=job.conversation_id,
                workspace_id=job.workspace_id,
                incognito=job.incognito,
            )
            has_captures = bool(
                cap.get("captured_facts")
                or cap.get("pending_directives")
                or cap.get("active_directives")
            )
            if has_captures:
                captured_payload = {
                    "captured_facts": cap.get("captured_facts") or [],
                    "pending_directives": cap.get("pending_directives") or [],
                    "active_directives": cap.get("active_directives") or [],
                }
                if job.user_message_id is not None:
                    updated_user_meta = dict(job.user_metadata)
                    updated_user_meta["captured_memories"] = captured_payload
                    update_message(
                        job.user_message_id,
                        job.user_message,
                        metadata=updated_user_meta,
                    )
                event_broadcaster.publish(
                    "memory_captured",
                    {
                        "conversation_id": job.conversation_id,
                        "user_message_id": job.user_message_id,
                        **captured_payload,
                    },
                )
        except Exception:
            logger.debug("Async personal memory extraction failed.", exc_info=True)


post_turn_worker = PostTurnWorker()
