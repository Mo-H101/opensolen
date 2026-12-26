import React from 'react';
import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Composer } from '../components/Composer';
import { MessageBubble } from '../components/MessageBubble';
import { useChatStream } from '../hooks/useChatStream';
import { shouldShowLoadingShimmer } from '../utils/chatHelpers';
import type { UIConversation, UIMessage } from '../types/chat';

vi.mock('../api/opensolen', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api/opensolen')>();
  return {
    ...actual,
    streamChat: vi.fn().mockResolvedValue(undefined),
    resumeChatStream: vi.fn(),
    fetchConversation: vi.fn().mockResolvedValue(null),
    fetchConversationPendingApprovals: vi.fn().mockResolvedValue([]),
  };
});

import * as api from '../api/opensolen';

describe('Task I Frontend Fixes', () => {
  it('stages pending file chip in Composer, enables Send with empty text, and disables during Reading', () => {
    const onSend = vi.fn();
    const onToggleAttachSource = vi.fn();
    const ref = React.createRef<HTMLTextAreaElement>();

    const baseProps = {
      isDark: false,
      input: '',
      onInputChange: vi.fn(),
      textareaRef: ref,
      isGenerating: false,
      uploadingKnowledge: false,
      agentMode: false,
      onToggleAgentMode: vi.fn(),
      deepThink: false,
      onToggleDeepThink: vi.fn(),
      escalate: false,
      onToggleEscalate: vi.fn(),
      searchAllDocs: false,
      onToggleSearchAllDocs: vi.fn(),
      attachedSourceIds: ['src-1'],
      knowledgeSources: [
        {
          id: 'src-1',
          file_id: 'file-1',
          display_name: 'Local AI Desktop Engine Architecture.pdf',
          page_count: 24,
          status: 'ready',
          created_at: new Date().toISOString(),
        },
      ],
      currentNotebook: null,
      currentNotebookSources: [],
      ttlDays: 7,
      assistants: [{ id: 'auto', name: 'Auto', description: 'Auto', model: 'auto', temperature: 0.4 }],
      selectedAssistant: 'auto',
      onSelectAssistant: vi.fn(),
      onToggleAttachSource,
      onUploadKnowledgeFiles: vi.fn(),
      onRefreshKnowledgeSources: vi.fn(),
      onOpenKnowledgeDrawer: vi.fn(),
      onSend,
      onStop: vi.fn(),
    };

    const { rerender } = render(<Composer {...baseProps} />);

    // Pending chip shows filename + Ready
    const chip = screen.getByTestId('composer-pending-file-chip');
    expect(chip).toHaveTextContent('Local AI Desktop Engine Architecture.pdf');
    expect(chip).toHaveTextContent('Ready');

    // Send button is enabled even with empty text when a file is attached
    const sendBtn = screen.getByRole('button', { name: /send message/i });
    expect(sendBtn).not.toBeDisabled();
    fireEvent.click(sendBtn);
    expect(onSend).toHaveBeenCalledTimes(1);

    // Clicking X only detaches from draft
    const detachBtn = screen.getByRole('button', {
      name: /remove local ai desktop engine architecture\.pdf from draft/i,
    });
    fireEvent.click(detachBtn);
    expect(onToggleAttachSource).toHaveBeenCalledWith('src-1');

    // While upload is actively reading, shows Reading… and disables Send
    rerender(<Composer {...baseProps} uploadingKnowledge={true} />);
    expect(screen.getByTestId('composer-file-reading-chip')).toHaveTextContent('Reading…');
    expect(screen.getByRole('button', { name: /send message/i })).toBeDisabled();
  });

  it('renders attached file card on the user MessageBubble (even with empty text)', () => {
    const userMsg: UIMessage = {
      id: 'u-1',
      role: 'user',
      content: '',
      attachedFiles: [
        {
          file_id: 'file-1',
          source_id: 'src-1',
          filename: 'Local AI Desktop Engine Architecture.pdf',
          size_bytes: 120400,
          mime_type: 'application/pdf',
        },
      ],
      timestamp: '11:15 PM',
    };

    render(
      <MessageBubble
        msg={userMsg}
        idx={0}
        isDark={false}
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

    const card = screen.getByTestId('user-attached-file-card');
    expect(card).toHaveTextContent('Local AI Desktop Engine Architecture.pdf');
  });

  it('clears attachedSourceIds out of Composer on Send and moves file onto user message', async () => {
    const clearAttachedSources = vi.fn();
    let conversations: UIConversation[] = [];
    const setConversations: React.Dispatch<React.SetStateAction<UIConversation[]>> = (updater) => {
      conversations = typeof updater === 'function' ? updater(conversations) : updater;
    };

    const { result } = renderHook(() =>
      useChatStream({
        activeConvId: null,
        activeConversation: null,
        activeNotebookId: null,
        selectedModelId: 'auto',
        selectedAssistant: 'auto',
        deepThink: false,
        agentMode: false,
        escalate: false,
        attachedSourceIds: ['src-1'],
        knowledgeSources: [
          {
            id: 'src-1',
            file_id: 'file-1',
            display_name: 'Architecture.pdf',
            page_count: 10,
            status: 'ready',
            created_at: new Date().toISOString(),
          },
        ],
        clearAttachedSources,
        searchAllDocs: false,
        input: '',
        setInput: vi.fn(),
        setConversations,
        setActiveConvId: vi.fn(),
        setNotebooks: vi.fn(),
        setMemoryStatus: vi.fn(),
        showToast: vi.fn(),
      })
    );

    await act(async () => {
      await result.current.handleSendMessage();
    });

    expect(clearAttachedSources).toHaveBeenCalledTimes(1);
    expect(api.streamChat).toHaveBeenCalledWith(
      expect.objectContaining({
        message: '',
        knowledge_source_ids: ['src-1'],
        attached_files: [
          expect.objectContaining({
            file_id: 'file-1',
            source_id: 'src-1',
            filename: 'Architecture.pdf',
          }),
        ],
      }),
      expect.any(Object),
      expect.any(AbortSignal)
    );
    expect(conversations[0].messages[0].attachedFiles?.[0].filename).toBe('Architecture.pdf');
  });

  it('handleResumeStream immediately shows Thinking placeholder and generating/Stop state before first SSE event', async () => {
    let resolveResume!: (val: boolean) => void;
    vi.mocked(api.resumeChatStream).mockImplementationOnce(
      () =>
        new Promise<boolean>((resolve) => {
          resolveResume = resolve;
        })
    );

    let conversations: UIConversation[] = [
      {
        id: 'conv-busy-1',
        title: 'Architecture Essay',
        group: 'Today',
        updatedAt: '11:00 PM',
        assistant: 'auto',
        messages: [
          {
            id: 'db-1',
            dbId: 1,
            role: 'user',
            content: 'Write an essay about architecture',
            timestamp: '11:00 PM',
          },
        ],
        loaded: true,
      },
    ];
    const setConversations: React.Dispatch<React.SetStateAction<UIConversation[]>> = (updater) => {
      conversations = typeof updater === 'function' ? updater(conversations) : updater;
    };

    const { result } = renderHook(() =>
      useChatStream({
        activeConvId: 'conv-busy-1',
        activeConversation: conversations[0],
        activeNotebookId: null,
        selectedModelId: 'auto',
        selectedAssistant: 'auto',
        deepThink: false,
        agentMode: false,
        escalate: false,
        attachedSourceIds: [],
        searchAllDocs: false,
        input: '',
        setInput: vi.fn(),
        setConversations,
        setActiveConvId: vi.fn(),
        setNotebooks: vi.fn(),
        setMemoryStatus: vi.fn(),
        showToast: vi.fn(),
      })
    );

    let resumePromise!: Promise<void>;
    act(() => {
      resumePromise = result.current.handleResumeStream('conv-busy-1');
    });

    // BEFORE resumeChatStream resolves its first SSE event, generating + Stop + placeholder are already active!
    expect(result.current.isGenerating).toBe(true);
    expect(result.current.streamStatus).toBe('submitted');
    expect(result.current.streamingConvId).toBe('conv-busy-1');
    expect(conversations[0].messages).toHaveLength(2);
    expect(conversations[0].messages[1].role).toBe('assistant');
    expect(conversations[0].messages[1].content).toBe('');

    await act(async () => {
      resolveResume(true);
      await resumePromise;
    });

    expect(result.current.isGenerating).toBe(false);
    expect(result.current.streamStatus).toBe('idle');
  });

  it('shouldShowLoadingShimmer stays true (zero blank gap) when hidden reasoning streams before visible answer text', () => {
    expect(
      shouldShowLoadingShimmer({
        status: 'streaming',
        latestAssistantContent: '',
        latestAssistantReasoning: 'Internal chain of thought while ReasoningBlock is collapsed...',
      })
    ).toBe(true);

    expect(
      shouldShowLoadingShimmer({
        status: 'streaming',
        latestAssistantContent: '   ',
        latestAssistantReasoning: 'Still thinking...',
      })
    ).toBe(true);

    expect(
      shouldShowLoadingShimmer({
        status: 'streaming',
        latestAssistantContent: 'Architecture is the art of space.',
        latestAssistantReasoning: 'Thought complete.',
      })
    ).toBe(false);
  });
});
