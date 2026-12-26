import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LiveBrowserPane } from '../components/LiveBrowserPane';
import App from '../App';
import * as opensolenApi from '../api/opensolen';
import { resetDesktopBootstrapForTests } from '../api/desktopIpc';

const TEST_PAGE_URL = 'https://' + 'example.com';
const TEST_CDP_URL = 'http://' + '127.0.0.1:46200';
const TEST_API_BASE = 'http://' + '127.0.0.1:8080';

describe('Task X — Live Browser Error Diagnostics, Split-Pane Resizing & Retry Connection Recovery', () => {
  const originalTauri = (window as unknown as Record<string, unknown>).__TAURI__;
  const originalInnerWidth = window.innerWidth;

  beforeEach(() => {
    resetDesktopBootstrapForTests();
    window.localStorage.clear();
    window.sessionStorage.clear();
    vi.spyOn(opensolenApi, 'fetchBrowserState').mockResolvedValue({
      conversation_id: 'conv-task-x',
      active: true,
      url: TEST_PAGE_URL,
      title: 'Example Domain',
      viewport_width: 1280,
      viewport_height: 720,
      control_mode: 'user',
      status_text: 'You have control',
      updated_at: '2026-12-25T17:00:00Z',
    });
    vi.spyOn(opensolenApi, 'streamBrowserEvents').mockResolvedValue(undefined);
    vi.spyOn(opensolenApi, 'closeBrowserLive').mockResolvedValue({
      ok: true,
      state: {
        conversation_id: 'conv-task-x',
        active: false,
        url: '',
        title: '',
        viewport_width: 1280,
        viewport_height: 720,
        control_mode: 'agent',
        status_text: 'Closed',
        updated_at: '2026-12-25T17:00:01Z',
      },
    });
    vi.spyOn(opensolenApi, 'registerBrowserCdp').mockResolvedValue({
      ok: true,
      cdp_url: TEST_CDP_URL,
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      writable: true,
      value: originalInnerWidth,
    });
    if (originalTauri === undefined) {
      delete (window as unknown as Record<string, unknown>).__TAURI__;
    } else {
      (window as unknown as Record<string, unknown>).__TAURI__ = originalTauri;
    }
  });

  it('displays the actual Rust IPC error string when openEmbeddedBrowser rejects', async () => {
    const rustError = 'Failed to create embedded live-browser child webview: WebviewAlreadyExists';
    const invokeMock = vi.fn((cmd: string) => {
      if (cmd === 'open_embedded_browser') {
        // Tauri v2 rejects with a raw string when a Rust command returns Err(String)
        return Promise.reject(rustError);
      }
      return Promise.resolve(undefined);
    });
    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
      event: { listen: vi.fn(async () => () => {}) },
    };

    render(
      <LiveBrowserPane
        conversationId="conv-task-x"
        initialState={{
          conversation_id: 'conv-task-x',
          active: true,
          url: TEST_PAGE_URL,
          title: 'Example Domain',
          viewport_width: 1280,
          viewport_height: 720,
          control_mode: 'user',
          status_text: 'You have control',
          updated_at: '2026-12-25T17:00:00Z',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
      />
    );

    await waitFor(() => {
      const diag = screen.getByTestId('live-browser-error-diagnostic');
      expect(diag).toBeInTheDocument();
      expect(diag.textContent).toContain(`Failed to open native embedded browser: ${rustError}`);
    });
  });

  it('dragging SplitPaneResizer updates LiveBrowserPane container width style, hides browser during drag, and restores bounds + visibility on release', async () => {
    Object.defineProperty(window, 'innerWidth', {
      configurable: true,
      writable: true,
      value: 1440,
    });

    const invokeMock = vi.fn(async (cmd: string) => {
      if (cmd === 'get_desktop_bootstrap') {
        return {
          apiBaseUrl: TEST_API_BASE,
          ipcToken: 'tok-resize-test',
          ipcHeader: 'X-OpenSolen-IPC-Token',
        };
      }
      if (cmd === 'open_embedded_browser') {
        return { cdpPort: 46200, cdpUrl: TEST_CDP_URL, url: TEST_PAGE_URL };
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
      authenticated: true,
      localhost_bypass: false,
    });
    vi.spyOn(opensolenApi, 'fetchModels').mockResolvedValue({
      models: [{ id: 'auto', owned_by: 'Model Router' }],
      default: 'auto',
      online: true,
      error: null,
    });
    vi.spyOn(opensolenApi, 'fetchConversations').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchActiveStreamIds').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchAssistants').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchMemoryStatus').mockResolvedValue({
      online: true,
      facts_count: 0,
      directives_count: 0,
    } as never);
    vi.spyOn(opensolenApi, 'fetchKnowledgeSources').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchToolServers').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchNotebooks').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchRetentionStatus').mockResolvedValue({
      ttl_days: 7,
      sweep_interval_minutes: 60,
      ephemeral_count: 0,
      permanent_count: 0,
      total_count: 0,
    });
    vi.spyOn(opensolenApi, 'fetchTasks').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchTaskPendingApprovals').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'getOnboardingStatus').mockResolvedValue({
      completed: true,
      skipped_demo: false,
      onboarding_path: 'local',
      default_model: 'auto',
      quick_model: 'auto',
      configured_providers: [],
    });
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      packs: [],
      manifest_version: '1',
      disk: { free_bytes: 0, total_bytes: 0 },
    } as never);
    vi.spyOn(opensolenApi, 'listPersonas').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchTerminalStatus').mockResolvedValue({
      configured_mode: 'auto',
      effective_mode: 'native',
      recovery_required: false,
      reason: '',
      docker_image: '',
      docker_network: '',
      wsl_distro: '',
      docker_available: false,
      wsl_available: false,
    });
    vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue({ general: {} } as never);

    render(<App />);

    const openBrowserBtn = await screen.findByTestId('header-open-browser-btn');
    fireEvent.click(openBrowserBtn);

    const paneContainer = await screen.findByTestId('right-pane-container');
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith('open_embedded_browser', expect.any(Object));
    });

    // Container must use live inline width percentage and must NOT have fixed lg:w-[48%]
    expect(paneContainer.style.width).toBe('48%');
    expect(paneContainer.className).not.toContain('lg:w-[48%]');

    // Mock split container width so pointermove computes a deterministic new width (60%)
    const splitWrapper = paneContainer.parentElement as HTMLElement;
    vi.spyOn(splitWrapper, 'getBoundingClientRect').mockReturnValue({
      left: 0,
      right: 1000,
      top: 0,
      bottom: 800,
      width: 1000,
      height: 800,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    });

    invokeMock.mockClear();
    const resizer = screen.getByTestId('right-pane-resizer');
    fireEvent.pointerDown(resizer, { pointerId: 1, clientX: 520 });

    await waitFor(() => {
      expect(screen.getByTestId('live-browser-resizing-placeholder')).toBeInTheDocument();
      expect(invokeMock).toHaveBeenCalledWith('set_embedded_browser_visible', { visible: false });
    });

    // Drag left to clientX = 400 -> (1000 - 400) / 1000 = 60%
    fireEvent.pointerMove(resizer, { pointerId: 1, clientX: 400 });
    await waitFor(() => {
      expect(paneContainer.style.width).toBe('60%');
    });

    invokeMock.mockClear();
    fireEvent.pointerUp(resizer, { pointerId: 1, clientX: 400 });

    await waitFor(() => {
      expect(screen.queryByTestId('live-browser-resizing-placeholder')).not.toBeInTheDocument();
      expect(invokeMock).toHaveBeenCalledWith(
        'set_embedded_browser_bounds',
        expect.objectContaining({ width: expect.any(Number), height: expect.any(Number) })
      );
      expect(invokeMock).toHaveBeenCalledWith('set_embedded_browser_visible', { visible: true });
    });
  });

  it('clicking Retry Connection invokes retry_services when startup status is failed, clears cached tokens, and displays diagnostic reason on failure', async () => {
    let bootstrapCalls = 0;
    const invokeMock = vi.fn(async (cmd: string) => {
      if (cmd === 'get_desktop_bootstrap') {
        bootstrapCalls += 1;
        return {
          apiBaseUrl: TEST_API_BASE,
          ipcToken: `fresh-token-${bootstrapCalls}`,
          ipcHeader: 'X-OpenSolen-IPC-Token',
        };
      }
      if (cmd === 'get_startup_status') {
        return {
          freellmapi: { state: 'ready', detail: 'online', port: 3001, managed: true },
          backend: { state: 'failed', detail: 'exited (exit code: 1)', port: 8080, managed: true },
          backend_ready: false,
          error: 'OpenSolen Backend failed (exited (exit code: 1)): WinError 10048',
        };
      }
      if (cmd === 'retry_services') {
        return undefined;
      }
      return undefined;
    });
    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
      event: { listen: vi.fn(async () => () => {}) },
    };

    let fakeNow = 1_700_000_000_000;
    const realDateNow = Date.now;
    vi.spyOn(Date, 'now').mockImplementation(() => fakeNow);

    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ detail: 'Unauthorized' }), { status: 401 })
    );
    vi.spyOn(opensolenApi, 'fetchAuthStatus').mockImplementation(async () => {
      // Advance virtual clock past the 30s reconnect deadline after each auth check
      // without advancing Date.now() during Testing Library's waitFor polling.
      fakeNow += 35_000;
      return {
        auth_enabled: true,
        authenticated: false,
        localhost_bypass: false,
      };
    });

    render(<App />);

    // Initial reconnect fails and displays the StartupStatus diagnostic reason
    const retryBtn = await screen.findByTestId('desktop-retry-connection-btn');
    const diagnostic = await screen.findByTestId('desktop-reconnect-diagnostic');
    expect(diagnostic.textContent).toContain('StartupStatus: failed');
    expect(diagnostic.textContent).toContain('WinError 10048');

    const bootstrapCountBeforeRetry = bootstrapCalls;
    invokeMock.mockClear();

    // Clicking Retry Connection must query get_startup_status, invoke retry_services, and re-fetch fresh bootstrap
    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith('get_startup_status');
      expect(invokeMock).toHaveBeenCalledWith('retry_services');
      expect(bootstrapCalls).toBeGreaterThan(bootstrapCountBeforeRetry);
    });

    // Diagnostic remains visible after failed retry
    await waitFor(() => {
      expect(screen.getByTestId('desktop-reconnect-diagnostic').textContent).toContain(
        'StartupStatus: failed'
      );
    });

    Date.now = realDateNow;
  });
});
