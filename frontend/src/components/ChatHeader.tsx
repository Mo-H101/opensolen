import React, { useMemo, useState } from 'react';
import {
  BookMarked,
  BookmarkPlus,
  Check,
  ChevronDown,
  Command,
  Download,
  FileCode2,
  FileText,
  Flame,
  Menu,
  PanelLeftOpen,
  Plus,
  Search,
  Sparkles,
  Volume2,
  X,
  Zap,
} from 'lucide-react';
import { ModelItem, NotebookSummary, TTSModelsReady, TTSVoiceOption } from '../api/opensolen';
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
  models: ModelItem[];
  selectedModelId: string;
  onSelectModel: (id: string) => void;
  escalate: boolean;
  onToggleEscalate: () => void;
  activeConversation: UIConversation | null;
  currentNotebook: NotebookSummary | null;
  onEditNotebook: (nb: NotebookSummary) => void;
  onExportChat: (format: 'md' | 'pdf') => void;
  onExportNotebook: (notebookId: number, format: 'md' | 'pdf') => void;
  onExtractMemory?: () => void;
  onOpenCommandPalette: () => void;
  onNewChat: () => void;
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

interface ModelGroup {
  provider: string;
  items: ModelItem[];
}

export const ChatHeader: React.FC<ChatHeaderProps> = ({
  isDark,
  sidebarOpen,
  onOpenSidebar,
  onOpenMobileDrawer,
  models,
  selectedModelId,
  onSelectModel,
  escalate,
  onToggleEscalate,
  activeConversation,
  currentNotebook,
  onEditNotebook,
  onExportChat,
  onExportNotebook,
  onExtractMemory,
  onOpenCommandPalette,
  onNewChat,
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
  const [voiceMenuOpen, setVoiceMenuOpen] = useState(false);

  const selectedModelDisplay =
    selectedModelId === 'auto' ? 'Auto Router' : selectedModelId;

  const filteredModels = useMemo(() => {
    const q = modelSearchQuery.trim().toLowerCase();
    if (!q) return models;
    return models.filter(
      (m) =>
        m.id.toLowerCase().includes(q) ||
        m.owned_by.toLowerCase().includes(q) ||
        (m.id === 'auto' && 'auto router freellmapi'.includes(q))
    );
  }, [models, modelSearchQuery]);

  const groupedModels = useMemo<ModelGroup[]>(() => {
    const groups = new Map<string, ModelItem[]>();
    for (const model of filteredModels) {
      const key = model.id === 'auto' ? 'Auto Routing' : model.owned_by || 'Other';
      const existing = groups.get(key);
      if (existing) {
        existing.push(model);
      } else {
        groups.set(key, [model]);
      }
    }
    return Array.from(groups.entries()).map(([provider, items]) => ({
      provider,
      items,
    }));
  }, [filteredModels]);

  return (
    <header
      className={`relative z-20 flex items-center justify-between px-2.5 sm:px-6 min-h-14 pt-safe border-b backdrop-blur-md gap-1.5 sm:gap-2 ${
        isDark
          ? 'bg-[#09090B]/80 border-white/[0.06]'
          : 'bg-[#FAF9F7]/85 border-slate-200/70'
      }`}
    >
      <div className="flex items-center gap-1.5 sm:gap-2 min-w-0">
        {!sidebarOpen && (
          <button
            onClick={onOpenSidebar}
            className={`hidden md:flex p-1.5 rounded-lg transition-colors ${
              isDark
                ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                : 'text-slate-500 hover:text-slate-900 hover:bg-slate-900/[0.05]'
            }`}
            aria-label="Open sidebar"
          >
            <PanelLeftOpen className="w-4 h-4 rtl:-scale-x-100" />
          </button>
        )}

        <button
          type="button"
          onClick={onOpenMobileDrawer}
          className={`md:hidden flex items-center justify-center min-w-[40px] min-h-[40px] rounded-xl transition-colors shrink-0 ${
            isDark
              ? 'text-zinc-300 hover:text-white hover:bg-white/[0.06]'
              : 'text-slate-600 hover:text-slate-900 hover:bg-slate-900/[0.05]'
          }`}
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
            className="flex items-center gap-1.5 sm:gap-2 px-2.5 sm:px-3 py-1.5 rounded-xl text-xs sm:text-sm font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] text-[var(--text-primary)] transition-all max-w-[165px] sm:max-w-[260px]"
          >
            <span
              className="w-1.5 h-1.5 rounded-full bg-[var(--success)] shrink-0"
              aria-hidden="true"
            />
            <Sparkles className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
            <span className="truncate">{selectedModelDisplay}</span>
            {selectedModelId === 'auto' && (
              <span className="hidden lg:inline text-[11px] px-1.5 py-0.5 rounded-md shrink-0 bg-[var(--bg-l3)] text-[var(--text-secondary)]">
                FreeLLMAPI
              </span>
            )}
            <ChevronDown className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0" />
          </PopoverTrigger>

          <PopoverPortal>
            <PopoverPositioner align="start" side="bottom">
              <PopoverPopup className="w-80 sm:w-96 p-0 overflow-hidden">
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
                  <div className="p-2 border-b border-[var(--border-subtle)]">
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
                  </div>

                  <ComboboxList>
                    {groupedModels.length === 0 ? (
                      <ComboboxEmpty>
                        No models match &ldquo;{modelSearchQuery}&rdquo;
                      </ComboboxEmpty>
                    ) : (
                      groupedModels.map((group) => (
                        <ComboboxGroup key={group.provider}>
                          <ComboboxGroupLabel>{group.provider}</ComboboxGroupLabel>
                          {group.items.map((model) => {
                            const isAuto = model.id === 'auto';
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
                                      {isAuto ? 'Auto Router (mode-aware)' : model.id}
                                    </span>
                                    <ComboboxItemIndicator>
                                      <Check className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                                    </ComboboxItemIndicator>
                                  </div>
                                  <p className="text-xs mt-0.5 leading-snug truncate text-[var(--text-secondary)]">
                                    {isAuto
                                      ? 'Mode-aware routing across FreeLLMAPI providers'
                                      : `Provider: ${model.owned_by}`}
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

        {/* Heavy / Escalate Tier Toggle */}
        <button
          type="button"
          onClick={onToggleEscalate}
          className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl text-xs font-medium border transition-all shrink-0 ${
            escalate
              ? isDark
                ? 'bg-amber-500/15 border-amber-500/40 text-amber-300 shadow-[0_0_12px_rgba(245,158,11,0.15)]'
                : 'bg-amber-50 border-amber-300 text-amber-800 shadow-sm'
              : isDark
              ? 'bg-white/[0.03] hover:bg-white/[0.07] border-white/[0.08] text-zinc-400 hover:text-zinc-200'
              : 'bg-white hover:bg-slate-50 border-slate-200 text-slate-600 hover:text-slate-900'
          }`}
          title={
            escalate
              ? 'Heavy / Escalate ON — routing to high-capability tier (manual model still overrides if pinned)'
              : 'Toggle Heavy / Escalate to route to high-capability models on demand'
          }
          aria-pressed={escalate}
        >
          <Flame className={`w-3.5 h-3.5 ${escalate ? 'text-amber-400' : 'opacity-65'}`} />
          <span className="hidden sm:inline">Heavy</span>
        </button>

        {currentNotebook && (
          <button
            type="button"
            onClick={() => onEditNotebook(currentNotebook)}
            className={`hidden md:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs font-medium border transition-colors ${
              isDark
                ? 'bg-indigo-500/10 border-indigo-500/25 text-indigo-300 hover:bg-indigo-500/15'
                : 'bg-indigo-50 border-indigo-200 text-indigo-700 hover:bg-indigo-100'
            }`}
            title="Active Notebook — click to edit instructions"
          >
            <BookMarked className="w-3 h-3" />
            <span className="max-w-[140px] truncate">{currentNotebook.name}</span>
          </button>
        )}
      </div>

      {/* Right Header Actions */}
      <div className="flex items-center gap-1.5 shrink-0">
        {/* Command Palette Trigger */}
        <button
          type="button"
          onClick={onOpenCommandPalette}
          className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
            isDark
              ? 'bg-white/[0.03] border-white/[0.07] text-zinc-400 hover:text-white hover:bg-white/[0.07]'
              : 'bg-white border-slate-200 text-slate-600 hover:text-slate-900 hover:bg-slate-50'
          }`}
          title="Open Command Palette & Full-Text Search (Ctrl+K)"
        >
          <Search className="w-3.5 h-3.5" />
          <span className="hidden lg:inline">Search</span>
          <kbd
            className={`hidden sm:inline-flex items-center gap-0.5 text-[10px] font-mono px-1 py-0.2 rounded ${
              isDark ? 'bg-white/[0.06] text-zinc-400' : 'bg-slate-100 text-slate-500'
            }`}
          >
            <Command className="w-2.5 h-2.5" />K
          </kbd>
        </button>

        {/* One-Click Memory Extraction Button */}
        {onExtractMemory && (
          <button
            type="button"
            disabled={!activeConversation || activeConversation.id.startsWith('temp-')}
            onClick={onExtractMemory}
            className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
              isDark
                ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                : 'text-slate-600 hover:text-slate-900 hover:bg-slate-900/[0.05]'
            }`}
            title="Extract durable facts from this chat to Basic Memory"
          >
            <BookmarkPlus className="w-3.5 h-3.5 text-sky-400" />
            <span className="hidden xl:inline">Extract Memory</span>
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
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] data-[popup-open]:bg-[var(--bg-l3)] data-[popup-open]:text-[var(--text-primary)]"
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
            className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] data-[popup-open]:bg-[var(--bg-l3)] data-[popup-open]:text-[var(--text-primary)]"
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

        <button
          onClick={onNewChat}
          className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition-colors ${
            isDark
              ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
              : 'text-slate-600 hover:text-slate-900 hover:bg-slate-900/[0.05]'
          }`}
          title="Start new chat"
        >
          <Plus className="w-3.5 h-3.5" />
          <span className="hidden sm:inline">New</span>
        </button>
      </div>
    </header>
  );
};
