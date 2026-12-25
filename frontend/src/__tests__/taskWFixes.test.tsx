import React, { useRef, useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LiveBrowserPane } from '../components/LiveBrowserPane';
import { SplitPaneResizer } from '../components/SplitPaneResizer';
import { MessageBubble } from '../components/MessageBubble';
import App from '../App';
import * as opensolenApi from '../api/opensolen';
import { resetDesktopBootstrapForTests } from '../api/desktopIpc';

const TEST_PAGE_URL = 'https://' + 'example.com';
const TEST_CDP_URL = 'http://' + '127.0.0.1:46123';
const TEST_API_BASE = 'http://' + '127.0.0.1:8080';

describe('Task W — Child WebView2 Lifecycle, Smooth Resize, Popover Hiding & Desktop Reconnect', () => {
  const originalTauri = (window as unknown as Record<string, unknown>).__TAURI__;
  const originalResizeObserver = globalThis.ResizeObserver;

  beforeEach(() => {
    resetDesktopBootstrapForTests();
    vi.spyOn(opensolenApi, 'fetchBrowserState').mockResolvedValue({
      conversation_id: 'conv-task-w',
      active: true,
      url: TEST_PAGE_URL,
      title: 'Example Domain',
      viewport_width: 1280,
      viewport_height: 720,
      control_mode: 'user',
      status_text: 'You have control',
      updated_at: '2026-12-25T16:00:00Z',
    });
    vi.spyOn(opensolenApi, 'streamBrowserEvents').mockResolvedValue(undefined);
    vi.spyOn(opensolenApi, 'closeBrowserLive').mockResolvedValue({
      ok: true,
      state: {
        conversation_id: 'conv-task-w',
        active: false,
        url: '',
        title: '',
        viewport_width: 1280,
        viewport_height: 720,
        control_mode: 'agent',
        status_text: 'Closed',
        updated_at: '2026-12-25T16:00:01Z',
      },
    });
    vi.spyOn(opensolenApi, 'registerBrowserCdp').mockResolvedValue({
      ok: true,
      cdp_url: TEST_CDP_URL,
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    if (originalTauri === undefined) {
      delete (window as unknown as Record<string, unknown>).__TAURI__;
    } else {
      (window as unknown as Record<string, unknown>).__TAURI__ = originalTauri;
    }
    globalThis.ResizeObserver = originalResizeObserver;
  });

  it('calls closeEmbeddedBrowser when LiveBrowserPane unmounts while openEmbeddedBrowser is still pending', async () => {
    let resolveOpen!: (val: { cdpPort: number; cdpUrl: string; url: string }) => void;
    const openPromise = new Promise<{ cdpPort: number; cdpUrl: string; url: string }>((resolve) => {
      resolveOpen = resolve;
    });

    const invokeMock = vi.fn((cmd: string) => {
      if (cmd === 'open_embedded_browser') return openPromise;
      return Promise.resolve(undefined);
    });
    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
      event: { listen: vi.fn(async () => () => {}) },
    };

    const { unmount } = render(
      <LiveBrowserPane
        conversationId="conv-task-w"
        initialState={{
          conversation_id: 'conv-task-w',
          active: true,
          url: TEST_PAGE_URL,
          title: 'Example Domain',
          viewport_width: 1280,
          viewport_height: 720,
          control_mode: 'user',
          status_text: 'You have control',
          updated_at: '2026-12-25T16:00:00Z',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
      />
    );

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith('open_embedded_browser', expect.any(Object));
    });

    // Unmount before open_embedded_browser resolves
    unmount();
    const closeCallsBeforeResolve = invokeMock.mock.calls.filter(
      ([cmd]) => cmd === 'close_embedded_browser'
    ).length;
    expect(closeCallsBeforeResolve).toBeGreaterThanOrEqual(1);

    // Resolve the stale open -> cancelled guard must immediately call close_embedded_browser again
    resolveOpen({ cdpPort: 46123, cdpUrl: TEST_CDP_URL, url: TEST_PAGE_URL });
    await waitFor(() => {
      const closeCallsAfterResolve = invokeMock.mock.calls.filter(
        ([cmd]) => cmd === 'close_embedded_browser'
      ).length;
      expect(closeCallsAfterResolve).toBeGreaterThan(closeCallsBeforeResolve);
    });
  });

  it('hides native browser during SplitPaneResizer drag and restores bounds + visibility on pointerup', async () => {
    const invokeMock = vi.fn(async (cmd: string) => {
      if (cmd === 'open_embedded_browser') {
        return { cdpPort: 46123, cdpUrl: TEST_CDP_URL, url: TEST_PAGE_URL };
      }
      return undefined;
    });
    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
      event: { listen: vi.fn(async () => () => {}) },
    };

    const Harness: React.FC = () => {
      const containerRef = useRef<HTMLDivElement | null>(null);
      const [widthPct, setWidthPct] = useState(48);
      const [dragging, setDragging] = useState(false);
      return (
        <div ref={containerRef} style={{ width: 1200, height: 800, display: 'flex' }}>
          <SplitPaneResizer
            widthPct={widthPct}
            onChangeWidthPct={setWidthPct}
            onDragStateChange={setDragging}
            containerRef={containerRef}
          />
          <LiveBrowserPane
            conversationId="conv-task-w"
            initialState={{
              conversation_id: 'conv-task-w',
              active: true,
              url: TEST_PAGE_URL,
              title: 'Example Domain',
              viewport_width: 1280,
              viewport_height: 720,
              control_mode: 'user',
              status_text: 'You have control',
              updated_at: '2026-12-25T16:00:00Z',
            }}
            isDark
            onClose={vi.fn()}
            embeddedInSplit
            isResizing={dragging}
            rightPaneWidthPct={widthPct}
          />
        </div>
      );
    };

    render(<Harness />);
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith('open_embedded_browser', expect.any(Object));
    });

    invokeMock.mockClear();
    const resizer = screen.getByTestId('right-pane-resizer');
    fireEvent.pointerDown(resizer, { pointerId: 1, clientX: 600 });

    await waitFor(() => {
      expect(screen.getByTestId('live-browser-resizing-placeholder')).toBeInTheDocument();
      expect(invokeMock).toHaveBeenCalledWith('set_embedded_browser_visible', { visible: false });
    });

    invokeMock.mockClear();
    fireEvent.pointerUp(resizer, { pointerId: 1, clientX: 520 });

    await waitFor(() => {
      expect(screen.queryByTestId('live-browser-resizing-placeholder')).not.toBeInTheDocument();
      expect(invokeMock).toHaveBeenCalledWith(
        'set_embedded_browser_bounds',
        expect.objectContaining({ width: expect.any(Number), height: expect.any(Number) })
      );
      expect(invokeMock).toHaveBeenCalledWith('set_embedded_browser_visible', { visible: true });
    });
  });

  it('marks the Applied Memories popover with data-native-overlay="true"', async () => {
    render(
      <MessageBubble
        msg={{
          id: 'msg-w-1',
          role: 'assistant',
          content: 'Here is your personalized answer.',
          timestamp: '2026-12-25T16:00:00Z',
          appliedMemories: [
            {
              id: 'fact_1',
              kind: 'fact',
              statement: "User's name is Alex.",
              provenance: 'user_declared',
              confirmed_date: '2026-12-25',
            },
          ],
        }}
        idx={0}
        isDark
        isGenerating={false}
        isLastStreaming={false}
        agentMode={false}
        deepThink={false}
        pendingApproval={null}
        copiedMsgId={null}
        editingMsgId={null}
        editingMsgDraft=""
        onEditingDraftChange={vi.fn()}
        onStartEdit={vi.fn()}
        onCancelEdit={vi.fn()}
        onSubmitEdit={vi.fn()}
        onCopy={vi.fn()}
        onRegenerate={vi.fn()}
        onFeedback={vi.fn()}
        onApprovalDecision={vi.fn(async () => {})}
      />
    );

    const pill = screen.getByTestId('memories-applied-pill');
    fireEvent.click(pill);

    await waitFor(() => {
      const overlayEl = document.querySelector('[data-native-overlay="true"]');
      expect(overlayEl).not.toBeNull();
      expect(overlayEl?.textContent).toContain('Applied Memories (1)');
    });
  });

  it('never renders AuthLockScreen in Tauri desktop mode on repeated authenticated:false and triggers beforeunload browser cleanup', async () => {
    const invokeMock = vi.fn(async (cmd: string) => {
      if (cmd === 'get_desktop_bootstrap') {
        return {
          apiBaseUrl: TEST_API_BASE,
          ipcToken: 'test-token-123',
          ipcHeader: 'X-OpenSolen-IPC-Token',
        };
      }
      return undefined;
    });
    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
      event: { listen: vi.fn(async () => () => {}) },
    };

    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), { status: 200 })
    );
    vi.spyOn(opensolenApi, 'fetchAuthStatus').mockResolvedValue({
      auth_enabled: true,
      authenticated: false,
      localhost_bypass: false,
    });

    // Advance Date.now so the 30s desktop reconnect loop exits quickly in the test
    let fakeNow = 1_700_000_000_000;
    const realDateNow = Date.now;
    vi.spyOn(Date, 'now').mockImplementation(() => {
      fakeNow += 15_000;
      return fakeNow;
    });

    render(<App />);

    // Verify beforeunload calls close_embedded_browser in Tauri desktop mode
    window.dispatchEvent(new Event('beforeunload'));
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith('close_embedded_browser');
    });

    // After 30s of authenticated:false, Desktop MUST show Retry Connection card and NEVER AuthLockScreen
    await waitFor(() => {
      expect(screen.getByTestId('desktop-reconnect-failed-screen')).toBeInTheDocument();
      expect(screen.getByTestId('desktop-retry-connection-btn')).toBeInTheDocument();
    });
    expect(screen.queryByText(/Unlock OpenSolen/i)).not.toBeInTheDocument();
    expect(document.querySelector('input[type="password"]')).toBeNull();

    Date.now = realDateNow;
  });
});
