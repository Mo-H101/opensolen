import React, { useEffect, useRef, useState } from 'react';
import { BRAND } from '../config/brand';
import {
  ArrowLeft,
  BookMarked,
  BookOpen,
  CalendarClock,
  Check,
  ChevronRight,
  Download,
  FileText,
  FolderInput,
  FolderOpen,
  Home,
  Loader2,
  Lock,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Paperclip,
  Pencil,
  Plug,
  Plus,
  Search,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Sun,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import {
  KnowledgeSource,
  MemoryStatus,
  NotebookSummary,
  PackItem,
  TaskItem,
  ToolApprovalRequest,
  ToolServerInfo,
} from '../api/opensolen';
import { DownloadsPill } from './DownloadsPill';
import {
  MenuGroup,
  MenuGroupLabel,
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
import { UIConversation } from '../types/chat';
import { OpenSolenLogo } from './OpenSolenLogo';

interface SidebarProps {
  isDark: boolean;
  sidebarOpen: boolean;
  mobileDrawerOpen: boolean;
  onOpenSidebar?: () => void;
  onCloseSidebar: () => void;
  onCloseMobileDrawer: () => void;
  isGenerating: boolean;
  routerOnline: boolean;
  onOpenLogoModal: () => void;
  onOpenDashboard?: () => void;
  onToggleTheme: () => void;
  onNewChat: () => void;
  onOpenCommandPalette: () => void;
  // Drawers
  memoryStatus: MemoryStatus | null;
  onOpenMemoryDrawer: () => void;
  knowledgeSources: KnowledgeSource[];
  attachedSourceIds: string[];
  searchAllDocs: boolean;
  onOpenKnowledgeDrawer: () => void;
  toolServers: ToolServerInfo[];
  onOpenConnectorsDrawer: () => void;
  tasks: TaskItem[];
  taskPendingApprovals: ToolApprovalRequest[];
  hasActiveBackgroundTasks: boolean;
  onOpenTasksDrawer: () => void;
  // Search & collapsible sections
  searchQuery: string;
  onSearchQueryChange: (q: string) => void;
  notebooksSectionOpen: boolean;
  onToggleNotebooksSection: () => void;
  chatsSectionOpen: boolean;
  onToggleChatsSection: () => void;
  // Notebooks
  notebooks: NotebookSummary[];
  activeNotebookId: number | null;
  currentNotebook: NotebookSummary | null;
  currentNotebookSources: KnowledgeSource[];
  onSelectNotebook: (id: number | null) => void;
  onCreateNotebook: () => void;
  onEditNotebook: (nb: NotebookSummary) => void;
  onNewChatInNotebook: (notebookId: number) => void;
  onExportNotebook: (notebookId: number, format: 'md' | 'pdf') => void;
  uploadingNotebookFile: boolean;
  onUploadNotebookFiles: (notebookId: number, files: FileList | File[]) => void;
  onLinkSourceToNotebook: (notebookId: number, sourceId: string) => void;
  onDeleteKnowledgeSource: (sourceId: string) => void;
  // Conversations
  activeConvId: string | null;
  filteredConvs: UIConversation[];
  groupedConvs: Record<string, UIConversation[]>;
  onSelectConversation: (convId: string) => void;
  onRenameConversation: (convId: string, newTitle: string) => Promise<void>;
  onDeleteConversation: (e: React.MouseEvent, convId: string) => void;
  onMoveConversation: (convId: string, notebookId: number | null) => void;
  // Auth Gate (v1.6)
  showLogout?: boolean;
  onLogout?: () => void;
  // M4.2 Settings & Non-Blocking Downloads Pill
  onOpenSettings?: () => void;
  packs?: PackItem[];
  onPausePack?: (packId: string) => void | Promise<void>;
  onResumePack?: (packId: string) => void | Promise<void>;
  onCancelPack?: (packId: string) => void | Promise<void>;
  onOpenPacksSettings?: () => void;
  onAnnounce?: (message: string) => void;
}

const CollapsibleSection: React.FC<{ isOpen: boolean; children: React.ReactNode }> = ({
  isOpen,
  children,
}) => {
  const [rendered, setRendered] = useState(isOpen);

  useEffect(() => {
    if (isOpen) {
      setRendered(true);
      return;
    }
    const timer = window.setTimeout(() => setRendered(false), 210);
    return () => window.clearTimeout(timer);
  }, [isOpen]);

  if (!rendered) return null;

  return (
    <div className="opensolen-collapsible" data-open={isOpen ? 'true' : 'false'}>
      <div className="opensolen-collapsible-inner">{children}</div>
    </div>
  );
};

export const Sidebar: React.FC<SidebarProps> = ({
  isDark,
  sidebarOpen,
  mobileDrawerOpen,
  onOpenSidebar,
  onCloseSidebar,
  onCloseMobileDrawer,
  isGenerating,
  routerOnline,
  onOpenLogoModal,
  onOpenDashboard,
  onToggleTheme,
  onNewChat,
  onOpenCommandPalette,
  memoryStatus,
  onOpenMemoryDrawer,
  knowledgeSources,
  attachedSourceIds,
  searchAllDocs,
  onOpenKnowledgeDrawer,
  toolServers,
  onOpenConnectorsDrawer,
  tasks,
  taskPendingApprovals,
  hasActiveBackgroundTasks,
  onOpenTasksDrawer,
  searchQuery,
  onSearchQueryChange,
  notebooksSectionOpen,
  onToggleNotebooksSection,
  chatsSectionOpen,
  onToggleChatsSection,
  notebooks,
  activeNotebookId,
  currentNotebook,
  currentNotebookSources,
  onSelectNotebook,
  onCreateNotebook,
  onEditNotebook,
  onNewChatInNotebook,
  onExportNotebook,
  uploadingNotebookFile,
  onUploadNotebookFiles,
  onLinkSourceToNotebook,
  onDeleteKnowledgeSource,
  activeConvId,
  filteredConvs,
  groupedConvs,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  onMoveConversation,
  showLogout = false,
  onLogout,
  onOpenSettings,
  packs = [],
  onPausePack,
  onResumePack,
  onCancelPack,
  onOpenPacksSettings,
  onAnnounce,
}) => {
  const [renamingConvId, setRenamingConvId] = useState<string | null>(null);
  const [renameDraft, setRenameDraft] = useState('');
  const [moveMenuConvId, setMoveMenuConvId] = useState<string | null>(null);
  const [linkDocMenuOpen, setLinkDocMenuOpen] = useState(false);
  const [sidebarWidth, setSidebarWidth] = useState<number>(268);
  const resizingRef = useRef(false);
  const notebookFileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    const onMouseMove = (e: MouseEvent) => {
      if (!resizingRef.current) return;
      const clamped = Math.max(240, Math.min(360, Math.round(e.clientX)));
      setSidebarWidth(clamped);
    };
    const onMouseUp = () => {
      resizingRef.current = false;
    };
    window.addEventListener('mousemove', onMouseMove);
    window.addEventListener('mouseup', onMouseUp);
    return () => {
      window.removeEventListener('mousemove', onMouseMove);
      window.removeEventListener('mouseup', onMouseUp);
    };
  }, []);

  const startRenameChat = (e: React.MouseEvent, conv: UIConversation) => {
    e.stopPropagation();
    setRenamingConvId(conv.id);
    setRenameDraft(conv.title);
  };

  const commitRenameChat = async (convId: string) => {
    const trimmed = renameDraft.trim();
    setRenamingConvId(null);
    if (!trimmed) return;
    await onRenameConversation(convId, trimmed);
  };

  const renderSidebarContent = () => (
    <div className="flex flex-col h-full">
      {/* Brand Header */}
      <div className="flex items-center justify-between px-4 pt-4 pb-3">
        <button
          onClick={onOpenDashboard ?? onOpenLogoModal}
          className="flex items-center gap-2.5 group focus:outline-none"
          title={onOpenDashboard ? `Return to ${BRAND.display_name} Home Dashboard` : `Inspect ${BRAND.display_name} Logo & Brand`}
        >
          <div className="relative">
            <OpenSolenLogo
              size={30}
              variant="color"
              isThinking={isGenerating}
              idPrefix="sidebar"
              className="group-hover:scale-105"
            />
          </div>
          <div className="flex items-center gap-2">
            <span className="text-[17px] font-semibold tracking-tight">{BRAND.display_name}</span>
            <span
              className={`text-[10px] font-medium uppercase tracking-wider px-1.5 py-0.5 rounded-md border ${
                isDark
                  ? 'bg-indigo-500/10 border-indigo-500/20 text-indigo-300'
                  : 'bg-indigo-50 border-indigo-200 text-indigo-700'
              }`}
            >
              AI
            </span>
          </div>
        </button>

        <button
          onClick={() => {
            onCloseSidebar();
            onCloseMobileDrawer();
          }}
          className={`p-1.5 rounded-lg transition-colors ${
            isDark
              ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
              : 'text-slate-500 hover:text-slate-900 hover:bg-slate-900/[0.05]'
          }`}
          aria-label="Collapse sidebar"
        >
          <PanelLeftClose className="w-4 h-4 rtl:-scale-x-100" />
        </button>
      </div>

      {/* New Chat, Dashboard & Command Palette Buttons */}
      <div className="px-3 mb-3 flex items-center gap-1.5">
        <button
          onClick={onNewChat}
          className={`flex-1 flex items-center justify-between px-3 py-2.5 rounded-xl text-sm font-medium transition-all border ${
            isDark
              ? 'bg-white/[0.05] hover:bg-white/[0.09] border-white/[0.08] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]'
              : 'bg-white hover:bg-slate-50 border-slate-200/90 text-slate-900 shadow-sm'
          }`}
        >
          <span className="flex items-center gap-2">
            <Plus className="w-4 h-4 text-indigo-400" />
            <span>New Chat</span>
          </span>
        </button>
        {onOpenDashboard && (
          <button
            type="button"
            onClick={onOpenDashboard}
            className={`p-2.5 rounded-xl border transition-all ${
              activeConvId === null && activeNotebookId === null
                ? isDark
                  ? 'bg-indigo-500/15 border-indigo-500/35 text-indigo-300'
                  : 'bg-indigo-50 border-indigo-200 text-indigo-700'
                : isDark
                ? 'bg-white/[0.03] hover:bg-white/[0.08] border-white/[0.08] text-zinc-400 hover:text-white'
                : 'bg-white hover:bg-slate-50 border-slate-200/90 text-slate-500 hover:text-slate-900 shadow-sm'
            }`}
            title="Home / Dashboard"
            aria-label="Open Dashboard"
          >
            <Home className="w-4 h-4" />
          </button>
        )}
        <button
          type="button"
          onClick={onOpenCommandPalette}
          className={`hidden md:inline-flex px-2.5 py-2.5 rounded-xl border text-[11px] font-mono transition-all ${
            isDark
              ? 'bg-white/[0.03] hover:bg-white/[0.08] border-white/[0.08] text-zinc-400 hover:text-white'
              : 'bg-white hover:bg-slate-50 border-slate-200/90 text-slate-500 hover:text-slate-900 shadow-sm'
          }`}
          title="Command Palette & Full-Text Search (Ctrl+K)"
          aria-label="Open Command Palette"
        >
          Ctrl K
        </button>
      </div>

      {/* Memory, Files, Connectors & Tasks Drawer Triggers */}
      <div className="px-3 mb-3 space-y-1.5">
        <div className="grid grid-cols-2 gap-1.5">
          <button
            type="button"
            onClick={onOpenMemoryDrawer}
            className={`flex items-center justify-between px-2.5 py-2 rounded-xl text-xs font-medium transition-all border ${
              isDark
                ? 'bg-white/[0.02] hover:bg-white/[0.06] border-white/[0.06] text-zinc-300'
                : 'bg-white/70 hover:bg-white border-slate-200/80 text-slate-700'
            }`}
            title={
              memoryStatus?.connected
                ? 'Basic Memory MCP connected'
                : 'Basic Memory MCP offline'
            }
          >
            <span className="flex items-center gap-1.5 min-w-0">
              <BookOpen className="w-3.5 h-3.5 text-sky-400 shrink-0" />
              <span className="truncate">Memory</span>
            </span>
            <span className="flex items-center gap-1 shrink-0">
              {typeof memoryStatus?.note_count === 'number' && (
                <span
                  className={`text-[10px] font-mono ${
                    isDark ? 'text-zinc-500' : 'text-slate-400'
                  }`}
                >
                  {memoryStatus.note_count}
                </span>
              )}
              <span
                className={`w-1.5 h-1.5 rounded-full ${
                  memoryStatus?.connected
                    ? 'bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.65)]'
                    : 'bg-amber-400/90'
                }`}
              />
            </span>
          </button>

          <button
            type="button"
            onClick={onOpenKnowledgeDrawer}
            className={`flex items-center justify-between px-2.5 py-2 rounded-xl text-xs font-medium transition-all border ${
              attachedSourceIds.length > 0 || searchAllDocs
                ? isDark
                  ? 'bg-indigo-500/10 hover:bg-indigo-500/15 border-indigo-500/30 text-indigo-200'
                  : 'bg-indigo-50 hover:bg-indigo-100/80 border-indigo-200 text-indigo-700'
                : isDark
                ? 'bg-white/[0.02] hover:bg-white/[0.06] border-white/[0.06] text-zinc-300'
                : 'bg-white/70 hover:bg-white border-slate-200/80 text-slate-700'
            }`}
            title="Knowledge & Files (ChromaDB RAG)"
          >
            <span className="flex items-center gap-1.5 min-w-0">
              <FolderOpen className="w-3.5 h-3.5 text-indigo-400 shrink-0" />
              <span className="truncate">Files</span>
            </span>
            <span
              className={`text-[10px] font-mono shrink-0 ${
                isDark ? 'text-zinc-500' : 'text-slate-400'
              }`}
            >
              {knowledgeSources.length}
            </span>
          </button>
        </div>

        <div className="grid grid-cols-2 gap-1.5">
          <button
            type="button"
            onClick={onOpenConnectorsDrawer}
            className={`flex items-center justify-between gap-1 px-2 py-2 rounded-xl text-[11px] font-medium transition-all border ${
              isDark
                ? 'bg-white/[0.02] hover:bg-white/[0.06] border-white/[0.06] text-zinc-300'
                : 'bg-white/70 hover:bg-white border-slate-200/80 text-slate-700'
            }`}
            title="Manage MCP v2 Connectors & Tool Policy"
          >
            <span className="flex items-center gap-1 min-w-0">
              <Plug className="w-3 h-3 text-emerald-400 shrink-0" />
              <span className="whitespace-nowrap">Connectors</span>
            </span>
            <span
              className={`text-[10px] font-mono shrink-0 ${
                toolServers.some((s) => s.connected)
                  ? 'text-emerald-400'
                  : isDark
                  ? 'text-zinc-500'
                  : 'text-slate-400'
              }`}
            >
              {toolServers.filter((s) => s.connected).length}/{toolServers.length}
            </span>
          </button>

          <button
            type="button"
            onClick={onOpenTasksDrawer}
            className={`flex items-center justify-between px-2.5 py-2 rounded-xl text-xs font-medium transition-all border ${
              taskPendingApprovals.length > 0
                ? isDark
                  ? 'bg-amber-500/10 hover:bg-amber-500/15 border-amber-500/35 text-amber-200'
                  : 'bg-amber-50 hover:bg-amber-100/80 border-amber-300 text-amber-800'
                : hasActiveBackgroundTasks
                ? isDark
                  ? 'bg-sky-500/10 hover:bg-sky-500/15 border-sky-500/30 text-sky-200'
                  : 'bg-sky-50 hover:bg-sky-100/80 border-sky-200 text-sky-700'
                : isDark
                ? 'bg-white/[0.02] hover:bg-white/[0.06] border-white/[0.06] text-zinc-300'
                : 'bg-white/70 hover:bg-white border-slate-200/80 text-slate-700'
            }`}
            title="Background & Scheduled Tasks"
          >
            <span className="flex items-center gap-1.5 min-w-0">
              <CalendarClock className="w-3.5 h-3.5 text-sky-400 shrink-0" />
              <span className="truncate">Tasks</span>
            </span>
            <span className="flex items-center gap-1 shrink-0">
              {tasks.length > 0 && (
                <span
                  className={`text-[10px] font-mono ${
                    isDark ? 'text-zinc-500' : 'text-slate-400'
                  }`}
                >
                  {taskPendingApprovals.length > 0
                    ? taskPendingApprovals.length
                    : tasks.filter(
                        (t) => t.status === 'running' || t.status === 'waiting_approval'
                      ).length || tasks.length}
                </span>
              )}
              {(hasActiveBackgroundTasks || taskPendingApprovals.length > 0) && (
                <span
                  className={`w-1.5 h-1.5 rounded-full animate-pulse ${
                    taskPendingApprovals.length > 0
                      ? 'bg-amber-400 shadow-[0_0_6px_rgba(251,191,36,0.75)]'
                      : 'bg-sky-400 shadow-[0_0_6px_rgba(56,189,248,0.75)]'
                  }`}
                />
              )}
            </span>
          </button>
        </div>
      </div>

      {/* Search Filter */}
      <div className="px-3 mb-3">
        <div
          className={`flex items-center gap-2 px-3 py-2 rounded-xl border text-xs transition-colors ${
            isDark
              ? 'bg-white/[0.02] border-white/[0.06] focus-within:border-white/[0.15] text-zinc-300'
              : 'bg-slate-900/[0.03] border-slate-200/80 focus-within:border-slate-300 text-slate-700'
          }`}
        >
          <Search className="w-3.5 h-3.5 opacity-50 shrink-0" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => onSearchQueryChange(e.target.value)}
            placeholder="Filter conversations..."
            className="w-full bg-transparent outline-none placeholder:opacity-50"
          />
          {searchQuery && (
            <button
              onClick={() => onSearchQueryChange('')}
              className="opacity-50 hover:opacity-100"
            >
              <X className="w-3 h-3" />
            </button>
          )}
        </div>
      </div>

      {/* Notebooks & Conversation List */}
      <div className="flex-1 overflow-y-auto px-3 space-y-4 opensolen-scrollbar">
        {activeNotebookId != null && currentNotebook ? (
          <div className="space-y-3">
            {/* Notebook Workspace Header */}
            <div
              className={`p-2.5 rounded-xl border space-y-2 ${
                isDark
                  ? 'bg-indigo-500/[0.06] border-indigo-500/20'
                  : 'bg-indigo-50/70 border-indigo-200/80'
              }`}
            >
              <div className="flex items-center justify-between gap-1.5">
                <button
                  type="button"
                  onClick={() => onSelectNotebook(null)}
                  className={`inline-flex items-center gap-1 text-[11px] font-medium px-1.5 py-0.5 rounded-md transition-colors ${
                    isDark
                      ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                      : 'text-slate-500 hover:text-slate-900 hover:bg-white/80'
                  }`}
                >
                  <ArrowLeft className="w-3 h-3 rtl:-scale-x-100" />
                  <span>All Chats</span>
                </button>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => onExportNotebook(currentNotebook.id, 'md')}
                    className={`inline-flex items-center gap-0.5 text-[10px] font-medium px-1.5 py-0.5 rounded-md transition-colors ${
                      isDark
                        ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                        : 'text-slate-600 hover:text-slate-900 hover:bg-white/80'
                    }`}
                    title="Export Notebook as Markdown"
                  >
                    <Download className="w-2.5 h-2.5" />
                    <span>MD</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onExportNotebook(currentNotebook.id, 'pdf')}
                    className={`inline-flex items-center gap-0.5 text-[10px] font-medium px-1.5 py-0.5 rounded-md transition-colors ${
                      isDark
                        ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                        : 'text-slate-600 hover:text-slate-900 hover:bg-white/80'
                    }`}
                    title="Export Notebook as PDF"
                  >
                    <Download className="w-2.5 h-2.5" />
                    <span>PDF</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onEditNotebook(currentNotebook)}
                    className={`inline-flex items-center gap-1 text-[11px] font-medium px-1.5 py-0.5 rounded-md transition-colors ${
                      isDark
                        ? 'text-indigo-300 hover:bg-indigo-500/20'
                        : 'text-indigo-700 hover:bg-indigo-100'
                    }`}
                    title="Edit Notebook name & instructions"
                  >
                    <SlidersHorizontal className="w-3 h-3" />
                  </button>
                </div>
              </div>

              <div className="flex items-start gap-2">
                <BookMarked className="w-4 h-4 text-indigo-400 mt-0.5 shrink-0" />
                <div className="min-w-0">
                  <div className="text-xs font-semibold truncate">
                    {currentNotebook.name}
                  </div>
                  {currentNotebook.description && (
                    <div
                      className={`text-[11px] line-clamp-2 mt-0.5 ${
                        isDark ? 'text-zinc-400' : 'text-slate-600'
                      }`}
                    >
                      {currentNotebook.description}
                    </div>
                  )}
                </div>
              </div>

              <button
                type="button"
                onClick={() => onNewChatInNotebook(currentNotebook.id)}
                className={`w-full flex items-center justify-center gap-1.5 py-1.5 px-2.5 rounded-lg text-xs font-medium transition-all ${
                  isDark
                    ? 'bg-indigo-500/20 hover:bg-indigo-500/30 text-indigo-200 border border-indigo-400/30'
                    : 'bg-indigo-600 hover:bg-indigo-700 text-white'
                }`}
              >
                <Plus className="w-3.5 h-3.5" />
                <span>New Chat in Notebook</span>
              </button>
            </div>

            {/* Notebook Permanent Files Panel */}
            <div
              className={`p-2.5 rounded-xl border space-y-2 ${
                isDark
                  ? 'bg-white/[0.02] border-white/[0.07]'
                  : 'bg-white/80 border-slate-200/80'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span
                  className={`text-[10px] font-semibold uppercase tracking-wider flex items-center gap-1 ${
                    isDark ? 'text-zinc-400' : 'text-slate-500'
                  }`}
                >
                  <ShieldCheck className="w-3 h-3 text-emerald-400" />
                  <span>Notebook Files (Permanent)</span>
                </span>
                <input
                  ref={notebookFileInputRef}
                  type="file"
                  accept=".pdf,.txt,.md"
                  multiple
                  className="hidden"
                  onChange={(e) => {
                    if (e.target.files && e.target.files.length > 0) {
                      onUploadNotebookFiles(currentNotebook.id, e.target.files);
                    }
                    e.target.value = '';
                  }}
                />
                <div className="flex items-center gap-1">
                  {knowledgeSources.some((s) => s.notebook_id == null) && (
                    <PopoverRoot
                      modal={false}
                      open={linkDocMenuOpen}
                      onOpenChange={setLinkDocMenuOpen}
                    >
                      <PopoverTrigger
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-medium transition-colors bg-[var(--bg-l3)] hover:bg-[var(--accent-tint)] text-[var(--text-secondary)] hover:text-[var(--accent-text)] data-[popup-open]:bg-[var(--accent-tint)] data-[popup-open]:text-[var(--accent-text)]"
                        title="Link an existing Library document into this Notebook"
                      >
                        <Paperclip className="w-2.5 h-2.5" />
                        <span>Link</span>
                      </PopoverTrigger>
                      <PopoverPortal>
                        <PopoverPositioner side="bottom" align="end">
                          <PopoverPopup className="w-64 p-1.5 space-y-0.5 max-h-40 overflow-y-auto opensolen-scrollbar">
                            <div className="px-1.5 py-0.5 text-[10px] font-medium text-[var(--text-muted)]">
                              Link from Library (makes permanent in Notebook)
                            </div>
                            {knowledgeSources
                              .filter((s) => s.notebook_id == null)
                              .map((doc) => (
                                <button
                                  key={doc.id}
                                  type="button"
                                  onClick={() => {
                                    setLinkDocMenuOpen(false);
                                    onLinkSourceToNotebook(currentNotebook.id, doc.id);
                                  }}
                                  className="w-full flex items-center gap-1.5 px-1.5 py-1 rounded text-start text-[11px] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                                >
                                  <FileText className="w-3 h-3 text-[var(--accent-text)] shrink-0" />
                                  <span className="truncate">{doc.display_name}</span>
                                </button>
                              ))}
                          </PopoverPopup>
                        </PopoverPositioner>
                      </PopoverPortal>
                    </PopoverRoot>
                  )}
                  <button
                    type="button"
                    disabled={uploadingNotebookFile}
                    onClick={() => notebookFileInputRef.current?.click()}
                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-medium transition-colors ${
                      isDark
                        ? 'bg-white/[0.06] hover:bg-white/[0.12] text-zinc-200'
                        : 'bg-slate-100 hover:bg-slate-200 text-slate-700'
                    }`}
                    title="Upload permanent document to this Notebook"
                  >
                    {uploadingNotebookFile ? (
                      <Loader2 className="w-2.5 h-2.5 animate-spin" />
                    ) : (
                      <Upload className="w-2.5 h-2.5" />
                    )}
                    <span>Add</span>
                  </button>
                </div>
              </div>

              {currentNotebookSources.length === 0 ? (
                <p
                  className={`text-[11px] ${
                    isDark ? 'text-zinc-500' : 'text-slate-400'
                  }`}
                >
                  No permanent files yet. Upload or link Library docs to auto-ground every chat here.
                </p>
              ) : (
                <div className="space-y-1 max-h-32 overflow-y-auto opensolen-scrollbar">
                  {currentNotebookSources.map((src) => (
                    <div
                      key={src.id}
                      className={`group flex items-center justify-between gap-1.5 px-2 py-1 rounded-lg text-[11px] ${
                        isDark
                          ? 'bg-white/[0.03] text-zinc-300'
                          : 'bg-slate-50 text-slate-700'
                      }`}
                    >
                      <span className="flex items-center gap-1.5 min-w-0">
                        <FileText className="w-3 h-3 text-emerald-400 shrink-0" />
                        <span className="truncate" title={src.display_name}>
                          {src.display_name}
                        </span>
                      </span>
                      <button
                        type="button"
                        onClick={() => onDeleteKnowledgeSource(src.id)}
                        className="opacity-0 group-hover:opacity-100 p-0.5 text-zinc-400 hover:text-rose-400 transition-opacity"
                        title="Remove file"
                      >
                        <Trash2 className="w-3 h-3" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        ) : (
          /* Notebooks Section in Sidebar */
          <div>
            <div className="flex items-center justify-between px-1.5 mb-1.5">
              <button
                type="button"
                onClick={onToggleNotebooksSection}
                aria-expanded={notebooksSectionOpen}
                className={`flex items-center gap-1.5 px-1 py-0.5 rounded-md text-[11px] font-medium uppercase tracking-wider transition-colors ${
                  isDark
                    ? 'text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.05]'
                    : 'text-slate-400 hover:text-slate-700 hover:bg-slate-200/60'
                }`}
              >
                <ChevronRight
                  className={`w-3 h-3 transition-transform duration-150 rtl:-scale-x-100 ${
                    notebooksSectionOpen ? 'rotate-90 rtl:-rotate-90' : ''
                  }`}
                />
                <span>Notebooks</span>
                {notebooks.length > 0 && (
                  <span
                    className={`text-[10px] font-mono px-1 rounded ${
                      isDark
                        ? 'bg-white/[0.06] text-zinc-400'
                        : 'bg-slate-200/70 text-slate-500'
                    }`}
                  >
                    {notebooks.length}
                  </span>
                )}
              </button>
              <button
                type="button"
                onClick={onCreateNotebook}
                className={`p-0.5 rounded-md transition-colors ${
                  isDark
                    ? 'text-zinc-400 hover:text-white hover:bg-white/[0.08]'
                    : 'text-slate-500 hover:text-slate-900 hover:bg-slate-200/70'
                }`}
                title="Create new Notebook"
                aria-label="Create new Notebook"
              >
                <Plus className="w-3.5 h-3.5" />
              </button>
            </div>
            <CollapsibleSection isOpen={notebooksSectionOpen}>
              {notebooks.length === 0 ? (
                <button
                  type="button"
                  onClick={onCreateNotebook}
                  className={`w-full text-start px-2.5 py-2 rounded-xl border border-dashed text-[11px] transition-colors ${
                    isDark
                      ? 'border-white/[0.08] text-zinc-500 hover:text-zinc-300 hover:border-white/[0.16]'
                      : 'border-slate-300/80 text-slate-500 hover:text-slate-700 hover:border-slate-400'
                  }`}
                >
                  + New Notebook (permanent files &amp; memory)
                </button>
              ) : (
                <div className="space-y-0.5">
                  {notebooks.map((nb) => (
                    <button
                      key={nb.id}
                      type="button"
                      onClick={() => {
                        onSelectNotebook(nb.id);
                        onCloseMobileDrawer();
                      }}
                      className={`w-full text-start group flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-[13px] cursor-pointer transition-all ${
                        isDark
                          ? 'text-zinc-300 hover:text-white hover:bg-white/[0.05]'
                          : 'text-slate-700 hover:text-slate-900 hover:bg-slate-900/[0.04]'
                      }`}
                    >
                      <span className="flex items-center gap-2 min-w-0">
                        <BookMarked className="w-3.5 h-3.5 text-indigo-400 shrink-0" />
                        <span className="truncate font-medium">{nb.name}</span>
                      </span>
                      <span
                        className={`text-[10px] font-mono shrink-0 ${
                          isDark ? 'text-zinc-500' : 'text-slate-400'
                        }`}
                      >
                        {nb.conversation_count}c · {nb.file_count}f
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </CollapsibleSection>
          </div>
        )}

        {/* Chats List (Notebook chats or Standalone Recent Chats) */}
        <div>
          <div className="flex items-center justify-between px-1.5 mb-1.5">
            <button
              type="button"
              onClick={onToggleChatsSection}
              aria-expanded={chatsSectionOpen || Boolean(searchQuery.trim())}
              className={`flex items-center gap-1.5 px-1 py-0.5 rounded-md text-[11px] font-medium uppercase tracking-wider transition-colors ${
                isDark
                  ? 'text-zinc-500 hover:text-zinc-200 hover:bg-white/[0.05]'
                  : 'text-slate-400 hover:text-slate-700 hover:bg-slate-200/60'
              }`}
            >
              <ChevronRight
                className={`w-3 h-3 transition-transform duration-150 rtl:-scale-x-100 ${
                  chatsSectionOpen || Boolean(searchQuery.trim()) ? 'rotate-90 rtl:-rotate-90' : ''
                }`}
              />
              <span>{activeNotebookId != null ? 'Notebook Chats' : 'Chats'}</span>
              {filteredConvs.length > 0 && (
                <span
                  className={`text-[10px] font-mono px-1 rounded ${
                    isDark
                      ? 'bg-white/[0.06] text-zinc-400'
                      : 'bg-slate-200/70 text-slate-500'
                  }`}
                >
                  {filteredConvs.length}
                </span>
              )}
            </button>
          </div>
          <CollapsibleSection isOpen={chatsSectionOpen || Boolean(searchQuery.trim())}>
            {filteredConvs.length === 0 ? (
              <div
                className={`px-3 py-5 text-center text-xs ${
                  isDark ? 'text-zinc-500' : 'text-slate-400'
                }`}
              >
                {activeNotebookId != null
                  ? 'No chats in this Notebook yet.'
                  : 'No standalone conversations yet. Start a chat to save it locally in SQLite.'}
              </div>
            ) : (
              <div className="space-y-4">
                {Object.entries(groupedConvs).map(([groupName, items]) => {
                  if (items.length === 0) return null;
                  return (
                    <div key={groupName}>
                      <div
                        className={`px-2 mb-1.5 text-[11px] font-medium uppercase tracking-wider ${
                          isDark ? 'text-zinc-500' : 'text-slate-400'
                        }`}
                      >
                        {groupName}
                      </div>
                      <div className="space-y-0.5">
                        {items.map((conv) => {
                          const isActive = conv.id === activeConvId;
                          const isEditing = renamingConvId === conv.id;
                          const isMoveOpen = moveMenuConvId === conv.id;
                          return (
                            <div key={conv.id} className="relative">
                              <div
                                role="button"
                                tabIndex={0}
                                onClick={() => !isEditing && onSelectConversation(conv.id)}
                                onKeyDown={(e) => {
                                  if (!isEditing && (e.key === 'Enter' || e.key === ' ')) {
                                    e.preventDefault();
                                    onSelectConversation(conv.id);
                                  }
                                }}
                                className={`group flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-[13px] cursor-pointer transition-all ${
                                  isActive
                                    ? isDark
                                      ? 'bg-white/[0.08] text-white font-medium shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]'
                                      : 'bg-white text-slate-900 font-medium shadow-sm border border-slate-200/70'
                                    : isDark
                                    ? 'text-zinc-400 hover:text-zinc-100 hover:bg-white/[0.04]'
                                    : 'text-slate-600 hover:text-slate-900 hover:bg-slate-900/[0.04]'
                                }`}
                              >
                                <div className="flex items-center gap-2 min-w-0 flex-1">
                                  <MessageSquare
                                    className={`w-3.5 h-3.5 shrink-0 ${
                                      isActive ? 'text-indigo-400' : 'opacity-40'
                                    }`}
                                  />
                                  {isEditing ? (
                                    <input
                                      type="text"
                                      aria-label="Rename conversation"
                                      value={renameDraft}
                                      onClick={(e) => e.stopPropagation()}
                                      onChange={(e) => setRenameDraft(e.target.value)}
                                      onBlur={() => void commitRenameChat(conv.id)}
                                      onKeyDown={(e) => {
                                        if (e.key === 'Enter') void commitRenameChat(conv.id);
                                        if (e.key === 'Escape') setRenamingConvId(null);
                                      }}
                                      className={`w-full bg-transparent outline-none border-b text-[13px] ${
                                        isDark
                                          ? 'border-indigo-400 text-white'
                                          : 'border-indigo-500 text-slate-900'
                                      }`}
                                    />
                                  ) : (
                                    <span className="truncate">{conv.title}</span>
                                  )}
                                </div>
                                {!isEditing && (
                                  <div className="flex items-center gap-0.5 opacity-100 md:opacity-0 md:group-hover:opacity-100 md:focus-within:opacity-100 transition-opacity">
                                    <MenuRoot
                                      modal={false}
                                      open={isMoveOpen}
                                      onOpenChange={(next) =>
                                        setMoveMenuConvId(next ? conv.id : null)
                                      }
                                    >
                                      <MenuTrigger
                                        onClick={(e) => e.stopPropagation()}
                                        className={`p-1 rounded-md transition-all ${
                                          isDark
                                            ? 'hover:bg-white/10 text-zinc-400 hover:text-indigo-300'
                                            : 'hover:bg-slate-200/70 text-slate-400 hover:text-indigo-600'
                                        }`}
                                        aria-label="Move to Notebook"
                                        title="Move to Notebook"
                                      >
                                        <FolderInput className="w-3 h-3" />
                                      </MenuTrigger>
                                      <MenuPortal>
                                        <MenuPositioner side="bottom" align="end">
                                          <MenuPopup className="w-52">
                                            <MenuGroup>
                                              <MenuGroupLabel>Move to Notebook</MenuGroupLabel>
                                              {conv.notebookId != null && (
                                                <MenuItem
                                                  onClick={() => {
                                                    setMoveMenuConvId(null);
                                                    onMoveConversation(conv.id, null);
                                                  }}
                                                >
                                                  Standalone Chats (detach)
                                                </MenuItem>
                                              )}
                                              {notebooks.length === 0 ? (
                                                <div className="px-2.5 py-1.5 text-[11px] text-[var(--text-muted)]">
                                                  No Notebooks created yet
                                                </div>
                                              ) : (
                                                notebooks.map((nb) => (
                                                  <MenuItem
                                                    key={nb.id}
                                                    onClick={() => {
                                                      setMoveMenuConvId(null);
                                                      onMoveConversation(conv.id, nb.id);
                                                    }}
                                                    className={`justify-between ${
                                                      conv.notebookId === nb.id
                                                        ? 'bg-[var(--accent-tint)] text-[var(--accent-text)]'
                                                        : ''
                                                    }`}
                                                  >
                                                    <span className="truncate">{nb.name}</span>
                                                    {conv.notebookId === nb.id && (
                                                      <Check className="w-3 h-3 shrink-0" />
                                                    )}
                                                  </MenuItem>
                                                ))
                                              )}
                                            </MenuGroup>
                                          </MenuPopup>
                                        </MenuPositioner>
                                      </MenuPortal>
                                    </MenuRoot>
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        startRenameChat(e, conv);
                                      }}
                                      className={`p-1 rounded-md transition-all ${
                                        isDark
                                          ? 'hover:bg-white/10 text-zinc-400 hover:text-white'
                                          : 'hover:bg-slate-200/70 text-slate-400 hover:text-slate-800'
                                      }`}
                                      aria-label="Rename conversation"
                                      title="Rename"
                                    >
                                      <Pencil className="w-3 h-3" />
                                    </button>
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        onDeleteConversation(e, conv.id);
                                      }}
                                      className={`p-1 rounded-md transition-all ${
                                        isDark
                                          ? 'hover:bg-white/10 text-zinc-400 hover:text-rose-400'
                                          : 'hover:bg-slate-200/70 text-slate-400 hover:text-rose-600'
                                      }`}
                                      aria-label="Delete conversation"
                                      title="Delete"
                                    >
                                      <Trash2 className="w-3.5 h-3.5" />
                                    </button>
                                  </div>
                                )}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </CollapsibleSection>
        </div>
      </div>

      {/* Non-Blocking Sidebar Downloads Pill (M4.2) */}
      {packs.length > 0 && onPausePack && onResumePack && onCancelPack && onOpenPacksSettings && (
        <DownloadsPill
          packs={packs}
          onPause={onPausePack}
          onResume={onResumePack}
          onCancel={onCancelPack}
          onOpenPacksSettings={onOpenPacksSettings}
          onAnnounce={onAnnounce}
        />
      )}

      {/* Sidebar Footer */}
      <div
        className={`p-3 mt-2 border-t space-y-2 ${
          isDark ? 'border-white/[0.07]' : 'border-slate-200/80'
        }`}
      >
        <div className="grid grid-cols-2 gap-1.5">
          <button
            type="button"
            onClick={onToggleTheme}
            className={`flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl text-xs font-medium border transition-colors ${
              isDark
                ? 'bg-white/[0.03] hover:bg-white/[0.07] border-white/[0.06] text-zinc-300'
                : 'bg-white hover:bg-slate-50 border-slate-200 text-slate-700'
            }`}
          >
            {isDark ? (
              <Sun className="w-3.5 h-3.5 text-amber-300" />
            ) : (
              <Moon className="w-3.5 h-3.5 text-indigo-600" />
            )}
            <span>{isDark ? 'Light' : 'Dark'}</span>
          </button>

          <button
            type="button"
            onClick={onOpenSettings ?? onOpenLogoModal}
            aria-label="Open Settings"
            title="Settings (Ctrl+,)"
            className={`flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl text-xs font-medium border transition-colors ${
              isDark
                ? 'bg-white/[0.03] hover:bg-white/[0.07] border-white/[0.06] text-zinc-300'
                : 'bg-white hover:bg-slate-50 border-slate-200 text-slate-700'
            }`}
          >
            <Settings className="w-3.5 h-3.5 text-[var(--accent-text)]" />
            <span>Settings</span>
          </button>
        </div>

        {showLogout && onLogout && (
          <button
            type="button"
            onClick={onLogout}
            className={`w-full flex items-center justify-center gap-1.5 py-2 px-2.5 rounded-xl text-xs font-medium border transition-colors ${
              isDark
                ? 'bg-white/[0.03] hover:bg-rose-500/15 border-white/[0.06] hover:border-rose-500/30 text-zinc-300 hover:text-rose-200'
                : 'bg-white hover:bg-rose-50 border-slate-200 hover:border-rose-200 text-slate-700 hover:text-rose-700'
            }`}
            title={`Lock ${BRAND.display_name} & sign out of this session`}
          >
            <Lock className="w-3.5 h-3.5" />
            <span>Lock / Sign Out</span>
          </button>
        )}

        {/* Local Workspace Status Row */}
        <div
          className={`flex items-center gap-2.5 px-2.5 py-2 rounded-xl ${
            isDark ? 'bg-white/[0.02]' : 'bg-slate-900/[0.03]'
          }`}
        >
          <div className="w-7 h-7 rounded-full bg-gradient-to-tr from-blue-500 via-indigo-500 to-purple-500 flex items-center justify-center text-[11px] font-semibold text-white shrink-0">
            OS
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-xs font-medium truncate">{BRAND.display_name} Local</div>
            <div
              className={`text-[10px] truncate ${
                isDark ? 'text-zinc-500' : 'text-slate-500'
              }`}
            >
              {routerOnline ? 'Model Router Connected' : 'Model Router Offline'}
            </div>
          </div>
          <ShieldCheck
            className={`w-3.5 h-3.5 shrink-0 ${
              routerOnline ? 'text-emerald-400/80' : 'text-amber-400/80'
            }`}
          />
        </div>
      </div>
    </div>
  );

  const renderSlimRail = () => (
    <div
      data-testid="sidebar-slim-rail"
      className="flex flex-col items-center h-full w-12 py-3 gap-2 select-none"
    >
      {onOpenSidebar && (
        <button
          type="button"
          onClick={onOpenSidebar}
          className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
          aria-label="Expand sidebar"
          title="Expand sidebar"
        >
          <PanelLeftOpen className="w-4 h-4 rtl:-scale-x-100" />
        </button>
      )}
      <button
        type="button"
        onClick={onNewChat}
        className="p-2 rounded-xl bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] border border-[var(--border-subtle)] text-[var(--accent-text)] transition-colors"
        aria-label="New Chat"
        title="New Chat"
      >
        <Plus className="w-4 h-4" />
      </button>
      <button
        type="button"
        onClick={onOpenCommandPalette}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Search (Ctrl+K)"
        title="Search (Ctrl+K)"
      >
        <Search className="w-4 h-4" />
      </button>
      <button
        type="button"
        onClick={() => {
          onOpenSidebar?.();
          if (!notebooksSectionOpen) onToggleNotebooksSection();
        }}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Notebooks"
        title="Notebooks"
      >
        <BookMarked className="w-4 h-4" />
      </button>
      <div className="w-5 h-px bg-[var(--border-subtle)] my-1" />
      <button
        type="button"
        onClick={onOpenMemoryDrawer}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Memory"
        title="Memory"
      >
        <BookOpen className="w-4 h-4" />
      </button>
      <button
        type="button"
        onClick={onOpenKnowledgeDrawer}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Files"
        title="Files"
      >
        <FolderOpen className="w-4 h-4" />
      </button>
      <button
        type="button"
        onClick={onOpenConnectorsDrawer}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Connectors"
        title="Connectors"
      >
        <Plug className="w-4 h-4" />
      </button>
      <button
        type="button"
        onClick={onOpenTasksDrawer}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Tasks"
        title="Tasks"
      >
        <CalendarClock className="w-4 h-4" />
      </button>

      <div className="mt-auto flex flex-col items-center gap-1.5">
        <button
          type="button"
          onClick={onToggleTheme}
          className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
          aria-label={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
          title={isDark ? 'Light theme' : 'Dark theme'}
        >
          {isDark ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
        </button>
        <button
          type="button"
          onClick={onOpenLogoModal}
          className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
          aria-label="Settings & Brand"
          title="Settings & Brand"
        >
          <SlidersHorizontal className="w-4 h-4" />
        </button>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop Left Sidebar (Expanded 240-360px OR 48px Slim Icon Rail) */}
      <aside
        style={{ width: sidebarOpen ? `${sidebarWidth}px` : '48px' }}
        className="hidden md:flex shrink-0 border-e border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] transition-[width] duration-200 ease-out overflow-hidden relative"
      >
        {sidebarOpen ? (
          <>
            <div className="flex-1 min-w-0 h-full">{renderSidebarContent()}</div>
            {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- WAI-ARIA 1.2 interactive window splitter */}
            <div
              role="separator"
              tabIndex={0}
              aria-orientation="vertical"
              aria-label="Resize sidebar"
              aria-valuemin={240}
              aria-valuemax={360}
              aria-valuenow={sidebarWidth}
              onMouseDown={(e) => {
                e.preventDefault();
                resizingRef.current = true;
              }}
              onDoubleClick={() => setSidebarWidth(268)}
              onKeyDown={(e) => {
                if (e.key === 'ArrowRight') {
                  e.preventDefault();
                  setSidebarWidth((w) => Math.min(360, w + 12));
                } else if (e.key === 'ArrowLeft') {
                  e.preventDefault();
                  setSidebarWidth((w) => Math.max(240, w - 12));
                }
              }}
              className="w-1 cursor-col-resize hover:bg-[var(--accent-fill)] focus-visible:bg-[var(--focus-ring)] transition-colors shrink-0"
            />
          </>
        ) : (
          renderSlimRail()
        )}
      </aside>

      {/* Mobile Drawer Sidebar */}
      {mobileDrawerOpen && (
        <div className="fixed inset-0 z-40 md:hidden flex">
          <button
            type="button"
            aria-label="Close navigation drawer"
            onClick={onCloseMobileDrawer}
            className="fixed inset-0 bg-black/60 backdrop-blur-sm opensolen-backdrop-in"
          />
          <aside
            aria-label="Mobile navigation drawer"
            className="relative z-10 w-[280px] max-w-[85vw] h-full border-e border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] shadow-2xl pt-safe pb-safe"
          >
            {renderSidebarContent()}
          </aside>
        </div>
      )}
    </>
  );
};
