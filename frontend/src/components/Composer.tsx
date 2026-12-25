import React, { useCallback, useRef, useState } from 'react';
import { BRAND } from '../config/brand';
import {
  Bot,
  Brain,
  Check,
  ChevronDown,
  EyeOff,
  FileText,
  Flame,
  FolderOpen,
  Globe,
  Image as ImageIcon,
  Loader2,
  Mic,
  MicOff,
  Paperclip,
  Plus,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Upload,
  UserCheck,
  X,
} from 'lucide-react';
import {
  AssistantProfile,
  ImageAttachment,
  KnowledgeSource,
  ModelItem,
  NotebookSummary,
  PersonaItem,
  resolveApiUrl,
} from '../api/opensolen';
import {
  MenuItem,
  MenuPopup,
  MenuPortal,
  MenuPositioner,
  MenuRoot,
  MenuTrigger,
} from './ui/Menu';
import {
  PopoverPopup,
  PopoverPortal,
  PopoverPositioner,
  PopoverRoot,
  PopoverTrigger,
} from './ui/Popover';
import { useVoiceInput } from '../hooks/useVoiceInput';

const ALLOWED_IMAGE_MIME_TYPES = new Set([
  'image/png',
  'image/jpeg',
  'image/webp',
  'image/gif',
]);

function getFolderBasename(folderPath?: string): string {
  const cleaned = (folderPath || '').trim().replace(/[\\/]+$/, '');
  if (!cleaned) return 'Folder';
  const parts = cleaned.split(/[\\/]/).filter(Boolean);
  return parts[parts.length - 1] || cleaned;
}

export type ComposerSurfaceMode = 'chat' | 'task';

interface ComposerProps {
  isDark: boolean;
  input: string;
  onInputChange: (val: string) => void;
  textareaRef: React.RefObject<HTMLTextAreaElement>;
  isGenerating: boolean;
  uploadingKnowledge: boolean;
  agentMode: boolean;
  onToggleAgentMode: () => void;
  webSearch?: boolean;
  onToggleWebSearch?: () => void;
  deepResearch?: boolean;
  onToggleDeepResearch?: () => void;
  deepThink: boolean;
  onToggleDeepThink: () => void;
  escalate: boolean;
  onToggleEscalate: () => void;
  searchAllDocs: boolean;
  onToggleSearchAllDocs: () => void;
  attachedSourceIds: string[];
  knowledgeSources: KnowledgeSource[];
  currentNotebook: NotebookSummary | null;
  currentNotebookSources: KnowledgeSource[];
  ttlDays: number;
  assistants: AssistantProfile[];
  selectedAssistant: string;
  onSelectAssistant: (id: string) => void;
  onToggleAttachSource: (sourceId: string) => void;
  onUploadKnowledgeFiles: (files: FileList | File[]) => void;
  onRefreshKnowledgeSources: () => void;
  onOpenKnowledgeDrawer: () => void;
  pendingImages?: ImageAttachment[];
  uploadingImages?: boolean;
  onUploadImages?: (files: File[]) => void;
  onRemoveImage?: (fileId: string) => void;
  models?: ModelItem[];
  selectedModelId?: string;
  onSelectModel?: (id: string) => void;
  centered?: boolean;
  composerMode?: ComposerSurfaceMode;
  onChangeComposerMode?: (mode: ComposerSurfaceMode) => void;
  workspaceDir?: string;
  recentWorkspaceFolders?: string[];
  onSelectWorkspaceFolder?: (folderPath: string) => void | Promise<void>;
  onPickNativeWorkspaceFolder?: () => Promise<boolean>;
  savingWorkspaceFolder?: boolean;
  onSend: () => void;
  onStop: () => void;
  // M4.2: Live Starter Personas, Composer Footer Pill & Simplify Chat Controls
  personas?: PersonaItem[];
  onOpenPersonasSettings?: () => void;
  simplifyChatControls?: boolean;
  contextFillPct?: number;
  lastTurnTokens?: number | null;
  routerCooldownLabel?: string | null;
  incognito?: boolean;
  incognitoLocked?: boolean;
  onToggleIncognito?: () => void;
}

export const Composer: React.FC<ComposerProps> = ({
  isDark,
  input,
  onInputChange,
  textareaRef,
  isGenerating,
  uploadingKnowledge,
  agentMode,
  onToggleAgentMode,
  webSearch = false,
  onToggleWebSearch,
  deepResearch = false,
  onToggleDeepResearch,
  deepThink,
  onToggleDeepThink,
  escalate,
  onToggleEscalate,
  searchAllDocs,
  onToggleSearchAllDocs,
  attachedSourceIds,
  knowledgeSources,
  currentNotebook,
  currentNotebookSources,
  ttlDays,
  assistants,
  selectedAssistant,
  onSelectAssistant,
  onToggleAttachSource,
  onUploadKnowledgeFiles,
  onRefreshKnowledgeSources,
  onOpenKnowledgeDrawer,
  pendingImages = [],
  uploadingImages = false,
  onUploadImages,
  onRemoveImage,
  selectedModelId,
  centered = false,
  composerMode = 'chat',
  onChangeComposerMode,
  workspaceDir = '',
  recentWorkspaceFolders = [],
  onSelectWorkspaceFolder,
  onPickNativeWorkspaceFolder,
  savingWorkspaceFolder = false,
  onSend,
  onStop,
  personas = [],
  onOpenPersonasSettings,
  simplifyChatControls = false,
  contextFillPct = 0,
  lastTurnTokens = null,
  routerCooldownLabel = null,
  incognito = false,
  incognitoLocked = false,
  onToggleIncognito,
}) => {
  const [isDraggingFiles, setIsDraggingFiles] = useState(false);
  const [docsMenuOpen, setDocsMenuOpen] = useState(false);
  const [docsMenuQuery, setDocsMenuQuery] = useState('');
  const [modeMenuOpen, setModeMenuOpen] = useState(false);
  const [folderMenuOpen, setFolderMenuOpen] = useState(false);
  const [folderQuery, setFolderQuery] = useState('');
  const [showManualFolderInput, setShowManualFolderInput] = useState(false);
  const [manualFolderDraft, setManualFolderDraft] = useState('');
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const imageInputRef = useRef<HTMLInputElement | null>(null);
  const inputRef = useRef(input);
  inputRef.current = input;

  const handleVoiceTranscript = useCallback(
    (transcript: string) => {
      const current = inputRef.current;
      const sep = current.trim().length > 0 && !current.endsWith(' ') ? ' ' : '';
      onInputChange(`${current}${sep}${transcript}`);
    },
    [onInputChange]
  );

  const {
    isSupported: voiceSupported,
    isListening,
    interimTranscript,
    toggleListening,
    stopListening,
  } = useVoiceInput({ onTranscript: handleVoiceTranscript });

  const handleFileAttach = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files && files.length > 0) {
      onUploadKnowledgeFiles(files);
    }
    e.target.value = '';
  };

  const handleImageAttach = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files && files.length > 0 && onUploadImages) {
      onUploadImages(Array.from(files));
    }
    e.target.value = '';
  };

  const handleTextareaPaste = (e: React.ClipboardEvent<HTMLTextAreaElement>) => {
    if (!onUploadImages) return;
    const items = e.clipboardData?.items;
    if (!items || items.length === 0) return;
    const pastedImages: File[] = [];
    for (let i = 0; i < items.length; i += 1) {
      const item = items[i];
      if (item.kind === 'file' && ALLOWED_IMAGE_MIME_TYPES.has(item.type)) {
        const file = item.getAsFile();
        if (file) {
          pastedImages.push(file);
        }
      }
    }
    if (pastedImages.length > 0) {
      e.preventDefault();
      onUploadImages(pastedImages);
    }
  };

  const handleComposerDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    if (e.dataTransfer.types.includes('Files')) {
      setIsDraggingFiles(true);
    }
  };

  const handleComposerDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
      setIsDraggingFiles(false);
    }
  };

  const handleComposerDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDraggingFiles(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const allFiles = Array.from(e.dataTransfer.files);
      const imageFiles = allFiles.filter((f) => ALLOWED_IMAGE_MIME_TYPES.has(f.type));
      const docFiles = allFiles.filter((f) => !ALLOWED_IMAGE_MIME_TYPES.has(f.type));
      if (imageFiles.length > 0 && onUploadImages) {
        onUploadImages(imageFiles);
      }
      if (docFiles.length > 0) {
        onUploadKnowledgeFiles(docFiles);
      }
    }
  };

  const handleSendClick = () => {
    if (isListening) {
      stopListening();
    }
    onSend();
  };

  const canSend = Boolean(
    (input.trim() || pendingImages.length > 0 || attachedSourceIds.length > 0) &&
      !uploadingKnowledge &&
      !uploadingImages
  );

  const CORE_MODE_IDS = new Set(['auto', 'general', 'coding', 'research', 'tutor']);
  const activeCustomPersona =
    !CORE_MODE_IDS.has(selectedAssistant)
      ? personas.find((p) => p.id === selectedAssistant) || null
      : null;
  const activeModeName = agentMode
    ? 'Agent'
    : assistants.find((a) => a.id === selectedAssistant && CORE_MODE_IDS.has(a.id))?.name || 'Auto';

  const showAgentChip = agentMode && composerMode !== 'task';

  const showBadges =
    attachedSourceIds.length > 0 ||
    searchAllDocs ||
    webSearch ||
    deepThink ||
    showAgentChip ||
    deepResearch ||
    escalate ||
    incognito ||
    Boolean(activeCustomPersona) ||
    uploadingKnowledge ||
    uploadingImages ||
    isListening ||
    currentNotebookSources.length > 0;

  const docsQ = docsMenuQuery.trim().toLowerCase();
  const filteredDocs = docsQ
    ? knowledgeSources.filter((d) =>
        d.display_name.toLowerCase().includes(docsQ)
      )
    : knowledgeSources;

  const normalizedFolders = React.useMemo(() => {
    const seen = new Set<string>();
    const list: string[] = [];
    const candidates = [workspaceDir, ...recentWorkspaceFolders];
    for (const raw of candidates) {
      const trimmed = (raw || '').trim();
      if (!trimmed) continue;
      const key = trimmed.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      list.push(trimmed);
    }
    return list;
  }, [workspaceDir, recentWorkspaceFolders]);

  const folderQ = folderQuery.trim().toLowerCase();
  const filteredFolders = folderQ
    ? normalizedFolders.filter(
        (f) =>
          f.toLowerCase().includes(folderQ) ||
          getFolderBasename(f).toLowerCase().includes(folderQ)
      )
    : normalizedFolders;
  const activeFolderLabel = getFolderBasename(workspaceDir);

  const activeModelLabel =
    !selectedModelId || selectedModelId === 'auto' ? 'Auto' : selectedModelId;

  return (
    <div className={centered ? 'w-full' : 'px-3 sm:px-6 pt-1 opensolen-composer-safe'}>
      <div className="opensolen-prose-column">
        <div
          onDragOver={handleComposerDragOver}
          onDragLeave={handleComposerDragLeave}
          onDrop={handleComposerDrop}
          className={`composer-shell relative rounded-2xl border ${
            isDark
              ? 'shadow-[0_8px_30px_rgba(0,0,0,0.24)]'
              : 'shadow-[0_6px_24px_rgba(24,23,21,0.08)]'
          } ${
            isDraggingFiles
              ? 'border-[var(--accent-fill)] ring-2 ring-[var(--focus-ring)]'
              : ''
          }`}
        >
          {isDraggingFiles && (
            <div
              className={`absolute inset-0 z-20 rounded-2xl flex items-center justify-center gap-2.5 backdrop-blur-md border-2 border-dashed border-indigo-400 ${
                isDark
                  ? 'bg-[#121216]/90 text-indigo-200'
                  : 'bg-indigo-50/90 text-indigo-700'
              }`}
            >
              <Upload className="w-5 h-5 animate-bounce" />
              <span className="text-sm font-medium">
                Drop images, PDF, Markdown, or text files
              </span>
            </div>
          )}

          {showBadges && (
            <div className="px-3.5 pt-3 flex flex-wrap items-center gap-1.5">
              {currentNotebook && currentNotebookSources.length > 0 && (
                <div
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-300'
                      : 'bg-emerald-50 border-emerald-200 text-emerald-700'
                  }`}
                  title="Permanent Notebook documents are automatically searched on every message"
                >
                  <ShieldCheck className="w-3 h-3" />
                  <span>
                    {currentNotebook.name} · {currentNotebookSources.length} permanent{' '}
                    {currentNotebookSources.length === 1 ? 'doc' : 'docs'}
                  </span>
                </div>
              )}

              {uploadingKnowledge && (
                <div
                  data-testid="composer-file-reading-chip"
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-sky-500/10 border-sky-500/30 text-sky-300'
                      : 'bg-sky-50 border-sky-200 text-sky-700'
                  }`}
                >
                  <Loader2 className="w-3 h-3 animate-spin" />
                  <span>Reading…</span>
                </div>
              )}

              {uploadingImages && (
                <div
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-indigo-500/10 border-indigo-500/30 text-indigo-300'
                      : 'bg-indigo-50 border-indigo-200 text-indigo-700'
                  }`}
                >
                  <Loader2 className="w-3 h-3 animate-spin" />
                  <span>Uploading image...</span>
                </div>
              )}

              {isListening && (
                <div
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-rose-500/15 border-rose-500/35 text-rose-300'
                      : 'bg-rose-50 border-rose-200 text-rose-700'
                  }`}
                >
                  <span className="w-2 h-2 rounded-full bg-rose-500 animate-pulse" />
                  <span>
                    {interimTranscript ? `Listening: ${interimTranscript}` : 'Listening...'}
                  </span>
                </div>
              )}

              {incognito && (
                <div
                  data-testid="composer-incognito-chip"
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-zinc-500/15 border-zinc-400/35 text-zinc-200'
                      : 'bg-slate-100 border-slate-300 text-slate-800'
                  }`}
                  title={incognitoLocked ? 'Incognito chat (locked after first message)' : 'Incognito: zero memory reads or writes'}
                >
                  <EyeOff className="w-3 h-3" />
                  <span>Incognito</span>
                  {onToggleIncognito && !incognitoLocked && (
                    <button
                      type="button"
                      onClick={onToggleIncognito}
                      className="ms-0.5 opacity-60 hover:opacity-100"
                      aria-label="Disable Incognito Mode"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  )}
                </div>
              )}

              {showAgentChip && (
                <div
                  data-testid="composer-agent-chip"
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-sky-500/15 border-sky-500/35 text-sky-300'
                      : 'bg-sky-50 border-sky-200 text-sky-700'
                  }`}
                  title="Agent Mode: up to 25 tool rounds with live plan & checklist"
                >
                  <Bot className="w-3 h-3" />
                  <span>Agent</span>
                  <button
                    type="button"
                    onClick={onToggleAgentMode}
                    className="ms-0.5 opacity-60 hover:opacity-100"
                    aria-label="Disable Agent Mode"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              )}

              {webSearch && (
                <div
                  data-testid="composer-web-search-chip"
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-sky-500/15 border-sky-500/35 text-sky-300'
                      : 'bg-sky-50 border-sky-200 text-sky-700'
                  }`}
                  title="Force Web Search: always runs live web search for this turn"
                >
                  <Globe className="w-3 h-3" />
                  <span>Web Search</span>
                  {onToggleWebSearch && (
                    <button
                      type="button"
                      onClick={onToggleWebSearch}
                      className="ms-0.5 opacity-60 hover:opacity-100"
                      aria-label="Disable Web Search"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  )}
                </div>
              )}

              {deepResearch && (
                <div
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-emerald-500/15 border-emerald-500/35 text-emerald-300'
                      : 'bg-emerald-50 border-emerald-200 text-emerald-700'
                  }`}
                  title="Deep Research Mode: parallel multi-query search & cited Markdown report"
                >
                  <Search className="w-3 h-3" />
                  <span>Deep Research</span>
                  {onToggleDeepResearch && (
                    <button
                      type="button"
                      onClick={onToggleDeepResearch}
                      className="ms-0.5 opacity-60 hover:opacity-100"
                      aria-label="Disable Deep Research Mode"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  )}
                </div>
              )}

              {escalate && (
                <div
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-amber-500/15 border-amber-500/35 text-amber-300'
                      : 'bg-amber-50 border-amber-200 text-amber-700'
                  }`}
                  title="Heavy / Escalate: routes to high-capability tier"
                >
                  <Flame className="w-3 h-3" />
                  <span>Heavy</span>
                  <button
                    type="button"
                    onClick={onToggleEscalate}
                    className="ms-0.5 opacity-60 hover:opacity-100"
                    aria-label="Disable Heavy / Escalate"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              )}

              {deepThink && (
                <div
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-purple-500/15 border-purple-500/35 text-purple-300'
                      : 'bg-purple-50 border-purple-200 text-purple-700'
                  }`}
                >
                  <Brain className="w-3 h-3" />
                  <span>Deep Think</span>
                  <button
                    type="button"
                    onClick={onToggleDeepThink}
                    className="ms-0.5 opacity-60 hover:opacity-100"
                    aria-label="Disable Deep Think"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              )}

              {activeCustomPersona && (
                <div
                  data-testid="active-persona-chip"
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-indigo-500/15 border-indigo-500/35 text-indigo-300'
                      : 'bg-indigo-50 border-indigo-200 text-indigo-700'
                  }`}
                >
                  <UserCheck className="w-3 h-3" />
                  <span>Persona: {activeCustomPersona.name}</span>
                  <button
                    type="button"
                    onClick={() => onSelectAssistant('auto')}
                    className="ms-0.5 opacity-60 hover:opacity-100"
                    aria-label={`Clear persona ${activeCustomPersona.name}`}
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              )}

              {searchAllDocs && (
                <div
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs border ${
                    isDark
                      ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                      : 'bg-emerald-50 border-emerald-200 text-emerald-700'
                  }`}
                >
                  <Sparkles className="w-3 h-3" />
                  <span>All indexed docs ({knowledgeSources.length})</span>
                  <button
                    type="button"
                    onClick={onToggleSearchAllDocs}
                    className="ms-0.5 opacity-60 hover:opacity-100"
                    aria-label="Disable search all documents"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              )}

              {attachedSourceIds.map((sid) => {
                const doc = knowledgeSources.find((s) => s.id === sid);
                const label = doc ? doc.display_name : 'Attached document';
                const isPermanent =
                  doc?.retention_policy === 'permanent' || doc?.notebook_id != null;
                return (
                  <div
                    key={sid}
                    data-testid="composer-pending-file-chip"
                    className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl text-xs border ${
                      isDark
                        ? 'bg-white/[0.05] border-white/[0.12] text-zinc-100'
                        : 'bg-slate-100/90 border-slate-200 text-slate-800'
                    }`}
                  >
                    <FileText className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                    <span className="font-medium max-w-[180px] truncate" title={label}>
                      {label}
                    </span>
                    <span
                      className={`inline-flex items-center gap-0.5 text-[10px] px-1.5 py-0.5 rounded-full ${
                        isDark
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : 'bg-emerald-100 text-emerald-700'
                      }`}
                      title={
                        isPermanent
                          ? 'Ready · Permanent document'
                          : `Ready · Auto-cleans after ${ttlDays}d idle`
                      }
                    >
                      {isPermanent ? (
                        <ShieldCheck className="w-2.5 h-2.5" />
                      ) : (
                        <Check className="w-2.5 h-2.5" />
                      )}
                      <span>Ready</span>
                    </span>
                    <button
                      type="button"
                      onClick={() => onToggleAttachSource(sid)}
                      className="ms-0.5 opacity-60 hover:opacity-100"
                      aria-label={`Remove ${label} from draft`}
                      title="Remove from draft"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}

          {pendingImages.length > 0 && (
            <div className="px-3.5 pt-3 flex flex-wrap items-center gap-2">
              {pendingImages.map((img) => (
                <div
                  key={img.file_id}
                  className={`relative group/thumb rounded-xl overflow-hidden border w-16 h-16 shrink-0 ${
                    isDark
                      ? 'border-white/[0.12] bg-[#16161D]'
                      : 'border-slate-200 bg-slate-100'
                  }`}
                >
                  <img
                    src={img.previewUrl || resolveApiUrl(img.url)}
                    alt={img.filename}
                    className="w-full h-full object-cover"
                  />
                  {onRemoveImage && (
                    <button
                      type="button"
                      onClick={() => onRemoveImage(img.file_id)}
                      className="absolute top-1 end-1 w-5 h-5 rounded-full bg-black/75 text-white flex items-center justify-center opacity-90 hover:bg-rose-600 transition-colors"
                      aria-label={`Remove ${img.filename}`}
                      title={`Remove ${img.filename}`}
                    >
                      <X className="w-3 h-3" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* Slash '/' Starter Personas Picker (M4.2) */}
          {input.startsWith('/') && !isGenerating && (() => {
            const slashQuery = input.slice(1).trim().toLowerCase();
            const personaList = personas.length > 0
              ? personas
              : assistants.map((a) => ({
                  id: a.id,
                  name: a.name,
                  description: a.description,
                  system_prompt: '',
                  model: a.model,
                  temperature: a.temperature,
                  icon: 'sparkles',
                  tags: [] as string[],
                }));
            const matches = slashQuery
              ? personaList.filter(
                  (p) =>
                    p.name.toLowerCase().includes(slashQuery) ||
                    p.id.toLowerCase().includes(slashQuery) ||
                    p.description.toLowerCase().includes(slashQuery)
                )
              : personaList;
            return (
              <div
                role="listbox"
                aria-label="Starter personas slash picker"
                data-testid="slash-persona-picker"
                className="mx-3 mt-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] p-1.5 space-y-1 shadow-md max-h-56 overflow-y-auto opensolen-scrollbar"
              >
                <div className="flex items-center justify-between px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                  <span>Starter Personas ({matches.length})</span>
                  {onOpenPersonasSettings && (
                    <button
                      type="button"
                      onClick={onOpenPersonasSettings}
                      className="text-[var(--accent-text)] hover:underline normal-case font-medium"
                    >
                      Manage in Settings
                    </button>
                  )}
                </div>
                {matches.length === 0 ? (
                  <div className="px-2 py-2 text-xs text-[var(--text-secondary)]">
                    No matching personas.
                  </div>
                ) : (
                  matches.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      role="option"
                      aria-selected={p.id === selectedAssistant}
                      onClick={() => {
                        onSelectAssistant(p.id);
                        onInputChange('');
                        textareaRef.current?.focus();
                      }}
                      className={`w-full text-start px-2.5 py-1.5 rounded-lg transition-colors ${
                        p.id === selectedAssistant
                          ? 'bg-[var(--accent-tint)] text-[var(--accent-text)]'
                          : 'hover:bg-[var(--bg-l3)] text-[var(--text-primary)]'
                      }`}
                    >
                      <div className="text-xs font-medium">{p.name}</div>
                      <div className="text-[11px] text-[var(--text-secondary)] truncate">
                        {p.description}
                      </div>
                    </button>
                  ))
                )}
              </div>
            );
          })()}

          <textarea
            ref={textareaRef}
            dir="auto"
            aria-label={`Message ${BRAND.display_name}`}
            rows={centered ? 2 : 1}
            value={input}
            onChange={(e) => onInputChange(e.target.value)}
            onPaste={handleTextareaPaste}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                handleSendClick();
              }
            }}
            placeholder={composerMode === 'task' ? 'Describe a task' : 'Ask OpenSolen'}
            className="composer-textarea w-full resize-none bg-transparent px-4 pt-3.5 pb-2 text-base sm:text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] max-h-[180px]"
          />

          <div className="flex items-center justify-between px-3 pb-2.5 pt-1 gap-2">
            <div className="flex items-center gap-1.5 flex-wrap">
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,.txt,.md,.docx,.csv,.json,.py,.ts,.tsx,.js,.jsx,.yaml,.yml,.toml"
                multiple
                aria-label="Upload document files"
                tabIndex={-1}
                className="hidden"
                onChange={handleFileAttach}
              />
              <input
                ref={imageInputRef}
                type="file"
                accept="image/png,image/jpeg,image/webp,image/gif"
                multiple
                aria-label="Upload image files"
                tabIndex={-1}
                className="hidden"
                onChange={handleImageAttach}
              />

              {/* Unified '+' Composer Menu (Base UI Popover) */}
              <PopoverRoot
                modal={false}
                open={docsMenuOpen}
                onOpenChange={(next) => {
                  setDocsMenuOpen(next);
                  if (next) {
                    setDocsMenuQuery('');
                    onRefreshKnowledgeSources();
                  }
                }}
              >
                <PopoverTrigger
                  disabled={uploadingKnowledge}
                  className={`relative flex items-center justify-center w-8 h-8 rounded-xl border transition-all ${
                    uploadingKnowledge
                      ? 'cursor-wait border-[var(--border-subtle)] text-[var(--text-muted)]'
                      : docsMenuOpen
                      ? 'bg-[var(--bg-l3)] border-[var(--border-interactive)] text-[var(--text-primary)]'
                      : attachedSourceIds.length > 0 || searchAllDocs || deepThink || agentMode || deepResearch
                      ? 'bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)]'
                      : 'bg-[var(--bg-l2)] border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)]'
                  }`}
                  title="Add files, pick indexed docs, Agent Mode, Search All, or Deep Think"
                  aria-label="Open composer options"
                >
                  {uploadingKnowledge ? (
                    <Loader2 className="w-4 h-4 animate-spin text-[var(--accent-text)]" />
                  ) : (
                    <Plus
                      className={`w-4 h-4 transition-transform duration-150 ${
                        docsMenuOpen ? 'rotate-45' : ''
                      }`}
                    />
                  )}
                </PopoverTrigger>

                <PopoverPortal>
                  <PopoverPositioner side="top" align="start">
                    <PopoverPopup className="w-80 p-2">
                      <div className="space-y-1">
                        <button
                          type="button"
                          onClick={() => {
                            setDocsMenuOpen(false);
                            fileInputRef.current?.click();
                          }}
                          className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-xl text-start transition-colors ${
                            isDark
                              ? 'hover:bg-white/[0.06] text-zinc-200'
                              : 'hover:bg-slate-100 text-slate-800'
                          }`}
                        >
                          <div
                            className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                              isDark
                                ? 'bg-indigo-500/15 text-indigo-300'
                                : 'bg-indigo-50 text-indigo-600'
                            }`}
                          >
                            <Paperclip className="w-3.5 h-3.5" />
                          </div>
                          <div className="min-w-0">
                            <div className="text-xs font-medium">Upload files</div>
                            <div
                              className={`text-[10px] ${
                                isDark ? 'text-zinc-500' : 'text-slate-500'
                              }`}
                            >
                              PDF, Markdown, or text (up to 25 MB)
                            </div>
                          </div>
                        </button>

                        {onUploadImages && (
                          <button
                            type="button"
                            onClick={() => {
                              setDocsMenuOpen(false);
                              imageInputRef.current?.click();
                            }}
                            className={`w-full flex items-center gap-2.5 px-2.5 py-2 rounded-xl text-start transition-colors ${
                              isDark
                                ? 'hover:bg-white/[0.06] text-zinc-200'
                                : 'hover:bg-slate-100 text-slate-800'
                            }`}
                          >
                            <div
                              className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                                isDark
                                  ? 'bg-sky-500/15 text-sky-300'
                                  : 'bg-sky-50 text-sky-600'
                              }`}
                            >
                              <ImageIcon className="w-3.5 h-3.5" />
                            </div>
                            <div className="min-w-0">
                              <div className="text-xs font-medium">Attach images</div>
                              <div
                                className={`text-[10px] ${
                                  isDark ? 'text-zinc-500' : 'text-slate-500'
                                }`}
                              >
                                PNG, JPEG, WebP, GIF (max 4, up to 5 MB each)
                              </div>
                            </div>
                          </button>
                        )}

                        <button
                          type="button"
                          onClick={onToggleSearchAllDocs}
                          className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-start transition-colors ${
                            searchAllDocs
                              ? isDark
                                ? 'bg-emerald-500/15 text-emerald-200'
                                : 'bg-emerald-50 text-emerald-800'
                              : isDark
                              ? 'hover:bg-white/[0.06] text-zinc-200'
                              : 'hover:bg-slate-100 text-slate-800'
                          }`}
                        >
                          <span className="flex items-center gap-2.5 min-w-0">
                            <span
                              className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                                searchAllDocs
                                  ? isDark
                                    ? 'bg-emerald-500/20 text-emerald-300'
                                    : 'bg-emerald-100 text-emerald-700'
                                  : isDark
                                  ? 'bg-white/[0.05] text-zinc-400'
                                  : 'bg-slate-100 text-slate-500'
                              }`}
                            >
                              <Sparkles className="w-3.5 h-3.5" />
                            </span>
                            <span className="min-w-0">
                              <span className="block text-xs font-medium">
                                Search all documents
                              </span>
                              <span
                                className={`block text-[10px] ${
                                  isDark ? 'text-zinc-500' : 'text-slate-500'
                                }`}
                              >
                                Query all {knowledgeSources.length} indexed file
                                {knowledgeSources.length === 1 ? '' : 's'}
                              </span>
                            </span>
                          </span>
                          <span
                            className={`w-4 h-4 rounded-md flex items-center justify-center border shrink-0 ${
                              searchAllDocs
                                ? 'bg-emerald-500 border-emerald-400 text-white'
                                : isDark
                                ? 'border-white/20'
                                : 'border-slate-300'
                            }`}
                          >
                            {searchAllDocs && <Check className="w-3 h-3" />}
                          </span>
                        </button>

                        {onToggleIncognito && (
                          <button
                            type="button"
                            data-testid="composer-incognito-option"
                            disabled={incognitoLocked}
                            aria-pressed={incognito}
                            onClick={() => {
                              if (!incognitoLocked) {
                                onToggleIncognito();
                              }
                            }}
                            className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-start transition-colors disabled:opacity-55 disabled:cursor-not-allowed ${
                              incognito
                                ? isDark
                                  ? 'bg-zinc-500/20 text-zinc-100'
                                  : 'bg-slate-200 text-slate-900'
                                : isDark
                                ? 'hover:bg-white/[0.06] text-zinc-200'
                                : 'hover:bg-slate-100 text-slate-800'
                            }`}
                          >
                            <span className="flex items-center gap-2.5 min-w-0">
                              <span
                                className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                                  incognito
                                    ? isDark
                                      ? 'bg-zinc-500/25 text-zinc-100'
                                      : 'bg-slate-300 text-slate-900'
                                    : isDark
                                    ? 'bg-white/[0.05] text-zinc-400'
                                    : 'bg-slate-100 text-slate-500'
                                }`}
                              >
                                <EyeOff className="w-3.5 h-3.5" />
                              </span>
                              <span className="min-w-0">
                                <span className="block text-xs font-medium">
                                  Incognito (No Memory)
                                </span>
                                <span
                                  className={`block text-[10px] ${
                                    isDark ? 'text-zinc-500' : 'text-slate-500'
                                  }`}
                                >
                                  {incognitoLocked
                                    ? 'Locked after first message'
                                    : 'Zero memory reads or writes for this chat'}
                                </span>
                              </span>
                            </span>
                            <span
                              className={`w-4 h-4 rounded-md flex items-center justify-center border shrink-0 ${
                                incognito
                                  ? 'bg-zinc-600 border-zinc-400 text-white'
                                  : isDark
                                  ? 'border-white/20'
                                  : 'border-slate-300'
                              }`}
                            >
                              {incognito && <Check className="w-3 h-3" />}
                            </span>
                          </button>
                        )}

                        <button
                          type="button"
                          onClick={onToggleAgentMode}
                          className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-start transition-colors ${
                            agentMode
                              ? isDark
                                ? 'bg-sky-500/15 text-sky-200'
                                : 'bg-sky-50 text-sky-800'
                              : isDark
                              ? 'hover:bg-white/[0.06] text-zinc-200'
                              : 'hover:bg-slate-100 text-slate-800'
                          }`}
                        >
                          <span className="flex items-center gap-2.5 min-w-0">
                            <span
                              className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                                agentMode
                                  ? isDark
                                    ? 'bg-sky-500/20 text-sky-300'
                                    : 'bg-sky-100 text-sky-700'
                                  : isDark
                                  ? 'bg-white/[0.05] text-zinc-400'
                                  : 'bg-slate-100 text-slate-500'
                              }`}
                            >
                              <Bot className="w-3.5 h-3.5" />
                            </span>
                            <span className="min-w-0">
                              <span className="block text-xs font-medium">Agent Mode</span>
                              <span
                                className={`block text-[10px] ${
                                  isDark ? 'text-zinc-500' : 'text-slate-500'
                                }`}
                              >
                                Autonomous multi-step plan (up to 25 tool rounds)
                              </span>
                            </span>
                          </span>
                          <span
                            className={`w-4 h-4 rounded-md flex items-center justify-center border shrink-0 ${
                              agentMode
                                ? 'bg-sky-500 border-sky-400 text-white'
                                : isDark
                                ? 'border-white/20'
                                : 'border-slate-300'
                            }`}
                          >
                            {agentMode && <Check className="w-3 h-3" />}
                          </span>
                        </button>

                        {onToggleWebSearch && (
                          <button
                            type="button"
                            data-testid="composer-force-web-search-option"
                            onClick={onToggleWebSearch}
                            aria-pressed={webSearch}
                            className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-start transition-colors ${
                              webSearch
                                ? isDark
                                  ? 'bg-sky-500/15 text-sky-200'
                                  : 'bg-sky-50 text-sky-800'
                                : isDark
                                ? 'hover:bg-white/[0.06] text-zinc-200'
                                : 'hover:bg-slate-100 text-slate-800'
                            }`}
                          >
                            <span className="flex items-center gap-2.5 min-w-0">
                              <span
                                className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                                  webSearch
                                    ? isDark
                                      ? 'bg-sky-500/20 text-sky-300'
                                      : 'bg-sky-100 text-sky-700'
                                    : isDark
                                    ? 'bg-white/[0.05] text-zinc-400'
                                    : 'bg-slate-100 text-slate-500'
                                }`}
                              >
                                <Globe className="w-3.5 h-3.5" />
                              </span>
                              <span className="min-w-0">
                                <span className="block text-xs font-medium">Force Web Search</span>
                                <span
                                  className={`block text-[10px] ${
                                    isDark ? 'text-zinc-500' : 'text-slate-500'
                                  }`}
                                >
                                  Always search the web (auto-search is on by default)
                                </span>
                              </span>
                            </span>
                            <span
                              className={`w-4 h-4 rounded-md flex items-center justify-center border shrink-0 ${
                                webSearch
                                  ? 'bg-sky-500 border-sky-400 text-white'
                                  : isDark
                                  ? 'border-white/20'
                                  : 'border-slate-300'
                              }`}
                            >
                              {webSearch && <Check className="w-3 h-3" />}
                            </span>
                          </button>
                        )}

                        {onToggleDeepResearch && (
                          <button
                            type="button"
                            onClick={onToggleDeepResearch}
                            className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-start transition-colors ${
                              deepResearch
                                ? isDark
                                  ? 'bg-emerald-500/15 text-emerald-200'
                                  : 'bg-emerald-50 text-emerald-800'
                                : isDark
                                ? 'hover:bg-white/[0.06] text-zinc-200'
                                : 'hover:bg-slate-100 text-slate-800'
                            }`}
                          >
                            <span className="flex items-center gap-2.5 min-w-0">
                              <span
                                className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                                  deepResearch
                                    ? isDark
                                      ? 'bg-emerald-500/20 text-emerald-300'
                                      : 'bg-emerald-100 text-emerald-700'
                                    : isDark
                                    ? 'bg-white/[0.05] text-zinc-400'
                                    : 'bg-slate-100 text-slate-500'
                                }`}
                              >
                                <Search className="w-3.5 h-3.5" />
                              </span>
                              <span className="min-w-0">
                                <span className="block text-xs font-medium">Deep Research</span>
                                <span
                                  className={`block text-[10px] ${
                                    isDark ? 'text-zinc-500' : 'text-slate-500'
                                  }`}
                                >
                                  Parallel multi-query web search &amp; cited report
                                </span>
                              </span>
                            </span>
                            <span
                              className={`w-4 h-4 rounded-md flex items-center justify-center border shrink-0 ${
                                deepResearch
                                  ? 'bg-emerald-500 border-emerald-400 text-white'
                                  : isDark
                                  ? 'border-white/20'
                                  : 'border-slate-300'
                              }`}
                            >
                              {deepResearch && <Check className="w-3 h-3" />}
                            </span>
                          </button>
                        )}

                        <button
                          type="button"
                          onClick={onToggleDeepThink}
                          className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-start transition-colors ${
                            deepThink
                              ? isDark
                                ? 'bg-purple-500/15 text-purple-200'
                                : 'bg-purple-50 text-purple-800'
                              : isDark
                              ? 'hover:bg-white/[0.06] text-zinc-200'
                              : 'hover:bg-slate-100 text-slate-800'
                          }`}
                        >
                          <span className="flex items-center gap-2.5 min-w-0">
                            <span
                              className={`w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                                deepThink
                                  ? isDark
                                    ? 'bg-purple-500/20 text-purple-300'
                                    : 'bg-purple-100 text-purple-700'
                                  : isDark
                                  ? 'bg-white/[0.05] text-zinc-400'
                                  : 'bg-slate-100 text-slate-500'
                              }`}
                            >
                              <Brain className="w-3.5 h-3.5" />
                            </span>
                            <span className="min-w-0">
                              <span className="block text-xs font-medium">Deep Think</span>
                              <span
                                className={`block text-[10px] ${
                                  isDark ? 'text-zinc-500' : 'text-slate-500'
                                }`}
                              >
                                Show structured reasoning before answering
                              </span>
                            </span>
                          </span>
                          <span
                            className={`w-4 h-4 rounded-md flex items-center justify-center border shrink-0 ${
                              deepThink
                                ? 'bg-purple-500 border-purple-400 text-white'
                                : isDark
                                ? 'border-white/20'
                                : 'border-slate-300'
                            }`}
                          >
                            {deepThink && <Check className="w-3 h-3" />}
                          </span>
                        </button>
                      </div>

                      {/* Personas Picker Section inside '+' menu */}
                      {personas.length > 0 && (
                        <div
                          className={`mt-2 pt-2 border-t ${
                            isDark ? 'border-white/[0.07]' : 'border-slate-200/80'
                          }`}
                        >
                          <div className="flex items-center justify-between px-2 mb-1.5">
                            <span
                              className={`text-[10px] font-semibold uppercase tracking-wider ${
                                isDark ? 'text-zinc-500' : 'text-slate-400'
                              }`}
                            >
                              Persona
                            </span>
                            {onOpenPersonasSettings && (
                              <button
                                type="button"
                                onClick={() => {
                                  setDocsMenuOpen(false);
                                  onOpenPersonasSettings();
                                }}
                                className={`text-[10px] font-medium transition-colors ${
                                  isDark
                                    ? 'text-indigo-400 hover:text-indigo-300'
                                    : 'text-indigo-600 hover:text-indigo-700'
                                }`}
                              >
                                Manage
                              </button>
                            )}
                          </div>
                          <div className="max-h-36 overflow-y-auto opensolen-scrollbar space-y-0.5">
                            {personas.map((persona) => {
                              const active = persona.id === selectedAssistant;
                              return (
                                <button
                                  key={persona.id}
                                  type="button"
                                  onClick={() => {
                                    onSelectAssistant(persona.id);
                                    setDocsMenuOpen(false);
                                  }}
                                  className={`w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl text-start transition-colors ${
                                    active
                                      ? 'bg-[var(--accent-tint)] text-[var(--accent-text)]'
                                      : isDark
                                      ? 'hover:bg-white/[0.05] text-zinc-300'
                                      : 'hover:bg-slate-100 text-slate-700'
                                  }`}
                                >
                                  <span className="flex items-center gap-2 min-w-0">
                                    <UserCheck className="w-3.5 h-3.5 shrink-0 opacity-80" />
                                    <span className="text-xs font-medium truncate">{persona.name}</span>
                                  </span>
                                  {active && <Check className="w-3.5 h-3.5 shrink-0" />}
                                </button>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      {/* Indexed Files Picker Section */}
                      <div
                        className={`mt-2 pt-2 border-t ${
                          isDark ? 'border-white/[0.07]' : 'border-slate-200/80'
                        }`}
                      >
                        <div className="flex items-center justify-between px-2 mb-1.5">
                          <span
                            className={`text-[10px] font-semibold uppercase tracking-wider ${
                              isDark ? 'text-zinc-500' : 'text-slate-400'
                            }`}
                          >
                            Attach from Files ({knowledgeSources.length})
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              setDocsMenuOpen(false);
                              onOpenKnowledgeDrawer();
                            }}
                            className={`text-[10px] font-medium transition-colors ${
                              isDark
                                ? 'text-indigo-400 hover:text-indigo-300'
                                : 'text-indigo-600 hover:text-indigo-700'
                            }`}
                          >
                            Manage
                          </button>
                        </div>

                        {knowledgeSources.length > 4 && (
                          <div
                            className={`mb-1.5 flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border text-xs ${
                              isDark
                                ? 'bg-white/[0.03] border-white/[0.08] text-zinc-200'
                                : 'bg-slate-50 border-slate-200 text-slate-800'
                            }`}
                          >
                            <Search className="w-3 h-3 opacity-50 shrink-0" />
                            <input
                              type="text"
                              value={docsMenuQuery}
                              onChange={(e) => setDocsMenuQuery(e.target.value)}
                              placeholder="Filter files..."
                              className="w-full bg-transparent outline-none text-xs placeholder:opacity-50"
                            />
                          </div>
                        )}

                        <div className="max-h-44 overflow-y-auto opensolen-scrollbar space-y-0.5">
                          {filteredDocs.length === 0 ? (
                            <div
                              className={`px-2.5 py-3 text-center text-[11px] ${
                                isDark ? 'text-zinc-500' : 'text-slate-400'
                              }`}
                            >
                              {knowledgeSources.length === 0
                                ? 'No indexed files yet — upload or drop one here.'
                                : 'No matching files.'}
                            </div>
                          ) : (
                            filteredDocs.map((doc) => {
                              const isAttached = attachedSourceIds.includes(doc.id);
                              return (
                                <button
                                  key={doc.id}
                                  type="button"
                                  onClick={() => onToggleAttachSource(doc.id)}
                                  className={`w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-xl text-start transition-colors ${
                                    isAttached
                                      ? isDark
                                        ? 'bg-indigo-500/15 text-indigo-200'
                                        : 'bg-indigo-50 text-indigo-800'
                                      : isDark
                                      ? 'hover:bg-white/[0.05] text-zinc-300'
                                      : 'hover:bg-slate-100 text-slate-700'
                                  }`}
                                >
                                  <span className="flex items-center gap-2 min-w-0">
                                    <FileText className="w-3.5 h-3.5 text-indigo-400 shrink-0" />
                                    <span className="min-w-0">
                                      <span
                                        className="block text-xs font-medium truncate"
                                        title={doc.display_name}
                                      >
                                        {doc.display_name}
                                      </span>
                                      <span
                                        className={`block text-[10px] ${
                                          isDark ? 'text-zinc-500' : 'text-slate-500'
                                        }`}
                                      >
                                        {doc.page_count}{' '}
                                        {doc.page_count === 1 ? 'page' : 'pages'}
                                      </span>
                                    </span>
                                  </span>
                                  {isAttached && (
                                    <Check className="w-3.5 h-3.5 text-indigo-400 shrink-0" />
                                  )}
                                </button>
                              );
                            })
                          )}
                        </div>
                      </div>
                    </PopoverPopup>
                  </PopoverPositioner>
                </PopoverPortal>
              </PopoverRoot>

              {/* Single Clean Mode Selector Pill (Auto / Agent / Coding / Research / Tutor / General) */}
              <MenuRoot
                modal={false}
                open={modeMenuOpen}
                onOpenChange={setModeMenuOpen}
              >
                <MenuTrigger
                  data-testid="composer-mode-pill"
                  className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-full text-xs font-medium border transition-all ${
                    agentMode || (CORE_MODE_IDS.has(selectedAssistant) && selectedAssistant !== 'auto')
                      ? 'bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)]'
                      : 'bg-transparent border-[var(--border-subtle)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)]'
                  }`}
                  title="Mode: Auto adapts per turn, or pick Agent, Coding, Research, or Tutor"
                  aria-label={`Mode selector: ${activeModeName}`}
                >
                  <Sparkles className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                  <span>Mode: {activeModeName}</span>
                  <ChevronDown className="w-3 h-3 text-[var(--text-muted)] shrink-0" />
                </MenuTrigger>

                <MenuPortal>
                  <MenuPositioner side="top" align="start">
                    <MenuPopup className="w-64 max-h-72 overflow-y-auto opensolen-scrollbar">
                      {assistants
                        .filter((a) => CORE_MODE_IDS.has(a.id))
                        .map((modeItem) => {
                          const active = !agentMode && modeItem.id === selectedAssistant;
                          return (
                            <MenuItem
                              key={modeItem.id}
                              onClick={() => {
                                if (agentMode) onToggleAgentMode();
                                onSelectAssistant(modeItem.id);
                                setModeMenuOpen(false);
                              }}
                              className={`flex-col items-stretch gap-0.5 ${
                                active ? 'bg-[var(--accent-tint)] text-[var(--text-primary)]' : ''
                              }`}
                            >
                              <div className="flex items-center justify-between">
                                <span className="text-xs font-medium">{modeItem.name}</span>
                                {active && <Check className="w-3.5 h-3.5 text-[var(--accent-text)]" />}
                              </div>
                              <p className="text-[11px] leading-snug text-[var(--text-secondary)]">
                                {modeItem.description}
                              </p>
                            </MenuItem>
                          );
                        })}
                      <MenuItem
                        onClick={() => {
                          if (!agentMode) onToggleAgentMode();
                          setModeMenuOpen(false);
                        }}
                        className={`flex-col items-stretch gap-0.5 border-t border-[var(--border-subtle)] mt-1 pt-1.5 ${
                          agentMode ? 'bg-[var(--accent-tint)] text-[var(--text-primary)]' : ''
                        }`}
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-medium">Agent</span>
                          {agentMode && <Check className="w-3.5 h-3.5 text-[var(--accent-text)]" />}
                        </div>
                        <p className="text-[11px] leading-snug text-[var(--text-secondary)]">
                          Autonomous multi-step plan with tools (up to 25 rounds).
                        </p>
                      </MenuItem>
                    </MenuPopup>
                  </MenuPositioner>
                </MenuPortal>
              </MenuRoot>

              {/* Task Mode Workspace Folder Picker Pill */}
              {composerMode === 'task' && (
                <PopoverRoot
                  modal={false}
                  open={folderMenuOpen}
                  onOpenChange={(next) => {
                    setFolderMenuOpen(next);
                    if (!next) {
                      setFolderQuery('');
                      setShowManualFolderInput(false);
                    }
                  }}
                >
                  <PopoverTrigger
                    data-testid="composer-folder-picker"
                    disabled={savingWorkspaceFolder}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-full text-xs font-medium border transition-colors bg-[var(--accent-tint)] border-[var(--accent-fill)] text-[var(--accent-text)] hover:brightness-105 max-w-[190px]"
                    title={workspaceDir ? `Active workspace folder: ${workspaceDir}` : 'Select workspace folder'}
                    aria-label={`Folder: ${activeFolderLabel}`}
                  >
                    {savingWorkspaceFolder ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin shrink-0" />
                    ) : (
                      <FolderOpen className="w-3.5 h-3.5 shrink-0" />
                    )}
                    <span className="truncate">{activeFolderLabel}</span>
                    <ChevronDown className="w-3 h-3 opacity-75 shrink-0" />
                  </PopoverTrigger>

                  <PopoverPortal>
                    <PopoverPositioner side="top" align="start">
                      <PopoverPopup className="w-80 p-2 space-y-2">
                        <div className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l3)] text-xs text-[var(--text-primary)]">
                          <Search className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0" />
                          <input
                            type="text"
                            value={folderQuery}
                            onChange={(e) => setFolderQuery(e.target.value)}
                            placeholder="Search folders"
                            aria-label="Search folders"
                            className="w-full bg-transparent outline-none text-xs placeholder:text-[var(--text-muted)]"
                          />
                        </div>

                        <div className="max-h-52 overflow-y-auto opensolen-scrollbar space-y-0.5">
                          {filteredFolders.length === 0 ? (
                            <div className="px-2.5 py-3 text-center text-[11px] text-[var(--text-muted)]">
                              No matching folders.
                            </div>
                          ) : (
                            filteredFolders.map((folderPath) => {
                              const isActive =
                                workspaceDir.trim().toLowerCase() === folderPath.trim().toLowerCase();
                              const name = getFolderBasename(folderPath);
                              return (
                                <button
                                  key={folderPath}
                                  type="button"
                                  onClick={() => {
                                    setFolderMenuOpen(false);
                                    void onSelectWorkspaceFolder?.(folderPath);
                                  }}
                                  className={`w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-start transition-colors ${
                                    isActive
                                      ? 'bg-[var(--accent-tint)] text-[var(--accent-text)]'
                                      : 'hover:bg-[var(--bg-l3)] text-[var(--text-primary)]'
                                  }`}
                                >
                                  <span className="flex items-center gap-2 min-w-0">
                                    <FolderOpen className="w-3.5 h-3.5 shrink-0 opacity-80" />
                                    <span className="min-w-0">
                                      <span className="block text-xs font-medium truncate">{name}</span>
                                      <span className="block text-[10px] text-[var(--text-secondary)] truncate" title={folderPath}>
                                        {folderPath}
                                      </span>
                                    </span>
                                  </span>
                                  {isActive && <Check className="w-3.5 h-3.5 shrink-0" />}
                                </button>
                              );
                            })
                          )}
                        </div>

                        <div className="pt-1.5 border-t border-[var(--border-subtle)]">
                          {showManualFolderInput ? (
                            <form
                              onSubmit={(e) => {
                                e.preventDefault();
                                const next = manualFolderDraft.trim();
                                if (!next) return;
                                setFolderMenuOpen(false);
                                setShowManualFolderInput(false);
                                setManualFolderDraft('');
                                void onSelectWorkspaceFolder?.(next);
                              }}
                              className="flex items-center gap-1.5"
                            >
                              <input
                                type="text"
                                value={manualFolderDraft}
                                onChange={(e) => setManualFolderDraft(e.target.value)}
                                placeholder="D:\Projects\MyFolder"
                                aria-label="Workspace folder path"
                                className="flex-1 min-w-0 px-2.5 py-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l3)] text-xs text-[var(--text-primary)] outline-none focus:border-[var(--focus-ring)]"
                              />
                              <button
                                type="submit"
                                disabled={!manualFolderDraft.trim()}
                                className="px-2.5 py-1.5 rounded-lg text-xs font-medium bg-[var(--accent-fill)] text-[var(--accent-fill-text)] disabled:opacity-40"
                              >
                                Set
                              </button>
                            </form>
                          ) : (
                            <button
                              type="button"
                              data-testid="add-new-folder-btn"
                              onClick={async () => {
                                if (onPickNativeWorkspaceFolder) {
                                  const handledNatively = await onPickNativeWorkspaceFolder();
                                  if (handledNatively) {
                                    setFolderMenuOpen(false);
                                    return;
                                  }
                                }
                                setManualFolderDraft(workspaceDir || '');
                                setShowManualFolderInput(true);
                              }}
                              className="w-full flex items-center gap-2 px-2.5 py-2 rounded-xl text-xs font-medium text-[var(--accent-text)] hover:bg-[var(--bg-l3)] transition-colors"
                            >
                              <Plus className="w-3.5 h-3.5 shrink-0" />
                              <span>Add new folder</span>
                            </button>
                          )}
                        </div>
                      </PopoverPopup>
                    </PopoverPositioner>
                  </PopoverPortal>
                </PopoverRoot>
              )}

              {/* Subtle in-chat Chat | Task switcher when inside an active thread */}
              {!centered && onChangeComposerMode && (
                <div
                  role="group"
                  aria-label="Switch between Chat and Task mode"
                  data-testid="in-chat-task-toggle"
                  className="inline-flex items-center p-0.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[11px]"
                >
                  <button
                    type="button"
                    aria-pressed={composerMode === 'chat'}
                    onClick={() => onChangeComposerMode('chat')}
                    className={`px-2 py-0.5 rounded-full font-medium transition-colors ${
                      composerMode === 'chat'
                        ? 'bg-[var(--bg-l3)] text-[var(--text-primary)] shadow-sm'
                        : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    Chat
                  </button>
                  <button
                    type="button"
                    aria-pressed={composerMode === 'task'}
                    onClick={() => onChangeComposerMode('task')}
                    className={`px-2 py-0.5 rounded-full font-medium transition-colors ${
                      composerMode === 'task'
                        ? 'bg-[var(--accent-tint)] text-[var(--accent-text)] shadow-sm'
                        : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
                    }`}
                  >
                    Task
                  </button>
                </div>
              )}
            </div>

            <div className="flex items-center gap-1.5">
              {/* Microphone Voice Dictation Button */}
              <button
                type="button"
                disabled={!voiceSupported || isGenerating}
                onClick={toggleListening}
                className={`flex items-center justify-center w-8 h-8 rounded-xl border transition-all ${
                  isListening
                    ? 'bg-[var(--accent-tint)] border-[var(--danger)] text-[var(--danger)] animate-pulse'
                    : !voiceSupported
                    ? 'bg-transparent border-transparent text-[var(--text-muted)] opacity-50 cursor-not-allowed'
                    : 'bg-transparent border-transparent text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)]'
                }`}
                aria-label={isListening ? 'Stop voice dictation' : 'Start voice dictation'}
                aria-pressed={isListening}
                title={
                  !voiceSupported
                    ? 'Voice dictation is not supported in this browser'
                    : isListening
                    ? 'Stop listening'
                    : 'Voice dictation'
                }
              >
                {isListening ? (
                  <MicOff className="w-4 h-4" />
                ) : (
                  <Mic className="w-4 h-4" />
                )}
              </button>

              {isGenerating ? (
                <button
                  type="button"
                  onClick={onStop}
                  className="flex items-center justify-center w-10 h-10 sm:w-8 sm:h-8 rounded-xl bg-[var(--accent-tint)] border border-[var(--danger)] text-[var(--danger)] hover:brightness-110 transition-all"
                  aria-label="Stop generating"
                  title="Stop generating"
                >
                  <Square className="w-3.5 h-3.5 fill-current" />
                </button>
              ) : (
                <button
                  type="button"
                  onClick={handleSendClick}
                  disabled={!canSend}
                  className={`flex items-center justify-center w-10 h-10 sm:w-8 sm:h-8 rounded-xl transition-all ${
                    canSend
                      ? 'bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 active:scale-95 shadow-sm'
                      : 'bg-[var(--bg-l3)] text-[var(--text-muted)] cursor-not-allowed'
                  }`}
                  aria-label="Send message"
                >
                  <Send className="w-3.5 h-3.5 rtl:-scale-x-100" />
                </button>
              )}
            </div>
          </div>
        </div>

        {!centered && !simplifyChatControls && (
          <div
            data-testid="composer-footer-metrics-pill"
            className="mt-2 flex items-center justify-center gap-2 flex-wrap text-[11px] text-[var(--text-secondary)]"
          >
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-l1)]">
              <span className="font-mono text-[var(--text-primary)]">{activeModelLabel}</span>
              <span className="text-[var(--text-muted)]">·</span>
              <span>{Math.min(100, Math.max(0, Math.round(contextFillPct)))}% ctx</span>
              {lastTurnTokens != null && lastTurnTokens > 0 && (
                <>
                  <span className="text-[var(--text-muted)]">·</span>
                  <span>{lastTurnTokens.toLocaleString()} tok</span>
                </>
              )}
              {routerCooldownLabel && (
                <>
                  <span className="text-[var(--text-muted)]">·</span>
                  <span className="text-[var(--warning)] font-medium">{routerCooldownLabel}</span>
                </>
              )}
            </span>
          </div>
        )}
      </div>
    </div>
  );
};
