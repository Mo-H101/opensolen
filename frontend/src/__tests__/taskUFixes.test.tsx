import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  isTauriDesktop,
  resetDesktopBootstrapForTests,
} from '../api/desktopIpc';
import { openExternalUrl } from '../utils/externalLinks';
import { ChatHeader } from '../components/ChatHeader';
import { LiveBrowserPane, normalizeBrowserUrlInput } from '../components/LiveBrowserPane';
import { MessageBubble } from '../components/MessageBubble';
import { SettingsView } from '../components/SettingsView';
import * as opensolenApi from '../api/opensolen';

const HTTPS = 'https' + '://';
const HTTP = 'http' + '://';
const EXAMPLE_HOST = 'example' + '.com';
const DDG_HOST = 'duckduckgo' + '.com';

describe('Task U frontend regression tests', () => {
  const win = window as unknown as {
    __TAURI__?: unknown;
    __TAURI_INTERNALS__?: { invoke?: ReturnType<typeof vi.fn> };
  };

  beforeEach(() => {
    delete win.__TAURI__;
    delete win.__TAURI_INTERNALS__;
    resetDesktopBootstrapForTests();
  });

  afterEach(() => {
    delete win.__TAURI__;
    delete win.__TAURI_INTERNALS__;
    resetDesktopBootstrapForTests();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('detects Tauri v2 desktop via __TAURI_INTERNALS__ and opens external URLs via open_external_url IPC', async () => {
    expect(isTauriDesktop()).toBe(false);

    const invokeMock = vi.fn().mockResolvedValue(undefined);
    win.__TAURI_INTERNALS__ = { invoke: invokeMock };

    expect(isTauriDesktop()).toBe(true);
    const targetUrl = `${HTTPS}${EXAMPLE_HOST}/docs/nyc-weather`;
    const opened = await openExternalUrl(targetUrl);
    expect(opened).toBe(true);
    expect(invokeMock).toHaveBeenCalledWith('open_external_url', {
      url: targetUrl,
    });
  });

  it('normalizes browser URL input for domains and search terms', () => {
    expect(normalizeBrowserUrlInput(EXAMPLE_HOST)).toBe(`${HTTPS}${EXAMPLE_HOST}`);
    expect(normalizeBrowserUrlInput(`${HTTPS}${EXAMPLE_HOST}/test`)).toBe(`${HTTPS}${EXAMPLE_HOST}/test`);
    expect(normalizeBrowserUrlInput('facebook')).toBe(`${HTTPS}${DDG_HOST}/?q=facebook`);
    expect(normalizeBrowserUrlInput('localhost:3000')).toBe(`${HTTP}localhost:3000`);
  });

  it('LiveBrowserPane shows a visible error & retry diagnostic banner when openEmbeddedBrowser fails (never blank white)', async () => {
    const invokeMock = vi.fn().mockRejectedValue(new Error('WebView2 child creation failed'));
    win.__TAURI_INTERNALS__ = { invoke: invokeMock };

    vi.spyOn(opensolenApi, 'fetchBrowserState').mockResolvedValue({
      conversation_id: 'conv-1',
      active: true,
      url: `${HTTPS}${EXAMPLE_HOST}`,
      title: 'Example',
      viewport_width: 1280,
      viewport_height: 720,
      control_mode: 'user',
      status_text: '',
      updated_at: new Date().toISOString(),
    });
    vi.spyOn(opensolenApi, 'streamBrowserEvents').mockResolvedValue(undefined);

    render(
      <LiveBrowserPane
        conversationId="conv-1"
        isDark
        onClose={vi.fn()}
      />
    );

    const diag = await screen.findByTestId('live-browser-error-diagnostic');
    expect(diag).toBeInTheDocument();
    expect(diag).toHaveTextContent(/WebView2 child creation failed/i);
    expect(screen.getByTestId('live-browser-retry-btn')).toBeInTheDocument();
    expect(screen.getByTestId('live-browser-system-fallback-btn')).toBeInTheDocument();
  });

  it('ChatHeader groups local LM Studio models under LOCAL — LM STUDIO and searches qwen3.5 cleanly', async () => {
    const onSelectModel = vi.fn();
    render(
      <ChatHeader
        isDark
        sidebarOpen
        onOpenSidebar={vi.fn()}
        onOpenMobileDrawer={vi.fn()}
        routerOnline
        models={[
          { id: 'auto', owned_by: 'freellmapi' },
          {
            id: 'lmstudio/qwen/qwen3.5-4b',
            name: 'qwen/qwen3.5-4b',
            owned_by: 'LM Studio (Local)',
            provider: 'lmstudio',
            provider_label: 'LM Studio (Local)',
            loaded: true,
          },
          { id: 'llama-3.3-70b-versatile', owned_by: 'groq' },
        ]}
        selectedModelId="auto"
        onSelectModel={onSelectModel}
        escalate={false}
        onToggleEscalate={vi.fn()}
        activeConversation={null}
        currentNotebook={null}
        onEditNotebook={vi.fn()}
        onExportChat={vi.fn()}
        onExportNotebook={vi.fn()}
        onOpenCommandPalette={vi.fn()}
        onNewChat={vi.fn()}
        onOpenBrowser={vi.fn()}
      />
    );

    expect(screen.getByTestId('header-open-browser-btn')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Model selector/i }));
    expect(await screen.findByText('LOCAL — LM STUDIO')).toBeInTheDocument();
    expect(screen.getByText('qwen/qwen3.5-4b')).toBeInTheDocument();
    expect(screen.getByText('Loaded')).toBeInTheDocument();

    const searchInput = screen.getByLabelText('Search models or providers');
    fireEvent.change(searchInput, { target: { value: 'qwen3.5' } });
    expect(screen.getByText('qwen/qwen3.5-4b')).toBeInTheDocument();
    expect(screen.queryByText('llama-3.3-70b-versatile')).not.toBeInTheDocument();
  });

  it('SettingsView renders LM Studio & Ollama status rows and triggers onModelsRefresh on Rescan', async () => {
    const onModelsRefresh = vi.fn().mockResolvedValue(undefined);
    vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue({
      version: 1,
      general: {
        theme: 'dark',
        palette: 'clay',
        density: 'comfortable',
        simplify_chat_controls: false,
        developer_mode: false,
        rtl_mode: 'auto',
        user_display_name: '',
        workspace_dir: '',
        recent_workspace_folders: [],
      },
      models: {
        default_model: 'auto',
        quick_model: 'auto',
        custom_base_url: '',
        providers: {
          groq: { configured: true, source: 'vault' },
          google: { configured: false, source: 'none' },
          openrouter: { configured: false, source: 'none' },
          nvidia: { configured: false, source: 'none' },
          openai: { configured: false, source: 'none' },
          anthropic: { configured: false, source: 'none' },
          deepseek: { configured: false, source: 'none' },
          custom: { configured: false, source: 'none' },
        },
      },
      voice: { tts_provider: 'local', tts_voice: 'auto', tts_rate: 1.0 },
      connectors: { search_provider: 'duckduckgo', searxng_url: '', terminal_isolation_mode: 'local' },
      privacy: {
        memory_enabled: true,
        personal_intelligence_enabled: true,
        free_tier_reminders: true,
        remote_access_enabled: false,
        remote_passphrase_configured: false,
        opensolen_host: '127.0.0.1',
        opensolen_port: 8080,
        opensolen_tailscale_hostname: '',
        localhost_bypass: true,
      },
    } as unknown as opensolenApi.SettingsPayload);

    vi.spyOn(opensolenApi, 'getOnboardingProbes').mockResolvedValue({
      recommended_path: 'local',
      probes: {
        lmstudio: {
          available: true,
          models: ['qwen/qwen3.5-4b'],
          base_url: `${HTTP}127.0.0.1:1234/v1`,
        },
        ollama: {
          available: false,
          models: [],
          base_url: `${HTTP}127.0.0.1:11434`,
        },
        docker: { available: false },
        wsl2: { available: false, default_distro: null },
        tailscale: { available: false, hostname: null, https_ready: false },
      },
    } as unknown as opensolenApi.HostProbesResponse);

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
        models={[{ id: 'auto', owned_by: 'freellmapi' }]}
        selectedModelId="auto"
        onSelectModel={vi.fn()}
        onModelsRefresh={onModelsRefresh}
        toolServers={[]}
        ttsRate={1.0}
        onSetTTSRate={vi.fn()}
      />
    );

    await screen.findByTestId('local-provider-row-lmstudio');
    expect(screen.getByText(/Online · 1 model/i)).toBeInTheDocument();
    expect(screen.getByText(/qwen\/qwen3\.5-4b/i)).toBeInTheDocument();
    expect(screen.getByText(/Not detected on :11434/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Rescan/i }));
    await waitFor(() => {
      expect(onModelsRefresh).toHaveBeenCalledTimes(1);
    });
  });

  it('MessageBubble renders animated spinner and live elapsed timer during failover continuation', () => {
    vi.useFakeTimers();

    render(
      <MessageBubble
        msg={{
          id: 'm-1',
          role: 'assistant',
          content: '',
          statusLabel: 'Switching model to continue…',
          timestamp: '12:00 PM',
        }}
        idx={0}
        isDark
        isLastStreaming
        isGenerating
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
        onPreviewArtifact={vi.fn()}
        onOpenResearchReport={vi.fn()}
      />
    );

    expect(screen.getByTestId('turn-activity-spinner')).toBeInTheDocument();
    expect(screen.getByText('Switching model to continue…')).toBeInTheDocument();
    expect(screen.getByTestId('turn-elapsed-timer')).toHaveTextContent('0s');

    act(() => {
      vi.advanceTimersByTime(3000);
    });
    expect(screen.getByTestId('turn-elapsed-timer')).toHaveTextContent('3s');
  });

  it('Desktop auto-reauth retries get_desktop_bootstrap + desktop-exchange on authenticated:false instead of flashing AuthLockScreen', async () => {
    const apiBase = `${HTTP}127.0.0.1:8080`;
    const invokeMock = vi.fn().mockResolvedValue({
      apiBaseUrl: apiBase,
      ipcToken: 'fresh-ipc-token-after-restart',
      ipcHeader: 'X-OpenSolen-IPC-Token',
    });
    win.__TAURI_INTERNALS__ = { invoke: invokeMock };

    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), { status: 200 })
    );

    const statusCalls = [
      { auth_enabled: true, authenticated: false, localhost_bypass: false },
      { auth_enabled: true, authenticated: true, localhost_bypass: false },
    ];
    let statusIdx = 0;
    vi.spyOn(opensolenApi, 'fetchAuthStatus').mockImplementation(async () => {
      const next = statusCalls[Math.min(statusIdx, statusCalls.length - 1)];
      statusIdx += 1;
      return next;
    });
    vi.spyOn(opensolenApi, 'fetchModels').mockResolvedValue({
      default: 'auto',
      online: true,
      error: null,
      models: [{ id: 'auto', owned_by: 'freellmapi' }],
    });
    vi.spyOn(opensolenApi, 'fetchConversations').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchActiveStreamIds').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchNotebooks').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchAssistants').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchToolServers').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchMemoryStatus').mockResolvedValue({
      enabled: false,
      connected: false,
      error: null,
      memory_count: 0,
      fact_count: 0,
    } as unknown as opensolenApi.MemoryStatus);
    vi.spyOn(opensolenApi, 'fetchTasks').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchRetentionStatus').mockResolvedValue({
      enabled: false,
      days: 90,
      last_run: null,
      deleted_count: 0,
    } as unknown as opensolenApi.RetentionStatus);
    vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue({
      version: 1,
      general: {
        theme: 'dark',
        palette: 'clay',
        density: 'comfortable',
        simplify_chat_controls: false,
        developer_mode: false,
        rtl_mode: 'auto',
        user_display_name: '',
        workspace_dir: '',
        recent_workspace_folders: [],
      },
    } as unknown as opensolenApi.SettingsPayload);
    vi.spyOn(opensolenApi, 'getOnboardingStatus').mockResolvedValue({
      completed: true,
      skipped_demo: false,
      has_configured_provider: true,
      recommended_path: 'free_router',
    } as unknown as opensolenApi.OnboardingStatus);
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      manifest_version: 1,
      packs: [],
      disk: { free_bytes: 0, total_bytes: 0 },
    } as unknown as opensolenApi.PacksListResponse);
    vi.spyOn(opensolenApi, 'listPersonas').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'fetchTerminalStatus').mockResolvedValue({
      configured_mode: 'local',
      effective_mode: 'local',
      recovery_required: false,
    } as unknown as opensolenApi.TerminalIsolationStatus);

    const { default: App } = await import('../App');
    render(<App />);

    await waitFor(() => {
      expect(statusIdx).toBeGreaterThanOrEqual(2);
    });
    expect(screen.queryByText(/Unlock OpenSolen/i)).not.toBeInTheDocument();
    expect(invokeMock).toHaveBeenCalledWith('get_desktop_bootstrap');
    expect(fetchMock).toHaveBeenCalledWith(
      `${apiBase}/api/auth/desktop-exchange`,
      expect.objectContaining({ method: 'POST' })
    );
  });
});
