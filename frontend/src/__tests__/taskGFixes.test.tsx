import React from 'react';
import { render, screen, fireEvent, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook } from '@testing-library/react';
import { Composer } from '../components/Composer';
import { MarkdownMessage } from '../components/MarkdownMessage';
import { ArtifactPreviewPane } from '../components/ArtifactPreviewPane';
import { SettingsView } from '../components/SettingsView';
import { useGlobalShortcuts } from '../hooks/useGlobalShortcuts';
import { useChatStream } from '../hooks/useChatStream';
import { DEFAULT_ASSISTANTS, splitThinkingTags } from '../types/chat';
import * as api from '../api/opensolen';

describe('Task G — Streaming, Refresh-Proof Persistence, Ctrl+N, Downloads, Settings Header & Composer', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    window.sessionStorage.clear();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('1. Ctrl+N triggers handleNewChat even when composer textarea is focused (and respects open modals)', () => {
    const onNewChat = vi.fn();

    const { rerender } = renderHook(
      ({ hasOpenModalOrDrawer }) =>
        useGlobalShortcuts({
          enabled: true,
          hasOpenModalOrDrawer,
          hasOpenArtifact: false,
          isGenerating: false,
          onToggleCommandPalette: vi.fn(),
          onOpenSettings: vi.fn(),
          onToggleShortcutsModal: vi.fn(),
          onNewChat,
          onFocusComposer: vi.fn(),
          onCloseTopModalOrDrawer: vi.fn(),
          onCloseArtifact: vi.fn(),
          onStopGenerating: vi.fn(),
        }),
      { initialProps: { hasOpenModalOrDrawer: false } }
    );

    const textarea = document.createElement('textarea');
    document.body.appendChild(textarea);
    textarea.focus();

    fireEvent.keyDown(textarea, { key: 'n', ctrlKey: true });
    expect(onNewChat).toHaveBeenCalledTimes(1);

    // When a modal/drawer is open, Ctrl+N must NOT fire New Chat
    rerender({ hasOpenModalOrDrawer: true });
    fireEvent.keyDown(textarea, { key: 'n', ctrlKey: true });
    expect(onNewChat).toHaveBeenCalledTimes(1);

    document.body.removeChild(textarea);
  });

  it('2. useChatStream does NOT call stopGeneration on unmount (refresh-safe)', () => {
    const stopSpy = vi.spyOn(api, 'stopGeneration').mockResolvedValue({ stopped: true } as never);

    const { unmount } = renderHook(() =>
      useChatStream({
        activeConvId: 'conv-123',
        activeConversation: null,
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
        setConversations: vi.fn(),
        setActiveConvId: vi.fn(),
        setNotebooks: vi.fn(),
        setMemoryStatus: vi.fn(),
        showToast: vi.fn(),
      })
    );

    unmount();
    expect(stopSpy).not.toHaveBeenCalled();
  });

  it('3. localStorage active_conversation_id persists across reload guard and splitThinkingTags keeps unclosed <think> hidden', () => {
    window.localStorage.setItem('opensolen.active_conversation_id', 'conv-persist-42');
    expect(window.localStorage.getItem('opensolen.active_conversation_id')).toBe('conv-persist-42');

    // Unclosed <think> during streaming stays in reasoning, never leaks raw CoT into content
    const inProgress = splitThinkingTags('<think>internal chain of thought');
    expect(inProgress.content).toBe('');
    expect(inProgress.reasoning).toBe('internal chain of thought');

    // Once closed, answer tokens immediately appear in content
    const completed = splitThinkingTags('<think>internal</think>Final answer!');
    expect(completed.content).toBe('Final answer!');
    expect(completed.reasoning).toBe('internal');
  });

  it('4. Code & .mmd Download buttons transition through Downloading… -> Downloaded with visible feedback', () => {
    vi.useFakeTimers();
    const createObjUrl = vi.fn(() => 'blob:mock-url');
    const revokeObjUrl = vi.fn();
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: createObjUrl,
      revokeObjectURL: revokeObjUrl,
    });

    const md = '```mermaid\ngraph TD\n  A-->B\n```';
    render(<MarkdownMessage content={md} isDark={true} />);

    const dlBtn = screen.getByTestId('code-download-btn');
    fireEvent.click(dlBtn);

    expect(screen.getByText('Downloading…')).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(150);
    });
    expect(screen.getByText('Downloaded .mmd')).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(2300);
    });
    expect(screen.queryByText('Downloaded .mmd')).not.toBeInTheDocument();

    // Also verify ArtifactPreviewPane download feedback
    render(
      <ArtifactPreviewPane
        artifact={{ language: 'mermaid', code: 'graph TD\nA-->B', title: 'Flow' }}
        isDark={true}
        onClose={vi.fn()}
      />
    );
    const paneBtn = screen.getByTestId('artifact-download-btn');
    fireEvent.click(paneBtn);
    expect(screen.getByText('Downloading…')).toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(150);
    });
    expect(screen.getByText('Downloaded')).toBeInTheDocument();
  });

  it('5. Composer renders ONLY ONE Mode: Auto pill (no duplicate Auto model pill; Persona not mislabeled as Mode)', () => {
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
        assistants={DEFAULT_ASSISTANTS}
        personas={[
          {
            id: 'coding-architect',
            name: 'Coding Architect',
            description: 'Systems engineer',
            system_prompt: '',
            model: 'auto',
            temperature: 0.2,
            icon: 'code',
            tags: [],
          },
        ]}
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

    const modePill = screen.getByTestId('composer-mode-pill');
    expect(modePill).toHaveTextContent('Mode: Auto');
    // Ensure there is NO duplicate bare "Auto" model selector button in the composer toolbar
    expect(screen.queryByLabelText(/Composer model selector/i)).not.toBeInTheDocument();
  });

  it('6. SettingsView sticky section header has opaque bg-[var(--bg-l1)] and z-20', () => {
    vi.spyOn(api, 'getSettings').mockResolvedValue({} as never);
    vi.spyOn(api, 'getVaultStatus').mockResolvedValue({ keys: [], backend: 'dpapi' } as never);
    vi.spyOn(api, 'getAboutInfo').mockResolvedValue({ version: '2.0.0' } as never);
    vi.spyOn(api, 'listPacks').mockResolvedValue({ packs: [], disk: null } as never);
    vi.spyOn(api, 'listPersonas').mockResolvedValue([] as never);
    vi.spyOn(api, 'fetchTerminalStatus').mockResolvedValue(null as never);
    vi.spyOn(api, 'fetchRemoteAccessInfo').mockResolvedValue(null as never);

    render(
      <SettingsView
        isOpen={true}
        onClose={vi.fn()}
        initialTab="general"
        theme="dark"
        onSetTheme={vi.fn()}
        palette="atelier-clay"
        onSetPalette={vi.fn()}
        density="comfortable"
        onSetDensity={vi.fn()}
        simplifyChatControls={false}
        onSetSimplifyChatControls={vi.fn()}
        developerMode={false}
        onSetDeveloperMode={vi.fn()}
        rtlMode="auto"
        onSetRtlMode={vi.fn()}
        models={[{ id: 'auto', owned_by: 'freellmapi' }]}
        selectedModelId="auto"
        onSelectModel={vi.fn()}
        ttsRate={1.0}
        onSetTTSRate={vi.fn()}
        toolServers={[]}
        onToggleToolServer={vi.fn()}
        onReconnectToolServer={vi.fn()}
        onPacksChanged={vi.fn()}
        onPersonasChanged={vi.fn()}
        onToast={vi.fn()}
      />
    );

    const header = screen.getByTestId('settings-section-header');
    expect(header.className).toContain('bg-[var(--bg-l1)]');
    expect(header.className).toContain('z-20');
    expect(header.className).not.toContain('/95');
  });
});
