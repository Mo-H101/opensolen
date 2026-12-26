import React from 'react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { SettingsView } from '../components/SettingsView';
import * as opensolenApi from '../api/opensolen';

const TS_IP_URL = ['http:/', '100.100.175.44:8080'].join('/');
const LAN_URL = ['http:/', '172.30.70.170:8080'].join('/');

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
    remote_access_enabled: true,
    opensolen_host: '0.0.0.0',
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
    groq_api_key: { configured: true, last4: 'abcd' },
    google_api_key: { configured: false, last4: null },
    openrouter_api_key: { configured: false, last4: null },
    nvidia_api_key: { configured: false, last4: null },
    remote_passphrase: { configured: true, last4: null },
  },
};

function stubCommonSettingsApis(remoteInfo: opensolenApi.RemoteAccessNetworkInfo) {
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
    key_count: 1,
    keys: ['groq_api_key'],
  } as unknown as opensolenApi.VaultStatusResponse);
  vi.spyOn(opensolenApi, 'getAboutInfo').mockResolvedValue({
    version: '2.0.0',
    license: 'Apache-2.0',
    telemetry_enabled: false,
    catalog_sync_disabled: true,
    model_cards: [],
  } as unknown as opensolenApi.AboutInfoResponse);
  vi.spyOn(opensolenApi, 'fetchRemoteAccessInfo').mockResolvedValue(remoteInfo);
}

describe('Task AG Fixes (Tailscale IP Isolation & Remote Access QR Tabs)', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('shows Tailscale 100.x IP on Tailscale tab and LAN 172.30.x IP on Same Wi-Fi tab', async () => {
    stubCommonSettingsApis({
      remote_access_enabled: true,
      passphrase_configured: true,
      bind_host: '0.0.0.0',
      active_bind_host: '0.0.0.0',
      configured_bind_host: '0.0.0.0',
      port: 8080,
      restart_required_for_bind: false,
      tailscale_ip: '100.100.175.44',
      tailscale_url: TS_IP_URL,
      lan_ip: '172.30.70.170',
      lan_url: LAN_URL,
      tailscale: {
        installed: true,
        connected: true,
        ip: '100.100.175.44',
        ip_url: TS_IP_URL,
        dns_name: null,
        https_url: null,
        serve_active: false,
      },
      lan: {
        ip: '172.30.70.170',
        url: LAN_URL,
      },
      primary_url: TS_IP_URL,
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
      expect(screen.getByTestId('remote-access-active-url')).toHaveTextContent(TS_IP_URL);
    });
    expect(screen.getByTestId('remote-access-qr-svg')).toHaveAttribute('aria-label', `QR code for ${TS_IP_URL}`);

    fireEvent.click(screen.getByTestId('phone-url-tab-wifi'));
    await waitFor(() => {
      expect(screen.getByTestId('remote-access-active-url')).toHaveTextContent(LAN_URL);
    });
    expect(screen.getByTestId('remote-access-qr-svg')).toHaveAttribute('aria-label', `QR code for ${LAN_URL}`);

    fireEvent.click(screen.getByTestId('phone-url-tab-tailscale'));
    await waitFor(() => {
      expect(screen.getByTestId('remote-access-active-url')).toHaveTextContent(TS_IP_URL);
    });
  });

  it('never leaks LAN IP into the Tailscale tab when Tailscale is not detected', async () => {
    stubCommonSettingsApis({
      remote_access_enabled: true,
      passphrase_configured: true,
      bind_host: '0.0.0.0',
      active_bind_host: '0.0.0.0',
      configured_bind_host: '0.0.0.0',
      port: 8080,
      restart_required_for_bind: false,
      tailscale_ip: null,
      tailscale_url: null,
      lan_ip: '172.30.70.170',
      lan_url: LAN_URL,
      tailscale: {
        installed: false,
        connected: false,
        ip: null,
        ip_url: null,
        dns_name: null,
        https_url: null,
        serve_active: false,
      },
      lan: {
        ip: '172.30.70.170',
        url: LAN_URL,
      },
      primary_url: LAN_URL,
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

    // Initial load defaults to Wi-Fi when Tailscale is absent
    await waitFor(() => {
      expect(screen.getByTestId('remote-access-active-url')).toHaveTextContent(LAN_URL);
    });

    // Clicking Tailscale tab MUST NOT show 172.30.70.170 or claim "Tailscale IP detected"
    fireEvent.click(screen.getByTestId('phone-url-tab-tailscale'));
    await waitFor(() => {
      expect(screen.getByTestId('remote-access-empty-hint')).toHaveTextContent(
        /Tailscale not detected on this PC/i
      );
    });
    expect(screen.queryByTestId('remote-access-active-url')).toBeNull();
    expect(screen.queryByText(/Tailscale IP detected/i)).toBeNull();
  });
});
