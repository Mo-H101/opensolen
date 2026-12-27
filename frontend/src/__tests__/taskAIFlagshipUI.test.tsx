import React, { StrictMode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { SettingsView } from '../components/SettingsView';
import { UpdateStatusPill } from '../components/UpdateStatusPill';
import {
  MAX_BUG_REPORT_URL_LENGTH,
  buildGitHubBugReportUrl,
  buildSafeEnvironmentSummary,
} from '../utils/bugReport';

function buildSettingsJson() {
  return {
    schema_version: 1,
    general: {
      theme: 'dark',
      palette: 'atelier-clay',
      density: 'comfortable',
      chat_width: 'default',
      font_scale: 'md',
      language: 'auto',
      user_display_name: 'Alex',
      simplify_chat_controls: true,
      workspace_dir: 'D:\\Projects\\OpenSolen\\workspace',
      onboarding_completed: true,
      skipped_demo: false,
      onboarding_path: 'free_tier',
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
      tts_provider: 'kokoro',
      tts_default_en_voice: 'af_heart',
      tts_default_fa_voice: 'fa_IR-amir-medium',
      tts_idle_ttl_seconds: 180,
      tts_auto_read: false,
    },
    packs: {
      rag_enabled: true,
      rag_top_k: 6,
      rag_max_distance: 0.75,
      playwright_enabled: false,
      pdf_direct_read_max_tokens: 12000,
    },
    connectors: {
      search_provider: 'duckduckgo',
      duckduckgo_label: 'Experimental Keyless Search (unofficial; low-volume personal use)',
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
      cross_chat_memory_enabled: true,
      personal_intelligence_enabled: true,
      memory_workspace_strict: false,
    },
    data: {
      chat_attachment_ttl_days: 30,
      memory_watcher_enabled: true,
      memory_vector_enabled: true,
      memory_auto_approve_writes: true,
      auto_backup_enabled: false,
    },
    updates: {
      auto_check: true,
      auto_download: false,
      last_checked_at: null,
    },
    about: {
      catalog_sync_disabled: true,
      telemetry_enabled: false,
    },
    secrets: {
      groq_api_key: { configured: true, last4: '1234' },
    },
  };
}

function mockSettingsFetch() {
  const getCounts: Record<string, number> = {};
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const rawUrl = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
    const method = (init?.method || 'GET').toUpperCase();
    const path = rawUrl.replace(/^https?:\/\/[^/]+/, '').split('?')[0];

    if (method === 'GET' && path.startsWith('/api/')) {
      getCounts[path] = (getCounts[path] || 0) + 1;
    }

    const okJson = (data: unknown) =>
      new Response(JSON.stringify(data), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });

    if (path === '/api/settings') return okJson(buildSettingsJson());
    if (path === '/api/about') {
      return okJson({
        name: 'OpenSolen',
        version: '2.1.0',
        license: 'Apache-2.0',
        creator: 'Mo-H101',
        repo_url: 'https://github.com/Mo-H101/opensolen',
        discussions_url: 'https://github.com/Mo-H101/opensolen/discussions',
        issues_url: 'https://github.com/Mo-H101/opensolen/issues/new',
        release_notes: '## OpenSolen v2.1.0\n- Flagship Settings',
        telemetry_enabled: false,
        catalog_sync_disabled: true,
        installed_pack_model_cards: [],
        licenses_summary: { core: 'Apache-2.0', optional_packs: [] },
      });
    }
    if (path === '/api/personas') {
      return okJson({
        personas: [
          {
            id: 'coder',
            name: 'Senior Engineer',
            description: 'Pragmatic code reviewer and architect',
            system_prompt: 'You are a pragmatic senior software engineer.',
            model: 'auto',
            temperature: 0.4,
            builtin: true,
          },
          {
            id: 'writer',
            name: 'Editorial Writer',
            description: 'Crisp prose and documentation',
            system_prompt: 'Write clearly and concisely.',
            model: 'auto',
            temperature: 0.7,
            builtin: false,
          },
        ],
      });
    }
    if (path === '/api/packs') return okJson({ packs: [], disk: { free_gb: 80, total_gb: 500 } });
    if (path === '/api/onboarding/probes') {
      return okJson({
        ollama: { reachable: false, models: [] },
        lm_studio: { reachable: false, models: [] },
      });
    }
    if (path === '/api/settings/vault' || path === '/api/security/vault') {
      return okJson({ backend: 'DPAPI', encrypted: true, count: 1 });
    }
    if (path === '/api/network/remote-access') {
      return okJson({ lan_url: '', tailscale_url: '' });
    }
    if (path === '/api/terminal/status') {
      return okJson({ active_mode: 'local', docker_available: false, wsl_available: false });
    }
    return okJson({});
  });

  vi.stubGlobal('fetch', fetchMock);
  return { fetchMock, getCounts };
}

function baseSettingsProps(overrides: Partial<React.ComponentProps<typeof SettingsView>> = {}) {
  return {
    isOpen: true,
    initialTab: 'general' as const,
    onClose: vi.fn(),
    theme: 'dark' as const,
    palette: 'atelier-clay' as const,
    density: 'comfortable' as const,
    onSetTheme: vi.fn(),
    onSetPalette: vi.fn(),
    onSetDensity: vi.fn(),
    simplifyChatControls: true,
    onSetSimplifyChatControls: vi.fn(),
    developerMode: false,
    onSetDeveloperMode: vi.fn(),
    rtlMode: 'auto' as const,
    onSetRtlMode: vi.fn(),
    models: [{ id: 'llama-3.3-70b', name: 'Llama 3.3 70B', provider: 'groq', owned_by: 'groq' }],
    selectedModelId: 'auto',
    onSelectModel: vi.fn(),
    onModelsRefresh: vi.fn(),
    toolServers: [],
    onToggleToolServer: vi.fn(),
    onReconnectToolServer: vi.fn(),
    onOpenMemoryDrawer: vi.fn(),
    ttsRate: 1.0,
    onSetTTSRate: vi.fn(),
    ...overrides,
  };
}

describe('Task AI — Flagship 7-Tab Settings, 6-State Update Pill & Redacted Bug Reports', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('renders 7 clean tabs, keeps Personas progressive-disclosure (0 inline textareas), and Esc closes drawer & restores focus', async () => {
    mockSettingsFetch();
    const onClose = vi.fn();
    render(<SettingsView {...baseSettingsProps({ initialTab: 'personas', onClose })} />);

    await waitFor(() => {
      expect(screen.getByTestId('persona-summary-row-coder')).toBeInTheDocument();
    });

    // Verify all 7 flagship navigation tabs exist
    const expectedTabs = [
      'settings-tab-general',
      'settings-tab-appearance',
      'settings-tab-models',
      'settings-tab-personas',
      'settings-tab-connectors',
      'settings-tab-memory_privacy',
      'settings-tab-about',
    ];
    for (const id of expectedTabs) {
      expect(screen.getByTestId(id)).toBeInTheDocument();
    }

    // Strict progressive disclosure: ZERO <textarea> editors on the main Personas page
    expect(document.querySelectorAll('textarea').length).toBe(0);

    // Click Edit on the first persona row -> opens 480px Slide-Over Drawer with System Prompt textarea
    const coderRow = screen.getByTestId('persona-summary-row-coder');
    const editBtn = within(coderRow).getByRole('button', { name: /Edit/i });
    expect(editBtn).toBeTruthy();
    fireEvent.click(editBtn);

    await waitFor(() => {
      expect(screen.getByTestId('persona-editor-drawer')).toBeInTheDocument();
    });
    expect(screen.getByLabelText('System Prompt')).toBeInTheDocument();

    // Pressing Esc closes the Slide-Over Drawer first WITHOUT closing Settings
    fireEvent.keyDown(window, { key: 'Escape' });

    await waitFor(() => {
      expect(screen.queryByTestId('persona-editor-drawer')).not.toBeInTheDocument();
    });
    expect(onClose).not.toHaveBeenCalled();

    // Focus returns to the originating row button
    await waitFor(() => {
      expect(document.activeElement).toBe(editBtn);
    });
  });

  it('G-07: traversing all 7 redesigned Settings tabs in StrictMode calls every GET /api/* route <= 2 times', async () => {
    const { getCounts } = mockSettingsFetch();

    render(
      <StrictMode>
        <SettingsView
          {...baseSettingsProps({
            onTerminalStatusChange: () => {
              /* intentionally unstable inline callback */
            },
          })}
        />
      </StrictMode>
    );

    await waitFor(() => {
      expect(screen.getByTestId('settings-panel-general')).toBeInTheDocument();
    });

    const tabs = [
      'settings-tab-appearance',
      'settings-tab-models',
      'settings-tab-personas',
      'settings-tab-connectors',
      'settings-tab-memory_privacy',
      'settings-tab-about',
      'settings-tab-general',
    ];

    for (const navId of tabs) {
      fireEvent.click(screen.getByTestId(navId));
    }

    await waitFor(() => {
      expect(screen.getByTestId('settings-panel-general')).toBeInTheDocument();
    });

    for (const [route, count] of Object.entries(getCounts)) {
      expect(count, `Route ${route} exceeded G-07 fetch ceiling (called ${count}x)`).toBeLessThanOrEqual(2);
    }
  });

  it('UpdateStatusPill renders all 6 states: Idle chip, Update Available + dismiss, Downloading, Ready, and Active-Work Guard', () => {
    const onOpenAbout = vi.fn();
    const onDownloadUpdate = vi.fn();
    const onRequestInstall = vi.fn();
    const onConfirmInstallNow = vi.fn();
    const onCancelInstallConfirm = vi.fn();
    const onDismissPill = vi.fn();

    // 1. Idle version chip
    const { rerender } = render(
      <UpdateStatusPill
        currentVersion="2.1.0"
        phase="idle"
        availableVersion={null}
        downloadPercent={0}
        dismissedForSession={false}
        pendingActiveWorkConfirm={false}
        hasActiveWork={false}
        onOpenAbout={onOpenAbout}
        onDownloadUpdate={onDownloadUpdate}
        onRequestInstall={onRequestInstall}
        onConfirmInstallNow={onConfirmInstallNow}
        onCancelInstallConfirm={onCancelInstallConfirm}
        onDismissPill={onDismissPill}
      />
    );
    const chip = screen.getByTestId('sidebar-version-chip');
    expect(chip).toHaveTextContent('v2.1.0');
    fireEvent.click(chip);
    expect(onOpenAbout).toHaveBeenCalledTimes(1);

    // 2. Update Available pill + dismiss button
    rerender(
      <UpdateStatusPill
        currentVersion="2.1.0"
        phase="available"
        availableVersion="2.2.0"
        downloadPercent={0}
        dismissedForSession={false}
        pendingActiveWorkConfirm={false}
        hasActiveWork={false}
        onOpenAbout={onOpenAbout}
        onDownloadUpdate={onDownloadUpdate}
        onRequestInstall={onRequestInstall}
        onConfirmInstallNow={onConfirmInstallNow}
        onCancelInstallConfirm={onCancelInstallConfirm}
        onDismissPill={onDismissPill}
      />
    );
    expect(screen.getByTestId('update-pill-available')).toHaveTextContent('Update v2.2.0 available');
    fireEvent.click(screen.getByLabelText('Dismiss update notification for this session'));
    expect(onDismissPill).toHaveBeenCalledTimes(1);

    // 3. Downloading state with progress bar
    rerender(
      <UpdateStatusPill
        currentVersion="2.1.0"
        phase="downloading"
        availableVersion="2.2.0"
        downloadPercent={64}
        dismissedForSession={false}
        pendingActiveWorkConfirm={false}
        hasActiveWork={false}
        onOpenAbout={onOpenAbout}
        onDownloadUpdate={onDownloadUpdate}
        onRequestInstall={onRequestInstall}
        onConfirmInstallNow={onConfirmInstallNow}
        onCancelInstallConfirm={onCancelInstallConfirm}
        onDismissPill={onDismissPill}
      />
    );
    expect(screen.getByTestId('update-pill-downloading')).toHaveTextContent('Downloading v2.2.0 · 64%');

    // 4. Ready to Install state (with active generation)
    rerender(
      <UpdateStatusPill
        currentVersion="2.1.0"
        phase="ready"
        availableVersion="2.2.0"
        downloadPercent={100}
        dismissedForSession={false}
        pendingActiveWorkConfirm={false}
        hasActiveWork={true}
        onOpenAbout={onOpenAbout}
        onDownloadUpdate={onDownloadUpdate}
        onRequestInstall={onRequestInstall}
        onConfirmInstallNow={onConfirmInstallNow}
        onCancelInstallConfirm={onCancelInstallConfirm}
        onDismissPill={onDismissPill}
      />
    );
    const readyBtn = screen.getByTestId('update-pill-ready');
    expect(readyBtn).toHaveTextContent('Restart to update (v2.2.0)');
    fireEvent.click(readyBtn);
    expect(onRequestInstall).toHaveBeenCalledWith(true);

    // 5. Guarded Active-Work Restart confirmation
    rerender(
      <UpdateStatusPill
        currentVersion="2.1.0"
        phase="ready"
        availableVersion="2.2.0"
        downloadPercent={100}
        dismissedForSession={false}
        pendingActiveWorkConfirm={true}
        hasActiveWork={true}
        onOpenAbout={onOpenAbout}
        onDownloadUpdate={onDownloadUpdate}
        onRequestInstall={onRequestInstall}
        onConfirmInstallNow={onConfirmInstallNow}
        onCancelInstallConfirm={onCancelInstallConfirm}
        onDismissPill={onDismissPill}
      />
    );
    expect(screen.getByTestId('update-active-work-confirm')).toHaveTextContent(
      'A response is still running. Wait to finish, or restart now?'
    );
    fireEvent.click(screen.getByText('Restart now'));
    expect(onConfirmInstallNow).toHaveBeenCalledTimes(1);
  });

  it('G-11: Bug report URL & safe summary scrub all secrets and Windows usernames and stay <= 4,096 chars', () => {
    const poisonedInput = {
      version: '2.1.0',
      buildFlavor: 'Windows x64 NSIS',
      osPlatform: 'Windows 11 (C:\\Users\\Alice\\AppData\\Local\\OpenSolen)',
      activeProviders: ['groq', 'nvidia'],
      installedPacks: ['kokoro-tts'],
      extraNotes:
        'Leaked keys: sk-test123 gsk_secret nvapi-secret Bearer tok and path C:\\Users\\Alice\\AppData\\Roaming',
    };

    const summary = buildSafeEnvironmentSummary(poisonedInput);
    const { url, clipboardBody } = buildGitHubBugReportUrl(poisonedInput);

    for (const output of [summary, url, decodeURIComponent(url), clipboardBody]) {
      expect(output).not.toContain('sk-test123');
      expect(output).not.toContain('gsk_secret');
      expect(output).not.toContain('nvapi-secret');
      expect(output).not.toContain('Bearer tok');
      expect(output).not.toContain('Alice');
    }
    expect(summary).toContain('%USERPROFILE%');
    expect(url.length).toBeLessThanOrEqual(MAX_BUG_REPORT_URL_LENGTH);

    // Oversized body must enforce <= 4,096 char guard with truncated=true
    const huge = buildGitHubBugReportUrl({
      ...poisonedInput,
      extraNotes: 'x'.repeat(6000),
    });
    expect(huge.truncated).toBe(true);
    expect(huge.url.length).toBeLessThanOrEqual(MAX_BUG_REPORT_URL_LENGTH);
  });
});
