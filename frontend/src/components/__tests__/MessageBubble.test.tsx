import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MessageBubble } from '../MessageBubble';
import { UIMessage } from '../../types/chat';

const baseProps = {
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

describe('MessageBubble', () => {
  it('renders user message with Copy and inline Edit + Resend flow', () => {
    const userMsg: UIMessage = {
      id: 'u-1',
      dbId: 42,
      role: 'user',
      content: 'Original question',
      timestamp: '10:00 AM',
    };

    const onStartEdit = vi.fn();
    const onCopy = vi.fn();
    const onSubmitEdit = vi.fn();

    const { rerender } = render(
      <MessageBubble
        {...baseProps}
        msg={userMsg}
        onStartEdit={onStartEdit}
        onCopy={onCopy}
        onSubmitEdit={onSubmitEdit}
      />
    );

    expect(screen.getByText('Original question')).toBeInTheDocument();

    fireEvent.click(screen.getByTitle('Copy message'));
    expect(onCopy).toHaveBeenCalledWith('u-1', 'Original question');

    fireEvent.click(screen.getByTitle('Edit & resend'));
    expect(onStartEdit).toHaveBeenCalledWith(userMsg);

    // Rerender in editing mode and click Save & Resend
    rerender(
      <MessageBubble
        {...baseProps}
        msg={userMsg}
        editingMsgId="u-1"
        editingMsgDraft="Updated question"
        onSubmitEdit={onSubmitEdit}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Save & Resend/i }));
    expect(onSubmitEdit).toHaveBeenCalledWith(0);
  });

  it('renders assistant message with routed_via, Heavy pill, citations, plan card, and approval buttons', async () => {
    const onApprovalDecision = vi.fn().mockResolvedValue(undefined);
    const aiMsg: UIMessage = {
      id: 'a-1',
      dbId: 43,
      role: 'assistant',
      content: 'Here is the analysis.',
      routedVia: 'gemini/gemini-2.5-pro',
      mode: 'coding',
      autoMode: true,
      escalated: true,
      sources: [{ source_id: 's1', display_name: 'design.pdf', pages: [1, 2], chunks: 2 }],
      planSteps: [{ id: '1', title: 'Inspect schema', status: 'completed' }],
      timestamp: '10:01 AM',
    };

    render(
      <MessageBubble
        {...baseProps}
        msg={aiMsg}
        isLastStreaming={true}
        pendingApproval={{
          approval_id: 'apr-1',
          tool_call_id: 'tc-1',
          server_id: 'filesystem',
          tool_name: 'write_file',
          display_name: 'filesystem / write_file',
          arguments: { path: 'notes.txt' },
          reason: 'Mutating file write requires approval',
        }}
        onApprovalDecision={onApprovalDecision}
      />
    );

    expect(screen.getByText('gemini/gemini-2.5-pro')).toBeInTheDocument();
    expect(screen.getByText('Heavy')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /1 document source/i }));
    expect(screen.getByText('design.pdf')).toBeInTheDocument();
    expect(screen.getByText('Inspect schema')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Approve/i }));
    await waitFor(() => expect(onApprovalDecision).toHaveBeenCalledWith('apr-1', true));
  });

  it('fires deny decision from ToolApprovalCard', async () => {
    const onApprovalDecision = vi.fn().mockResolvedValue(undefined);
    const aiMsg: UIMessage = {
      id: 'a-2',
      dbId: 44,
      role: 'assistant',
      content: 'Pending tool call.',
      timestamp: '10:02 AM',
    };

    render(
      <MessageBubble
        {...baseProps}
        msg={aiMsg}
        isLastStreaming={true}
        pendingApproval={{
          approval_id: 'apr-2',
          tool_call_id: 'tc-2',
          server_id: 'filesystem',
          tool_name: 'delete_file',
          display_name: 'filesystem / delete_file',
          arguments: { path: 'old.txt' },
          reason: 'Destructive action',
        }}
        onApprovalDecision={onApprovalDecision}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Deny/i }));
    await waitFor(() => expect(onApprovalDecision).toHaveBeenCalledWith('apr-2', false));
  });

  it('replaces broken image thumbnail with expired/unavailable badge and disables lightbox', () => {
    const userMsg: UIMessage = {
      id: 'u-img-1',
      dbId: 50,
      role: 'user',
      content: 'Analyze this screenshot',
      images: [
        {
          file_id: 'img-expired-1',
          filename: 'expired.png',
          mime_type: 'image/png',
          size: 1234,
          url: '/api/files/img-expired-1/content',
        },
      ],
      timestamp: '10:05 AM',
    };

    render(<MessageBubble {...baseProps} msg={userMsg} />);

    const imgEl = screen.getByAltText('expired.png');
    expect(imgEl).toBeInTheDocument();

    fireEvent.error(imgEl);

    expect(screen.queryByAltText('expired.png')).not.toBeInTheDocument();
    const fallback = screen.getByText(/image expired or unavailable/i);
    expect(fallback).toBeInTheDocument();

    fireEvent.click(fallback);
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });
});
