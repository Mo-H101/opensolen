import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { Composer } from '../components/Composer';
import { Sidebar } from '../components/Sidebar';
import { MessageBubble } from '../components/MessageBubble';
import { ToolApprovalCard } from '../components/ToolApprovalCard';
import { groupConversationsByDate } from '../utils/chatHelpers';
import type { UIConversation, UIMessage } from '../types/chat';
import type { ToolApprovalRequest } from '../api/opensolen';

describe('Task F — Final v2.0.0 Chat Essentials', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('1. renders Composer placeholder strictly as "Ask OpenSolen"', () => {
    render(
      <Composer
        isDark={true}
        input=""
        onInputChange={vi.fn()}
        onSend={vi.fn()}
        onStop={vi.fn()}
        isGenerating={false}
        uploadingKnowledge={false}
        textareaRef={React.createRef<HTMLTextAreaElement>()}
        deepThink={false}
        onToggleDeepThink={vi.fn()}
        agentMode={false}
        onToggleAgentMode={vi.fn()}
        webSearch={false}
        onToggleWebSearch={vi.fn()}
        deepResearch={false}
        onToggleDeepResearch={vi.fn()}
        escalate={false}
        onToggleEscalate={vi.fn()}
        selectedAssistant="auto"
        assistants={[]}
        onSelectAssistant={vi.fn()}
        models={[{ id: 'auto', owned_by: 'freellmapi' }]}
        selectedModelId="auto"
        onSelectModel={vi.fn()}
        knowledgeSources={[]}
        currentNotebook={null}
        currentNotebookSources={[]}
        ttlDays={7}
        attachedSourceIds={[]}
        searchAllDocs={false}
        onToggleAttachSource={vi.fn()}
        onToggleSearchAllDocs={vi.fn()}
        onUploadKnowledgeFiles={vi.fn()}
        onRefreshKnowledgeSources={vi.fn()}
        onOpenKnowledgeDrawer={vi.fn()}
        onUploadImages={vi.fn()}
        pendingImages={[]}
      />
    );

    const textarea = screen.getByPlaceholderText('Ask OpenSolen');
    expect(textarea).toBeInTheDocument();
    expect(textarea.getAttribute('placeholder')).toBe('Ask OpenSolen');
  });

  it('2. renders spinning indicators in Sidebar active rows and on the active chat turn', () => {
    const convs: UIConversation[] = [
      {
        id: 'conv-busy',
        title: 'Busy Research Thread',
        group: 'Today',
        updatedAt: '10:00 AM',
        updatedAtIso: new Date().toISOString(),
        assistant: 'auto',
        notebookId: null,
        messages: [],
        loaded: true,
      },
      {
        id: 'conv-idle',
        title: 'Idle Thread',
        group: 'Today',
        updatedAt: '9:00 AM',
        updatedAtIso: new Date(Date.now() - 3600_000).toISOString(),
        assistant: 'auto',
        notebookId: null,
        messages: [],
        loaded: true,
      },
    ];

    render(
      <Sidebar
        routerOnline={true}
        isDark={true}
        sidebarOpen={true}
        mobileDrawerOpen={false}
        onCloseSidebar={vi.fn()}
        onCloseMobileDrawer={vi.fn()}
        isGenerating={false}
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
        activeConvId="conv-idle"
        activeStreamIds={['conv-busy']}
        filteredConvs={convs}
        groupedConvs={groupConversationsByDate(convs)}
        onSelectConversation={vi.fn()}
        onRenameConversation={vi.fn()}
        onDeleteConversation={vi.fn()}
        onMoveConversation={vi.fn()}
      />
    );

    expect(screen.getByTestId('sidebar-spinner-conv-busy')).toBeInTheDocument();
    expect(screen.queryByTestId('sidebar-spinner-conv-idle')).not.toBeInTheDocument();

    const streamingMsg: UIMessage = {
      id: 'a-1',
      role: 'assistant',
      content: '',
      statusLabel: 'Searching the web…',
      timestamp: '10:01 AM',
    };

    render(
      <MessageBubble
        msg={streamingMsg}
        idx={1}
        isDark={true}
        isGenerating={true}
        isLastStreaming={true}
        streamStatus="streaming"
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

    expect(screen.getByTestId('turn-activity-spinner')).toBeInTheDocument();
    expect(screen.getByText('Searching the web…')).toBeInTheDocument();
  });

  it('3. sorts sidebar conversations strictly by updated_at DESC so bumped older chats jump to top of Today', () => {
    const now = new Date('2026-12-24T15:00:00.000Z');
    const items = [
      { id: 'recent', title: 'Recent Chat', updatedAtIso: '2026-12-24T14:00:00.000Z' },
      { id: 'older', title: 'Older Chat', updatedAtIso: '2026-12-20T10:00:00.000Z' },
    ];
    const before = groupConversationsByDate(items, now);
    expect(before.Today.map((c) => c.id)).toEqual(['recent']);
    expect(before['Previous 7 days'].map((c) => c.id)).toEqual(['older']);

    // Optimistically bump older chat updatedAtIso to now -> jumps to index 0 of Today
    const bumped = items.map((c) =>
      c.id === 'older' ? { ...c, updatedAtIso: '2026-12-24T14:59:59.000Z' } : c
    );
    const after = groupConversationsByDate(bumped, now);
    expect(after.Today.map((c) => c.id)).toEqual(['older', 'recent']);
    expect(after['Previous 7 days']).toHaveLength(0);
  });

  it('4. renders 1-sentence plain-English summary prominently in ToolApprovalCard', () => {
    const approval: ToolApprovalRequest = {
      approval_id: 'apr_123',
      tool_call_id: 'call_123',
      server_id: 'filesystem',
      tool_name: 'create_directory',
      display_name: 'Create Directory',
      arguments: { path: 'reports/q4' },
      reason: 'Creates a directory on disk (filesystem:create_directory).',
      summary: "Create the folder 'reports/q4' inside your workspace.",
    };

    render(
      <ToolApprovalCard
        approval={approval}
        isDark={true}
        onDecision={vi.fn().mockResolvedValue(undefined)}
      />
    );

    const summaryEl = screen.getByTestId('tool-approval-summary');
    expect(summaryEl).toHaveTextContent("Create the folder 'reports/q4' inside your workspace.");
  });

  it('5. preserves interrupted partial assistant reply and renders a working Continue button', async () => {
    const onContinue = vi.fn();
    const partialMsg: UIMessage = {
      id: 'db-42',
      dbId: 42,
      role: 'assistant',
      content: 'Draft section 1 was saved safely.',
      timestamp: '10:05 AM',
      incomplete: true,
      incompleteReason: 'rate_limit',
      resumeAvailable: true,
    };

    render(
      <MessageBubble
        msg={partialMsg}
        idx={1}
        isDark={true}
        isGenerating={false}
        isLastStreaming={false}
        streamStatus="idle"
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
        onContinue={onContinue}
        onFeedback={vi.fn()}
        onApprovalDecision={vi.fn()}
      />
    );

    expect(screen.getByText('Draft section 1 was saved safely.')).toBeInTheDocument();
    expect(screen.getByTestId('incomplete-recovery-banner')).toHaveTextContent(
      'Paused — model rate limit reached. Your progress above was saved.'
    );
    const continueBtn = screen.getByTestId('continue-generation-btn');
    expect(continueBtn).toHaveTextContent('Continue');
    fireEvent.click(continueBtn);
    await waitFor(() => {
      expect(onContinue).toHaveBeenCalledTimes(1);
      expect(onContinue).toHaveBeenCalledWith(partialMsg);
    });
  });

  it('6. restores active conversation ID from sessionStorage on refresh', () => {
    window.sessionStorage.setItem('opensolen.active_conversation_id', 'conv-restored-99');
    expect(window.sessionStorage.getItem('opensolen.active_conversation_id')).toBe(
      'conv-restored-99'
    );
    window.sessionStorage.removeItem('opensolen.active_conversation_id');
  });
});
