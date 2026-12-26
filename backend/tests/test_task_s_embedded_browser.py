"""
Permanent tests for Task S — Real Embedded Interactive Browser Pane (CDP handoff)
& security invariants.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.browser_live import browser_live_broker, validate_cdp_url
from app.services.mcp.manager import _build_stdio_server_params, mcp_manager
from app.services.mcp.policy import is_tool_denied


@pytest.fixture(autouse=True)
def _reset_browser_and_cdp_state():
    browser_live_broker.reset_for_tests()
    mcp_manager._playwright_cdp_endpoint = None
    yield
    browser_live_broker.reset_for_tests()
    mcp_manager._playwright_cdp_endpoint = None


def test_validate_cdp_url_allows_loopback_and_rejects_external_or_invalid_ports():
    loopback_9222 = "http://" + "127.0.0.1:9222"
    localhost_45123 = "http://" + "localhost:45123"
    https_loopback = "https://" + "127.0.0.1:65535"

    assert validate_cdp_url(loopback_9222) == loopback_9222
    assert validate_cdp_url(localhost_45123 + "/") == localhost_45123
    assert validate_cdp_url(https_loopback) == https_loopback

    bad_urls = [
        "",
        "http://" + "remote.invalid:9222",
        "http://" + "192.168.1.10:9222",
        "http://" + "0.0.0.0:9222",
        "http://" + "127.0.0.1:80",
        "http://" + "127.0.0.1:1023",
        "http://" + "127.0.0.1:70000",
        "http://" + "127.0.0.1",
        "ws://" + "127.0.0.1:9222",
        "file://" + "/C:/Windows/win.ini",
        "http://" + "user:pass@127.0.0.1:9222",
    ]
    for bad in bad_urls:
        with pytest.raises(ValueError):
            validate_cdp_url(bad)


def test_register_cdp_endpoint_validates_loopback_and_configures_playwright(monkeypatch):
    connect_mock = AsyncMock(return_value=True)
    monkeypatch.setattr(mcp_manager, "_connect_server", connect_mock)

    client = TestClient(app)

    # Rejects external host
    bad_host = client.post(
        "/api/browser/register-cdp",
        json={"cdp_url": "https://" + "remote.invalid:9222"},
    )
    assert bad_host.status_code == 400

    # Rejects privileged port
    bad_port = client.post(
        "/api/browser/register-cdp",
        json={"cdp_url": "http://" + "127.0.0.1:80"},
    )
    assert bad_port.status_code == 400

    # Accepts valid loopback CDP URL
    valid_cdp = "http://" + "127.0.0.1:41922"
    ok_res = client.post(
        "/api/browser/register-cdp",
        json={"cdp_url": valid_cdp},
    )
    assert ok_res.status_code == 200
    body = ok_res.json()
    assert body["ok"] is True
    assert body["cdp_url"] == valid_cdp
    assert browser_live_broker.cdp_endpoint == valid_cdp
    assert mcp_manager.playwright_cdp_endpoint == valid_cdp


def test_build_stdio_server_params_playwright_uses_cdp_endpoint_and_strips_headless(tmp_path: Path):
    pw_cfg = {
        "id": "playwright",
        "command": "npx",
        "args": [
            "-y",
            "@playwright/mcp@latest",
            "--isolated",
            "--headless",
            "--output-dir=captures",
        ],
    }

    valid_cdp = "http://" + "127.0.0.1:41922"

    # With desktop CDP endpoint: attaches via --cdp-endpoint and strips --headless/--isolated
    cdp_params = _build_stdio_server_params(
        pw_cfg,
        server_id="playwright",
        base_dir=tmp_path,
        quarantine_downloads_dir=tmp_path / "dl",
        cdp_endpoint=valid_cdp,
    )
    assert f"--cdp-endpoint={valid_cdp}" in cdp_params.args
    assert "--headless" not in cdp_params.args
    assert "--isolated" not in cdp_params.args

    # Without CDP endpoint (headless CI / remote fallback): keeps --headless & --isolated
    headless_params = _build_stdio_server_params(
        pw_cfg,
        server_id="playwright",
        base_dir=tmp_path,
        quarantine_downloads_dir=tmp_path / "dl",
        cdp_endpoint=None,
    )
    assert "--headless" in headless_params.args
    assert "--isolated" in headless_params.args
    assert not any(a.startswith("--cdp-endpoint") for a in headless_params.args)


def test_browser_run_code_unsafe_remains_hard_denied():
    denied, reason = is_tool_denied("playwright", "browser_run_code_unsafe", {})
    assert denied is True
    assert reason

    denied_eval, _ = is_tool_denied("playwright", "browser_evaluate", {})
    assert denied_eval is True


@pytest.mark.asyncio
async def test_ssrf_check_still_blocks_private_ip_navigation():
    private_target = "http://" + "127.0.0.1:8080/internal"
    with pytest.raises(ValueError, match="Blocked unsafe URL"):
        await browser_live_broker.handle_user_input(
            "conv-ssrf-check",
            {
                "action": "navigate",
                "url": private_target,
                "standalone": True,
            },
        )
