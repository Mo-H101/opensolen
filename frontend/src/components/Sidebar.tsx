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
  Loader2,
  Lock,
  Moon,
  MoreHorizontal,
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
  SquarePen,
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
import { UpdateStatusPill } from './UpdateStatusPill';
import type { AppUpdaterState } from '../hooks/useAppUpdater';
import {
  DrawerBackdrop,
  DrawerPopup,
  DrawerPortal,
  DrawerRoot,
  DrawerTitle,
} from './ui/Drawer';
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
  searchQuery?: string;
  onSearchQueryChange?: (q: string) => void;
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
  activeStreamIds?: string[];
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
  onOpenAboutSettings?: () => void;
  updater?: AppUpdaterState;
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
  activeStreamIds = [],
  filteredConvs,
  groupedConvs,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  onMoveConversation,
  showLogout = false,
  onLogout,
  onOpenSettings,
  onOpenAboutSettings,
  updater,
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
  const [allNotebooksOpen, setAllNotebooksOpen] = useState(false);
  const [notebookFilter, setNotebookFilter] = useState('');
  const [sidebarWidth, setSidebarWidth] = useState<number>(264);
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

  const connectedConnectorsCount = toolServers.filter((s) => s.connected).length;
  const activeTaskBadgeCount =
    taskPendingApprovals.length > 0
      ? taskPendingApprovals.length
      : tasks.filter((t) => t.status === 'running' || t.status === 'waiting_approval').length ||
        tasks.length;
  const memoryCount = typeof memoryStatus?.note_count === 'number' ? memoryStatus.note_count : 0;

  // Inline Notebooks: most-recently-updated first, max 2 shown between
  // `+ New notebook` and `All notebooks`, always including the active notebook if outside top 2.
  const orderedNotebooks = [...notebooks].sort((a, b) => {
    const aTime = a.updated_at || a.created_at || '';
    const bTime = b.updated_at || b.created_at || '';
    return bTime.localeCompare(aTime);
  });
  let visibleNotebooks = orderedNotebooks.slice(0, 2);
  if (
    activeNotebookId != null &&
    !visibleNotebooks.some((nb) => nb.id === activeNotebookId)
  ) {
    const activeNb = orderedNotebooks.find((nb) => nb.id === activeNotebookId);
    if (activeNb) {
      visibleNotebooks = orderedNotebooks.length > 1 ? [orderedNotebooks[0], activeNb] : [activeNb];
    }
  }
  const filteredDrawerNotebooks = orderedNotebooks.filter((nb) => {
    const q = notebookFilter.trim().toLowerCase();
    if (!q) return true;
    return (
      nb.name.toLowerCase().includes(q) ||
      (nb.description || '').toLowerCase().includes(q)
    );
  });

  const renderSidebarContent = () => (
    <div className="flex flex-col h-full">
      {/* Brand Header */}
      <div className="flex items-center justify-between px-3.5 pt-3.5 pb-2.5">
        <button
          type="button"
          onClick={onOpenDashboard ?? onNewChat}
          className="flex items-center gap-2.5 group rounded-lg px-1 py-0.5 transition-colors hover:bg-[var(--bg-l2)]"
          title={onOpenDashboard ? `Open ${BRAND.display_name} Home` : `Start new chat`}
        >
          <OpenSolenLogo
            size={26}
            variant="color"
            isThinking={isGenerating}
            idPrefix="sidebar"
            className="transition-transform group-hover:scale-105"
          />
          <span className="text-[15px] font-semibold tracking-tight text-[var(--text-primary)]">
            {BRAND.display_name}
          </span>
        </button>

        <button
          type="button"
          onClick={() => {
            onCloseSidebar();
            onCloseMobileDrawer();
          }}
          className="p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
          aria-label="Collapse sidebar"
          title="Collapse sidebar"
        >
          <PanelLeftClose className="w-4 h-4 rtl:-scale-x-100" strokeWidth={1.7} />
        </button>
      </div>

      {/* Primary Action Block: New Chat + Single Search Trigger */}
      <div className="px-2.5 pb-2 space-y-1">
        <button
          type="button"
          onClick={onNewChat}
          className="w-full flex items-center justify-between px-3 py-2 rounded-xl text-[13.5px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] text-[var(--text-primary)] transition-all shadow-[0_1px_2px_rgba(0,0,0,0.08)]"
        >
          <span className="flex items-center gap-2.5">
            <SquarePen className="w-4 h-4 text-[var(--accent-text)] shrink-0" strokeWidth={1.75} />
            <span>New chat</span>
          </span>
          <kbd className="hidden md:inline-flex text-[10px] font-mono text-[var(--text-muted)]">
            Ctrl+N
          </kbd>
        </button>

        <button
          type="button"
          onClick={onOpenCommandPalette}
          aria-label="Search chats (Open Command Palette)"
          title="Search chats & commands (Ctrl+K)"
          className="w-full flex items-center justify-between px-3 py-2 rounded-xl text-[13px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        >
          <span className="flex items-center gap-2.5">
            <Search className="w-4 h-4 text-[var(--text-muted)] shrink-0" strokeWidth={1.7} />
            <span>Search chats</span>
          </span>
          <kbd className="hidden md:inline-flex text-[10px] font-mono px-1.5 py-0.5 rounded-md bg-[var(--bg-l2)] border border-[var(--border-subtle)] text-[var(--text-muted)]">
            Ctrl+K
          </kbd>
        </button>
      </div>

      {/* Scrollable Workspace Nav + Notebooks + Chat History */}
      <div className="flex-1 overflow-y-auto px-2.5 pb-3 opensolen-scrollbar">
        {activeNotebookId != null && currentNotebook ? (
          <div className="space-y-3 mb-4 pt-1">
            {/* Active Notebook Workspace Header */}
            <div className="p-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] space-y-2">
              <div className="flex items-center justify-between gap-1.5">
                <button
                  type="button"
                  onClick={() => onSelectNotebook(null)}
                  className="inline-flex items-center gap-1 text-[11px] font-medium px-1.5 py-0.5 rounded-md text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                >
                  <ArrowLeft className="w-3 h-3 rtl:-scale-x-100" />
                  <span>All Chats</span>
                </button>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => onExportNotebook(currentNotebook.id, 'md')}
                    className="inline-flex items-center gap-0.5 text-[10px] font-medium px-1.5 py-0.5 rounded-md text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                    title="Export Notebook as Markdown"
                  >
                    <Download className="w-2.5 h-2.5" />
                    <span>MD</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onExportNotebook(currentNotebook.id, 'pdf')}
                    className="inline-flex items-center gap-0.5 text-[10px] font-medium px-1.5 py-0.5 rounded-md text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                    title="Export Notebook as PDF"
                  >
                    <Download className="w-2.5 h-2.5" />
                    <span>PDF</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onEditNotebook(currentNotebook)}
                    className="inline-flex items-center gap-1 text-[11px] font-medium px-1.5 py-0.5 rounded-md text-[var(--accent-text)] hover:bg-[var(--accent-tint)] transition-colors"
                    title="Edit Notebook name & instructions"
                    aria-label="Edit Notebook settings"
                  >
                    <SlidersHorizontal className="w-3 h-3" />
                  </button>
                </div>
              </div>

              <div className="flex items-start gap-2">
                <BookMarked className="w-4 h-4 text-[var(--accent-text)] mt-0.5 shrink-0" />
                <div className="min-w-0">
                  <div className="text-xs font-semibold truncate text-[var(--text-primary)]">
                    {currentNotebook.name}
                  </div>
                  {currentNotebook.description && (
                    <div className="text-[11px] line-clamp-2 mt-0.5 text-[var(--text-secondary)]">
                      {currentNotebook.description}
                    </div>
                  )}
                </div>
              </div>

              <button
                type="button"
                onClick={() => onNewChatInNotebook(currentNotebook.id)}
                className="w-full flex items-center justify-center gap-1.5 py-1.5 px-2.5 rounded-lg text-xs font-medium bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>New Chat in Notebook</span>
              </button>
            </div>

            {/* Notebook Permanent Files Panel */}
            <div className="p-2.5 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] font-semibold uppercase tracking-wider flex items-center gap-1 text-[var(--text-muted)]">
                  <ShieldCheck className="w-3 h-3 text-[var(--success)]" />
                  <span>Notebook Files</span>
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
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-medium transition-colors bg-[var(--bg-l3)] hover:bg-[var(--accent-tint)] text-[var(--text-secondary)] hover:text-[var(--accent-text)]"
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
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[10px] font-medium bg-[var(--bg-l3)] hover:bg-[var(--accent-tint)] text-[var(--text-primary)] transition-colors"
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
                <p className="text-[11px] text-[var(--text-muted)]">
                  No permanent files yet. Upload or link docs to auto-ground chats here.
                </p>
              ) : (
                <div className="space-y-1 max-h-32 overflow-y-auto opensolen-scrollbar">
                  {currentNotebookSources.map((src) => (
                    <div
                      key={src.id}
                      className="group flex items-center justify-between gap-1.5 px-2 py-1 rounded-lg text-[11px] bg-[var(--bg-l1)] text-[var(--text-secondary)]"
                    >
                      <span className="flex items-center gap-1.5 min-w-0">
                        <FileText className="w-3 h-3 text-[var(--success)] shrink-0" />
                        <span className="truncate" title={src.display_name}>
                          {src.display_name}
                        </span>
                      </span>
                      <button
                        type="button"
                        onClick={() => onDeleteKnowledgeSource(src.id)}
                        className="opacity-0 group-hover:opacity-100 p-0.5 text-[var(--text-muted)] hover:text-[var(--danger)] transition-opacity"
                        title="Remove file"
                        aria-label={`Remove ${src.display_name}`}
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
          <>
            {/* Compact Borderless Workspace Navigation (Stable Top Tools) */}
            <nav aria-label="Workspace" data-testid="sidebar-workspace-section" className="mb-2">
              <div className="px-2.5 pt-2 pb-1 text-[11px] font-medium text-[var(--text-muted)]">
                Workspace
              </div>
              <div className="space-y-0.5">
                <button
                  type="button"
                  onClick={onOpenMemoryDrawer}
                  title={
                    memoryStatus?.connected
                      ? 'Basic Memory MCP connected'
                      : 'Basic Memory MCP offline'
                  }
                  className="w-full flex items-center justify-between h-[33px] px-2.5 rounded-lg text-[13px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <BookOpen className="w-[15px] h-[15px] text-[var(--text-muted)] shrink-0" strokeWidth={1.6} />
                    <span className="truncate">Memory</span>
                  </span>
                  {memoryCount > 0 && (
                    <span className="text-[11px] font-mono tabular-nums text-[var(--text-muted)] shrink-0">
                      {memoryCount}
                    </span>
                  )}
                </button>

                <button
                  type="button"
                  onClick={onOpenKnowledgeDrawer}
                  title="Knowledge & Files"
                  className={`w-full flex items-center justify-between h-[33px] px-2.5 rounded-lg text-[13px] font-medium transition-colors ${
                    attachedSourceIds.length > 0 || searchAllDocs
                      ? 'bg-[var(--accent-tint)] text-[var(--accent-text)]'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)]'
                  }`}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <FolderOpen className="w-[15px] h-[15px] text-[var(--text-muted)] shrink-0" strokeWidth={1.6} />
                    <span className="truncate">Files</span>
                  </span>
                  {knowledgeSources.length > 0 && (
                    <span className="text-[11px] font-mono tabular-nums text-[var(--text-muted)] shrink-0">
                      {knowledgeSources.length}
                    </span>
                  )}
                </button>

                <button
                  type="button"
                  onClick={onOpenConnectorsDrawer}
                  title="Manage MCP Connectors & Tools"
                  className="w-full flex items-center justify-between h-[33px] px-2.5 rounded-lg text-[13px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <Plug className="w-[15px] h-[15px] text-[var(--text-muted)] shrink-0" strokeWidth={1.6} />
                    <span className="truncate">Connectors</span>
                  </span>
                  {connectedConnectorsCount > 0 && (
                    <span className="text-[11px] font-mono tabular-nums text-[var(--success)] shrink-0">
                      {connectedConnectorsCount}
                    </span>
                  )}
                </button>

                <button
                  type="button"
                  onClick={onOpenTasksDrawer}
                  title="Background & Scheduled Tasks"
                  className={`w-full flex items-center justify-between h-[33px] px-2.5 rounded-lg text-[13px] font-medium transition-colors ${
                    taskPendingApprovals.length > 0
                      ? 'bg-[var(--accent-tint)] text-[var(--warning)]'
                      : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)]'
                  }`}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <CalendarClock className="w-[15px] h-[15px] text-[var(--text-muted)] shrink-0" strokeWidth={1.6} />
                    <span className="truncate">Tasks</span>
                  </span>
                  <span className="flex items-center gap-1.5 shrink-0">
                    {activeTaskBadgeCount > 0 && (
                      <span className="text-[11px] font-mono tabular-nums text-[var(--text-muted)]">
                        {activeTaskBadgeCount}
                      </span>
                    )}
                    {(hasActiveBackgroundTasks || taskPendingApprovals.length > 0) && (
                      <span
                        className={`w-1.5 h-1.5 rounded-full animate-pulse ${
                          taskPendingApprovals.length > 0 ? 'bg-[var(--warning)]' : 'bg-[var(--accent-fill)]'
                        }`}
                      />
                    )}
                  </span>
                </button>
              </div>
            </nav>

            {/* Gemini-Style Notebooks Section (Below Workspace, Above Chats, Max 3 Inline) */}
            <section aria-label="Notebooks" data-testid="sidebar-notebooks-section" className="mb-2 pt-1">
              <div className="flex items-center justify-between px-1.5 pb-0.5">
                <button
                  type="button"
                  onClick={onToggleNotebooksSection}
                  aria-expanded={notebooksSectionOpen}
                  className="flex items-center gap-1 px-1 py-1 rounded-md text-[11px] font-medium text-[var(--text-muted)] hover:text-[var(--text-primary)] transition-colors"
                >
                  <ChevronRight
                    className={`w-3 h-3 transition-transform duration-150 rtl:-scale-x-100 ${
                      notebooksSectionOpen ? 'rotate-90 rtl:-rotate-90' : ''
                    }`}
                  />
                  <span>Notebooks</span>
                </button>
                {notebooks.length > 0 && (
                  <span className="px-1 text-[10px] font-mono tabular-nums text-[var(--text-muted)]">
                    {notebooks.length}
                  </span>
                )}
              </div>

              <div className="space-y-0.5">
                <button
                  type="button"
                  onClick={onCreateNotebook}
                  aria-label="Create new Notebook"
                  title="Create new Notebook"
                  data-testid="sidebar-new-notebook-btn"
                  className="w-full flex items-center gap-2.5 h-[33px] px-2.5 rounded-lg text-[13px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                >
                  <Plus className="w-[15px] h-[15px] text-[var(--text-muted)] shrink-0" strokeWidth={1.7} />
                  <span className="truncate">New notebook</span>
                </button>

                <CollapsibleSection isOpen={notebooksSectionOpen}>
                  {visibleNotebooks.length > 0 && (
                    <div className="space-y-0.5" data-testid="sidebar-notebooks-inline-list">
                      {visibleNotebooks.map((nb) => (
                        <button
                          key={nb.id}
                          type="button"
                          data-testid={`sidebar-notebook-item-${nb.id}`}
                          onClick={() => {
                            onSelectNotebook(nb.id);
                            onCloseMobileDrawer();
                          }}
                          className="w-full text-start flex items-center justify-between gap-2 h-[33px] px-2.5 rounded-lg text-[13px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                        >
                          <span className="flex items-center gap-2.5 min-w-0">
                            <BookMarked className="w-[14px] h-[14px] text-[var(--text-muted)] shrink-0" strokeWidth={1.6} />
                            <span className="truncate">{nb.name}</span>
                          </span>
                          {(nb.conversation_count > 0 || nb.file_count > 0) && (
                            <span className="text-[10px] font-mono text-[var(--text-muted)] shrink-0">
                              {nb.conversation_count}c · {nb.file_count}f
                            </span>
                          )}
                        </button>
                      ))}
                    </div>
                  )}
                </CollapsibleSection>

                <button
                  type="button"
                  onClick={() => {
                    setNotebookFilter('');
                    setAllNotebooksOpen(true);
                  }}
                  data-testid="sidebar-all-notebooks-btn"
                  className="w-full flex items-center justify-between gap-2 h-[33px] px-2.5 rounded-lg text-[13px] font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <MoreHorizontal className="w-[15px] h-[15px] text-[var(--text-muted)] shrink-0" strokeWidth={1.7} />
                    <span className="truncate">All notebooks</span>
                  </span>
                  {notebooks.length > 0 && (
                    <span
                      data-testid="sidebar-all-notebooks-count"
                      className="px-1.5 py-0.5 rounded-full text-[10px] font-mono tabular-nums bg-[var(--bg-l2)] text-[var(--text-muted)] shrink-0"
                    >
                      {notebooks.length}
                    </span>
                  )}
                </button>
              </div>
            </section>
          </>
        )}

        {/* Chats List (Date-Grouped Recency History) */}
        <div className="pt-1">
          <div className="flex items-center justify-between px-1.5">
            <button
              type="button"
              onClick={onToggleChatsSection}
              aria-expanded={chatsSectionOpen}
              className="flex items-center gap-1 px-1 py-1 rounded-md text-[11px] font-medium text-[var(--text-muted)] hover:text-[var(--text-primary)] transition-colors"
            >
              <ChevronRight
                className={`w-3 h-3 transition-transform duration-150 rtl:-scale-x-100 ${
                  chatsSectionOpen ? 'rotate-90 rtl:-rotate-90' : ''
                }`}
              />
              <span>{activeNotebookId != null ? 'Notebook Chats' : 'Chats'}</span>
            </button>
          </div>

          <CollapsibleSection isOpen={chatsSectionOpen}>
            {filteredConvs.length === 0 ? (
              <div className="px-3 py-5 text-center text-xs text-[var(--text-muted)]">
                {activeNotebookId != null
                  ? 'No chats in this Notebook yet.'
                  : 'No conversations yet. Start a new chat above.'}
              </div>
            ) : (
              <div>
                {Object.entries(groupedConvs).map(([groupName, items]) => {
                  if (items.length === 0) return null;
                  return (
                    <div key={groupName}>
                      <div className="text-[11px] font-medium text-[var(--text-muted)] px-2.5 pt-4 pb-1.5">
                        {groupName}
                      </div>
                      <div className="space-y-0.5">
                        {items.map((conv) => {
                          const isActive = conv.id === activeConvId;
                          const isStreamingRow =
                            activeStreamIds.includes(conv.id) || (isGenerating && isActive);
                          const isEditing = renamingConvId === conv.id;
                          const isMoveOpen = moveMenuConvId === conv.id;
                          return (
                            <div key={conv.id} className="relative group">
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
                                className={`relative flex items-center gap-2 px-2.5 py-2 rounded-lg text-[13.5px] leading-5 cursor-pointer transition-colors ${
                                  isActive
                                    ? 'bg-[var(--bg-l2)] text-[var(--text-primary)] font-medium'
                                    : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)]'
                                }`}
                              >
                                {isActive && (
                                  <span
                                    aria-hidden="true"
                                    className="w-[3px] h-4 rounded-full bg-[var(--accent-fill)] shrink-0"
                                  />
                                )}
                                <div className="min-w-0 flex-1">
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
                                      className="w-full bg-transparent outline-none border-b border-[var(--accent-fill)] text-[13.5px] text-[var(--text-primary)]"
                                    />
                                  ) : (
                                    <span className="block truncate">{conv.title}</span>
                                  )}
                                </div>
                                {isStreamingRow && !isEditing && (
                                  <Loader2
                                    data-testid={`sidebar-spinner-${conv.id}`}
                                    aria-label="Generating response"
                                    className="w-3.5 h-3.5 animate-spin text-[var(--accent-text)] shrink-0"
                                  />
                                )}

                                {!isEditing && (
                                  <div
                                    className={`absolute inset-y-0 end-1 flex items-center gap-0.5 ps-6 pe-1 rounded-e-lg transition-opacity opacity-0 group-hover:opacity-100 focus-within:opacity-100 ${
                                      isActive
                                        ? 'bg-gradient-to-l from-[var(--bg-l2)] via-[var(--bg-l2)] to-transparent'
                                        : 'bg-gradient-to-l from-[var(--bg-l2)] via-[var(--bg-l2)] to-transparent'
                                    }`}
                                  >
                                    <MenuRoot
                                      modal={false}
                                      open={isMoveOpen}
                                      onOpenChange={(next) =>
                                        setMoveMenuConvId(next ? conv.id : null)
                                      }
                                    >
                                      <MenuTrigger
                                        onClick={(e) => e.stopPropagation()}
                                        className="p-1 rounded-md text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                                        aria-label="Move to Notebook"
                                        title="Move to Notebook"
                                      >
                                        <FolderInput className="w-3.5 h-3.5" />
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
                                      className="p-1 rounded-md text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                                      aria-label="Rename conversation"
                                      title="Rename"
                                    >
                                      <Pencil className="w-3.5 h-3.5" />
                                    </button>
                                    <button
                                      type="button"
                                      onClick={(e) => {
                                        e.stopPropagation();
                                        onDeleteConversation(e, conv.id);
                                      }}
                                      className="p-1 rounded-md text-[var(--text-muted)] hover:text-[var(--danger)] hover:bg-[var(--bg-l3)] transition-colors"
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

      {/* Clean Bottom-Left Utility Footer: Update Pill + Version Chip + Settings + Theme */}
      <div className="p-2.5 border-t border-[var(--border-subtle)] space-y-1.5">
        {!routerOnline && (
          <div className="flex items-center gap-2 px-2.5 py-1.5 rounded-lg bg-[var(--bg-l2)] text-[11px] text-[var(--warning)]">
            <span className="w-1.5 h-1.5 rounded-full bg-[var(--warning)] shrink-0" />
            <span className="truncate">Model Router offline</span>
          </div>
        )}

        {updater &&
          (updater.pendingActiveWorkConfirm ||
            updater.phase === 'ready' ||
            updater.phase === 'downloading' ||
            (updater.phase === 'available' && !updater.dismissedForSession)) && (
            <UpdateStatusPill
              currentVersion={updater.currentVersion}
              phase={updater.phase}
              availableVersion={updater.availableVersion}
              downloadPercent={updater.downloadPercent}
              dismissedForSession={updater.dismissedForSession}
              pendingActiveWorkConfirm={updater.pendingActiveWorkConfirm}
              hasActiveWork={isGenerating || hasActiveBackgroundTasks}
              onOpenAbout={() => (onOpenAboutSettings ? onOpenAboutSettings() : onOpenSettings?.())}
              onDownloadUpdate={() => void updater.downloadUpdate()}
              onRequestInstall={(active) => void updater.requestInstall(active)}
              onConfirmInstallNow={() => void updater.confirmInstallNow()}
              onCancelInstallConfirm={updater.cancelInstallConfirm}
              onDismissPill={updater.dismissPill}
            />
          )}

        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={onOpenSettings}
            aria-label="Open Settings"
            title="Settings (Ctrl+,)"
            className="flex-1 min-w-0 flex items-center justify-between px-2.5 py-2 rounded-xl text-[13px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-l2)] border border-transparent hover:border-[var(--border-subtle)] transition-colors"
          >
            <span className="flex items-center gap-2 min-w-0">
              <Settings className="w-4 h-4 text-[var(--accent-text)] shrink-0" strokeWidth={1.7} />
              <span className="truncate">Settings</span>
            </span>
          </button>

          {updater &&
            !(updater.pendingActiveWorkConfirm ||
              updater.phase === 'ready' ||
              updater.phase === 'downloading' ||
              (updater.phase === 'available' && !updater.dismissedForSession)) && (
              <UpdateStatusPill
                currentVersion={updater.currentVersion}
                phase={updater.phase}
                availableVersion={updater.availableVersion}
                downloadPercent={updater.downloadPercent}
                dismissedForSession={updater.dismissedForSession}
                pendingActiveWorkConfirm={updater.pendingActiveWorkConfirm}
                hasActiveWork={isGenerating || hasActiveBackgroundTasks}
                onOpenAbout={() => (onOpenAboutSettings ? onOpenAboutSettings() : onOpenSettings?.())}
                onDownloadUpdate={() => void updater.downloadUpdate()}
                onRequestInstall={(active) => void updater.requestInstall(active)}
                onConfirmInstallNow={() => void updater.confirmInstallNow()}
                onCancelInstallConfirm={updater.cancelInstallConfirm}
                onDismissPill={updater.dismissPill}
              />
            )}

          <button
            type="button"
            onClick={onToggleTheme}
            aria-label={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
            title={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
            className="flex items-center justify-center w-9 h-9 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] border border-transparent hover:border-[var(--border-subtle)] transition-colors shrink-0"
          >
            {isDark ? (
              <Sun className="w-4 h-4 text-[var(--warning)]" strokeWidth={1.7} />
            ) : (
              <Moon className="w-4 h-4 text-[var(--text-secondary)]" strokeWidth={1.7} />
            )}
          </button>
        </div>

        {showLogout && onLogout && (
          <button
            type="button"
            onClick={onLogout}
            className="w-full flex items-center justify-center gap-1.5 py-1.5 px-2.5 rounded-xl text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:text-[var(--danger)] text-[var(--text-secondary)] transition-colors"
            title={`Lock ${BRAND.display_name} & sign out of this session`}
          >
            <Lock className="w-3.5 h-3.5" />
            <span>Lock / Sign Out</span>
          </button>
        )}
      </div>
    </div>
  );

  const renderSlimRail = () => (
    <div
      data-testid="sidebar-slim-rail"
      className="flex flex-col items-center h-full w-[56px] py-3 gap-1.5 select-none"
    >
      {onOpenSidebar && (
        <button
          type="button"
          onClick={onOpenSidebar}
          className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
          aria-label="Expand sidebar"
          title="Expand sidebar"
        >
          <PanelLeftOpen className="w-[18px] h-[18px] rtl:-scale-x-100" strokeWidth={1.7} />
        </button>
      )}
      <button
        type="button"
        onClick={onNewChat}
        className="p-2 rounded-xl bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] border border-[var(--border-subtle)] text-[var(--accent-text)] transition-colors"
        aria-label="New Chat"
        title="New Chat (Ctrl+N)"
      >
        <SquarePen className="w-[17px] h-[17px]" strokeWidth={1.75} />
      </button>
      <button
        type="button"
        onClick={onOpenCommandPalette}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Search (Ctrl+K)"
        title="Search chats (Ctrl+K)"
      >
        <Search className="w-[17px] h-[17px]" strokeWidth={1.7} />
      </button>

      <div className="w-6 h-px bg-[var(--border-subtle)] my-1.5" />

      <button
        type="button"
        onClick={onOpenMemoryDrawer}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Memory"
        title="Memory"
      >
        <BookOpen className="w-[17px] h-[17px]" strokeWidth={1.6} />
      </button>
      <button
        type="button"
        onClick={onOpenKnowledgeDrawer}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Files"
        title="Files"
      >
        <FolderOpen className="w-[17px] h-[17px]" strokeWidth={1.6} />
      </button>
      <button
        type="button"
        onClick={onOpenConnectorsDrawer}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Connectors"
        title="Connectors"
      >
        <Plug className="w-[17px] h-[17px]" strokeWidth={1.6} />
      </button>
      <button
        type="button"
        onClick={onOpenTasksDrawer}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Tasks"
        title="Tasks"
      >
        <CalendarClock className="w-[17px] h-[17px]" strokeWidth={1.6} />
      </button>
      <button
        type="button"
        onClick={() => {
          setNotebookFilter('');
          setAllNotebooksOpen(true);
        }}
        className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
        aria-label="Notebooks"
        title="Notebooks"
      >
        <BookMarked className="w-[17px] h-[17px]" strokeWidth={1.6} />
      </button>

      <div className="mt-auto flex flex-col items-center gap-1.5">
        <button
          type="button"
          onClick={onToggleTheme}
          className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
          aria-label={isDark ? 'Switch to light theme' : 'Switch to dark theme'}
          title={isDark ? 'Light theme' : 'Dark theme'}
        >
          {isDark ? (
            <Sun className="w-[17px] h-[17px] text-[var(--warning)]" strokeWidth={1.7} />
          ) : (
            <Moon className="w-[17px] h-[17px]" strokeWidth={1.7} />
          )}
        </button>
        <button
          type="button"
          onClick={onOpenSettings}
          className="p-2 rounded-xl text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
          aria-label="Open Settings"
          title="Settings (Ctrl+,)"
        >
          <Settings className="w-[17px] h-[17px] text-[var(--accent-text)]" strokeWidth={1.7} />
        </button>
      </div>
    </div>
  );

  return (
    <>
      {/* Desktop Left Sidebar (Expanded 240-360px OR 56px Slim Icon Rail) */}
      <aside
        style={{ width: sidebarOpen ? `${sidebarWidth}px` : '56px' }}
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
              onDoubleClick={() => setSidebarWidth(264)}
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

      {/* All Notebooks Drawer */}
      <DrawerRoot open={allNotebooksOpen} onOpenChange={setAllNotebooksOpen}>
        <DrawerPortal>
          <DrawerBackdrop />
          <DrawerPopup className="max-w-md" data-testid="all-notebooks-drawer">
            <div className="flex items-center justify-between px-5 py-4 border-b border-[var(--border-subtle)]">
              <div className="flex items-center gap-2.5">
                <BookMarked className="w-4 h-4 text-[var(--accent-text)]" />
                <DrawerTitle className="text-sm font-semibold text-[var(--text-primary)]">
                  All Notebooks ({notebooks.length})
                </DrawerTitle>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => {
                    setAllNotebooksOpen(false);
                    onCreateNotebook();
                  }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>New</span>
                </button>
                <button
                  type="button"
                  onClick={() => setAllNotebooksOpen(false)}
                  aria-label="Close all notebooks drawer"
                  className="p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)]"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            <div className="p-4 space-y-3 flex-1 overflow-y-auto opensolen-scrollbar">
              <input
                type="search"
                value={notebookFilter}
                onChange={(e) => setNotebookFilter(e.target.value)}
                placeholder="Filter notebooks…"
                aria-label="Filter notebooks"
                className="w-full rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-3 py-1.5 text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)]"
              />

              {filteredDrawerNotebooks.length === 0 ? (
                <div className="py-10 text-center text-xs text-[var(--text-muted)]">
                  {notebooks.length === 0
                    ? 'No notebooks yet. Create your first notebook to group chats and permanent files.'
                    : 'No notebooks match your filter.'}
                </div>
              ) : (
                <div className="space-y-2">
                  {filteredDrawerNotebooks.map((nb) => (
                    <div
                      key={nb.id}
                      className="flex items-center justify-between gap-2 p-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] transition-colors"
                    >
                      <button
                        type="button"
                        onClick={() => {
                          setAllNotebooksOpen(false);
                          onSelectNotebook(nb.id);
                          onCloseMobileDrawer();
                        }}
                        className="flex-1 min-w-0 text-start"
                      >
                        <div className="text-xs font-semibold text-[var(--text-primary)] truncate">
                          {nb.name}
                        </div>
                        {nb.description && (
                          <div className="text-[11px] text-[var(--text-secondary)] line-clamp-1 mt-0.5">
                            {nb.description}
                          </div>
                        )}
                        <div className="text-[10px] font-mono text-[var(--text-muted)] mt-1">
                          {nb.conversation_count} chats · {nb.file_count} files
                        </div>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setAllNotebooksOpen(false);
                          onEditNotebook(nb);
                        }}
                        aria-label={`Edit ${nb.name}`}
                        title="Edit notebook"
                        className="p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l1)] shrink-0"
                      >
                        <SlidersHorizontal className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </DrawerPopup>
        </DrawerPortal>
      </DrawerRoot>
    </>
  );
};
