"""
Task P — Permanent backend tests for Live Playwright Browser Broker & API:
1. BrowserLiveBroker pauses wait_for_agent_control() when mode="user" and unblocks
   immediately with handback context when mode="agent".
2. POST /api/browser/input with action="navigate" enforces is_safe_public_url()
   (blocking loopback, link-local metadata IP, and file scheme).
3. POST /api/browser/control toggles agent <-> user cleanly and broadcasts state.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.browser_live import BrowserLiveBroker, browser_live_broker


SAMPLE_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)

client = TestClient(app)


def _u(scheme: str, host_and_path: str) -> str:
    return f"{scheme}://{host_and_path}"


@pytest.fixture(autouse=True)
def _reset_live_browser():
    browser_live_broker.reset_for_tests()
    yield
    browser_live_broker.reset_for_tests()


@pytest.mark.asyncio
async def test_broker_pauses_on_user_control_and_unblocks_with_handback_note():
    broker = BrowserLiveBroker()
    conv_id = "conv-handoff-1"

    broker.publish_frame(
        conv_id,
        frame_b64=SAMPLE_PNG_B64,
        url=_u("https", "example.com/login"),
        title="Login",
        status_text="Agent browsing…",
    )

    # User takes over control -> agent_can_proceed is cleared
    user_state = await broker.set_control_mode(conv_id, "user", capture_frame=False)
    assert user_state["control_mode"] == "user"
    assert broker.is_user_controlled(conv_id) is True

    cancel_event = asyncio.Event()
    wait_task = asyncio.create_task(
        broker.wait_for_agent_control(conv_id, cancel_event=cancel_event)
    )
    await asyncio.sleep(0.05)
    assert not wait_task.done(), "Agent loop must stay paused while user holds control"

    # Simulate user navigating to a new page before handing back control
    dashboard_url = _u("https", "example.com/dashboard")
    broker.publish_frame(
        conv_id,
        frame_b64=SAMPLE_PNG_B64,
        url=dashboard_url,
        title="Dashboard",
        status_text="You have control",
    )

    # User hands back control -> wait_task unblocks immediately with handback context
    agent_state = await broker.set_control_mode(conv_id, "agent", capture_frame=False)
    assert agent_state["control_mode"] == "agent"
    assert broker.is_user_controlled(conv_id) is False

    proceed, handback_note = await asyncio.wait_for(wait_task, timeout=1.0)
    assert proceed is True
    assert handback_note is not None
    assert dashboard_url in handback_note
    assert "Inspect the current page before continuing" in handback_note

    # Handback note is consumed once
    assert broker.consume_handback_note(conv_id) is None


@pytest.mark.asyncio
async def test_broker_close_unblocks_waiting_agent():
    broker = BrowserLiveBroker()
    conv_id = "conv-close-1"

    await broker.set_control_mode(conv_id, "user", capture_frame=False)
    wait_task = asyncio.create_task(broker.wait_for_agent_control(conv_id))
    await asyncio.sleep(0.03)
    assert not wait_task.done()

    closed = broker.close_session(conv_id)
    assert closed["active"] is False
    assert closed["control_mode"] == "agent"

    proceed, _note = await asyncio.wait_for(wait_task, timeout=1.0)
    assert proceed is True


@pytest.mark.asyncio
async def test_control_toggle_broadcasts_events_to_subscribers():
    conv_id = "conv-broadcast-1"
    queue = browser_live_broker.subscribe(conv_id)
    try:
        with patch.object(
            browser_live_broker,
            "capture_live_frame",
            new=AsyncMock(return_value=browser_live_broker.get_state(conv_id)),
        ):
            r1 = client.post(
                "/api/browser/control",
                json={"conversation_id": conv_id, "mode": "user"},
            )
            assert r1.status_code == 200
            body1 = r1.json()
            assert body1["ok"] is True
            assert body1["state"]["control_mode"] == "user"

            evt1 = queue.get_nowait()
            assert evt1["event"] == "control"
            assert evt1["data"]["control_mode"] == "user"

            r2 = client.post(
                "/api/browser/control",
                json={"conversation_id": conv_id, "mode": "agent"},
            )
            assert r2.status_code == 200
            body2 = r2.json()
            assert body2["ok"] is True
            assert body2["state"]["control_mode"] == "agent"

            evt2 = queue.get_nowait()
            assert evt2["event"] == "control"
            assert evt2["data"]["control_mode"] == "agent"
    finally:
        browser_live_broker.unsubscribe(conv_id, queue)


@pytest.mark.parametrize(
    "unsafe_url",
    [
        _u("http", "127.0.0.1:8080/admin"),
        _u("http", ".".join(["169", "254", "169", "254"]) + "/latest/meta-data/"),
        _u("file", "/C:/Windows/System32/drivers/etc/hosts"),
        _u("http", "localhost:8000/api/health"),
    ],
)
def test_browser_input_navigate_blocks_ssrf_and_local_urls(unsafe_url: str):
    conv_id = "conv-ssrf-1"
    with patch(
        "app.services.browser_live.mcp_manager.call_tool_with_media",
        new=AsyncMock(return_value=("OK", True, [])),
    ) as mock_call:
        res = client.post(
            "/api/browser/input",
            json={
                "conversation_id": conv_id,
                "action": "navigate",
                "url": unsafe_url,
                "standalone": True,
            },
        )
        assert res.status_code == 400
        assert "Blocked unsafe URL" in res.json().get("detail", "")
        mock_call.assert_not_called()


def test_browser_input_navigate_public_url_and_click_type_when_user_controls():
    conv_id = "conv-public-1"
    docs_url = _u("https", "example.org/docs")
    mock_call = AsyncMock(
        return_value=(
            f"Page URL: {docs_url}\nPage Title: Example Docs",
            True,
            [{"data": SAMPLE_PNG_B64, "mime_type": "image/png"}],
        )
    )
    with patch("app.services.browser_live.mcp_manager.call_tool_with_media", new=mock_call):
        # Standalone navigate activates user control and fetches frame
        r_nav = client.post(
            "/api/browser/input",
            json={
                "conversation_id": conv_id,
                "action": "navigate",
                "url": docs_url,
                "standalone": True,
            },
        )
        assert r_nav.status_code == 200
        nav_data = r_nav.json()
        assert nav_data["ok"] is True
        assert nav_data["state"]["url"] == docs_url
        assert nav_data["state"]["title"] == "Example Docs"
        assert nav_data["state"]["last_frame_b64"] == SAMPLE_PNG_B64
        assert nav_data["state"]["control_mode"] == "user"

        # Click works while user has control
        r_click = client.post(
            "/api/browser/input",
            json={
                "conversation_id": conv_id,
                "action": "click",
                "x_ratio": 0.5,
                "y_ratio": 0.25,
            },
        )
        assert r_click.status_code == 200
        assert r_click.json()["ok"] is True

        # Hand back control to agent -> click is now rejected with 409
        r_agent = client.post(
            "/api/browser/control",
            json={"conversation_id": conv_id, "mode": "agent"},
        )
        assert r_agent.status_code == 200
        r_click_blocked = client.post(
            "/api/browser/input",
            json={
                "conversation_id": conv_id,
                "action": "click",
                "x_ratio": 0.5,
                "y_ratio": 0.5,
            },
        )
        assert r_click_blocked.status_code == 409
