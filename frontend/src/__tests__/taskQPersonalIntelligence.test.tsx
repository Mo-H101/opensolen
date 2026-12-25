import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryDrawer } from '../components/MemoryDrawer';
import { MessageBubble } from '../components/MessageBubble';
import { Composer } from '../components/Composer';
import * as api from '../api/opensolen';
import type { UIMessage } from '../types/chat';

vi.mock('../api/opensolen', async () => {
  const actual = await vi.importActual<typeof import('../api/opensolen')>('../api/opensolen');
  return {
    ...actual,
    fetchPersonalMemories: vi.fn(),
    createPersonalFact: vi.fn(),
    updatePersonalFact: vi.fn(),
    deletePersonalFact: vi.fn(),
    approvePersonalDirective: vi.fn(),
    dismissPersonalDirective: vi.fn(),
    deletePersonalDirective: vi.fn(),
    resetPersonaDirectives: vi.fn(),
    restorePersonalSnapshot: vi.fn(),
    clearAllPersonalMemories: vi.fn(),
    patchSettings: vi.fn(),
    fetchMemoryNotes: vi.fn(),
    resolveApiUrl: (u: string) => u,
  };
});

describe('Task Q — Personal Intelligence & Transparent Memory UX', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchMemoryNotes).mockResolvedValue([]);
    vi.mocked(api.patchSettings).mockResolvedValue({
      saved: true,
      restart_required: false,
      restart_reasons: [],
      settings: {} as api.PatchSettingsResponse['settings'],
    });
  });

  it('MemoryDrawer renders Cross-Chat Memory & Personal Intelligence toggles, Facts add/pin/delete, Pending Suggestions, and Paused banner', async () => {
    const initialFact: api.PersonalMemoryFact = {
      id: 'fact_1',
      category: 'environment',
      entity_key: 'dev_os',
      statement: 'User runs Windows 11 with PowerShell 5.1.',
      scope: 'global',
      provenance: 'user_declared',
      trust_tier: 2,
      confidence: 1.0,
      is_pinned: false,
      importance: 0.7,
      reinforcement_count: 1,
      status: 'active',
      created_at: '2026-12-25T10:00:00Z',
      last_confirmed_at: '2026-12-25T10:00:00Z',
    };
    const pendingDir: api.PersonalDirective = {
      id: 'dir_pending_1',
      target_persona: 'code_architect',
      dimension: 'code_style',
      rule: 'Prefer minimal targeted diffs.',
      signal_type: 'user_correction',
      provenance: 'user_inferred',
      confidence: 0.88,
      reinforcement_count: 1,
      status: 'pending_approval',
      created_at: '2026-12-25T10:00:00Z',
      last_confirmed_at: '2026-12-25T10:00:00Z',
    };

    vi.mocked(api.fetchPersonalMemories).mockResolvedValue({
      facts: [initialFact],
      directives: [],
      pending_directives: [pendingDir],
      snapshots: [],
      settings: {
        cross_chat_memory_enabled: true,
        personal_intelligence_enabled: true,
        memory_workspace_strict: false,
      },
    });
    vi.mocked(api.createPersonalFact).mockResolvedValue({
      ...initialFact,
      id: 'fact_2',
      statement: 'User prefers pytest.',
    });
    vi.mocked(api.updatePersonalFact).mockResolvedValue({
      ...initialFact,
      is_pinned: true,
    });
    vi.mocked(api.deletePersonalFact).mockResolvedValue(undefined);
    vi.mocked(api.approvePersonalDirective).mockResolvedValue({
      ...pendingDir,
      status: 'active',
      provenance: 'user_declared',
    });

    const onToast = vi.fn();
    render(
      <MemoryDrawer
        isOpen={true}
        onClose={vi.fn()}
        isDark={true}
        memoryStatus={{ connected: true, url: 'native://memory_engine', tool_count: 4, note_count: 0 }}
        onStatusChange={vi.fn()}
        onToast={onToast}
      />
    );

    // Wait for initial fact to load
    expect(await screen.findByText('User runs Windows 11 with PowerShell 5.1.')).toBeTruthy();

    // Pause Cross-Chat Memory -> shows exact Paused banner copy
    const pauseToggle = screen.getByRole('switch', { name: 'Toggle Cross-Chat Memory' });
    fireEvent.click(pauseToggle);
    expect(
      await screen.findByText('Paused — saved memories are kept but unused')
    ).toBeTruthy();

    // Add a fact manually
    fireEvent.click(screen.getByRole('button', { name: /Add Fact/i }));
    fireEvent.change(screen.getByLabelText('New personal fact statement'), {
      target: { value: 'User prefers pytest.' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Save Fact' }));
    expect(await screen.findByText('User prefers pytest.')).toBeTruthy();

    // Pin the original fact
    const pinButtons = screen.getAllByRole('button', { name: 'Pin fact' });
    fireEvent.click(pinButtons[0]);
    await waitFor(() => {
      expect(api.updatePersonalFact).toHaveBeenCalled();
    });

    // Delete a fact
    const delButtons = screen.getAllByRole('button', { name: 'Delete fact' });
    fireEvent.click(delButtons[0]);
    await waitFor(() => {
      expect(api.deletePersonalFact).toHaveBeenCalled();
    });

    // Switch to Personal Intelligence tab and approve Pending Suggestion
    fireEvent.click(screen.getByRole('tab', { name: /Personal Intelligence/i }));
    expect(await screen.findByText('Prefer minimal targeted diffs.')).toBeTruthy();
    expect(screen.getByRole('switch', { name: 'Toggle Personal Intelligence' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: 'Approve' }));
    await waitFor(() => {
      expect(api.approvePersonalDirective).toHaveBeenCalledWith('dir_pending_1');
    });
  });

  it('MessageBubble renders N memories applied attribution popover with Not relevant here and Forget actions', async () => {
    const onForget = vi.fn();
    const onSuppress = vi.fn();
    const assistantMsg: UIMessage = {
      id: 'asst-1',
      role: 'assistant',
      content: 'Here is your PowerShell 5.1 script.',
      timestamp: '10:30 AM',
      appliedMemories: [
        {
          id: 'fact_win',
          kind: 'fact',
          statement: 'User runs Windows 11 with PowerShell 5.1.',
          provenance: 'user_declared',
          confirmed_date: '2026-12-25',
        },
        {
          id: 'dir_concise',
          kind: 'directive',
          statement: 'Keep replies concise.',
          provenance: 'user_inferred',
          confirmed_date: '2026-12-25',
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
        isLatestAssistant={true}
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
        onForgetMemory={onForget}
        onSuppressMemory={onSuppress}
      />
    );

    const pill = screen.getByTestId('memories-applied-pill');
    expect(pill.textContent).toContain('2 memories applied');

    fireEvent.click(pill);
    expect(await screen.findByText('User runs Windows 11 with PowerShell 5.1.')).toBeTruthy();

    const notRelevantBtns = screen.getAllByRole('button', { name: 'Not relevant here' });
    fireEvent.click(notRelevantBtns[0]);
    expect(onSuppress).toHaveBeenCalledWith('fact_win');

    const forgetBtns = screen.getAllByRole('button', { name: 'Forget' });
    fireEvent.click(forgetBtns[1]);
    expect(onForget).toHaveBeenCalledWith('dir_concise', 'directive');
  });

  it('Composer Incognito toggle locks cleanly for incognito chats after first message', async () => {
    const onToggleIncognito = vi.fn();
    const textareaRef = React.createRef<HTMLTextAreaElement>();

    const { rerender } = render(
      <Composer
        isDark={true}
        input=""
        onInputChange={vi.fn()}
        textareaRef={textareaRef}
        isGenerating={false}
        uploadingKnowledge={false}
        agentMode={false}
        onToggleAgentMode={vi.fn()}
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
        incognito={false}
        incognitoLocked={false}
        onToggleIncognito={onToggleIncognito}
      />
    );

    // Open '+' menu and toggle Incognito on
    fireEvent.click(screen.getByRole('button', { name: 'Open composer options' }));
    const incogOpt = await screen.findByTestId('composer-incognito-option');
    expect((incogOpt as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(incogOpt);
    expect(onToggleIncognito).toHaveBeenCalledTimes(1);

    // Re-render locked after first message is sent
    rerender(
      <Composer
        isDark={true}
        input=""
        onInputChange={vi.fn()}
        textareaRef={textareaRef}
        isGenerating={false}
        uploadingKnowledge={false}
        agentMode={false}
        onToggleAgentMode={vi.fn()}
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
        incognito={true}
        incognitoLocked={true}
        onToggleIncognito={onToggleIncognito}
      />
    );

    expect(screen.getByTestId('composer-incognito-chip')).toBeTruthy();
    const lockedOpt = screen.getByTestId('composer-incognito-option') as HTMLButtonElement;
    expect(lockedOpt.disabled).toBe(true);
    expect(lockedOpt.textContent).toContain('Locked after first message');
  });
});
