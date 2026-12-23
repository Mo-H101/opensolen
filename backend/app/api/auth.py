"""
Authentication API router and pure-ASGI AuthGateMiddleware for OpenSolen v2.0 (Milestone 2.1).
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.brand import get_brand
from app.core.config import settings
from app.core.ipc import (
    DEFAULT_DESKTOP_COOKIE_TTL_SECONDS,
    desktop_cookie_name,
    ipc_state,
)
from app.services.auth import (
    ABSOLUTE_SESSION_TTL_MAX_SECONDS,
    HTTPS_SESSION_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    active_remote_streams,
    check_request_auth,
    create_session_cookie_value,
    get_rate_limit_client_key,
    is_auth_enabled,
    is_https_request,
    is_remote_auth_configured,
    login_rate_limiter,
    rotate_session_hmac_key,
    session_cookie_name_for_request,
    verify_access_token_async,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])

PUBLIC_API_PATHS: frozenset[str] = frozenset(
    {
        "/api/health",
        "/api/auth/status",
        "/api/auth/login",
        "/api/auth/logout",
        "/api/auth/desktop-exchange",
    }
)


class LoginRequest(BaseModel):
    token: str


def _headers_from_request(request: Request) -> dict[str, str]:
    return {k.lower(): v for k, v in request.headers.items()}


def _headers_from_scope(scope: dict) -> dict[str, str]:
    headers: dict[str, str] = {}
    for raw_name, raw_value in scope.get("headers") or []:
        name = raw_name.decode("latin-1").lower()
        value = raw_value.decode("latin-1")
        if name in headers:
            sep = "; " if name == "cookie" else ", "
            headers[name] = f"{headers[name]}{sep}{value}"
        else:
            headers[name] = value
    return headers


@router.get("/status")
async def auth_status(request: Request):
    client_host = request.client.host if request.client else None
    headers = _headers_from_request(request)
    auth_enabled, authenticated, localhost_bypass = check_request_auth(client_host, headers)
    return {
        "auth_enabled": auth_enabled,
        "authenticated": authenticated,
        "localhost_bypass": localhost_bypass,
    }


@router.post("/desktop-exchange")
async def auth_desktop_exchange(request: Request):
    """Exchange a valid ephemeral X-OpenSolen-IPC-Token for a short-lived HttpOnly; SameSite=Strict cookie."""
    if not ipc_state.is_ipc_mode_active():
        return JSONResponse(
            status_code=403,
            content={"detail": "Desktop IPC mode is not active."},
        )

    ipc_header_name = get_brand().ipc_header
    candidate = request.headers.get(ipc_header_name)
    if not ipc_state.verify_ipc_token(candidate):
        return JSONResponse(
            status_code=401,
            content={"detail": f"Missing or invalid {ipc_header_name} header."},
        )

    cookie_value = ipc_state.mint_desktop_cookie(DEFAULT_DESKTOP_COOKIE_TTL_SECONDS)
    response = JSONResponse(content={"ok": True})
    response.set_cookie(
        key=desktop_cookie_name(),
        value=cookie_value,
        max_age=DEFAULT_DESKTOP_COOKIE_TTL_SECONDS,
        httponly=True,
        samesite="strict",
        secure=False,
        path="/",
    )
    return response


@router.post("/login")
async def auth_login(payload: LoginRequest, request: Request):
    if not is_remote_auth_configured():
        return {"authenticated": True}

    client_host = request.client.host if request.client else None
    headers = _headers_from_request(request)
    client_key = get_rate_limit_client_key(client_host, headers)

    blocked, retry_after = login_rate_limiter.check_blocked(client_key)
    if blocked:
        return JSONResponse(
            status_code=429,
            content={
                "detail": f"Too many failed login attempts. Try again in {retry_after}s."
            },
            headers={"Retry-After": str(retry_after)},
        )

    valid = await verify_access_token_async(payload.token)
    if not valid:
        login_rate_limiter.record_failure(client_key)
        return JSONResponse(
            status_code=401,
            content={"detail": "Invalid passphrase or PIN."},
        )

    login_rate_limiter.clear_client(client_key)
    cookie_value = create_session_cookie_value()
    ttl_seconds = min(
        ABSOLUTE_SESSION_TTL_MAX_SECONDS,
        max(60, int(settings.opensolen_session_ttl_hours) * 3600),
    )
    secure = is_https_request(request.url.scheme, headers)
    cookie_key = session_cookie_name_for_request(request.url.scheme, headers)

    response = JSONResponse(content={"authenticated": True})
    response.set_cookie(
        key=cookie_key,
        value=cookie_value,
        max_age=ttl_seconds,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    return response


def _clear_session_cookies(response: JSONResponse, secure: bool) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=secure,
    )
    response.delete_cookie(
        key=HTTPS_SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=True,
    )


@router.post("/logout")
async def auth_logout(request: Request):
    headers = _headers_from_request(request)
    secure = is_https_request(request.url.scheme, headers)
    response = JSONResponse(content={"authenticated": False})
    _clear_session_cookies(response, secure)
    return response


@router.post("/logout-all")
async def auth_logout_all(request: Request):
    """Sign out all remote devices: rotate session HMAC key and cancel active remote SSE streams."""
    headers = _headers_from_request(request)
    secure = is_https_request(request.url.scheme, headers)
    rotate_session_hmac_key()
    cancelled_streams = active_remote_streams.cancel_all()
    response = JSONResponse(
        content={
            "authenticated": False,
            "revoked_all": True,
            "cancelled_streams": cancelled_streams,
        }
    )
    _clear_session_cookies(response, secure)
    return response


class AuthGateMiddleware:
    """
    Pure-ASGI middleware enforcing authentication on all non-exempt /api/* routes
    whenever remote auth is configured OR ephemeral desktop IPC mode is active.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)

        method = str(scope.get("method") or "GET").upper()
        if method == "OPTIONS":
            return await self.app(scope, receive, send)

        path = str(scope.get("path") or "")
        is_protected_doc_path = path in ("/docs", "/redoc", "/openapi.json")
        # Non-API paths (SPA index.html, /assets/*, /manifest.webmanifest, /icons/*) are public;
        # OpenAPI/Swagger endpoints are gated whenever auth is enabled.
        if not (path == "/api" or path.startswith("/api/") or is_protected_doc_path):
            return await self.app(scope, receive, send)

        # Public API endpoints
        if path in PUBLIC_API_PATHS:
            return await self.app(scope, receive, send)

        if not is_auth_enabled():
            return await self.app(scope, receive, send)

        client = scope.get("client")
        client_host = client[0] if isinstance(client, (tuple, list)) and client else None
        headers = _headers_from_scope(scope)

        _, authenticated, _ = check_request_auth(client_host, headers)
        if authenticated:
            return await self.app(scope, receive, send)

        body = json.dumps({"detail": "Authentication required."}).encode("utf-8")
        response_headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"www-authenticate", b"Bearer"),
        ]
        await send(
            {
                "type": "http.response.start",
                "status": 401,
                "headers": response_headers,
            }
        )
        await send({"type": "http.response.body", "body": body})
