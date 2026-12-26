import asyncio
from typing import Dict


_active_generations: Dict[str, asyncio.Task] = {}
_cancel_events: Dict[str, asyncio.Event] = {}


def start_generation(
    conversation_id: str,
    *,
    task: asyncio.Task | None = None,
) -> asyncio.Event:
    """Register the current or provided asyncio task and return a cancel event for this conversation."""
    resolved_task = task if task is not None else asyncio.current_task()
    cancel_event = asyncio.Event()
    _cancel_events[conversation_id] = cancel_event
    if resolved_task is not None:
        _active_generations[conversation_id] = resolved_task
    return cancel_event


def register_generation_task(conversation_id: str, task: asyncio.Task) -> None:
    """Associate a background asyncio.Task with an already-started generation."""
    _active_generations[conversation_id] = task


def finish_generation(conversation_id: str) -> None:
    _active_generations.pop(conversation_id, None)
    _cancel_events.pop(conversation_id, None)


def cancel_generation(conversation_id: str) -> bool:
    """Signal cancellation and cancel the active task for conversation_id."""
    cancelled = False
    event = _cancel_events.get(conversation_id)
    if event is not None:
        event.set()
        cancelled = True

    task = _active_generations.get(conversation_id)
    if task is not None and not task.done():
        task.cancel()
        cancelled = True

    return cancelled


def is_generating(conversation_id: str) -> bool:
    return conversation_id in _active_generations
