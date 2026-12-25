import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { SettingsView } from '../components/SettingsView';
import { Sidebar } from '../components/Sidebar';
import { Composer } from '../components/Composer';
import { buildNewChatGreeting } from '../App';
import * as opensolenApi from '../api/opensolen';

describe('Task T — Settings Memory Search, Personalized Greetings, 2 Latest Notebooks & Task Chip Cleanup', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('searching "memory" in SettingsView surfaces Privacy & Remote Access with Cross-Chat Memory and Personal Intelligence toggles', async () => {
    vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue({
      schema_version: 1,
      user_display_name: 'Mohammad',
      general: {
        theme: 'dark',
        density: 'comfortable',
        language: 'auto',
        user_display_name: 'Mohammad',
        workspace_dir: 'D:\\Projects\\OpenSolen',
        recent_workspace_folders: ['D:\\Projects\\OpenSolen'],
        onboarding_completed: true,
        skipped_demo: false,
        onboarding_path: 'standard',
      },
      models: {
        default_model: 'auto',
        quick_model: 'auto',
        model_routing_enabled: true,
        active_provider: 'free_router',
        ollama_base_url: 'http://127.0.0.1:11434',
        lmstudio_base_url: 'http://127.0.0.1:1234/v1',
        custom_provider_name: '',
        custom_base_url: '',
      },
      voice: {
        tts_provider: 'browser',
        tts_default_en_voice: 'en',
        tts_default_fa_voice: 'fa',
        tts_idle_ttl_seconds: 120,
        tts_auto_read: false,
      },
      packs: {
        rag_enabled: true,
        rag_top_k: 5,
        rag_max_distance: 0.5,
        playwright_enabled: false,
        pdf_direct_read_max_tokens: 12000,
      },
      connectors: {
        search_provider: 'duckduckgo',
        duckduckgo_label: 'Experimental Keyless Search',
        searxng_url: '',
        terminal_isolation_mode: 'local',
        terminal_docker_image: 'python:3.12-slim',
        terminal_docker_network: 'none',
        terminal_wsl_distro: '',
        mcp_servers_readonly: true,
      },
      privacy: {
        remote_access_enabled: false,
        opensolen_host: '127.0.0.1',
        opensolen_port: 8000,
        opensolen_tailscale_hostname: '',
        opensolen_lan_host: '',
        opensolen_auth_localhost_bypass: true,
        telemetry_enabled: false,
        catalog_sync_disabled: true,
        cross_chat_memory_enabled: true,
        personal_intelligence_enabled: true,
        memory_workspace_strict: false,
      },
      data: {
        chat_attachment_ttl_days: 30,
        memory_watcher_enabled: true,
        memory_vector_enabled: true,
        memory_auto_approve_writes: false,
        auto_backup_enabled: false,
      },
      about: {
        catalog_sync_disabled: true,
        telemetry_enabled: false,
      },
      secrets: {},
    } as opensolenApi.SettingsPayload);
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      manifest_version: 1,
      packs: [],
      disk: { free_bytes: 10000000000, used_bytes: 0 },
    } as unknown as Awaited<ReturnType<typeof opensolenApi.listPacks>>);
    vi.spyOn(opensolenApi, 'listPersonas').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'getVaultStatus').mockResolvedValue({
      initialized: true,
      keys: ['GROQ_API_KEY'],
    } as unknown as opensolenApi.VaultStatusResponse);
    vi.spyOn(opensolenApi, 'getAboutInfo').mockResolvedValue({
      version: '2.0.0',
      license: 'Apache-2.0',
      telemetry_enabled: false,
      catalog_sync_disabled: true,
    } as unknown as opensolenApi.AboutInfoResponse);

    render(
      <SettingsView
        isOpen={true}
        initialTab="general"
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
        models={[]}
        selectedModelId="auto"
        onSelectModel={vi.fn()}
        toolServers={[]}
        ttsRate={1.0}
        onSetTTSRate={vi.fn()}
      />
    );

    const searchInput = await screen.findByPlaceholderText(/search settings/i);
    fireEvent.change(searchInput, { target: { value: 'memory' } });

    await waitFor(() => {
      expect(screen.getByTestId('privacy-memory-controls-card')).toBeInTheDocument();
      expect(screen.getByRole('switch', { name: 'Cross-Chat Memory' })).toBeInTheDocument();
      expect(screen.getByRole('switch', { name: 'Personal Intelligence' })).toBeInTheDocument();
    });
  });

  it('buildNewChatGreeting personalizes with userDisplayName and omits stray punctuation when empty', () => {
    expect(buildNewChatGreeting('chat', 'Mohammad', 0, 14)).toBe('What can I help you with, Mohammad?');
    expect(buildNewChatGreeting('chat', 'Mohammad', 1, 14)).toBe('Good afternoon, Mohammad.');
    expect(buildNewChatGreeting('chat', 'Mohammad', 1, 9)).toBe('Good morning, Mohammad.');
    expect(buildNewChatGreeting('task', 'Mohammad', 0, 14)).toBe('What can I tackle for you, Mohammad?');

    const anon0 = buildNewChatGreeting('chat', '', 0, 14);
    expect(anon0).toBe('What can I help you with?');
    expect(anon0).not.toContain(',');

    const anon1 = buildNewChatGreeting('chat', '   ', 1, 14);
    expect(anon1).toBe('Where should we start?');
    expect(anon1).not.toContain(',');

    expect(buildNewChatGreeting('task', '', 0, 14)).toBe('What can I tackle for you?');
  });

  it('Sidebar renders + New notebook, then at most 2 latest notebooks sorted by recency, then All notebooks', () => {
    const notebooks: opensolenApi.NotebookSummary[] = [
      { id: 1, name: 'Oldest NB', slug: 'oldest-nb', description: '', instructions: '', created_at: '2026-01-01', updated_at: '2026-01-01T00:00:00Z', conversation_count: 1, file_count: 0 },
      { id: 2, name: 'Latest NB', slug: 'latest-nb', description: '', instructions: '', created_at: '2026-01-02', updated_at: '2026-01-05T12:00:00Z', conversation_count: 2, file_count: 1 },
      { id: 3, name: 'Second Latest NB', slug: 'second-latest-nb', description: '', instructions: '', created_at: '2026-01-03', updated_at: '2026-01-04T12:00:00Z', conversation_count: 1, file_count: 0 },
      { id: 4, name: 'Older NB', slug: 'older-nb', description: '', instructions: '', created_at: '2026-01-04', updated_at: '2026-01-02T12:00:00Z', conversation_count: 0, file_count: 0 },
    ];

    render(
      <Sidebar
        isDark
        sidebarOpen
        mobileDrawerOpen={false}
        onCloseSidebar={vi.fn()}
        onCloseMobileDrawer={vi.fn()}
        isGenerating={false}
        routerOnline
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
        notebooksSectionOpen
        onToggleNotebooksSection={vi.fn()}
        chatsSectionOpen
        onToggleChatsSection={vi.fn()}
        notebooks={notebooks}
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
        activeConvId={null}
        filteredConvs={[]}
        groupedConvs={{ Today: [] }}
        onSelectConversation={vi.fn()}
        onRenameConversation={vi.fn().mockResolvedValue(undefined)}
        onDeleteConversation={vi.fn()}
        onMoveConversation={vi.fn()}
      />
    );

    const newBtn = screen.getByTestId('sidebar-new-notebook-btn');
    const inlineList = screen.getByTestId('sidebar-notebooks-inline-list');
    const allBtn = screen.getByTestId('sidebar-all-notebooks-btn');

    // Exact DOM order: + New notebook -> 2 latest notebooks -> All notebooks
    expect(newBtn.compareDocumentPosition(inlineList) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(inlineList.compareDocumentPosition(allBtn) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    const buttons = inlineList.querySelectorAll('button');
    expect(buttons).toHaveLength(2);
    expect(buttons[0].textContent).toContain('Latest NB');
    expect(buttons[1].textContent).toContain('Second Latest NB');

    // Total count badge on All notebooks
    expect(screen.getByTestId('sidebar-all-notebooks-count').textContent).toBe('4');
  });

  it('Composer hides redundant Agent chip in Task mode while showing it in Chat mode', () => {
    const baseProps = {
      isDark: true,
      input: '',
      onInputChange: vi.fn(),
      textareaRef: { current: null },
      isGenerating: false,
      uploadingKnowledge: false,
      agentMode: true,
      onToggleAgentMode: vi.fn(),
      deepThink: false,
      onToggleDeepThink: vi.fn(),
      escalate: false,
      onToggleEscalate: vi.fn(),
      searchAllDocs: false,
      onToggleSearchAllDocs: vi.fn(),
      attachedSourceIds: [],
      knowledgeSources: [],
      currentNotebook: null,
      currentNotebookSources: [],
      ttlDays: 30,
      assistants: [{ id: 'auto', name: 'Auto', description: 'Smart mode', model: 'auto', temperature: 0.4 }],
      selectedAssistant: 'auto',
      onSelectAssistant: vi.fn(),
      onToggleAttachSource: vi.fn(),
      onUploadKnowledgeFiles: vi.fn(),
      onRefreshKnowledgeSources: vi.fn(),
      onOpenKnowledgeDrawer: vi.fn(),
      models: [{ id: 'auto', name: 'Auto', owned_by: 'router' }],
      selectedModelId: 'auto',
      onSelectModel: vi.fn(),
      onSend: vi.fn(),
      onStop: vi.fn(),
    };

    const { rerender } = render(<Composer {...baseProps} composerMode="task" />);
    expect(screen.queryByTestId('composer-agent-chip')).toBeNull();

    rerender(<Composer {...baseProps} composerMode="chat" />);
    expect(screen.getByTestId('composer-agent-chip')).toBeInTheDocument();
  });
});
