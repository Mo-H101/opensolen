import os

# Disable ONNX Runtime, ChromaDB & HuggingFace Hub telemetry/network calls before any third-party imports.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

import asyncio
from contextlib import asynccontextmanager
import logging
from pathlib import Path
import sys
from typing import Any, Coroutine
from urllib.parse import unquote

# Register Windows package-private DLL directories at earliest startup
# before importing any native extensions (onnxruntime, sherpa_onnx, pypdfium2).
from app.core.dll_paths import register_windows_dll_directories

register_windows_dll_directories()

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app.api.auth import AuthGateMiddleware, router as auth_router
from app.api.backup import router as backup_router
from app.api.browser_live import router as browser_live_router
from app.api.chat import router as chat_router
from app.api.conversations import router as conversations_router
from app.api.dashboard import router as dashboard_router
from app.api.events import router as events_router
from app.api.files import router as files_router
from app.api.health import router as health_router
from app.api.knowledge import router as knowledge_router
from app.api.memories import router as memories_router
from app.api.middleware import BodySizeLimitMiddleware
from app.api.models import router as models_router
from app.api.network import router as network_router
from app.api.notebooks import router as notebooks_router
from app.api.onboarding import router as onboarding_router
from app.api.packs import router as packs_router
from app.api.personas import router as personas_router
from app.api.providers import router as providers_router
from app.api.research import router as research_router
from app.api.search import router as search_router
from app.api.security import router as security_router
from app.api.settings import router as settings_router
from app.api.tasks import router as tasks_router
from app.api.terminal import router as terminal_router
from app.api.tools import router as tools_router
from app.api.tts import router as tts_router
from app.brand import get_brand
from app.core.config import settings
from app.core.ipc import (
    bind_exclusive_socket,
    format_ready_line,
    ingest_ipc_from_stdin,
    ipc_state,
    is_loopback_bind_host,
    resolve_safe_bind_host,
)
from app.database.init_db import init_db
from app.database.sqlite_tuning import (
    SQLITE_IDLE_MAINTENANCE_INTERVAL_SECONDS,
    run_all_sqlite_shutdown_checkpoints,
    run_sqlite_idle_maintenance,
)
from app.middleware.host_origin_guard import (
    HostAndOriginGuardMiddleware,
    build_allowed_origins,
)
from app.services.chat.post_turn_worker import post_turn_worker
from app.services.llm.freellmapi_client import freellmapi_client
from app.services.llm.router_key_sync import sync_vault_keys_to_router
from app.services.mcp.manager import mcp_manager
from app.services.memory_engine import memory_engine
from app.core.redaction import install_log_redaction
from app.services.redaction import redact_text
from app.services.retention import sweep_expired_chat_attachments
from app.services.tasks.runner import task_runner
from app.services.tasks.scheduler import task_scheduler
from app.services.tts import warmup_tts_engines

install_log_redaction()
logger = logging.getLogger("opensolen.main")

# Explicit CORS allowlist (NEVER pair allow_origins=["*"] with allow_credentials=True)
ALLOWED_CORS_ORIGINS = sorted(
    origin
    for origin in build_allowed_origins(allow_testserver=False)
    if origin != "*"
)


async def _periodic_retention_sweeper() -> None:
    interval_seconds = max(60, int(settings.retention_sweep_interval_minutes) * 60)
    try:
        while True:
            await asyncio.sleep(interval_seconds)
            try:
                await asyncio.to_thread(sweep_expired_chat_attachments)
            except Exception:
                logger.exception("Periodic attachment retention sweep failed.")
    except asyncio.CancelledError:
        return


async def _periodic_sqlite_maintenance() -> None:
    interval_seconds = max(60, int(SQLITE_IDLE_MAINTENANCE_INTERVAL_SECONDS))
    try:
        while True:
            await asyncio.sleep(interval_seconds)
            try:
                await run_sqlite_idle_maintenance()
            except Exception:
                logger.exception("Periodic SQLite idle maintenance failed.")
    except asyncio.CancelledError:
        return

_active_uvicorn_server = None
_background_tasks: set[asyncio.Task[Any]] = set()
_post_bind_warmups_started = False
_shutdown_lock: asyncio.Lock | None = None
_shutdown_completed = False


def spawn_tracked(coro: Coroutine[Any, Any, Any], *, name: str | None = None) -> asyncio.Task[Any]:
    """Spawn a tracked background task with a strong reference and automatic cleanup callback."""
    task = asyncio.create_task(coro, name=name)
    _background_tasks.add(task)

    def _on_done(done_task: asyncio.Task[Any]) -> None:
        _background_tasks.discard(done_task)
        if done_task.cancelled():
            return
        try:
            exc = done_task.exception()
        except Exception:
            return
        if exc is not None:
            logger.debug(
                "Background task %s finished with error: %s",
                done_task.get_name(),
                redact_text(str(exc)),
            )

    task.add_done_callback(_on_done)
    return task


def _is_pytest_runtime() -> bool:
    return "PYTEST_CURRENT_TEST" in os.environ or "pytest" in sys.modules


def _is_loopback_peer(client_host: str | None) -> bool:
    cleaned = (client_host or "").strip().lower()
    if not cleaned:
        return False
    if cleaned == "testclient" and _is_pytest_runtime():
        return True
    return is_loopback_bind_host(cleaned)


async def perform_graceful_shutdown(*, drain_timeout_seconds: float = 5.0) -> dict:
    """
    Deterministic WAL-safe shutdown sequence (M5.1 / SPEC_06):
      1. Cancel background maintenance loops, memory_engine watcher, and APScheduler (wait=True).
      2. Drain active task_runner work (bounded up to drain_timeout_seconds).
      3. Flush/close in-process ChromaDB clients (if loaded) and evict ONNX/TTS sessions.
      4. Run PRAGMA optimize + PRAGMA wal_checkpoint(TRUNCATE) on opensolen.db and memory_index.db.
    """
    global _shutdown_lock, _shutdown_completed
    if _shutdown_lock is None:
        _shutdown_lock = asyncio.Lock()

    async with _shutdown_lock:
        if _shutdown_completed:
            return {"wal_checkpointed": True, "already_shutting_down": True, "checkpoints": {}}

        # 1. Cancel tracked background tasks
        pending_tasks = list(_background_tasks)
        _background_tasks.clear()
        for bg_task in pending_tasks:
            if not bg_task.done():
                bg_task.cancel()
        for bg_task in pending_tasks:
            try:
                await asyncio.wait_for(bg_task, timeout=1.0)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass

        # 2. Stop APScheduler (wait=True) and drain background tasks / watchers
        try:
            task_scheduler.shutdown(wait=True)
        except Exception:
            logger.exception("APScheduler shutdown failed.")

        for coro, label in (
            (post_turn_worker.shutdown(), "post_turn_worker"),
            (task_runner.shutdown(), "task_runner"),
            (memory_engine.shutdown(), "memory_engine"),
            (mcp_manager.aclose(), "mcp_manager"),
            (freellmapi_client.aclose(), "freellmapi_client"),
        ):
            try:
                await asyncio.wait_for(coro, timeout=drain_timeout_seconds)
            except asyncio.TimeoutError:
                logger.warning("Shutdown drain timed out after %.1fs for %s.", drain_timeout_seconds, label)
            except Exception:
                logger.exception("Shutdown failed for %s.", label)

        # 3. Close in-process ChromaDB clients (if loaded) & evict ONNX/TTS sessions
        try:
            from app.services.knowledge.vector_store import close_vector_store

            await asyncio.to_thread(close_vector_store)
        except Exception:
            logger.debug("Knowledge ChromaDB close error during shutdown.", exc_info=True)

        try:
            from app.services.onnx_runtime import evict_all_sessions

            await asyncio.to_thread(evict_all_sessions)
        except Exception:
            logger.debug("ONNX session eviction error during shutdown.", exc_info=True)

        # 4. Run PRAGMA optimize + PRAGMA wal_checkpoint(TRUNCATE) on both SQLite DBs
        checkpoints: dict = {}
        wal_checkpointed = False
        try:
            checkpoints = await asyncio.to_thread(run_all_sqlite_shutdown_checkpoints)
            wal_checkpointed = all(
                "error" not in entry
                for entry in checkpoints.values()
                if isinstance(entry, dict)
            )
        except Exception:
            logger.exception("SQLite shutdown checkpoint failed.")

        _shutdown_completed = True
        return {
            "wal_checkpointed": wal_checkpointed,
            "checkpoints": checkpoints,
        }


async def _run_post_bind_warmups() -> None:
    """Non-blocking post-bind warmups launched strictly AFTER the server is listening and READY."""
    try:
        from app.services.packs.download_manager import download_manager

        await asyncio.to_thread(download_manager.reconcile_interrupted_downloads)
    except Exception:
        logger.debug("Post-bind pack reconciliation skipped.", exc_info=True)

    try:
        await asyncio.to_thread(sweep_expired_chat_attachments)
    except Exception:
        logger.exception("Post-bind attachment retention sweep failed.")

    async def _sync_router_keys() -> None:
        try:
            res = await asyncio.to_thread(sync_vault_keys_to_router)
            if not res.get("synced") and not _is_pytest_runtime():
                for delay in (1.0, 2.0, 3.0, 5.0):
                    await asyncio.sleep(delay)
                    res = await asyncio.to_thread(sync_vault_keys_to_router)
                    if res.get("synced"):
                        return
        except Exception:
            logger.debug("Post-bind router key sync skipped.", exc_info=True)

    spawn_tracked(_sync_router_keys(), name="post_bind_router_key_sync")
    spawn_tracked(mcp_manager.startup(), name="post_bind_mcp_startup")
    spawn_tracked(memory_engine.startup(), name="post_bind_memory_startup")

    try:
        task_scheduler.startup()
    except Exception:
        logger.exception("Post-bind APScheduler startup failed.")

    spawn_tracked(_periodic_retention_sweeper(), name="periodic_retention_sweeper")
    spawn_tracked(_periodic_sqlite_maintenance(), name="periodic_sqlite_maintenance")

    if settings.tts_warmup_on_startup and not _is_pytest_runtime():
        spawn_tracked(warmup_tts_engines(), name="post_bind_tts_warmup")


def schedule_post_bind_warmups() -> None:
    """Trigger post-bind warmups exactly once per server lifecycle."""
    global _post_bind_warmups_started
    if _post_bind_warmups_started:
        return
    _post_bind_warmups_started = True
    spawn_tracked(_run_post_bind_warmups(), name="post_bind_warmups")


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _shutdown_completed, _shutdown_lock, _post_bind_warmups_started
    _shutdown_completed = False
    _post_bind_warmups_started = False
    _shutdown_lock = asyncio.Lock()
    install_log_redaction()
    init_db()
    try:
        from app.services.settings_store import settings_store

        settings_store._apply_live_runtime_settings(settings_store.load_raw())
    except Exception:
        logger.debug("Startup settings load skipped.", exc_info=True)

    await freellmapi_client.startup()
    await post_turn_worker.startup()

    # When running under `_ReadyReportingServer`, warmups start strictly AFTER `READY` is emitted.
    # For direct ASGI servers (e.g. `uvicorn app.main:app`), schedule them asynchronously on the loop.
    if _active_uvicorn_server is None and not _is_pytest_runtime():
        asyncio.get_running_loop().call_soon(schedule_post_bind_warmups)

    try:
        yield
    finally:
        await perform_graceful_shutdown(drain_timeout_seconds=5.0)


app = FastAPI(
    title="OpenSolen API",
    version="1.9.0",
    description="Local personal AI assistant backend powered by FreeLLMAPI, multi-server MCP v2, ChromaDB RAG, Notebooks, Agent Mode, Background Tasks, FTS5 Search, Message Branching, Deep Research Mode, Policy-Gated Sandboxed Terminal (with Docker/WSL2 OS-Level Isolation), Interactive App Dashboard, Phone Access Auth Gate, and 100% Offline Local Neural TTS.",
    lifespan=lifespan,
)


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "Unhandled server error on %s %s: %s",
        request.method,
        request.url.path,
        redact_text(str(exc)),
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error."},
    )


def _resolve_spa_file(path: str, raw_path_bytes: bytes | None = None) -> tuple[Path, dict[str, str]] | None:
    """
    Resolve a static file or SPA fallback inside frontend/dist with strict
    path containment. Returns None on traversal attempts, missing static
    assets, or missing frontend build.
    """
    candidates_to_check = [unquote(path or "")]
    if raw_path_bytes:
        try:
            candidates_to_check.append(unquote(raw_path_bytes.decode("latin-1")))
        except Exception:
            return None

    for raw_candidate in candidates_to_check:
        if "\x00" in raw_candidate or "\\" in raw_candidate or ".." in Path(raw_candidate.lstrip("/")).parts:
            return None

    normalized = unquote(path or "").lstrip("/")
    if normalized == "api" or normalized.startswith("api/"):
        return None

    dist_dir = settings.frontend_dist_path.resolve()
    index_file = dist_dir / "index.html"
    if not index_file.is_file():
        return None

    if normalized:
        candidate = (dist_dir / normalized).resolve()
        if not candidate.is_relative_to(dist_dir):
            return None
        if candidate.is_file():
            headers: dict[str, str] = {}
            if normalized.startswith("assets/"):
                headers["Cache-Control"] = "public, max-age=31536000, immutable"
            elif normalized == "index.html":
                headers["Cache-Control"] = "no-cache"
            return candidate, headers
        # Do not silently fall back to index.html for missing static asset files
        if normalized.startswith(("assets/", "icons/")) or normalized.endswith(
            (".js", ".css", ".map", ".png", ".svg", ".ico", ".webmanifest", ".woff2")
        ):
            return None

    return index_file, {"Cache-Control": "no-cache"}


class SPAStaticMiddleware:
    """
    Pure-ASGI single-origin SPA static file & index.html fallback middleware.

    Runs only when OPENSOLEN_SERVE_FRONTEND=true for GET/HEAD requests outside /api/*,
    ensuring Starlette never emits 405 Method Not Allowed on unknown /api/* paths.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or not settings.opensolen_serve_frontend:
            return await self.app(scope, receive, send)

        method = str(scope.get("method") or "GET").upper()
        if method not in ("GET", "HEAD"):
            return await self.app(scope, receive, send)

        path = str(scope.get("path") or "")
        if (
            path == "/api"
            or path.startswith("/api/")
            or path == "/internal"
            or path.startswith("/internal/")
            or path in ("/docs", "/redoc", "/openapi.json")
        ):
            return await self.app(scope, receive, send)

        resolved = _resolve_spa_file(path, scope.get("raw_path"))
        if resolved is None:
            not_found = JSONResponse(status_code=404, content={"detail": "Not Found"})
            return await not_found(scope, receive, send)

        target, headers = resolved
        response = FileResponse(target, headers=headers)
        return await response(scope, receive, send)


app.add_middleware(SPAStaticMiddleware)
app.add_middleware(AuthGateMiddleware)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "Accept", get_brand().ipc_header],
)
# Outermost ASGI middleware: runs FIRST on every incoming HTTP & WebSocket scope.
app.add_middleware(HostAndOriginGuardMiddleware)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(security_router)
app.include_router(backup_router)
app.include_router(dashboard_router)
app.include_router(events_router)
app.include_router(models_router)
app.include_router(conversations_router)
app.include_router(notebooks_router)
app.include_router(research_router)
app.include_router(search_router)
app.include_router(chat_router)
app.include_router(browser_live_router)
app.include_router(memories_router)
app.include_router(files_router)
app.include_router(knowledge_router)
app.include_router(tools_router)
app.include_router(terminal_router)
app.include_router(tasks_router)
app.include_router(tts_router)
app.include_router(onboarding_router)
app.include_router(packs_router)
app.include_router(network_router)
app.include_router(settings_router)
app.include_router(personas_router)
app.include_router(providers_router)


@app.post("/internal/shutdown")
async def internal_shutdown_endpoint(request: Request):
    """
    Authenticated loopback-only WAL-safe shutdown endpoint called by the Tauri
    desktop supervisor before quitting.
    """
    client_host = request.client.host if request.client else None
    if not _is_loopback_peer(client_host):
        return JSONResponse(
            status_code=403,
            content={"detail": "Forbidden: /internal/shutdown accepts loopback peers only."},
        )

    if ipc_state.is_ipc_mode_active():
        ipc_header_name = get_brand().ipc_header
        candidate = request.headers.get(ipc_header_name)
        if not ipc_state.verify_ipc_token(candidate):
            return JSONResponse(
                status_code=401,
                content={"detail": f"Missing or invalid {ipc_header_name} header."},
            )

    result = await perform_graceful_shutdown(drain_timeout_seconds=5.0)

    # Schedule graceful uvicorn exit after the 200 response flushes
    if _active_uvicorn_server is not None:
        loop = asyncio.get_running_loop()
        loop.call_later(0.05, setattr, _active_uvicorn_server, "should_exit", True)

    return JSONResponse(
        status_code=200,
        content={
            "status": "shutting_down",
            "wal_checkpointed": bool(result.get("wal_checkpointed", False)),
            "checkpoints": result.get("checkpoints", {}),
        },
    )


@app.post("/internal/system-resume")
async def internal_system_resume_endpoint(request: Request):
    """
    Authenticated loopback-only OS sleep/hibernate resume endpoint called by the
    Tauri desktop shell when Windows fires PBT_APMRESUMEAUTOMATIC.
    Recycles stale async HTTP client pools and wakes APScheduler immediately.
    """
    client_host = request.client.host if request.client else None
    if not _is_loopback_peer(client_host):
        return JSONResponse(
            status_code=403,
            content={"detail": "Forbidden: /internal/system-resume accepts loopback peers only."},
        )

    ipc_header_name = get_brand().ipc_header
    candidate = request.headers.get(ipc_header_name)
    if not ipc_state.verify_ipc_token(candidate):
        return JSONResponse(
            status_code=401,
            content={"detail": f"Missing or invalid {ipc_header_name} header."},
        )

    http_pools_recycled = False
    try:
        await freellmapi_client.recycle_pool()
        http_pools_recycled = True
    except Exception:
        logger.exception("Failed to recycle FreeLLMAPI HTTP pool on system resume.")

    scheduler_woken = False
    try:
        scheduler_woken = bool(task_scheduler.wakeup())
    except Exception:
        logger.exception("Failed to wake APScheduler on system resume.")

    return JSONResponse(
        status_code=200,
        content={
            "status": "resumed",
            "http_pools_recycled": http_pools_recycled,
            "scheduler_woken": scheduler_woken,
        },
    )


def _run_cli_server() -> None:
    global _active_uvicorn_server
    import argparse
    import uvicorn

    default_host = (os.environ.get("OPENSOLEN_BIND_HOST") or settings.opensolen_host or "127.0.0.1").strip()
    parser = argparse.ArgumentParser(description="Run OpenSolen FastAPI backend")
    parser.add_argument("--host", default=default_host)
    parser.add_argument("--port", type=int, default=int(settings.opensolen_port))
    parser.add_argument(
        "--ipc-stdin",
        action="store_true",
        default=os.environ.get("OPENSOLEN_IPC_STDIN", "").strip().lower() in ("1", "true", "yes"),
        help="Read ephemeral JSON IPC secrets from stdin before binding.",
    )
    parser.add_argument(
        "--strict-remote-auth",
        action="store_true",
        default=os.environ.get("OPENSOLEN_STRICT_BIND", "").strip().lower() in ("1", "true", "yes"),
        help="Raise RuntimeError instead of safely downgrading non-loopback bind when no remote auth exists.",
    )
    args = parser.parse_args()
    requested_host = str(args.host or "127.0.0.1").strip() or "127.0.0.1"
    resolved_bind_host, _ = resolve_safe_bind_host(
        requested_host,
        strict=bool(args.strict_remote_auth),
    )
    settings.opensolen_host = resolved_bind_host
    os.environ["OPENSOLEN_BIND_HOST"] = resolved_bind_host
    ipc_state.set_bound_host(resolved_bind_host)

    if args.ipc_stdin:
        ingest_ipc_from_stdin()

    sock, bound_port = bind_exclusive_socket(resolved_bind_host, args.port)

    class _ReadyReportingServer(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            sys.stdout.write(format_ready_line(bound_port))
            sys.stdout.flush()
            schedule_post_bind_warmups()

    config = uvicorn.Config(
        app=app,
        host=resolved_bind_host,
        port=bound_port,
        log_level="info",
    )
    server = _ReadyReportingServer(config=config)
    _active_uvicorn_server = server
    try:
        asyncio.run(server.serve(sockets=[sock]))
    finally:
        _active_uvicorn_server = None
        try:
            sock.close()
        except OSError:
            pass


if __name__ == "__main__":
    _run_cli_server()
