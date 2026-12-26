"""
Live Playwright Browser Session Broker & Control Handoff for OpenSolen (Task P).

Responsibilities:
- Track per-conversation live browser state (URL, title, viewport, control_mode,
  latest base64 screenshot frame, status_text, updated_at).
- Broadcast `frame`, `control`, and `closed` events over per-conversation
  `asyncio.Queue` subscribers for `GET /api/browser/stream`.
- Synchronize Muse/Operator-style "Take over control" <-> "Hand back control":
  - `mode="user"` clears `agent_can_proceed` so `agent_loop.py` pauses cleanly
    before the next `playwright__*` tool call.
  - `mode="agent"` captures a fresh frame, records a handback context note, and
    sets `agent_can_proceed` so the agent resumes seamlessly from the updated page.
- Forward interactive user actions (`navigate`, `back`, `forward`, `reload`,
  `click`, `type`, `key`, `scroll`) to the Playwright MCP server while strictly
  enforcing SSRF validation (`is_safe_public_url()`) and keeping all unsafe
  code-execution tools (`browser_run_code_unsafe`, etc.) hard-denied.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from urllib.parse import urlparse

from app.services.mcp.manager import mcp_manager
from app.services.redaction import redact_text


def _validate_public_url(raw_url: str) -> bool:
    from app.services.research import is_safe_public_url

    return is_safe_public_url(raw_url)

logger = logging.getLogger(__name__)

ControlMode = Literal["agent", "user"]

ALLOWED_NAMED_KEYS: frozenset[str] = frozenset(
    {
        "Enter",
        "Tab",
        "Backspace",
        "Escape",
        "ArrowDown",
        "ArrowUp",
        "ArrowLeft",
        "ArrowRight",
        "PageDown",
        "PageUp",
        "Space",
        "Delete",
        "Home",
        "End",
    }
)

_PAGE_URL_RE = re.compile(
    r"(?:^|\n)\s*(?:-\s*)?(?:Page\s+URL|URL)\s*:\s*(https?://[^\s\r\n]+)",
    re.IGNORECASE,
)
_PAGE_TITLE_RE = re.compile(
    r"(?:^|\n)\s*(?:-\s*)?(?:Page\s+Title|Title)\s*:\s*([^\r\n]+)",
    re.IGNORECASE,
)
_SUBSCRIBER_QUEUE_MAX = 32


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_cdp_url(raw_url: str) -> str:
    """
    Validate that a Chrome DevTools Protocol endpoint is strictly bound to
    loopback (`127.0.0.1` or `localhost`) on an unprivileged port (`1024..65535`).
    """
    trimmed = str(raw_url or "").strip()
    if not trimmed:
        raise ValueError("cdp_url is required.")
    parsed = urlparse(trimmed)
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise ValueError("cdp_url must use http:// or https://.")
    if parsed.username or parsed.password:
        raise ValueError("cdp_url must not contain embedded credentials.")
    host = (parsed.hostname or "").strip().lower()
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("cdp_url host must be strictly 127.0.0.1 or localhost.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("cdp_url contains an invalid port.") from exc
    if port is None or port < 1024 or port > 65535:
        raise ValueError("cdp_url port must be between 1024 and 65535.")
    return f"{scheme}://{host}:{port}"


def _clean_frame_b64(raw_b64: Optional[str], default_mime: str = "image/png") -> tuple[Optional[str], str]:
    if not raw_b64:
        return None, default_mime
    cleaned = str(raw_b64).strip()
    mime = (default_mime or "image/png").strip().lower()
    if cleaned.startswith("data:") and "," in cleaned:
        header, cleaned = cleaned.split(",", 1)
        if ";" in header:
            parsed_mime = header[5:].split(";", 1)[0].strip().lower()
            if parsed_mime:
                mime = parsed_mime
    return (cleaned or None), mime


@dataclass
class BrowserLiveSession:
    conversation_id: str
    active: bool = False
    url: str = ""
    title: str = ""
    viewport_width: int = 1280
    viewport_height: int = 720
    control_mode: ControlMode = "agent"
    status: Literal["idle", "browsing"] = "idle"
    agent_browsing: bool = False
    last_frame_b64: Optional[str] = None
    last_frame_mime: str = "image/png"
    status_text: str = ""
    updated_at: str = field(default_factory=_utc_now_iso)
    agent_can_proceed: asyncio.Event = field(default_factory=asyncio.Event)
    pending_handback_note: Optional[str] = None
    subscribers: set[asyncio.Queue[dict[str, Any]]] = field(default_factory=set)

    def __post_init__(self) -> None:
        if self.control_mode == "agent":
            self.agent_can_proceed.set()
        else:
            self.agent_can_proceed.clear()

    def to_dict(self, *, include_frame: bool = True) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "conversation_id": self.conversation_id,
            "active": self.active,
            "url": self.url,
            "title": self.title,
            "viewport_width": self.viewport_width,
            "viewport_height": self.viewport_height,
            "control_mode": self.control_mode,
            "status": self.status,
            "agent_browsing": self.agent_browsing,
            "last_frame_mime": self.last_frame_mime,
            "status_text": self.status_text,
            "updated_at": self.updated_at,
        }
        if include_frame:
            payload["last_frame_b64"] = self.last_frame_b64
        else:
            payload["has_frame"] = bool(self.last_frame_b64)
        return payload


class BrowserLiveBroker:
    """In-memory per-conversation live Playwright browser session broker."""

    def __init__(self) -> None:
        self._sessions: dict[str, BrowserLiveSession] = {}
        self._cdp_endpoint: Optional[str] = None

    @property
    def cdp_endpoint(self) -> Optional[str]:
        return self._cdp_endpoint

    @property
    def has_desktop_cdp(self) -> bool:
        return bool(self._cdp_endpoint)

    async def register_cdp_endpoint(
        self,
        cdp_url: str,
        *,
        reconnect: bool = True,
    ) -> dict[str, Any]:
        """
        Validate and store the desktop embedded WebView2 CDP endpoint, then
        configure/reconnect Playwright MCP with `--cdp-endpoint=<cdp_url>`.
        """
        normalized = validate_cdp_url(cdp_url)
        self._cdp_endpoint = normalized
        pw_status = await mcp_manager.set_playwright_cdp_endpoint(
            normalized,
            reconnect=reconnect,
        )
        return {
            "ok": True,
            "cdp_url": normalized,
            "playwright": pw_status,
        }

    def _normalize_conv_id(self, conversation_id: str) -> str:
        cid = str(conversation_id or "").strip()
        if not cid:
            raise ValueError("conversation_id is required.")
        return cid

    def get_or_create_session(self, conversation_id: str) -> BrowserLiveSession:
        cid = self._normalize_conv_id(conversation_id)
        session = self._sessions.get(cid)
        if session is None:
            session = BrowserLiveSession(conversation_id=cid)
            self._sessions[cid] = session
        return session

    def get_state(self, conversation_id: str, *, include_frame: bool = True) -> dict[str, Any]:
        session = self.get_or_create_session(conversation_id)
        return session.to_dict(include_frame=include_frame)

    def subscribe(self, conversation_id: str) -> asyncio.Queue[dict[str, Any]]:
        session = self.get_or_create_session(conversation_id)
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_MAX)
        session.subscribers.add(queue)
        return queue

    def unsubscribe(self, conversation_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        cid = str(conversation_id or "").strip()
        session = self._sessions.get(cid)
        if session is not None:
            session.subscribers.discard(queue)

    def _broadcast(self, session: BrowserLiveSession, event_name: str, data: dict[str, Any]) -> None:
        if not session.subscribers:
            return
        message = {"event": event_name, "data": data}
        for queue in list(session.subscribers):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                pass

    def is_user_controlled(self, conversation_id: str) -> bool:
        cid = str(conversation_id or "").strip()
        session = self._sessions.get(cid)
        if session is None:
            return False
        return session.control_mode == "user" and not session.agent_can_proceed.is_set()

    def is_agent_browsing(self, conversation_id: str) -> bool:
        cid = str(conversation_id or "").strip()
        session = self._sessions.get(cid)
        if session is None:
            return False
        return bool(session.agent_browsing or session.status == "browsing")

    def mark_agent_idle(self, conversation_id: str) -> dict[str, Any]:
        """
        Transition the live browser session back to free user browsing when an
        agent turn finishes, errors, or is stopped — keeping the current webpage open.
        """
        session = self.get_or_create_session(conversation_id)
        session.status = "idle"
        session.agent_browsing = False
        session.control_mode = "user"
        session.status_text = ""
        session.agent_can_proceed.set()
        session.updated_at = _utc_now_iso()
        state = session.to_dict(include_frame=False)
        self._broadcast(session, "control", state)
        return state

    def consume_handback_note(self, conversation_id: str) -> Optional[str]:
        cid = str(conversation_id or "").strip()
        session = self._sessions.get(cid)
        if session is None:
            return None
        note = session.pending_handback_note
        session.pending_handback_note = None
        return note

    async def wait_for_agent_control(
        self,
        conversation_id: str,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> tuple[bool, Optional[str]]:
        """
        Block while the user has control of the browser for `conversation_id`.

        Returns `(proceed, handback_note)`:
        - `(True, note_or_none)` when the agent may proceed.
        - `(False, None)` if cancelled while waiting.
        """
        session = self.get_or_create_session(conversation_id)
        if session.agent_can_proceed.is_set():
            return True, self.consume_handback_note(conversation_id)

        if cancel_event is None:
            await session.agent_can_proceed.wait()
            return True, self.consume_handback_note(conversation_id)

        if cancel_event.is_set():
            return False, None

        control_task = asyncio.create_task(session.agent_can_proceed.wait())
        cancel_task = asyncio.create_task(cancel_event.wait())
        try:
            done, _pending = await asyncio.wait(
                {control_task, cancel_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if cancel_task in done and not session.agent_can_proceed.is_set():
                return False, None
            return True, self.consume_handback_note(conversation_id)
        finally:
            for t in (control_task, cancel_task):
                if not t.done():
                    t.cancel()
                    try:
                        await t
                    except asyncio.CancelledError:
                        pass

    def publish_frame(
        self,
        conversation_id: str,
        *,
        frame_b64: Optional[str] = None,
        frame_mime: str = "image/png",
        url: Optional[str] = None,
        title: Optional[str] = None,
        status_text: Optional[str] = None,
        viewport_width: Optional[int] = None,
        viewport_height: Optional[int] = None,
        activate: bool = True,
        status: Optional[Literal["idle", "browsing"]] = None,
        agent_browsing: Optional[bool] = None,
    ) -> dict[str, Any]:
        session = self.get_or_create_session(conversation_id)
        if activate:
            session.active = True
        if status is not None:
            session.status = status
            session.agent_browsing = status == "browsing" if agent_browsing is None else bool(agent_browsing)
            if status == "browsing" and session.control_mode != "user":
                session.control_mode = "agent"
                session.agent_can_proceed.set()
        elif agent_browsing is not None:
            session.agent_browsing = bool(agent_browsing)
            session.status = "browsing" if session.agent_browsing else "idle"
        if url is not None and str(url).strip():
            session.url = str(url).strip()
        if title is not None and str(title).strip():
            session.title = str(title).strip()
        if viewport_width is not None and viewport_width > 0:
            session.viewport_width = int(viewport_width)
        if viewport_height is not None and viewport_height > 0:
            session.viewport_height = int(viewport_height)
        if status_text is not None:
            session.status_text = str(status_text).strip()
        cleaned_b64, cleaned_mime = _clean_frame_b64(frame_b64, frame_mime)
        if cleaned_b64:
            session.last_frame_b64 = cleaned_b64
            session.last_frame_mime = cleaned_mime
        session.updated_at = _utc_now_iso()
        state = session.to_dict(include_frame=True)
        self._broadcast(session, "frame", state)
        return state

    async def set_control_mode(
        self,
        conversation_id: str,
        mode: ControlMode,
        *,
        capture_frame: bool = True,
    ) -> dict[str, Any]:
        normalized_mode = str(mode or "").strip().lower()
        if normalized_mode not in ("agent", "user"):
            raise ValueError("mode must be 'agent' or 'user'.")

        session = self.get_or_create_session(conversation_id)
        prev_mode = session.control_mode
        session.active = True

        if normalized_mode == "user":
            session.control_mode = "user"
            session.agent_can_proceed.clear()
            session.status_text = "You have control"
            session.updated_at = _utc_now_iso()
            state = session.to_dict(include_frame=True)
            self._broadcast(session, "control", state)
            return state

        # Handing back control to the agent
        if capture_frame:
            await self.capture_live_frame(
                conversation_id,
                timeout_seconds=4.0,
                status_text="Agent browsing…",
                broadcast=False,
            )

        if prev_mode == "user":
            url_desc = session.url or "the current page"
            session.pending_handback_note = (
                f"User took over browser control and handed it back on {url_desc}. "
                "Inspect the current page before continuing."
            )

        session.control_mode = "agent"
        session.status_text = "Agent browsing…"
        session.updated_at = _utc_now_iso()
        session.agent_can_proceed.set()
        state = session.to_dict(include_frame=True)
        self._broadcast(session, "control", state)
        return state

    def close_session(self, conversation_id: str) -> dict[str, Any]:
        session = self.get_or_create_session(conversation_id)
        session.active = False
        session.control_mode = "agent"
        session.status_text = "Closed"
        session.updated_at = _utc_now_iso()
        # Always unblock any waiting agent loop when closed
        session.agent_can_proceed.set()
        state = session.to_dict(include_frame=False)
        self._broadcast(session, "closed", state)
        return state

    def reset_for_tests(self) -> None:
        self._sessions.clear()
        self._cdp_endpoint = None

    def extract_page_metadata(
        self,
        tool_name: str,
        arguments: Optional[dict[str, Any]] = None,
        output_text: str = "",
    ) -> tuple[Optional[str], Optional[str]]:
        url: Optional[str] = None
        title: Optional[str] = None

        if isinstance(arguments, dict):
            raw_arg_url = arguments.get("url")
            if isinstance(raw_arg_url, str) and raw_arg_url.strip():
                url = raw_arg_url.strip()

        text = str(output_text or "")
        if text:
            m_url = _PAGE_URL_RE.search(text)
            if m_url:
                url = m_url.group(1).strip().rstrip(".,;)")
            m_title = _PAGE_TITLE_RE.search(text)
            if m_title:
                title = m_title.group(1).strip()

        return url, title

    def _get_playwright_tool_names(self) -> set[str]:
        servers = getattr(mcp_manager, "_servers", None)
        if not isinstance(servers, dict):
            return set()
        pw = servers.get("playwright")
        if pw is None:
            return set()
        names = set(getattr(pw, "tool_schemas", {}).keys())
        names.update(getattr(pw, "tool_name_map", {}).values())
        return names

    def _is_playwright_connected(self) -> bool:
        servers = getattr(mcp_manager, "_servers", None)
        if not isinstance(servers, dict):
            return False
        pw = servers.get("playwright")
        if pw is None:
            return False
        return bool(getattr(pw, "enabled", False) and getattr(pw, "is_connected", False))

    async def _call_playwright_tool(
        self,
        raw_tool_name: str,
        arguments: Optional[dict[str, Any]] = None,
        *,
        timeout_seconds: float = 15.0,
    ) -> tuple[str, bool, list[dict[str, str]]]:
        full_name = (
            raw_tool_name
            if raw_tool_name.startswith("playwright__")
            else f"playwright__{raw_tool_name}"
        )
        return await asyncio.wait_for(
            mcp_manager.call_tool_with_media(full_name, arguments or {}),
            timeout=timeout_seconds,
        )

    async def capture_live_frame(
        self,
        conversation_id: str,
        *,
        timeout_seconds: float = 4.0,
        fallback_url: Optional[str] = None,
        fallback_title: Optional[str] = None,
        status_text: Optional[str] = None,
        broadcast: bool = True,
    ) -> dict[str, Any]:
        """
        Best-effort lightweight screenshot capture via Playwright MCP.
        Never raises or fails the calling chat turn if Playwright is unavailable.
        """
        session = self.get_or_create_session(conversation_id)
        frame_b64: Optional[str] = None
        frame_mime = session.last_frame_mime or "image/png"
        detected_url = fallback_url
        detected_title = fallback_title

        try:
            output, ok, images = await self._call_playwright_tool(
                "browser_take_screenshot",
                {},
                timeout_seconds=timeout_seconds,
            )
            if ok:
                parsed_url, parsed_title = self.extract_page_metadata(
                    "browser_take_screenshot", {}, output
                )
                if parsed_url:
                    detected_url = parsed_url
                if parsed_title:
                    detected_title = parsed_title
                if images:
                    last_img = images[-1]
                    frame_b64 = last_img.get("data")
                    frame_mime = last_img.get("mime_type") or "image/png"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug(
                "Best-effort live screenshot skipped for %s: %s",
                conversation_id,
                redact_text(str(exc))[:200],
            )

        if broadcast:
            return self.publish_frame(
                conversation_id,
                frame_b64=frame_b64,
                frame_mime=frame_mime,
                url=detected_url,
                title=detected_title,
                status_text=status_text,
                activate=True,
            )

        session.active = True
        if detected_url:
            session.url = detected_url
        if detected_title:
            session.title = detected_title
        if status_text is not None:
            session.status_text = status_text
        cleaned_b64, cleaned_mime = _clean_frame_b64(frame_b64, frame_mime)
        if cleaned_b64:
            session.last_frame_b64 = cleaned_b64
            session.last_frame_mime = cleaned_mime
        session.updated_at = _utc_now_iso()
        return session.to_dict(include_frame=True)

    async def handle_user_input(
        self,
        conversation_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """
        Forward an interactive user browser action to Playwright MCP and
        publish the refreshed frame to all subscribers.
        """
        session = self.get_or_create_session(conversation_id)
        action = str(payload.get("action") or "").strip().lower()
        if action not in {"navigate", "back", "forward", "reload", "click", "type", "key", "scroll"}:
            raise ValueError(f"Unsupported browser action: '{action}'.")

        standalone = bool(payload.get("standalone", False))

        # Allow standalone in-app source viewing (`navigate` when not active or explicitly standalone)
        # by putting the session into user mode automatically; otherwise require user control.
        if action == "navigate" and (standalone or not session.active):
            session.active = True
            session.control_mode = "user"
            session.agent_can_proceed.clear()
            session.status_text = "You have control"
        elif session.control_mode != "user":
            raise PermissionError(
                "Agent currently has browser control. Click 'Take over control' first."
            )

        available_tools = self._get_playwright_tool_names()
        ok = True
        output_text = ""
        raw_images: list[dict[str, str]] = []
        nav_url: Optional[str] = None

        if action == "navigate":
            raw_url = str(payload.get("url") or "").strip()
            if not raw_url:
                raise ValueError("URL is required for navigate action.")
            if not _validate_public_url(raw_url):
                raise ValueError(
                    "Blocked unsafe URL: only public http/https URLs are permitted."
                )
            nav_url = raw_url
            session.url = raw_url
            output_text, ok, raw_images = await self._call_playwright_tool(
                "browser_navigate",
                {"url": raw_url},
                timeout_seconds=25.0,
            )

        elif action == "back":
            if not available_tools or "browser_navigate_back" in available_tools:
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_navigate_back",
                    {},
                    timeout_seconds=15.0,
                )
            else:
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_press_key",
                    {"key": "Alt+ArrowLeft"},
                    timeout_seconds=10.0,
                )

        elif action == "forward":
            if "browser_navigate_forward" in available_tools:
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_navigate_forward",
                    {},
                    timeout_seconds=15.0,
                )
            else:
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_press_key",
                    {"key": "Alt+ArrowRight"},
                    timeout_seconds=10.0,
                )

        elif action == "reload":
            if "browser_reload" in available_tools:
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_reload",
                    {},
                    timeout_seconds=20.0,
                )
            elif session.url and _validate_public_url(session.url):
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_navigate",
                    {"url": session.url},
                    timeout_seconds=20.0,
                )
            else:
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_press_key",
                    {"key": "F5"},
                    timeout_seconds=10.0,
                )

        elif action == "click":
            try:
                x_ratio = float(payload.get("x_ratio", 0.5))
                y_ratio = float(payload.get("y_ratio", 0.5))
            except (TypeError, ValueError) as exc:
                raise ValueError("x_ratio and y_ratio must be numbers between 0 and 1.") from exc
            x_ratio = max(0.0, min(1.0, x_ratio))
            y_ratio = max(0.0, min(1.0, y_ratio))
            x_px = int(round(x_ratio * session.viewport_width))
            y_px = int(round(y_ratio * session.viewport_height))
            if not available_tools or "browser_mouse_click_xy" in available_tools:
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_mouse_click_xy",
                    {"x": x_px, "y": y_px, "element": "viewport"},
                    timeout_seconds=15.0,
                )
            else:
                output_text = (
                    f"Coordinate click ({x_px}, {y_px}) is not supported by the active Playwright MCP build."
                )
                ok = False

        elif action == "type":
            text = str(payload.get("text") or "")
            submit = bool(payload.get("submit", False))
            if not text and not submit:
                raise ValueError("text is required for type action.")
            if text:
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_type",
                    {"text": text, "submit": submit},
                    timeout_seconds=15.0,
                )
                # Fallback if browser_type requires a DOM ref when user clicked via coordinates
                if not ok and len(text) <= 200:
                    last_ok = True
                    for ch in text:
                        key_name = "Space" if ch == " " else ch
                        _o, step_ok, _imgs = await self._call_playwright_tool(
                            "browser_press_key",
                            {"key": key_name},
                            timeout_seconds=5.0,
                        )
                        if not step_ok:
                            last_ok = False
                            break
                    if last_ok and submit:
                        output_text, ok, raw_images = await self._call_playwright_tool(
                            "browser_press_key",
                            {"key": "Enter"},
                            timeout_seconds=10.0,
                        )
                    else:
                        ok = last_ok
            elif submit:
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_press_key",
                    {"key": "Enter"},
                    timeout_seconds=10.0,
                )

        elif action == "key":
            key_name = str(payload.get("key") or "").strip()
            if key_name not in ALLOWED_NAMED_KEYS:
                raise ValueError(f"Unsupported key '{key_name}'.")
            output_text, ok, raw_images = await self._call_playwright_tool(
                "browser_press_key",
                {"key": key_name},
                timeout_seconds=10.0,
            )

        elif action == "scroll":
            try:
                delta_x = int(payload.get("delta_x", 0) or 0)
                delta_y = int(payload.get("delta_y", 320) or 0)
            except (TypeError, ValueError) as exc:
                raise ValueError("delta_x and delta_y must be integers.") from exc
            if "browser_mouse_wheel" in available_tools:
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_mouse_wheel",
                    {"deltaX": delta_x, "deltaY": delta_y},
                    timeout_seconds=10.0,
                )
            else:
                fallback_key = "PageDown" if delta_y >= 0 else "PageUp"
                output_text, ok, raw_images = await self._call_playwright_tool(
                    "browser_press_key",
                    {"key": fallback_key},
                    timeout_seconds=10.0,
                )

        parsed_url, parsed_title = self.extract_page_metadata(action, payload, output_text)
        final_url = parsed_url or nav_url or session.url
        final_title = parsed_title or session.title

        if raw_images:
            last_img = raw_images[-1]
            state = self.publish_frame(
                conversation_id,
                frame_b64=last_img.get("data"),
                frame_mime=last_img.get("mime_type") or "image/png",
                url=final_url,
                title=final_title,
                status_text="You have control",
                activate=True,
            )
        else:
            state = await self.capture_live_frame(
                conversation_id,
                timeout_seconds=4.0,
                fallback_url=final_url,
                fallback_title=final_title,
                status_text="You have control",
                broadcast=True,
            )

        return {
            "ok": bool(ok),
            "message": redact_text(output_text)[:300] if output_text else "",
            "state": state,
        }


browser_live_broker = BrowserLiveBroker()
