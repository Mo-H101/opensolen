import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as opensolenApi from '../api/opensolen';
import App from '../App';
import { ChatHeader } from '../components/ChatHeader';
import { SettingsView, type SettingsTabId } from '../components/SettingsView';
import { Sidebar } from '../components/Sidebar';
import type { UIConversation } from '../types/chat';
import { groupConversationsByDate } from '../utils/chatHelpers';

const ALL_SETTINGS_TABS: SettingsTabId[] = [
  'general',
  'appearance',
  'models',
  'personas',
  'connectors',
  'memory_privacy',
  'about',
];

const MOCK_SETTINGS: opensolenApi.SettingsPayload = {
  schema_version: 1,
  general: {
    theme: 'dark',
    palette: 'atelier-clay',
    density: 'comfortable',
    language: 'auto',
    simplify_chat_controls: false,
    developer_mode: false,
    workspace_dir: 'D:\\OpenSolenWorkspace',
    onboarding_completed: true,
    skipped_demo: false,
    onboarding_path: 'free_router',
  },
  models: {
    default_model: 'auto',
    quick_model: 'auto',
    model_routing_enabled: true,
    active_provider: 'free_router',
    ollama_base_url: 'http://localhost:11434',
    lmstudio_base_url: 'http://localhost:1234/v1',
    custom_provider_name: '',
    custom_base_url: '',
  },
  voice: {
    tts_provider: 'local',
    tts_default_en_voice: 'af_heart',
    tts_default_fa_voice: 'fa_IR-amir-medium',
    tts_idle_ttl_seconds: 300,
    tts_auto_read: false,
    tts_rate: 1.0,
  },
  packs: {
    rag_enabled: true,
    rag_top_k: 5,
    rag_max_distance: 0.7,
    playwright_enabled: false,
    pdf_direct_read_max_tokens: 12000,
  },
  connectors: {
    search_provider: 'duckduckgo',
    duckduckgo_label: 'Experimental Keyless Search',
    searxng_url: '',
    terminal_isolation_mode: 'auto',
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
    free_tier_reminders: true,
  },
  data: {
    chat_attachment_ttl_days: 7,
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
};

const makeSidebarProps = (overrides: Partial<React.ComponentProps<typeof Sidebar>> = {}) => ({
  isDark: true,
  sidebarOpen: true,
  mobileDrawerOpen: false,
  onOpenSidebar: vi.fn(),
  onCloseSidebar: vi.fn(),
  onCloseMobileDrawer: vi.fn(),
  isGenerating: false,
  routerOnline: true,
  onToggleTheme: vi.fn(),
  onNewChat: vi.fn(),
  onOpenCommandPalette: vi.fn(),
  memoryStatus: { connected: true, url: 'http://127.0.0.1:8000/mcp', tool_count: 5, note_count: 4 },
  onOpenMemoryDrawer: vi.fn(),
  knowledgeSources: [],
  attachedSourceIds: [],
  searchAllDocs: false,
  onOpenKnowledgeDrawer: vi.fn(),
  toolServers: [],
  onOpenConnectorsDrawer: vi.fn(),
  tasks: [],
  taskPendingApprovals: [],
  hasActiveBackgroundTasks: false,
  onOpenTasksDrawer: vi.fn(),
  notebooksSectionOpen: true,
  onToggleNotebooksSection: vi.fn(),
  chatsSectionOpen: true,
  onToggleChatsSection: vi.fn(),
  notebooks: [],
  activeNotebookId: null,
  currentNotebook: null,
  currentNotebookSources: [],
  onSelectNotebook: vi.fn(),
  onCreateNotebook: vi.fn(),
  onEditNotebook: vi.fn(),
  onNewChatInNotebook: vi.fn(),
  onExportNotebook: vi.fn(),
  uploadingNotebookFile: false,
  onUploadNotebookFiles: vi.fn(),
  onLinkSourceToNotebook: vi.fn(),
  onDeleteKnowledgeSource: vi.fn(),
  activeConvId: 'conv-today',
  filteredConvs: [
    {
      id: 'conv-today',
      title: 'Today architecture notes',
      group: 'Today',
      updatedAt: '9:00 AM',
      updatedAtIso: '2026-12-24T09:00:00Z',
      assistant: 'auto',
      notebookId: null,
      messages: [],
      loaded: true,
    },
    {
      id: 'conv-yesterday',
      title: 'Yesterday debugging session',
      group: 'Previous 7 Days',
      updatedAt: 'Yesterday',
      updatedAtIso: '2026-12-23T14:00:00Z',
      assistant: 'auto',
      notebookId: null,
      messages: [],
      loaded: true,
    },
    {
      id: 'conv-week',
      title: 'Weekly sprint planning',
      group: 'Previous 7 Days',
      updatedAt: '4d ago',
      updatedAtIso: '2026-12-20T12:00:00Z',
      assistant: 'auto',
      notebookId: null,
      messages: [],
      loaded: true,
    },
    {
      id: 'conv-older',
      title: 'Older migration log',
      group: 'Older',
      updatedAt: 'Nov 1',
      updatedAtIso: '2026-11-01T10:00:00Z',
      assistant: 'auto',
      notebookId: null,
      messages: [],
      loaded: true,
    },
  ] as UIConversation[],
  groupedConvs: groupConversationsByDate<UIConversation>(
    [
      {
        id: 'conv-today',
        title: 'Today architecture notes',
        group: 'Today',
        updatedAt: '9:00 AM',
        updatedAtIso: '2026-12-24T09:00:00Z',
        assistant: 'auto',
        notebookId: null,
        messages: [],
        loaded: true,
      },
      {
        id: 'conv-yesterday',
        title: 'Yesterday debugging session',
        group: 'Previous 7 Days',
        updatedAt: 'Yesterday',
        updatedAtIso: '2026-12-23T14:00:00Z',
        assistant: 'auto',
        notebookId: null,
        messages: [],
        loaded: true,
      },
      {
        id: 'conv-week',
        title: 'Weekly sprint planning',
        group: 'Previous 7 Days',
        updatedAt: '4d ago',
        updatedAtIso: '2026-12-20T12:00:00Z',
        assistant: 'auto',
        notebookId: null,
        messages: [],
        loaded: true,
      },
      {
        id: 'conv-older',
        title: 'Older migration log',
        group: 'Older',
        updatedAt: 'Nov 1',
        updatedAtIso: '2026-11-01T10:00:00Z',
        assistant: 'auto',
        notebookId: null,
        messages: [],
        loaded: true,
      },
    ],
    new Date('2026-12-24T12:00:00Z')
  ),
  onSelectConversation: vi.fn(),
  onRenameConversation: vi.fn().mockResolvedValue(undefined),
  onDeleteConversation: vi.fn(),
  onMoveConversation: vi.fn(),
  onOpenSettings: vi.fn(),
  ...overrides,
});

describe('Task B Flagship Desktop UI Redesign', () => {
  beforeEach(() => {
    vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue(MOCK_SETTINGS);
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      manifest_version: 1,
      packs: [],
      disk: {
        total_bytes: 500_000_000_000,
        used_bytes: 200_000_000_000,
        free_bytes: 300_000_000_000,
        reserve_bytes: 524_288_000,
      },
    });
    vi.spyOn(opensolenApi, 'listPersonas').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'getVaultStatus').mockResolvedValue({
      exists: true,
      protector: 'Windows DPAPI',
      key_epoch: 1,
      key_count: 0,
      keys: [],
    });
    vi.spyOn(opensolenApi, 'getAboutInfo').mockResolvedValue({
      name: 'OpenSolen',
      version: '2.0.0-dev',
      license: 'Apache-2.0',
      telemetry_enabled: false,
      catalog_sync_disabled: true,
      installed_pack_model_cards: [],
      licenses_summary: { core: 'Apache-2.0', optional_packs: [] },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('highlights the active SettingsView tab with aria-selected, bg-[var(--accent-tint)], and indicator bar while clearing previous tab', async () => {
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
        models={[{ id: 'auto', owned_by: 'freellmapi' }]}
        selectedModelId="auto"
        onSelectModel={vi.fn()}
        toolServers={[]}
        ttsRate={1.0}
        onSetTTSRate={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId('settings-tab-general')).toBeInTheDocument();
    });

    let previousTab: SettingsTabId = 'general';
    expect(screen.getByTestId('settings-tab-general')).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByTestId('settings-tab-general').classList.contains('bg-[var(--accent-tint)]')).toBe(true);
    expect(screen.getByTestId('settings-tab-indicator-general')).toBeInTheDocument();

    for (const tabId of ALL_SETTINGS_TABS.slice(1)) {
      const targetTab = screen.getByTestId(`settings-tab-${tabId}`);
      fireEvent.click(targetTab);

      expect(targetTab).toHaveAttribute('aria-selected', 'true');
      expect(targetTab.classList.contains('bg-[var(--accent-tint)]')).toBe(true);
      expect(screen.getByTestId(`settings-tab-indicator-${tabId}`)).toBeInTheDocument();

      const prevEl = screen.getByTestId(`settings-tab-${previousTab}`);
      expect(prevEl).toHaveAttribute('aria-selected', 'false');
      expect(prevEl.classList.contains('bg-[var(--accent-tint)]')).toBe(false);
      expect(screen.queryByTestId(`settings-tab-indicator-${previousTab}`)).not.toBeInTheDocument();

      previousTab = tabId;
    }
  });

  it('removes Brand Identity modal trigger from Sidebar (expanded and collapsed) and wires bottom-left Settings button directly', () => {
    const onOpenSettings = vi.fn();
    const { rerender } = render(<Sidebar {...makeSidebarProps({ onOpenSettings })} />);

    expect(screen.queryByRole('button', { name: /brand|logo showcase|settings & brand/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /open settings/i }));
    expect(onOpenSettings).toHaveBeenCalledTimes(1);

    rerender(<Sidebar {...makeSidebarProps({ sidebarOpen: false, onOpenSettings })} />);
    expect(screen.getByTestId('sidebar-slim-rail')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /brand|logo showcase|settings & brand/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /open settings/i }));
    expect(onOpenSettings).toHaveBeenCalledTimes(2);
  });

  it('renders date-grouped conversations without duplicate search input or boxy 2x2 stat grid', () => {
    const { container } = render(<Sidebar {...makeSidebarProps()} />);

    expect(screen.getByText('Today')).toBeInTheDocument();
    expect(screen.getByText('Yesterday')).toBeInTheDocument();
    expect(screen.getByText('Previous 7 days')).toBeInTheDocument();
    expect(screen.getByText('Older')).toBeInTheDocument();

    // No duplicate Filter conversations input box
    expect(screen.queryByPlaceholderText(/filter conversations/i)).not.toBeInTheDocument();

    // Single Search trigger row
    expect(screen.getByRole('button', { name: /search chats/i })).toBeInTheDocument();

    // No 2x2 stat grid or dashed empty Notebooks box
    expect(container.querySelector('.grid-cols-2')).toBeNull();
    expect(screen.queryByText(/permanent files & memory/i)).not.toBeInTheDocument();
  });

  it('renders only 1 sidebar expand/toggle button on desktop when sidebar is collapsed', () => {
    render(
      <div className="flex">
        <Sidebar {...makeSidebarProps({ sidebarOpen: false })} />
        <ChatHeader
          isDark={true}
          sidebarOpen={false}
          onOpenSidebar={vi.fn()}
          onOpenMobileDrawer={vi.fn()}
          models={[{ id: 'auto', owned_by: 'freellmapi' }]}
          selectedModelId="auto"
          onSelectModel={vi.fn()}
          escalate={false}
          onToggleEscalate={vi.fn()}
          activeConversation={null}
          currentNotebook={null}
          onEditNotebook={vi.fn()}
          onExportChat={vi.fn()}
          onExportNotebook={vi.fn()}
          onExtractMemory={vi.fn()}
          onOpenCommandPalette={vi.fn()}
          onNewChat={vi.fn()}
        />
      </div>
    );

    const sidebarToggleButtons = screen.queryAllByRole('button', {
      name: /expand sidebar|open sidebar|collapse sidebar/i,
    });
    expect(sidebarToggleButtons).toHaveLength(1);
    expect(sidebarToggleButtons[0]).toHaveAccessibleName(/expand sidebar/i);

    // No permanently disabled Extract Memory button or redundant desktop + New button in header
    expect(screen.queryByRole('button', { name: /extract memory/i })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^new$/i })).not.toBeInTheDocument();
    // No redundant double-label "Model Router" badge inside model selector pill
    expect(screen.queryByText('Model Router')).not.toBeInTheDocument();
  });

  it('renders centered empty canvas greeting, floating composer, and clickable suggestion chips without disabled Extract Memory button', async () => {
    vi.spyOn(opensolenApi, 'fetchAuthStatus').mockResolvedValue({
      auth_enabled: false,
      authenticated: true,
      localhost_bypass: true,
    });
    vi.spyOn(opensolenApi, 'fetchModels').mockResolvedValue({
      models: [{ id: 'auto', owned_by: 'freellmapi' }],
      default: 'auto',
      online: true,
      error: null,
    });
    vi.spyOn(opensolenApi, 'fetchConversations').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchAssistants').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchMemoryStatus').mockResolvedValue({
      connected: true,
      url: 'http://127.0.0.1:8000/mcp',
      tool_count: 0,
      note_count: 0,
    });
    vi.spyOn(opensolenApi, 'fetchKnowledgeSources').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchToolServers').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchNotebooks').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchRetentionStatus').mockResolvedValue({
      ttl_days: 7,
      sweep_interval_minutes: 60,
      ephemeral_count: 0,
      permanent_count: 0,
      total_count: 0,
    });
    vi.spyOn(opensolenApi, 'fetchTasks').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchTaskPendingApprovals').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'getOnboardingStatus').mockResolvedValue({
      completed: true,
      skipped_demo: false,
      onboarding_path: 'free_router',
      default_model: 'auto',
      quick_model: 'auto',
      configured_providers: [],
    });
    vi.spyOn(opensolenApi, 'fetchTerminalStatus').mockResolvedValue({
      configured_mode: 'auto',
      effective_mode: 'local',
      docker_available: false,
      wsl_available: false,
      docker_image: 'python:3.12-slim',
      docker_network: 'none',
      wsl_distro: '',
      recovery_required: false,
      reason: '',
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('empty-chat-canvas')).toBeInTheDocument();
    });

    expect(screen.getByRole('heading', { name: /what can i help you with\?/i })).toBeInTheDocument();
    expect(screen.getByTestId('empty-suggestion-chips')).toBeInTheDocument();

    const chip = screen.getByRole('button', { name: /write & run a python script/i });
    fireEvent.click(chip);
    expect(screen.getByLabelText(/message opensolen/i)).toHaveValue('Write & run a Python script');

    // Header has no permanently disabled Extract Memory button
    expect(screen.queryByRole('button', { name: /extract memory/i })).not.toBeInTheDocument();
  });
});
