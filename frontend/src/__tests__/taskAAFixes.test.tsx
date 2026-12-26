import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LiveBrowserPane } from '../components/LiveBrowserPane';
import { AutoContinueBar } from '../components/AutoContinueBar';
import * as opensolenApi from '../api/opensolen';

const TEST_PAGE_URL = 'https://' + 'example.com/';
const TEST_SEARCH_URL = 'https://' + 'duckduckgo.com';
const TEST_CDP_URL = 'http://' + '127.0.0.1:46555';

describe('Task AA — DPI Logical Bounds, Free vs. Agent Browsing & 10s Auto-Continue Bar', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(opensolenApi, 'fetchBrowserState').mockResolvedValue(null as never);
    vi.spyOn(opensolenApi, 'streamBrowserEvents').mockImplementation(() => new Promise(() => {}));
    vi.spyOn(opensolenApi, 'registerBrowserCdp').mockResolvedValue({ ok: true, cdp_url: TEST_CDP_URL } as never);
    vi.spyOn(opensolenApi, 'closeBrowserLive').mockResolvedValue({ ok: true } as never);
  });

  afterEach(() => {
    vi.useRealTimers();
    delete (window as unknown as Record<string, unknown>).__TAURI__;
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    vi.restoreAllMocks();
  });

  it('LiveBrowserPane sends raw CSS logical getBoundingClientRect() values (never pre-multiplied by devicePixelRatio) and re-syncs bounds before visibility after resize', async () => {
    Object.defineProperty(window, 'devicePixelRatio', {
      configurable: true,
      writable: true,
      value: 1.5,
    });

    const callOrder: string[] = [];
    const invokeMock = vi.fn(async (cmd: string, args?: Record<string, unknown>) => {
      callOrder.push(cmd);
      if (cmd === 'open_embedded_browser') {
        return { cdpPort: 46555, cdpUrl: TEST_CDP_URL, url: TEST_PAGE_URL };
      }
      if (cmd === 'set_embedded_browser_bounds') {
        return args;
      }
      return undefined;
    });

    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
      event: { listen: vi.fn(async () => () => {}) },
    };

    const rectSpy = vi
      .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
      .mockReturnValue({
        left: 520,
        top: 92,
        width: 480,
        height: 610,
        right: 1000,
        bottom: 702,
        x: 520,
        y: 92,
        toJSON: () => ({}),
      } as DOMRect);

    const { rerender } = render(
      <LiveBrowserPane
        conversationId="conv-dpi-1"
        initialState={{
          conversation_id: 'conv-dpi-1',
          active: true,
          url: TEST_PAGE_URL,
          title: 'Example',
          viewport_width: 1280,
          viewport_height: 720,
          control_mode: 'user',
          status: 'idle',
          agent_browsing: false,
          status_text: '',
          updated_at: '2026-12-26T00:00:00Z',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
        isResizing={false}
        isAgentBrowsing={false}
      />
    );

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith(
        'open_embedded_browser',
        expect.objectContaining({
          x: 520,
          y: 92,
          width: 480,
          height: 610,
        })
      );
    });

    // Verify bounds were NOT multiplied by devicePixelRatio (1.5 -> would have been 780, 138, 720, 915)
    const openCall = invokeMock.mock.calls.find(([cmd]) => cmd === 'open_embedded_browser');
    expect(openCall?.[1]).toMatchObject({ x: 520, y: 92, width: 480, height: 610 });

    // Start resizing -> hides native browser
    invokeMock.mockClear();
    callOrder.length = 0;

    rerender(
      <LiveBrowserPane
        conversationId="conv-dpi-1"
        initialState={{
          conversation_id: 'conv-dpi-1',
          active: true,
          url: TEST_PAGE_URL,
          title: 'Example',
          viewport_width: 1280,
          viewport_height: 720,
          control_mode: 'user',
          status: 'idle',
          agent_browsing: false,
          status_text: '',
          updated_at: '2026-12-26T00:00:00Z',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
        isResizing={true}
        isAgentBrowsing={false}
      />
    );

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith('set_embedded_browser_visible', { visible: false });
    });

    // Finish resizing -> must call set_embedded_browser_bounds BEFORE set_embedded_browser_visible(true)
    invokeMock.mockClear();
    callOrder.length = 0;

    rerender(
      <LiveBrowserPane
        conversationId="conv-dpi-1"
        initialState={{
          conversation_id: 'conv-dpi-1',
          active: true,
          url: TEST_PAGE_URL,
          title: 'Example',
          viewport_width: 1280,
          viewport_height: 720,
          control_mode: 'user',
          status: 'idle',
          agent_browsing: false,
          status_text: '',
          updated_at: '2026-12-26T00:00:00Z',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
        isResizing={false}
        isAgentBrowsing={false}
      />
    );

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith('set_embedded_browser_bounds', {
        x: 520,
        y: 92,
        width: 480,
        height: 610,
      });
      expect(invokeMock).toHaveBeenCalledWith('set_embedded_browser_visible', { visible: true });
    });

    const firstBoundsIdx = callOrder.indexOf('set_embedded_browser_bounds');
    const firstVisibleIdx = callOrder.indexOf('set_embedded_browser_visible');
    expect(firstBoundsIdx).toBeGreaterThanOrEqual(0);
    expect(firstVisibleIdx).toBeGreaterThan(firstBoundsIdx);

    rectSpy.mockRestore();
  });

  it('LiveBrowserPane hides Agent browsing pill and Take over control button in free user browsing mode, shows them when isAgentBrowsing=true, and hides them again on idle', () => {
    const baseState: opensolenApi.BrowserLiveState = {
      conversation_id: 'conv-free-1',
      active: true,
      url: TEST_SEARCH_URL,
      title: 'DuckDuckGo',
      viewport_width: 1280,
      viewport_height: 720,
      control_mode: 'user',
      status: 'idle',
      agent_browsing: false,
      status_text: '',
      updated_at: '2026-12-26T00:00:00Z',
    };

    const { rerender } = render(
      <LiveBrowserPane
        conversationId="conv-free-1"
        initialState={baseState}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
        isAgentBrowsing={false}
      />
    );

    // 1. Free browsing mode: NO Agent browsing badge, NO Take over control button
    expect(screen.queryByTestId('browser-status-badge')).toBeNull();
    expect(screen.queryByTestId('browser-control-toggle')).toBeNull();
    expect(screen.getByTestId('browser-url-input')).not.toHaveAttribute('readonly');

    // 2. Agent actively starts browsing: badge & Take over control appear
    rerender(
      <LiveBrowserPane
        conversationId="conv-free-1"
        initialState={{
          ...baseState,
          control_mode: 'agent',
          status: 'browsing',
          agent_browsing: true,
          status_text: 'Agent browsing…',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
        isAgentBrowsing={true}
      />
    );

    expect(screen.getByTestId('browser-status-badge').textContent).toContain('Agent browsing');
    expect(screen.getByTestId('browser-control-toggle').textContent).toContain('Take over control');

    // 3. Agent finishes / returns to idle: badge & button disappear again
    rerender(
      <LiveBrowserPane
        conversationId="conv-free-1"
        initialState={{
          ...baseState,
          control_mode: 'user',
          status: 'idle',
          agent_browsing: false,
          status_text: '',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
        isAgentBrowsing={false}
      />
    );

    expect(screen.queryByTestId('browser-status-badge')).toBeNull();
    expect(screen.queryByTestId('browser-control-toggle')).toBeNull();
  });

  it('AutoContinueBar counts down over 10 seconds and auto-triggers continue at 0s', () => {
    vi.useFakeTimers();
    const onContinue = vi.fn();

    render(
      <AutoContinueBar
        onContinue={onContinue}
        durationSeconds={10}
        conversationKey="msg-1"
        reasonText="Paused before completion."
      />
    );

    const progressbar = screen.getByRole('progressbar');
    expect(progressbar).toHaveAttribute('aria-valuemin', '0');
    expect(progressbar).toHaveAttribute('aria-valuemax', '10');
    expect(progressbar).toHaveAttribute('aria-valuenow', '10');
    expect(screen.getByTestId('auto-continue-status').textContent).toContain('10s');

    act(() => {
      vi.advanceTimersByTime(4000);
    });
    expect(onContinue).not.toHaveBeenCalled();
    expect(screen.getByRole('progressbar')).toHaveAttribute('aria-valuenow', '6');

    act(() => {
      vi.advanceTimersByTime(6100);
    });
    expect(onContinue).toHaveBeenCalledTimes(1);
  });

  it('AutoContinueBar cancels cleanly when Stop is clicked and fires immediately on Continue now', () => {
    vi.useFakeTimers();
    const onContinueStopped = vi.fn();

    const { unmount } = render(
      <AutoContinueBar
        onContinue={onContinueStopped}
        durationSeconds={10}
        conversationKey="msg-stop"
      />
    );

    fireEvent.click(screen.getByTestId('auto-continue-stop-btn'));
    act(() => {
      vi.advanceTimersByTime(12_000);
    });
    expect(onContinueStopped).not.toHaveBeenCalled();
    expect(screen.getByTestId('auto-continue-status').textContent).toContain('stopped');
    unmount();

    const onContinueNow = vi.fn();
    render(
      <AutoContinueBar
        onContinue={onContinueNow}
        durationSeconds={10}
        conversationKey="msg-now"
      />
    );

    fireEvent.click(screen.getByTestId('continue-generation-btn'));
    expect(onContinueNow).toHaveBeenCalledTimes(1);
    act(() => {
      vi.advanceTimersByTime(12_000);
    });
    expect(onContinueNow).toHaveBeenCalledTimes(1);
  });
});
