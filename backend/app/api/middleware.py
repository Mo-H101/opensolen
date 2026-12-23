"""
Pure-ASGI request-size hardening middleware ported from Relay.

BodySizeLimitMiddleware bounds request bodies (declared Content-Length
and chunked transfers) with HTTP 413 so a runaway client cannot force
the server to buffer unbounded input.
"""

from app.core.config import settings

REQUEST_BODY_MAX_BYTES = 10 * 1024 * 1024
UPLOAD_ROUTE_PREFIXES = ("/api/files", "/api/knowledge")
MULTIPART_OVERHEAD_BYTES = 2 * 1024 * 1024


class _BodyTooLarge(BaseException):
    """
    Internal signal: the request body exceeded the configured limit.
    Inherits from BaseException so FastAPI's ExceptionMiddleware cannot
    intercept it and convert HTTP 413 into HTTP 500.
    """


async def _send_plain(send, status: int, body: bytes) -> None:
    headers = [
        (b"content-type", b"text/plain; charset=utf-8"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


async def _send_413(send) -> None:
    await _send_plain(send, 413, b"request body too large")


BACKUP_RESTORE_MAX_BYTES = 256 * 1024 * 1024


class BodySizeLimitMiddleware:
    """Reject request bodies larger than the route's max_bytes with HTTP 413."""

    def __init__(self, app, max_bytes: int = REQUEST_BODY_MAX_BYTES):
        self.app = app
        self.max_bytes = max_bytes

    def _limit_for_path(self, path: str) -> int:
        if path == "/api/backup/restore":
            return max(self.max_bytes, BACKUP_RESTORE_MAX_BYTES)
        is_notebook_upload = (
            path.startswith("/api/notebooks/") and path.endswith("/knowledge/upload")
        )
        if is_notebook_upload or any(
            path.startswith(prefix) for prefix in UPLOAD_ROUTE_PREFIXES
        ):
            return max(
                self.max_bytes,
                settings.max_upload_bytes + MULTIPART_OVERHEAD_BYTES,
            )
        return self.max_bytes

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)

        limit = self._limit_for_path(str(scope.get("path") or ""))

        declared = None
        for name, value in scope.get("headers") or []:
            if name.lower() == b"content-length":
                try:
                    declared = int(value)
                except (TypeError, ValueError):
                    declared = None
                break

        if declared is not None:
            if declared < 0:
                await _send_plain(send, 400, b"invalid content-length")
                return
            if declared > limit:
                await _send_413(send)
                return

        received = 0
        started = False

        async def guarded_send(message):
            nonlocal started
            if message.get("type") == "http.response.start":
                started = True
            await send(message)

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request" and message.get("body"):
                received += len(message["body"])
                if received > limit:
                    raise _BodyTooLarge
            return message

        try:
            await self.app(scope, limited_receive, guarded_send)
        except _BodyTooLarge:
            if not started:
                await _send_413(send)
