import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ChatHeader } from '../ChatHeader';
import { MessageBubble } from '../MessageBubble';
import { ModelsProvidersTab } from '../settings/ModelsProvidersTab';
import type { ModelItem, ProviderKeyItem, PlatformDirectoryEntry, SettingsPayload } from '../../api/opensolen';
import type { UIMessage } from '../../types/chat';

const mockApi = vi.hoisted(() => ({
  fetchProviderKeys: vi.fn(),
  fetchProviderDirectory: vi.fn(),
  toggleProviderKey: vi.fn(),
  deleteProviderKey: vi.fn(),
  checkSingleProviderKey: vi.fn(),
  checkAllProvidersAvailability: vi.fn(),
  resetAllProviderCooldowns: vi.fn(),
  addProviderKey: vi.fn(),
  patchSettings: vi.fn(),
  muteRouterModel: vi.fn(),
  validateProviderKey: vi.fn(),
  importKeys: vi.fn(),
  importEnvToVault: vi.fn(),
  resolveApiUrl: vi.fn((p: string) => p),
}));

vi.mock('../../api/opensolen', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../api/opensolen')>();
  return {
    ...actual,
    ...mockApi,
  };
});

const baseSettings: SettingsPayload = {
  general: {
    user_display_name: 'Tester',
    theme: 'dark',
    palette: 'doomsday-parchment',
    density: 'comfortable',
    default_mode: 'auto',
    workspace_dir: 'D:\\Projects\\OpenSolen',
    recent_workspace_folders: [],
    onboarding_completed: true,
    skipped_demo: false,
    onboarding_path: 'quick',
  },
  models: {
    default_model: 'auto',
    quick_model: 'auto',
    model_routing_enabled: true,
    auto_check_cooldowns: true,
    active_provider: 'free_router',
    ollama_base_url: 'http://127.0.0.1:11434',
    lmstudio_base_url: 'http://127.0.0.1:1234/v1',
    custom_provider_name: '',
    custom_base_url: '',
  },
  voice: {
    tts_provider: 'local',
    tts_default_en_voice: 'auto',
    tts_default_fa_voice: 'auto',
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
    duckduckgo_label: 'DuckDuckGo',
    searxng_url: '',
    terminal_isolation_mode: 'local',
    terminal_docker_image: 'python:3.12-slim',
    terminal_docker_network: 'none',
    terminal_wsl_distro: '',
    mcp_servers_readonly: true,
  },
  privacy: {
    telemetry_enabled: false,
    cross_chat_memory_enabled: true,
    personal_intelligence_enabled: true,
    catalog_sync_disabled: false,
  },
  about: {
    telemetry_enabled: false,
    catalog_sync_disabled: false,
  },
  secrets: {},
} as unknown as SettingsPayload;

const sixKeys: ProviderKeyItem[] = [
  {
    id: 1,
    platform: 'groq',
    provider_label: 'Groq',
    label: 'Primary',
    masked_key: 'gsk_...1111',
    enabled: true,
    raw_status: 'healthy',
    capacity_status: 'ready',
    unroutable: false,
    resume_at: null,
    cooldown_label: null,
    last_checked_at: null,
    last_healthy_at: null,
    last_health_error: null,
    model_count: 5,
  },
  {
    id: 2,
    platform: 'google',
    provider_label: 'Gemini',
    label: 'Paused Key',
    masked_key: 'AIza...2222',
    enabled: false,
    raw_status: 'healthy',
    capacity_status: 'paused',
    unroutable: false,
    resume_at: null,
    cooldown_label: null,
    last_checked_at: null,
    last_healthy_at: null,
    last_health_error: null,
    model_count: 4,
  },
  {
    id: 3,
    platform: 'openrouter',
    provider_label: 'OpenRouter',
    label: 'Free Pool',
    masked_key: 'sk-o...3333',
    enabled: true,
    raw_status: 'rate_limited',
    capacity_status: 'cooldown',
    unroutable: false,
    resume_at: '2026-12-28T12:00:00Z',
    cooldown_label: 'Resets in 8m',
    last_checked_at: null,
    last_healthy_at: null,
    last_health_error: null,
    model_count: 12,
  },
  {
    id: 4,
    platform: 'nvidia',
    provider_label: 'NVIDIA NIM',
    label: 'Expired',
    masked_key: 'nvap...4444',
    enabled: true,
    raw_status: 'invalid',
    capacity_status: 'invalid',
    unroutable: false,
    resume_at: null,
    cooldown_label: null,
    last_checked_at: null,
    last_healthy_at: null,
    last_health_error: '401 Unauthorized',
    model_count: 8,
  },
  {
    id: 5,
    platform: 'cerebras',
    provider_label: 'Cerebras',
    label: 'Fast',
    masked_key: 'csk-...5555',
    enabled: true,
    raw_status: 'healthy',
    capacity_status: 'ready',
    unroutable: false,
    resume_at: null,
    cooldown_label: null,
    last_checked_at: null,
    last_healthy_at: null,
    last_health_error: null,
    model_count: 3,
  },
  {
    id: 6,
    platform: 'zhipu',
    provider_label: 'Zhipu',
    label: 'Zero Models',
    masked_key: 'zhip...6666',
    enabled: true,
    raw_status: 'healthy',
    capacity_status: 'invalid',
    unroutable: true,
    resume_at: null,
    cooldown_label: null,
    last_checked_at: null,
    last_healthy_at: null,
    last_health_error: null,
    model_count: 0,
  },
];

const sampleDirectory: PlatformDirectoryEntry[] = [
  {
    id: 'groq',
    display_name: 'Groq',
    category: 'chat',
    description: 'Ultra-fast Llama & Qwen inference.',
    requires_key: true,
    key_url: '',
    popular: true,
    model_count: 5,
    configured_key_count: 1,
    keyless_available: false,
    search_engines_count: 0,
    decision_models_count: 0,
  },
  {
    id: 'kilo',
    display_name: 'Kilo',
    category: 'keyless',
    description: 'Keyless anonymous chat gateway.',
    requires_key: false,
    key_url: '',
    popular: true,
    model_count: 3,
    configured_key_count: 0,
    keyless_available: true,
    search_engines_count: 0,
    decision_models_count: 0,
  },
  {
    id: 'tavily',
    display_name: 'Tavily',
    category: 'search',
    description: 'AI-optimized web search API.',
    requires_key: true,
    key_url: '',
    popular: true,
    model_count: 0,
    configured_key_count: 0,
    keyless_available: false,
    search_engines_count: 1,
    decision_models_count: 0,
  },
];

describe('Pass 2 — Overhauled Settings, Model Picker & Reply Fallback Trail', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.localStorage.clear();
    mockApi.fetchProviderKeys.mockResolvedValue({
      keys: sixKeys,
      total_keys: 6,
      ready_count: 2,
      paused_count: 1,
      cooldown_count: 1,
      invalid_count: 2,
      any_cooling: true,
      auto_check_cooldowns: true,
    });
    mockApi.fetchProviderDirectory.mockResolvedValue({
      total: 122,
      platforms: sampleDirectory,
    });
    mockApi.toggleProviderKey.mockResolvedValue({ id: 1, enabled: false });
    mockApi.checkAllProvidersAvailability.mockResolvedValue({
      ok: true,
      keys: sixKeys,
      total_keys: 6,
      ready_count: 2,
      paused_count: 1,
      cooldown_count: 0,
      invalid_count: 2,
      any_cooling: false,
      auto_check_cooldowns: true,
    });
    mockApi.resetAllProviderCooldowns.mockResolvedValue({ ok: true });
    mockApi.muteRouterModel.mockResolvedValue({ id: 103, enabled: false });
    mockApi.patchSettings.mockResolvedValue({ settings: baseSettings });
  });

  it('Settings shows ALL 6 configured keys, 4-state pills, pause toggle, cooldown controls, and searchable directory', async () => {
    render(
      <ModelsProvidersTab
        settings={baseSettings}
        models={[]}
        selectedModelId="auto"
        probes={null}
        vaultStatus={null}
        onSelectModel={vi.fn()}
        onModelsRefresh={vi.fn()}
        onSettingsUpdated={vi.fn()}
        onRescanLocal={vi.fn().mockResolvedValue(undefined)}
        onSaveStatus={vi.fn()}
        onRestartNeeded={vi.fn()}
      />
    );

    // All 6 keys must be rendered (never truncated to 3)
    await waitFor(() => {
      expect(screen.getByTestId('router-key-row-1')).toBeInTheDocument();
      expect(screen.getByTestId('router-key-row-6')).toBeInTheDocument();
    });
    expect(screen.getByTestId('key-status-pill-1')).toHaveTextContent('Ready');
    expect(screen.getByTestId('key-status-pill-2')).toHaveTextContent('Paused');
    expect(screen.getByTestId('key-status-pill-3')).toHaveTextContent('Cooldown · Resets in 8m');
    expect(screen.getByTestId('key-status-pill-4')).toHaveTextContent('Invalid Key');
    expect(screen.getByTestId('key-status-pill-6')).toHaveTextContent('Unroutable');

    // Non-destructive pause toggle on key #1
    fireEvent.click(screen.getByTestId('key-pause-toggle-1'));
    await waitFor(() => {
      expect(mockApi.toggleProviderKey).toHaveBeenCalledWith(1, false);
    });

    // Header cooldown actions visible when cooling
    expect(screen.getByTestId('check-availability-now-btn')).toBeInTheDocument();
    expect(screen.getByTestId('reset-all-cooldowns-btn')).toBeInTheDocument();

    // Searchable directory filters cleanly
    const searchInput = screen.getByTestId('provider-directory-search');
    fireEvent.change(searchInput, { target: { value: 'tavily' } });
    expect(screen.getByTestId('directory-platform-card-tavily')).toBeInTheDocument();
    expect(screen.queryByTestId('directory-platform-card-groq')).not.toBeInTheDocument();
    expect(screen.queryByTestId('directory-platform-card-sambanova')).not.toBeInTheDocument();
  });

  it('Model Picker defaults Ready only on, separates Ollama Cloud vs Local Ollama, and supports filters + Mute', async () => {
    const models: ModelItem[] = [
      {
        id: 'auto',
        name: 'Auto Router',
        owned_by: 'OpenSolen Auto Router',
        platform: 'auto',
        provider_label: 'Auto Router',
        execution_status: 'ready',
      },
      {
        id: 'ollama/llama3.2:3b',
        name: 'llama3.2:3b',
        owned_by: 'Local Ollama',
        platform: 'local_ollama',
        provider: 'local_ollama',
        provider_label: 'Local Ollama',
        source: 'local_ollama',
        execution_status: 'ready',
      },
      {
        id: 'ollama/qwen3-coder:480b',
        name: 'Qwen3-Coder 480B (Ollama)',
        owned_by: 'Ollama Cloud',
        platform: 'ollama',
        provider: 'ollama',
        provider_label: 'Ollama Cloud',
        source: 'router',
        execution_status: 'needs_key',
      },
      {
        id: 'groq/llama-3.3-70b-versatile',
        name: 'Llama 3.3 70B',
        owned_by: 'Groq',
        platform: 'groq',
        provider_label: 'Groq',
        execution_status: 'ready',
        router_model_id: 101,
      },
      {
        id: 'openrouter/qwen-free',
        name: 'Qwen Free',
        owned_by: 'OpenRouter',
        platform: 'openrouter',
        provider_label: 'OpenRouter',
        execution_status: 'cooldown',
        cooldown_label: 'Resets in 5m',
        router_model_id: 102,
      },
      {
        id: 'nvidia/retired-model',
        name: 'Retired Model',
        owned_by: 'NVIDIA NIM',
        platform: 'nvidia',
        provider_label: 'NVIDIA NIM',
        execution_status: 'invalid',
        router_model_id: 103,
      },
    ];

    const onRefreshModels = vi.fn();
    render(
      <ChatHeader
        isDark={true}
        sidebarOpen={true}
        onOpenSidebar={vi.fn()}
        onOpenMobileDrawer={vi.fn()}
        models={models}
        selectedModelId="auto"
        onSelectModel={vi.fn()}
        onRefreshModels={onRefreshModels}
        escalate={false}
        onToggleEscalate={vi.fn()}
        activeConversation={null}
        currentNotebook={null}
        onEditNotebook={vi.fn()}
        onExportChat={vi.fn()}
        onExportNotebook={vi.fn()}
        onOpenCommandPalette={vi.fn()}
        onNewChat={vi.fn()}
      />
    );

    // Open model picker popover — Ready only defaults to true, hiding needs_key / cooldown / invalid
    fireEvent.click(screen.getByRole('button', { name: /Model selector/i }));

    await waitFor(() => {
      expect(screen.getByTestId('model-origin-badge-groq/llama-3.3-70b-versatile')).toHaveTextContent('Groq');
      expect(screen.getByTestId('model-origin-badge-ollama/llama3.2:3b')).toHaveTextContent('Local Ollama');
    });
    expect(screen.queryByTestId('model-origin-badge-ollama/qwen3-coder:480b')).not.toBeInTheDocument();
    expect(screen.queryByTestId('model-origin-badge-openrouter/qwen-free')).not.toBeInTheDocument();

    // Check Availability button visible because a cooling model exists
    expect(screen.getByTestId('model-picker-check-availability')).toBeInTheDocument();

    // Turn OFF "Ready only" -> reveals Ollama Cloud (distinct from LOCAL — OLLAMA), cooling, and invalid models
    fireEvent.click(screen.getByTestId('model-filter-ready-only'));
    await waitFor(() => {
      expect(screen.getByTestId('model-origin-badge-ollama/qwen3-coder:480b')).toHaveTextContent('Ollama Cloud');
      expect(screen.getByTestId('model-origin-badge-openrouter/qwen-free')).toHaveTextContent('OpenRouter');
      expect(screen.getByTestId('model-origin-badge-nvidia/retired-model')).toHaveTextContent('NVIDIA NIM');
    });

    // Toggle "Hide invalid" -> hides retired-model & needs_key while keeping cooling & ready
    fireEvent.click(screen.getByTestId('model-filter-hide-invalid'));
    expect(screen.queryByTestId('model-origin-badge-nvidia/retired-model')).not.toBeInTheDocument();
    expect(screen.queryByTestId('model-origin-badge-ollama/qwen3-coder:480b')).not.toBeInTheDocument();
    expect(screen.getByTestId('model-origin-badge-openrouter/qwen-free')).toBeInTheDocument();

    // Un-toggle "Hide invalid" -> retired-model returns with one-click Mute button
    fireEvent.click(screen.getByTestId('model-filter-hide-invalid'));
    const muteBtn = screen.getByTestId('mute-invalid-model-nvidia/retired-model');
    fireEvent.click(muteBtn);
    await waitFor(() => {
      expect(mockApi.muteRouterModel).toHaveBeenCalledWith(103, false);
    });
  });

  it('MessageBubble renders human-readable fallback trail chip + tooltip and inline cooldown recovery actions on rate-limit error', async () => {
    const fallbackMsg: UIMessage = {
      id: 'msg-fallback-1',
      role: 'assistant',
      content: 'Here is your answer.',
      routedVia: 'groq/llama-3.3-70b-versatile',
      servedProvider: 'Groq',
      servedModel: 'llama-3.3-70b-versatile',
      fallbackAttempts: 1,
      fallbackTrailSummary: 'OpenRouter rate-limited → served by Groq',
      timestamp: '11:30 AM',
    };

    const { rerender } = render(
      <MessageBubble
        msg={fallbackMsg}
        idx={1}
        isDark={true}
        isLastStreaming={false}
        isGenerating={false}
        agentMode={false}
        deepThink={false}
        pendingApproval={null}
        editingMsgId={null}
        editingMsgDraft=""
        copiedMsgId={null}
        onCopy={vi.fn()}
        onStartEdit={vi.fn()}
        onEditingDraftChange={vi.fn()}
        onCancelEdit={vi.fn()}
        onSubmitEdit={vi.fn()}
        onRegenerate={vi.fn()}
        onFeedback={vi.fn()}
        onSwitchBranch={vi.fn()}
        onApprovalDecision={vi.fn()}
        onPreviewArtifact={vi.fn()}
      />
    );

    const badge = screen.getByTestId('fallback-trail-badge');
    expect(badge).toHaveTextContent('Auto-switched to Groq');
    fireEvent.click(badge);
    expect(screen.getByTestId('fallback-trail-tooltip')).toHaveTextContent(
      'OpenRouter rate-limited → served by Groq'
    );

    // Rate-limit error banner shows Check Availability & Retry + Reset Cooldown
    const onRegenerate = vi.fn();
    const errorMsg: UIMessage = {
      id: 'msg-err-1',
      role: 'assistant',
      content: 'Your active free-tier provider hit a temporary rate limit / cooldown.',
      isError: true,
      timestamp: '11:31 AM',
    };

    rerender(
      <MessageBubble
        msg={errorMsg}
        idx={1}
        isDark={true}
        isLastStreaming={false}
        isGenerating={false}
        agentMode={false}
        deepThink={false}
        pendingApproval={null}
        editingMsgId={null}
        editingMsgDraft=""
        copiedMsgId={null}
        onCopy={vi.fn()}
        onStartEdit={vi.fn()}
        onEditingDraftChange={vi.fn()}
        onCancelEdit={vi.fn()}
        onSubmitEdit={vi.fn()}
        onRegenerate={onRegenerate}
        onFeedback={vi.fn()}
        onSwitchBranch={vi.fn()}
        onApprovalDecision={vi.fn()}
        onPreviewArtifact={vi.fn()}
      />
    );

    expect(screen.getByTestId('rate-limit-recovery-banner')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('reset-cooldown-retry-btn'));
    await waitFor(() => {
      expect(mockApi.resetAllProviderCooldowns).toHaveBeenCalledTimes(1);
      expect(onRegenerate).toHaveBeenCalledWith(1);
    });
  });
});
