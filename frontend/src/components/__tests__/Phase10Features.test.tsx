import React from 'react';
import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MessageBubble } from '../MessageBubble';
import { ResearchProgressCard } from '../ResearchProgressCard';
import { ToolApprovalCard } from '../ToolApprovalCard';
import { Composer } from '../Composer';
import { UIMessage } from '../../types/chat';

const baseBubbleProps = {
  idx: 0,
  isDark: true,
  isGenerating: false,
  isLastStreaming: false,
  agentMode: false,
  deepThink: false,
  pendingApproval: null,
  copiedMsgId: null,
  editingMsgId: null,
  editingMsgDraft: '',
  onEditingDraftChange: vi.fn(),
  onStartEdit: vi.fn(),
  onCancelEdit: vi.fn(),
  onSubmitEdit: vi.fn(),
  onCopy: vi.fn(),
  onRegenerate: vi.fn(),
  onFeedback: vi.fn(),
  onApprovalDecision: vi.fn().mockResolvedValue(undefined),
};

describe('Phase 10 — Message Branching, Deep Research & Terminal Approval UI', () => {
  it('renders < 1 / 2 > branch switcher only when branchCount > 1 and fires callback', () => {
    const onSwitchBranch = vi.fn();
    const linearMsg: UIMessage = {
      id: 'db-1',
      dbId: 1,
      branchIndex: 1,
      branchCount: 1,
      siblingIds: [1],
      role: 'assistant',
      content: 'Single linear reply',
      timestamp: '10:00 AM',
    };

    const { rerender } = render(
      <MessageBubble {...baseBubbleProps} msg={linearMsg} onSwitchBranch={onSwitchBranch} />
    );
    expect(screen.queryByLabelText(/Branch 1 of/i)).toBeNull();

    const branchedMsg: UIMessage = {
      id: 'db-2',
      dbId: 2,
      branchIndex: 2,
      branchCount: 2,
      siblingIds: [1, 2],
      role: 'assistant',
      content: 'Regenerated sibling reply',
      timestamp: '10:01 AM',
    };

    rerender(
      <MessageBubble {...baseBubbleProps} msg={branchedMsg} onSwitchBranch={onSwitchBranch} />
    );
    expect(screen.getByText('2 / 2')).toBeInTheDocument();

    const prevBtn = screen.getByRole('button', { name: 'Previous branch' });
    const nextBtn = screen.getByRole('button', { name: 'Next branch' });
    expect(prevBtn).not.toBeDisabled();
    expect(nextBtn).toBeDisabled();

    fireEvent.click(prevBtn);
    expect(onSwitchBranch).toHaveBeenCalledWith(1);
  });

  it('disables branch switching while streaming', () => {
    const onSwitchBranch = vi.fn();
    const userBranched: UIMessage = {
      id: 'db-10',
      dbId: 10,
      branchIndex: 1,
      branchCount: 2,
      siblingIds: [10, 11],
      role: 'user',
      content: 'Edited prompt v1',
      timestamp: '10:02 AM',
    };

    render(
      <MessageBubble
        {...baseBubbleProps}
        isGenerating={true}
        msg={userBranched}
        onSwitchBranch={onSwitchBranch}
      />
    );
    expect(screen.getByRole('button', { name: 'Next branch' })).toBeDisabled();
  });

  it('renders ResearchProgressCard with planned queries and sanitized sources', () => {
    const unsafeHref = ['javascript', 'alert(1)'].join(':');
    const safeHref = ['https', 'example.org/wal'].join('://');
    render(
      <ResearchProgressCard
        isDark={true}
        progress={{
          stage: 'complete',
          message: 'Research complete (2 sources).',
          queries: ['SQLite WAL concurrency', 'FTS5 BM25 ranking'],
          sources: [
            { index: 1, title: 'SQLite Docs', url: safeHref },
            { index: 2, title: 'Bad Link', url: unsafeHref },
          ],
          source_count: 2,
        }}
      />
    );

    expect(screen.getByText('Deep Research')).toBeInTheDocument();
    expect(screen.getByText('SQLite WAL concurrency')).toBeInTheDocument();
    expect(screen.getByText('SQLite Docs')).toBeInTheDocument();
    expect(screen.queryByText('Bad Link')).toBeNull();
  });

  it('triggers Save to Notebook on completed Deep Research reports', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    const safeHref = ['https', 'example.org/wal'].join('://');
    const reportMsg: UIMessage = {
      id: 'db-30',
      dbId: 30,
      role: 'assistant',
      isDeepResearch: true,
      content: `# SQLite Report\n\nSummary [1].\n\n## Sources\n- [1] ${safeHref}`,
      timestamp: '10:05 AM',
    };

    render(
      <MessageBubble
        {...baseBubbleProps}
        msg={reportMsg}
        notebooks={[
          {
            id: 7,
            name: 'Systems Research',
            slug: 'systems-research',
            description: '',
            instructions: '',
            created_at: '',
            updated_at: '',
            conversation_count: 0,
            file_count: 0,
          },
        ]}
        onSaveResearchToNotebook={onSave}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Save to Notebook/i }));
    fireEvent.click(screen.getByRole('button', { name: 'Systems Research' }));

    await waitFor(() => {
      expect(onSave).toHaveBeenCalledWith({
        title: 'SQLite Report',
        content: reportMsg.content,
        notebook_id: 7,
        new_notebook_name: null,
      });
    });
  });

  it('renders Deep Research toggle and active badge in Composer', () => {
    const onToggleDeepResearch = vi.fn();
    render(
      <Composer
        isDark={true}
        input=""
        onInputChange={vi.fn()}
        textareaRef={React.createRef<HTMLTextAreaElement>()}
        isGenerating={false}
        uploadingKnowledge={false}
        agentMode={false}
        onToggleAgentMode={vi.fn()}
        deepResearch={true}
        onToggleDeepResearch={onToggleDeepResearch}
        deepThink={false}
        onToggleDeepThink={vi.fn()}
        escalate={false}
        onToggleEscalate={vi.fn()}
        searchAllDocs={false}
        onToggleSearchAllDocs={vi.fn()}
        attachedSourceIds={[]}
        knowledgeSources={[]}
        currentNotebook={null}
        currentNotebookSources={[]}
        ttlDays={7}
        assistants={[]}
        selectedAssistant="auto"
        onSelectAssistant={vi.fn()}
        onToggleAttachSource={vi.fn()}
        onUploadKnowledgeFiles={vi.fn()}
        onRefreshKnowledgeSources={vi.fn()}
        onOpenKnowledgeDrawer={vi.fn()}
        onSend={vi.fn()}
        onStop={vi.fn()}
      />
    );

    expect(screen.getByText('Deep Research')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Disable Deep Research Mode' }));
    expect(onToggleDeepResearch).toHaveBeenCalledTimes(1);
  });

  it('displays executable, args, cwd, and isolation badges clearly in ToolApprovalCard for opensolen_run_command', () => {
    const baseApproval = {
      approval_id: 'apr_1',
      tool_call_id: 'call_1',
      server_id: 'terminal',
      tool_name: 'opensolen_run_command',
      display_name: 'Run Terminal Command',
      arguments: {
        executable: 'pytest',
        args: ['-v', 'tests/'],
        cwd: 'D:\\Projects\\OpenSolen\\workspace',
      },
      reason: 'Executes a local terminal command inside the OpenSolen workspace.',
    };

    const { rerender } = render(
      <ToolApprovalCard
        isDark={true}
        onDecision={vi.fn().mockResolvedValue(undefined)}
        approval={{ ...baseApproval, isolation_backend: 'local' }}
      />
    );

    expect(screen.getByText('Terminal')).toBeInTheDocument();
    expect(screen.getByText('pytest')).toBeInTheDocument();
    expect(screen.getByText(/cwd: D:\\Projects\\OpenSolen\\workspace/)).toBeInTheDocument();
    expect(screen.getByTestId('terminal-isolation-badge')).toHaveTextContent(
      'Local Workspace Jail'
    );

    rerender(
      <ToolApprovalCard
        isDark={true}
        onDecision={vi.fn().mockResolvedValue(undefined)}
        approval={{
          ...baseApproval,
          isolation_backend: 'docker',
          docker_network: 'none',
        }}
      />
    );
    expect(screen.getByTestId('terminal-isolation-badge')).toHaveTextContent(
      'Docker Sandbox (No Net)'
    );
    expect(
      screen.getByText(/isolated Docker container \(no network, workspace mounted at \/workspace\)/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/cwd: \/workspace \(mounted from/)).toBeInTheDocument();

    rerender(
      <ToolApprovalCard
        isDark={true}
        onDecision={vi.fn().mockResolvedValue(undefined)}
        approval={{
          ...baseApproval,
          isolation_backend: 'docker',
          docker_network: 'bridge',
        }}
      />
    );
    expect(screen.getByTestId('terminal-isolation-badge')).toHaveTextContent(
      'Docker Sandbox (Bridge)'
    );
    expect(
      screen.getByText(/isolated Docker container \(bridge network, workspace mounted at \/workspace\)/i)
    ).toBeInTheDocument();

    rerender(
      <ToolApprovalCard
        isDark={true}
        onDecision={vi.fn().mockResolvedValue(undefined)}
        approval={{ ...baseApproval, isolation_backend: 'wsl' }}
      />
    );
    expect(screen.getByTestId('terminal-isolation-badge')).toHaveTextContent(
      'WSL2 Sandbox'
    );
    expect(
      screen.getByText(/WSL2 Linux sandbox \(workspace-scoped\)/i)
    ).toBeInTheDocument();
    expect(screen.getByText(/wsl cwd: D:\\Projects\\OpenSolen\\workspace/)).toBeInTheDocument();
  });
});
