import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LiveBrowserPane } from '../components/LiveBrowserPane';
import { ArtifactPreviewPane } from '../components/ArtifactPreviewPane';
import * as opensolenApi from '../api/opensolen';

const TEST_PAGE_URL = 'https://' + 'example.com';
const TEST_CDP_URL = 'http://' + '127.0.0.1:45123';

describe('Task S — Embedded WebView2 LiveBrowserPane & WebView2 Pinch-to-Zoom', () => {
  const originalTauri = (window as unknown as Record<string, unknown>).__TAURI__;
  const originalResizeObserver = globalThis.ResizeObserver;

  beforeEach(() => {
    vi.spyOn(opensolenApi, 'fetchBrowserState').mockResolvedValue({
      conversation_id: 'conv-task-s',
      active: true,
      url: TEST_PAGE_URL,
      title: 'Example Domain',
      viewport_width: 1280,
      viewport_height: 720,
      control_mode: 'user',
      status_text: 'You have control',
      updated_at: '2026-12-25T12:00:00Z',
    });
    vi.spyOn(opensolenApi, 'streamBrowserEvents').mockResolvedValue(undefined);
    vi.spyOn(opensolenApi, 'closeBrowserLive').mockResolvedValue({
      ok: true,
      state: {
        conversation_id: 'conv-task-s',
        active: false,
        url: '',
        title: '',
        viewport_width: 1280,
        viewport_height: 720,
        control_mode: 'agent',
        status_text: 'Closed',
        updated_at: '2026-12-25T12:00:01Z',
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    if (originalTauri === undefined) {
      delete (window as unknown as Record<string, unknown>).__TAURI__;
    } else {
      (window as unknown as Record<string, unknown>).__TAURI__ = originalTauri;
    }
    globalThis.ResizeObserver = originalResizeObserver;
  });

  it('mounts native viewport host, registers CDP URL, syncs bounds, and hides on overlay in Tauri desktop mode', async () => {
    const invokeMock = vi.fn(async (cmd: string) => {
      if (cmd === 'open_embedded_browser') {
        return {
          cdpPort: 45123,
          cdpUrl: TEST_CDP_URL,
          url: TEST_PAGE_URL,
        };
      }
      return undefined;
    });
    const listenMock = vi.fn(async () => () => {});
    (window as unknown as Record<string, unknown>).__TAURI__ = {
      core: { invoke: invokeMock },
      event: { listen: listenMock },
    };

    let roCallback: ResizeObserverCallback | null = null;
    class MockResizeObserver {
      constructor(cb: ResizeObserverCallback) {
        roCallback = cb;
      }
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    globalThis.ResizeObserver = MockResizeObserver as unknown as typeof ResizeObserver;

    const registerCdpSpy = vi
      .spyOn(opensolenApi, 'registerBrowserCdp')
      .mockResolvedValue({ ok: true, cdp_url: TEST_CDP_URL });

    const { rerender } = render(
      <LiveBrowserPane
        conversationId="conv-task-s"
        initialState={{
          conversation_id: 'conv-task-s',
          active: true,
          url: TEST_PAGE_URL,
          title: 'Example Domain',
          viewport_width: 1280,
          viewport_height: 720,
          control_mode: 'user',
          status_text: 'You have control',
          updated_at: '2026-12-25T12:00:00Z',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
        overlayObscured={false}
      />
    );

    expect(screen.getByTestId('native-browser-viewport-host')).toBeInTheDocument();
    // Quick input bar is removed in native embedded browser mode
    expect(screen.queryByTestId('browser-quick-input-bar')).not.toBeInTheDocument();

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith(
        'open_embedded_browser',
        expect.objectContaining({ url: TEST_PAGE_URL })
      );
    });

    await waitFor(() => {
      expect(registerCdpSpy).toHaveBeenCalledWith(TEST_CDP_URL);
    });

    // Trigger ResizeObserver -> syncs native child webview bounds
    (roCallback as ResizeObserverCallback | null)?.([], {} as ResizeObserver);
    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith(
        'set_embedded_browser_bounds',
        expect.objectContaining({ width: expect.any(Number), height: expect.any(Number) })
      );
    });

    // Opening a modal/overlay hides the native child webview
    rerender(
      <LiveBrowserPane
        conversationId="conv-task-s"
        initialState={{
          conversation_id: 'conv-task-s',
          active: true,
          url: TEST_PAGE_URL,
          title: 'Example Domain',
          viewport_width: 1280,
          viewport_height: 720,
          control_mode: 'user',
          status_text: 'You have control',
          updated_at: '2026-12-25T12:00:00Z',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
        overlayObscured={true}
      />
    );

    await waitFor(() => {
      expect(invokeMock).toHaveBeenCalledWith('set_embedded_browser_visible', {
        visible: false,
      });
    });
  });

  it('keeps screenshot fallback and Quick Input Bar in non-Tauri remote web mode', () => {
    delete (window as unknown as Record<string, unknown>).__TAURI__;
    render(
      <LiveBrowserPane
        conversationId="conv-task-s"
        initialState={{
          conversation_id: 'conv-task-s',
          active: true,
          url: TEST_PAGE_URL,
          title: 'Example Domain',
          viewport_width: 1280,
          viewport_height: 720,
          control_mode: 'user',
          last_frame_b64: 'iVBORw0KGgo=',
          last_frame_mime: 'image/png',
          status_text: 'You have control',
          updated_at: '2026-12-25T12:00:00Z',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
      />
    );

    expect(screen.queryByTestId('native-browser-viewport-host')).not.toBeInTheDocument();
    expect(screen.getByTestId('browser-live-frame')).toBeInTheDocument();
    expect(screen.getByTestId('browser-quick-input-bar')).toBeInTheDocument();
  });

  it('handles window-capture ctrlKey wheel pinch with delta clamping and 2-pointer touch pinch in ArtifactPreviewPane', async () => {
    render(
      <ArtifactPreviewPane
        artifact={{
          language: 'svg',
          title: 'Architecture Diagram',
          code: '<svg viewBox="0 0 200 100"><rect width="200" height="100" /></svg>',
        }}
        isDark
        onClose={vi.fn()}
        embeddedInSplit
      />
    );

    const viewport = screen.getByTestId('artifact-diagram-viewport');
    vi.spyOn(viewport, 'getBoundingClientRect').mockReturnValue({
      left: 100,
      top: 100,
      right: 500,
      bottom: 500,
      width: 400,
      height: 400,
      x: 100,
      y: 100,
      toJSON: () => ({}),
    });

    const zoomBadge = screen.getByTestId('artifact-zoom-level');
    expect(zoomBadge.textContent).toBe('100%');

    // Huge raw deltaY (-240) should be clamped to -12 (smooth ~120%, not jumping straight to 400%)
    const wheelEvt = new WheelEvent('wheel', {
      deltaY: -240,
      ctrlKey: true,
      clientX: 250,
      clientY: 250,
      bubbles: true,
      cancelable: true,
    });
    window.dispatchEvent(wheelEvt);
    expect(wheelEvt.defaultPrevented).toBe(true);

    await waitFor(() => {
      const pct = Number((zoomBadge.textContent || '').replace('%', ''));
      expect(pct).toBeGreaterThan(105);
      expect(pct).toBeLessThan(135);
    });

    const afterWheelPct = Number((zoomBadge.textContent || '').replace('%', ''));

    // Two-finger PointerEvent pinch-out (distance doubles from 100px -> 200px)
    const makePointer = (type: string, pointerId: number, clientX: number, clientY: number) => {
      const evt = new Event(type, { bubbles: true, cancelable: true }) as PointerEvent;
      Object.defineProperties(evt, {
        pointerId: { value: pointerId },
        pointerType: { value: 'touch' },
        clientX: { value: clientX },
        clientY: { value: clientY },
      });
      return evt;
    };

    fireEvent(viewport, makePointer('pointerdown', 1, 200, 250));
    fireEvent(viewport, makePointer('pointerdown', 2, 300, 250));
    fireEvent(viewport, makePointer('pointermove', 2, 400, 250));
    fireEvent(viewport, makePointer('pointerup', 1, 200, 250));
    fireEvent(viewport, makePointer('pointerup', 2, 400, 250));

    await waitFor(() => {
      const pct = Number((zoomBadge.textContent || '').replace('%', ''));
      expect(pct).toBeGreaterThan(afterWheelPct);
      expect(pct).toBeLessThanOrEqual(400);
    });
  });
});
