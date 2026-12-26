import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { BRAND } from '../config/brand';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  Copy,
  Cpu,
  Database,
  Download,
  FileArchive,
  FolderOpen,
  Globe,
  Info,
  KeyRound,
  Loader2,
  Lock,
  Palette,
  Pause,
  Play,
  Plug,
  Plus,
  QrCode,
  RefreshCw,
  RotateCcw,
  Search,
  Settings,
  Shield,
  ShieldCheck,
  Smartphone,
  Trash2,
  Upload,
  Volume2,
  Wifi,
  X,
} from 'lucide-react';
import {
  initDesktopBootstrap,
  isTauriDesktopRuntime,
  restartDesktopServices,
} from '../api/desktopIpc';
import {
  type AboutInfoResponse,
  type HostProbesResponse,
  type ImportKeysResponse,
  type ModelItem,
  type PackDiskStatus,
  type PackItem,
  type PersonaItem,
  type RemoteAccessNetworkInfo,
  type SettingsPayload,
  type TerminalIsolationStatus,
  type TestSearchResponse,
  type ToolServerInfo,
  type VaultStatusResponse,
  approveToolPin,
  cancelPack,
  clearAllPersonalMemories,
  createPersona,
  deletePersona,
  enableTailscaleServe,
  exportBackupZip,
  fetchRemoteAccessInfo,
  fetchTerminalStatus,
  getAboutInfo,
  getDiagnosticsBundle,
  getOnboardingProbes,
  getSettings,
  getVaultStatus,
  importEnvToVault,
  importKeys,
  installPack,
  listPacks,
  listPersonas,
  logoutAllRemoteDevices,
  patchSettings,
  pausePack,
  resetPersona,
  restoreBackupZip,
  resumePack,
  synthesizeSpeech,
  testSearchProvider,
  uninstallPack,
  updatePersona,
  validateProviderKey,
  verifyPack,
} from '../api/opensolen';
import { generateQrSvgData } from '../utils/qrSvg';
import type { DensityMode, PaletteName, ThemePreference } from '../hooks/useThemeManager';
import {
  AccordionHeader,
  AccordionItem,
  AccordionPanel,
  AccordionRoot,
  AccordionTrigger,
} from './ui/Accordion';
import {
  AlertDialogBackdrop,
  AlertDialogClose,
  AlertDialogDescription,
  AlertDialogPopup,
  AlertDialogPortal,
  AlertDialogRoot,
  AlertDialogTitle,
} from './ui/AlertDialog';
import {
  DialogBackdrop,
  DialogClose,
  DialogDescription,
  DialogPopup,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from './ui/Dialog';
import { Progress } from './ui/Progress';
import { Slider } from './ui/Slider';
import { Switch } from './ui/Switch';
import { TabsList, TabsPanel, TabsRoot, TabsTab } from './ui/Tabs';

export type SettingsTabId =
  | 'general'
  | 'models'
  | 'voice'
  | 'packs'
  | 'connectors'
  | 'privacy'
  | 'data'
  | 'about';

interface TabMeta {
  id: SettingsTabId;
  label: string;
  subtitle: string;
  icon: React.ComponentType<{ className?: string }>;
  standardKeywords: string[];
  advancedKeywords: string[];
}

const SETTINGS_TABS: TabMeta[] = [
  {
    id: 'general',
    label: 'General & Appearance',
    subtitle: 'Theme, palette, density, text direction, and starter personas.',
    icon: Palette,
    standardKeywords: [
      'theme',
      'dark',
      'light',
      'palette',
      'atelier clay',
      'emerald pine',
      'green',
      'density',
      'compact',
      'comfortable',
      'simplify chat controls',
      'rtl',
      'ltr',
      'language',
      'hotkey',
      'tray',
      'personas',
      'starter personas',
      'developer mode',
      'name',
      'your name',
      'greetings',
      'personalization',
    ],
    advancedKeywords: ['developer mode', 'startup', 'hotkey'],
  },
  {
    id: 'models',
    label: 'AI Models & Providers',
    subtitle: 'Configure free-tier API keys, local runtimes, and routing.',
    icon: Cpu,
    standardKeywords: [
      'groq',
      'google',
      'gemini',
      'openrouter',
      'ollama',
      'lm studio',
      'rescan',
      'openai',
      'anthropic',
      'deepseek',
      'custom',
      'api key',
      'default model',
      'cooldown',
      'dpapi',
    ],
    advancedKeywords: [
      'quick model',
      'routing',
      'smart routing',
      'timeout',
      'model routes',
      'override',
    ],
  },
  {
    id: 'voice',
    label: 'Voice & Speech',
    subtitle: 'Neural text-to-speech engine, voices, and playback speed.',
    icon: Volume2,
    standardKeywords: [
      'tts',
      'voice',
      'speech',
      'kokoro',
      'piper',
      'speed',
      'rate',
      'browser fallback',
      'auto read',
    ],
    advancedKeywords: [
      'idle ttl',
      'piper-helper',
      'persian',
      'isolated subprocess',
      'ttl seconds',
    ],
  },
  {
    id: 'packs',
    label: 'Optional Packs',
    subtitle: 'Downloadable offline voice, RAG embedding, and browser packs.',
    icon: Download,
    standardKeywords: [
      'packs',
      'add-ons',
      'kokoro',
      'piper',
      'rag',
      'bge',
      'playwright',
      'chromium',
      'sha-256',
      'verify',
      'disk space',
      'model card',
      'ohf',
    ],
    advancedKeywords: ['sha-256', 'model card', 'provenance'],
  },
  {
    id: 'connectors',
    label: 'Connectors & Tools',
    subtitle: 'Web search providers, MCP connectors, and terminal isolation.',
    icon: Plug,
    standardKeywords: [
      'search',
      'duckduckgo',
      'experimental keyless search',
      'you search',
      'searxng',
      'tavily',
      'brave',
      'test search',
      'mcp',
      'connectors',
      '403',
    ],
    advancedKeywords: [
      'terminal isolation',
      'docker',
      'wsl',
      'wsl2',
      'local jail',
      'mcp_servers.json',
      'sandbox',
    ],
  },
  {
    id: 'privacy',
    label: 'Privacy & Remote Access',
    subtitle: 'Cross-Chat Memory, Personal Intelligence, passphrase lock, and Tailscale.',
    icon: Shield,
    standardKeywords: [
      'memory',
      'cross-chat memory',
      'remember',
      'personal intelligence',
      'forget',
      'incognito',
      'name',
      'personalization',
      'telemetry',
      'disabled',
      'free-tier reminders',
      'remote access',
      'passphrase',
      'argon2id',
      'sign out all',
      'tailscale',
      'funnel',
      'https',
    ],
    advancedKeywords: [
      'bind host',
      'port',
      'opensolen_host',
      'opensolen_port',
      'localhost bypass',
      'proxy',
      'rate limit',
      'lan host',
    ],
  },
  {
    id: 'data',
    label: 'Data & Backup',
    subtitle: 'Workspace path, DPAPI secret vault, encrypted backups, and diagnostics.',
    icon: Database,
    standardKeywords: [
      'workspace',
      'memory',
      'backup',
      'export',
      'restore',
      'zip',
      'vault',
      'import env',
      'dpapi',
    ],
    advancedKeywords: [
      'diagnostics',
      'diagnostic bundle',
      'redacted',
      'secretredactor',
      'troubleshooting',
    ],
  },
  {
    id: 'about',
    label: 'About & Licenses',
    subtitle: 'Version info, open-source notices, and model card provenance.',
    icon: Info,
    standardKeywords: [
      'about',
      'version',
      'apache-2.0',
      'license',
      'licenses',
      'telemetry',
      'catalog sync',
      'catalog_sync_disabled',
      'model cards',
    ],
    advancedKeywords: ['catalog_sync_disabled', 'notices'],
  },
];

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 MB';
  const gb = bytes / (1024 * 1024 * 1024);
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  return `${Math.round(bytes / (1024 * 1024))} MB`;
}

export interface SettingsViewProps {
  isOpen: boolean;
  initialTab?: SettingsTabId;
  onClose: () => void;
  theme: ThemePreference;
  palette: PaletteName;
  density: DensityMode;
  onSetTheme: (next: ThemePreference) => void;
  onSetPalette: (next: PaletteName) => void;
  onSetDensity: (next: DensityMode) => void;
  simplifyChatControls: boolean;
  onSetSimplifyChatControls: (next: boolean) => void;
  developerMode: boolean;
  onSetDeveloperMode: (next: boolean) => void;
  rtlMode: 'auto' | 'ltr' | 'rtl';
  onSetRtlMode: (next: 'auto' | 'ltr' | 'rtl') => void;
  models: ModelItem[];
  selectedModelId: string;
  onSelectModel: (modelId: string) => void;
  onModelsRefresh?: () => Promise<void> | void;
  toolServers: ToolServerInfo[];
  onToggleToolServer?: (serverId: string, enabled: boolean) => Promise<void>;
  onReconnectToolServer?: (serverId: string) => Promise<void>;
  ttsRate: number;
  onSetTTSRate: (rate: number) => void;
  onPersonasChanged?: (personas: PersonaItem[]) => void;
  onPacksChanged?: (packs: PackItem[]) => void;
  onTerminalStatusChange?: (status: TerminalIsolationStatus) => void;
  onWorkspaceDirChanged?: (workspaceDir: string, recentFolders?: string[]) => void;
  onUserDisplayNameChanged?: (nextName: string) => void;
  onOpenMemoryDrawer?: () => void;
  onToast?: (message: string) => void;
}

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
  onModelsRefresh,
  toolServers,
  onToggleToolServer,
  onReconnectToolServer,
  ttsRate,
  onSetTTSRate,
  onPersonasChanged,
  onPacksChanged,
  onTerminalStatusChange,
  onWorkspaceDirChanged,
  onUserDisplayNameChanged,
  onOpenMemoryDrawer,
  onToast,
}) => {
  const [activeTab, setActiveTab] = useState<SettingsTabId>(initialTab);
  const [searchQuery, setSearchQuery] = useState('');
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const [settingsData, setSettingsData] = useState<SettingsPayload | null>(null);
  const [userDisplayNameDraft, setUserDisplayNameDraft] = useState('');
  const [loading, setLoading] = useState(false);

  // Sticky Restart-Required Banner
  const [restartReasons, setRestartReasons] = useState<string[]>([]);
  const [restarting, setRestarting] = useState(false);

  // High-impact explicit Save/Cancel drafts
  const [highImpactDraft, setHighImpactDraft] = useState<{
    workspace_dir: string;
    custom_base_url: string;
    opensolen_host: string;
    opensolen_port: string;
    opensolen_tailscale_hostname: string;
    searxng_url: string;
    groq_api_key: string;
    google_api_key: string;
    openrouter_api_key: string;
    nvidia_api_key: string;
    openai_api_key: string;
    anthropic_api_key: string;
    deepseek_api_key: string;
    custom_api_key: string;
    you_api_key: string;
    tavily_api_key: string;
    brave_api_key: string;
    remote_passphrase: string;
  }>({
    workspace_dir: '',
    custom_base_url: '',
    opensolen_host: '127.0.0.1',
    opensolen_port: '8000',
    opensolen_tailscale_hostname: '',
    searxng_url: '',
    groq_api_key: '',
    google_api_key: '',
    openrouter_api_key: '',
    nvidia_api_key: '',
    openai_api_key: '',
    anthropic_api_key: '',
    deepseek_api_key: '',
    custom_api_key: '',
    you_api_key: '',
    tavily_api_key: '',
    brave_api_key: '',
    remote_passphrase: '',
  });
  const [dirtyHighImpact, setDirtyHighImpact] = useState(false);
  const [savingHighImpact, setSavingHighImpact] = useState(false);
  const [unsavedConfirmOpen, setUnsavedConfirmOpen] = useState(false);

  // Debounced auto-save timer
  const autoSaveTimerRef = useRef<number | null>(null);

  // Advanced accordions per tab (controlled `string[]` for Base UI Accordion)
  const [advancedOpen, setAdvancedOpen] = useState<Record<string, string[]>>({});

  // Tab-specific live state
  const [personas, setPersonas] = useState<PersonaItem[]>([]);
  const [editingPersona, setEditingPersona] = useState<PersonaItem | null>(null);
  const [newPersonaName, setNewPersonaName] = useState('');
  const [newPersonaPrompt, setNewPersonaPrompt] = useState('');
  const [newPersonaDesc, setNewPersonaDesc] = useState('');
  const [creatingPersona, setCreatingPersona] = useState(false);

  const [localProbes, setLocalProbes] = useState<HostProbesResponse | null>(null);
  const [rescanningLocal, setRescanningLocal] = useState(false);
  const [savingProviderKey, setSavingProviderKey] = useState<Record<string, boolean>>({});
  const [providerKeyFeedback, setProviderKeyFeedback] = useState<
    Record<string, { ok: boolean; message: string } | null>
  >({});

  const [packs, setPacks] = useState<PackItem[]>([]);
  const [diskStatus, setDiskStatus] = useState<PackDiskStatus | null>(null);
  const [licenseDialogPack, setLicenseDialogPack] = useState<PackItem | null>(null);
  const [bulkImportOpen, setBulkImportOpen] = useState(false);
  const [bulkImportText, setBulkImportText] = useState('');
  const [bulkPreview, setBulkPreview] = useState<ImportKeysResponse | null>(null);
  const [bulkPreviewLoading, setBulkPreviewLoading] = useState(false);
  const [bulkImporting, setBulkImporting] = useState(false);
  const [bulkImportError, setBulkImportError] = useState<string | null>(null);
  const [recoveringBaseUrl, setRecoveringBaseUrl] = useState(false);
  const [reapprovingServerId, setReapprovingServerId] = useState<string | null>(null);
  const [voicePreviewBusy, setVoicePreviewBusy] = useState<'en' | 'fa' | null>(null);
  const [voicePreviewResult, setVoicePreviewResult] = useState<{
    ok: boolean;
    engine?: string;
    voice?: string;
    message: string;
  } | null>(null);
  const bulkFileInputRef = useRef<HTMLInputElement | null>(null);

  const [testingSearch, setTestingSearch] = useState(false);
  const [searchTestResult, setSearchTestResult] = useState<TestSearchResponse | null>(null);

  // Phone Remote Access & Tailscale discovery state
  const [remoteInfo, setRemoteInfo] = useState<RemoteAccessNetworkInfo | null>(null);
  const [loadingRemoteInfo, setLoadingRemoteInfo] = useState(false);
  const [savingPassphrase, setSavingPassphrase] = useState(false);
  const [passphraseFeedback, setPassphraseFeedback] = useState<{ ok: boolean; message: string } | null>(null);
  const [remoteTogglePrompt, setRemoteTogglePrompt] = useState<string | null>(null);
  const [enablingTailscaleServe, setEnablingTailscaleServe] = useState(false);
  const [tailscaleServeFeedback, setTailscaleServeFeedback] = useState<{ ok: boolean; message: string; guidance?: string | null } | null>(null);
  const [phoneUrlTab, setPhoneUrlTab] = useState<'tailscale' | 'wifi'>('tailscale');
  const [copiedPhoneUrl, setCopiedPhoneUrl] = useState(false);

  const [confirmClearMemory, setConfirmClearMemory] = useState(false);
  const [clearingMemory, setClearingMemory] = useState(false);
  const [vaultStatus, setVaultStatus] = useState<VaultStatusResponse | null>(null);
  const [restoreConfirmFile, setRestoreConfirmFile] = useState<File | null>(null);
  const [restoringBackup, setRestoringBackup] = useState(false);
  const restoreInputRef = useRef<HTMLInputElement | null>(null);

  const [aboutInfo, setAboutInfo] = useState<AboutInfoResponse | null>(null);
  const [aboutFilter, setAboutFilter] = useState('');
  const [ossLicenses, setOssLicenses] = useState<
    Array<{ name: string; version: string; license: string; ecosystem: string; url: string }>
  >([]);
  const [ossLicensesLoading, setOssLicensesLoading] = useState(false);
  const [ossEcosystemFilter, setOssEcosystemFilter] = useState<'all' | 'runtime' | 'python' | 'node' | 'rust'>('all');
  const [showAllOssLicenses, setShowAllOssLicenses] = useState(false);

  // Auto-probe local Ollama / LM Studio status when Tab 2 (AI Models) opens
  useEffect(() => {
    if (!isOpen || activeTab !== 'models' || localProbes !== null) return;
    let cancelled = false;
    void getOnboardingProbes()
      .then((res) => {
        if (!cancelled) setLocalProbes(res);
      })
      .catch(() => {
        // Non-fatal: user can click Rescan manually
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, activeTab, localProbes]);

  // Lazy-load generated open-source licenses.json only when Tab 8 is opened
  useEffect(() => {
    if (!isOpen || activeTab !== 'about' || ossLicenses.length > 0) return;
    let cancelled = false;
    setOssLicensesLoading(true);
    import('../generated/licenses.json')
      .then((mod) => {
        if (cancelled) return;
        const data = Array.isArray(mod.default) ? mod.default : [];
        setOssLicenses(
          data as Array<{ name: string; version: string; license: string; ecosystem: string; url: string }>
        );
      })
      .catch(() => {
        if (!cancelled) setOssLicenses([]);
      })
      .finally(() => {
        if (!cancelled) setOssLicensesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [isOpen, activeTab, ossLicenses.length]);

  // Sync initialTab when opened
  useEffect(() => {
    if (isOpen) {
      setActiveTab(initialTab);
    }
  }, [isOpen, initialTab]);

  // Global Ctrl+F inside Settings focuses Settings Search
  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'f') {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen]);

  const syncDraftFromSettings = useCallback((s: SettingsPayload) => {
    setHighImpactDraft({
      workspace_dir: s.general?.workspace_dir || '',
      custom_base_url: s.models?.custom_base_url || '',
      opensolen_host: s.privacy?.opensolen_host || '127.0.0.1',
      opensolen_port: String(s.privacy?.opensolen_port ?? 8000),
      opensolen_tailscale_hostname: s.privacy?.opensolen_tailscale_hostname || '',
      searxng_url: s.connectors?.searxng_url || '',
      groq_api_key: '',
      google_api_key: '',
      openrouter_api_key: '',
      nvidia_api_key: '',
      openai_api_key: '',
      anthropic_api_key: '',
      deepseek_api_key: '',
      custom_api_key: '',
      you_api_key: '',
      tavily_api_key: '',
      brave_api_key: '',
      remote_passphrase: '',
    });
    setUserDisplayNameDraft(String(s.general?.user_display_name ?? s.user_display_name ?? ''));
    setDirtyHighImpact(false);
  }, []);

  // Load settings, packs, personas, vault, and about when opened
  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    setLoading(true);
    Promise.allSettled([
      getSettings(),
      listPacks(),
      listPersonas(),
      getVaultStatus(),
      getAboutInfo(),
    ])
      .then(([sRes, pRes, perRes, vRes, aRes]) => {
        if (cancelled) return;
        if (sRes.status === 'fulfilled') {
          setSettingsData(sRes.value);
          syncDraftFromSettings(sRes.value);
        }
        if (pRes.status === 'fulfilled') {
          setPacks(pRes.value.packs || []);
          setDiskStatus(pRes.value.disk || null);
        }
        if (perRes.status === 'fulfilled') {
          setPersonas(perRes.value);
        }
        if (vRes.status === 'fulfilled') {
          setVaultStatus(vRes.value);
        }
        if (aRes.status === 'fulfilled') {
          setAboutInfo(aRes.value);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [isOpen, syncDraftFromSettings]);

  // Search filtering & Advanced accordion auto-expansion
  const normalizedQuery = searchQuery.trim().toLowerCase();

  const tabMatchCounts = useMemo(() => {
    const map: Record<SettingsTabId, { total: number; advanced: number }> = {
      general: { total: 0, advanced: 0 },
      models: { total: 0, advanced: 0 },
      voice: { total: 0, advanced: 0 },
      packs: { total: 0, advanced: 0 },
      connectors: { total: 0, advanced: 0 },
      privacy: { total: 0, advanced: 0 },
      data: { total: 0, advanced: 0 },
      about: { total: 0, advanced: 0 },
    };
    if (!normalizedQuery) return map;
    for (const tab of SETTINGS_TABS) {
      const stdMatches = tab.standardKeywords.filter((k) => k.includes(normalizedQuery)).length;
      const advMatches = tab.advancedKeywords.filter((k) => k.includes(normalizedQuery)).length;
      map[tab.id] = { total: stdMatches + advMatches, advanced: advMatches };
    }
    return map;
  }, [normalizedQuery]);

  // Auto-expand Advanced accordions and jump to best-matching tab when searching
  useEffect(() => {
    if (!normalizedQuery) return;
    setAdvancedOpen((prev) => {
      const next = { ...prev };
      let bestTab: SettingsTabId | null = null;
      let bestScore = 0;
      for (const tab of SETTINGS_TABS) {
        const info = tabMatchCounts[tab.id];
        if (info.total > bestScore) {
          bestScore = info.total;
          bestTab = tab.id;
        }
        if (info.advanced > 0) {
          next[tab.id] = ['advanced'];
        }
      }
      if (bestTab && tabMatchCounts[activeTab].total === 0) {
        setActiveTab(bestTab);
      }
      return next;
    });
  }, [normalizedQuery, tabMatchCounts, activeTab]);

  // Low-risk 300ms debounced auto-save
  const scheduleAutoSave = useCallback(
    (patch: Record<string, unknown>) => {
      if (autoSaveTimerRef.current !== null) {
        window.clearTimeout(autoSaveTimerRef.current);
      }
      autoSaveTimerRef.current = window.setTimeout(() => {
        patchSettings(patch)
          .then((res) => {
            setSettingsData(res.settings);
            if (res.restart_required && res.restart_reasons.length > 0) {
              setRestartReasons((prev) =>
                Array.from(new Set([...prev, ...res.restart_reasons]))
              );
            }
          })
          .catch((err) => {
            onToast?.(err instanceof Error ? err.message : 'Auto-save failed');
          });
      }, 300);
    },
    [onToast]
  );

  const getCustomBaseUrlError = (rawVal: string): string | null => {
    const trimmed = rawVal.trim();
    if (!trimmed) return null;
    if (
      trimmed.startsWith('nvapi-') ||
      trimmed.startsWith('AIza') ||
      trimmed.startsWith('gsk_') ||
      trimmed.startsWith('sk-')
    ) {
      return 'That looks like an API key — paste it into the matching provider key field above (or the Custom API Key field) instead.';
    }
    try {
      const parsed = new URL(trimmed);
      if ((parsed.protocol !== 'http:' && parsed.protocol !== 'https:') || !parsed.hostname) {
        return 'Custom OpenAI-Compatible Base URL must be empty or a valid http:// or https:// URL.';
      }
    } catch {
      return 'Custom OpenAI-Compatible Base URL must be empty or a valid http:// or https:// URL.';
    }
    return null;
  };

  const customBaseUrlError = getCustomBaseUrlError(highImpactDraft.custom_base_url);

  // Explicit Save for high-impact fields
  const handleSaveHighImpact = async () => {
    if (customBaseUrlError) {
      onToast?.(customBaseUrlError);
      return;
    }
    setSavingHighImpact(true);
    try {
      const secrets: Record<string, string> = {};
      const secretKeys = [
        'groq_api_key',
        'google_api_key',
        'openrouter_api_key',
        'nvidia_api_key',
        'openai_api_key',
        'anthropic_api_key',
        'deepseek_api_key',
        'custom_api_key',
        'you_api_key',
        'tavily_api_key',
        'brave_api_key',
        'remote_passphrase',
      ] as const;
      for (const sk of secretKeys) {
        if (highImpactDraft[sk].trim()) {
          secrets[sk] = highImpactDraft[sk].trim();
        }
      }

      const patch: Record<string, unknown> = {
        general: {
          workspace_dir: highImpactDraft.workspace_dir.trim() || undefined,
        },
        models: {
          custom_base_url: highImpactDraft.custom_base_url.trim(),
        },
        connectors: {
          searxng_url: highImpactDraft.searxng_url.trim(),
        },
        privacy: {
          opensolen_host: highImpactDraft.opensolen_host.trim() || '127.0.0.1',
          opensolen_port: Number(highImpactDraft.opensolen_port) || 8000,
          opensolen_tailscale_hostname: highImpactDraft.opensolen_tailscale_hostname.trim(),
        },
      };
      if (Object.keys(secrets).length > 0) {
        patch.secrets = secrets;
      }

      const res = await patchSettings(patch);
      setSettingsData(res.settings);
      syncDraftFromSettings(res.settings);
      if (res.restart_required && res.restart_reasons.length > 0) {
        setRestartReasons((prev) =>
          Array.from(new Set([...prev, ...res.restart_reasons]))
        );
      }
      if (Object.keys(secrets).length > 0 || patch.models) {
        await onModelsRefresh?.();
      }
      onToast?.('Settings saved cleanly.');
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Failed to save settings.');
    } finally {
      setSavingHighImpact(false);
    }
  };

  const [savingWorkspaceDir, setSavingWorkspaceDir] = useState(false);
  const handleSaveWorkspaceDir = async () => {
    const nextPath = highImpactDraft.workspace_dir.trim();
    if (!nextPath) {
      onToast?.('Workspace folder path cannot be empty.');
      return;
    }
    setSavingWorkspaceDir(true);
    try {
      const res = await patchSettings({
        general: { workspace_dir: nextPath },
      });
      setSettingsData(res.settings);
      syncDraftFromSettings(res.settings);
      onWorkspaceDirChanged?.(
        res.settings?.general?.workspace_dir || nextPath,
        res.settings?.general?.recent_workspace_folders
      );
      onToast?.('Workspace folder updated and reconnected.');
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Failed to update workspace folder.');
    } finally {
      setSavingWorkspaceDir(false);
    }
  };

  const handleCancelHighImpact = () => {
    if (settingsData) {
      syncDraftFromSettings(settingsData);
    } else {
      setDirtyHighImpact(false);
    }
  };

  const handleRequestClose = () => {
    if (dirtyHighImpact) {
      setUnsavedConfirmOpen(true);
      return;
    }
    onClose();
  };

  const handleSaveAndVerifyProviderKey = async (
    field: 'groq_api_key' | 'google_api_key' | 'openrouter_api_key' | 'nvidia_api_key',
    provider: 'groq' | 'google' | 'openrouter' | 'nvidia',
    label: string
  ) => {
    const rawKey = (highImpactDraft[field] || '').trim();
    if (!rawKey) return;
    setSavingProviderKey((prev) => ({ ...prev, [field]: true }));
    setProviderKeyFeedback((prev) => ({ ...prev, [field]: null }));
    try {
      const validation = await validateProviderKey({ api_key: rawKey, provider });
      if (!validation.valid) {
        const errMsg = validation.message || `${label} key verification failed.`;
        setProviderKeyFeedback((prev) => ({ ...prev, [field]: { ok: false, message: errMsg } }));
        onToast?.(errMsg);
        return;
      }

      const res = await patchSettings({ secrets: { [field]: rawKey } });
      setSettingsData(res.settings);
      setHighImpactDraft((prev) => ({ ...prev, [field]: '' }));
      setDirtyHighImpact(false);
      if (res.restart_required && res.restart_reasons.length > 0) {
        setRestartReasons((prev) =>
          Array.from(new Set([...prev, ...res.restart_reasons]))
        );
      }
      const syncedToRouter =
        Boolean(res.router_sync?.synced) ||
        Boolean(res.settings?.router_sync?.platforms?.includes(provider));
      const statusMsg = validation.policy_blocked
        ? validation.message
        : syncedToRouter
        ? 'Connected to Model Router'
        : 'Saved to DPAPI Vault · Ready';
      setProviderKeyFeedback((prev) => ({
        ...prev,
        [field]: { ok: !validation.policy_blocked, message: statusMsg },
      }));
      await onModelsRefresh?.();
      onToast?.(`${label}: ${statusMsg}`);
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : `Failed to save ${label} key.`;
      setProviderKeyFeedback((prev) => ({ ...prev, [field]: { ok: false, message: errMsg } }));
      onToast?.(errMsg);
    } finally {
      setSavingProviderKey((prev) => ({ ...prev, [field]: false }));
    }
  };

  const handleRemoveProviderKey = async (
    field: 'groq_api_key' | 'google_api_key' | 'openrouter_api_key' | 'nvidia_api_key',
    label: string
  ) => {
    setSavingProviderKey((prev) => ({ ...prev, [field]: true }));
    try {
      const res = await patchSettings({ secrets: { [field]: '' } });
      setSettingsData(res.settings);
      setHighImpactDraft((prev) => ({ ...prev, [field]: '' }));
      setProviderKeyFeedback((prev) => ({ ...prev, [field]: null }));
      await onModelsRefresh?.();
      onToast?.(`${label} key removed from vault and Model Router.`);
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : `Failed to remove ${label} key.`);
    } finally {
      setSavingProviderKey((prev) => ({ ...prev, [field]: false }));
    }
  };

  const refreshRemoteInfo = useCallback(async () => {
    setLoadingRemoteInfo(true);
    try {
      const info = await fetchRemoteAccessInfo();
      setRemoteInfo(info);
      if (!info.tailscale.https_url && !info.tailscale.ip_url && info.lan.url) {
        setPhoneUrlTab('wifi');
      }
    } catch {
      // Non-fatal
    } finally {
      setLoadingRemoteInfo(false);
    }
  }, []);

  const onTerminalStatusChangeRef = useRef(onTerminalStatusChange);
  onTerminalStatusChangeRef.current = onTerminalStatusChange;

  useEffect(() => {
    if (!isOpen) return;
    if (activeTab === 'privacy') {
      void refreshRemoteInfo();
      return;
    }
    if (activeTab === 'connectors' && onTerminalStatusChangeRef.current) {
      let cancelled = false;
      fetchTerminalStatus(false)
        .then((st) => {
          if (!cancelled) onTerminalStatusChangeRef.current?.(st);
        })
        .catch(() => {});
      return () => {
        cancelled = true;
      };
    }
  }, [isOpen, activeTab, refreshRemoteInfo]);

  const handleTerminalIsolationChange = async (nextMode: string) => {
    setSettingsData((prev) =>
      prev
        ? { ...prev, connectors: { ...prev.connectors, terminal_isolation_mode: nextMode } }
        : prev
    );
    try {
      const res = await patchSettings({
        connectors: { terminal_isolation_mode: nextMode },
      });
      setSettingsData(res.settings);
      const st = await fetchTerminalStatus(true);
      onTerminalStatusChange?.(st);
      onToast?.(`Terminal isolation updated to ${nextMode}.`);
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Failed to update terminal isolation mode.');
    }
  };

  const handleSavePassphraseInline = async () => {
    const raw = (highImpactDraft.remote_passphrase || '').trim();
    if (raw.length < 8) {
      setPassphraseFeedback({
        ok: false,
        message: 'Passphrase or PIN should be at least 8 characters (12+ recommended).',
      });
      return;
    }
    setSavingPassphrase(true);
    setPassphraseFeedback(null);
    setRemoteTogglePrompt(null);
    try {
      const res = await patchSettings({ secrets: { remote_passphrase: raw } });
      setSettingsData(res.settings);
      setHighImpactDraft((prev) => ({ ...prev, remote_passphrase: '' }));
      setDirtyHighImpact(false);
      setPassphraseFeedback({ ok: true, message: 'Passphrase saved securely to Windows DPAPI vault.' });
      onToast?.('Remote access passphrase saved.');
      void refreshRemoteInfo();
    } catch (err) {
      setPassphraseFeedback({
        ok: false,
        message: err instanceof Error ? err.message : 'Failed to save passphrase.',
      });
    } finally {
      setSavingPassphrase(false);
    }
  };

  const handleToggleRemoteAccess = async (checked: boolean) => {
    const hasPassphrase = Boolean(
      settingsData?.secrets?.remote_passphrase?.configured || remoteInfo?.passphrase_configured
    );
    if (checked && !hasPassphrase) {
      setRemoteTogglePrompt('Save an Access Passphrase in Step 1 first so your phone login is protected.');
      return;
    }
    setRemoteTogglePrompt(null);
    const targetHost = checked ? '0.0.0.0' : '127.0.0.1';
    try {
      const res = await patchSettings({
        privacy: {
          remote_access_enabled: checked,
          opensolen_host: targetHost,
        },
      });
      setSettingsData(res.settings);
      setHighImpactDraft((prev) => ({ ...prev, opensolen_host: targetHost }));
      setDirtyHighImpact(false);
      if (res.restart_required && res.restart_reasons.length > 0) {
        setRestartReasons(res.restart_reasons);
      }
      onToast?.(checked ? 'Remote phone access enabled.' : 'Remote phone access disabled (loopback-only).');
      void refreshRemoteInfo();
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Failed to update remote access.');
    }
  };

  const handleTestVoicePreview = async (lang: 'en' | 'fa') => {
    const voice = lang === 'fa' ? 'fa_IR-amir-medium' : 'af_heart';
    const text =
      lang === 'fa'
        ? 'سلام، این یک تست صدای فارسی با پایپر است.'
        : 'Hello, this is a Kokoro neural voice preview.';
    setVoicePreviewBusy(lang);
    setVoicePreviewResult(null);
    try {
      const res = await synthesizeSpeech({ text, voice, rate: ttsRate });
      const engineLabel = res.engine === 'piper' ? 'Piper neural' : 'Kokoro neural';
      setVoicePreviewResult({
        ok: true,
        engine: engineLabel,
        voice: res.voice || voice,
        message: `${engineLabel} ready (${res.voice || voice}, ${res.blob.size.toLocaleString()} bytes WAV)`,
      });
      try {
        const url = URL.createObjectURL(res.blob);
        const audio = new Audio(url);
        audio.onended = () => URL.revokeObjectURL(url);
        audio.onerror = () => URL.revokeObjectURL(url);
        void audio.play().catch(() => {});
      } catch {
        // Ignore audio playback errors in headless test environments
      }
    } catch (err) {
      setVoicePreviewResult({
        ok: false,
        message: err instanceof Error ? err.message : 'Voice preview synthesis failed.',
      });
    } finally {
      setVoicePreviewBusy(null);
    }
  };

  const handleEnableTailscaleHttps = async () => {
    setEnablingTailscaleServe(true);
    setTailscaleServeFeedback(null);
    try {
      const res = await enableTailscaleServe();
      setTailscaleServeFeedback({
        ok: res.ok,
        message: res.message,
        guidance: res.guidance,
      });
      if (res.ok) {
        onToast?.(res.message);
      }
      void refreshRemoteInfo();
    } catch (err) {
      setTailscaleServeFeedback({
        ok: false,
        message: err instanceof Error ? err.message : 'Failed to enable Tailscale HTTPS.',
      });
    } finally {
      setEnablingTailscaleServe(false);
    }
  };

  const handleRestartServices = async () => {
    setRestarting(true);
    try {
      const res = await restartDesktopServices();
      if (res.restarted && isTauriDesktopRuntime()) {
        await initDesktopBootstrap();
      }
      onToast?.(res.message);
      if (res.restarted) {
        setRestartReasons([]);
        void refreshRemoteInfo();
      }
    } finally {
      setRestarting(false);
    }
  };

  const refreshPacksState = useCallback(async () => {
    try {
      const res = await listPacks();
      setPacks(res.packs || []);
      setDiskStatus(res.disk || null);
      onPacksChanged?.(res.packs || []);
    } catch {
      // Non-fatal
    }
  }, [onPacksChanged]);

  const hasInFlightPacks = useMemo(
    () => packs.some((p) => ['queued', 'downloading', 'verifying', 'extracting'].includes(p.status)),
    [packs]
  );

  useEffect(() => {
    if (!isOpen || !hasInFlightPacks) return;
    const timer = window.setInterval(() => {
      void refreshPacksState();
    }, 1000);
    return () => window.clearInterval(timer);
  }, [isOpen, hasInFlightPacks, refreshPacksState]);

  const handlePreviewBulkKeys = async (textOverride?: string) => {
    const raw = (textOverride ?? bulkImportText).trim();
    if (!raw) {
      setBulkPreview(null);
      setBulkImportError(null);
      return;
    }
    setBulkPreviewLoading(true);
    setBulkImportError(null);
    try {
      const res = await importKeys(raw, true);
      setBulkPreview(res);
    } catch (err) {
      setBulkPreview(null);
      setBulkImportError(err instanceof Error ? err.message : 'Failed to parse keys.');
    } finally {
      setBulkPreviewLoading(false);
    }
  };

  const handleCommitBulkKeys = async () => {
    const raw = bulkImportText.trim();
    if (!raw) return;
    setBulkImporting(true);
    setBulkImportError(null);
    try {
      const res = await importKeys(raw, false);
      if (res.settings) {
        setSettingsData(res.settings);
      }
      const labels = Array.from(
        new Set((res.items || []).map((it) => it.provider_label || it.provider))
      );
      onToast?.(
        res.imported_count > 0
          ? `Imported ${res.imported_count} key${res.imported_count === 1 ? '' : 's'} across ${labels.join(', ')}`
          : 'No recognized API keys found to import.'
      );
      if (res.imported_count > 0) {
        setBulkImportText('');
        setBulkPreview(null);
        setBulkImportOpen(false);
        await onModelsRefresh?.();
      } else {
        setBulkPreview(res);
      }
    } catch (err) {
      setBulkImportError(err instanceof Error ? err.message : 'Bulk key import failed.');
    } finally {
      setBulkImporting(false);
    }
  };

  const detectMisplacedBaseUrlKey = (rawVal: string): { field: string; label: string } | null => {
    const trimmed = rawVal.trim();
    if (trimmed.startsWith('nvapi-')) return { field: 'nvidia_api_key', label: 'NVIDIA NIM' };
    if (trimmed.startsWith('gsk_')) return { field: 'groq_api_key', label: 'GroqCloud' };
    if (trimmed.startsWith('AIza')) return { field: 'google_api_key', label: 'Google AI Studio' };
    if (trimmed.startsWith('sk-or-')) return { field: 'openrouter_api_key', label: 'OpenRouter' };
    if (trimmed.startsWith('sk-')) return { field: 'openai_api_key', label: 'OpenAI' };
    return null;
  };

  const misplacedBaseUrlKey = detectMisplacedBaseUrlKey(highImpactDraft.custom_base_url);

  const handleRecoverMisplacedBaseUrl = async (moveToProvider: boolean) => {
    const rawKey = highImpactDraft.custom_base_url.trim();
    setRecoveringBaseUrl(true);
    try {
      const patch: Record<string, unknown> = { models: { custom_base_url: '' } };
      if (moveToProvider && misplacedBaseUrlKey && rawKey) {
        patch.secrets = { [misplacedBaseUrlKey.field]: rawKey };
      }
      const res = await patchSettings(patch);
      setSettingsData(res.settings);
      syncDraftFromSettings(res.settings);
      await onModelsRefresh?.();
      onToast?.(
        moveToProvider && misplacedBaseUrlKey
          ? `Moved key to ${misplacedBaseUrlKey.label} and cleared invalid Custom Base URL.`
          : 'Cleared invalid Custom OpenAI-Compatible Base URL.'
      );
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Failed to update Custom Base URL.');
    } finally {
      setRecoveringBaseUrl(false);
    }
  };

  const handleRescanLocal = async () => {
    setRescanningLocal(true);
    try {
      const res = await getOnboardingProbes();
      setLocalProbes(res);
      await onModelsRefresh?.();
      const count =
        (res.probes?.ollama?.models?.length || 0) +
        (res.probes?.lmstudio?.models?.length || 0);
      onToast?.(`Rescan complete: ${count} local model${count === 1 ? '' : 's'} detected.`);
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Rescan failed.');
    } finally {
      setRescanningLocal(false);
    }
  };

  const handleTestSearch = async () => {
    const provider = settingsData?.connectors?.search_provider || 'duckduckgo';
    setTestingSearch(true);
    setSearchTestResult(null);
    try {
      const res = await testSearchProvider({
        provider,
        searxng_url: highImpactDraft.searxng_url || settingsData?.connectors?.searxng_url,
      });
      setSearchTestResult(res);
    } catch (err) {
      setSearchTestResult({
        ok: false,
        provider,
        message: err instanceof Error ? err.message : 'Search probe failed.',
      });
    } finally {
      setTestingSearch(false);
    }
  };

  const handleExportBackup = async () => {
    try {
      const blob = await exportBackupZip();
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${BRAND.slug}-backup.zip`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      onToast?.('Secret-scrubbed backup exported.');
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Backup export failed.');
    }
  };

  const handleConfirmRestore = async () => {
    if (!restoreConfirmFile) return;
    setRestoringBackup(true);
    try {
      await restoreBackupZip(restoreConfirmFile);
      onToast?.('Backup restored cleanly.');
      setRestoreConfirmFile(null);
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Backup restore failed.');
    } finally {
      setRestoringBackup(false);
    }
  };

  const handleDownloadDiagnostics = async () => {
    try {
      const bundle = await getDiagnosticsBundle();
      const blob = new Blob([JSON.stringify(bundle, null, 2)], {
        type: 'application/json',
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${BRAND.slug}-diagnostics-redacted.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      onToast?.('Redacted diagnostic bundle downloaded.');
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Failed to build diagnostics.');
    }
  };

  const handleImportEnv = async () => {
    try {
      await importEnvToVault();
      const status = await getVaultStatus();
      setVaultStatus(status);
      onToast?.('Legacy .env secrets imported to DPAPI vault.');
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Import failed.');
    }
  };

  const handleCreatePersona = async () => {
    if (!newPersonaName.trim() || !newPersonaPrompt.trim()) return;
    setCreatingPersona(true);
    try {
      const created = await createPersona({
        name: newPersonaName.trim(),
        description: newPersonaDesc.trim(),
        system_prompt: newPersonaPrompt.trim(),
      });
      const updated = [...personas, created];
      setPersonas(updated);
      onPersonasChanged?.(updated);
      setNewPersonaName('');
      setNewPersonaDesc('');
      setNewPersonaPrompt('');
      onToast?.(`Created persona: ${created.name}`);
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Could not create persona.');
    } finally {
      setCreatingPersona(false);
    }
  };

  const handleSaveEditedPersona = async () => {
    if (!editingPersona) return;
    try {
      const saved = await updatePersona(editingPersona.id, {
        name: editingPersona.name,
        description: editingPersona.description,
        system_prompt: editingPersona.system_prompt,
      });
      const updated = personas.map((p) => (p.id === saved.id ? saved : p));
      setPersonas(updated);
      onPersonasChanged?.(updated);
      setEditingPersona(null);
      onToast?.(`Saved persona: ${saved.name}`);
    } catch (err) {
      onToast?.(err instanceof Error ? err.message : 'Could not update persona.');
    }
  };

  const updateHighImpactField = (
    key: keyof typeof highImpactDraft,
    value: string
  ) => {
    setHighImpactDraft((prev) => ({ ...prev, [key]: value }));
    setDirtyHighImpact(true);
  };

  const renderAdvancedAccordion = (
    tabId: SettingsTabId,
    title: string,
    children: React.ReactNode
  ) => {
    const advMatches = tabMatchCounts[tabId]?.advanced || 0;
    const openValues = advancedOpen[tabId] || [];
    return (
      <AccordionRoot
        multiple={false}
        value={openValues}
        onValueChange={(next) =>
          setAdvancedOpen((prev) => ({ ...prev, [tabId]: next as string[] }))
        }
      >
        <AccordionItem value="advanced">
          <AccordionHeader>
            <AccordionTrigger data-testid={`advanced-trigger-${tabId}`}>
              <span className="flex items-center gap-2">
                <span>{title}</span>
                {advMatches > 0 && (
                  <span
                    data-testid={`advanced-match-badge-${tabId}`}
                    className="px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-[var(--accent-tint)] text-[var(--accent-text)]"
                  >
                    {advMatches} match{advMatches === 1 ? '' : 'es'}
                  </span>
                )}
              </span>
              <ChevronDown className="w-3.5 h-3.5 text-[var(--text-muted)] transition-transform group-data-[panel-open]:rotate-180" />
            </AccordionTrigger>
          </AccordionHeader>
          <AccordionPanel data-testid={`advanced-panel-${tabId}`}>
            {children}
          </AccordionPanel>
        </AccordionItem>
      </AccordionRoot>
    );
  };

  const filteredLicenses = useMemo(() => {
    const list = aboutInfo?.licenses_summary?.optional_packs || [];
    const q = aboutFilter.trim().toLowerCase();
    if (!q) return list;
    return list.filter(
      (item) =>
        item.name.toLowerCase().includes(q) ||
        item.license.toLowerCase().includes(q) ||
        (item.license_notice || '').toLowerCase().includes(q)
    );
  }, [aboutInfo, aboutFilter]);

  const filteredOssLicenses = useMemo(() => {
    const q = aboutFilter.trim().toLowerCase();
    return ossLicenses.filter((item) => {
      if (ossEcosystemFilter !== 'all' && item.ecosystem !== ossEcosystemFilter) {
        return false;
      }
      if (!q) return true;
      return (
        item.name.toLowerCase().includes(q) ||
        item.license.toLowerCase().includes(q) ||
        item.ecosystem.toLowerCase().includes(q) ||
        item.version.toLowerCase().includes(q)
      );
    });
  }, [ossLicenses, ossEcosystemFilter, aboutFilter]);

  return (
    <>
      <DialogRoot
        open={isOpen}
        onOpenChange={(open) => {
          if (!open) handleRequestClose();
        }}
      >
        <DialogPortal>
          <DialogBackdrop />
          <DialogPopup
            data-testid="settings-view-dialog"
            className="max-w-4xl h-[86dvh] flex flex-col overflow-hidden"
          >
            {/* Top Bar */}
            <div className="px-5 py-3.5 border-b border-[var(--border-subtle)] bg-[var(--bg-l1)] flex items-center justify-between gap-3 flex-wrap shrink-0">
              <div className="flex items-center gap-2.5">
                <div className="w-7 h-7 rounded-lg bg-[var(--accent-tint)] border border-[var(--border-subtle)] flex items-center justify-center">
                  <Settings className="w-4 h-4 text-[var(--accent-text)]" />
                </div>
                <div>
                  <DialogTitle className="text-[15px] font-semibold leading-tight">Settings</DialogTitle>
                  <DialogDescription className="text-[11px] text-[var(--text-muted)]">
                    Manage appearance, models, optional packs, connectors, privacy, and backups.
                  </DialogDescription>
                </div>
              </div>

              <div className="flex items-center gap-2">
                <div className="relative flex items-center">
                  <Search className="w-3.5 h-3.5 text-[var(--text-muted)] absolute start-2.5 pointer-events-none" />
                  <input
                    ref={searchInputRef}
                    type="search"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="Search settings (Ctrl+F)…"
                    aria-label="Search settings"
                    className="w-52 sm:w-64 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] ps-8 pe-3 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)]"
                  />
                </div>
                <DialogClose
                  aria-label="Close settings"
                  className="p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                >
                  <X className="w-4 h-4" />
                </DialogClose>
              </div>
            </div>

            {/* Sticky Restart-Required Amber Banner */}
            {restartReasons.length > 0 && (
              <div
                role="alert"
                data-testid="restart-required-banner"
                className="px-5 py-2.5 border-b border-[var(--warning)] bg-[var(--bg-l1)] flex items-center justify-between gap-3 flex-wrap shrink-0"
              >
                <div className="flex items-start gap-2 min-w-0">
                  <AlertTriangle className="w-4 h-4 text-[var(--warning)] shrink-0 mt-0.5" />
                  <div className="text-xs text-[var(--text-primary)]">
                    <span className="font-semibold text-[var(--warning)]">
                      Restart required:{' '}
                    </span>
                    <span>{restartReasons.join(' ')}</span>
                  </div>
                </div>
                <button
                  type="button"
                  disabled={restarting}
                  onClick={() => void handleRestartServices()}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50 shrink-0"
                >
                  {restarting ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="w-3.5 h-3.5" />
                  )}
                  <span>{restarting ? 'Restarting services…' : 'Restart Services'}</span>
                </button>
              </div>
            )}

            {/* Main 8-Tab Body */}
            <TabsRoot
              value={activeTab}
              onValueChange={(val) => setActiveTab(val as SettingsTabId)}
              orientation="vertical"
              className="flex-1 flex flex-col md:flex-row min-h-0 overflow-hidden bg-[var(--bg-l0)]"
            >
              <TabsList
                aria-label="Settings sections"
                className="flex md:flex-col items-stretch gap-1 overflow-x-auto md:overflow-y-auto md:w-[244px] shrink-0 rounded-none border-0 border-b md:border-b-0 md:border-e border-[var(--border-subtle)] bg-[var(--bg-l1)] p-2.5"
              >
                {SETTINGS_TABS.map((tab) => {
                  const Icon = tab.icon;
                  const isActive = activeTab === tab.id;
                  const matchCount = tabMatchCounts[tab.id]?.total || 0;
                  const dimmed = Boolean(normalizedQuery) && matchCount === 0;
                  return (
                    <TabsTab
                      key={tab.id}
                      value={tab.id}
                      data-testid={`settings-tab-${tab.id}`}
                      aria-selected={isActive}
                      className={`group relative justify-between ps-3 pe-2.5 py-2 rounded-lg text-start whitespace-nowrap border transition-all ${
                        isActive
                          ? 'bg-[var(--accent-tint)] border-[var(--border-subtle)] text-[var(--text-primary)] font-semibold shadow-[inset_0_1px_0_rgba(255,255,255,0.04)]'
                          : dimmed
                          ? 'border-transparent text-[var(--text-muted)] hover:bg-[var(--bg-l2)] hover:text-[var(--text-primary)]'
                          : 'border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-l2)] hover:text-[var(--text-primary)]'
                      }`}
                    >
                      {isActive && (
                        <span
                          aria-hidden="true"
                          data-testid={`settings-tab-indicator-${tab.id}`}
                          className="absolute start-0 top-1.5 bottom-1.5 w-[3px] rounded-full bg-[var(--accent-fill)]"
                        />
                      )}
                      <span className="inline-flex items-center gap-2.5 min-w-0">
                        <Icon
                          className={`w-4 h-4 shrink-0 transition-colors ${
                            isActive
                              ? 'text-[var(--accent-text)]'
                              : 'text-[var(--text-muted)] group-hover:text-[var(--text-primary)]'
                          }`}
                        />
                        <span className="truncate text-[13px]">{tab.label}</span>
                      </span>
                      {matchCount > 0 && (
                        <span className="px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-[var(--accent-tint)] text-[var(--accent-text)]">
                          {matchCount}
                        </span>
                      )}
                    </TabsTab>
                  );
                })}
              </TabsList>

              <div className="flex-1 overflow-y-auto opensolen-scrollbar flex flex-col min-w-0">
                {(() => {
                  const activeMeta = SETTINGS_TABS.find((t) => t.id === activeTab);
                  if (!activeMeta) return null;
                  return (
                    <div
                      data-testid="settings-section-header"
                      className="sticky top-0 z-20 px-6 py-3.5 border-b border-[var(--border-subtle)] bg-[var(--bg-l1)]"
                    >
                      <div className="text-[15px] font-semibold tracking-tight text-[var(--text-primary)]">
                        {activeMeta.label}
                      </div>
                      <p className="text-xs text-[var(--text-secondary)] mt-0.5">
                        {activeMeta.subtitle}
                      </p>
                    </div>
                  );
                })()}
                <div className="px-6 py-5 space-y-5 flex-1">
                {loading && !settingsData ? (
                  <div className="py-12 flex items-center justify-center gap-2 text-xs text-[var(--text-secondary)]">
                    <Loader2 className="w-4 h-4 animate-spin text-[var(--accent-text)]" />
                    <span>Loading settings…</span>
                  </div>
                ) : (
                  <>
                    {/* TAB 1: General & Appearance */}
                    <TabsPanel value="general" className="space-y-4">
                      <h2 className="sr-only">
                        General &amp; Appearance
                      </h2>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3 space-y-2">
                          <div className="text-xs font-medium text-[var(--text-primary)]">Theme</div>
                          <div className="flex gap-1.5">
                            {(['dark', 'light', 'system'] as ThemePreference[]).map((t) => (
                              <button
                                key={t}
                                type="button"
                                onClick={() => {
                                  onSetTheme(t);
                                  scheduleAutoSave({ general: { theme: t } });
                                }}
                                className={`flex-1 py-1.5 rounded-lg text-xs font-medium border capitalize ${
                                  theme === t
                                    ? 'bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)]'
                                    : 'bg-[var(--bg-l2)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
                                }`}
                              >
                                {t}
                              </button>
                            ))}
                          </div>
                        </div>

                        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3 space-y-2">
                          <div className="text-xs font-medium text-[var(--text-primary)]">Palette</div>
                          <div className="flex gap-1.5">
                            {(
                              [
                                ['atelier-clay', 'Atelier Clay', 'Warm matte charcoal with Solar Gold accents'],
                                ['doomsday-parchment', 'Emerald Pine', 'Deep obsidian pine with emerald accents'],
                              ] as Array<[PaletteName, string, string]>
                            ).map(([id, label, description]) => (
                              <button
                                key={id}
                                type="button"
                                title={description}
                                onClick={() => {
                                  onSetPalette(id);
                                  scheduleAutoSave({ general: { palette: id } });
                                }}
                                className={`flex-1 py-1.5 px-2 rounded-lg text-xs font-medium border ${
                                  palette === id
                                    ? 'bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)]'
                                    : 'bg-[var(--bg-l2)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
                                }`}
                              >
                                {label}
                              </button>
                            ))}
                          </div>
                        </div>

                        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3 space-y-2">
                          <div className="text-xs font-medium text-[var(--text-primary)]">Density</div>
                          <div className="flex gap-1.5">
                            {(['comfortable', 'compact'] as DensityMode[]).map((d) => (
                              <button
                                key={d}
                                type="button"
                                onClick={() => {
                                  onSetDensity(d);
                                  scheduleAutoSave({ general: { density: d } });
                                }}
                                className={`flex-1 py-1.5 rounded-lg text-xs font-medium border capitalize ${
                                  density === d
                                    ? 'bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)]'
                                    : 'bg-[var(--bg-l2)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
                                }`}
                              >
                                {d}
                              </button>
                            ))}
                          </div>
                        </div>

                        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3 space-y-2">
                          <div className="text-xs font-medium text-[var(--text-primary)]">
                            Text Direction (RTL / LTR)
                          </div>
                          <div className="flex gap-1.5">
                            {(['auto', 'ltr', 'rtl'] as const).map((dir) => (
                              <button
                                key={dir}
                                type="button"
                                onClick={() => {
                                  onSetRtlMode(dir);
                                  scheduleAutoSave({ general: { language: dir } });
                                }}
                                className={`flex-1 py-1.5 rounded-lg text-xs font-medium border uppercase ${
                                  rtlMode === dir
                                    ? 'bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)]'
                                    : 'bg-[var(--bg-l2)] border-[var(--border-subtle)] text-[var(--text-secondary)]'
                                }`}
                              >
                                {dir}
                              </button>
                            ))}
                          </div>
                        </div>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                        <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3 space-y-2">
                          <label
                            htmlFor="settings-user-display-name"
                            className="block text-xs font-medium text-[var(--text-primary)]"
                          >
                            Your Name (for personalized greetings)
                          </label>
                          <div className="flex items-center gap-1.5">
                            <input
                              id="settings-user-display-name"
                              data-testid="settings-user-display-name-input"
                              type="text"
                              maxLength={80}
                              value={userDisplayNameDraft}
                              placeholder="e.g. Mohammad"
                              onChange={(e) => {
                                const next = e.target.value;
                                setUserDisplayNameDraft(next);
                                onUserDisplayNameChanged?.(next);
                                scheduleAutoSave({ general: { user_display_name: next.trim() } });
                              }}
                              className="flex-1 min-w-0 px-2.5 py-1.5 rounded-lg text-xs bg-[var(--bg-l2)] border border-[var(--border-subtle)] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none focus:border-[var(--accent-fill)]"
                            />
                            {userDisplayNameDraft.trim() && (
                              <button
                                type="button"
                                aria-label="Clear display name"
                                onClick={() => {
                                  setUserDisplayNameDraft('');
                                  onUserDisplayNameChanged?.('');
                                  scheduleAutoSave({ general: { user_display_name: '' } });
                                }}
                                className="px-2 py-1.5 rounded-lg text-xs border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                              >
                                Clear
                              </button>
                            )}
                          </div>
                          <p className="text-[11px] text-[var(--text-muted)]">
                            Automatically synced if you share your name in chat; edit or clear anytime.
                          </p>
                        </div>

                        <div
                          data-testid="settings-general-memory-shortcut"
                          className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3 flex flex-col justify-between gap-2"
                        >
                          <div className="space-y-1">
                            <div className="text-xs font-medium text-[var(--text-primary)]">
                              Memory &amp; Personal Intelligence
                            </div>
                            <p className="text-[11px] text-[var(--text-muted)]">
                              Control Cross-Chat Memory capture, style suggestions, and workspace privacy.
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={() => setActiveTab('privacy')}
                            className="self-start px-2.5 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:border-[var(--accent-fill)] transition-colors"
                          >
                            Manage Memory Settings
                          </button>
                        </div>
                      </div>

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-3">
                        <div className="flex items-center justify-between gap-3">
                          <div>
                            <div className="text-xs font-medium text-[var(--text-primary)]">
                              Simplify Chat Controls
                            </div>
                            <div className="text-[11px] text-[var(--text-secondary)]">
                              Hide token/context footer metrics and compact composer badges for a calmer workspace.
                            </div>
                          </div>
                          <Switch
                            aria-label="Simplify Chat Controls"
                            checked={simplifyChatControls}
                            onCheckedChange={(checked) => {
                              onSetSimplifyChatControls(checked);
                              scheduleAutoSave({ general: { simplify_chat_controls: checked } });
                            }}
                          />
                        </div>

                        <div className="flex items-center justify-between gap-3 pt-2 border-t border-[var(--border-subtle)]">
                          <div>
                            <div className="text-xs font-medium text-[var(--text-primary)]">
                              Developer Mode
                            </div>
                            <div className="text-[11px] text-[var(--text-secondary)]">
                              Reveal power-user diagnostics, routing overrides, and raw inspector details.
                            </div>
                          </div>
                          <Switch
                            aria-label="Developer Mode"
                            checked={developerMode}
                            onCheckedChange={(checked) => {
                              onSetDeveloperMode(checked);
                              scheduleAutoSave({ general: { developer_mode: checked } });
                            }}
                          />
                        </div>
                      </div>

                      {/* Starter Personas Manager */}
                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-3">
                        <div className="flex items-center justify-between">
                          <div className="text-xs font-semibold text-[var(--text-primary)]">
                            Starter Personas ({personas.length})
                          </div>
                          <span className="text-[11px] text-[var(--text-secondary)]">
                            Quick-summon hotkey: Ctrl+Shift+O
                          </span>
                        </div>

                        <div className="space-y-2 max-h-48 overflow-y-auto opensolen-scrollbar">
                          {personas.map((p) => (
                            <div
                              key={p.id}
                              className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-2.5 flex items-start justify-between gap-2"
                            >
                              {editingPersona?.id === p.id ? (
                                <div className="flex-1 space-y-2">
                                  <input
                                    type="text"
                                    aria-label="Edit persona name"
                                    value={editingPersona.name}
                                    onChange={(e) =>
                                      setEditingPersona({ ...editingPersona, name: e.target.value })
                                    }
                                    className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-2.5 py-1 text-xs text-[var(--text-primary)]"
                                  />
                                  <textarea
                                    rows={2}
                                    aria-label="Edit persona prompt"
                                    value={editingPersona.system_prompt}
                                    onChange={(e) =>
                                      setEditingPersona({
                                        ...editingPersona,
                                        system_prompt: e.target.value,
                                      })
                                    }
                                    className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-2.5 py-1 text-xs text-[var(--text-primary)]"
                                  />
                                  <div className="flex gap-1.5">
                                    <button
                                      type="button"
                                      onClick={() => void handleSaveEditedPersona()}
                                      className="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)]"
                                    >
                                      Save
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => setEditingPersona(null)}
                                      className="px-2.5 py-1 rounded-lg text-[11px] border border-[var(--border-subtle)] text-[var(--text-secondary)]"
                                    >
                                      Cancel
                                    </button>
                                  </div>
                                </div>
                              ) : (
                                <>
                                  <div className="min-w-0 flex-1">
                                    <div className="flex items-center gap-1.5">
                                      <span className="text-xs font-medium text-[var(--text-primary)]">
                                        {p.name}
                                      </span>
                                      {p.builtin && (
                                        <span className="px-1.5 py-0.2 rounded text-[10px] bg-[var(--bg-l3)] text-[var(--text-secondary)]">
                                          Built-in
                                        </span>
                                      )}
                                    </div>
                                    <p className="text-[11px] text-[var(--text-secondary)] line-clamp-1">
                                      {p.description}
                                    </p>
                                  </div>
                                  <div className="flex items-center gap-1 shrink-0">
                                    <button
                                      type="button"
                                      onClick={() => setEditingPersona(p)}
                                      className="px-2 py-1 rounded-md text-[11px] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                                    >
                                      Edit
                                    </button>
                                    {p.builtin ? (
                                      <button
                                        type="button"
                                        onClick={() => {
                                          void resetPersona(p.id).then((restored) => {
                                            const next = personas.map((item) =>
                                              item.id === restored.id ? restored : item
                                            );
                                            setPersonas(next);
                                            onPersonasChanged?.(next);
                                            onToast?.(`Reset ${restored.name} to default.`);
                                          });
                                        }}
                                        aria-label={`Reset ${p.name}`}
                                        title="Reset to default"
                                        className="p-1 rounded-md text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                                      >
                                        <RotateCcw className="w-3.5 h-3.5" />
                                      </button>
                                    ) : (
                                      <button
                                        type="button"
                                        onClick={() => {
                                          void deletePersona(p.id).then(() => {
                                            const next = personas.filter((item) => item.id !== p.id);
                                            setPersonas(next);
                                            onPersonasChanged?.(next);
                                            onToast?.(`Deleted ${p.name}.`);
                                          });
                                        }}
                                        aria-label={`Delete ${p.name}`}
                                        title="Delete persona"
                                        className="p-1 rounded-md text-[var(--text-secondary)] hover:text-[var(--danger)]"
                                      >
                                        <Trash2 className="w-3.5 h-3.5" />
                                      </button>
                                    )}
                                  </div>
                                </>
                              )}
                            </div>
                          ))}
                        </div>

                        <div className="pt-2 border-t border-[var(--border-subtle)] grid grid-cols-1 sm:grid-cols-2 gap-2">
                          <input
                            type="text"
                            aria-label="New persona name"
                            value={newPersonaName}
                            onChange={(e) => setNewPersonaName(e.target.value)}
                            placeholder="New persona name…"
                            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                          />
                          <input
                            type="text"
                            aria-label="New persona description"
                            value={newPersonaDesc}
                            onChange={(e) => setNewPersonaDesc(e.target.value)}
                            placeholder="Short description…"
                            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                          />
                          <input
                            type="text"
                            aria-label="New persona system prompt"
                            value={newPersonaPrompt}
                            onChange={(e) => setNewPersonaPrompt(e.target.value)}
                            placeholder="System prompt instructions…"
                            className="sm:col-span-2 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-2.5 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                          />
                          <button
                            type="button"
                            disabled={creatingPersona || !newPersonaName.trim() || !newPersonaPrompt.trim()}
                            onClick={() => void handleCreatePersona()}
                            className="inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] disabled:opacity-50"
                          >
                            <Plus className="w-3.5 h-3.5" />
                            <span>Add Custom Persona</span>
                          </button>
                        </div>
                      </div>
                    </TabsPanel>

                    {/* TAB 2: AI Models & Providers */}
                    <TabsPanel value="models" className="space-y-4">
                      <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                        AI Models &amp; Providers
                      </h2>

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-3">
                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <div className="text-xs font-semibold text-[var(--text-primary)]">
                            Built-in Free Router Keys (DPAPI Encrypted Vault)
                          </div>
                          <button
                            type="button"
                            data-testid="open-bulk-key-import"
                            onClick={() => {
                              setBulkImportOpen((prev) => !prev);
                              setBulkImportError(null);
                            }}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-semibold border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                          >
                            <Upload className="w-3 h-3 text-[var(--accent-text)]" />
                            <span>Import Keys (.json / .env)</span>
                          </button>
                        </div>

                        {bulkImportOpen && (
                          <div
                            data-testid="bulk-key-import-panel"
                            className="rounded-xl border border-[var(--border-interactive)] bg-[var(--bg-l2)] p-3 space-y-2.5"
                          >
                            <div className="flex items-center justify-between gap-2 flex-wrap">
                              <div className="text-[11px] font-semibold text-[var(--text-primary)]">
                                Bulk Import Provider Keys (.json, .env, or one key per line)
                              </div>
                              <div className="flex items-center gap-1.5">
                                <input
                                  ref={bulkFileInputRef}
                                  type="file"
                                  accept=".json,.env,.txt"
                                  className="hidden"
                                  aria-label="Choose .json or .env key file"
                                  onChange={(e) => {
                                    const file = e.target.files?.[0];
                                    if (!file) return;
                                    const reader = new FileReader();
                                    reader.onload = () => {
                                      const text = typeof reader.result === 'string' ? reader.result : '';
                                      setBulkImportText(text);
                                      void handlePreviewBulkKeys(text);
                                    };
                                    reader.readAsText(file);
                                    e.target.value = '';
                                  }}
                                />
                                <button
                                  type="button"
                                  onClick={() => bulkFileInputRef.current?.click()}
                                  className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
                                >
                                  <Upload className="w-3 h-3" />
                                  <span>Choose .json / .env file</span>
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setBulkImportOpen(false)}
                                  aria-label="Close bulk key import"
                                  className="p-1 rounded-md text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                                >
                                  <X className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            </div>

                            <textarea
                              rows={4}
                              aria-label="Paste .json, .env, or one API key per line"
                              data-testid="bulk-key-import-textarea"
                              value={bulkImportText}
                              onChange={(e) => {
                                setBulkImportText(e.target.value);
                                setBulkImportError(null);
                              }}
                              placeholder={'GROQ_API_KEY=gsk_...\nNVIDIA_API_KEY=nvapi-...\n# or paste JSON {"groq": ["gsk_1...", "gsk_2..."]} or one key per line'}
                              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-3 py-2 text-[11px] font-mono text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                            />

                            {bulkImportError && (
                              <div role="alert" className="text-[11px] text-[var(--danger)]">
                                {bulkImportError}
                              </div>
                            )}

                            {bulkPreview && (
                              <div
                                data-testid="bulk-key-preview"
                                className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-2.5 space-y-1.5"
                              >
                                <div className="text-[11px] font-semibold text-[var(--text-primary)]">
                                  Detected {bulkPreview.detected_count} key{bulkPreview.detected_count === 1 ? '' : 's'}
                                  {bulkPreview.skipped.length > 0
                                    ? ` · ${bulkPreview.skipped.length} skipped`
                                    : ''}
                                </div>
                                {bulkPreview.items.length > 0 ? (
                                  <ul className="space-y-1 max-h-28 overflow-y-auto opensolen-scrollbar">
                                    {bulkPreview.items.map((item, idx) => (
                                      <li
                                        key={`${item.provider}-${item.masked_key}-${idx}`}
                                        className="flex items-center justify-between gap-2 text-[11px]"
                                      >
                                        <span className="font-medium text-[var(--text-primary)]">
                                          {item.provider_label || item.provider}
                                        </span>
                                        <span className="font-mono text-[10px] text-[var(--text-secondary)]">
                                          {item.masked_key}
                                        </span>
                                      </li>
                                    ))}
                                  </ul>
                                ) : (
                                  <p className="text-[11px] text-[var(--text-muted)]">
                                    No recognized keys detected yet.
                                  </p>
                                )}
                                {bulkPreview.skipped.length > 0 && (
                                  <div className="text-[10px] text-[var(--warning)]">
                                    Skipped: {bulkPreview.skipped.map((s) => `${s.source} (${s.reason})`).join(', ')}
                                  </div>
                                )}
                              </div>
                            )}

                            <div className="flex items-center justify-end gap-2 flex-wrap">
                              <button
                                type="button"
                                disabled={bulkPreviewLoading || !bulkImportText.trim()}
                                onClick={() => void handlePreviewBulkKeys()}
                                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50"
                              >
                                {bulkPreviewLoading && <Loader2 className="w-3 h-3 animate-spin" />}
                                <span>Preview</span>
                              </button>
                              <button
                                type="button"
                                data-testid="bulk-key-import-submit"
                                disabled={bulkImporting || !bulkImportText.trim()}
                                onClick={() => void handleCommitBulkKeys()}
                                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[11px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50"
                              >
                                {bulkImporting ? (
                                  <Loader2 className="w-3 h-3 animate-spin" />
                                ) : (
                                  <Check className="w-3 h-3" />
                                )}
                                <span>Import &amp; Sync to Model Router</span>
                              </button>
                            </div>
                          </div>
                        )}
                        {(
                          [
                            ['groq_api_key', 'groq', 'GroqCloud', 'gsk_...'],
                            ['nvidia_api_key', 'nvidia', 'NVIDIA NIM', 'nvapi-...'],
                            ['google_api_key', 'google', 'Google AI Studio', 'AIza...'],
                            ['openrouter_api_key', 'openrouter', 'OpenRouter', 'sk-or-...'],
                          ] as const
                        ).map(([field, providerSlug, label, ph]) => {
                          const masked = settingsData?.secrets?.[field];
                          const isSyncedToRouter = Boolean(
                            settingsData?.router_sync?.platforms?.includes(providerSlug)
                          );
                          const activeKeyCount = Math.max(
                            masked?.key_count || 0,
                            settingsData?.router_sync?.platform_counts?.[providerSlug] || 0
                          );
                          const countSuffix = activeKeyCount > 1 ? ` · ${activeKeyCount} keys` : '';
                          const isSavingKey = Boolean(savingProviderKey[field]);
                          const feedback = providerKeyFeedback[field];
                          const draftVal = highImpactDraft[field] || '';
                          return (
                            <div key={field} className="space-y-1.5">
                              <div className="flex items-center justify-between gap-2 text-[11px] flex-wrap">
                                <label htmlFor={`settings-${field}`} className="font-medium text-[var(--text-primary)]">
                                  {label}
                                </label>
                                <span
                                  data-testid={`provider-status-${providerSlug}`}
                                  className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                                    masked?.configured
                                      ? 'bg-[var(--accent-tint)] text-[var(--success)]'
                                      : 'bg-[var(--bg-l3)] text-[var(--text-secondary)]'
                                  }`}
                                >
                                  {masked?.configured
                                    ? isSyncedToRouter
                                      ? `Connected to Model Router${countSuffix}${masked.last4 ? ` (••••${masked.last4})` : ''}`
                                      : `Configured${countSuffix}${masked.last4 ? ` (••••${masked.last4})` : ''} · Ready`
                                    : 'Not configured'}
                                </span>
                              </div>
                              <div className="flex items-center gap-2">
                                <input
                                  id={`settings-${field}`}
                                  type="password"
                                  value={draftVal}
                                  onChange={(e) => updateHighImpactField(field, e.target.value)}
                                  placeholder={masked?.configured ? 'Enter new key to replace…' : ph}
                                  className="flex-1 min-w-0 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                                />
                                <button
                                  type="button"
                                  disabled={isSavingKey || !draftVal.trim()}
                                  onClick={() =>
                                    void handleSaveAndVerifyProviderKey(field, providerSlug, label)
                                  }
                                  className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50 shrink-0"
                                >
                                  {isSavingKey ? (
                                    <Loader2 className="w-3 h-3 animate-spin" />
                                  ) : (
                                    <Check className="w-3 h-3" />
                                  )}
                                  <span>Save &amp; Verify</span>
                                </button>
                                {masked?.configured && (
                                  <button
                                    type="button"
                                    disabled={isSavingKey}
                                    onClick={() => void handleRemoveProviderKey(field, label)}
                                    aria-label={`Remove ${label} key`}
                                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[11px] font-medium border border-[var(--danger)] text-[var(--danger)] hover:bg-[var(--bg-l3)] disabled:opacity-50 shrink-0"
                                  >
                                    <Trash2 className="w-3 h-3" />
                                    <span>Remove</span>
                                  </button>
                                )}
                              </div>
                              {feedback && (
                                <div
                                  role={feedback.ok ? 'status' : 'alert'}
                                  className={`text-[11px] ${
                                    feedback.ok ? 'text-[var(--success)]' : 'text-[var(--danger)]'
                                  }`}
                                >
                                  {feedback.message}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-2.5">
                        <div className="flex items-center justify-between gap-2">
                          <div>
                            <div className="text-xs font-semibold text-[var(--text-primary)]">
                              Local Offline Providers (Ollama / LM Studio)
                            </div>
                            <div className="text-[11px] text-[var(--text-secondary)]">
                              Probe localhost ports 11434 and 1234 for installed models.
                            </div>
                          </div>
                          <button
                            type="button"
                            disabled={rescanningLocal}
                            onClick={() => void handleRescanLocal()}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
                          >
                            {rescanningLocal ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <RefreshCw className="w-3.5 h-3.5" />
                            )}
                            <span>Rescan</span>
                          </button>
                        </div>
                        <div className="space-y-2 pt-1" data-testid="local-providers-status-rows">
                          {/* LM Studio (:1234) */}
                          <div
                            data-testid="local-provider-row-lmstudio"
                            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-2 space-y-1"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-xs font-medium text-[var(--text-primary)]">
                                LM Studio <span className="text-[var(--text-muted)]">(:1234)</span>
                              </span>
                              {localProbes?.probes?.lmstudio?.available ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
                                  Online · {localProbes.probes.lmstudio.models.length} model{localProbes.probes.lmstudio.models.length === 1 ? '' : 's'}
                                </span>
                              ) : (
                                <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium bg-[var(--bg-l3)] text-[var(--text-secondary)] border border-[var(--border-subtle)]">
                                  Server stopped on :1234
                                </span>
                              )}
                            </div>
                            {localProbes?.probes?.lmstudio?.available && localProbes.probes.lmstudio.models.length > 0 ? (
                              <div className="text-[11px] text-[var(--text-secondary)] truncate">
                                {localProbes.probes.lmstudio.models.join(', ')}
                              </div>
                            ) : (
                              <div className="text-[11px] text-[var(--text-muted)]">
                                In LM Studio &rarr; Developer tab, toggle Local Server ON.
                              </div>
                            )}
                          </div>

                          {/* Ollama (:11434) */}
                          <div
                            data-testid="local-provider-row-ollama"
                            className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-2 space-y-1"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-xs font-medium text-[var(--text-primary)]">
                                Ollama <span className="text-[var(--text-muted)]">(:11434)</span>
                              </span>
                              {localProbes?.probes?.ollama?.available ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/15 text-emerald-400 border border-emerald-500/30">
                                  Online · {localProbes.probes.ollama.models.length} model{localProbes.probes.ollama.models.length === 1 ? '' : 's'}
                                </span>
                              ) : (
                                <span className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium bg-[var(--bg-l3)] text-[var(--text-secondary)] border border-[var(--border-subtle)]">
                                  Not detected on :11434
                                </span>
                              )}
                            </div>
                            {localProbes?.probes?.ollama?.available && localProbes.probes.ollama.models.length > 0 && (
                              <div className="text-[11px] text-[var(--text-secondary)] truncate">
                                {localProbes.probes.ollama.models.join(', ')}
                              </div>
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-2.5">
                        <div className="text-xs font-semibold text-[var(--text-primary)]">
                          Default Model &amp; Custom BYOK Endpoint
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                          <div className="space-y-1">
                            <label htmlFor="settings-default-model" className="block text-[11px] text-[var(--text-secondary)]">
                              Default Model
                            </label>
                            <select
                              id="settings-default-model"
                              value={selectedModelId}
                              onChange={(e) => {
                                onSelectModel(e.target.value);
                                scheduleAutoSave({ models: { default_model: e.target.value } });
                              }}
                              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-1.5 text-xs text-[var(--text-primary)]"
                            >
                              {models.map((m) => (
                                <option key={m.id} value={m.id}>
                                  {m.id}
                                </option>
                              ))}
                            </select>
                          </div>
                          <div className="space-y-1">
                            <label htmlFor="settings-custom-base-url" className="block text-[11px] text-[var(--text-secondary)]">
                              Custom OpenAI-Compatible Base URL
                            </label>
                            <input
                              id="settings-custom-base-url"
                              type="url"
                              value={highImpactDraft.custom_base_url}
                              onChange={(e) => updateHighImpactField('custom_base_url', e.target.value)}
                              aria-invalid={Boolean(customBaseUrlError)}
                              placeholder="https://api.example.com/v1"
                              className={`w-full rounded-xl border bg-[var(--bg-l2)] px-3 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] ${
                                customBaseUrlError ? 'border-[var(--danger)]' : 'border-[var(--border-subtle)]'
                              }`}
                            />
                            {customBaseUrlError && (
                              <div
                                role="alert"
                                data-testid="custom-base-url-error"
                                className="rounded-lg border border-[var(--danger)]/40 bg-[var(--bg-l2)] p-2 space-y-1.5 text-[11px] text-[var(--danger)]"
                              >
                                <div>{customBaseUrlError}</div>
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  {misplacedBaseUrlKey && (
                                    <button
                                      type="button"
                                      disabled={recoveringBaseUrl}
                                      data-testid="recover-base-url-move-key"
                                      onClick={() => void handleRecoverMisplacedBaseUrl(true)}
                                      className="px-2 py-0.5 rounded-md text-[10px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50"
                                    >
                                      Move key to {misplacedBaseUrlKey.label} &amp; clear URL
                                    </button>
                                  )}
                                  <button
                                    type="button"
                                    disabled={recoveringBaseUrl}
                                    data-testid="recover-base-url-clear"
                                    onClick={() => void handleRecoverMisplacedBaseUrl(false)}
                                    className="px-2 py-0.5 rounded-md text-[10px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50"
                                  >
                                    Clear
                                  </button>
                                </div>
                              </div>
                            )}
                          </div>
                        </div>
                      </div>

                      {renderAdvancedAccordion(
                        'models',
                        'Advanced Model Routing & Quick Model',
                        <div className="space-y-3">
                          <div className="flex items-center justify-between gap-2">
                            <span>Smart Multi-Tier Model Routing</span>
                            <Switch
                              aria-label="Smart Multi-Tier Model Routing"
                              checked={Boolean(settingsData?.models?.model_routing_enabled)}
                              onCheckedChange={(checked) =>
                                scheduleAutoSave({ models: { model_routing_enabled: checked } })
                              }
                            />
                          </div>
                          <div className="space-y-1">
                            <label htmlFor="settings-quick-model" className="block text-[11px] text-[var(--text-secondary)]">
                              Quick Model Role Override (titles, classification, extraction)
                            </label>
                            <input
                              id="settings-quick-model"
                              type="text"
                              defaultValue={settingsData?.models?.quick_model || 'auto'}
                              onBlur={(e) =>
                                scheduleAutoSave({ models: { quick_model: e.target.value.trim() || 'auto' } })
                              }
                              className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
                            />
                          </div>
                        </div>
                      )}
                    </TabsPanel>

                    {/* TAB 3: Voice & Speech */}
                    <TabsPanel value="voice" className="space-y-4">
                      <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                        Voice &amp; Speech
                      </h2>

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-3">
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                          <div className="space-y-1">
                            <label htmlFor="settings-tts-provider" className="block text-[11px] text-[var(--text-secondary)]">
                              TTS Engine
                            </label>
                            <select
                              id="settings-tts-provider"
                              value={settingsData?.voice?.tts_provider || 'local'}
                              onChange={(e) =>
                                scheduleAutoSave({ voice: { tts_provider: e.target.value } })
                              }
                              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-1.5 text-xs text-[var(--text-primary)]"
                            >
                              <option value="local">Offline Neural (Kokoro EN + Piper FA)</option>
                              <option value="browser">Browser speechSynthesis Fallback</option>
                            </select>
                          </div>
                          <div className="space-y-1">
                            <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
                              <span>Speech Speed</span>
                              <span className="font-mono text-[var(--text-primary)]">
                                {ttsRate.toFixed(2)}×
                              </span>
                            </div>
                            <Slider
                              aria-label="Speech Speed"
                              min={0.6}
                              max={1.8}
                              step={0.05}
                              value={ttsRate}
                              onValueChange={(val) => {
                                const num = Array.isArray(val) ? val[0] : val;
                                onSetTTSRate(num);
                                scheduleAutoSave({ voice: { tts_rate: num } });
                              }}
                            />
                          </div>
                        </div>

                        <div className="flex items-center justify-between pt-2 border-t border-[var(--border-subtle)]">
                          <span className="text-xs text-[var(--text-primary)]">
                            Auto-read assistant responses aloud
                          </span>
                          <Switch
                            aria-label="Auto-read assistant responses"
                            checked={Boolean(settingsData?.voice?.tts_auto_read)}
                            onCheckedChange={(checked) =>
                              scheduleAutoSave({ voice: { tts_auto_read: checked } })
                            }
                          />
                        </div>

                        <div className="pt-2 border-t border-[var(--border-subtle)] space-y-2">
                          <div className="flex items-center gap-2 flex-wrap">
                            <button
                              type="button"
                              disabled={voicePreviewBusy !== null}
                              onClick={() => void handleTestVoicePreview('en')}
                              data-testid="test-voice-en-btn"
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50"
                            >
                              {voicePreviewBusy === 'en' ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : (
                                <Volume2 className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                              )}
                              <span>Test English Voice (Kokoro)</span>
                            </button>
                            <button
                              type="button"
                              disabled={voicePreviewBusy !== null}
                              onClick={() => void handleTestVoicePreview('fa')}
                              data-testid="test-voice-fa-btn"
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50"
                            >
                              {voicePreviewBusy === 'fa' ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : (
                                <Volume2 className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                              )}
                              <span>Test Persian Voice (Piper)</span>
                            </button>
                          </div>
                          {voicePreviewResult && (
                            <div
                              role="status"
                              data-testid="voice-preview-result"
                              className={`inline-flex items-center gap-2 px-2.5 py-1 rounded-full text-[11px] font-medium border ${
                                voicePreviewResult.ok
                                  ? 'border-[var(--success)]/40 text-[var(--success)] bg-[var(--bg-l2)]'
                                  : 'border-[var(--danger)]/40 text-[var(--danger)] bg-[var(--bg-l2)]'
                              }`}
                            >
                              <span>{voicePreviewResult.message}</span>
                            </div>
                          )}
                        </div>

                        <p className="text-[11px] text-[var(--text-secondary)]">
                          When offline neural voice packs are not installed, {BRAND.display_name} falls back cleanly to your browser&apos;s built-in speechSynthesis engine.
                        </p>
                      </div>

                      {renderAdvancedAccordion(
                        'voice',
                        'Advanced Voice Runtime & Persian Piper Helper',
                        <div className="space-y-2">
                          <div className="space-y-1">
                            <label htmlFor="settings-tts-ttl" className="block text-[11px] text-[var(--text-secondary)]">
                              Voice Engine Idle Unload TTL (seconds)
                            </label>
                            <input
                              id="settings-tts-ttl"
                              type="number"
                              min={30}
                              max={3600}
                              defaultValue={settingsData?.voice?.tts_idle_ttl_seconds ?? 300}
                              onBlur={(e) =>
                                scheduleAutoSave({
                                  voice: { tts_idle_ttl_seconds: Number(e.target.value) || 300 },
                                })
                              }
                              className="w-36 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-2.5 py-1 text-xs text-[var(--text-primary)]"
                            />
                          </div>
                          <p className="text-[11px] text-[var(--text-secondary)]">
                            Persian Piper synthesis runs in a process-isolated <code className="font-mono">piper-helper.exe --stdio</code> helper verified by SHA-256 before every spawn.
                          </p>
                        </div>
                      )}
                    </TabsPanel>

                    {/* TAB 4: Optional Packs / Add-ons */}
                    <TabsPanel value="packs" className="space-y-4">
                      <div className="flex items-center justify-between gap-2 flex-wrap">
                        <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                          Optional Packs / Add-ons
                        </h2>
                        {diskStatus && (
                          <span className="text-[11px] text-[var(--text-secondary)]">
                            Free disk space:{' '}
                            <strong className="text-[var(--text-primary)]">
                              {formatBytes(diskStatus.free_bytes)}
                            </strong>
                          </span>
                        )}
                      </div>

                      <div className="space-y-2.5">
                        {packs.map((pack) => {
                          const isBusy = ['queued', 'downloading', 'verifying', 'extracting'].includes(
                            pack.status
                          );
                          const isPaused = pack.status === 'paused';
                          const isIndeterminate = ['queued', 'verifying', 'extracting'].includes(
                            pack.status
                          );
                          return (
                            <div
                              key={pack.id}
                              data-testid={`settings-pack-card-${pack.id}`}
                              className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-2.5"
                            >
                              <div className="flex items-start justify-between gap-3 flex-wrap">
                                <div className="min-w-0 flex-1 space-y-1">
                                  <div className="flex items-center gap-2 flex-wrap">
                                    <span className="text-xs font-semibold text-[var(--text-primary)]">
                                      {pack.name}
                                    </span>
                                    <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-[var(--accent-tint)] text-[var(--accent-text)]">
                                      {pack.license}
                                    </span>
                                    <span className="px-2 py-0.5 rounded-full text-[10px] border border-[var(--border-subtle)] text-[var(--text-secondary)]">
                                      {formatBytes(pack.expected_bytes)}
                                    </span>
                                  </div>
                                  <p className="text-[11px] text-[var(--text-secondary)]">
                                    {pack.description}
                                  </p>
                                  {pack.provenance_notice && (
                                    <p className="text-[10px] text-[var(--warning)]">
                                      {pack.provenance_notice}
                                    </p>
                                  )}
                                </div>

                                <div className="flex items-center gap-1.5 shrink-0 flex-wrap">
                                  <button
                                    type="button"
                                    onClick={() => setLicenseDialogPack(pack)}
                                    className="px-2.5 py-1 rounded-lg text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                                  >
                                    License &amp; Card
                                  </button>

                                  {pack.installed ? (
                                    <>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          void verifyPack(pack.id)
                                            .then(() => onToast?.(`${pack.name}: SHA-256 verified.`))
                                            .catch((err) =>
                                              onToast?.(
                                                err instanceof Error ? err.message : 'Verification failed.'
                                              )
                                            );
                                        }}
                                        className="px-2.5 py-1 rounded-lg text-[11px] font-medium border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[var(--text-primary)]"
                                      >
                                        Verify SHA-256
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          void uninstallPack(pack.id).then(() => refreshPacksState());
                                        }}
                                        className="px-2.5 py-1 rounded-lg text-[11px] font-medium border border-[var(--danger)] text-[var(--danger)]"
                                      >
                                        Uninstall
                                      </button>
                                    </>
                                  ) : isBusy ? (
                                    <>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          void pausePack(pack.id).then(() => refreshPacksState());
                                        }}
                                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] border border-[var(--border-subtle)] text-[var(--text-primary)]"
                                      >
                                        <Pause className="w-3 h-3" />
                                        <span>Pause</span>
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          void cancelPack(pack.id).then(() => refreshPacksState());
                                        }}
                                        className="px-2.5 py-1 rounded-lg text-[11px] border border-[var(--danger)] text-[var(--danger)]"
                                      >
                                        Cancel
                                      </button>
                                    </>
                                  ) : isPaused ? (
                                    <>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          void resumePack(pack.id).then(() => refreshPacksState());
                                        }}
                                        className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)]"
                                      >
                                        <Play className="w-3 h-3" />
                                        <span>Resume</span>
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          void cancelPack(pack.id).then(() => refreshPacksState());
                                        }}
                                        className="px-2.5 py-1 rounded-lg text-[11px] border border-[var(--danger)] text-[var(--danger)]"
                                      >
                                        Cancel
                                      </button>
                                    </>
                                  ) : (
                                    <button
                                      type="button"
                                      onClick={() => {
                                        void installPack(pack.id)
                                          .then(() => refreshPacksState())
                                          .catch((err) =>
                                            onToast?.(
                                              err instanceof Error ? err.message : 'Install failed.'
                                            )
                                          );
                                      }}
                                      className="inline-flex items-center gap-1 px-3 py-1 rounded-lg text-[11px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)]"
                                    >
                                      {pack.status === 'failed' ? (
                                        <RotateCcw className="w-3 h-3" />
                                      ) : (
                                        <Download className="w-3 h-3" />
                                      )}
                                      <span>{pack.status === 'failed' ? 'Retry' : 'Install'}</span>
                                    </button>
                                  )}
                                </div>
                              </div>

                              {(isBusy || isPaused) && (
                                <Progress
                                  value={isIndeterminate ? null : Math.min(99, Math.round(pack.progress_pct || 0))}
                                  label={
                                    pack.status === 'verifying'
                                      ? 'Verifying SHA-256…'
                                      : pack.status === 'extracting'
                                      ? 'Extracting…'
                                      : pack.status === 'downloading'
                                      ? `${Math.min(99, Math.round(pack.progress_pct || 0))}%`
                                      : pack.status
                                  }
                                  aria-label={`${pack.name} progress`}
                                />
                              )}

                              {pack.status === 'failed' && pack.error && (
                                <div
                                  role="alert"
                                  data-testid={`pack-error-${pack.id}`}
                                  className="rounded-lg border border-[var(--danger)]/40 bg-[var(--bg-l2)] px-2.5 py-2 flex items-start gap-2 text-[11px] text-[var(--danger)]"
                                >
                                  <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                                  <span className="break-words">{pack.error}</span>
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </TabsPanel>

                    {/* TAB 5: Connectors & Tools */}
                    <TabsPanel value="connectors" className="space-y-4">
                      <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                        Connectors &amp; Tools
                      </h2>

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-3">
                        <div className="text-xs font-semibold text-[var(--text-primary)]">
                          Web Search Provider
                        </div>

                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                          <div className="space-y-1">
                            <label htmlFor="settings-search-provider" className="block text-[11px] text-[var(--text-secondary)]">
                              Active Search Provider
                            </label>
                            <select
                              id="settings-search-provider"
                              value={settingsData?.connectors?.search_provider || 'duckduckgo'}
                              onChange={(e) => {
                                const val = e.target.value;
                                setSettingsData((prev) =>
                                  prev
                                    ? {
                                        ...prev,
                                        connectors: { ...prev.connectors, search_provider: val },
                                      }
                                    : prev
                                );
                                scheduleAutoSave({ connectors: { search_provider: val } });
                              }}
                              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-1.5 text-xs text-[var(--text-primary)]"
                            >
                              <option value="duckduckgo">
                                DuckDuckGo — Experimental Keyless Search (unofficial; low-volume personal use)
                              </option>
                              <option value="you">You Search API</option>
                              <option value="searxng">SearXNG (Self-Hosted)</option>
                              <option value="tavily">Tavily Search API</option>
                              <option value="brave">Brave Search API</option>
                            </select>
                          </div>

                          <div className="space-y-1">
                            <label htmlFor="settings-searxng-url" className="block text-[11px] text-[var(--text-secondary)]">
                              SearXNG Base URL
                            </label>
                            <input
                              id="settings-searxng-url"
                              type="url"
                              value={highImpactDraft.searxng_url}
                              onChange={(e) => updateHighImpactField('searxng_url', e.target.value)}
                              placeholder="Enter your SearXNG base URL"
                              className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                            />
                          </div>
                        </div>

                        <div className="flex items-center gap-2 flex-wrap">
                          <button
                            type="button"
                            disabled={testingSearch}
                            onClick={() => void handleTestSearch()}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
                          >
                            {testingSearch ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Search className="w-3.5 h-3.5" />
                            )}
                            <span>Test Search</span>
                          </button>
                          <span className="text-[11px] text-[var(--text-secondary)]">
                            DuckDuckGo: Experimental Keyless Search (unofficial; low-volume personal use)
                          </span>
                        </div>

                        {searchTestResult && (
                          <div
                            data-testid="search-test-result"
                            className={`rounded-xl border p-3 text-xs space-y-1 ${
                              searchTestResult.ok
                                ? 'border-[var(--success)] bg-[var(--bg-l2)] text-[var(--success)]'
                                : 'border-[var(--danger)] bg-[var(--bg-l2)] text-[var(--danger)]'
                            }`}
                          >
                            <div className="font-semibold flex items-center gap-1.5">
                              {searchTestResult.ok ? (
                                <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                              ) : (
                                <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                              )}
                              <span>{searchTestResult.message}</span>
                            </div>
                            {searchTestResult.fix_hint && (
                              <p
                                data-testid="search-test-fix-hint"
                                className="text-[11px] text-[var(--text-primary)]"
                              >
                                {searchTestResult.fix_hint}
                              </p>
                            )}
                          </div>
                        )}
                      </div>

                      {/* MCP Connectors */}
                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-2.5">
                        <div className="text-xs font-semibold text-[var(--text-primary)]">
                          MCP Connectors ({toolServers.length})
                        </div>
                        {toolServers.length === 0 ? (
                          <p className="text-[11px] text-[var(--text-secondary)]">
                            No MCP servers loaded yet.
                          </p>
                        ) : (
                          <div className="space-y-2">
                            {toolServers.map((srv) => {
                              const qTools = srv.quarantined_tools || [];
                              const qCount = qTools.length || srv.quarantined_count || 0;
                              return (
                                <div
                                  key={srv.id}
                                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-2 flex items-center justify-between gap-2 flex-wrap"
                                >
                                  <div className="min-w-0">
                                    <div className="flex items-center gap-2 flex-wrap">
                                      <span className="text-xs font-medium text-[var(--text-primary)]">
                                        {srv.label || srv.id}
                                      </span>
                                      {qCount > 0 && (
                                        <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[10px] font-medium bg-[var(--accent-tint)] text-[var(--warning)]">
                                          {qCount} tool{qCount === 1 ? '' : 's'} quarantined
                                        </span>
                                      )}
                                    </div>
                                    <div className="text-[10px] text-[var(--text-secondary)]">
                                      {srv.connected ? 'Connected' : 'Offline'} · {srv.tool_count} tools
                                    </div>
                                  </div>
                                  <div className="flex items-center gap-2 shrink-0">
                                    {qCount > 0 && (
                                      <button
                                        type="button"
                                        disabled={reapprovingServerId === srv.id}
                                        onClick={() => {
                                          setReapprovingServerId(srv.id);
                                          void (async () => {
                                            try {
                                              for (const pin of qTools) {
                                                await approveToolPin(pin.server_id, pin.tool_name);
                                              }
                                              await onReconnectToolServer?.(srv.id);
                                              onToast?.(`Re-approved ${qCount} tool${qCount === 1 ? '' : 's'} on ${srv.label || srv.id}.`);
                                            } catch (err) {
                                              onToast?.(err instanceof Error ? err.message : 'Failed to re-approve tools.');
                                            } finally {
                                              setReapprovingServerId(null);
                                            }
                                          })();
                                        }}
                                        className="px-2 py-1 rounded-md text-[11px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50"
                                      >
                                        Review &amp; Re-approve
                                      </button>
                                    )}
                                    {onReconnectToolServer && (
                                      <button
                                        type="button"
                                        onClick={() => void onReconnectToolServer(srv.id)}
                                        className="px-2 py-1 rounded-md text-[11px] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                                      >
                                        Reconnect
                                      </button>
                                    )}
                                    {onToggleToolServer && (
                                      <Switch
                                        size="sm"
                                        aria-label={`Toggle ${srv.label || srv.id}`}
                                        checked={srv.enabled}
                                        onCheckedChange={(checked) =>
                                          void onToggleToolServer(srv.id, checked)
                                        }
                                      />
                                    )}
                                  </div>
                                </div>
                              );
                            })}
                          </div>
                        )}
                      </div>

                      {renderAdvancedAccordion(
                        'connectors',
                        'Advanced Terminal Isolation & MCP Config Inspector',
                        <div className="space-y-3">
                          <div className="space-y-1">
                            <label htmlFor="settings-terminal-isolation" className="block text-[11px] text-[var(--text-secondary)]">
                              Terminal Isolation Mode
                            </label>
                            <select
                              id="settings-terminal-isolation"
                              value={settingsData?.connectors?.terminal_isolation_mode || 'auto'}
                              onChange={(e) => void handleTerminalIsolationChange(e.target.value)}
                              className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-2.5 py-1.5 text-xs text-[var(--text-primary)]"
                            >
                              <option value="auto">Auto (Docker → WSL2 → Local Jail)</option>
                              <option value="docker">Docker Only (Fail-Closed)</option>
                              <option value="wsl">WSL2 Only (Fail-Closed)</option>
                              <option value="local">Local Workspace Jail</option>
                            </select>
                          </div>
                          <div className="flex items-center gap-2 text-[11px] text-[var(--text-secondary)]">
                            <Lock className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                            <span>
                              <code className="font-mono">backend/mcp_servers.json</code> is disk-locked read-only from the UI for supply-chain safety.
                            </span>
                          </div>
                        </div>
                      )}
                    </TabsPanel>

                    {/* TAB 6: Privacy & Remote Access */}
                    <TabsPanel value="privacy" className="space-y-4">
                      <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                        Privacy &amp; Remote Access
                      </h2>

                      {/* Task Q: Cross-Chat Memory & Personal Intelligence Controls */}
                      <div
                        data-testid="privacy-memory-controls-card"
                        className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-4 space-y-3"
                      >
                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <div>
                            <h3 className="text-xs font-semibold text-[var(--text-primary)]">
                              Cross-Chat Memory &amp; Personal Intelligence
                            </h3>
                            <p className="text-[11px] text-[var(--text-secondary)] mt-0.5">
                              100% local SQLite + Markdown mirror with OWASP ASI06 secret scrubbing and untrusted reference injection.
                            </p>
                          </div>
                          {onOpenMemoryDrawer && (
                            <button
                              type="button"
                              onClick={() => {
                                onClose();
                                onOpenMemoryDrawer();
                              }}
                              className="px-3 py-1.5 rounded-xl text-xs font-semibold border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                            >
                              Open Memory Notes
                            </button>
                          )}
                        </div>

                        <div className="space-y-2.5 pt-2 border-t border-[var(--border-subtle)]">
                          <div className="flex items-center justify-between gap-3">
                            <div>
                              <div className="text-xs font-medium text-[var(--text-primary)]">Cross-Chat Memory</div>
                              <div className="text-[11px] text-[var(--text-secondary)]">
                                Silently remember helpful context from past chats so OpenSolen knows you better over time.
                              </div>
                            </div>
                            <Switch
                              aria-label="Cross-Chat Memory"
                              checked={settingsData?.privacy?.cross_chat_memory_enabled !== false}
                              onCheckedChange={(checked) => {
                                void (async () => {
                                  try {
                                    const res = await patchSettings({ privacy: { cross_chat_memory_enabled: checked } });
                                    setSettingsData(res.settings);
                                    onToast?.(checked ? 'Cross-Chat Memory enabled' : 'Cross-Chat Memory paused');
                                  } catch {
                                    onToast?.('Failed to update Cross-Chat Memory setting');
                                  }
                                })();
                              }}
                            />
                          </div>

                          <div className="flex items-center justify-between gap-3">
                            <div>
                              <div className="text-xs font-medium text-[var(--text-primary)]">Personal Intelligence</div>
                              <div className="text-[11px] text-[var(--text-secondary)]">
                                Continuously learn your communication style and preferences to tailor responses automatically.
                              </div>
                            </div>
                            <Switch
                              aria-label="Personal Intelligence"
                              checked={settingsData?.privacy?.personal_intelligence_enabled !== false}
                              onCheckedChange={(checked) => {
                                void (async () => {
                                  try {
                                    const res = await patchSettings({ privacy: { personal_intelligence_enabled: checked } });
                                    setSettingsData(res.settings);
                                    onToast?.(checked ? 'Personal Intelligence enabled' : 'Personal Intelligence paused');
                                  } catch {
                                    onToast?.('Failed to update Personal Intelligence setting');
                                  }
                                })();
                              }}
                            />
                          </div>

                          <div className="flex items-center justify-between gap-3">
                            <div>
                              <div className="text-xs font-medium text-[var(--text-primary)]">Workspace-Strict Memory</div>
                              <div className="text-[11px] text-[var(--text-secondary)]">
                                Keep project context isolated to the active workspace.
                              </div>
                            </div>
                            <Switch
                              aria-label="Workspace-Strict Memory"
                              checked={Boolean(settingsData?.privacy?.memory_workspace_strict)}
                              onCheckedChange={(checked) => {
                                void (async () => {
                                  try {
                                    const res = await patchSettings({ privacy: { memory_workspace_strict: checked } });
                                    setSettingsData(res.settings);
                                    onToast?.(checked ? 'Workspace-Strict Memory enabled' : 'Workspace-Strict Memory disabled');
                                  } catch {
                                    onToast?.('Failed to update Workspace-Strict Memory setting');
                                  }
                                })();
                              }}
                            />
                          </div>

                          <div className="flex items-center justify-between gap-3 pt-2 border-t border-[var(--border-subtle)] flex-wrap">
                            <div>
                              <div className="text-xs font-medium text-[var(--text-primary)]">Learned Memory</div>
                              <div className="text-[11px] text-[var(--text-secondary)]">
                                Wipe all learned facts and communication preferences in one click.
                              </div>
                            </div>
                            {confirmClearMemory ? (
                              <div className="flex items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => setConfirmClearMemory(false)}
                                  disabled={clearingMemory}
                                  className="px-2.5 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                                >
                                  Cancel
                                </button>
                                <button
                                  type="button"
                                  data-testid="confirm-clear-learned-memory-btn"
                                  disabled={clearingMemory}
                                  onClick={() => {
                                    void (async () => {
                                      setClearingMemory(true);
                                      try {
                                        await clearAllPersonalMemories();
                                        setConfirmClearMemory(false);
                                        onToast?.('Cleared all learned memory');
                                      } catch {
                                        onToast?.('Failed to clear learned memory');
                                      } finally {
                                        setClearingMemory(false);
                                      }
                                    })();
                                  }}
                                  className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-rose-600 text-white hover:bg-rose-500 disabled:opacity-50"
                                >
                                  {clearingMemory ? 'Clearing…' : 'Confirm Clear'}
                                </button>
                              </div>
                            ) : (
                              <button
                                type="button"
                                data-testid="clear-learned-memory-btn"
                                onClick={() => setConfirmClearMemory(true)}
                                className="px-3 py-1.5 rounded-xl text-xs font-semibold border border-rose-500/35 bg-rose-500/10 text-rose-400 hover:bg-rose-500/20 transition-colors"
                              >
                                Clear Learned Memory
                              </button>
                            )}
                          </div>
                        </div>
                      </div>

                      {/* 1-Click Connect Your Phone Card */}
                      {(() => {
                        const passphraseActive = Boolean(
                          settingsData?.secrets?.remote_passphrase?.configured ||
                            remoteInfo?.passphrase_configured
                        );
                        const remoteEnabled = Boolean(settingsData?.privacy?.remote_access_enabled);
                        const tailscaleUrl =
                          (remoteInfo?.tailscale?.serve_active && remoteInfo?.tailscale?.https_url)
                            ? remoteInfo.tailscale.https_url
                            : remoteInfo?.tailscale?.ip_url || remoteInfo?.tailscale_url || null;
                        const wifiUrl = remoteInfo?.lan?.url || remoteInfo?.lan_url || null;
                        const activePhoneUrl =
                          phoneUrlTab === 'tailscale' ? tailscaleUrl : wifiUrl;
                        let qrData: ReturnType<typeof generateQrSvgData> | null = null;
                        if (activePhoneUrl) {
                          try {
                            qrData = generateQrSvgData(activePhoneUrl);
                          } catch {
                            qrData = null;
                          }
                        }

                        return (
                          <div
                            data-testid="phone-remote-access-card"
                            className="rounded-xl border border-[var(--border-interactive)] bg-[var(--bg-l1)] p-4 space-y-4"
                          >
                            <div className="flex items-center justify-between gap-2 flex-wrap">
                              <div className="flex items-center gap-2">
                                <Smartphone className="w-4 h-4 text-[var(--accent-text)]" />
                                <h3 className="text-xs font-semibold text-[var(--text-primary)]">
                                  Connect Your Phone (Remote Access)
                                </h3>
                              </div>
                              <button
                                type="button"
                                onClick={() => void refreshRemoteInfo()}
                                disabled={loadingRemoteInfo}
                                className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] border border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                              >
                                <RefreshCw className={`w-3 h-3 ${loadingRemoteInfo ? 'animate-spin' : ''}`} />
                                <span>Refresh</span>
                              </button>
                            </div>

                            {/* Step 1: Passphrase / PIN */}
                            <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                              <div className="flex items-center justify-between gap-2 flex-wrap">
                                <div>
                                  <div className="text-xs font-semibold text-[var(--text-primary)]">
                                    Step 1 — Access Passphrase / PIN
                                  </div>
                                  <div className="text-[11px] text-[var(--text-secondary)]">
                                    Protects phone logins with Argon2id hashing in Windows DPAPI vault.
                                  </div>
                                </div>
                                {passphraseActive && (
                                  <span
                                    data-testid="passphrase-active-badge"
                                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold border border-[var(--success)] text-[var(--success)] bg-[var(--bg-l2)]"
                                  >
                                    <CheckCircle2 className="w-3 h-3" />
                                    <span>Passphrase active</span>
                                  </span>
                                )}
                              </div>
                              <div className="flex items-center gap-2 flex-wrap">
                                <input
                                  type="password"
                                  aria-label="Remote Access Passphrase"
                                  value={highImpactDraft.remote_passphrase}
                                  onChange={(e) => updateHighImpactField('remote_passphrase', e.target.value)}
                                  placeholder={passphraseActive ? 'Enter a new passphrase to rotate…' : 'Enter 12+ character passphrase or PIN…'}
                                  className="flex-1 min-w-[200px] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                                />
                                <button
                                  type="button"
                                  disabled={savingPassphrase || !highImpactDraft.remote_passphrase.trim()}
                                  onClick={() => void handleSavePassphraseInline()}
                                  data-testid="save-passphrase-inline-btn"
                                  className="px-3 py-1.5 rounded-xl text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50"
                                >
                                  {savingPassphrase ? 'Saving…' : 'Save Passphrase'}
                                </button>
                              </div>
                              {passphraseFeedback && (
                                <p
                                  className={`text-[11px] ${
                                    passphraseFeedback.ok ? 'text-[var(--success)]' : 'text-[var(--danger)]'
                                  }`}
                                >
                                  {passphraseFeedback.message}
                                </p>
                              )}
                            </div>

                            {/* Step 2: Enable Remote Access Toggle */}
                            <div className="space-y-2 pt-2 border-t border-[var(--border-subtle)]">
                              <div className="flex items-center justify-between gap-3">
                                <div>
                                  <div className="text-xs font-semibold text-[var(--text-primary)]">
                                    Step 2 — Allow phone connections over Tailscale &amp; Local Wi-Fi
                                  </div>
                                  <div className="text-[11px] text-[var(--text-secondary)]">
                                    Permits private Tailscale (100.64/10, *.ts.net) and local LAN connections while keeping DNS-rebinding blocked.
                                  </div>
                                </div>
                                <Switch
                                  aria-label="Enable Remote Access"
                                  checked={remoteEnabled}
                                  onCheckedChange={(checked) => void handleToggleRemoteAccess(checked)}
                                />
                              </div>
                              {remoteTogglePrompt && (
                                <p className="text-[11px] text-[var(--warning)]" role="alert">
                                  {remoteTogglePrompt}
                                </p>
                              )}
                              {(remoteInfo?.restart_required_for_bind || restartReasons.length > 0) && (
                                <div className="flex items-center justify-between gap-2 rounded-lg border border-[var(--warning)]/40 bg-[var(--bg-l2)] px-3 py-2">
                                  <span className="text-[11px] text-[var(--text-secondary)]">
                                    Listener bind host changed — restart services once to accept phone connections.
                                  </span>
                                  <button
                                    type="button"
                                    disabled={restarting}
                                    onClick={() => void handleRestartServices()}
                                    className="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] shrink-0"
                                  >
                                    {restarting ? 'Restarting…' : 'Restart Services to Apply'}
                                  </button>
                                </div>
                              )}
                            </div>

                            {/* Step 3: Offline QR Code & Auto-Detected URLs */}
                            <div className="space-y-2.5 pt-2 border-t border-[var(--border-subtle)]">
                              <div className="flex items-center justify-between gap-2 flex-wrap">
                                <div className="text-xs font-semibold text-[var(--text-primary)] flex items-center gap-1.5">
                                  <QrCode className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                                  <span>Step 3 — Scan QR Code or Open URL on Your Phone</span>
                                </div>
                                <div className="inline-flex rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-0.5 text-[11px]">
                                  <button
                                    type="button"
                                    onClick={() => setPhoneUrlTab('tailscale')}
                                    data-testid="phone-url-tab-tailscale"
                                    className={`inline-flex items-center gap-1 px-2 py-1 rounded-md font-medium transition-colors ${
                                      phoneUrlTab === 'tailscale'
                                        ? 'bg-[var(--accent-fill)] text-[var(--accent-fill-text)]'
                                        : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                                    }`}
                                  >
                                    <Globe className="w-3 h-3" />
                                    <span>Tailscale (Works Anywhere)</span>
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => setPhoneUrlTab('wifi')}
                                    data-testid="phone-url-tab-wifi"
                                    className={`inline-flex items-center gap-1 px-2 py-1 rounded-md font-medium transition-colors ${
                                      phoneUrlTab === 'wifi'
                                        ? 'bg-[var(--accent-fill)] text-[var(--accent-fill-text)]'
                                        : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                                    }`}
                                  >
                                    <Wifi className="w-3 h-3" />
                                    <span>Same Wi-Fi</span>
                                  </button>
                                </div>
                              </div>

                              {activePhoneUrl && qrData ? (
                                <div className="flex flex-col sm:flex-row items-center gap-4 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-3">
                                  <div className="bg-white p-2 rounded-xl border border-slate-200 shrink-0">
                                    <svg
                                      role="img"
                                      aria-label={`QR code for ${activePhoneUrl}`}
                                      data-testid="remote-access-qr-svg"
                                      viewBox={qrData.viewBox}
                                      width={136}
                                      height={136}
                                      shapeRendering="crispEdges"
                                    >
                                      <rect width={qrData.size} height={qrData.size} fill="#ffffff" />
                                      <path d={qrData.pathD} fill="#0f172a" />
                                    </svg>
                                  </div>
                                  <div className="flex-1 min-w-0 space-y-2 w-full">
                                    <div className="text-[11px] text-[var(--text-secondary)]">
                                      {phoneUrlTab === 'tailscale'
                                        ? remoteInfo?.tailscale?.serve_active
                                          ? 'Private Tailscale HTTPS active — open on any device in your tailnet:'
                                          : 'Tailscale IP detected — open on any device in your tailnet:'
                                        : 'Local Wi-Fi address — open on a phone connected to the same Wi-Fi:'}
                                    </div>
                                    <div className="flex items-center gap-2 flex-wrap">
                                      <code
                                        data-testid="remote-access-active-url"
                                        className="flex-1 min-w-0 truncate rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-2.5 py-1.5 text-xs font-mono text-[var(--text-primary)]"
                                      >
                                        {activePhoneUrl}
                                      </code>
                                      <button
                                        type="button"
                                        onClick={() => {
                                          if (navigator.clipboard?.writeText) {
                                            void navigator.clipboard.writeText(activePhoneUrl);
                                          }
                                          setCopiedPhoneUrl(true);
                                          window.setTimeout(() => setCopiedPhoneUrl(false), 1800);
                                          onToast?.('Copied phone URL to clipboard.');
                                        }}
                                        className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-interactive)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
                                      >
                                        {copiedPhoneUrl ? <Check className="w-3.5 h-3.5 text-[var(--success)]" /> : <Copy className="w-3.5 h-3.5" />}
                                        <span>{copiedPhoneUrl ? 'Copied' : 'Copy URL'}</span>
                                      </button>
                                    </div>
                                    {remoteInfo?.tailscale?.connected && !remoteInfo.tailscale.serve_active && (
                                      <div className="pt-1">
                                        <button
                                          type="button"
                                          disabled={enablingTailscaleServe}
                                          onClick={() => void handleEnableTailscaleHttps()}
                                          data-testid="enable-tailscale-https-btn"
                                          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] font-semibold border border-[var(--accent-fill)] text-[var(--accent-text)] bg-[var(--accent-tint)] hover:brightness-105 disabled:opacity-50"
                                        >
                                          <ShieldCheck className="w-3.5 h-3.5" />
                                          <span>
                                            {enablingTailscaleServe
                                              ? 'Enabling Tailscale HTTPS…'
                                              : 'Enable Tailscale HTTPS'}
                                          </span>
                                        </button>
                                      </div>
                                    )}
                                    {tailscaleServeFeedback && (
                                      <p
                                        className={`text-[11px] ${
                                          tailscaleServeFeedback.ok
                                            ? 'text-[var(--success)]'
                                            : 'text-[var(--warning)]'
                                        }`}
                                      >
                                        {tailscaleServeFeedback.message}
                                        {tailscaleServeFeedback.guidance ? ` ${tailscaleServeFeedback.guidance}` : ''}
                                      </p>
                                    )}
                                  </div>
                                </div>
                              ) : (
                                <div
                                  data-testid="remote-access-empty-hint"
                                  className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-3 text-[11px] text-[var(--text-secondary)]"
                                >
                                  {loadingRemoteInfo
                                    ? 'Detecting Tailscale and local Wi-Fi addresses…'
                                    : phoneUrlTab === 'tailscale'
                                      ? 'Tailscale not detected on this PC. Install and sign in to Tailscale, then click Refresh — or switch to Same Wi-Fi.'
                                      : 'No local Wi-Fi address detected on this PC. Connect to Wi-Fi and click Refresh.'}
                                </div>
                              )}
                            </div>

                            <div className="flex items-center justify-between gap-2 pt-2 border-t border-[var(--border-subtle)] flex-wrap">
                              <span className="text-[11px] text-[var(--text-secondary)]">
                                Never use <code className="font-mono text-[var(--text-primary)]">tailscale funnel</code> — Funnel exposes {BRAND.display_name} publicly.
                              </span>
                              <button
                                type="button"
                                onClick={() => {
                                  void logoutAllRemoteDevices()
                                    .then(() => onToast?.('Signed out all remote devices.'))
                                    .catch((err) =>
                                      onToast?.(
                                        err instanceof Error ? err.message : 'Sign-out failed.'
                                      )
                                    );
                                }}
                                className="px-3 py-1.5 rounded-xl text-xs font-medium border border-[var(--danger)] text-[var(--danger)] hover:bg-[var(--bg-l2)]"
                              >
                                Sign Out All Remote Devices
                              </button>
                            </div>
                          </div>
                        );
                      })()}

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-3">
                        <div className="flex items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border border-[var(--success)] text-[var(--success)] bg-[var(--bg-l2)]">
                            <ShieldCheck className="w-3.5 h-3.5" />
                            <span>Telemetry: Disabled</span>
                          </span>
                          <div className="flex items-center gap-2">
                            <span className="text-xs text-[var(--text-secondary)]">
                              Free-Tier Reminders
                            </span>
                            <Switch
                              aria-label="Free-Tier Reminders"
                              checked={Boolean(settingsData?.privacy?.free_tier_reminders ?? true)}
                              onCheckedChange={(checked) =>
                                scheduleAutoSave({ privacy: { free_tier_reminders: checked } })
                              }
                            />
                          </div>
                        </div>
                      </div>

                      {renderAdvancedAccordion(
                        'privacy',
                        'Advanced Network Bind Host & Ports',
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                          <div className="space-y-1">
                            <label htmlFor="settings-bind-host" className="block text-[11px] text-[var(--text-secondary)]">
                              Bind Host
                            </label>
                            <input
                              id="settings-bind-host"
                              type="text"
                              value={highImpactDraft.opensolen_host}
                              onChange={(e) => updateHighImpactField('opensolen_host', e.target.value)}
                              className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-2.5 py-1 text-xs text-[var(--text-primary)]"
                            />
                          </div>
                          <div className="space-y-1">
                            <label htmlFor="settings-bind-port" className="block text-[11px] text-[var(--text-secondary)]">
                              Port
                            </label>
                            <input
                              id="settings-bind-port"
                              type="number"
                              value={highImpactDraft.opensolen_port}
                              onChange={(e) => updateHighImpactField('opensolen_port', e.target.value)}
                              className="w-full rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-2.5 py-1 text-xs text-[var(--text-primary)]"
                            />
                          </div>
                        </div>
                      )}
                    </TabsPanel>

                    {/* TAB 7: Data & Backup */}
                    <TabsPanel value="data" className="space-y-4">
                      <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                        Data &amp; Backup
                      </h2>

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-3">
                        <div className="space-y-1.5">
                          <label htmlFor="settings-workspace-dir" className="block text-[11px] font-medium text-[var(--text-primary)]">
                            Workspace Folder
                          </label>
                          <p className="text-[11px] text-[var(--text-secondary)]">
                            AI file &amp; terminal tools stay safely sandboxed inside this folder.
                          </p>
                          <div className="flex items-center gap-2">
                            <input
                              id="settings-workspace-dir"
                              type="text"
                              value={highImpactDraft.workspace_dir}
                              onChange={(e) => updateHighImpactField('workspace_dir', e.target.value)}
                              placeholder="e.g. D:\Projects\OpenSolen\workspace"
                              className="flex-1 min-w-0 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-1.5 text-xs font-mono text-[var(--text-primary)]"
                            />
                            <button
                              type="button"
                              data-testid="settings-workspace-save-btn"
                              disabled={savingWorkspaceDir || !highImpactDraft.workspace_dir.trim()}
                              onClick={() => void handleSaveWorkspaceDir()}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-50 shrink-0 transition-colors"
                            >
                              {savingWorkspaceDir ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : (
                                <FolderOpen className="w-3.5 h-3.5" />
                              )}
                              <span>{savingWorkspaceDir ? 'Saving…' : 'Change Folder / Save'}</span>
                            </button>
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-2 pt-1">
                          <button
                            type="button"
                            onClick={() => void handleExportBackup()}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)]"
                          >
                            <FileArchive className="w-3.5 h-3.5" />
                            <span>One-Click Backup Export (.zip)</span>
                          </button>

                          <input
                            ref={restoreInputRef}
                            type="file"
                            accept=".zip"
                            aria-label="Choose backup zip file"
                            className="hidden"
                            onChange={(e) => {
                              const file = e.target.files?.[0] || null;
                              if (file) setRestoreConfirmFile(file);
                              e.target.value = '';
                            }}
                          />
                          <button
                            type="button"
                            onClick={() => restoreInputRef.current?.click()}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[var(--text-primary)]"
                          >
                            <Upload className="w-3.5 h-3.5" />
                            <span>Restore Backup (.zip)</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => void handleImportEnv()}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)]"
                          >
                            <KeyRound className="w-3.5 h-3.5" />
                            <span>Import Legacy .env to DPAPI Vault</span>
                          </button>
                        </div>

                        {vaultStatus && (
                          <div className="text-[11px] text-[var(--text-secondary)]">
                            Vault protector: <strong className="text-[var(--text-primary)]">{vaultStatus.protector}</strong> ·{' '}
                            {vaultStatus.key_count} stored secret{vaultStatus.key_count === 1 ? '' : 's'}
                          </div>
                        )}
                      </div>

                      {renderAdvancedAccordion(
                        'data',
                        'Advanced Diagnostics & Support Bundle',
                        <div className="flex items-center justify-between gap-3 flex-wrap">
                          <span className="text-[11px] text-[var(--text-secondary)]">
                            Generates a SecretRedactor-scrubbed JSON bundle with zero API keys or passphrases.
                          </span>
                          <button
                            type="button"
                            onClick={() => void handleDownloadDiagnostics()}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-interactive)] bg-[var(--bg-l1)] text-[var(--text-primary)]"
                          >
                            <Download className="w-3.5 h-3.5" />
                            <span>Download Redacted Diagnostic Bundle</span>
                          </button>
                        </div>
                      )}
                    </TabsPanel>

                    {/* TAB 8: About & Licenses */}
                    <TabsPanel value="about" className="space-y-4">
                      <h2 className="text-sm font-semibold text-[var(--text-primary)]">
                        About &amp; Licenses
                      </h2>

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-3">
                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <div className="space-y-0.5">
                            <div className="text-sm font-semibold text-[var(--text-primary)]">
                              {aboutInfo?.name || BRAND.display_name} v{aboutInfo?.version || BRAND.version}
                            </div>
                            <div className="text-[11px] text-[var(--text-secondary)]">
                              {aboutInfo?.licenses_summary?.core || 'Apache-2.0 permissive core'}
                            </div>
                          </div>
                          <div className="flex items-center gap-1.5">
                            <span className="px-2.5 py-1 rounded-full text-[11px] font-semibold bg-[var(--accent-tint)] text-[var(--accent-text)]">
                              {aboutInfo?.license || 'Apache-2.0'}
                            </span>
                            <span className="px-2.5 py-1 rounded-full text-[11px] font-semibold border border-[var(--success)] text-[var(--success)] bg-[var(--bg-l2)]">
                              Telemetry: Disabled
                            </span>
                          </div>
                        </div>

                        <div className="flex items-center justify-between gap-3 pt-2 border-t border-[var(--border-subtle)]">
                          <div>
                            <div className="text-xs font-medium text-[var(--text-primary)]">
                              Opt-in Model Catalog Sync (CATALOG_SYNC_DISABLED=1 by default)
                            </div>
                            <div className="text-[11px] text-[var(--text-secondary)]">
                              Disabled by default for zero unsolicited background network calls.
                            </div>
                          </div>
                          <Switch
                            aria-label="Enable Model Catalog Sync"
                            checked={!Boolean(settingsData?.about?.catalog_sync_disabled ?? true)}
                            onCheckedChange={(enabled) =>
                              scheduleAutoSave({ about: { catalog_sync_disabled: !enabled } })
                            }
                          />
                        </div>
                      </div>

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-2.5">
                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <div className="text-xs font-semibold text-[var(--text-primary)]">
                            Licenses &amp; Optional Pack Model Cards
                          </div>
                          <input
                            type="search"
                            aria-label="Filter licenses and model cards"
                            value={aboutFilter}
                            onChange={(e) => setAboutFilter(e.target.value)}
                            placeholder="Filter licenses…"
                            className="w-48 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-2.5 py-1 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
                          />
                        </div>

                        <div className="space-y-2">
                          {filteredLicenses.map((item) => (
                            <div
                              key={item.id}
                              className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-2.5 space-y-1"
                            >
                              <div className="flex items-center justify-between gap-2">
                                <span className="text-xs font-medium text-[var(--text-primary)]">
                                  {item.name}
                                </span>
                                <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-[var(--accent-tint)] text-[var(--accent-text)]">
                                  {item.license}
                                </span>
                              </div>
                              {item.license_notice && (
                                <p className="text-[11px] text-[var(--text-secondary)]">
                                  {item.license_notice}
                                </p>
                              )}
                              {item.provenance_notice && (
                                <p className="text-[10px] text-[var(--warning)]">
                                  {item.provenance_notice}
                                </p>
                              )}
                            </div>
                          ))}
                        </div>
                      </div>

                      <div className="rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-3.5 space-y-2.5">
                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <div className="text-xs font-semibold text-[var(--text-primary)]">
                            Open-Source Third-Party Licenses ({filteredOssLicenses.length})
                          </div>
                          <div className="flex items-center gap-1 flex-wrap" role="group" aria-label="Filter by ecosystem">
                            {(['all', 'runtime', 'python', 'node', 'rust'] as const).map((eco) => (
                              <button
                                key={eco}
                                type="button"
                                onClick={() => {
                                  setOssEcosystemFilter(eco);
                                  setShowAllOssLicenses(false);
                                }}
                                className={`px-2 py-0.5 rounded-full text-[10px] font-medium border transition-colors ${
                                  ossEcosystemFilter === eco
                                    ? 'bg-[var(--accent-tint)] text-[var(--accent-text)] border-[var(--accent-text)]'
                                    : 'bg-[var(--bg-l2)] text-[var(--text-secondary)] border-[var(--border-subtle)] hover:text-[var(--text-primary)]'
                                }`}
                              >
                                {eco === 'all' ? 'All' : eco.charAt(0).toUpperCase() + eco.slice(1)}
                              </button>
                            ))}
                          </div>
                        </div>

                        {ossLicensesLoading ? (
                          <p className="text-[11px] text-[var(--text-secondary)]">
                            Loading third-party license manifest…
                          </p>
                        ) : filteredOssLicenses.length === 0 ? (
                          <p className="text-[11px] text-[var(--text-secondary)]">
                            No matching open-source packages.
                          </p>
                        ) : (
                          <div className="space-y-1.5">
                            <div
                              data-testid="oss-licenses-list"
                              className="max-h-64 overflow-y-auto space-y-1 pe-1"
                            >
                              {(showAllOssLicenses
                                ? filteredOssLicenses
                                : filteredOssLicenses.slice(0, 80)
                              ).map((entry) => (
                                <div
                                  key={`${entry.ecosystem}:${entry.name}:${entry.version}`}
                                  className="rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-2.5 py-1.5 flex items-center justify-between gap-2"
                                >
                                  <div className="min-w-0 flex items-center gap-1.5">
                                    <span className="text-xs font-medium text-[var(--text-primary)] truncate">
                                      {entry.name}
                                    </span>
                                    <span className="text-[10px] text-[var(--text-muted)] shrink-0">
                                      v{entry.version}
                                    </span>
                                  </div>
                                  <div className="flex items-center gap-1.5 shrink-0">
                                    <span className="px-1.5 py-0.5 rounded text-[10px] uppercase bg-[var(--bg-l1)] text-[var(--text-secondary)] border border-[var(--border-subtle)]">
                                      {entry.ecosystem}
                                    </span>
                                    <span className="px-2 py-0.5 rounded-full text-[10px] font-medium bg-[var(--accent-tint)] text-[var(--accent-text)]">
                                      {entry.license}
                                    </span>
                                  </div>
                                </div>
                              ))}
                            </div>
                            {!showAllOssLicenses && filteredOssLicenses.length > 80 && (
                              <button
                                type="button"
                                onClick={() => setShowAllOssLicenses(true)}
                                className="text-[11px] font-medium text-[var(--accent-text)] hover:underline"
                              >
                                Show all {filteredOssLicenses.length} packages
                              </button>
                            )}
                          </div>
                        )}
                      </div>
                    </TabsPanel>
                  </>
                )}
                </div>
              </div>
            </TabsRoot>

            {/* Explicit Save / Cancel Footer Bar for High-Impact Fields */}
            {dirtyHighImpact && (
              <div
                data-testid="settings-high-impact-bar"
                className="px-5 py-3 border-t border-[var(--border-subtle)] bg-[var(--bg-l1)] flex items-center justify-between gap-3"
              >
                <span className="text-xs text-[var(--text-secondary)]">
                  You have unsaved high-impact changes (keys, URLs, or host settings).
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={savingHighImpact}
                    onClick={handleCancelHighImpact}
                    className="px-3.5 py-1.5 rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    disabled={savingHighImpact}
                    onClick={() => void handleSaveHighImpact()}
                    className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-xl text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50"
                  >
                    {savingHighImpact ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Check className="w-3.5 h-3.5" />
                    )}
                    <span>Save</span>
                  </button>
                </div>
              </div>
            )}
          </DialogPopup>
        </DialogPortal>
      </DialogRoot>

      {/* Pack License & Model Card Dialog */}
      <DialogRoot
        open={Boolean(licenseDialogPack)}
        onOpenChange={(open) => {
          if (!open) setLicenseDialogPack(null);
        }}
      >
        <DialogPortal>
          <DialogBackdrop />
          <DialogPopup className="max-w-lg p-5 space-y-3">
            <DialogTitle>{licenseDialogPack?.name}</DialogTitle>
            <DialogDescription>
              License: {licenseDialogPack?.license}
            </DialogDescription>
            {licenseDialogPack?.license_notice && (
              <p className="text-xs text-[var(--text-primary)]">
                {licenseDialogPack.license_notice}
              </p>
            )}
            {licenseDialogPack?.provenance_notice && (
              <p className="text-xs text-[var(--warning)]">
                {licenseDialogPack.provenance_notice}
              </p>
            )}
            {licenseDialogPack?.model_card && (
              <pre className="p-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[11px] font-mono text-[var(--text-secondary)] overflow-x-auto">
                {JSON.stringify(licenseDialogPack.model_card, null, 2)}
              </pre>
            )}
            <div className="flex justify-end">
              <DialogClose className="px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)]">
                Close
              </DialogClose>
            </div>
          </DialogPopup>
        </DialogPortal>
      </DialogRoot>

      {/* Unsaved High-Impact Changes Guard */}
      <AlertDialogRoot
        open={unsavedConfirmOpen}
        onOpenChange={setUnsavedConfirmOpen}
      >
        <AlertDialogPortal>
          <AlertDialogBackdrop />
          <AlertDialogPopup data-testid="unsaved-changes-dialog">
            <AlertDialogTitle>Discard unsaved changes?</AlertDialogTitle>
            <AlertDialogDescription>
              You have unsaved changes to API keys, URLs, or network settings. Discard them and close Settings?
            </AlertDialogDescription>
            <div className="mt-4 flex justify-end gap-2">
              <AlertDialogClose className="px-3 py-1.5 rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)]">
                Keep Editing
              </AlertDialogClose>
              <button
                type="button"
                onClick={() => {
                  setUnsavedConfirmOpen(false);
                  handleCancelHighImpact();
                  onClose();
                }}
                className="px-3 py-1.5 rounded-xl text-xs font-semibold bg-[var(--danger)] text-[var(--accent-fill-text)]"
              >
                Discard &amp; Close
              </button>
            </div>
          </AlertDialogPopup>
        </AlertDialogPortal>
      </AlertDialogRoot>

      {/* Backup Restore Confirmation AlertDialog */}
      <AlertDialogRoot
        open={Boolean(restoreConfirmFile)}
        onOpenChange={(open) => {
          if (!open) setRestoreConfirmFile(null);
        }}
      >
        <AlertDialogPortal>
          <AlertDialogBackdrop />
          <AlertDialogPopup>
            <AlertDialogTitle>Restore backup archive?</AlertDialogTitle>
            <AlertDialogDescription>
              Restoring <strong className="text-[var(--text-primary)]">{restoreConfirmFile?.name}</strong> will replace your local SQLite database and memory notes (a pre-restore snapshot is saved automatically).
            </AlertDialogDescription>
            <div className="mt-4 flex justify-end gap-2">
              <AlertDialogClose className="px-3 py-1.5 rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)]">
                Cancel
              </AlertDialogClose>
              <button
                type="button"
                disabled={restoringBackup}
                onClick={() => void handleConfirmRestore()}
                className="px-3 py-1.5 rounded-xl text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] disabled:opacity-50"
              >
                {restoringBackup ? 'Restoring…' : 'Restore Now'}
              </button>
            </div>
          </AlertDialogPopup>
        </AlertDialogPortal>
      </AlertDialogRoot>
    </>
  );
};

export default SettingsView;
