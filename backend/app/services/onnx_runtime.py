"""Shared ONNX Runtime low-RAM session factory and 5-minute idle TTL session evictor.

Used by local neural subsystems (Kokoro TTS via sherpa-onnx, embeddings, and any
direct ONNX Runtime sessions) to keep CPU spin-wait overhead at zero and reclaim
resident RAM automatically after 5 minutes of inactivity.
"""

from __future__ import annotations

import gc
import logging
import threading
import time
from typing import Any, Callable, Generic, TypeVar

logger = logging.getLogger("opensolen.onnx_runtime")

DEFAULT_IDLE_TTL_SECONDS = 300.0  # 5 minutes

T = TypeVar("T")


def create_low_ram_ort_session_options(
    *,
    intra_op_num_threads: int = 2,
    inter_op_num_threads: int = 1,
) -> Any:
    """
    Create a reusable `onnxruntime.SessionOptions` tuned for low idle CPU & RAM:
      - Disables intra-op and inter-op thread spinning (`allow_spinning = "0"`)
      - Caps threads (`intra_op=2`, `inter_op=1`) with sequential execution
      - Disables CPU memory arena & memory pattern reuse so memory returns cleanly
    """
    import onnxruntime as ort  # Lazy import to preserve cold-start budget

    opts = ort.SessionOptions()
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
    opts.intra_op_num_threads = max(1, int(intra_op_num_threads))
    opts.inter_op_num_threads = max(1, int(inter_op_num_threads))
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    opts.enable_cpu_mem_arena = False
    opts.enable_mem_pattern = False
    return opts


class IdleSessionEvictor(Generic[T]):
    """
    Thread-safe lazy session holder with an idle TTL evictor (`del session; gc.collect()`).

    Supports an injectable `clock` (defaults to `time.monotonic`) for deterministic
    unit testing without real sleeps.
    """

    def __init__(
        self,
        *,
        name: str,
        ttl_seconds: float = DEFAULT_IDLE_TTL_SECONDS,
        clock: Callable[[], float] | None = None,
        on_evict: Callable[[T], None] | None = None,
    ) -> None:
        self.name = name
        self.ttl_seconds = max(1.0, float(ttl_seconds))
        self._clock: Callable[[], float] = clock or time.monotonic
        self._on_evict = on_evict
        self._lock = threading.Lock()
        self._session: T | None = None
        self._key: Any = None
        self._last_used: float = 0.0

    @property
    def is_loaded(self) -> bool:
        with self._lock:
            return self._session is not None

    @property
    def last_used(self) -> float:
        with self._lock:
            return self._last_used

    def get_or_load(self, loader: Callable[[], T], *, key: Any = None) -> T:
        """Return the active session (touching its idle timestamp) or load lazily."""
        with self._lock:
            now = self._clock()
            if self._session is not None and (key is None or self._key == key):
                self._last_used = now
                return self._session

            if self._session is not None:
                old = self._session
                self._session = None
                self._key = None
                self._run_evict_hook(old)
                del old
                gc.collect()

            session = loader()
            self._session = session
            self._key = key
            self._last_used = self._clock()
            return session

    def touch(self) -> None:
        """Refresh the last-used timestamp if a session is currently loaded."""
        with self._lock:
            if self._session is not None:
                self._last_used = self._clock()

    def evict_if_idle(self, now: float | None = None) -> bool:
        """Evict the session and run `gc.collect()` if idle for >= `ttl_seconds`."""
        with self._lock:
            if self._session is None:
                return False
            current = self._clock() if now is None else float(now)
            if (current - self._last_used) < self.ttl_seconds:
                return False
            session = self._session
            self._session = None
            self._key = None
            self._last_used = 0.0
        self._run_evict_hook(session)
        del session
        gc.collect()
        logger.debug("Evicted idle neural session '%s' after %.0fs TTL.", self.name, self.ttl_seconds)
        return True

    def evict_now(self) -> bool:
        """Immediately unload any held session and collect garbage."""
        with self._lock:
            if self._session is None:
                return False
            session = self._session
            self._session = None
            self._key = None
            self._last_used = 0.0
        self._run_evict_hook(session)
        del session
        gc.collect()
        return True

    def _run_evict_hook(self, session: T) -> None:
        if self._on_evict is not None:
            try:
                self._on_evict(session)
            except Exception:
                logger.debug("Ignoring error in on_evict hook for '%s'.", self.name, exc_info=True)


_registry_lock = threading.Lock()
_registered_evictors: list[IdleSessionEvictor[Any]] = []


def register_idle_evictor(evictor: IdleSessionEvictor[Any]) -> IdleSessionEvictor[Any]:
    """Register an `IdleSessionEvictor` for global periodic idle sweeps."""
    with _registry_lock:
        if evictor not in _registered_evictors:
            _registered_evictors.append(evictor)
    return evictor


def sweep_idle_sessions(now: float | None = None) -> int:
    """Run `evict_if_idle()` across all registered neural session evictors."""
    with _registry_lock:
        snapshot = list(_registered_evictors)
    evicted = 0
    for evictor in snapshot:
        if evictor.evict_if_idle(now=now):
            evicted += 1
    return evicted


def evict_all_sessions() -> int:
    """Immediately unload all registered neural/ONNX sessions (used during shutdown)."""
    with _registry_lock:
        snapshot = list(_registered_evictors)
    evicted = 0
    for evictor in snapshot:
        if evictor.evict_now():
            evicted += 1
    return evicted
