import React from 'react';
import { act, render, renderHook, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as opensolenApi from '../api/opensolen';
import {
  OpenSolenLogo,
  SOLENOID_LOWER_ARC_PATH,
  SOLENOID_UPPER_ARC_PATH,
} from '../components/OpenSolenLogo';
import { SettingsView } from '../components/SettingsView';
import { PaletteName, useThemeManager } from '../hooks/useThemeManager';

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
  secrets: {
    groq_api_key: { configured: false, last4: null },
    google_api_key: { configured: false, last4: null },
    openrouter_api_key: { configured: false, last4: null },
  },
};

const MOCK_ABOUT: opensolenApi.AboutInfoResponse = {
  name: 'OpenSolen',
  version: '2.0.0',
  license: 'Apache-2.0',
  telemetry_enabled: false,
  catalog_sync_disabled: true,
  installed_pack_model_cards: [],
  licenses_summary: {
    core: 'Apache-2.0',
    optional_packs: [],
  },
};

function mockMatchMedia(prefersLight: boolean): void {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: query.includes('light') ? prefersLight : !prefersLight,
      media: query,
      onchange: null,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      addListener: vi.fn(),
      removeListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
}

describe('Task K — Interlocking "S" Solenoid Logo & Emerald Pine Rename', () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.documentElement.removeAttribute('data-theme');
    document.documentElement.removeAttribute('data-palette');
    document.documentElement.removeAttribute('data-density');
    document.documentElement.className = '';
    document.head.innerHTML =
      '<meta name="theme-color" content="#070706" /><link rel="icon" type="image/svg+xml" href="/icons/icon.svg" />';
    mockMatchMedia(false);

    vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue(MOCK_SETTINGS);
    vi.spyOn(opensolenApi, 'patchSettings').mockResolvedValue({
      saved: true,
      restart_required: false,
      restart_reasons: [],
      settings: MOCK_SETTINGS,
    });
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
    vi.spyOn(opensolenApi, 'getAboutInfo').mockResolvedValue(MOCK_ABOUT);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders the interlocking "S" solenoid SVG paths and switches between Atelier Clay and Emerald Pine', () => {
    const { container, rerender } = render(
      <OpenSolenLogo size={48} variant="color" palette="auto" idPrefix="test-auto" />
    );

    const svg = container.querySelector('svg[data-logo-mark="solenoid-s"]');
    expect(svg).toBeInTheDocument();
    expect(container.querySelectorAll('line')).toHaveLength(0);
    expect(container.querySelectorAll('circle')).toHaveLength(0);

    const upperArc = container.querySelector('path[data-logo-part="upper-arc"]');
    const lowerArc = container.querySelector('path[data-logo-part="lower-arc"]');
    expect(upperArc?.getAttribute('d')).toBe(SOLENOID_UPPER_ARC_PATH);
    expect(lowerArc?.getAttribute('d')).toBe(SOLENOID_LOWER_ARC_PATH);

    // Default auto mode uses CSS variables reactive to [data-palette][data-theme]
    const autoStops = Array.from(container.querySelectorAll('linearGradient stop')).map((s) =>
      s.getAttribute('stop-color')
    );
    expect(autoStops).toContain('var(--logo-arc-start, #C86446)');
    expect(autoStops).toContain('var(--logo-arc-end, #E88D6B)');

    // Explicit Atelier Clay override
    rerender(
      <OpenSolenLogo size={48} variant="color" palette="atelier-clay" surface="dark" idPrefix="test-clay" />
    );
    const clayStops = Array.from(container.querySelectorAll('linearGradient stop')).map((s) =>
      s.getAttribute('stop-color')
    );
    expect(clayStops).toContain('#C86446');
    expect(clayStops).toContain('#E88D6B');

    // Explicit Emerald Pine override
    rerender(
      <OpenSolenLogo size={48} variant="color" palette="doomsday-parchment" surface="dark" idPrefix="test-emerald" />
    );
    const emeraldStops = Array.from(container.querySelectorAll('linearGradient stop')).map((s) =>
      s.getAttribute('stop-color')
    );
    expect(emeraldStops).toContain('#10B981');
    expect(emeraldStops).toContain('#34D399');
  });

  it('updates live SVG favicon data URI when switching between Atelier Clay and Emerald Pine', () => {
    const { result } = renderHook(() => useThemeManager());

    const favicon = document.querySelector('link[rel="icon"]');
    expect(favicon?.getAttribute('href')).toContain('data:image/svg+xml,');
    expect(decodeURIComponent(favicon?.getAttribute('href') || '')).toContain('#C86446');

    act(() => {
      result.current.setPalette('doomsday-parchment');
    });

    expect(document.documentElement.dataset.palette).toBe('doomsday-parchment');
    expect(decodeURIComponent(favicon?.getAttribute('href') || '')).toContain('#10B981');
  });

  it('displays "Emerald Pine" in SettingsView without "Doomsday" and sets data-palette="doomsday-parchment"', async () => {
    const Harness: React.FC = () => {
      const [palette, setPalette] = React.useState<PaletteName>('atelier-clay');
      React.useEffect(() => {
        document.documentElement.dataset.palette = palette;
      }, [palette]);

      return (
        <SettingsView
          isOpen
          onClose={vi.fn()}
          theme="dark"
          palette={palette}
          density="comfortable"
          onSetTheme={vi.fn()}
          onSetPalette={setPalette}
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
    };

    const user = userEvent.setup();
    render(<Harness />);

    const dialog = await screen.findByTestId('settings-view-dialog');
    expect(dialog.textContent).not.toMatch(/doomsday/i);

    await user.click(screen.getByTestId('settings-tab-appearance'));
    const emeraldBtn = await screen.findByRole('button', { name: 'Emerald Pine' });
    expect(emeraldBtn).toBeInTheDocument();

    await user.click(emeraldBtn);
    await waitFor(() => {
      expect(document.documentElement.dataset.palette).toBe('doomsday-parchment');
    });
  });
});
