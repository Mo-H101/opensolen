import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { LiveBrowserPane } from '../components/LiveBrowserPane';
import { SourceCitationsPills } from '../components/SourceCitationsPills';
import type { BrowserLiveState, WebSourceCitation } from '../api/opensolen';

const mockFetchBrowserState = vi.fn();
const mockSetBrowserControl = vi.fn();
const mockSendBrowserInput = vi.fn();
const mockCloseBrowserLive = vi.fn();
const mockStreamBrowserEvents = vi.fn();

vi.mock('../api/opensolen', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/opensolen')>();
  return {
    ...actual,
    fetchBrowserState: (...args: unknown[]) => mockFetchBrowserState(...args),
    setBrowserControl: (...args: unknown[]) => mockSetBrowserControl(...args),
    sendBrowserInput: (...args: unknown[]) => mockSendBrowserInput(...args),
    closeBrowserLive: (...args: unknown[]) => mockCloseBrowserLive(...args),
    streamBrowserEvents: (...args: unknown[]) => mockStreamBrowserEvents(...args),
  };
});

const SAMPLE_PNG_B64 =
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=';

const INITIAL_AGENT_STATE: BrowserLiveState = {
  conversation_id: 'conv-browser-1',
  active: true,
  url: 'https://example.org/login',
  title: 'Example Login',
  viewport_width: 1280,
  viewport_height: 720,
  control_mode: 'agent',
  last_frame_b64: SAMPLE_PNG_B64,
  last_frame_mime: 'image/png',
  status_text: 'Agent browsing…',
  updated_at: '2026-12-25T10:00:00Z',
};

const SAMPLE_SOURCES: WebSourceCitation[] = [
  {
    index: 1,
    title: 'Playwright Documentation',
    url: 'https://playwright.dev/docs/intro',
    domain: 'playwright.dev',
    snippet: 'Playwright enables reliable end-to-end testing.',
  },
];

describe('Task P — LiveBrowserPane & Optional In-App Source Viewer', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockFetchBrowserState.mockResolvedValue(INITIAL_AGENT_STATE);
    mockStreamBrowserEvents.mockImplementation(() => new Promise(() => {}));
    mockCloseBrowserLive.mockResolvedValue({ ok: true, state: { ...INITIAL_AGENT_STATE, active: false } });
    mockSendBrowserInput.mockResolvedValue({
      ok: true,
      state: { ...INITIAL_AGENT_STATE, control_mode: 'user', status_text: 'You have control' },
    });
  });

  it('renders live frame, toggles Take over control -> Hand back control, and gates input controls to user mode', async () => {
    mockSetBrowserControl
      .mockResolvedValueOnce({
        ok: true,
        state: { ...INITIAL_AGENT_STATE, control_mode: 'user', status_text: 'You have control' },
      })
      .mockResolvedValueOnce({
        ok: true,
        state: { ...INITIAL_AGENT_STATE, control_mode: 'agent', status_text: 'Agent browsing…' },
      });

    const onClose = vi.fn();
    render(
      <LiveBrowserPane
        conversationId="conv-browser-1"
        initialState={INITIAL_AGENT_STATE}
        isDark={true}
        onClose={onClose}
        embeddedInSplit
      />
    );

    // 1. Renders live frame with data URI and starts in agent control mode
    const frameImg = screen.getByTestId('browser-live-frame') as HTMLImageElement;
    expect(frameImg.src).toContain(`data:image/png;base64,${SAMPLE_PNG_B64}`);
    expect(screen.getByTestId('browser-status-badge').textContent).toContain('Agent browsing');
    expect(screen.getByTestId('browser-readonly-hint')).toBeTruthy();
    expect(screen.queryByTestId('browser-quick-input-bar')).toBeNull();

    // Clicking viewport in agent mode must NOT forward click input
    fireEvent.click(screen.getByTestId('browser-viewport'));
    expect(mockSendBrowserInput).not.toHaveBeenCalled();

    // 2. Click "Take over control" -> switches to "Hand back control" and enables interactive input
    const toggleBtn = screen.getByTestId('browser-control-toggle');
    expect(toggleBtn.textContent).toContain('Take over control');
    fireEvent.click(toggleBtn);

    await waitFor(() => {
      expect(mockSetBrowserControl).toHaveBeenCalledWith('conv-browser-1', 'user');
      expect(screen.getByTestId('browser-control-toggle').textContent).toContain('Hand back control');
    });
    expect(screen.getByTestId('browser-status-badge').textContent).toContain('You have control');
    expect(screen.getByTestId('browser-quick-input-bar')).toBeTruthy();

    // Quick input sends typed text via sendBrowserInput
    const quickInput = screen.getByTestId('browser-quick-text-input');
    fireEvent.change(quickInput, { target: { value: 'hello world' } });
    fireEvent.submit(screen.getByTestId('browser-quick-input-bar'));

    await waitFor(() => {
      expect(mockSendBrowserInput).toHaveBeenCalledWith(
        expect.objectContaining({
          conversation_id: 'conv-browser-1',
          action: 'type',
          text: 'hello world',
          submit: true,
        })
      );
    });

    // 3. Click "Hand back control" -> switches back to agent mode and hides Quick Input Bar
    fireEvent.click(screen.getByTestId('browser-control-toggle'));
    await waitFor(() => {
      expect(mockSetBrowserControl).toHaveBeenCalledWith('conv-browser-1', 'agent');
      expect(screen.getByTestId('browser-control-toggle').textContent).toContain('Take over control');
    });
    expect(screen.queryByTestId('browser-quick-input-bar')).toBeNull();
  });

  it('closes cleanly and aborts stream when switching conversations', () => {
    const onClose = vi.fn();
    let activeSignal: AbortSignal | undefined;
    mockStreamBrowserEvents.mockImplementation(
      (_convId: string, _handlers: unknown, signal?: AbortSignal) => {
        activeSignal = signal;
        return new Promise(() => {});
      }
    );

    const { rerender, unmount } = render(
      <LiveBrowserPane
        conversationId="conv-A"
        initialState={{ ...INITIAL_AGENT_STATE, conversation_id: 'conv-A' }}
        isDark={true}
        onClose={onClose}
      />
    );

    const firstSignal = activeSignal;
    expect(firstSignal?.aborted).toBe(false);

    // Switching conversation aborts prior SSE subscription
    rerender(
      <LiveBrowserPane
        conversationId="conv-B"
        initialState={{ ...INITIAL_AGENT_STATE, conversation_id: 'conv-B' }}
        isDark={true}
        onClose={onClose}
      />
    );
    expect(firstSignal?.aborted).toBe(true);

    // Close button invokes onClose
    fireEvent.click(screen.getByTestId('live-browser-close-btn'));
    expect(onClose).toHaveBeenCalledTimes(1);
    unmount();
  });

  it('exposes optional "Open in side browser" action on SourceCitationsPills without breaking external link clicks', () => {
    const onOpenInSideBrowser = vi.fn();
    render(
      <SourceCitationsPills
        webSources={SAMPLE_SOURCES}
        isDark={true}
        onOpenInSideBrowser={onOpenInSideBrowser}
      />
    );

    // Expand web sources pill
    fireEvent.click(screen.getByTestId('web-sources-pill-toggle'));

    // Primary external link remains intact
    const link = screen.getByRole('link', { name: /Playwright Documentation/i }) as HTMLAnchorElement;
    expect(link.href).toBe('https://playwright.dev/docs/intro');
    expect(link.target).toBe('_blank');

    // Secondary "Open in side browser" button invokes callback with URL & title
    const sideBtn = screen.getByRole('button', { name: 'Open in side browser' });
    fireEvent.click(sideBtn);
    expect(onOpenInSideBrowser).toHaveBeenCalledWith(
      'https://playwright.dev/docs/intro',
      'Playwright Documentation'
    );
  });
});
