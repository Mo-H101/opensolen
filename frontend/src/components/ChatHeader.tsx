import React, { useMemo, useState } from 'react';
import {
  BookMarked,
  BookmarkPlus,
  Check,
  ChevronDown,
  Download,
  EyeOff,
  FileCode2,
  FileText,
  Flame,
  Globe,
  Menu,
  MoreHorizontal,
  Plus,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Volume2,
  X,
  Zap,
} from 'lucide-react';
import {
  ModelItem,
  NotebookSummary,
  TTSModelsReady,
  TTSVoiceOption,
  checkAllProvidersAvailability,
  deleteProviderKey,
  muteRouterModel,
} from '../api/opensolen';
import { DEFAULT_TTS_VOICES } from '../hooks/useLocalTTS';
import { UIConversation } from '../types/chat';
import {
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxGroupLabel,
  ComboboxInput,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxList,
  ComboboxRoot,
} from './ui/Combobox';
import {
  MenuGroup,
  MenuGroupLabel,
  MenuItem,
  MenuPopup,
  MenuPortal,
  MenuPositioner,
  MenuRoot,
  MenuSeparator,
  MenuTrigger,
} from './ui/Menu';
import {
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverRoot,
  PopoverTrigger,
} from './ui/Popover';

interface ChatHeaderProps {
  isDark: boolean;
  sidebarOpen: boolean;
  onOpenSidebar: () => void;
  onOpenMobileDrawer: () => void;
  routerOnline?: boolean;
  models: ModelItem[];
  selectedModelId: string;
  onSelectModel: (id: string) => void;
  onRefreshModels?: () => void | Promise<void>;
  escalate: boolean;
  onToggleEscalate: () => void;
  incognito?: boolean;
  activeConversation: UIConversation | null;
  currentNotebook: NotebookSummary | null;
  onEditNotebook: (nb: NotebookSummary) => void;
  onExportChat: (format: 'md' | 'pdf') => void;
  onExportNotebook: (notebookId: number, format: 'md' | 'pdf') => void;
  onExtractMemory?: () => void;
  onOpenCommandPalette: () => void;
  onNewChat: () => void;
  onOpenBrowser?: () => void;
  ttsVoice?: string;
  ttsRate?: number;
  ttsVoices?: TTSVoiceOption[];
  ttsProvider?: string;
  ttsModelsReady?: TTSModelsReady | null;
  ttsActiveEngine?: string | null;
  onSelectTTSVoice?: (voice: string) => void;
  onSelectTTSRate?: (rate: number) => void;
  onOpenTTSMenu?: () => void;
}

const TTS_SPEED_PRESETS = [0.85, 1.0, 1.15, 1.25, 1.5];

function isLmStudioModel(model: ModelItem): boolean {
  return (
    (model.provider || '').toLowerCase() === 'lmstudio' ||
    model.id.toLowerCase().startsWith('lmstudio/')
  );
}

function isLocalOllamaModel(model: ModelItem): boolean {
  const src = (model.source || '').toLowerCase();
  const plat = (model.platform || model.provider || '').toLowerCase();
  const label = (model.provider_label || model.owned_by || '').toLowerCase();
  if (src === 'local_ollama' || plat === 'local_ollama') return true;
  if (src === 'local' && (plat === 'ollama' || model.id.toLowerCase().startsWith('ollama/'))) {
    return true;
  }
  if (label.includes('local ollama') || label.includes('ollama (local)')) return true;
  return false;
}

function getModelDisplayName(model: ModelItem): string {
  if (model.id === 'auto') return 'Auto Router (mode-aware)';
  if (model.name && model.name.trim()) return model.name.trim();
  return model.id.replace(/^(lmstudio|ollama)\//i, '');
}

function formatProviderLabel(ownedBy?: string, model?: ModelItem): string {
  if (model) {
    if (model.id === 'auto') return 'Auto Router';
    if (model.provider_label && model.provider_label.trim()) return model.provider_label.trim();
    if (isLmStudioModel(model)) return 'LM Studio (Local)';
    if (isLocalOllamaModel(model)) return 'Local Ollama';
    if ((model.platform || model.provider || '').toLowerCase() === 'ollama') return 'Ollama Cloud';
  }
  const raw = (ownedBy || '').trim();
  if (!raw || raw.toLowerCase() === 'freellmapi') {
    return 'Model Router';
  }
  return raw;
}

const MODEL_PICKER_READY_KEY = 'opensolen.modelPicker.readyOnly';
const MODEL_PICKER_HIDE_INVALID_KEY = 'opensolen.modelPicker.hideInvalid';

function readStoredBool(key: string, fallback: boolean): boolean {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === 'true') return true;
    if (raw === 'false') return false;
  } catch {
    // Ignore storage errors
  }
  return fallback;
}

const VIRTUAL_SLOT_IDS = new Set(['auto', 'fusion', 'opus', 'sonnet', 'haiku']);

function isVirtualRoutingModel(model: ModelItem): boolean {
  const id = (model.id || '').trim().toLowerCase();
  if (!id || id.includes('/')) return false;
  return (
    VIRTUAL_SLOT_IDS.has(id) ||
    id.startsWith('auto:') ||
    id.startsWith('fusion:') ||
    id.startsWith('claude-')
  );
}

function getCanonicalModelSlug(model: ModelItem): string {
  let raw = (model.id || '').trim().toLowerCase();
  const plat = (model.platform || model.provider || '').trim().toLowerCase();
  if (plat && plat !== 'auto') {
    if (raw.startsWith(`${plat}:`)) raw = raw.slice(plat.length + 1);
    else if (raw.startsWith(`${plat}/`)) raw = raw.slice(plat.length + 1);
  } else if (raw.includes(':')) {
    const [head, rest] = raw.split(':', 2);
    if (head && !head.includes('/') && head !== 'http' && head !== 'https') {
      raw = rest;
    }
  }
  if (raw.endsWith(':free')) raw = raw.slice(0, -5);
  return raw.trim();
}

function getLeafModelSlug(model: ModelItem): string {
  const canonical = getCanonicalModelSlug(model);
  const idx = canonical.lastIndexOf('/');
  return idx >= 0 ? canonical.slice(idx + 1).trim() : canonical;
}

function formatCooldownPill(label?: string | null): string {
  const raw = (label || '').trim();
  if (!raw) return 'Cooldown';
  if (/^cooldown/i.test(raw)) return raw;
  return `Cooldown · ${raw}`;
}

function getModelGroupLabel(model: ModelItem): string {
  if (isVirtualRoutingModel(model)) return 'Auto Routing';
  if (isLmStudioModel(model)) return 'LOCAL — LM STUDIO';
  if (isLocalOllamaModel(model)) return 'LOCAL — OLLAMA';
  return formatProviderLabel(model.owned_by, model);
}

interface ModelGroup {
  provider: string;
  items: ModelItem[];
}

export const ChatHeader: React.FC<ChatHeaderProps> = ({
  onOpenMobileDrawer,
  routerOnline = true,
  models,
  selectedModelId,
  onSelectModel,
  onRefreshModels,
  escalate,
  onToggleEscalate,
  incognito = false,
  activeConversation,
  currentNotebook,
  onEditNotebook,
  onExportChat,
  onExportNotebook,
  onExtractMemory,
  onOpenCommandPalette,
  onNewChat,
  onOpenBrowser,
  ttsVoice = 'auto',
  ttsRate = 1.0,
  ttsVoices = DEFAULT_TTS_VOICES,
  ttsProvider = 'local',
  ttsModelsReady = null,
  ttsActiveEngine = null,
  onSelectTTSVoice,
  onSelectTTSRate,
  onOpenTTSMenu,
}) => {
  const [modelMenuOpen, setModelMenuOpen] = useState(false);
  const [modelSearchQuery, setModelSearchQuery] = useState('');
  const [readyOnly, setReadyOnly] = useState<boolean>(() => readStoredBool(MODEL_PICKER_READY_KEY, true));
  const [hideInvalid, setHideInvalid] = useState<boolean>(() => readStoredBool(MODEL_PICKER_HIDE_INVALID_KEY, false));
  const [mutedIds, setMutedIds] = useState<Set<string>>(() => new Set());
  const [checkingAvailability, setCheckingAvailability] = useState(false);
  const [voiceMenuOpen, setVoiceMenuOpen] = useState(false);

  const toggleReadyOnly = () => {
    setReadyOnly((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(MODEL_PICKER_READY_KEY, String(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  };

  const toggleHideInvalid = () => {
    setHideInvalid((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(MODEL_PICKER_HIDE_INVALID_KEY, String(next));
      } catch {
        // Ignore storage errors
      }
      return next;
    });
  };

  const hasCoolingModels = useMemo(
    () => models.some((m) => m.execution_status === 'cooldown'),
    [models]
  );

  const handleCheckAvailability = async () => {
    if (checkingAvailability) return;
    setCheckingAvailability(true);
    try {
      await checkAllProvidersAvailability();
      await Promise.resolve(onRefreshModels?.());
    } catch {
      // Keep picker interactive even if probe fails
    } finally {
      setCheckingAvailability(false);
    }
  };

  const handleMuteOrRemoveInvalid = async (e: React.MouseEvent, model: ModelItem) => {
    e.preventDefault();
    e.stopPropagation();
    setMutedIds((prev) => new Set(prev).add(model.id));
    try {
      if (typeof model.router_model_id === 'number') {
        await muteRouterModel(model.router_model_id, false);
      } else if (typeof model.key_id === 'number') {
        await deleteProviderKey(model.key_id);
      }
      await Promise.resolve(onRefreshModels?.());
    } catch {
      setMutedIds((prev) => {
        const next = new Set(prev);
        next.delete(model.id);
        return next;
      });
    }
  };

  const selectedModelItem = useMemo(
    () => models.find((m) => m.id === selectedModelId) || null,
    [models, selectedModelId]
  );
  const selectedModelDisplay =
    selectedModelId === 'auto'
      ? 'Auto Router'
      : selectedModelItem
      ? getModelDisplayName(selectedModelItem)
      : selectedModelId.replace(/^(lmstudio|ollama)\//i, '');

  const hasSavedMessages = Boolean(
    activeConversation &&
      !activeConversation.id.startsWith('temp-') &&
      activeConversation.messages.length > 0
  );

  const deduplicatedModels = useMemo(() => {
    const ownedSlugs = new Set<string>();
    for (const m of models) {
      if (isVirtualRoutingModel(m)) continue;
      const plat = (m.platform || m.provider || '').trim().toLowerCase();
      const label = formatProviderLabel(m.owned_by, m);
      if (plat && plat !== 'auto' && label !== 'Auto Router' && label !== 'Model Router') {
        ownedSlugs.add(getCanonicalModelSlug(m));
        ownedSlugs.add(getLeafModelSlug(m));
      }
    }
    return models.filter((m) => {
      if (isVirtualRoutingModel(m)) return true;
      const plat = (m.platform || m.provider || '').trim().toLowerCase();
      const label = formatProviderLabel(m.owned_by, m);
      // Never display concrete models under AUTO ROUTING or with Provider: Auto Router
      if (plat === 'auto' || label === 'Auto Router' || label === 'Model Router') {
        return false;
      }
      if (ownedSlugs.has(getCanonicalModelSlug(m)) || ownedSlugs.has(getLeafModelSlug(m))) {
        return true;
      }
      return true;
    });
  }, [models]);

  const filteredModels = useMemo(() => {
    const q = modelSearchQuery.trim().toLowerCase();
    return deduplicatedModels.filter((m) => {
      if (mutedIds.has(m.id)) return false;
      const status = m.execution_status || 'ready';
      if (!isVirtualRoutingModel(m)) {
        if (readyOnly && status !== 'ready') return false;
        if (hideInvalid && (status === 'invalid' || status === 'needs_key')) return false;
      }
      if (!q) return true;
      const providerLabel = formatProviderLabel(m.owned_by, m).toLowerCase();
      const displayName = getModelDisplayName(m).toLowerCase();
      const groupLabel = getModelGroupLabel(m).toLowerCase();
      const platformSlug = (m.platform || m.provider || '').toLowerCase();
      return (
        m.id.toLowerCase().includes(q) ||
        displayName.includes(q) ||
        providerLabel.includes(q) ||
        platformSlug.includes(q) ||
        groupLabel.includes(q) ||
        (m.id === 'auto' && 'auto model router'.includes(q))
      );
    });
  }, [deduplicatedModels, modelSearchQuery, readyOnly, hideInvalid, mutedIds]);

  const groupedModels = useMemo<ModelGroup[]>(() => {
    const groups = new Map<string, ModelItem[]>();
    for (const model of filteredModels) {
      const key = getModelGroupLabel(model);
      const existing = groups.get(key);
      if (existing) {
        existing.push(model);
      } else {
        groups.set(key, [model]);
      }
    }
    const priorityOrder = ['Auto Routing', 'LOCAL — LM STUDIO', 'LOCAL — OLLAMA'];
    return Array.from(groups.entries())
      .sort(([a], [b]) => {
        const ia = priorityOrder.indexOf(a);
        const ib = priorityOrder.indexOf(b);
        if (ia !== -1 || ib !== -1) {
          return (ia === -1 ? 999 : ia) - (ib === -1 ? 999 : ib);
        }
        return 0;
      })
      .map(([provider, items]) => ({
        provider,
        items,
      }));
  }, [filteredModels]);

  return (
    <header
      className={`relative z-20 flex items-center justify-between px-3 sm:px-5 h-[52px] min-h-[52px] pt-safe backdrop-blur-md bg-[var(--bg-l0)]/90 gap-2 ${
        activeConversation && activeConversation.messages.length > 0
          ? 'border-b border-[var(--border-subtle)]'
          : 'border-b border-transparent'
      }`}
    >
      {/* Left: Mobile-only drawer button + Single Sleek Model Selector Pill */}
      <div className="flex items-center gap-2 min-w-0">
        <button
          type="button"
          onClick={onOpenMobileDrawer}
          className="md:hidden flex items-center justify-center min-w-[40px] min-h-[40px] rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors shrink-0"
          aria-label="Open menu"
        >
          <Menu className="w-5 h-5" />
        </button>

        {/* Searchable Grouped Model Selector (Base UI Popover + Combobox) */}
        <PopoverRoot
          modal={false}
          open={modelMenuOpen}
          onOpenChange={(nextOpen) => {
            setModelMenuOpen(nextOpen);
            if (!nextOpen) setModelSearchQuery('');
          }}
        >
          <PopoverTrigger
            aria-label={`Model selector: ${selectedModelDisplay}`}
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-[13.5px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-l2)] border border-transparent hover:border-[var(--border-subtle)] data-[popup-open]:bg-[var(--bg-l2)] data-[popup-open]:border-[var(--border-subtle)] transition-all max-w-[200px] sm:max-w-[280px]"
          >
            <Sparkles className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" strokeWidth={1.8} />
            <span className="truncate">{selectedModelDisplay}</span>
            <ChevronDown className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0" />
          </PopoverTrigger>

          <PopoverPortal>
            <PopoverPositioner align="start" side="bottom" collisionPadding={16}>
              <PopoverPopup className="w-[min(24rem,calc(100vw-2rem))] max-w-[calc(100vw-2rem)] p-0 overflow-hidden">
                <ComboboxRoot
                  open
                  inline
                  value={selectedModelId}
                  onValueChange={(nextValue) => {
                    if (typeof nextValue === 'string' && nextValue) {
                      onSelectModel(nextValue);
                      setModelMenuOpen(false);
                      setModelSearchQuery('');
                    }
                  }}
                  inputValue={modelSearchQuery}
                  onInputValueChange={(val) => setModelSearchQuery(val)}
                  filter={null}
                >
                  <div className="p-2 border-b border-[var(--border-subtle)] space-y-2">
                    <div className="flex items-center gap-2 px-2.5 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l3)] focus-within:border-[var(--focus-ring)] text-xs text-[var(--text-primary)]">
                      <Search className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0" />
                      <ComboboxInput
                        placeholder={`Search ${models.length} models or providers...`}
                        aria-label="Search models or providers"
                      />
                      {modelSearchQuery && (
                        <button
                          type="button"
                          onClick={() => setModelSearchQuery('')}
                          className="text-[var(--text-muted)] hover:text-[var(--text-primary)]"
                          aria-label="Clear model search"
                        >
                          <X className="w-3 h-3" />
                        </button>
                      )}
                    </div>
                    <div className="flex items-center justify-between gap-1.5">
                      <div className="flex items-center gap-1.5">
                        <button
                          type="button"
                          data-testid="model-filter-ready-only"
                          aria-pressed={readyOnly}
                          onClick={toggleReadyOnly}
                          className={`px-2 py-1 rounded-lg text-[11px] font-medium border transition-colors ${
                            readyOnly
                              ? 'border-[var(--accent-fill)] bg-[var(--accent-tint)] text-[var(--accent-text)]'
                              : 'border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                          }`}
                        >
                          Ready only
                        </button>
                        <button
                          type="button"
                          data-testid="model-filter-hide-invalid"
                          aria-pressed={hideInvalid}
                          onClick={toggleHideInvalid}
                          className={`px-2 py-1 rounded-lg text-[11px] font-medium border transition-colors ${
                            hideInvalid
                              ? 'border-[var(--accent-fill)] bg-[var(--accent-tint)] text-[var(--accent-text)]'
                              : 'border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                          }`}
                        >
                          Hide invalid
                        </button>
                      </div>
                      {hasCoolingModels && (
                        <button
                          type="button"
                          data-testid="model-picker-check-availability"
                          onClick={() => void handleCheckAvailability()}
                          disabled={checkingAvailability}
                          title="Check availability for cooling providers"
                          aria-label="Check availability"
                          className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors disabled:opacity-60"
                        >
                          <RefreshCw className={`w-3 h-3 ${checkingAvailability ? 'animate-spin' : ''}`} />
                          <span>Check</span>
                        </button>
                      )}
                    </div>
                  </div>

                  <ComboboxList>
                    {groupedModels.length === 0 ? (
                      <ComboboxEmpty>
                        {modelSearchQuery
                          ? `No models match "${modelSearchQuery}"`
                          : 'No models match the active filters'}
                      </ComboboxEmpty>
                    ) : (
                      groupedModels.map((group) => (
                        <ComboboxGroup key={group.provider}>
                          <ComboboxGroupLabel>{group.provider}</ComboboxGroupLabel>
                          {group.items.map((model) => {
                            const isAuto = isVirtualRoutingModel(model);
                            const status = model.execution_status || 'ready';
                            const providerBadge = formatProviderLabel(model.owned_by, model);
                            const canMuteInvalid =
                              !isAuto &&
                              status === 'invalid' &&
                              (typeof model.router_model_id === 'number' || typeof model.key_id === 'number');
                            return (
                              <ComboboxItem key={model.id} value={model.id}>
                                <div className="mt-0.5 p-1.5 rounded-lg bg-[var(--bg-l3)] shrink-0">
                                  {isAuto ? (
                                    <Sparkles className="w-4 h-4 text-[var(--accent-text)]" />
                                  ) : (
                                    <Zap className="w-4 h-4 text-[var(--accent-text)]" />
                                  )}
                                </div>
                                <div className="flex-1 min-w-0">
                                  <div className="flex items-center justify-between gap-2">
                                    <span className="text-sm font-medium truncate text-[var(--text-primary)]">
                                      {getModelDisplayName(model)}
                                    </span>
                                    <span className="inline-flex items-center gap-1.5 shrink-0">
                                      <span
                                        data-testid={`model-origin-badge-${model.id}`}
                                        className="text-[10px] font-medium px-1.5 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)]"
                                      >
                                        {isAuto ? 'Auto Router' : providerBadge}
                                      </span>
                                      {model.loaded && (
                                        <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded-md bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30">
                                          Loaded
                                        </span>
                                      )}
                                      {!isAuto && status === 'ready' && (
                                        <span
                                          data-testid={`model-status-pill-${model.id}`}
                                          className="text-[10px] font-semibold px-1.5 py-0.5 rounded-md bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30"
                                        >
                                          Ready
                                        </span>
                                      )}
                                      {!isAuto && status === 'cooldown' && (
                                        <span
                                          data-testid={`model-status-pill-${model.id}`}
                                          className="text-[10px] font-medium px-1.5 py-0.5 rounded-md border border-[var(--warning)]/30 bg-[var(--warning)]/10 text-[var(--warning)]"
                                        >
                                          {formatCooldownPill(model.cooldown_label)}
                                        </span>
                                      )}
                                      {!isAuto && status === 'paused' && (
                                        <span
                                          data-testid={`model-status-pill-${model.id}`}
                                          className="text-[10px] font-medium px-1.5 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-muted)]"
                                        >
                                          Paused
                                        </span>
                                      )}
                                      {!isAuto && status === 'invalid' && (
                                        <span
                                          data-testid={`model-status-pill-${model.id}`}
                                          className="text-[10px] font-medium px-1.5 py-0.5 rounded-md border border-[var(--danger)]/30 bg-[var(--danger)]/10 text-[var(--danger)]"
                                        >
                                          Invalid
                                        </span>
                                      )}
                                      {!isAuto && status === 'needs_key' && (
                                        <span
                                          data-testid={`model-status-pill-${model.id}`}
                                          className="text-[10px] font-medium px-1.5 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)]"
                                        >
                                          Needs Key
                                        </span>
                                      )}
                                      {canMuteInvalid && (
                                        <button
                                          type="button"
                                          data-testid={`mute-invalid-model-${model.id}`}
                                          aria-label={`Mute or remove ${getModelDisplayName(model)}`}
                                          title="Mute or remove invalid model"
                                          onClick={(e) => void handleMuteOrRemoveInvalid(e, model)}
                                          className="p-1 rounded-md text-[var(--danger)] hover:bg-[var(--bg-l3)] transition-colors"
                                        >
                                          <Trash2 className="w-3 h-3" />
                                        </button>
                                      )}
                                      <ComboboxItemIndicator>
                                        <Check className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                                      </ComboboxItemIndicator>
                                    </span>
                                  </div>
                                  <p className="text-xs mt-0.5 leading-snug truncate text-[var(--text-secondary)]">
                                    {isAuto
                                      ? 'Mode-aware routing across configured providers'
                                      : `Provider: ${providerBadge}`}
                                  </p>
                                </div>
                              </ComboboxItem>
                            );
                          })}
                        </ComboboxGroup>
                      ))
                    )}
                  </ComboboxList>
                </ComboboxRoot>
              </PopoverPopup>
            </PopoverPositioner>
          </PopoverPortal>
        </PopoverRoot>

        {escalate && (
          <button
            type="button"
            onClick={onToggleEscalate}
            className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium border border-[var(--warning)] bg-[var(--bg-l2)] text-[var(--warning)] transition-colors"
            title="Heavy / Deep Reasoning active — click to turn off"
            aria-pressed={escalate}
          >
            <Flame className="w-3 h-3" />
            <span>Heavy</span>
          </button>
        )}

        {(incognito || activeConversation?.incognito) && (
          <span
            data-testid="header-incognito-badge"
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)]"
            title="Incognito chat — zero memory reads or writes"
          >
            <EyeOff className="w-3 h-3" />
            <span>Incognito</span>
          </span>
        )}

        {currentNotebook && (
          <button
            type="button"
            onClick={() => onEditNotebook(currentNotebook)}
            className="hidden md:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--accent-text)] hover:bg-[var(--bg-l3)] transition-colors"
            title="Active Notebook — click to edit instructions"
          >
            <BookMarked className="w-3 h-3" />
            <span className="max-w-[140px] truncate">{currentNotebook.name}</span>
          </button>
        )}
      </div>

      {/* Right: Calm, Uncluttered Actions */}
      <div className="flex items-center gap-1 shrink-0">
        {!routerOnline && (
          <span
            role="status"
            className="inline-flex items-center gap-1.5 px-2 py-1 rounded-lg text-[11px] font-medium border border-[var(--warning)] bg-[var(--bg-l2)] text-[var(--warning)] me-1"
            title="Model Router is offline"
          >
            <span className="w-1.5 h-1.5 rounded-full bg-[var(--warning)]" />
            <span className="hidden sm:inline">Router Offline</span>
          </span>
        )}

        {onOpenBrowser && (
          <button
            type="button"
            data-testid="header-open-browser-btn"
            onClick={onOpenBrowser}
            title="Open live embedded browser"
            aria-label="Open Browser"
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)]"
          >
            <Globe className="w-3.5 h-3.5 text-[var(--accent-text)]" aria-hidden="true" />
            <span className="hidden lg:inline">Open Browser</span>
          </button>
        )}

        {/* Voice & Speed Popover (Base UI Popover) */}
        {(onSelectTTSVoice || onSelectTTSRate) && (
          <PopoverRoot
            modal={false}
            open={voiceMenuOpen}
            onOpenChange={(next) => {
              setVoiceMenuOpen(next);
              if (next) onOpenTTSMenu?.();
            }}
          >
            <PopoverTrigger
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] data-[popup-open]:bg-[var(--bg-l2)] data-[popup-open]:text-[var(--text-primary)]"
              title="Voice & Speed settings"
              aria-label="Voice & Speed settings"
            >
              <Volume2 className="w-3.5 h-3.5 text-[var(--accent-text)] rtl:-scale-x-100" />
              <span className="hidden lg:inline">Voice</span>
            </PopoverTrigger>

            <PopoverPortal>
              <PopoverPositioner align="end" side="bottom">
                <PopoverPopup
                  role="dialog"
                  aria-label="Voice and speed settings"
                  className="w-72 space-y-3"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2 px-2 py-1">
                      <span className="text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                        Voice
                      </span>
                      {ttsModelsReady && (
                        <span className="text-[10px] font-medium px-1.5 py-0.5 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-l3)] text-[var(--text-secondary)] truncate">
                          {ttsModelsReady.kokoro || ttsModelsReady.piper_fa
                            ? 'Offline Neural Ready'
                            : ttsProvider === 'edge'
                            ? 'Online Neural (Edge)'
                            : 'Browser Fallback — models not downloaded'}
                        </span>
                      )}
                    </div>
                    {ttsActiveEngine === 'browser' &&
                      ttsVoice !== 'browser' &&
                      ttsModelsReady &&
                      (ttsModelsReady.kokoro || ttsModelsReady.piper_fa) && (
                        <div className="mx-2 mb-1.5 px-2 py-1 rounded-lg border border-[var(--warning)] bg-[var(--bg-l3)] text-[var(--warning)] text-[11px]">
                          Used browser fallback
                        </div>
                      )}
                    <div className="max-h-64 overflow-y-auto opensolen-scrollbar space-y-0.5">
                      <button
                        type="button"
                        onClick={() => onSelectTTSVoice?.('auto')}
                        className={`w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl text-start text-xs transition-colors ${
                          ttsVoice === 'auto'
                            ? 'bg-[var(--accent-tint)] text-[var(--text-primary)]'
                            : 'hover:bg-[var(--bg-l3)] text-[var(--text-secondary)]'
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="font-medium truncate text-[var(--text-primary)]">
                            Auto (Smart EN/FA)
                          </div>
                          <div className="text-[11px] truncate text-[var(--text-secondary)]">
                            {`${ttsVoices.find((v) => (v.lang || v.language || '').startsWith('en'))?.label || 'Heart'} (EN) · ${ttsVoices.find((v) => (v.lang || v.language || '').startsWith('fa'))?.label || 'Amir'} (FA)`}
                          </div>
                        </div>
                        {ttsVoice === 'auto' && (
                          <Check className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                        )}
                      </button>

                      {ttsVoices.map((v) => {
                        const active = ttsVoice === v.id;
                        const unavailable = v.available === false;
                        const langTag = (v.lang || v.language || '').slice(0, 2).toUpperCase();
                        const badgeText = [langTag, v.engine].filter(Boolean).join(' · ');
                        return (
                          <button
                            key={v.id}
                            type="button"
                            onClick={() => onSelectTTSVoice?.(v.id)}
                            className={`w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl text-start text-xs transition-colors ${
                              active
                                ? 'bg-[var(--accent-tint)] text-[var(--text-primary)]'
                                : 'hover:bg-[var(--bg-l3)] text-[var(--text-secondary)]'
                            }`}
                          >
                            <div className="min-w-0 flex-1">
                              <div className="flex items-center gap-1.5 min-w-0">
                                <span
                                  className={`font-medium truncate ${
                                    unavailable
                                      ? 'text-[var(--text-muted)]'
                                      : 'text-[var(--text-primary)]'
                                  }`}
                                >
                                  {v.label}
                                </span>
                                {badgeText && (
                                  <span className="text-[9px] tracking-wide px-1 py-0.2 rounded shrink-0 bg-[var(--bg-l3)] text-[var(--text-muted)]">
                                    {badgeText}
                                  </span>
                                )}
                                {unavailable && (
                                  <span className="text-[9px] px-1 py-0.2 rounded shrink-0 bg-[var(--bg-l3)] text-[var(--warning)]">
                                    Not downloaded
                                  </span>
                                )}
                              </div>
                              <div className="text-[11px] truncate text-[var(--text-secondary)]">
                                {v.description}
                              </div>
                            </div>
                            {active && (
                              <Check className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                            )}
                          </button>
                        );
                      })}

                      <button
                        type="button"
                        onClick={() => onSelectTTSVoice?.('browser')}
                        className={`w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl text-start text-xs transition-colors ${
                          ttsVoice === 'browser'
                            ? 'bg-[var(--accent-tint)] text-[var(--text-primary)]'
                            : 'hover:bg-[var(--bg-l3)] text-[var(--text-secondary)]'
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="font-medium truncate text-[var(--text-primary)]">
                            Browser (Offline)
                          </div>
                          <div className="text-[11px] truncate text-[var(--text-secondary)]">
                            Local device speech synthesis
                          </div>
                        </div>
                        {ttsVoice === 'browser' && (
                          <Check className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                        )}
                      </button>
                    </div>
                  </div>

                  <div className="pt-2 border-t border-[var(--border-subtle)]">
                    <div className="px-2 pb-1.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                      Speed
                    </div>
                    <div className="grid grid-cols-5 gap-1">
                      {TTS_SPEED_PRESETS.map((preset) => {
                        const active = Math.abs(ttsRate - preset) < 0.01;
                        const label = `${preset}x`;
                        return (
                          <button
                            key={preset}
                            type="button"
                            onClick={() => onSelectTTSRate?.(preset)}
                            className={`px-1.5 py-1 rounded-lg text-[11px] font-medium tabular-nums transition-colors ${
                              active
                                ? 'bg-[var(--accent-fill)] text-[var(--accent-fill-text)] shadow-sm'
                                : 'bg-[var(--bg-l3)] hover:border-[var(--border-interactive)] text-[var(--text-secondary)]'
                            }`}
                            aria-pressed={active}
                          >
                            {label}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                </PopoverPopup>
              </PopoverPositioner>
            </PopoverPortal>
          </PopoverRoot>
        )}

        {/* Export Menu (Base UI Menu) */}
        <MenuRoot modal={false}>
          <MenuTrigger
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] data-[popup-open]:bg-[var(--bg-l2)] data-[popup-open]:text-[var(--text-primary)]"
            title="Export chat or notebook as Markdown or PDF"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Export</span>
          </MenuTrigger>

          <MenuPortal>
            <MenuPositioner align="end" side="bottom">
              <MenuPopup className="w-56">
                <MenuGroup>
                  <MenuGroupLabel>Current Chat</MenuGroupLabel>
                  <MenuItem
                    disabled={!activeConversation}
                    onClick={() => onExportChat('md')}
                  >
                    <FileCode2 className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                    <span>Export Chat (.md)</span>
                  </MenuItem>
                  <MenuItem
                    disabled={!activeConversation}
                    onClick={() => onExportChat('pdf')}
                  >
                    <FileText className="w-3.5 h-3.5 text-[var(--danger)]" />
                    <span>Export Chat (.pdf)</span>
                  </MenuItem>
                </MenuGroup>

                {currentNotebook && (
                  <>
                    <MenuSeparator />
                    <MenuGroup>
                      <MenuGroupLabel className="truncate">
                        Notebook: {currentNotebook.name}
                      </MenuGroupLabel>
                      <MenuItem
                        onClick={() => onExportNotebook(currentNotebook.id, 'md')}
                      >
                        <FileCode2 className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                        <span>Export Notebook (.md)</span>
                      </MenuItem>
                      <MenuItem
                        onClick={() => onExportNotebook(currentNotebook.id, 'pdf')}
                      >
                        <FileText className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                        <span>Export Notebook (.pdf)</span>
                      </MenuItem>
                    </MenuGroup>
                  </>
                )}
              </MenuPopup>
            </MenuPositioner>
          </MenuPortal>
        </MenuRoot>

        {/* Overflow More Menu (Secondary Actions) */}
        <MenuRoot modal={false}>
          <MenuTrigger
            aria-label="More chat actions"
            title="More chat actions"
            className="flex items-center justify-center w-8 h-8 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] data-[popup-open]:bg-[var(--bg-l2)] data-[popup-open]:text-[var(--text-primary)] transition-colors"
          >
            <MoreHorizontal className="w-4 h-4" />
          </MenuTrigger>

          <MenuPortal>
            <MenuPositioner align="end" side="bottom">
              <MenuPopup className="w-60">
                <MenuGroup>
                  <MenuGroupLabel>Chat Options</MenuGroupLabel>
                  <MenuItem onClick={onToggleEscalate} className="justify-between">
                    <span className="inline-flex items-center gap-2">
                      <Flame className="w-3.5 h-3.5 text-[var(--warning)]" />
                      <span>Heavy / Deep Reasoning</span>
                    </span>
                    {escalate && <Check className="w-3.5 h-3.5 text-[var(--accent-text)]" />}
                  </MenuItem>

                  {hasSavedMessages && onExtractMemory && (
                    <MenuItem onClick={onExtractMemory}>
                      <BookmarkPlus className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                      <span>Extract Memory</span>
                    </MenuItem>
                  )}

                  <MenuItem onClick={onOpenCommandPalette}>
                    <Search className="w-3.5 h-3.5 text-[var(--text-muted)]" />
                    <span>Command Palette (Ctrl+K)</span>
                  </MenuItem>

                  <MenuSeparator />

                  <MenuItem onClick={onNewChat}>
                    <Plus className="w-3.5 h-3.5 text-[var(--accent-text)]" />
                    <span>New Chat (Ctrl+N)</span>
                  </MenuItem>
                </MenuGroup>
              </MenuPopup>
            </MenuPositioner>
          </MenuPortal>
        </MenuRoot>
      </div>
    </header>
  );
};
