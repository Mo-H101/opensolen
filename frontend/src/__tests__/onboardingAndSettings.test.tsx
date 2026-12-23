import React, { useRef, useState } from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { axe } from 'vitest-axe';
import * as opensolenApi from '../api/opensolen';
import { Composer } from '../components/Composer';
import { DownloadsPill } from '../components/DownloadsPill';
import { FirstRunWizard } from '../components/FirstRunWizard';
import {
  GracefulDegradationBanner,
  TerminalRecoveryCard,
} from '../components/GracefulDegradationBanner';
import { SettingsView } from '../components/SettingsView';
import { ToolApprovalCard } from '../components/ToolApprovalCard';
import { useGlobalShortcuts } from '../hooks/useGlobalShortcuts';

const AXE_OPTIONS = {
  rules: {
    'color-contrast': { enabled: false },
  },
};

const MOCK_PACKS: opensolenApi.PackItem[] = [
  {
    id: 'voice-en-kokoro',
    name: 'Offline Neural Voice EN (Kokoro-82M)',
    description: 'Offline English neural TTS via sherpa-onnx.',
    category: 'voice',
    license: 'Apache-2.0',
    expected_bytes: 125_829_120,
    installed: false,
    status: 'not_installed',
    bytes_downloaded: 0,
    total_bytes: 125_829_120,
    progress_pct: 0,
  },
  {
    id: 'voice-fa-piper',
    name: 'Offline Neural Voice FA (Piper Isolated)',
    description: 'Isolated Persian Piper neural TTS.',
    category: 'voice',
    license: 'GPL-3.0 (isolated helper binary) + MIT/CC voice weights',
    expected_bytes: 89_128_960,
    provenance_notice:
      'fa_IR-amir-medium is sourced from Open Home Foundation (OHF) Piper voices.',
    installed: false,
    status: 'not_installed',
    bytes_downloaded: 0,
    total_bytes: 89_128_960,
    progress_pct: 0,
  },
  {
    id: 'rag-bge-small',
    name: 'Document RAG Search (BAAI/bge-small-en-v1.5)',
    description: 'Local semantic embedding model for PDF RAG.',
    category: 'rag',
    license: 'MIT',
    expected_bytes: 136_314_880,
    installed: false,
    status: 'not_installed',
    bytes_downloaded: 0,
    total_bytes: 136_314_880,
    progress_pct: 0,
  },
  {
    id: 'browser-playwright',
    name: 'Web Browser Agent (Playwright Chromium)',
    description: 'Isolated headless Chromium runtime.',
    category: 'browser',
    license: 'Apache-2.0',
    expected_bytes: 188_743_680,
    installed: false,
    status: 'not_installed',
    bytes_downloaded: 0,
    total_bytes: 188_743_680,
    progress_pct: 0,
  },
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
    duckduckgo_label:
      'Experimental Keyless Search (unofficial; low-volume personal use)',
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
    groq_api_key: { configured: true, last4: '1234' },
    google_api_key: { configured: false, last4: null },
    openrouter_api_key: { configured: false, last4: null },
  },
};

const MOCK_PERSONAS: opensolenApi.PersonaItem[] = [
  {
    id: 'general-assistant',
    name: 'General Assistant',
    description: 'Balanced everyday personal assistant.',
    system_prompt: 'You are helpful.',
    model: 'auto',
    temperature: 0.4,
    icon: 'sparkles',
    tags: ['general'],
    builtin: true,
  },
  {
    id: 'code-architect',
    name: 'Code Architect',
    description: 'Senior software engineer focused on clean architecture.',
    system_prompt: 'You are an architect.',
    model: 'auto',
    temperature: 0.2,
    icon: 'code',
    tags: ['coding'],
    builtin: true,
  },
];

const MOCK_ABOUT: opensolenApi.AboutInfoResponse = {
  name: 'OpenSolen',
  version: '2.0.0-dev',
  license: 'Apache-2.0',
  telemetry_enabled: false,
  catalog_sync_disabled: true,
  installed_pack_model_cards: [],
  licenses_summary: {
    core: 'Apache-2.0 (100% permissive Python & Node core)',
    optional_packs: [
      {
        id: 'voice-en-kokoro',
        name: 'Offline Neural Voice EN (Kokoro-82M)',
        license: 'Apache-2.0',
        installed: false,
        license_notice: 'Apache-2.0 licensed weights.',
      },
      {
        id: 'voice-fa-piper',
        name: 'Offline Neural Voice FA (Piper Isolated)',
        license: 'GPL-3.0 (isolated helper binary) + MIT/CC voice weights',
        installed: false,
        provenance_notice: 'Open Home Foundation (OHF) Piper voices.',
      },
    ],
  },
};

beforeEach(() => {
  vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
    manifest_version: 1,
    packs: MOCK_PACKS,
    disk: {
      total_bytes: 500_000_000_000,
      used_bytes: 200_000_000_000,
      free_bytes: 300_000_000_000,
      reserve_bytes: 524_288_000,
    },
  });
  vi.spyOn(opensolenApi, 'getSettings').mockResolvedValue(MOCK_SETTINGS);
  vi.spyOn(opensolenApi, 'listPersonas').mockResolvedValue(MOCK_PERSONAS);
  vi.spyOn(opensolenApi, 'getVaultStatus').mockResolvedValue({
    exists: true,
    protector: 'Windows DPAPI',
    key_epoch: 1,
    key_count: 1,
    keys: ['GROQ_API_KEY'],
  });
  vi.spyOn(opensolenApi, 'getAboutInfo').mockResolvedValue(MOCK_ABOUT);
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('FirstRunWizard (Step 3)', () => {
  it('auto-selects Path B (local) when Ollama has >= 1 model', async () => {
    vi.spyOn(opensolenApi, 'getOnboardingProbes').mockResolvedValue({
      recommended_path: 'local',
      probes: {
        ollama: { available: true, models: ['llama3.2:latest'], base_url: 'http://localhost:11434' },
        lmstudio: { available: false, models: [], base_url: 'http://localhost:1234/v1' },
        docker: { available: true },
        wsl2: { available: false, default_distro: null },
        tailscale: { available: false, hostname: null, https_ready: false },
      },
      timeout_ms: 1500,
    });

    render(
      <FirstRunWizard
        isOpen
        onClose={vi.fn()}
        onCompleted={vi.fn()}
        theme="dark"
        palette="atelier-clay"
        onSetTheme={vi.fn()}
        onSetPalette={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId('local-models-detected-pill')).toBeInTheDocument();
    });
    const localRadio = screen.getByDisplayValue('local') as HTMLInputElement;
    expect(localRadio.checked).toBe(true);
  });

  it('defaults to Path A, runs 400ms debounced validation, and renders OpenRouter policy_blocked link', async () => {
    vi.spyOn(opensolenApi, 'getOnboardingProbes').mockResolvedValue({
      recommended_path: 'free_router',
      probes: {
        ollama: { available: false, models: [], base_url: 'http://localhost:11434' },
        lmstudio: { available: false, models: [], base_url: 'http://localhost:1234/v1' },
        docker: { available: false },
        wsl2: { available: false, default_distro: null },
        tailscale: { available: false, hostname: null, https_ready: false },
      },
      timeout_ms: 1500,
    });

    const validateSpy = vi.spyOn(opensolenApi, 'validateProviderKey').mockResolvedValue({
      valid: true,
      provider: 'openrouter',
      models: ['openrouter/google/gemini-2.0-flash-exp:free'],
      policy_blocked: true,
      privacy_settings_url: 'https://openrouter.ai/settings/privacy',
      message: 'OpenRouter :free models are blocked by your data policy.',
      privacy_disclosure: {
        provider: 'openrouter',
        label: 'OpenRouter (:free)',
        data_locality: 'cloud',
        trains_on_free_tier: true,
        summary: 'OpenRouter :free requires enabling free model publication.',
      },
    });

    const user = userEvent.setup();
    render(
      <FirstRunWizard
        isOpen
        onClose={vi.fn()}
        onCompleted={vi.fn()}
        theme="dark"
        palette="atelier-clay"
        onSetTheme={vi.fn()}
        onSetPalette={vi.fn()}
      />
    );

    const freeRadio = await screen.findByDisplayValue('free_router');
    expect((freeRadio as HTMLInputElement).checked).toBe(true);

    const keyInput = screen.getByLabelText(/Free Provider API Key/i);
    await user.type(keyInput, 'sk-or-v1-test-key-12345');

    await waitFor(
      () => {
        expect(validateSpy).toHaveBeenCalledWith({ api_key: 'sk-or-v1-test-key-12345' });
      },
      { timeout: 1500 }
    );

    const privacyLink = await screen.findByTestId('openrouter-privacy-link');
    expect(privacyLink).toHaveAttribute('href', 'https://openrouter.ai/settings/privacy');
  });

  it('keeps Step 2 packs unchecked by default and blocks over-budget disk selections', async () => {
    vi.spyOn(opensolenApi, 'getOnboardingProbes').mockResolvedValue({
      recommended_path: 'free_router',
      probes: {
        ollama: { available: false, models: [], base_url: 'http://localhost:11434' },
        lmstudio: { available: false, models: [], base_url: 'http://localhost:1234/v1' },
        docker: { available: false },
        wsl2: { available: false, default_distro: null },
        tailscale: { available: false, hostname: null, https_ready: false },
      },
      timeout_ms: 1500,
    });
    // Only 600 MB free -> selecting a 125 MB pack requires (125*2)+500 = 750 MB -> blocked!
    vi.spyOn(opensolenApi, 'listPacks').mockResolvedValue({
      manifest_version: 1,
      packs: MOCK_PACKS,
      disk: {
        total_bytes: 10_000_000_000,
        used_bytes: 9_400_000_000,
        free_bytes: 600 * 1024 * 1024,
        reserve_bytes: 500 * 1024 * 1024,
      },
    });

    const user = userEvent.setup();
    render(
      <FirstRunWizard
        isOpen
        onClose={vi.fn()}
        onCompleted={vi.fn()}
        theme="dark"
        palette="atelier-clay"
        onSetTheme={vi.fn()}
        onSetPalette={vi.fn()}
      />
    );

    await user.click(screen.getByRole('button', { name: /Continue/i }));

    const checkboxes = await screen.findAllByRole('checkbox');
    expect(checkboxes.length).toBe(4);
    for (const cb of checkboxes) {
      expect((cb as HTMLInputElement).checked).toBe(false);
    }

    await user.click(checkboxes[0]);
    expect(await screen.findByTestId('wizard-disk-guard-alert')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Continue/i })).toBeDisabled();
  });

  it('supports Skip & Explore Demo/Offline Mode escape hatch and passes vitest-axe', async () => {
    vi.spyOn(opensolenApi, 'getOnboardingProbes').mockResolvedValue({
      recommended_path: 'free_router',
      probes: {
        ollama: { available: false, models: [], base_url: 'http://localhost:11434' },
        lmstudio: { available: false, models: [], base_url: 'http://localhost:1234/v1' },
        docker: { available: false },
        wsl2: { available: false, default_distro: null },
        tailscale: { available: false, hostname: null, https_ready: false },
      },
      timeout_ms: 1500,
    });
    const completeSpy = vi.spyOn(opensolenApi, 'completeOnboarding').mockResolvedValue({
      completed: true,
      skipped_demo: true,
      onboarding_path: 'demo',
      default_model: 'auto',
      quick_model: 'auto',
      restart_required: false,
      restart_reasons: [],
      settings: MOCK_SETTINGS,
    });
    const onCompleted = vi.fn();
    const onClose = vi.fn();

    const user = userEvent.setup();
    render(
      <FirstRunWizard
        isOpen
        onClose={onClose}
        onCompleted={onCompleted}
        theme="dark"
        palette="atelier-clay"
        onSetTheme={vi.fn()}
        onSetPalette={vi.fn()}
      />
    );

    const dialog = await screen.findByTestId('first-run-wizard');
    const results = await axe(dialog, AXE_OPTIONS);
    expect(results.violations).toHaveLength(0);

    await user.click(screen.getByRole('button', { name: /Skip & Explore Demo\/Offline Mode/i }));
    await waitFor(() => {
      expect(completeSpy).toHaveBeenCalledWith(
        expect.objectContaining({ skipped_demo: true, onboarding_path: 'demo' })
      );
      expect(onCompleted).toHaveBeenCalled();
      expect(onClose).toHaveBeenCalled();
    });
  });
});

describe('DownloadsPill (Step 4)', () => {
  it('omits aria-valuenow during verifying, supports pause/resume, and passes vitest-axe', async () => {
    const onPause = vi.fn();
    const onResume = vi.fn();
    const onCancel = vi.fn();
    const onAnnounce = vi.fn();

    const activePacks: opensolenApi.PackItem[] = [
      {
        ...MOCK_PACKS[0],
        status: 'verifying',
        progress_pct: 100,
      },
      {
        ...MOCK_PACKS[2],
        status: 'paused',
        progress_pct: 42,
      },
    ];

    const user = userEvent.setup();
    const { container } = render(
      <DownloadsPill
        packs={activePacks}
        onPause={onPause}
        onResume={onResume}
        onCancel={onCancel}
        onOpenPacksSettings={vi.fn()}
        onAnnounce={onAnnounce}
      />
    );

    const progressbars = screen.getAllByRole('progressbar');
    expect(progressbars[0].getAttribute('aria-valuenow')).toBeNull();
    expect(progressbars[1].getAttribute('aria-valuenow')).toBe('42');

    expect(onAnnounce).toHaveBeenCalledWith(
      expect.stringContaining('Verifying SHA-256 integrity')
    );

    await user.click(screen.getByRole('button', { name: /Resume Document RAG Search/i }));
    expect(onResume).toHaveBeenCalledWith('rag-bge-small');

    const results = await axe(container, AXE_OPTIONS);
    expect(results.violations).toHaveLength(0);
  });
});

describe('8-Tab SettingsView (Step 5)', () => {
  const baseSettingsProps = {
    theme: 'dark' as const,
    palette: 'atelier-clay' as const,
    density: 'comfortable' as const,
    onSetTheme: vi.fn(),
    onSetPalette: vi.fn(),
    onSetDensity: vi.fn(),
    simplifyChatControls: false,
    onSetSimplifyChatControls: vi.fn(),
    developerMode: false,
    onSetDeveloperMode: vi.fn(),
    rtlMode: 'auto' as const,
    onSetRtlMode: vi.fn(),
    models: [{ id: 'auto', owned_by: 'freellmapi' }],
    selectedModelId: 'auto',
    onSelectModel: vi.fn(),
    toolServers: [],
    ttsRate: 1.0,
    onSetTTSRate: vi.fn(),
  };

  it('opens via Ctrl+, renders all 8 tabs, filters with Ctrl+F, and auto-expands Advanced accordions', async () => {
    const Harness: React.FC = () => {
      const [open, setOpen] = useState(false);
      useGlobalShortcuts({
        enabled: true,
        hasOpenModalOrDrawer: open,
        hasOpenArtifact: false,
        isGenerating: false,
        onToggleCommandPalette: vi.fn(),
        onOpenSettings: () => setOpen(true),
        onToggleShortcutsModal: vi.fn(),
        onNewChat: vi.fn(),
        onFocusComposer: vi.fn(),
        onCloseTopModalOrDrawer: () => setOpen(false),
        onCloseArtifact: vi.fn(),
        onStopGenerating: vi.fn(),
      });
      return (
        <SettingsView
          {...baseSettingsProps}
          isOpen={open}
          onClose={() => setOpen(false)}
        />
      );
    };

    const user = userEvent.setup();
    render(<Harness />);

    fireEvent.keyDown(window, { key: ',', ctrlKey: true });
    const dialog = await screen.findByTestId('settings-view-dialog');
    expect(dialog).toBeInTheDocument();

    // All 8 tabs rendered
    for (const tabId of [
      'general',
      'models',
      'voice',
      'packs',
      'connectors',
      'privacy',
      'data',
      'about',
    ]) {
      expect(screen.getByTestId(`settings-tab-${tabId}`)).toBeInTheDocument();
    }

    // Ctrl+F focuses Settings search and searching "quick model" auto-expands models Advanced accordion
    fireEvent.keyDown(window, { key: 'f', ctrlKey: true });
    const searchInput = screen.getByLabelText('Search settings');
    expect(document.activeElement).toBe(searchInput);

    await user.type(searchInput, 'quick model');
    await waitFor(() => {
      expect(screen.getByTestId('advanced-match-badge-models')).toBeInTheDocument();
      expect(screen.getByLabelText(/Quick Model Role Override/i)).toBeVisible();
    });

    const results = await axe(dialog, AXE_OPTIONS);
    expect(results.violations).toHaveLength(0);
  });

  it('shows unsaved-changes guard on high-impact edits and sticky Restart-Required banner on save', async () => {
    vi.spyOn(opensolenApi, 'patchSettings').mockResolvedValue({
      saved: true,
      restart_required: true,
      restart_reasons: ['Groq API key updated in vault (router restart required to pick up new key).'],
      settings: MOCK_SETTINGS,
    });

    const onClose = vi.fn();
    const user = userEvent.setup();
    render(
      <SettingsView
        {...baseSettingsProps}
        isOpen
        initialTab="models"
        onClose={onClose}
      />
    );

    const groqInput = await screen.findByLabelText('GroqCloud');
    await user.type(groqInput, 'gsk_new_secret_key_9999');

    expect(screen.getByTestId('settings-high-impact-bar')).toBeInTheDocument();

    // Trying to close triggers unsaved-changes confirmation guard
    await user.click(screen.getByRole('button', { name: 'Close settings' }));
    expect(await screen.findByTestId('unsaved-changes-dialog')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Keep Editing/i }));

    // Clicking explicit Save triggers sticky Restart-Required banner
    await user.click(screen.getByRole('button', { name: /^Save$/i }));
    const banner = await screen.findByTestId('restart-required-banner');
    expect(banner).toHaveTextContent(/router restart required/i);
    expect(screen.getByRole('button', { name: /Restart Services/i })).toBeInTheDocument();
  });

  it('labels DuckDuckGo as Experimental Keyless Search, shows SearXNG 403 fix_hint, and renders Tab 8 About & Licenses', async () => {
    vi.spyOn(opensolenApi, 'testSearchProvider').mockResolvedValue({
      ok: false,
      provider: 'searxng',
      status_code: 403,
      error_code: 'searxng_json_forbidden',
      message: 'SearXNG returned HTTP 403 Forbidden for format=json.',
      fix_hint:
        "Enable JSON output on your SearXNG instance by adding 'json' under `search.formats:` in `settings.yml`.",
    });

    const user = userEvent.setup();
    render(
      <SettingsView
        {...baseSettingsProps}
        isOpen
        initialTab="connectors"
        onClose={vi.fn()}
      />
    );

    const ddgMatches = await screen.findAllByText(
      /Experimental Keyless Search \(unofficial; low-volume personal use\)/i
    );
    expect(ddgMatches.length).toBeGreaterThanOrEqual(1);

    await user.click(screen.getByRole('button', { name: /Test Search/i }));
    const fixHint = await screen.findByTestId('search-test-fix-hint');
    expect(fixHint).toHaveTextContent(/search\.formats/i);

    // Switch to Tab 8 About & Licenses
    await user.click(screen.getByTestId('settings-tab-about'));
    const apacheMatches = await screen.findAllByText(/Apache-2\.0/i);
    expect(apacheMatches.length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/Telemetry: Disabled/i)).toBeInTheDocument();
    expect(screen.getByText(/CATALOG_SYNC_DISABLED=1/i)).toBeInTheDocument();
  });
});

describe('Graceful Degradation, Personas & Composer Footer Pill (Step 6)', () => {
  it('loads Starter Personas via / picker in Composer and toggles footer pill with simplifyChatControls', async () => {
    const onSelectAssistant = vi.fn();
    const ComposerHarness: React.FC<{ simplify?: boolean }> = ({ simplify = false }) => {
      const [val, setVal] = useState('/');
      const ref = useRef<HTMLTextAreaElement>(null);
      return (
        <Composer
          isDark
          input={val}
          onInputChange={setVal}
          textareaRef={ref}
          isGenerating={false}
          uploadingKnowledge={false}
          agentMode={false}
          onToggleAgentMode={vi.fn()}
          deepThink={false}
          onToggleDeepThink={vi.fn()}
          escalate={false}
          onToggleEscalate={vi.fn()}
          searchAllDocs={false}
          onToggleSearchAllDocs={vi.fn()}
          attachedSourceIds={[]}
          knowledgeSources={[]}
          currentNotebook={null}
          currentNotebookSources={[]}
          ttlDays={7}
          assistants={[]}
          personas={MOCK_PERSONAS}
          selectedAssistant="general-assistant"
          onSelectAssistant={onSelectAssistant}
          onToggleAttachSource={vi.fn()}
          onUploadKnowledgeFiles={vi.fn()}
          onRefreshKnowledgeSources={vi.fn()}
          onOpenKnowledgeDrawer={vi.fn()}
          selectedModelId="groq/llama-3.3-70b"
          simplifyChatControls={simplify}
          contextFillPct={24}
          lastTurnTokens={842}
          routerCooldownLabel="Groq ready"
          onSend={vi.fn()}
          onStop={vi.fn()}
        />
      );
    };

    const user = userEvent.setup();
    const { rerender } = render(<ComposerHarness simplify={false} />);

    const picker = screen.getByTestId('slash-persona-picker');
    expect(picker).toHaveTextContent('Code Architect');
    expect(screen.getByTestId('composer-footer-metrics-pill')).toHaveTextContent('24% ctx');
    expect(screen.getByTestId('composer-footer-metrics-pill')).toHaveTextContent('842 tok');

    await user.click(screen.getByRole('option', { name: /Code Architect/i }));
    expect(onSelectAssistant).toHaveBeenCalledWith('code-architect');

    rerender(<ComposerHarness simplify />);
    expect(screen.queryByTestId('composer-footer-metrics-pill')).not.toBeInTheDocument();
  });

  it('renders PDF direct_read_fallback banner, Fail-Closed TerminalRecoveryCard, and amber degraded badge with 0 axe violations', async () => {
    const onInstallPack = vi.fn();
    const onOpenConnectors = vi.fn();
    const user = userEvent.setup();

    const { container } = render(
      <div>
        <GracefulDegradationBanner
          kind="pdf_direct_read"
          onInstallPack={onInstallPack}
          onDismiss={vi.fn()}
        />
        <TerminalRecoveryCard
          configuredMode="docker"
          onOpenConnectorsSettings={onOpenConnectors}
        />
        <ToolApprovalCard
          approval={{
            approval_id: 'appr-1',
            tool_call_id: 'call-1',
            server_id: 'terminal',
            tool_name: 'opensolen_run_command',
            display_name: 'opensolen_run_command',
            arguments: { executable: 'python', args: ['--version'] },
            reason: 'Runs inside local workspace jail.',
            isolation_backend: 'local',
            degraded_to_local: true,
          }}
          isDark
          onDecision={vi.fn().mockResolvedValue(undefined)}
        />
      </div>
    );

    expect(screen.getByTestId('graceful-degradation-pdf_direct_read')).toBeInTheDocument();
    expect(screen.getByTestId('terminal-recovery-card')).toHaveTextContent(/Fail-Closed/i);
    expect(screen.getByTestId('terminal-degraded-local-badge')).toHaveTextContent(
      /Degraded to Local Jail/i
    );

    await user.click(screen.getByRole('button', { name: /Install Pack/i }));
    expect(onInstallPack).toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: /Open Connectors & Tools/i }));
    expect(onOpenConnectors).toHaveBeenCalled();

    const results = await axe(container, AXE_OPTIONS);
    expect(results.violations).toHaveLength(0);
  });
});
