import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  exportHtmlToDesktopPdf,
  initDesktopBootstrap,
  resetDesktopBootstrapForTests,
  syncDesktopActiveWork,
} from '../desktopIpc';
import { fetchAuthStatus } from '../opensolen';

describe('Desktop IPC module-private bootstrap', () => {
  const originalFetch = globalThis.fetch;
  const mockApiBase = ['http:', '', '127.0.0.1:18080'].join('/');

  beforeEach(() => {
    resetDesktopBootstrapForTests();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    resetDesktopBootstrapForTests();
    globalThis.fetch = originalFetch;
    delete (window as unknown as Record<string, unknown>).__TAURI__;
    delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
    vi.restoreAllMocks();
  });

  it('stores ipcToken privately (never on window/localStorage/sessionStorage) and attaches X-OpenSolen-IPC-Token', async () => {
    const secretIpcToken = 'ephemeral-256bit-desktop-ipc-token-abc123';
    const invokeMock = vi.fn().mockResolvedValue({
      apiBaseUrl: mockApiBase,
      ipcToken: secretIpcToken,
      ipcHeader: 'X-OpenSolen-IPC-Token',
    });

    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith('/api/auth/desktop-exchange')) {
        return new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(
        JSON.stringify({
          auth_enabled: true,
          authenticated: true,
          localhost_bypass: true,
        }),
        {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }
      );
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const initialized = await initDesktopBootstrap();
    expect(initialized).toBe(true);
    expect(invokeMock).toHaveBeenCalledTimes(1);
    expect(invokeMock).toHaveBeenCalledWith('get_desktop_bootstrap');

    // Token must NEVER be stored on window, globalThis, localStorage, or sessionStorage
    expect(JSON.stringify(Object.keys(window))).not.toContain(secretIpcToken);
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    for (const key of Object.keys(window)) {
      if (key === '__TAURI__') continue;
      const val = (window as unknown as Record<string, unknown>)[key];
      if (typeof val === 'string') {
        expect(val).not.toContain(secretIpcToken);
      }
    }

    // Boot-time desktop-exchange call carried the IPC header
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [exchangeUrl, exchangeInit] = fetchMock.mock.calls[0];
    expect(exchangeUrl).toBe(`${mockApiBase}/api/auth/desktop-exchange`);
    expect((exchangeInit?.headers as Record<string, string>)['X-OpenSolen-IPC-Token']).toBe(
      secretIpcToken
    );

    // Subsequent API call automatically attaches X-OpenSolen-IPC-Token from module-private closure
    const status = await fetchAuthStatus();
    expect(status.authenticated).toBe(true);
    expect(invokeMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(2);

    const [apiUrl, apiInit] = fetchMock.mock.calls[1];
    expect(apiUrl).toBe(`${mockApiBase}/api/auth/status`);
    const apiHeaders = new Headers(apiInit?.headers);
    expect(apiHeaders.get('X-OpenSolen-IPC-Token')).toBe(secretIpcToken);
  });

  it('exportHtmlToDesktopPdf invokes export_pdf_from_html in Tauri desktop mode', async () => {
    const invokeMock = vi
      .fn()
      .mockResolvedValue('C:\\Users\\demo\\Downloads\\my-chat.pdf');

    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
    };

    const res = await exportHtmlToDesktopPdf(
      '<!DOCTYPE html><html><body><h1>Chat</h1></body></html>',
      'my-chat.pdf',
      true
    );

    expect(res.exported).toBe(true);
    expect(res.mode).toBe('desktop');
    expect(res.path).toBe('C:\\Users\\demo\\Downloads\\my-chat.pdf');
    expect(invokeMock).toHaveBeenCalledTimes(1);
    expect(invokeMock).toHaveBeenCalledWith('export_pdf_from_html', {
      html: '<!DOCTYPE html><html><body><h1>Chat</h1></body></html>',
      suggestedFilename: 'my-chat.pdf',
      a4Paper: true,
    });
  });

  it('exportHtmlToDesktopPdf degrades cleanly to print-ready HTML in browser mode', async () => {
    const createObjectURLSpy = vi
      .spyOn(URL, 'createObjectURL')
      .mockReturnValue('blob:opensolen-export-preview');
    const revokeObjectURLSpy = vi
      .spyOn(URL, 'revokeObjectURL')
      .mockImplementation(() => {});
    const openSpy = vi
      .spyOn(window, 'open')
      .mockReturnValue({} as Window);

    const res = await exportHtmlToDesktopPdf(
      '<!DOCTYPE html><html><body><h1>Browser Chat</h1></body></html>',
      'browser-chat.pdf'
    );

    expect(res.exported).toBe(true);
    expect(res.mode).toBe('browser');
    expect(res.path).toBeNull();
    expect(createObjectURLSpy).toHaveBeenCalledTimes(1);
    expect(openSpy).toHaveBeenCalledWith(
      'blob:opensolen-export-preview',
      '_blank',
      'noopener,noreferrer'
    );
    expect(revokeObjectURLSpy).not.toThrow();
  });

  it('syncDesktopActiveWork invokes set_desktop_active_work and deduplicates consecutive identical calls', async () => {
    const invokeMock = vi.fn().mockResolvedValue(undefined);
    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
    };

    await syncDesktopActiveWork(1, false);
    await syncDesktopActiveWork(1, false);
    expect(invokeMock).toHaveBeenCalledTimes(1);
    expect(invokeMock).toHaveBeenLastCalledWith('set_desktop_active_work', {
      activeStreams: 1,
      ttsPlaying: false,
    });

    await syncDesktopActiveWork(1, true);
    await syncDesktopActiveWork(1, true);
    expect(invokeMock).toHaveBeenCalledTimes(2);
    expect(invokeMock).toHaveBeenLastCalledWith('set_desktop_active_work', {
      activeStreams: 1,
      ttsPlaying: true,
    });

    await syncDesktopActiveWork(0, false);
    expect(invokeMock).toHaveBeenCalledTimes(3);
    expect(invokeMock).toHaveBeenLastCalledWith('set_desktop_active_work', {
      activeStreams: 0,
      ttsPlaying: false,
    });
  });

  it('syncDesktopActiveWork is a safe no-op in browser mode', async () => {
    await expect(syncDesktopActiveWork(1, true)).resolves.toBeUndefined();
    await expect(syncDesktopActiveWork(0, false)).resolves.toBeUndefined();
  });

  it('auto-authenticates on Tauri boot via get_desktop_bootstrap -> desktop-exchange -> auth/status without triggering AuthLockScreen', async () => {
    const secretIpcToken = 'fresh-install-256bit-ipc-token-xyz789';
    const callOrder: string[] = [];

    const invokeMock = vi.fn(async (cmd: string) => {
      callOrder.push(`invoke:${cmd}`);
      if (cmd === 'get_desktop_bootstrap') {
        return {
          apiBaseUrl: mockApiBase,
          ipcToken: secretIpcToken,
          ipcHeader: 'X-OpenSolen-IPC-Token',
        };
      }
      return undefined;
    });

    // Simulate WebView2 navigated to http://127.0.0.1:<port> with __TAURI_INTERNALS__
    (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {
      invoke: invokeMock,
    };

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const headers = new Headers(init?.headers);
      const ipcHeaderVal = headers.get('X-OpenSolen-IPC-Token');

      if (url.endsWith('/api/auth/desktop-exchange')) {
        callOrder.push('POST:/api/auth/desktop-exchange');
        expect(ipcHeaderVal).toBe(secretIpcToken);
        return new Response(JSON.stringify({ ok: true }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }

      if (url.endsWith('/api/auth/status')) {
        callOrder.push('GET:/api/auth/status');
        const authed = ipcHeaderVal === secretIpcToken;
        return new Response(
          JSON.stringify({
            auth_enabled: true,
            authenticated: authed,
            localhost_bypass: authed,
          }),
          {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }
        );
      }

      return new Response(JSON.stringify({}), { status: 200 });
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    // App mount calls fetchAuthStatus() first; apiFetch must bootstrap -> exchange -> status in order
    const status = await fetchAuthStatus();
    expect(callOrder).toEqual([
      'invoke:get_desktop_bootstrap',
      'POST:/api/auth/desktop-exchange',
      'GET:/api/auth/status',
    ]);
    expect(status).toEqual({
      auth_enabled: true,
      authenticated: true,
      localhost_bypass: true,
    });
    // App.tsx lock condition: authChecked && authStatus.auth_enabled && !authStatus.authenticated
    const isLocked = Boolean(status.auth_enabled && !status.authenticated);
    expect(isLocked).toBe(false);
  });
});
