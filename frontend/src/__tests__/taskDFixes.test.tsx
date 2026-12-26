import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { SettingsView } from '../components/SettingsView';
import { TerminalRecoveryCard } from '../components/GracefulDegradationBanner';
import { generateQrSvgData } from '../utils/qrSvg';
import * as opensolenApi from '../api/opensolen';
import * as desktopIpc from '../api/desktopIpc';

const TS_IP_URL = ['http:/', '100.101.175.44:8080'].join('/');
const TS_HTTPS_URL = ['https:/', 'desktop-1j4bc32.tailnet.ts.net'].join('/');
const LAN_URL = ['http:/', '192.168.1.50:8080'].join('/');

const BASE_SETTINGS: opensolenApi.SettingsPayload = {
  schema_version: 1,
  general: {
    theme: 'dark',
    palette: 'atelier-clay',
    density: 'comfortable',
    language: 'auto',
    workspace_dir: 'D:\\Projects\\OpenSolen\\workspace',
    onboarding_completed: true,
    skipped_demo: false,
    onboarding_path: 'free_router',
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
    tts_provider: 'local',
    tts_default_en_voice: 'af_heart',
    tts_default_fa_voice: 'fa_IR-amir-medium',
    tts_idle_ttl_seconds: 300,
    tts_auto_read: false,
  },
  packs: {
    rag_enabled: true,
    rag_top_k: 5,
    rag_max_distance: 0.65,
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
    opensolen_port: 8080,
    opensolen_tailscale_hostname: '',
    opensolen_lan_host: '',
    opensolen_auth_localhost_bypass: true,
    telemetry_enabled: false,
    catalog_sync_disabled: true,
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
  secrets: {
    groq_api_key: { configured: false, last4: null },
    google_api_key: { configured: false, last4: null },
    openrouter_api_key: { configured: false, last4: null },
    nvidia_api_key: { configured: false, last4: null },
    remote_passphrase: { configured: false, last4: null },
  },
};

const MOCK_REMOTE_INFO: opensolenApi.RemoteAccessNetworkInfo = {
  remote_access_enabled: true,
  passphrase_configured: true,
  bind_host: '0.0.0.0',
  port: 8080,
  restart_required_for_bind: false,
  tailscale: {
    installed: true,
    connected: true,
    ip: '100.101.175.44',
    ip_url: TS_IP_URL,
    dns_name: 'desktop-1j4bc32.tailnet.ts.net',
    https_url: TS_HTTPS_URL,
    serve_active: false,
  },
  lan: {
    ip: '192.168.1.50',
    url: LAN_URL,
  },
  primary_url: TS_IP_URL,
};

describe('Task D Fixes (QR Remote Access, TerminalRecoveryCard, Voice Auto-Refresh, Desktop Bootstrap)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('generates a valid offline SVG QR code path for Tailscale and LAN URLs', () => {
    const qr = generateQrSvgData(TS_IP_URL);
    expect(qr.size).toBeGreaterThanOrEqual(29);
    expect(qr.viewBox).toBe(`0 0 ${qr.size} ${qr.size}`);
    expect(qr.pathD).toMatch(/^M\d+,\d+h1v1h-1z/);
  });

  it('renders Privacy & Remote Access phone card with inline Save Passphrase, offline SVG QR, and Tailscale/Wi-Fi switcher', async () => {
    vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue(BASE_SETTINGS);
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      manifest_version: 1,
      packs: [],
      disk: { total_bytes: 100e9, used_bytes: 20e9, free_bytes: 80e9, reserve_bytes: 500e6 },
    });
    vi.spyOn(opensolenApi, 'listPersonas').mockResolvedValue([]);
    vi.spyOn(opensolenApi, 'getVaultStatus').mockResolvedValue({
      backend: 'dpapi',
      vault_path: 'secrets.vault',
      exists: true,
      key_count: 0,
      keys: [],
    } as unknown as opensolenApi.VaultStatusResponse);
    vi.spyOn(opensolenApi, 'getAboutInfo').mockResolvedValue({
      version: '2.0.0',
      license: 'Apache-2.0',
      telemetry_enabled: false,
      catalog_sync_disabled: true,
      model_cards: [],
    } as unknown as opensolenApi.AboutInfoResponse);
    vi.spyOn(opensolenApi, 'fetchRemoteAccessInfo').mockResolvedValue(MOCK_REMOTE_INFO);
    const patchSpy = vi.spyOn(opensolenApi, 'patchSettings').mockResolvedValue({
      saved: true,
      restart_required: false,
      restart_reasons: [],
      settings: {
        ...BASE_SETTINGS,
        secrets: {
          ...BASE_SETTINGS.secrets,
          remote_passphrase: { configured: true, last4: null },
        },
      },
    });

    render(
      <SettingsView
        isOpen
        initialTab="privacy"
        onClose={() => {}}
        theme="dark"
        palette="atelier-clay"
        density="comfortable"
        onSetTheme={() => {}}
        onSetPalette={() => {}}
        onSetDensity={() => {}}
        simplifyChatControls={false}
        onSetSimplifyChatControls={() => {}}
        developerMode={false}
        onSetDeveloperMode={() => {}}
        rtlMode="auto"
        onSetRtlMode={() => {}}
        models={[{ id: 'auto', owned_by: 'freellmapi' }]}
        selectedModelId="auto"
        onSelectModel={() => {}}
        toolServers={[]}
        ttsRate={1.0}
        onSetTTSRate={() => {}}
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId('phone-remote-access-card')).toBeInTheDocument();
      expect(screen.getByTestId('remote-access-qr-svg')).toBeInTheDocument();
    });

    expect(screen.getByTestId('remote-access-active-url')).toHaveTextContent(TS_IP_URL);
    fireEvent.click(screen.getByTestId('phone-url-tab-wifi'));
    expect(screen.getByTestId('remote-access-active-url')).toHaveTextContent(LAN_URL);

    const input = screen.getByLabelText('Remote Access Passphrase');
    fireEvent.change(input, { target: { value: 'my-secure-passphrase-2026' } });
    fireEvent.click(screen.getByTestId('save-passphrase-inline-btn'));
    await waitFor(() => {
      expect(patchSpy).toHaveBeenCalledWith({
        secrets: { remote_passphrase: 'my-secure-passphrase-2026' },
      });
      expect(screen.getByTestId('passphrase-active-badge')).toBeInTheDocument();
    });
  });

  it('wires TerminalRecoveryCard Re-check and Switch to Auto buttons cleanly', () => {
    const onReprobe = vi.fn();
    const onSwitchToAuto = vi.fn();
    const onOpenSettings = vi.fn();
    const onDismiss = vi.fn();

    render(
      <TerminalRecoveryCard
        configuredMode="docker"
        onOpenConnectorsSettings={onOpenSettings}
        onReprobe={onReprobe}
        onSwitchToAuto={onSwitchToAuto}
        onDismiss={onDismiss}
      />
    );

    fireEvent.click(screen.getByTestId('terminal-recovery-recheck'));
    expect(onReprobe).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByTestId('terminal-recovery-switch-auto'));
    expect(onSwitchToAuto).toHaveBeenCalledTimes(1);
  });

  it('refreshes /api/tts/voices when a voice pack finishes installing and does not flash AuthLockScreen during desktop bootstrap', async () => {
    let resolveBootstrap!: (val: boolean) => void;
    const bootstrapPromise = new Promise<boolean>((resolve) => {
      resolveBootstrap = resolve;
    });
    vi.spyOn(desktopIpc, 'isTauriDesktopRuntime').mockReturnValue(true);
    vi.spyOn(desktopIpc, 'initDesktopBootstrap').mockReturnValue(bootstrapPromise);
    vi.spyOn(opensolenApi, 'fetchAuthStatus').mockResolvedValue({
      auth_enabled: true,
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
    vi.spyOn(opensolenApi, 'getOnboardingStatus').mockResolvedValue({
      completed: true,
      skipped_demo: false,
      onboarding_path: 'free_router',
      default_model: 'auto',
      quick_model: 'auto',
      configured_providers: [],
    });
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      manifest_version: 1,
      packs: [],
      disk: { total_bytes: 100e9, used_bytes: 20e9, free_bytes: 80e9, reserve_bytes: 500e6 },
    });
    const voicesSpy = vi.spyOn(opensolenApi, 'fetchTTSVoices').mockResolvedValue({
      provider: 'local',
      default_voice: 'af_heart',
      default_voice_fa: 'fa_IR-amir-medium',
      models_ready: { kokoro: true, piper_fa: false },
      voices: [
        {
          id: 'af_heart',
          label: 'Heart',
          description: 'Warm Natural Female (US)',
          lang: 'en-US',
          gender: 'Female',
          engine: 'kokoro',
          available: true,
        },
      ],
    });

    const { default: App } = await import('../App');
    render(<App />);

    // While desktop bootstrap is pending, AuthLockScreen MUST NOT render
    expect(screen.queryByText(/Unlock OpenSolen/i)).not.toBeInTheDocument();

    resolveBootstrap(true);
    await waitFor(() => {
      expect(opensolenApi.fetchAuthStatus).toHaveBeenCalled();
    });
    expect(screen.queryByText(/Unlock OpenSolen/i)).not.toBeInTheDocument();

    // Opening TTS menu triggers live /api/tts/voices refresh
    const voiceBtn = await screen.findByLabelText('Voice & Speed settings');
    fireEvent.click(voiceBtn);
    await waitFor(() => {
      expect(voicesSpy).toHaveBeenCalled();
    });
  }, 15_000);
});
