import React, { useState } from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act, renderHook } from '@testing-library/react';
import { ToolActivityPills } from '../ToolActivityPills';
import { useChatStream } from '../../hooks/useChatStream';
import { UIConversation } from '../../types/chat';

describe('ToolActivityPills Diagnostics & Regenerate 404 Fallback', () => {
  const origFetch = globalThis.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    globalThis.fetch = origFetch;
  });

  it('expands and collapses tool arguments and exact error details when clicking a pill', () => {
    render(
      <ToolActivityPills
        isDark
        activities={[
          {
            id: 'call-1',
            name: 'playwright__browser_take_screenshot',
            arguments: { fullPage: true },
            argsPreview: '{"fullPage": true}',
            status: 'error',
            summary: 'Screenshot failed',
            errorMessage: 'Error: Invalid selector parameter',
          },
        ]}
      />
    );

    const pill = screen.getByRole('button', { name: /browser: take screenshot/i });
    expect(pill).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText(/Error: Invalid selector parameter/i)).not.toBeInTheDocument();

    fireEvent.click(pill);
    expect(pill).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Failed')).toBeInTheDocument();
    expect(screen.getByText('{"fullPage": true}')).toBeInTheDocument();
    expect(screen.getByText('Error: Invalid selector parameter')).toBeInTheDocument();

    fireEvent.click(pill);
    expect(pill).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText(/Error: Invalid selector parameter/i)).not.toBeInTheDocument();
  });

  it('retries cleanly via /api/chat/stream when regenerating an unsaved error bubble', async () => {
    const encoder = new TextEncoder();
    const ssePayload = [
      'event: conversation\ndata: {"conversation_id":"conv-1","user_message_id":11}\n\n',
      'event: delta\ndata: {"content":"Recovered response"}\n\n',
      'event: done\ndata: {"conversation_id":"conv-1","message_id":12,"routed_via":"auto","stopped":false}\n\n',
    ].join('');

    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      body: new ReadableStream({
        start(controller) {
          controller.enqueue(encoder.encode(ssePayload));
          controller.close();
        },
      }),
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const initialConv: UIConversation = {
      id: 'conv-1',
      title: 'Test',
      group: 'Today',
      updatedAt: '10:00 AM',
      assistant: 'auto',
      loaded: true,
      messages: [
        {
          id: 'u-1',
          dbId: 10,
          role: 'user',
          content: 'Retry me please',
          timestamp: '10:00 AM',
        },
        {
          id: 'a-err',
          role: 'assistant',
          content: 'Could not reach Model Router: timeout',
          isError: true,
          timestamp: '10:00 AM',
        },
      ],
    };

    const showToast = vi.fn();
    const { result } = renderHook(() => {
      const [conversations, setConversations] = useState<UIConversation[]>([initialConv]);
      const [activeConvId, setActiveConvId] = useState<string | null>('conv-1');
      const [input, setInput] = useState('');
      const stream = useChatStream({
        activeConvId,
        activeConversation: conversations[0] || null,
        activeNotebookId: null,
        selectedModelId: 'auto',
        selectedAssistant: 'auto',
        deepThink: false,
        agentMode: false,
        escalate: false,
        attachedSourceIds: [],
        searchAllDocs: false,
        input,
        setInput,
        setConversations,
        setActiveConvId,
        setNotebooks: vi.fn(),
        setMemoryStatus: vi.fn(),
        showToast,
      });
      return { conversations, ...stream };
    });

    await act(async () => {
      await result.current.handleRegenerate(1);
    });

    await waitFor(() => {
      expect(result.current.isGenerating).toBe(false);
    });

    // Must call /api/chat/stream, NEVER /api/chat/regenerate (which would 404 on unsaved error bubble)
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/chat/stream',
      expect.objectContaining({ method: 'POST' })
    );
    expect(fetchMock).not.toHaveBeenCalledWith(
      '/api/chat/regenerate',
      expect.anything()
    );
    expect(showToast).not.toHaveBeenCalledWith(expect.stringMatching(/404/i));

    const msgs = result.current.conversations[0].messages;
    expect(msgs.some((m) => m.id === 'a-err')).toBe(false);
    expect(msgs[msgs.length - 1].content).toBe('Recovered response');
  });
});
