import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import {
  canAutoFocusComposer,
  clearDraftForConversation,
  getDraftForConversation,
  groupConversationsByDate,
  saveDraftForConversation,
  shouldShowLoadingShimmer,
} from '../utils/chatHelpers';
import { completeStreamingMarkdown } from '../utils/streamingMarkdown';
import {
  SHIKI_DARK_COLOR_REPLACEMENTS,
  SHIKI_DARK_THEME,
  SHIKI_LIGHT_COLOR_REPLACEMENTS,
  SHIKI_LIGHT_THEME,
} from '../utils/shikiHighlighter';
import { ArtifactPreviewPane } from '../components/ArtifactPreviewPane';
import { Sidebar } from '../components/Sidebar';

afterEach(() => {
  window.localStorage.clear();
});

describe('M3.3 OpenChat UX, Streaming Markdown, AA-Patched Shiki & Focus Guards', () => {
  it('shouldShowLoadingShimmer stays true on submitted and empty streaming, flips false on first text or reasoning token', () => {
    expect(
      shouldShowLoadingShimmer({
        status: 'submitted',
        latestAssistantContent: '',
        latestAssistantReasoning: null,
      })
    ).toBe(true);

    expect(
      shouldShowLoadingShimmer({
        status: 'streaming',
        latestAssistantContent: '   ',
        latestAssistantReasoning: '',
      })
    ).toBe(true);

    expect(
      shouldShowLoadingShimmer({
        status: 'streaming',
        latestAssistantContent: 'Hello',
        latestAssistantReasoning: null,
      })
    ).toBe(false);

    expect(
      shouldShowLoadingShimmer({
        status: 'streaming',
        latestAssistantContent: '',
        latestAssistantReasoning: 'Step 1: analyze input',
      })
    ).toBe(false);

    expect(
      shouldShowLoadingShimmer({
        status: 'idle',
        latestAssistantContent: '',
        latestAssistantReasoning: null,
      })
    ).toBe(false);
  });

  it('completeStreamingMarkdown closes unterminated bold, inline code, links, and fenced code blocks during streaming without mutating finished Markdown', () => {
    // Unterminated bold
    expect(completeStreamingMarkdown('Here is **important text', true)).toBe(
      'Here is **important text**'
    );

    // Unterminated inline code
    expect(completeStreamingMarkdown('Run `npm test', true)).toBe('Run `npm test`');

    // Unterminated fenced code block
    expect(completeStreamingMarkdown('```python\nprint("hi")', true)).toBe(
      '```python\nprint("hi")\n```'
    );

    // Unterminated link
    expect(completeStreamingMarkdown('See [docs](https://example.com', true)).toBe(
      'See [docs](https://example.com)'
    );

    // Finished Markdown (isStreaming === false) is returned verbatim untouched
    const rawIncomplete = 'Keep **raw `unclosed\n```python\nx = 1';
    expect(completeStreamingMarkdown(rawIncomplete, false)).toBe(rawIncomplete);
  });

  it('Shiki light-mode AA color replacements include all 4 mandatory hex swaps and dark-mode strips alpha hex', () => {
    expect(SHIKI_LIGHT_THEME).toBe('vitesse-light');
    expect(SHIKI_DARK_THEME).toBe('vesper');

    expect(SHIKI_LIGHT_COLOR_REPLACEMENTS).toMatchObject({
      '#a0ada0': '#5f6a5f',
      '#b56959': '#9a4a3a',
      '#ab5959': '#994545',
      '#a65e2b': '#8f4f20',
    });

    expect(SHIKI_DARK_COLOR_REPLACEMENTS).toMatchObject({
      '#8b8b8b94': '#92908b',
    });
    // Ensure dark replacement is solid 6-digit hex (Persian/RTL safety)
    expect(SHIKI_DARK_COLOR_REPLACEMENTS['#8b8b8b94']).toMatch(/^#[0-9a-fA-F]{6}$/);
  });

  it('persistent unsent drafts survive switching between threads and New Chat', () => {
    saveDraftForConversation(null, 'Draft for new chat');
    saveDraftForConversation('conv-a', 'Draft for thread A');
    saveDraftForConversation('conv-b', 'Draft for thread B');

    expect(getDraftForConversation(null)).toBe('Draft for new chat');
    expect(getDraftForConversation('conv-a')).toBe('Draft for thread A');
    expect(getDraftForConversation('conv-b')).toBe('Draft for thread B');

    clearDraftForConversation('conv-a');
    expect(getDraftForConversation('conv-a')).toBe('');
    expect(getDraftForConversation('conv-b')).toBe('Draft for thread B');
    expect(getDraftForConversation(null)).toBe('Draft for new chat');
  });

  it('safe composer auto-focus allows focus on thread switch and never steals focus when a Dialog or ToolApprovalCard is active', () => {
    // Clean state: allowed
    expect(
      canAutoFocusComposer({
        hasOpenOverlay: false,
        hasPendingApproval: false,
      })
    ).toBe(true);

    // Blocked when overlay flag or pending approval flag is true
    expect(
      canAutoFocusComposer({
        hasOpenOverlay: true,
        hasPendingApproval: false,
      })
    ).toBe(false);
    expect(
      canAutoFocusComposer({
        hasOpenOverlay: false,
        hasPendingApproval: true,
      })
    ).toBe(false);

    // Blocked when a modal Dialog is mounted in DOM
    const { unmount: unmountDialog } = render(
      <div role="dialog" aria-modal="true">
        Modal Content
      </div>
    );
    expect(
      canAutoFocusComposer({
        hasOpenOverlay: false,
        hasPendingApproval: false,
      })
    ).toBe(false);
    unmountDialog();

    // Blocked when a ToolApprovalCard is mounted in DOM
    const { unmount: unmountApproval } = render(
      <div data-testid="tool-approval-card">Approve or Deny</div>
    );
    expect(
      canAutoFocusComposer({
        hasOpenOverlay: false,
        hasPendingApproval: false,
      })
    ).toBe(false);
    unmountApproval();
  });

  it('date-grouping helper buckets threads cleanly into Today, Previous 7 days, and Older', () => {
    const now = new Date('2026-12-22T15:00:00Z');
    const items = [
      { id: '1', updatedAtIso: '2026-12-22T10:00:00Z' },
      { id: '2', updatedAtIso: '2026-12-20T09:00:00Z' },
      { id: '3', updatedAtIso: '2026-12-16T08:00:00Z' },
      { id: '4', updatedAtIso: '2026-11-01T12:00:00Z' },
    ];

    const grouped = groupConversationsByDate(items, now);
    expect(grouped.Today.map((i) => i.id)).toEqual(['1']);
    expect(grouped['Previous 7 days'].map((i) => i.id)).toEqual(['2', '3']);
    expect(grouped.Older.map((i) => i.id)).toEqual(['4']);
  });

  it('ArtifactPreviewPane provides a keyboard-operable resize separator that steps on ArrowLeft/ArrowRight and resets on double-click', () => {
    render(
      <ArtifactPreviewPane
        artifact={{ language: 'html', code: '<h1>Hi</h1>', title: 'Demo' }}
        isDark={true}
        onClose={vi.fn()}
      />
    );

    const sep = screen.getByRole('separator', { name: /resize artifact preview pane/i });
    expect(sep).toHaveAttribute('tabindex', '0');
    expect(sep).toHaveAttribute('aria-orientation', 'vertical');
    expect(sep).toHaveAttribute('aria-valuenow', '46');

    fireEvent.keyDown(sep, { key: 'ArrowLeft' });
    expect(sep).toHaveAttribute('aria-valuenow', '50');

    fireEvent.keyDown(sep, { key: 'ArrowRight' });
    expect(sep).toHaveAttribute('aria-valuenow', '46');

    fireEvent.keyDown(sep, { key: 'ArrowLeft' });
    fireEvent.doubleClick(sep);
    expect(sep).toHaveAttribute('aria-valuenow', '46');
  });

  it('Sidebar collapses into a slim icon rail when sidebarOpen is false', () => {
    const onOpenSidebar = vi.fn();
    render(
      <Sidebar
        isDark={true}
        sidebarOpen={false}
        mobileDrawerOpen={false}
        onOpenSidebar={onOpenSidebar}
        onCloseSidebar={vi.fn()}
        onCloseMobileDrawer={vi.fn()}
        isGenerating={false}
        routerOnline={true}
        onOpenLogoModal={vi.fn()}
        onToggleTheme={vi.fn()}
        onNewChat={vi.fn()}
        onOpenCommandPalette={vi.fn()}
        memoryStatus={null}
        onOpenMemoryDrawer={vi.fn()}
        knowledgeSources={[]}
        attachedSourceIds={[]}
        searchAllDocs={false}
        onOpenKnowledgeDrawer={vi.fn()}
        toolServers={[]}
        onOpenConnectorsDrawer={vi.fn()}
        tasks={[]}
        taskPendingApprovals={[]}
        hasActiveBackgroundTasks={false}
        onOpenTasksDrawer={vi.fn()}
        searchQuery=""
        onSearchQueryChange={vi.fn()}
        notebooksSectionOpen={true}
        onToggleNotebooksSection={vi.fn()}
        chatsSectionOpen={true}
        onToggleChatsSection={vi.fn()}
        notebooks={[]}
        activeNotebookId={null}
        currentNotebook={null}
        currentNotebookSources={[]}
        onSelectNotebook={vi.fn()}
        onCreateNotebook={vi.fn()}
        onEditNotebook={vi.fn()}
        onNewChatInNotebook={vi.fn()}
        onExportNotebook={vi.fn()}
        uploadingNotebookFile={false}
        onUploadNotebookFiles={vi.fn()}
        onLinkSourceToNotebook={vi.fn()}
        onDeleteKnowledgeSource={vi.fn()}
        activeConvId={null}
        filteredConvs={[]}
        groupedConvs={{ Today: [], 'Previous 7 days': [], Older: [] }}
        onSelectConversation={vi.fn()}
        onRenameConversation={vi.fn().mockResolvedValue(undefined)}
        onDeleteConversation={vi.fn()}
        onMoveConversation={vi.fn()}
      />
    );

    expect(screen.getByTestId('sidebar-slim-rail')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /expand sidebar/i }));
    expect(onOpenSidebar).toHaveBeenCalledTimes(1);
  });
});
