"""
In-memory registry for resumable active chat SSE streams keyed by conversation_id.

Stores buffered (seq, event_name, data) tuples for in-flight generations so a client
that switches threads or reloads mid-response can reattach via
`GET /api/chat/streams/{conversation_id}` and receive both buffered and live tokens
without losing output. Automatically cleans up sessions shortly after completion.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Optional


@dataclass
class ActiveStreamSession:
    conversation_id: str
    events: list[tuple[int, str, dict[str, Any]]] = field(default_factory=list)
    done: bool = False
    cancelled: bool = False
    subscribers: set[asyncio.Queue] = field(default_factory=set)
    task: Optional[asyncio.Task] = None
    cleanup_task: Optional[asyncio.Task] = None
    created_at: float = field(default_factory=time.monotonic)
    finished_at: Optional[float] = None
    _next_seq: int = 1


class ActiveStreamRegistry:
    """Lightweight in-memory buffer + pub/sub registry for active SSE streams."""

    def __init__(self, *, max_events_per_stream: int = 4000, default_cleanup_delay: float = 15.0):
        self._sessions: dict[str, ActiveStreamSession] = {}
        self._max_events_per_stream = max_events_per_stream
        self._default_cleanup_delay = default_cleanup_delay

    def start_stream(self, conversation_id: str) -> ActiveStreamSession:
        existing = self._sessions.get(conversation_id)
        if existing is not None:
            if existing.cleanup_task and not existing.cleanup_task.done():
                existing.cleanup_task.cancel()
            # Notify any stale subscribers of the previous stream
            for q in list(existing.subscribers):
                try:
                    q.put_nowait(None)
                except asyncio.QueueFull:
                    pass
        session = ActiveStreamSession(conversation_id=conversation_id)
        self._sessions[conversation_id] = session
        return session

    def get_session(self, conversation_id: str) -> Optional[ActiveStreamSession]:
        session = self._sessions.get(conversation_id)
        if session is None:
            return None
        if (
            session.done
            and session.finished_at is not None
            and (time.monotonic() - session.finished_at) > self._default_cleanup_delay
        ):
            self._remove_if_same(conversation_id, session)
            return None
        return session

    def has_active_stream(self, conversation_id: str) -> bool:
        session = self.get_session(conversation_id)
        return session is not None and not session.done

    def set_task(self, conversation_id: str, task: Optional[asyncio.Task]) -> None:
        session = self._sessions.get(conversation_id)
        if session is not None:
            session.task = task

    def get_task(self, conversation_id: str) -> Optional[asyncio.Task]:
        session = self._sessions.get(conversation_id)
        return session.task if session is not None else None

    def list_active_conversation_ids(self) -> list[str]:
        active: list[str] = []
        for cid in list(self._sessions.keys()):
            session = self.get_session(cid)
            if session is not None and not session.done:
                active.append(cid)
        return active

    def publish(self, conversation_id: str, event_name: str, data: dict[str, Any]) -> Optional[int]:
        session = self._sessions.get(conversation_id)
        if session is None or session.done:
            return None

        seq = session._next_seq
        session._next_seq += 1
        item = (seq, event_name, dict(data))

        # Bound memory for extraordinarily long streams while preserving early metadata
        if len(session.events) >= self._max_events_per_stream:
            # Drop oldest delta event if possible, else oldest event
            drop_idx = next(
                (i for i, (_, ename, _) in enumerate(session.events) if ename == "delta"),
                0,
            )
            session.events.pop(drop_idx)
        session.events.append(item)

        for q in list(session.subscribers):
            try:
                q.put_nowait(item)
            except asyncio.QueueFull:
                pass
        return seq

    def finish_stream(
        self,
        conversation_id: str,
        *,
        cancelled: bool = False,
        cleanup_delay: Optional[float] = None,
    ) -> None:
        session = self._sessions.get(conversation_id)
        if session is None:
            return
        session.done = True
        session.cancelled = cancelled
        session.finished_at = time.monotonic()

        for q in list(session.subscribers):
            try:
                q.put_nowait(None)
            except asyncio.QueueFull:
                pass

        delay = self._default_cleanup_delay if cleanup_delay is None else cleanup_delay
        if delay <= 0:
            self._remove_if_same(conversation_id, session)
            return

        try:
            loop = asyncio.get_running_loop()
            if session.cleanup_task and not session.cleanup_task.done():
                session.cleanup_task.cancel()
            session.cleanup_task = loop.create_task(
                self._delayed_cleanup(conversation_id, session, delay)
            )
        except RuntimeError:
            # No running event loop; lazy expiration in get_session handles cleanup.
            pass

    def cancel_stream(self, conversation_id: str) -> None:
        session = self._sessions.get(conversation_id)
        if session is not None and session.task is not None and not session.task.done():
            session.task.cancel()
        self.finish_stream(conversation_id, cancelled=True, cleanup_delay=0.0)

    def _remove_if_same(self, conversation_id: str, session: ActiveStreamSession) -> None:
        if self._sessions.get(conversation_id) is session:
            self._sessions.pop(conversation_id, None)

    async def _delayed_cleanup(
        self,
        conversation_id: str,
        session: ActiveStreamSession,
        delay: float,
    ) -> None:
        try:
            await asyncio.sleep(delay)
        except asyncio.CancelledError:
            return
        self._remove_if_same(conversation_id, session)

    async def subscribe(
        self,
        conversation_id: str,
        *,
        after_seq: int = 0,
    ) -> AsyncIterator[tuple[int, str, dict[str, Any]]]:
        """
        Replay all buffered events with `seq > after_seq`, then stream live events
        until the stream finishes or the caller disconnects.
        """
        session = self._sessions.get(conversation_id)
        if session is None:
            return

        queue: asyncio.Queue = asyncio.Queue(maxsize=2048)
        if not session.done:
            session.subscribers.add(queue)

        last_seq = after_seq
        try:
            # 1. Replay buffered events
            snapshot = list(session.events)
            for seq, event_name, data in snapshot:
                if seq > last_seq:
                    last_seq = seq
                    yield (seq, event_name, data)

            if session.done:
                for seq, event_name, data in list(session.events):
                    if seq > last_seq:
                        last_seq = seq
                        yield (seq, event_name, data)
                return

            # 2. Stream live events
            while True:
                item = await queue.get()
                if item is None:
                    for seq, event_name, data in list(session.events):
                        if seq > last_seq:
                            last_seq = seq
                            yield (seq, event_name, data)
                    break
                seq, event_name, data = item
                if seq > last_seq:
                    last_seq = seq
                    yield (seq, event_name, data)
        finally:
            session.subscribers.discard(queue)

    def clear(self) -> None:
        """Reset all sessions (primarily for unit tests)."""
        for session in list(self._sessions.values()):
            if session.task and not session.task.done():
                try:
                    session.task.cancel()
                except RuntimeError:
                    pass
            if session.cleanup_task and not session.cleanup_task.done():
                try:
                    session.cleanup_task.cancel()
                except RuntimeError:
                    pass
        self._sessions.clear()


active_stream_registry = ActiveStreamRegistry()
