import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { copyTextToClipboard } from '../clipboard';
import { MarkdownMessage } from '../../components/MarkdownMessage';
import { MessageBubble } from '../../components/MessageBubble';
import { DashboardView } from '../../components/DashboardView';
import { UIMessage } from '../../types/chat';

describe('copyTextToClipboard & Pre-v1.6 Polish', () => {
  const origClipboard = navigator.clipboard;
  const origExecCommand = document.execCommand;
  const origIsSecureContext = window.isSecureContext;
  const origFetch = globalThis.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    Object.defineProperty(navigator, 'clipboard', {
      value: origClipboard,
      configurable: true,
    });
    Object.defineProperty(window, 'isSecureContext', {
      value: origIsSecureContext,
      configurable: true,
    });
    document.execCommand = origExecCommand;
    globalThis.fetch = origFetch;
  });

  it('uses navigator.clipboard.writeText when in a secure context', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(window, 'isSecureContext', {
      value: true,
      configurable: true,
    });
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });

    const ok = await copyTextToClipboard('hello secure world');
    expect(ok).toBe(true);
    expect(writeText).toHaveBeenCalledWith('hello secure world');
  });

  it('falls back to document.execCommand("copy") on non-secure HTTP LAN contexts', async () => {
    Object.defineProperty(window, 'isSecureContext', {
      value: false,
      configurable: true,
    });
    Object.defineProperty(navigator, 'clipboard', {
      value: undefined,
      configurable: true,
    });
    const execCommand = vi.fn().mockReturnValue(true);
    document.execCommand = execCommand;

    const ok = await copyTextToClipboard('http lan copy');
    expect(ok).toBe(true);
    expect(execCommand).toHaveBeenCalledWith('copy');
  });

  it('returns false without throwing when both clipboard paths fail', async () => {
    Object.defineProperty(window, 'isSecureContext', {
      value: true,
      configurable: true,
    });
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: vi.fn().mockRejectedValue(new Error('denied')) },
      configurable: true,
    });
    document.execCommand = vi.fn().mockReturnValue(false);

    const ok = await copyTextToClipboard('cannot copy');
    expect(ok).toBe(false);
  });

  it('does not display "Copied" on CodeBlock when copy fails', async () => {
    Object.defineProperty(window, 'isSecureContext', {
      value: false,
      configurable: true,
    });
    Object.defineProperty(navigator, 'clipboard', {
      value: undefined,
      configurable: true,
    });
    document.execCommand = vi.fn().mockReturnValue(false);

    render(<MarkdownMessage content={'```ts\nconst x = 1;\n```'} isDark />);
    fireEvent.click(screen.getByRole('button', { name: /copy/i }));

    await waitFor(() => {
      expect(screen.getByText('Copy failed')).toBeInTheDocument();
    });
    expect(screen.queryByText('Copied')).not.toBeInTheDocument();
  });

  it('renders tool-captured images inline on assistant messages with lightbox support', () => {
    const assistantMsg: UIMessage = {
      id: 'db-99',
      dbId: 99,
      role: 'assistant',
      content: 'Here is the Playwright screenshot.',
      images: [
        {
          file_id: 'img-shot-1',
          filename: 'playwright_browser_take_screenshot-1.png',
          mime_type: 'image/png',
          size: 1234,
          url: '/api/files/img-shot-1/content',
        },
      ],
      timestamp: '11:00 AM',
    };

    render(
      <MessageBubble
        msg={assistantMsg}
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
        onApprovalDecision={vi.fn().mockResolvedValue(undefined)}
      />
    );

    const thumbImg = screen.getByAltText('playwright_browser_take_screenshot-1.png');
    expect(thumbImg).toBeInTheDocument();
    expect(thumbImg).toHaveAttribute('src', '/api/files/img-shot-1/content');

    // Clicking opens full lightbox dialog
    fireEvent.click(thumbImg.closest('button')!);
    expect(
      screen.getByRole('dialog', {
        name: 'playwright_browser_take_screenshot-1.png',
      })
    ).toBeInTheDocument();
  });

  it('does not render a duplicate mobile menu button inside DashboardView when ChatHeader owns it', async () => {
    globalThis.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        counts: {
          conversations: 0,
          notebooks: 0,
          memory_notes: 0,
          vault_files: 0,
          active_tasks: 0,
          pending_approvals: 0,
        },
        health: {
          backend: 'ok',
          version: '1.6.0',
          router: 'online',
          mcp_servers: { enabled: 0, connected: 0, total: 0 },
        },
        recent_notebooks: [],
        recent_conversations: [],
        recent_tasks: [],
      }),
    }) as unknown as typeof fetch;

    render(
      <DashboardView
        isDark
        onOpenLogoModal={vi.fn()}
        onStartAgentMode={vi.fn()}
        onStartDeepResearch={vi.fn()}
        onCreateNotebook={vi.fn()}
        onOpenCommandPalette={vi.fn()}
        onOpenMemoryDrawer={vi.fn()}
        onOpenKnowledgeDrawer={vi.fn()}
        onOpenConnectorsDrawer={vi.fn()}
        onOpenTasksDrawer={vi.fn()}
        onSelectNotebook={vi.fn()}
        onSelectConversation={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByText(/Router: Online/i)).toBeInTheDocument();
    });

    expect(
      screen.queryByRole('button', { name: /open navigation menu/i })
    ).not.toBeInTheDocument();
  });
});
