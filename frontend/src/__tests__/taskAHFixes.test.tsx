import React, { StrictMode } from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { SettingsView } from '../components/SettingsView';
import * as opensolenApi from '../api/opensolen';

const MOCK_SETTINGS: opensolenApi.SettingsPayload = {
  schema_version: 1,
  general: {
    theme: 'system',
    density: 'comfortable',
    language: 'auto',
    user_display_name: 'Tester',
    workspace_dir: 'D:\\Projects\\OpenSolen\\workspace',
    recent_workspace_folders: ['D:\\Projects\\OpenSolen\\workspace'],
    onboarding_completed: true,
    skipped_demo: false,
    onboarding_path: 'free_router',
    simplify_chat_controls: true,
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
    model_routes: {
      general: 'auto',
      coding: 'auto',
      research: 'auto',
      tutor: 'auto',
      agent: 'auto',
      heavy: 'auto',
      vision: 'auto',
      vision_heavy: 'auto',
    },
  },
  voice: {
    tts_provider: 'auto',
    tts_default_en_voice: 'af_heart',
    tts_default_fa_voice: 'fa_IR-amir-medium',
    tts_idle_ttl_seconds: 120,
    tts_auto_read: false,
  },
  packs: {
    rag_enabled: true,
    rag_top_k: 5,
    rag_max_distance: 1.5,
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
    opensolen_port: 8080,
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
    chat_attachment_ttl_days: 7,
    memory_watcher_enabled: true,
    memory_vector_enabled: false,
    memory_auto_approve_writes: true,
    auto_backup_enabled: false,
  },
  about: {
    catalog_sync_disabled: true,
    telemetry_enabled: false,
  },
  secrets: {
    groq_api_key: { configured: false, last4: null },
    google_api_key: { configured: false, last4: null },
    openrouter_api_key: { configured: false, last4: null },
    nvidia_api_key: { configured: false, last4: null },
    openai_api_key: { configured: false, last4: null },
    anthropic_api_key: { configured: false, last4: null },
    deepseek_api_key: { configured: false, last4: null },
    custom_api_key: { configured: false, last4: null },
    you_api_key: { configured: false, last4: null },
    tavily_api_key: { configured: false, last4: null },
    brave_api_key: { configured: false, last4: null },
    remote_passphrase: { configured: false, last4: null },
  },
};

describe('Task AH — Frontend Regression Gates (G-07 Fetch-Loop Ceiling & G-08 Live Model Refresh)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue(MOCK_SETTINGS);
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      packs: [],
      disk: { free_bytes: 10_000_000_000, reserve_bytes: 500_000_000, usable_bytes: 9_500_000_000 },
    } as unknown as Awaited<ReturnType<typeof opensolenApi.listPacks>>);
    vi.spyOn(opensolenApi, 'listPersonas').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'getVaultStatus').mockResolvedValue({
      exists: true,
      protector: 'win32_dpapi',
      key_epoch: 1,
      key_count: 0,
      keys: [],
      legacy_env_secret_count: 0,
    } as unknown as opensolenApi.VaultStatusResponse);
    vi.spyOn(opensolenApi, 'getAboutInfo').mockResolvedValue({
      version: '2.0.0',
      license: 'Apache-2.0',
      telemetry_enabled: false,
      catalog_sync_disabled: true,
    } as unknown as opensolenApi.AboutInfoResponse);
    vi.spyOn(opensolenApi, 'getOnboardingProbes').mockResolvedValue({
      probes: {
        ollama: { running: false, models: [], base_url: 'http://127.0.0.1:11434' },
        lmstudio: { running: false, models: [], base_url: 'http://127.0.0.1:1234/v1' },
      },
      recommended_path: 'free_router',
      timeout_ms: 1500,
    } as unknown as opensolenApi.HostProbesResponse);
    vi.spyOn(opensolenApi, 'fetchRemoteAccessInfo').mockResolvedValue({
      bind_host: '127.0.0.1',
      port: 8080,
      passphrase_configured: false,
      restart_required_for_bind: false,
      tailscale: { installed: false, logged_in: false, https_url: null, ip_url: null, hostname: null },
      lan: { url: null, ip: null },
    } as unknown as Awaited<ReturnType<typeof opensolenApi.fetchRemoteAccessInfo>>);
  });

  it('G-07: SettingsView in StrictMode with unstable onTerminalStatusChange never loops /api/terminal/status (<= 2 calls)', async () => {
    const terminalSpy = vi.spyOn(opensolenApi, 'fetchTerminalStatus').mockResolvedValue({
      configured_mode: 'local',
      effective_mode: 'local',
      docker_available: false,
      wsl_available: false,
      recovery_required: false,
    } as opensolenApi.TerminalIsolationStatus);

    // Deliberately pass a fresh inline callback on every parent re-render (reproduces the 66x loop bug!)
    function Harness() {
      const [, setTick] = React.useState(0);
      return (
        <SettingsView
          isOpen={true}
          initialTab="connectors"
          onClose={() => {}}
          theme="system"
          palette="atelier-clay"
          density="comfortable"
          onSetTheme={() => {}}
          onSetPalette={() => {}}
          onSetDensity={() => {}}
          simplifyChatControls={true}
          onSetSimplifyChatControls={() => {}}
          developerMode={false}
          onSetDeveloperMode={() => {}}
          rtlMode="auto"
          onSetRtlMode={() => {}}
          models={[{ id: 'auto', owned_by: 'Model Router' }]}
          selectedModelId="auto"
          onSelectModel={() => {}}
          toolServers={[]}
          onToggleToolServer={async () => {}}
          onReconnectToolServer={async () => {}}
          ttsRate={1.0}
          onSetTTSRate={() => {}}
          onTerminalStatusChange={() => {
            setTick((n) => n + 1);
          }}
        />
      );
    }

    render(
      <StrictMode>
        <Harness />
      </StrictMode>
    );

    await waitFor(() => {
      expect(terminalSpy).toHaveBeenCalled();
    });

    // Wait 150ms to confirm no runaway re-fetch loop occurs
    await new Promise((r) => setTimeout(r, 150));

    // In React StrictMode double-invocation, at most 2 calls are permitted (never 66x!)
    expect(terminalSpy.mock.calls.length).toBeLessThanOrEqual(2);
  });

  it('G-08: Saving a provider API key in SettingsView immediately triggers onModelsRefresh without page reload', async () => {
    vi.spyOn(opensolenApi, 'validateProviderKey').mockResolvedValue({
      valid: true,
      provider: 'groq',
      message: 'Valid Groq key',
    } as opensolenApi.ValidateKeyResponse);

    vi.spyOn(opensolenApi, 'patchSettings').mockResolvedValue({
      settings: {
        ...MOCK_SETTINGS,
        secrets: {
          ...MOCK_SETTINGS.secrets,
          groq_api_key: { configured: true, last4: '1234' },
        },
      },
      restart_required: false,
      restart_reasons: [],
      router_sync: { synced: true, platforms: ['groq'] },
    } as unknown as Awaited<ReturnType<typeof opensolenApi.patchSettings>>);

    const onModelsRefresh = vi.fn().mockResolvedValue(undefined);

    render(
      <SettingsView
        isOpen={true}
        initialTab="models"
        onClose={() => {}}
        theme="system"
        palette="atelier-clay"
        density="comfortable"
        onSetTheme={() => {}}
        onSetPalette={() => {}}
        onSetDensity={() => {}}
        simplifyChatControls={true}
        onSetSimplifyChatControls={() => {}}
        developerMode={false}
        onSetDeveloperMode={() => {}}
        rtlMode="auto"
        onSetRtlMode={() => {}}
        models={[{ id: 'auto', owned_by: 'Model Router' }]}
        selectedModelId="auto"
        onSelectModel={() => {}}
        onModelsRefresh={onModelsRefresh}
        toolServers={[]}
        onToggleToolServer={async () => {}}
        onReconnectToolServer={async () => {}}
        ttsRate={1.0}
        onSetTTSRate={() => {}}
      />
    );

    // Open Groq slide-over drawer from summary row, enter API key, and save
    const groqRow = await screen.findByTestId('provider-row-groq');
    const configureBtn = groqRow.querySelector('button') as HTMLButtonElement;
    fireEvent.click(configureBtn);

    const groqInput = await screen.findByPlaceholderText(/gsk_/i);
    fireEvent.change(groqInput, { target: { value: 'gsk_test_key_value_1234' } });

    const saveBtn = await screen.findByRole('button', { name: /save key/i });
    fireEvent.click(saveBtn);

    await waitFor(() => {
      expect(onModelsRefresh).toHaveBeenCalledTimes(1);
    });
  });
});
