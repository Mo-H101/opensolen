import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  Bot,
  Cpu,
  Database,
  Info,
  Loader2,
  Palette,
  Plug,
  RefreshCw,
  Search,
  Settings,
  X,
} from 'lucide-react';
import { restartDesktopServices } from '../api/desktopIpc';
import {
  type AboutInfoResponse,
  type HostProbesResponse,
  type ModelItem,
  type PackDiskStatus,
  type PackItem,
  type PersonaItem,
  type RemoteAccessNetworkInfo,
  type SettingsPayload,
  type TerminalIsolationStatus,
  type ToolServerInfo,
  type VaultStatusResponse,
  fetchRemoteAccessInfo,
  fetchTerminalStatus,
  getAboutInfo,
  getOnboardingProbes,
  getSettings,
  getVaultStatus,
  listPacks,
  listPersonas,
  patchSettings,
} from '../api/opensolen';
import { type AppUpdaterState, useAppUpdater } from '../hooks/useAppUpdater';
import type { DensityMode, PaletteName, ThemePreference } from '../hooks/useThemeManager';
import { Switch } from './ui/Switch';
import { AboutUpdatesTab } from './settings/AboutUpdatesTab';
import { MemoryPacksPrivacyTab } from './settings/MemoryPacksPrivacyTab';
import { ModelsProvidersTab } from './settings/ModelsProvidersTab';
import { PersonasTab } from './settings/PersonasTab';
import {
  QuietSaveIndicator,
  type QuietSaveState,
  SettingsSection,
  isImeComposing,
} from './settings/SettingsPrimitives';
import { ToolsConnectorsTab } from './settings/ToolsConnectorsTab';

/**
 * 7-tab flagship Settings IDs + legacy aliases (`voice`, `packs`, `privacy`, `data`)
 * seamlessly normalized to `'memory_privacy'` so deep links remain backward compatible.
 */
export type CanonicalSettingsTabId =
  | 'general'
  | 'appearance'
  | 'models'
  | 'personas'
  | 'connectors'
  | 'memory_privacy'
  | 'about';

export type SettingsTabId =
  | CanonicalSettingsTabId
  | 'voice'
  | 'packs'
  | 'privacy'
  | 'data';

export function normalizeSettingsTabId(tab?: SettingsTabId): CanonicalSettingsTabId {
  switch (tab) {
    case 'appearance':
      return 'appearance';
    case 'models':
      return 'models';
    case 'personas':
      return 'personas';
    case 'connectors':
      return 'connectors';
    case 'memory_privacy':
    case 'voice':
    case 'packs':
    case 'privacy':
    case 'data':
      return 'memory_privacy';
    case 'about':
      return 'about';
    case 'general':
    default:
      return 'general';
  }
}

interface FlagshipTabMeta {
  id: CanonicalSettingsTabId;
  group: 'workspace' | 'system';
  label: string;
  subtitle: string;
  icon: React.ComponentType<{ className?: string }>;
  keywords: string[];
}

export const FLAGSHIP_SETTINGS_TABS: FlagshipTabMeta[] = [
  {
    id: 'general',
    group: 'workspace',
    label: 'General',
    subtitle: 'Startup, language & RTL, chat controls, and automatic updates.',
    icon: Settings,
    keywords: [
      'general',
      'startup',
      'tray',
      'hotkey',
      'language',
      'rtl',
      'ltr',
      'simplify chat controls',
      'name',
      'display name',
      'updates',
      'auto check',
      'auto download',
      'default model',
    ],
  },
  {
    id: 'appearance',
    group: 'workspace',
    label: 'Appearance',
    subtitle: 'Theme, editorial palette, reading width, font scale, and density.',
    icon: Palette,
    keywords: [
      'appearance',
      'theme',
      'dark',
      'light',
      'system',
      'palette',
      'atelier clay',
      'emerald pine',
      'width',
      'font',
      'density',
      'compact',
      'comfortable',
    ],
  },
  {
    id: 'models',
    group: 'workspace',
    label: 'Models & Providers',
    subtitle: 'Encrypted API keys, local Ollama & LM Studio runtimes, and smart routing.',
    icon: Cpu,
    keywords: [
      'models',
      'providers',
      'groq',
      'nvidia',
      'google',
      'gemini',
      'openrouter',
      'openai',
      'anthropic',
      'deepseek',
      'ollama',
      'lm studio',
      'custom',
      'api key',
      'dpapi',
      'routing',
      'rescan',
      'bulk import',
    ],
  },
  {
    id: 'personas',
    group: 'workspace',
    label: 'Personas & Instructions',
    subtitle: 'Starter and custom personas edited in a focused slide-over drawer.',
    icon: Bot,
    keywords: ['personas', 'instructions', 'system prompt', 'temperature', 'custom persona'],
  },
  {
    id: 'connectors',
    group: 'system',
    label: 'Tools & Connectors',
    subtitle: 'Web search providers, MCP servers, and terminal isolation.',
    icon: Plug,
    keywords: [
      'tools',
      'connectors',
      'search',
      'duckduckgo',
      'searxng',
      'tavily',
      'brave',
      'you',
      'mcp',
      'terminal',
      'docker',
      'wsl',
      'sandbox',
    ],
  },
  {
    id: 'memory_privacy',
    group: 'system',
    label: 'Memory, Packs & Privacy',
    subtitle: 'Feature packs, personal intelligence, offline voice, backups, and remote QR.',
    icon: Database,
    keywords: [
      'memory',
      'personal intelligence',
      'cross-chat',
      'packs',
      'kokoro',
      'piper',
      'voice',
      'tts',
      'rag',
      'playwright',
      'workspace',
      'backup',
      'restore',
      'privacy',
      'remote access',
      'tailscale',
      'lan',
      'qr',
      'telemetry',
    ],
  },
  {
    id: 'about',
    group: 'system',
    label: 'About & Updates',
    subtitle: 'Version, updates, creator attribution, bug reports, release notes, and diagnostics.',
    icon: Info,
    keywords: [
      'about',
      'version',
      'updates',
      'check for updates',
      'mo-h101',
      'apache',
      'github',
      'bug',
      'discussions',
      'release notes',
      'diagnostics',
      'licenses',
      'logs',
      'developer mode',
    ],
  },
];

export interface SettingsViewProps {
  isOpen: boolean;
  initialTab?: SettingsTabId;
  onClose: () => void;
  theme: ThemePreference;
  palette: PaletteName;
  density: DensityMode;
  onSetTheme: (t: ThemePreference) => void;
  onSetPalette: (p: PaletteName) => void;
  onSetDensity: (d: DensityMode) => void;
  simplifyChatControls: boolean;
  onSetSimplifyChatControls: (val: boolean) => void;
  developerMode: boolean;
  onSetDeveloperMode: (val: boolean) => void;
  rtlMode: 'auto' | 'ltr' | 'rtl';
  onSetRtlMode: (mode: 'auto' | 'ltr' | 'rtl') => void;
  models: ModelItem[];
  selectedModelId: string;
  onSelectModel: (id: string) => void;
  onModelsRefresh?: () => void | Promise<void>;
  toolServers?: ToolServerInfo[];
  onToggleToolServer?: (name: string, enabled: boolean) => void;
  onReconnectToolServer?: (name: string) => void;
  onOpenMemoryDrawer?: () => void;
  ttsRate: number;
  onSetTTSRate: (rate: number) => void;
  onPersonasChanged?: (personas: PersonaItem[]) => void;
  onPacksChanged?: (packs: PackItem[]) => void;
  onTerminalStatusChange?: (status: TerminalIsolationStatus) => void;
  onUserDisplayNameChanged?: (nextName: string) => void;
  onWorkspaceDirChanged?: (nextDir: string, nextRecent?: string[]) => void;
  onToast?: (msg: string, tone?: 'info' | 'success' | 'error') => void;
  updater?: AppUpdaterState;
  hasActiveWork?: boolean;
}

const DEFAULT_FALLBACK_SETTINGS: SettingsPayload = {
  general: {
    theme: 'system',
    palette: 'atelier-clay',
    density: 'comfortable',
    chat_width: 'default',
    font_scale: 'md',
    language: 'auto',
    user_display_name: '',
    simplify_chat_controls: true,
    workspace_dir: '',
    onboarding_completed: true,
    skipped_demo: false,
    onboarding_path: '',
  },
  models: {
    default_model: 'auto',
    quick_model: 'auto',
    model_routing_enabled: true,
    active_provider: 'free_router',
    ollama_base_url: '',
    lmstudio_base_url: '',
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
  secrets: {},
};

export const SettingsView: React.FC<SettingsViewProps> = ({
  isOpen,
  initialTab = 'general',
  onClose,
  theme,
  palette,
  density,
  onSetTheme,
  onSetPalette,
  onSetDensity,
  simplifyChatControls,
  onSetSimplifyChatControls,
  developerMode,
  onSetDeveloperMode,
  rtlMode,
  onSetRtlMode,
  models,
  selectedModelId,
  onSelectModel,
  onModelsRefresh = () => {},
  toolServers = [],
  onToggleToolServer = () => {},
  onReconnectToolServer = () => {},
  onOpenMemoryDrawer = () => {},
  ttsRate,
  onSetTTSRate,
  onPersonasChanged,
  onPacksChanged,
  onTerminalStatusChange,
  onUserDisplayNameChanged,
  onWorkspaceDirChanged,
  onToast,
  updater: externalUpdater,
  hasActiveWork = false,
}) => {
  const internalUpdater = useAppUpdater({ disableAutoTimer: true, skipAboutFetch: true });
  const updater = externalUpdater || internalUpdater;

  const [activeTab, setActiveTab] = useState<CanonicalSettingsTabId>(() =>
    normalizeSettingsTabId(initialTab)
  );
  const [searchQuery, setSearchQuery] = useState('');
  const [loading, setLoading] = useState(true);
  const [settingsData, setSettingsData] = useState<SettingsPayload>(DEFAULT_FALLBACK_SETTINGS);
  const [aboutInfo, setAboutInfo] = useState<AboutInfoResponse | null>(null);
  const [personas, setPersonas] = useState<PersonaItem[]>([]);
  const [packs, setPacks] = useState<PackItem[]>([]);
  const [packDisk, setPackDisk] = useState<PackDiskStatus | null>(null);
  const [probes, setProbes] = useState<HostProbesResponse | null>(null);
  const [vaultStatus, setVaultStatus] = useState<VaultStatusResponse | null>(null);
  const [remoteInfo, setRemoteInfo] = useState<RemoteAccessNetworkInfo | null>(null);
  const [terminalStatus, setTerminalStatus] = useState<TerminalIsolationStatus | null>(null);
  const [displayNameDraft, setDisplayNameDraft] = useState('');
  const [restartReasons, setRestartReasons] = useState<string[]>([]);
  const [restartingBanner, setRestartingBanner] = useState(false);

  const [saveState, setSaveState] = useState<QuietSaveState>('idle');
  const [saveError, setSaveError] = useState<string | null>(null);
  const saveTimerRef = useRef<number | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  // Stable callback refs so mount-time fetch NEVER re-loops on unstable parent callbacks (G-07)
  const onPersonasChangedRef = useRef(onPersonasChanged);
  onPersonasChangedRef.current = onPersonasChanged;
  const onPacksChangedRef = useRef(onPacksChanged);
  onPacksChangedRef.current = onPacksChanged;
  const onTerminalStatusChangeRef = useRef(onTerminalStatusChange);
  onTerminalStatusChangeRef.current = onTerminalStatusChange;
  const hydrateUpdatesRef = useRef(updater.hydrateUpdatePreferences);
  hydrateUpdatesRef.current = updater.hydrateUpdatePreferences;

  useEffect(() => {
    if (isOpen) {
      setActiveTab(normalizeSettingsTabId(initialTab));
    }
  }, [isOpen, initialTab]);

  const reportSaveStatus = useCallback(
    (next: 'saving' | 'saved' | 'error', error?: string) => {
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
        saveTimerRef.current = null;
      }
      setSaveState(next);
      setSaveError(error || null);
      if (next === 'saved') {
        saveTimerRef.current = window.setTimeout(() => {
          setSaveState('idle');
        }, 1500);
      }
    },
    []
  );

  useEffect(() => {
    return () => {
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
      }
    };
  }, []);

  // Single-shot data load when Settings opens (G-07 compliant: <= 2 calls even in StrictMode)
  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    setLoading(true);

    void (async () => {
      const [
        settingsRes,
        aboutRes,
        personasRes,
        packsRes,
        probesRes,
        vaultRes,
        remoteRes,
        termRes,
      ] = await Promise.allSettled([
        getSettings(),
        getAboutInfo(),
        listPersonas(),
        listPacks(),
        getOnboardingProbes(),
        getVaultStatus(),
        fetchRemoteAccessInfo(),
        fetchTerminalStatus(),
      ]);

      if (cancelled) return;

      if (settingsRes.status === 'fulfilled' && settingsRes.value) {
        setSettingsData(settingsRes.value);
        setDisplayNameDraft(settingsRes.value.general?.user_display_name || '');
        if (settingsRes.value.updates) {
          hydrateUpdatesRef.current({
            autoCheck: settingsRes.value.updates.auto_check,
            autoDownload: settingsRes.value.updates.auto_download,
            lastCheckedAt: settingsRes.value.updates.last_checked_at,
          });
        }
      }
      if (aboutRes.status === 'fulfilled' && aboutRes.value) {
        setAboutInfo(aboutRes.value);
      }
      if (personasRes.status === 'fulfilled' && Array.isArray(personasRes.value)) {
        setPersonas(personasRes.value);
        onPersonasChangedRef.current?.(personasRes.value);
      }
      if (packsRes.status === 'fulfilled' && packsRes.value) {
        setPacks(packsRes.value.packs || []);
        setPackDisk(packsRes.value.disk || null);
        onPacksChangedRef.current?.(packsRes.value.packs || []);
      }
      if (probesRes.status === 'fulfilled' && probesRes.value) {
        setProbes(probesRes.value);
      }
      if (vaultRes.status === 'fulfilled' && vaultRes.value) {
        setVaultStatus(vaultRes.value);
      }
      if (remoteRes.status === 'fulfilled' && remoteRes.value) {
        setRemoteInfo(remoteRes.value);
      }
      if (termRes.status === 'fulfilled' && termRes.value) {
        setTerminalStatus(termRes.value);
        onTerminalStatusChangeRef.current?.(termRes.value);
      }

      setLoading(false);
    })();

    return () => {
      cancelled = true;
    };
  }, [isOpen]);

  // Global keyboard shortcuts inside Settings: Ctrl+F focuses search, Esc closes Settings
  // (Slide-Over Drawers attach capture-phase Esc listeners with stopImmediatePropagation so
  // pressing Esc closes any open drawer first without closing Settings.)
  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
        e.preventDefault();
        searchInputRef.current?.focus();
        return;
      }
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  const filteredTabs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return FLAGSHIP_SETTINGS_TABS;
    return FLAGSHIP_SETTINGS_TABS.filter(
      (t) =>
        t.label.toLowerCase().includes(q) ||
        t.subtitle.toLowerCase().includes(q) ||
        t.keywords.some((kw) => kw.includes(q))
    );
  }, [searchQuery]);

  // Auto-select first matching tab when searching
  useEffect(() => {
    if (searchQuery.trim() && filteredTabs.length > 0) {
      if (!filteredTabs.some((t) => t.id === activeTab)) {
        setActiveTab(filteredTabs[0].id);
      }
    }
  }, [searchQuery, filteredTabs, activeTab]);

  const patchGeneral = useCallback(
    async (partial: Record<string, unknown>) => {
      reportSaveStatus('saving');
      try {
        const res = await patchSettings({ general: partial });
        setSettingsData(res.settings);
        reportSaveStatus('saved');
      } catch (err) {
        reportSaveStatus('error', err instanceof Error ? err.message : 'Save failed.');
      }
    },
    [reportSaveStatus]
  );

  const handleRefreshPersonas = useCallback(async () => {
    const next = await listPersonas();
    setPersonas(next);
    onPersonasChangedRef.current?.(next);
  }, []);

  const handleRefreshPacks = useCallback(async () => {
    const next = await listPacks();
    setPacks(next.packs || []);
    setPackDisk(next.disk || null);
    onPacksChangedRef.current?.(next.packs || []);
  }, []);

  const handleRescanLocal = useCallback(async () => {
    const [nextProbes] = await Promise.all([
      getOnboardingProbes().catch(() => null),
      Promise.resolve(onModelsRefresh()),
    ]);
    if (nextProbes) setProbes(nextProbes);
  }, [onModelsRefresh]);

  const activeProviderSlugs = useMemo(() => {
    const configured: string[] = [];
    const sec = settingsData.secrets || {};
    const map: Array<[string, string]> = [
      ['groq_api_key', 'groq'],
      ['nvidia_api_key', 'nvidia'],
      ['google_api_key', 'google'],
      ['openrouter_api_key', 'openrouter'],
      ['openai_api_key', 'openai'],
      ['anthropic_api_key', 'anthropic'],
      ['deepseek_api_key', 'deepseek'],
    ];
    for (const [k, slug] of map) {
      if (sec[k]?.configured) configured.push(slug);
    }
    if (probes?.probes?.ollama?.available) configured.push('ollama');
    if (probes?.probes?.lmstudio?.available) configured.push('lmstudio');
    return configured;
  }, [settingsData.secrets, probes]);

  const installedPackIds = useMemo(
    () => packs.filter((p) => p.installed).map((p) => p.id),
    [packs]
  );

  if (!isOpen) return null;

  const workspaceTabs = filteredTabs.filter((t) => t.group === 'workspace');
  const systemTabs = filteredTabs.filter((t) => t.group === 'system');
  const activeTabMeta =
    FLAGSHIP_SETTINGS_TABS.find((t) => t.id === activeTab) || FLAGSHIP_SETTINGS_TABS[0];

  const chatWidth = (settingsData.general?.chat_width as 'default' | 'wide' | 'full') || 'default';
  const fontScale = (settingsData.general?.font_scale as 'sm' | 'md' | 'lg') || 'md';

  const applyChatWidth = (next: 'default' | 'wide' | 'full') => {
    const root = document.documentElement;
    if (next === 'wide') root.style.setProperty('--prose-max-width', '960px');
    else if (next === 'full') root.style.setProperty('--prose-max-width', '100%');
    else root.style.setProperty('--prose-max-width', '768px');
    void patchGeneral({ chat_width: next });
  };

  const applyFontScale = (next: 'sm' | 'md' | 'lg') => {
    const root = document.documentElement;
    if (next === 'sm') root.style.setProperty('--prose-font-size', '0.875rem');
    else if (next === 'lg') root.style.setProperty('--prose-font-size', '1.0625rem');
    else root.style.setProperty('--prose-font-size', '0.9375rem');
    void patchGeneral({ font_scale: next });
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="OpenSolen Settings"
      data-testid="settings-view-dialog"
      className="fixed inset-0 z-40 flex flex-col overflow-hidden bg-[var(--bg-l0)] text-[var(--text-primary)]"
    >
      {/* Sticky Shrink-0 Top Header */}
      <header
        data-testid="settings-section-header"
        className="shrink-0 z-20 flex items-center justify-between gap-4 px-5 py-3 border-b border-[var(--border-subtle)] bg-[var(--bg-l1)]"
      >
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={onClose}
            aria-label="Back to Chat"
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-[8px] text-[13px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-l2)] border border-transparent hover:border-[var(--border-subtle)] transition-colors duration-150"
          >
            <ArrowLeft className="w-4 h-4 rtl:-scale-x-100" />
            <span>Back to Chat</span>
            <kbd className="hidden sm:inline-flex ms-1 px-1.5 py-0.5 text-[10px] font-mono rounded bg-[var(--bg-l2)] border border-[var(--border-subtle)] text-[var(--text-muted)]">
              Esc
            </kbd>
          </button>
          <span className="h-4 w-px bg-[var(--border-subtle)] hidden sm:inline-block" />
          <h1 className="text-[14.5px] font-semibold text-[var(--text-primary)] truncate hidden sm:block">
            Settings
          </h1>
        </div>

        <div className="flex items-center gap-3 flex-1 max-w-[340px]">
          <div className="relative flex-1">
            <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute start-3 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              ref={searchInputRef}
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search settings… (Ctrl+F)"
              aria-label="Search settings"
              className="w-full ps-8 pe-7 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[12.5px] text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
            />
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                aria-label="Clear settings search"
                className="absolute end-2 top-1/2 -translate-y-1/2 text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
          <QuietSaveIndicator state={saveState} errorMessage={saveError} />
        </div>
      </header>

      {/* Restart-Required Notice Banner (only when a server-level field changed) */}
      {restartReasons.length > 0 && (
        <div
          data-testid="restart-required-banner"
          className="shrink-0 px-5 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--accent-tint)] flex flex-wrap items-center justify-between gap-3 text-[12.5px]"
        >
          <span className="text-[var(--accent-text)] font-medium">
            Restart services to apply: {restartReasons.join(' ')}
          </span>
          <button
            type="button"
            disabled={restartingBanner}
            onClick={async () => {
              setRestartingBanner(true);
              try {
                const res = await restartDesktopServices();
                if (res.restarted) setRestartReasons([]);
                reportSaveStatus(res.restarted ? 'saved' : 'error', res.message);
              } finally {
                setRestartingBanner(false);
              }
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1 rounded-[8px] text-[12px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] disabled:opacity-60"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${restartingBanner ? 'animate-spin' : ''}`} />
            <span>{restartingBanner ? 'Restarting…' : 'Restart Services'}</span>
          </button>
        </div>
      )}

      {/* Main Spatial Layout: 220px Sticky Left Nav Rail + Native Scroll Content Pane */}
      <div className="flex-1 min-h-0 flex overflow-hidden">
        <nav
          aria-label="Settings sections"
          className="w-[220px] shrink-0 border-e border-[var(--border-subtle)] bg-[var(--bg-l1)] overflow-y-auto overscroll-contain px-3 py-4 hidden md:block"
        >
          <div role="tablist" aria-orientation="vertical" className="space-y-5">
          {workspaceTabs.length > 0 && (
            <div className="space-y-1">
              <div className="px-2.5 pb-1 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                Workspace
              </div>
              {workspaceTabs.map((tab) => {
                const Icon = tab.icon;
                const selected = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    data-testid={`settings-tab-${tab.id}`}
                    onClick={() => setActiveTab(tab.id)}
                    className={`relative w-full flex items-center gap-2.5 px-2.5 py-2 rounded-[8px] text-[13px] font-medium transition-colors duration-150 text-start ${
                      selected
                        ? 'bg-[var(--accent-tint)] text-[var(--accent-text)]'
                        : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)]'
                    }`}
                  >
                    {selected && (
                      <span
                        aria-hidden="true"
                        data-testid={`settings-tab-indicator-${tab.id}`}
                        className="absolute start-0 top-1.5 bottom-1.5 w-[3px] rounded-full bg-[var(--accent-fill)]"
                      />
                    )}
                    <Icon className="w-4 h-4 shrink-0" />
                    <span className="truncate">{tab.label}</span>
                  </button>
                );
              })}
            </div>
          )}

          {systemTabs.length > 0 && (
            <div className="space-y-1">
              <div className="px-2.5 pb-1 text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                System
              </div>
              {systemTabs.map((tab) => {
                const Icon = tab.icon;
                const selected = activeTab === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    data-testid={`settings-tab-${tab.id}`}
                    onClick={() => setActiveTab(tab.id)}
                    className={`relative w-full flex items-center gap-2.5 px-2.5 py-2 rounded-[8px] text-[13px] font-medium transition-colors duration-150 text-start ${
                      selected
                        ? 'bg-[var(--accent-tint)] text-[var(--accent-text)]'
                        : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)]'
                    }`}
                  >
                    {selected && (
                      <span
                        aria-hidden="true"
                        data-testid={`settings-tab-indicator-${tab.id}`}
                        className="absolute start-0 top-1.5 bottom-1.5 w-[3px] rounded-full bg-[var(--accent-fill)]"
                      />
                    )}
                    <Icon className="w-4 h-4 shrink-0" />
                    <span className="truncate">{tab.label}</span>
                  </button>
                );
              })}
            </div>
          )}
          </div>
        </nav>

        {/* Plain Native Scroll Pane (NO Radix ScrollArea flex bug) */}
        <main className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-5 sm:px-8 py-6">
          {/* Mobile Tab Selector */}
          <div className="md:hidden mb-5">
            <select
              aria-label="Select settings section"
              value={activeTab}
              onChange={(e) => setActiveTab(e.target.value as CanonicalSettingsTabId)}
              className="w-full px-3 py-2 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[13px] text-[var(--text-primary)]"
            >
              {filteredTabs.map((tab) => (
                <option key={tab.id} value={tab.id}>
                  {tab.label}
                </option>
              ))}
            </select>
          </div>

          <div className="max-w-[720px] mx-auto space-y-8 pb-12">
            <div className="border-b border-[var(--border-subtle)] pb-4">
              <h2 className="text-[19px] font-semibold tracking-[-0.015em] text-[var(--text-primary)]">
                {activeTabMeta.label}
              </h2>
              <p className="mt-1 text-[13px] text-[var(--text-secondary)]">
                {activeTabMeta.subtitle}
              </p>
            </div>

            {loading ? (
              <div className="py-12 flex items-center justify-center gap-2 text-[13px] text-[var(--text-secondary)]">
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>Loading settings…</span>
              </div>
            ) : (
              <>
                {/* Tab 1: General */}
                {activeTab === 'general' && (
                  <div className="space-y-8" data-testid="settings-panel-general">
                    <SettingsSection
                      title="Profile & Chat Controls"
                      description="Personalize greetings, text direction, and chat toolbar simplicity."
                    >
                      <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-4">
                        <div className="flex flex-wrap items-center justify-between gap-3">
                          <label
                            htmlFor="settings-display-name"
                            className="text-[13px] font-medium text-[var(--text-primary)]"
                          >
                            Your Name
                          </label>
                          <div className="flex items-center gap-2">
                            <input
                              id="settings-display-name"
                              type="text"
                              value={displayNameDraft}
                              onChange={(e) => setDisplayNameDraft(e.target.value)}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter' && !isImeComposing(e)) {
                                  e.preventDefault();
                                  const cleaned = displayNameDraft.trim();
                                  onUserDisplayNameChanged?.(cleaned);
                                  void patchGeneral({ user_display_name: cleaned });
                                }
                              }}
                              onBlur={() => {
                                const cleaned = displayNameDraft.trim();
                                if (cleaned !== (settingsData.general?.user_display_name || '')) {
                                  onUserDisplayNameChanged?.(cleaned);
                                  void patchGeneral({ user_display_name: cleaned });
                                }
                              }}
                              placeholder="Optional greeting name"
                              className="w-[220px] px-3 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[13px] text-[var(--text-primary)]"
                            />
                          </div>
                        </div>

                        <div className="pt-3 border-t border-[var(--border-subtle)] flex flex-wrap items-center justify-between gap-3">
                          <label
                            htmlFor="settings-language-rtl"
                            className="text-[13px] font-medium text-[var(--text-primary)]"
                          >
                            Language &amp; Text Direction
                          </label>
                          <select
                            id="settings-language-rtl"
                            value={rtlMode}
                            onChange={(e) => {
                              const next = e.target.value as 'auto' | 'ltr' | 'rtl';
                              onSetRtlMode(next);
                              void patchGeneral({ language: next });
                            }}
                            className="px-3 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[13px] text-[var(--text-primary)]"
                          >
                            <option value="auto">Auto (EN / Persian RTL)</option>
                            <option value="ltr">Left-to-Right (LTR)</option>
                            <option value="rtl">Right-to-Left (Persian / RTL)</option>
                          </select>
                        </div>

                        <div className="pt-3 border-t border-[var(--border-subtle)] flex items-center justify-between gap-4">
                          <div>
                            <div className="text-[13px] font-medium text-[var(--text-primary)]">
                              Simplify Chat Controls
                            </div>
                            <p className="text-[12px] text-[var(--text-secondary)]">
                              Keep the composer focused and hide secondary toolbars until needed.
                            </p>
                          </div>
                          <Switch
                            checked={simplifyChatControls}
                            onCheckedChange={(checked) => {
                              onSetSimplifyChatControls(checked);
                              void patchGeneral({ simplify_chat_controls: checked });
                            }}
                            aria-label="Simplify Chat Controls"
                          />
                        </div>
                      </div>
                    </SettingsSection>

                    <SettingsSection
                      title="Desktop & Automatic Updates"
                      description="Global hotkey Ctrl+Shift+O toggles OpenSolen from the system tray."
                    >
                      <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-4">
                        <div className="flex items-start justify-between gap-4">
                          <div>
                            <div className="text-[13px] font-medium text-[var(--text-primary)]">
                              Check for updates automatically
                            </div>
                            <p className="text-[12px] text-[var(--text-secondary)] mt-0.5">
                              Checks GitHub for signed release updates at most once every 24 hours,
                              delayed 30s after launch. Sends zero user IDs or telemetry. Turn off
                              for 100% air-gapped operation.
                            </p>
                          </div>
                          <Switch
                            checked={updater.autoCheck}
                            onCheckedChange={(checked) => {
                              reportSaveStatus('saving');
                              void updater
                                .setUpdatePreferences({ autoCheck: checked })
                                .then(() => reportSaveStatus('saved'))
                                .catch(() => reportSaveStatus('error'));
                            }}
                            aria-label="Check for updates automatically"
                          />
                        </div>

                        <div className="pt-3 border-t border-[var(--border-subtle)] flex items-start justify-between gap-4">
                          <div>
                            <div className="text-[13px] font-medium text-[var(--text-primary)]">
                              Download updates in background
                            </div>
                            <p className="text-[12px] text-[var(--text-secondary)] mt-0.5">
                              Automatically download verified updates in the background and prompt
                              to restart.
                            </p>
                          </div>
                          <Switch
                            checked={updater.autoDownload}
                            disabled={!updater.canSelfUpdate}
                            onCheckedChange={(checked) => {
                              reportSaveStatus('saving');
                              void updater
                                .setUpdatePreferences({ autoDownload: checked })
                                .then(() => reportSaveStatus('saved'))
                                .catch(() => reportSaveStatus('error'));
                            }}
                            aria-label="Download updates in background"
                          />
                        </div>
                      </div>
                    </SettingsSection>
                  </div>
                )}

                {/* Tab 2: Appearance */}
                {activeTab === 'appearance' && (
                  <div className="space-y-8" data-testid="settings-panel-appearance">
                    <SettingsSection
                      title="Theme & Editorial Palette"
                      description="Calm four-layer surfaces tuned for WCAG 2.1 AA contrast in both Dark and Light modes."
                    >
                      <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-4">
                        <div className="space-y-2">
                          <div className="text-[13px] font-medium text-[var(--text-primary)]">
                            Theme
                          </div>
                          <div className="grid grid-cols-3 gap-2">
                            {(['system', 'light', 'dark'] as ThemePreference[]).map((opt) => (
                              <button
                                key={opt}
                                type="button"
                                aria-pressed={theme === opt}
                                onClick={() => {
                                  onSetTheme(opt);
                                  void patchGeneral({ theme: opt });
                                }}
                                className={`px-3 py-2 rounded-[8px] text-[13px] font-medium capitalize border transition-colors duration-150 ${
                                  theme === opt
                                    ? 'border-[var(--accent-fill)] bg-[var(--accent-tint)] text-[var(--accent-text)]'
                                    : 'border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                                }`}
                              >
                                {opt}
                              </button>
                            ))}
                          </div>
                        </div>

                        <div className="pt-3 border-t border-[var(--border-subtle)] space-y-2">
                          <div className="text-[13px] font-medium text-[var(--text-primary)]">
                            Color Palette
                          </div>
                          <div className="grid grid-cols-2 gap-2">
                            {(
                              [
                                ['atelier-clay', 'Atelier Clay'],
                                ['doomsday-parchment', 'Emerald Pine'],
                              ] as Array<[PaletteName, string]>
                            ).map(([key, label]) => (
                              <button
                                key={key}
                                type="button"
                                aria-pressed={palette === key}
                                onClick={() => {
                                  onSetPalette(key);
                                  void patchGeneral({ palette: key });
                                }}
                                className={`px-3 py-2 rounded-[8px] text-[13px] font-medium border transition-colors duration-150 ${
                                  palette === key
                                    ? 'border-[var(--accent-fill)] bg-[var(--accent-tint)] text-[var(--accent-text)]'
                                    : 'border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                                }`}
                              >
                                {label}
                              </button>
                            ))}
                          </div>
                        </div>
                      </div>
                    </SettingsSection>

                    <SettingsSection
                      title="Reading Width, Font Scale & Density"
                      description="Optimize message line lengths and information density for your display."
                    >
                      <div className="rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-4 space-y-4">
                        <div className="space-y-2">
                          <div className="text-[13px] font-medium text-[var(--text-primary)]">
                            Chat Reading Width
                          </div>
                          <div className="grid grid-cols-3 gap-2">
                            {(
                              [
                                ['default', 'Default (768px)'],
                                ['wide', 'Wide (960px)'],
                                ['full', 'Full'],
                              ] as Array<['default' | 'wide' | 'full', string]>
                            ).map(([key, label]) => (
                              <button
                                key={key}
                                type="button"
                                aria-pressed={chatWidth === key}
                                onClick={() => applyChatWidth(key)}
                                className={`px-3 py-2 rounded-[8px] text-[12.5px] font-medium border transition-colors duration-150 ${
                                  chatWidth === key
                                    ? 'border-[var(--accent-fill)] bg-[var(--accent-tint)] text-[var(--accent-text)]'
                                    : 'border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                                }`}
                              >
                                {label}
                              </button>
                            ))}
                          </div>
                        </div>

                        <div className="pt-3 border-t border-[var(--border-subtle)] space-y-2">
                          <div className="text-[13px] font-medium text-[var(--text-primary)]">
                            Font Scale
                          </div>
                          <div className="grid grid-cols-3 gap-2">
                            {(
                              [
                                ['sm', 'Small'],
                                ['md', 'Default'],
                                ['lg', 'Large'],
                              ] as Array<['sm' | 'md' | 'lg', string]>
                            ).map(([key, label]) => (
                              <button
                                key={key}
                                type="button"
                                aria-pressed={fontScale === key}
                                onClick={() => applyFontScale(key)}
                                className={`px-3 py-2 rounded-[8px] text-[12.5px] font-medium border transition-colors duration-150 ${
                                  fontScale === key
                                    ? 'border-[var(--accent-fill)] bg-[var(--accent-tint)] text-[var(--accent-text)]'
                                    : 'border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                                }`}
                              >
                                {label}
                              </button>
                            ))}
                          </div>
                        </div>

                        <div className="pt-3 border-t border-[var(--border-subtle)] space-y-2">
                          <div className="text-[13px] font-medium text-[var(--text-primary)]">
                            Density
                          </div>
                          <div className="grid grid-cols-2 gap-2">
                            {(['comfortable', 'compact'] as DensityMode[]).map((opt) => (
                              <button
                                key={opt}
                                type="button"
                                aria-pressed={density === opt}
                                onClick={() => {
                                  onSetDensity(opt);
                                  void patchGeneral({ density: opt });
                                }}
                                className={`px-3 py-2 rounded-[8px] text-[13px] font-medium capitalize border transition-colors duration-150 ${
                                  density === opt
                                    ? 'border-[var(--accent-fill)] bg-[var(--accent-tint)] text-[var(--accent-text)]'
                                    : 'border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                                }`}
                              >
                                {opt}
                              </button>
                            ))}
                          </div>
                        </div>
                      </div>
                    </SettingsSection>
                  </div>
                )}

                {/* Tab 3: Models & Providers */}
                {activeTab === 'models' && (
                  <ModelsProvidersTab
                    settings={settingsData}
                    models={models}
                    selectedModelId={selectedModelId}
                    probes={probes}
                    vaultStatus={vaultStatus}
                    onSelectModel={onSelectModel}
                    onModelsRefresh={onModelsRefresh}
                    onSettingsUpdated={setSettingsData}
                    onRescanLocal={handleRescanLocal}
                    onSaveStatus={reportSaveStatus}
                    onRestartNeeded={(reasons) => setRestartReasons(reasons)}
                  />
                )}

                {/* Tab 4: Personas & Instructions */}
                {activeTab === 'personas' && (
                  <PersonasTab
                    personas={personas}
                    models={models}
                    onRefreshPersonas={handleRefreshPersonas}
                    onSaveStatus={reportSaveStatus}
                  />
                )}

                {/* Tab 5: Tools & Connectors */}
                {activeTab === 'connectors' && (
                  <ToolsConnectorsTab
                    settings={settingsData}
                    toolServers={toolServers}
                    terminalStatus={terminalStatus}
                    onToggleToolServer={onToggleToolServer}
                    onReconnectToolServer={onReconnectToolServer}
                    onSettingsUpdated={setSettingsData}
                    onSaveStatus={reportSaveStatus}
                  />
                )}

                {/* Tab 6: Memory, Packs & Privacy */}
                {activeTab === 'memory_privacy' && (
                  <MemoryPacksPrivacyTab
                    settings={settingsData}
                    packs={packs}
                    packDisk={packDisk}
                    remoteInfo={remoteInfo}
                    ttsRate={ttsRate}
                    onSetTTSRate={onSetTTSRate}
                    onOpenMemoryDrawer={onOpenMemoryDrawer}
                    onRefreshPacks={handleRefreshPacks}
                    onRefreshRemoteInfo={async () => {
                      const next = await fetchRemoteAccessInfo().catch(() => null);
                      if (next) setRemoteInfo(next);
                    }}
                    onSettingsUpdated={setSettingsData}
                    onWorkspaceDirChanged={onWorkspaceDirChanged}
                    onToast={onToast}
                    onSaveStatus={reportSaveStatus}
                    onRestartNeeded={(reasons) => setRestartReasons(reasons)}
                  />
                )}

                {/* Tab 7: About & Updates */}
                {activeTab === 'about' && (
                  <AboutUpdatesTab
                    about={aboutInfo}
                    settings={settingsData}
                    updater={updater}
                    hasActiveWork={hasActiveWork}
                    developerMode={developerMode}
                    onSetDeveloperMode={onSetDeveloperMode}
                    activeProviderSlugs={activeProviderSlugs}
                    installedPackIds={installedPackIds}
                    onSaveStatus={reportSaveStatus}
                  />
                )}
              </>
            )}
          </div>
        </main>
      </div>
    </div>
  );
};

export default SettingsView;
