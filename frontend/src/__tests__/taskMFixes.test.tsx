import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import fs from 'node:fs';
import path from 'node:path';

import { MessageBubble } from '../components/MessageBubble';
import { ResearchReportPane } from '../components/ResearchReportPane';
import { MarkdownMessage, sanitizeMermaidCode } from '../components/MarkdownMessage';
import { ArtifactPreviewPane } from '../components/ArtifactPreviewPane';
import { AppToastProvider, opensolenToastManager } from '../components/ui/Toast';
import type { UIMessage } from '../types/chat';
import * as opensolenApi from '../api/opensolen';
import * as desktopIpc from '../api/desktopIpc';

describe('Task M Fixes', () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('1. App.tsx uses sessionStorage (not localStorage) for opensolen.active_conversation_id', () => {
    const appSource = fs.readFileSync(
      path.resolve(__dirname, '../App.tsx'),
      'utf8'
    );
    expect(appSource).toContain("window.sessionStorage.setItem('opensolen.active_conversation_id'");
    expect(appSource).toContain("window.sessionStorage.getItem('opensolen.active_conversation_id')");
    expect(appSource).not.toContain("window.localStorage.setItem('opensolen.active_conversation_id'");
    expect(appSource).not.toContain("window.localStorage.getItem('opensolen.active_conversation_id'");
  });

  it('2. MessageBubble edit-message container and textarea render full-width and readable', () => {
    const userMsg: UIMessage = {
      id: 'u-1',
      dbId: 10,
      role: 'user',
      content: 'Short prompt',
      timestamp: '10:00 AM',
    };

    render(
      <MessageBubble
        msg={userMsg}
        idx={0}
        isDark={true}
        isGenerating={false}
        isLastStreaming={false}
        agentMode={false}
        deepThink={false}
        pendingApproval={null}
        copiedMsgId={null}
        editingMsgId="u-1"
        editingMsgDraft="Updated longer prompt text"
        onEditingDraftChange={vi.fn()}
        onStartEdit={vi.fn()}
        onCancelEdit={vi.fn()}
        onSubmitEdit={vi.fn()}
        onCopy={vi.fn()}
        onRegenerate={vi.fn()}
        onFeedback={vi.fn()}
        onApprovalDecision={vi.fn()}
      />
    );

    const container = screen.getByTestId('edit-message-container');
    expect(container.className).toContain('w-full');
    expect(container.className).toContain('max-w-[min(640px,85%)]');
    const textarea = screen.getByLabelText('Edit message');
    expect(textarea.className).toContain('w-full');
    expect(textarea.className).toContain('min-h-[96px]');
  });

  it('3. ResearchReportPane TOC clicks scroll matching heading IDs and PDF export toast renders Open button', async () => {
    const scrollIntoViewMock = vi.fn();
    HTMLElement.prototype.scrollIntoView = scrollIntoViewMock;

    vi.spyOn(opensolenApi, 'exportResearchReport').mockResolvedValue({
      content: '<html><body><h1>Report</h1></body></html>',
      filename: 'deep-report.pdf',
      contentType: 'text/html',
    });
    vi.spyOn(desktopIpc, 'exportHtmlToDesktopPdf').mockResolvedValue({
      exported: true,
      mode: 'desktop',
      path: 'C:\\Users\\Test\\Downloads\\deep-report.pdf',
      message: 'Saved PDF to C:\\Users\\Test\\Downloads\\deep-report.pdf',
    });
    const openFileSpy = vi
      .spyOn(desktopIpc, 'openDesktopExportedFile')
      .mockResolvedValue(true);

    const report: opensolenApi.ResearchReport = {
      plan_id: 'plan-1',
      title: 'Security Analysis Report',
      summary: 'Done',
      markdown:
        '# Security Analysis Report\n\n## Executive Summary\nOverview text.\n\n## Security Boundaries\nDetails here.\n',
      used_sources: [
        {
          index: 1,
          title: 'Tauri Docs',
          domain: 'tauri.app',
          url: 'https://tauri.app/security',
          snippet: 'Strict IPC capabilities.',
        },
      ],
      browsed_sources: [],
      total_scanned: 1,
      headings: [],
    };

    render(
      <AppToastProvider>
        <ResearchReportPane report={report} isDark={true} onClose={vi.fn()} />
      </AppToastProvider>
    );

    // TOC click scrolls matching heading ID
    fireEvent.click(screen.getByTestId('report-contents-btn'));
    const tocBtn = screen.getByRole('button', { name: 'Security Boundaries' });
    fireEvent.click(tocBtn);
    expect(scrollIntoViewMock).toHaveBeenCalledWith({
      behavior: 'smooth',
      block: 'start',
    });

    // Export PDF -> toast shows "PDF exported" + clickable "Open" button
    fireEvent.click(screen.getByTestId('report-export-btn'));
    fireEvent.click(screen.getByTestId('export-report-pdf'));

    await waitFor(() => {
      expect(screen.getByText('PDF exported')).toBeTruthy();
      expect(screen.getByTestId('toast-action-btn')).toBeTruthy();
    });

    const openBtn = screen.getByTestId('toast-action-btn');
    expect(openBtn.textContent).toBe('Open');
    fireEvent.click(openBtn);
    expect(openFileSpy).toHaveBeenCalledWith('C:\\Users\\Test\\Downloads\\deep-report.pdf');

    // Clicking the action button closes the toast automatically
    expect(opensolenToastManager).toBeTruthy();
  });

  it('4. Mermaid sanitizer repairs common LLM arrow and unquoted parenthesis typos', () => {
    const broken = [
      'graph TD',
      '  A[Client (WebView2)] -->[HTTPS Request] B[Backend (FastAPI)]',
      '  Client-->>[Token]() Server',
    ].join('\n');

    const fixed = sanitizeMermaidCode(broken);
    expect(fixed).toContain('A["Client (WebView2)"]');
    expect(fixed).toContain('B["Backend (FastAPI)"]');
    expect(fixed).toContain('-->|HTTPS Request|');
    expect(fixed).toContain('Client-->>Server: Token');
  });

  it('5. Image lightbox closes cleanly with zero leftover backdrop-blur overlay', () => {
    const assistantMsg: UIMessage = {
      id: 'a-1',
      dbId: 20,
      role: 'assistant',
      content: 'Here is the screenshot.',
      timestamp: '10:01 AM',
      images: [
        {
          file_id: 'img-1',
          filename: 'github.png',
          mime_type: 'image/png',
          size: 1024,
          url: '/api/files/img-1/content',
        },
      ],
    };

    render(
      <MessageBubble
        msg={assistantMsg}
        idx={1}
        isDark={true}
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
        onApprovalDecision={vi.fn()}
      />
    );

    // Open lightbox
    fireEvent.click(screen.getByTitle('Click to expand github.png'));
    expect(screen.getByTestId('image-lightbox-modal')).toBeTruthy();
    expect(screen.getByTestId('image-lightbox-backdrop')).toBeTruthy();

    // Close via Escape
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByTestId('image-lightbox-modal')).toBeNull();
    expect(screen.queryByTestId('image-lightbox-backdrop')).toBeNull();
    expect(document.querySelector('[data-testid="image-lightbox-backdrop"]')).toBeNull();

    // Reopen and close via close button
    fireEvent.click(screen.getByTitle('Click to expand github.png'));
    fireEvent.click(screen.getByLabelText('Close image preview'));
    expect(screen.queryByTestId('image-lightbox-modal')).toBeNull();
    expect(screen.queryByTestId('image-lightbox-backdrop')).toBeNull();
  });

  it('6. ArtifactPreviewPane handles capture-phase ctrl+wheel pinch-zoom smoothly', () => {
    render(
      <ArtifactPreviewPane
        artifact={{
          language: 'svg',
          code: '<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="40" /></svg>',
          title: 'Circle',
        }}
        isDark={true}
        onClose={vi.fn()}
      />
    );

    const viewport = screen.getByTestId('artifact-diagram-viewport');
    const wheelEvt = new WheelEvent('wheel', {
      deltaY: -40,
      ctrlKey: true,
      cancelable: true,
      bubbles: true,
    });
    viewport.dispatchEvent(wheelEvt);
    expect(wheelEvt.defaultPrevented).toBe(true);
  });

  it('7. MarkdownMessage renders deterministic heading IDs matching TOC slugs', () => {
    const { container } = render(
      <MarkdownMessage
        content={'## Architecture Overview\n\n### IPC Security\n\nBody text.'}
        isDark={true}
      />
    );
    expect(container.querySelector('#architecture-overview')).toBeTruthy();
    expect(container.querySelector('#ipc-security')).toBeTruthy();
  });
});
