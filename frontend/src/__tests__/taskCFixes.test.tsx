import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Sidebar } from '../components/Sidebar';
import { DownloadsPill } from '../components/DownloadsPill';
import { SettingsView } from '../components/SettingsView';
import * as opensolenApi from '../api/opensolen';

const makeNotebooks = (count: number) =>
  Array.from({ length: count }, (_, idx) => ({
    id: idx + 1,
    name: `Notebook ${idx + 1}`,
    slug: `notebook-${idx + 1}`,
    description: `Desc ${idx + 1}`,
    instructions: '',
    created_at: `2026-12-0${idx + 1}T00:00:00Z`,
    updated_at: `2026-12-1${idx + 1}T00:00:00Z`,
    conversation_count: idx,
    file_count: 1,
  }));

describe('Task C UI & Functional Fixes', () => {
  it('renders Workspace above Notebooks (max 3 inline + New notebook + All notebooks) above Chats', () => {
    const notebooks = makeNotebooks(5);
    const onCreateNotebook = vi.fn();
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
        memoryStatus={{ connected: true, url: 'http://127.0.0.1:8000/mcp', tool_count: 5, note_count: 2 }}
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
        onCreateNotebook={onCreateNotebook}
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

    const workspaceEl = screen.getByTestId('sidebar-workspace-section');
    const notebooksEl = screen.getByTestId('sidebar-notebooks-section');
    const chatsBtn = screen.getByRole('button', { name: /^Chats$/i });

    // Workspace -> Notebooks -> Chats DOM order
    expect(workspaceEl.compareDocumentPosition(notebooksEl) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(notebooksEl.compareDocumentPosition(chatsBtn) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    // Max 2 latest notebooks rendered inline between + New notebook and All notebooks
    const inlineList = screen.getByTestId('sidebar-notebooks-inline-list');
    expect(inlineList.querySelectorAll('button')).toHaveLength(2);

    // + New notebook row fires onCreateNotebook
    fireEvent.click(screen.getByTestId('sidebar-new-notebook-btn'));
    expect(onCreateNotebook).toHaveBeenCalledTimes(1);

    // All notebooks opens full drawer showing all 5
    fireEvent.click(screen.getByTestId('sidebar-all-notebooks-btn'));
    expect(screen.getByTestId('all-notebooks-drawer')).toBeInTheDocument();
    expect(screen.getByText('All Notebooks (5)')).toBeInTheDocument();
  });

  it('DownloadsPill dismisses failed cards via X and Clear failed buttons', () => {
    const onCancel = vi.fn();
    const failedPacks: opensolenApi.PackItem[] = [
      {
        id: 'rag-bge-small',
        name: 'Document RAG Search',
        description: 'Embeddings',
        category: 'rag',
        license: 'MIT',
        expected_bytes: 133093490,
        unpacked_bytes: 167772160,
        archive_format: 'onnx',
        download_url: 'https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/main/onnx/model.onnx',
        sha256: 'abc',
        verified_executables: {},
        installed: false,
        status: 'failed',
        bytes_downloaded: 0,
        total_bytes: 133093490,
        progress_pct: 0,
        error: 'Network error',
      },
    ];

    render(
      <DownloadsPill
        packs={failedPacks}
        onPause={vi.fn()}
        onResume={vi.fn()}
        onCancel={onCancel}
        onOpenPacksSettings={vi.fn()}
      />
    );

    expect(screen.getByTestId('downloads-clear-failed')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('downloads-clear-failed'));
    expect(onCancel).toHaveBeenCalledWith('rag-bge-small');
    expect(screen.queryByTestId('sidebar-downloads-pill')).not.toBeInTheDocument();
  });

  it('SettingsView supports Bulk Import Keys preview/commit and legacy invalid Base URL recovery', async () => {
    const mockSettings: opensolenApi.SettingsPayload = {
      general: {
        theme: 'dark',
        density: 'comfortable',
        language: 'auto',
        workspace_dir: 'D:\\Projects\\OpenSolen\\workspace',
        onboarding_completed: true,
        skipped_demo: false,
        onboarding_path: 'free',
      },
      models: {
        default_model: 'auto',
        quick_model: 'auto',
        model_routing_enabled: true,
        active_provider: 'free_router',
        ollama_base_url: 'http://127.0.0.1:11434',
        lmstudio_base_url: 'http://127.0.0.1:1234/v1',
        custom_provider_name: '',
        custom_base_url: 'nvapi-legacy-misplaced-key-123456',
      },
      voice: {
        tts_provider: 'auto',
        tts_default_en_voice: 'af_heart',
        tts_default_fa_voice: 'fa_IR-amir-medium',
        tts_idle_ttl_seconds: 300,
        tts_auto_read: false,
      },
      packs: {
        rag_enabled: true,
        rag_top_k: 5,
        rag_max_distance: 1.0,
        playwright_enabled: false,
        pdf_direct_read_max_tokens: 12000,
      },
      connectors: {
        search_provider: 'duckduckgo',
        duckduckgo_label: 'Experimental',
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
      secrets: {
        groq_api_key: { configured: false, last4: null, key_count: 0 },
        nvidia_api_key: { configured: false, last4: null, key_count: 0 },
        google_api_key: { configured: false, last4: null, key_count: 0 },
        openrouter_api_key: { configured: false, last4: null, key_count: 0 },
      },
      router_sync: {
        available: true,
        platforms: [],
        platform_counts: {},
      },
    };

    vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue(mockSettings);
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      manifest_version: 1,
      packs: [],
      disk: { total_bytes: 1000, used_bytes: 100, free_bytes: 900, reserve_bytes: 50 },
    });
    vi.spyOn(opensolenApi, 'listPersonas').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'getVaultStatus').mockResolvedValue({
      exists: true,
      protector: 'dpapi',
      key_epoch: 1,
      key_count: 0,
      keys: [],
      path: 'secrets.vault',
      platform: 'win32',
    } as unknown as opensolenApi.VaultStatusResponse);
    vi.spyOn(opensolenApi, 'getAboutInfo').mockResolvedValue({
      name: 'OpenSolen',
      version: '2.0.0',
      license: 'Apache-2.0',
      telemetry_enabled: false,
      catalog_sync_disabled: true,
      installed_pack_model_cards: [],
      licenses_summary: { core: 'Apache-2.0', optional_packs: [] },
    });

    const importSpy = vi.spyOn(opensolenApi, 'importKeys').mockImplementation(async (_content, dryRun) => ({
      dry_run: Boolean(dryRun),
      imported_count: dryRun ? 0 : 2,
      detected_count: 2,
      providers: ['groq', 'nvidia'],
      items: [
        { provider: 'groq', provider_label: 'GroqCloud', masked_key: 'gsk_••••1111', status: dryRun ? 'ready' : 'imported' },
        { provider: 'nvidia', provider_label: 'NVIDIA NIM', masked_key: 'nvapi-••••2222', status: dryRun ? 'ready' : 'imported' },
      ],
      skipped: [],
      router_sync: { synced: true, synced_platforms: ['groq', 'nvidia'], synced_key_counts: { groq: 1, nvidia: 1 } },
      settings: mockSettings,
    }));

    const patchSpy = vi.spyOn(opensolenApi, 'patchSettings').mockResolvedValue({
      saved: true,
      restart_required: false,
      restart_reasons: [],
      settings: {
        ...mockSettings,
        models: { ...mockSettings.models, custom_base_url: '' },
      },
    });

    render(
      <SettingsView
        isOpen
        initialTab="models"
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
        models={[{ id: 'auto' } as opensolenApi.ModelItem]}
        selectedModelId="auto"
        onSelectModel={vi.fn()}
        ttsRate={1.0}
        onSetTTSRate={vi.fn()}
        toolServers={[]}
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId('open-bulk-key-import')).toBeInTheDocument();
    });

    // Legacy invalid custom_base_url recovery helper is visible
    expect(screen.getByTestId('recover-base-url-move-key')).toHaveTextContent(/Move key to NVIDIA NIM/i);
    fireEvent.click(screen.getByTestId('recover-base-url-move-key'));
    await waitFor(() => {
      expect(patchSpy).toHaveBeenCalledWith({
        models: { custom_base_url: '' },
        secrets: { nvidia_api_key: 'nvapi-legacy-misplaced-key-123456' },
      });
    });

    // Open Bulk Import panel, paste .env, preview, and import
    fireEvent.click(screen.getByTestId('open-bulk-key-import'));
    const textarea = screen.getByTestId('bulk-key-import-textarea');
    fireEvent.change(textarea, {
      target: { value: 'GROQ_API_KEY=gsk_test1111111111\nNVIDIA_API_KEY=nvapi-test2222222222\n' },
    });

    fireEvent.click(screen.getByRole('button', { name: /^Preview$/i }));
    await waitFor(() => {
      expect(screen.getByTestId('bulk-key-preview')).toBeInTheDocument();
      expect(screen.getByText('gsk_••••1111')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId('bulk-key-import-submit'));
    await waitFor(() => {
      expect(importSpy).toHaveBeenCalledWith(
        'GROQ_API_KEY=gsk_test1111111111\nNVIDIA_API_KEY=nvapi-test2222222222',
        false
      );
    });
  });
});
