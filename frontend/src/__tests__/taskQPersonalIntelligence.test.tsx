import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { MemoryDrawer } from '../components/MemoryDrawer';
import { MessageBubble } from '../components/MessageBubble';
import { Composer } from '../components/Composer';
import { SettingsView } from '../components/SettingsView';
import * as api from '../api/opensolen';
import type { UIMessage } from '../types/chat';

vi.mock('../api/opensolen', async () => {
  const actual = await vi.importActual<typeof import('../api/opensolen')>('../api/opensolen');
  return {
    ...actual,
    fetchPersonalMemories: vi.fn(),
    clearAllPersonalMemories: vi.fn(),
    patchSettings: vi.fn(),
    getSettings: vi.fn(),
    getVaultStatus: vi.fn(),
    fetchRemoteAccessInfo: vi.fn(),
    fetchMemoryNotes: vi.fn(),
    fetchMemoryNote: vi.fn(),
    resolveApiUrl: (u: string) => u,
  };
});

describe('Task Q / Task Y — Ambient Cross-Chat Memory, Clean Chat UI & Privacy Controls', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.fetchMemoryNotes).mockResolvedValue([
      {
        path: 'projects/opensolen.md',
        title: 'OpenSolen Notes',
        updated_at: '2026-12-25T10:00:00Z',
        size: 120,
      },
    ]);
    vi.mocked(api.fetchMemoryNote).mockResolvedValue({
      path: 'projects/opensolen.md',
      title: 'OpenSolen Notes',
      content: '# OpenSolen Notes\n\nLocal-first assistant.',
      updated_at: '2026-12-25T10:00:00Z',
      size: 40,
    });
    vi.mocked(api.patchSettings).mockResolvedValue({
      saved: true,
      restart_required: false,
      restart_reasons: [],
      settings: {
        privacy: {
          cross_chat_memory_enabled: false,
          personal_intelligence_enabled: true,
          memory_workspace_strict: false,
        },
      } as unknown as api.PatchSettingsResponse['settings'],
    });
    vi.mocked(api.clearAllPersonalMemories).mockResolvedValue({
      cleared: true,
      deleted_facts: 3,
      deleted_directives: 1,
    });
  });

  it('MemoryDrawer focuses cleanly on Markdown Notes + compact Active/Paused status without exposing raw facts or approval lists', async () => {
    vi.mocked(api.fetchPersonalMemories).mockResolvedValue({
      facts: [
        {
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
        },
      ],
      directives: [],
      pending_directives: [
        {
          id: 'dir_pending_1',
          target_persona: 'code_architect',
          dimension: 'code_style',
          rule: 'Prefer minimal targeted diffs.',
          signal_type: 'user_correction',
          provenance: 'user_inferred',
          confidence: 0.8,
          reinforcement_count: 1,
          status: 'observing',
          created_at: '2026-12-25T10:00:00Z',
          last_confirmed_at: '2026-12-25T10:00:00Z',
        },
      ],
      snapshots: [],
      settings: {
        cross_chat_memory_enabled: true,
        personal_intelligence_enabled: true,
        memory_workspace_strict: false,
      },
    });

    const onOpenPrivacySettings = vi.fn();
    render(
      <MemoryDrawer
        isOpen={true}
        onClose={vi.fn()}
        isDark={true}
        memoryStatus={{ connected: true, url: 'native://memory_engine', tool_count: 4, note_count: 1 }}
        onStatusChange={vi.fn()}
        onToast={vi.fn()}
        onOpenPrivacySettings={onOpenPrivacySettings}
      />
    );

    // Shows Markdown Notes & quiet Adaptive Memory status bar
    expect(await screen.findByText('OpenSolen Notes')).toBeTruthy();
    expect(screen.getByTestId('adaptive-memory-status-badge').textContent).toContain('Active');

    // Quick link to Settings -> Privacy works
    fireEvent.click(screen.getByTestId('memory-drawer-privacy-link'));
    expect(onOpenPrivacySettings).toHaveBeenCalledTimes(1);

    // Raw internal facts and manual approval lists must NOT be exposed in MemoryDrawer
    expect(screen.queryByText('User runs Windows 11 with PowerShell 5.1.')).toBeNull();
    expect(screen.queryByText('Prefer minimal targeted diffs.')).toBeNull();
    expect(screen.queryByRole('tab', { name: /Facts/i })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull();
  });

  it('MessageBubble keeps chat clutter-free without Memory +1 or N memories applied pills', () => {
    const userMsg: UIMessage = {
      id: 'user-1',
      role: 'user',
      content: 'Hi, my name is Alex and I use Windows 11.',
      timestamp: '10:29 AM',
      capturedMemories: {
        captured_facts: [
          {
            id: 'fact_name',
            category: 'identity',
            entity_key: 'user.name',
            statement: "User's name is Alex.",
            scope: 'global',
            provenance: 'user_declared',
            trust_tier: 2,
            confidence: 0.95,
            is_pinned: true,
            importance: 0.9,
            reinforcement_count: 1,
            status: 'active',
            created_at: '2026-12-25T10:00:00Z',
            last_confirmed_at: '2026-12-25T10:00:00Z',
          },
        ],
        pending_directives: [],
        active_directives: [],
      },
    };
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
      ],
    };

    const { rerender } = render(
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
    expect(screen.queryByTestId('memory-captured-pill')).toBeNull();
    expect(screen.queryByText(/Memory \+1/i)).toBeNull();

    rerender(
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
      />
    );
    expect(screen.queryByTestId('memories-applied-pill')).toBeNull();
    expect(screen.queryByText(/memories applied/i)).toBeNull();
  });

  it('SettingsView Privacy tab provides Cross-Chat Memory, Personal Intelligence, Workspace-Strict toggles and Clear Learned Memory button', async () => {
    vi.mocked(api.getSettings).mockResolvedValue({
      general: {
        theme: 'dark',
        palette: 'atelier-clay',
        density: 'comfortable',
        language: 'auto',
        workspace_dir: '',
        onboarding_completed: true,
        onboarding_path: 'local',
      },
      privacy: {
        cross_chat_memory_enabled: true,
        personal_intelligence_enabled: true,
        memory_workspace_strict: false,
        remote_access_enabled: false,
      },
      secrets: {},
    } as unknown as api.PatchSettingsResponse['settings']);
    vi.mocked(api.getVaultStatus).mockResolvedValue({
      backend: 'dpapi',
      unlocked: true,
      secret_count: 0,
      has_legacy_env_keys: false,
    } as unknown as api.VaultStatusResponse);
    vi.mocked(api.fetchRemoteAccessInfo).mockResolvedValue({
      passphrase_configured: false,
      tailscale: { installed: false, serve_active: false },
      lan: { url: null },
    } as unknown as api.RemoteAccessNetworkInfo);

    const onToast = vi.fn();
    render(
      <SettingsView
        isOpen={true}
        initialTab="privacy"
        onClose={vi.fn()}
        theme="dark"
        palette="atelier-clay"
        density="comfortable"
        onSetTheme={vi.fn()}
        onSetPalette={vi.fn()}
        onSetDensity={vi.fn()}
        simplifyChatControls={false}
        onSetSimplifyChatControls={vi.fn()}
        developerMode={false}
        onSetDeveloperMode={vi.fn()}
        rtlMode="auto"
        onSetRtlMode={vi.fn()}
        models={[{ id: 'auto', owned_by: 'Model Router' }]}
        selectedModelId="auto"
        onSelectModel={vi.fn()}
        toolServers={[]}
        ttsRate={1}
        onSetTTSRate={vi.fn()}
        onToast={onToast}
      />
    );

    expect(await screen.findByRole('switch', { name: 'Cross-Chat Memory' })).toBeTruthy();
    expect(screen.getByRole('switch', { name: 'Personal Intelligence' })).toBeTruthy();
    expect(screen.getByRole('switch', { name: 'Workspace-Strict Memory' })).toBeTruthy();

    // Clear Learned Memory button with confirmation calls DELETE /api/memories/personal
    fireEvent.click(screen.getByTestId('clear-learned-memory-btn'));
    const confirmBtn = await screen.findByTestId('confirm-clear-learned-memory-btn');
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(api.clearAllPersonalMemories).toHaveBeenCalledTimes(1);
      expect(onToast).toHaveBeenCalledWith('Cleared all learned memory');
    });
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
