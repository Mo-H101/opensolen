import React, { useState } from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { ChatHeader } from '../ChatHeader';
import { MessageBubble } from '../MessageBubble';
import { ResearchPlanCard } from '../ResearchPlanCard';
import { useChatStream } from '../../hooks/useChatStream';
import type { UIConversation } from '../../types/chat';
import type { ModelItem, ResearchPlan, ResearchProgressEvent, ResearchReport } from '../../api/opensolen';

vi.mock('../../api/opensolen', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/opensolen')>();
  return {
    ...actual,
    checkAllProvidersAvailability: vi.fn().mockResolvedValue({ ok: true }),
    resetAllProviderCooldowns: vi.fn().mockResolvedValue({ ok: true }),
    streamExecuteResearchPlan: vi.fn(),
  };
});

import { streamExecuteResearchPlan } from '../../api/opensolen';

describe('Pass 3.1 Smoke-Test Hotfixes', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
  });

  it('Fix 1: MessageBubble renders Check Availability & Retry on upstream exhaustion and timeout errors', () => {
    const onRegenerate = vi.fn();
    const { rerender } = render(
      <MessageBubble
        msg={{
          id: 'err-exhaust',
          role: 'assistant',
          model: 'Auto Router',
          content: 'All attempted AI providers returned temporary errors — try again or switch models.',
          reasoning: null,
          timestamp: '10:00 AM',
          feedback: null,
          isError: true,
        }}
        idx={1}
        isDark={true}
        isLastStreaming={false}
        isGenerating={false}
        agentMode={false}
        deepThink={false}
        pendingApproval={null}
        copiedMsgId={null}
        editingMsgId={null}
        editingMsgDraft=""
        onEditingDraftChange={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onSubmitEdit={() => {}}
        onCopy={() => {}}
        onRegenerate={onRegenerate}
        onFeedback={() => {}}
        onApprovalDecision={async () => {}}
      />
    );

    expect(screen.getByTestId('rate-limit-recovery-banner')).toBeTruthy();
    expect(screen.getByTestId('check-availability-retry-btn')).toBeTruthy();

    rerender(
      <MessageBubble
        msg={{
          id: 'err-timeout',
          role: 'assistant',
          model: 'Auto Router',
          content: 'Model Router timed out waiting for first token (60s).',
          reasoning: null,
          timestamp: '10:01 AM',
          feedback: null,
          isError: true,
        }}
        idx={1}
        isDark={true}
        isLastStreaming={false}
        isGenerating={false}
        agentMode={false}
        deepThink={false}
        pendingApproval={null}
        copiedMsgId={null}
        editingMsgId={null}
        editingMsgDraft=""
        onEditingDraftChange={() => {}}
        onStartEdit={() => {}}
        onCancelEdit={() => {}}
        onSubmitEdit={() => {}}
        onCopy={() => {}}
        onRegenerate={onRegenerate}
        onFeedback={() => {}}
        onApprovalDecision={async () => {}}
      />
    );

    expect(screen.getByTestId('check-availability-retry-btn')).toBeTruthy();
  });

  it('Fix 2: handleStartResearchPlan mounts live assistant progress message immediately without refresh and syncs Plan Card count', async () => {
    const sampleUrl = ['http:', '', '127.0.0.1', 'hyper-router'].join('/');
    const plan: ResearchPlan = {
      plan_id: 'plan-live-1',
      original_prompt: 'Analyze Hyper Router architecture',
      title: 'Hyper Router Analysis',
      overview: 'Deep dive into Hyper Router architecture.',
      steps: [{ id: 'step-1', title: 'Architecture', queries: ['acme/hyper-router architecture'] }],
      budget: {
        tier: 'comprehensive',
        label: 'Comprehensive',
        reason: '3 active providers',
        has_dedicated_search: true,
        max_waves: 2,
        queries_per_wave: 4,
        target_sources: 40,
        max_synthesis_sources: 12,
        max_output_sections: 5,
        active_providers_count: 3,
      },
      status: 'awaiting_approval',
    };

    const mockProgress: ResearchProgressEvent = {
      stage: 'searching',
      wave: 1,
      max_waves: 2,
      message: 'Wave 1/2: Gathering broad landscape · 18 sources scanned…',
      queries: ['acme/hyper-router architecture', 'acme/hyper-router benchmarks'],
      sources: [
        { index: 1, title: 'Hyper Router Repo', domain: '127.0.0.1', url: sampleUrl },
      ],
      source_count: 18,
      scanned_count: 18,
    };

    const mockReport: ResearchReport = {
      title: 'Hyper Router Analysis',
      summary: 'Completed analysis across 18 sources.',
      markdown: '# Hyper Router Analysis\n\nDetailed findings [1].',
      used_sources: [
        { index: 1, title: 'Hyper Router Repo', domain: '127.0.0.1', url: sampleUrl },
      ],
      browsed_sources: [],
      headings: [],
      total_scanned: 18,
    };

    vi.mocked(streamExecuteResearchPlan).mockImplementation(async (_payload, callbacks) => {
      callbacks.onResearchProgress?.(mockProgress);
      callbacks.onResearchReport?.(mockReport);
    });

    const Harness: React.FC = () => {
      const [conversations, setConversations] = useState<UIConversation[]>([
        {
          id: 'conv-1',
          title: 'Deep Research',
          group: 'Today',
          assistant: 'research',
          loaded: true,
          notebookId: null,
          updatedAt: 'Now',
          messages: [
            {
              id: 'm-plan',
              dbId: 42,
              role: 'assistant',
              model: 'OpenSolen',
              content: plan.overview,
              reasoning: null,
              timestamp: '10:00 AM',
              feedback: null,
              researchPlan: plan,
            },
          ],
        },
      ]);

      const activeConversation = conversations[0];
      const { handleStartResearchPlan, isGenerating } = useChatStream({
        activeConvId: activeConversation.id,
        activeConversation,
        activeNotebookId: null,
        selectedModelId: 'auto',
        selectedAssistant: 'research',
        deepThink: false,
        agentMode: false,
        deepResearch: true,
        escalate: false,
        attachedSourceIds: [],
        searchAllDocs: false,
        input: '',
        setInput: () => {},
        setConversations,
        setActiveConvId: () => {},
        setNotebooks: () => {},
        setMemoryStatus: () => {},
        showToast: () => {},
      });

      return (
        <div>
          <span data-testid="msg-count">{activeConversation.messages.length}</span>
          {activeConversation.messages.map((m, i) => (
            <div key={m.id} data-testid={`msg-slot-${i}`}>
              {m.researchPlan && (
                <ResearchPlanCard
                  plan={m.researchPlan}
                  messageDbId={m.dbId}
                  progress={m.researchProgress}
                  isGenerating={isGenerating}
                  onStartResearch={(p) => void handleStartResearchPlan(p)}
                />
              )}
              {!m.researchPlan && m.researchProgress && (
                <div data-testid="live-progress-mounted">
                  <span>{m.researchProgress.queries.join(' | ')}</span>
                  <span>{m.researchProgress.source_count} sources</span>
                </div>
              )}
              {m.researchReport && (
                <div data-testid="live-report-mounted">{m.researchReport.title}</div>
              )}
            </div>
          ))}
        </div>
      );
    };

    render(<Harness />);
    expect(screen.getByTestId('msg-count').textContent).toBe('1');

    fireEvent.click(screen.getByTestId('start-research-btn'));

    await waitFor(() => {
      expect(screen.getByTestId('msg-count').textContent).toBe('2');
      expect(screen.getByTestId('live-progress-mounted')).toBeTruthy();
      expect(screen.getByTestId('live-progress-mounted').textContent).toContain('acme/hyper-router architecture');
      expect(screen.getByTestId('live-progress-mounted').textContent).toContain('18 sources');
      expect(screen.getByTestId('live-report-mounted').textContent).toBe('Hyper Router Analysis');
    });
  });

  it('Fix 3: ChatHeader restricts AUTO ROUTING strictly to virtual routing targets and hides concrete Auto Router entries', () => {
    const models: ModelItem[] = [
      { id: 'auto', name: 'Auto Router', owned_by: 'OpenSolen Auto Router', platform: 'auto', provider: 'auto', provider_label: 'Auto Router', execution_status: 'ready' },
      { id: 'opus', name: 'Opus Slot', owned_by: 'OpenSolen Auto Router', platform: 'auto', provider: 'auto', provider_label: 'Auto Router', execution_status: 'ready' },
      { id: 'fusion', name: 'Fusion', owned_by: 'OpenSolen Auto Router', platform: 'auto', provider: 'auto', provider_label: 'Auto Router', execution_status: 'ready' },
      { id: 'kimi-k2.5', name: 'Kimi K2.5', owned_by: 'Auto Router', platform: 'auto', provider: 'auto', provider_label: 'Auto Router', execution_status: 'ready' },
      { id: 'llama-3.3-70b', name: 'Llama 3.3 70B', owned_by: 'Model Router', platform: 'auto', provider: 'auto', execution_status: 'ready' },
      { id: 'groq/llama-3.3-70b-versatile', name: 'Llama 3.3 70B Versatile', owned_by: 'Groq', platform: 'groq', provider: 'groq', provider_label: 'Groq', execution_status: 'ready' },
      { id: 'google/gemini-3.1-pro', name: 'Gemini 3.1 Pro', owned_by: 'Google AI Studio', platform: 'google', provider: 'google', provider_label: 'Google AI Studio', execution_status: 'ready' },
    ];

    render(
      <ChatHeader
        isDark={true}
        sidebarOpen={true}
        onOpenSidebar={() => {}}
        onOpenMobileDrawer={() => {}}
        models={models}
        selectedModelId="auto"
        onSelectModel={() => {}}
        escalate={false}
        onToggleEscalate={() => {}}
        activeConversation={null}
        currentNotebook={null}
        onEditNotebook={() => {}}
        onExportChat={() => {}}
        onExportNotebook={() => {}}
        onOpenCommandPalette={() => {}}
        onNewChat={() => {}}
      />
    );

    fireEvent.click(screen.getByRole('button', { name: /Model selector/i }));

    expect(screen.getByText('Auto Routing')).toBeTruthy();
    expect(screen.getByText('Opus Slot')).toBeTruthy();
    expect(screen.getByText('Fusion')).toBeTruthy();
    expect(screen.getByText('Llama 3.3 70B Versatile')).toBeTruthy();
    expect(screen.getByText('Gemini 3.1 Pro')).toBeTruthy();

    // Concrete models with platform='auto' / Provider: Auto Router must NOT render
    expect(screen.queryByText('Kimi K2.5')).toBeNull();
    expect(screen.queryByTestId('model-origin-badge-kimi-k2.5')).toBeNull();
    expect(screen.queryByTestId('model-origin-badge-llama-3.3-70b')).toBeNull();
  });
});
