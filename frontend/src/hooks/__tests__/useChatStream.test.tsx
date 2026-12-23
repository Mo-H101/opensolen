import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useChatStream } from '../useChatStream';
import * as opensolenApi from '../../api/opensolen';
import { UIConversation } from '../../types/chat';

afterEach(() => {
  vi.restoreAllMocks();
});

function setupStreamHook() {
  const showToast = vi.fn();
  const { result } = renderHook(() => {
    const [conversations, setConversations] = useState<UIConversation[]>([]);
    const [activeConvId, setActiveConvId] = useState<string | null>(null);
    const [input, setInput] = useState('Hello OpenSolen');
    const [, setNotebooks] = useState<opensolenApi.NotebookSummary[]>([]);
    const [, setMemoryStatus] = useState<opensolenApi.MemoryStatus | null>(null);

    const activeConversation =
      conversations.find((c) => c.id === activeConvId) || null;

    const stream = useChatStream({
      activeConvId,
      activeConversation,
      activeNotebookId: null,
      selectedModelId: 'auto',
      selectedAssistant: 'auto',
      deepThink: false,
      agentMode: true,
      escalate: true,
      attachedSourceIds: [],
      searchAllDocs: false,
      input,
      setInput,
      setConversations,
      setActiveConvId,
      setNotebooks,
      setMemoryStatus,
      showToast,
    });

    return { stream, conversations, activeConvId, input };
  });
  return { result, showToast };
}

describe('useChatStream', () => {
  it('handles SSE conversation, meta, plan_update, tool_approval_required, delta, and done events', async () => {
    vi.spyOn(opensolenApi, 'streamChat').mockImplementation(async (params, callbacks) => {
      expect(params.escalate).toBe(true);
      expect(params.agent_mode).toBe(true);
      callbacks.onConversation?.({ conversation_id: 'conv-real', user_message_id: 10 });
      callbacks.onMeta?.({
        routed_via: 'gemini/gemini-2.5-pro',
        mode: 'coding',
        auto_mode: true,
        escalated: true,
      });
      callbacks.onPlanUpdate?.({
        steps: [{ id: '1', title: 'Write tests', status: 'completed' }],
      });
      callbacks.onToolApprovalRequired?.({
        approval_id: 'apr-9',
        tool_call_id: 'tc-9',
        server_id: 'fs',
        tool_name: 'write_file',
        display_name: 'fs / write_file',
        arguments: { path: 'a.txt' },
        reason: 'Write requires approval',
      });
      callbacks.onDelta?.({ content: 'All done!' });
      callbacks.onDone?.({
        conversation_id: 'conv-real',
        message_id: 11,
        routed_via: 'gemini/gemini-2.5-pro',
        mode: 'coding',
        auto_mode: true,
        stopped: false,
      });
    });

    const { result } = setupStreamHook();

    await act(async () => {
      await result.current.stream.handleSendMessage();
    });

    expect(result.current.stream.isGenerating).toBe(false);
    expect(result.current.activeConvId).toBe('conv-real');
    const conv = result.current.conversations[0];
    expect(conv.messages).toHaveLength(2);
    expect(conv.messages[1].content).toBe('All done!');
    expect(conv.messages[1].routedVia).toBe('gemini/gemini-2.5-pro');
    expect(conv.messages[1].escalated).toBe(true);
    expect(conv.messages[1].planSteps?.[0].title).toBe('Write tests');
  });

  it('aborts cleanly on Stop and resets generating state on stream error', async () => {
    vi.spyOn(opensolenApi, 'stopGeneration').mockResolvedValue(undefined);
    let capturedSignal: AbortSignal | undefined;

    vi.spyOn(opensolenApi, 'streamChat').mockImplementation(
      (_params, _callbacks, signal) =>
        new Promise((_resolve, reject) => {
          capturedSignal = signal;
          signal?.addEventListener('abort', () => {
            const err = new Error('Aborted');
            err.name = 'AbortError';
            reject(err);
          });
        })
    );

    const { result } = setupStreamHook();

    let sendPromise: Promise<void> | undefined;
    act(() => {
      sendPromise = result.current.stream.handleSendMessage();
    });

    expect(result.current.stream.isGenerating).toBe(true);

    await act(async () => {
      await result.current.stream.handleStopGenerating();
      await sendPromise;
    });

    expect(capturedSignal?.aborted).toBe(true);
    expect(result.current.stream.isGenerating).toBe(false);
    expect(result.current.stream.pendingApproval).toBeNull();
  });
});
