import React, { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Composer } from '../components/Composer';
import { SettingsView } from '../components/SettingsView';
import { FirstRunWizard } from '../components/FirstRunWizard';
import { DownloadsPill } from '../components/DownloadsPill';
import type { PackItem, SettingsPayload } from '../api/opensolen';

const MOCK_SETTINGS: SettingsPayload = {
  schema_version: 1,
  general: {
    theme: 'dark',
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
    nvidia_api_key: { configured: false, last4: null },
    google_api_key: { configured: false, last4: null },
    openrouter_api_key: { configured: false, last4: null },
  },
  router_sync: { available: true, platforms: [] },
};

vi.mock('../api/opensolen', async () => {
  const actual = await vi.importActual<typeof import('../api/opensolen')>('../api/opensolen');
  return {
    ...actual,
    fetchSettings: vi.fn(async () => MOCK_SETTINGS),
    patchSettings: vi.fn(async () => ({
      saved: true,
      restart_required: false,
      restart_reasons: [],
      settings: MOCK_SETTINGS,
    })),
    fetchAbout: vi.fn(async () => ({
      name: 'OpenSolen',
      version: '2.0.0',
      license: 'Apache-2.0',
      telemetry_enabled: false,
      catalog_sync_disabled: true,
      installed_pack_model_cards: [],
      licenses_summary: { core: 'Apache-2.0', optional_packs: [] },
    })),
    fetchVaultStatus: vi.fn(async () => ({
      backend: 'dpapi',
      exists: true,
      key_count: 0,
      migration_needed: false,
      path: 'secrets.vault',
    })),
    fetchPersonas: vi.fn(async () => ({ personas: [] })),
    listPacks: vi.fn(async () => ({
      manifest_version: 1,
      packs: [],
      disk: { total_bytes: 100e9, used_bytes: 50e9, free_bytes: 50e9, reserve_bytes: 500e6 },
    })),
    getOnboardingProbes: vi.fn(async () => ({
      recommended_path: 'free_router',
      timeout_ms: 1500,
      probes: {
        ollama: { available: false, models: [], base_url: 'http://127.0.0.1:11434' },
        lmstudio: { available: false, models: [], base_url: 'http://127.0.0.1:1234/v1' },
        docker: { available: false },
        wsl2: { available: false, default_distro: null },
        tailscale: { available: false, hostname: null, https_ready: false },
      },
    })),
    validateProviderKey: vi.fn(async (body: { api_key: string; provider?: string }) => {
      const k = body.api_key.trim();
      const provider = k.startsWith('nvapi-') ? 'nvidia' : body.provider || 'groq';
      return {
        valid: true,
        provider,
        models: [`${provider}/meta/llama-3.3-70b-instruct`],
        policy_blocked: false,
        message: provider === 'nvidia' ? 'NVIDIA NIM API key verified.' : 'API key verified.',
        privacy_disclosure: {
          provider,
          label: provider === 'nvidia' ? 'NVIDIA NIM (Free Tier)' : 'Provider',
          data_locality: 'cloud',
          trains_on_free_tier: false,
          summary: 'NVIDIA NIM Free Tier privacy summary.',
        },
      };
    }),
  };
});

describe('Functional fixes: Web Search vs Deep Research, NVIDIA NIM, Base URL, DownloadsPill', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it('toggling Force Web Search in + menu sets webSearch=true without activating Deep Research chip', async () => {
    const Harness: React.FC = () => {
      const [webSearch, setWebSearch] = useState(false);
      const [deepResearch, setDeepResearch] = useState(false);
      const ref = React.useRef<HTMLTextAreaElement>(null);
      return (
        <Composer
          isDark
          input=""
          onInputChange={vi.fn()}
          textareaRef={ref}
          isGenerating={false}
          uploadingKnowledge={false}
          agentMode={false}
          onToggleAgentMode={vi.fn()}
          webSearch={webSearch}
          onToggleWebSearch={() => setWebSearch((v) => !v)}
          deepResearch={deepResearch}
          onToggleDeepResearch={() => setDeepResearch((v) => !v)}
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
          assistants={[{ id: 'auto', name: 'Auto', description: 'Auto', model: 'auto', temperature: 0.4 }]}
          selectedAssistant="auto"
          onSelectAssistant={vi.fn()}
          onToggleAttachSource={vi.fn()}
          onUploadKnowledgeFiles={vi.fn()}
          onRefreshKnowledgeSources={vi.fn()}
          onOpenKnowledgeDrawer={vi.fn()}
          onSend={vi.fn()}
          onStop={vi.fn()}
        />
      );
    };

    render(<Harness />);
    // Standalone Web Search pill is no longer shown in the main composer bar
    expect(screen.queryByRole('button', { name: /^Web Search$/i })).toBeNull();
    expect(screen.queryByLabelText('Disable Deep Research Mode')).toBeNull();

    fireEvent.click(screen.getByLabelText('Open composer options'));
    const forceWebSearchBtn = await screen.findByTestId('composer-force-web-search-option');
    expect(forceWebSearchBtn.getAttribute('aria-pressed')).toBe('false');

    fireEvent.click(forceWebSearchBtn);
    expect(forceWebSearchBtn.getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByTestId('composer-web-search-chip')).toBeTruthy();
    // Green Deep Research chip must NOT appear when only Force Web Search is toggled
    expect(screen.queryByLabelText('Disable Deep Research Mode')).toBeNull();
  });

  it('selecting Deep Research from the + menu activates Deep Research separately from Web Search', async () => {
    const Harness: React.FC = () => {
      const [webSearch, setWebSearch] = useState(false);
      const [deepResearch, setDeepResearch] = useState(false);
      const ref = React.useRef<HTMLTextAreaElement>(null);
      return (
        <Composer
          isDark
          input=""
          onInputChange={vi.fn()}
          textareaRef={ref}
          isGenerating={false}
          uploadingKnowledge={false}
          agentMode={false}
          onToggleAgentMode={vi.fn()}
          webSearch={webSearch}
          onToggleWebSearch={() => setWebSearch((v) => !v)}
          deepResearch={deepResearch}
          onToggleDeepResearch={() => setDeepResearch((v) => !v)}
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
          assistants={[{ id: 'auto', name: 'Auto', description: 'Auto', model: 'auto', temperature: 0.4 }]}
          selectedAssistant="auto"
          onSelectAssistant={vi.fn()}
          onToggleAttachSource={vi.fn()}
          onUploadKnowledgeFiles={vi.fn()}
          onRefreshKnowledgeSources={vi.fn()}
          onOpenKnowledgeDrawer={vi.fn()}
          onSend={vi.fn()}
          onStop={vi.fn()}
        />
      );
    };

    render(<Harness />);
    fireEvent.click(screen.getByLabelText('Open composer options'));
    const deepResearchOption = await screen.findByRole('button', { name: /deep research/i });
    fireEvent.click(deepResearchOption);

    expect(screen.getByLabelText('Disable Deep Research Mode')).toBeTruthy();
    expect(screen.queryByTestId('composer-web-search-chip')).toBeNull();
  });

  it('SettingsView shows NVIDIA NIM key card and rejects nvapi-/AIza keys in Custom Base URL', async () => {
    render(
      <SettingsView
        isOpen
        initialTab="models"
        onClose={vi.fn()}
        theme="dark"
        palette="atelier-clay"
        density="comfortable"
        rtlMode="auto"
        simplifyChatControls={false}
        developerMode={false}
        onSetTheme={vi.fn()}
        onSetPalette={vi.fn()}
        onSetDensity={vi.fn()}
        onSetRtlMode={vi.fn()}
        onSetSimplifyChatControls={vi.fn()}
        onSetDeveloperMode={vi.fn()}
        ttsRate={1.0}
        onSetTTSRate={vi.fn()}
        models={[{ id: 'auto', owned_by: 'freellmapi' }]}
        selectedModelId="auto"
        onSelectModel={vi.fn()}
        toolServers={[]}
        onToggleToolServer={vi.fn()}
        onReconnectToolServer={vi.fn()}
        onPacksChanged={vi.fn()}
      />
    );

    const nvidiaRow = await screen.findByTestId('provider-row-nvidia');
    expect(nvidiaRow).toBeTruthy();
    const nvidiaConfigureBtn = nvidiaRow.querySelector('button[type="button"]') as HTMLButtonElement;
    fireEvent.click(nvidiaConfigureBtn);
    const nvidiaInput = await screen.findByPlaceholderText('nvapi-...');
    expect(nvidiaInput).toBeTruthy();
    fireEvent.keyDown(window, { key: 'Escape' });

    const customRow = await screen.findByTestId('provider-row-custom');
    const customConfigureBtn = customRow.querySelector('button[type="button"]') as HTMLButtonElement;
    fireEvent.click(customConfigureBtn);

    const baseUrlInput = await screen.findByLabelText(/OpenAI-Compatible Base URL/i);
    fireEvent.change(baseUrlInput, { target: { value: 'nvapi-test-key-12345' } });
    const errEl = await screen.findByTestId('custom-base-url-error');
    expect(errEl.textContent).toContain('That looks like an API key');

    fireEvent.change(baseUrlInput, { target: { value: 'AIzaSyTestKey123456' } });
    expect(screen.getByTestId('custom-base-url-error').textContent).toContain(
      'That looks like an API key'
    );

    fireEvent.change(baseUrlInput, { target: { value: 'https://api.example.com/v1' } });
    expect(screen.queryByTestId('custom-base-url-error')).toBeNull();
  });

  it('FirstRunWizard auto-detects nvapi- as NVIDIA NIM and shows NVIDIA quick link', async () => {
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

    expect(await screen.findByText(/Get NVIDIA NIM Key/i)).toBeTruthy();
    const keyInput = screen.getByLabelText(/Free Provider API Key/i);
    fireEvent.change(keyInput, { target: { value: 'nvapi-1234567890abcdef' } });

    await waitFor(
      () => {
        expect(screen.getByTestId('wizard-key-validation').textContent).toContain(
          'NVIDIA NIM API key verified.'
        );
      },
      { timeout: 2500 }
    );
  });

  it('DownloadsPill allows dismissing failed pack cards immediately', () => {
    const onCancel = vi.fn();
    const failedPack: PackItem = {
      id: 'rag-bge-small',
      name: 'Document RAG Search',
      description: 'RAG embeddings',
      category: 'rag',
      license: 'MIT',
      expected_bytes: 1000,
      unpacked_bytes: 1000,
      archive_format: 'onnx',
      download_url: 'https://example.com/model.onnx',
      sha256: 'abc',
      verified_executables: {},
      installed: false,
      status: 'failed',
      bytes_downloaded: 0,
      total_bytes: 1000,
      progress_pct: 0,
      error: 'Download failed',
    };

    render(
      <DownloadsPill
        packs={[failedPack]}
        onPause={vi.fn()}
        onResume={vi.fn()}
        onCancel={onCancel}
        onOpenPacksSettings={vi.fn()}
      />
    );

    expect(screen.getByTestId('download-item-rag-bge-small')).toBeTruthy();
    const dismissBtn = screen.getByLabelText('Dismiss Document RAG Search');
    fireEvent.click(dismissBtn);

    expect(onCancel).toHaveBeenCalledWith('rag-bge-small');
    expect(screen.queryByTestId('download-item-rag-bge-small')).toBeNull();
  });
});
