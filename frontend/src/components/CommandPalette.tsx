import React, { useEffect, useMemo, useRef, useState } from 'react';
import { BRAND } from '../config/brand';
import {
  BookMarked,
  BookmarkPlus,
  BookOpen,
  Bot,
  CalendarClock,
  Download,
  FileCode2,
  Flame,
  FolderOpen,
  Home,
  Loader2,
  MessageSquare,
  Moon,
  Plug,
  Plus,
  Search,
  Sun,
  X,
} from 'lucide-react';
import {
  NotebookSummary,
  SearchMessageHit,
  searchMessages,
} from '../api/opensolen';
import { UIConversation } from '../types/chat';
import {
  DialogBackdrop,
  DialogPopup,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from './ui/Dialog';

interface CommandPaletteProps {
  isOpen: boolean;
  onClose: () => void;
  isDark: boolean;
  conversations: UIConversation[];
  notebooks: NotebookSummary[];
  activeConversation: UIConversation | null;
  agentMode: boolean;
  deepResearch?: boolean;
  escalate: boolean;
  onNewChat: () => void;
  onOpenDashboard?: () => void;
  onToggleTheme: () => void;
  onToggleAgentMode: () => void;
  onToggleDeepResearch?: () => void;
  onToggleEscalate: () => void;
  onExportChat: (format: 'md' | 'pdf') => void;
  onExtractMemory?: () => void;
  onSelectConversation: (convId: string, messageId?: number) => void;
  onSelectNotebook: (nbId: number) => void;
  onOpenMemoryDrawer: () => void;
  onOpenKnowledgeDrawer: () => void;
  onOpenConnectorsDrawer: () => void;
  onOpenTasksDrawer: () => void;
}

interface PaletteEntry {
  id: string;
  section: string;
  label: string;
  subtitle?: string;
  snippetHtml?: string;
  badge?: string;
  icon: React.ReactNode;
  onSelect: () => void;
}

/**
 * Safely render FTS5 `<mark>...</mark>` highlight tags as React elements
 * without using dangerouslySetInnerHTML.
 */
function renderHighlightedSnippet(snippet: string, isDark: boolean): React.ReactNode {
  const parts = snippet.split(/(<mark>[\s\S]*?<\/mark>)/gi);
  return parts.map((part, idx) => {
    const match = part.match(/^<mark>([\s\S]*?)<\/mark>$/i);
    if (match) {
      return (
        <mark
          key={idx}
          className={`px-0.5 rounded font-medium ${
            isDark
              ? 'bg-indigo-500/30 text-indigo-200'
              : 'bg-indigo-100 text-indigo-900'
          }`}
        >
          {match[1]}
        </mark>
      );
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({
  isOpen,
  onClose,
  isDark,
  conversations,
  notebooks,
  activeConversation,
  agentMode,
  deepResearch = false,
  escalate,
  onNewChat,
  onOpenDashboard,
  onToggleTheme,
  onToggleAgentMode,
  onToggleDeepResearch,
  onToggleEscalate,
  onExportChat,
  onExtractMemory,
  onSelectConversation,
  onSelectNotebook,
  onOpenMemoryDrawer,
  onOpenKnowledgeDrawer,
  onOpenConnectorsDrawer,
  onOpenTasksDrawer,
}) => {
  const [query, setQuery] = useState('');
  const [ftsResults, setFtsResults] = useState<SearchMessageHit[]>([]);
  const [searchingFts, setSearchingFts] = useState(false);
  const [selectedIndex, setSelectedIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (isOpen) {
      setQuery('');
      setFtsResults([]);
      setSelectedIndex(0);
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [isOpen]);

  // Debounced live FTS5 cross-chat search
  useEffect(() => {
    if (!isOpen) return;
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setFtsResults([]);
      setSearchingFts(false);
      return;
    }

    const controller = new AbortController();
    setSearchingFts(true);
    const timer = window.setTimeout(() => {
      searchMessages(trimmed, { limit: 12, signal: controller.signal })
        .then((hits) => {
          setFtsResults(hits);
        })
        .catch(() => {
          // Ignore aborted/failed search
        })
        .finally(() => {
          if (!controller.signal.aborted) {
            setSearchingFts(false);
          }
        });
    }, 180);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [isOpen, query]);

  const entries: PaletteEntry[] = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list: PaletteEntry[] = [];

    // 1. Live FTS5 Message Matches
    for (const hit of ftsResults) {
      list.push({
        id: `fts-${hit.message_id}`,
        section: 'Message Matches (FTS5)',
        label: hit.conversation_title || 'New Conversation',
        snippetHtml: hit.snippet,
        badge: hit.role === 'user' ? 'You' : BRAND.display_name,
        icon: <Search className="w-3.5 h-3.5 text-indigo-400" />,
        onSelect: () => {
          onSelectConversation(hit.conversation_id, hit.message_id);
          onClose();
        },
      });
    }

    // 2. Quick Actions & Toggles
    const actions: PaletteEntry[] = [
      ...(onOpenDashboard
        ? [
            {
              id: 'action-dashboard',
              section: 'Actions & Toggles',
              label: 'Open Dashboard',
              subtitle: `Return to ${BRAND.display_name} Home Dashboard & live overview`,
              icon: <Home className="w-3.5 h-3.5 text-indigo-400" />,
              onSelect: () => {
                onOpenDashboard();
                onClose();
              },
            },
          ]
        : []),
      {
        id: 'action-new-chat',
        section: 'Actions & Toggles',
        label: 'New Chat',
        subtitle: 'Start a fresh conversation',
        icon: <Plus className="w-3.5 h-3.5 text-indigo-400" />,
        onSelect: () => {
          onNewChat();
          onClose();
        },
      },
      {
        id: 'action-theme',
        section: 'Actions & Toggles',
        label: `Switch to ${isDark ? 'Light' : 'Dark'} Theme`,
        subtitle: 'Toggle appearance mode',
        icon: isDark ? (
          <Sun className="w-3.5 h-3.5 text-amber-300" />
        ) : (
          <Moon className="w-3.5 h-3.5 text-indigo-500" />
        ),
        onSelect: () => {
          onToggleTheme();
          onClose();
        },
      },
      {
        id: 'action-agent',
        section: 'Actions & Toggles',
        label: `${agentMode ? 'Disable' : 'Enable'} Agent Mode`,
        subtitle: 'Autonomous multi-step tool loop & live plan checklist',
        badge: agentMode ? 'ON' : 'OFF',
        icon: <Bot className="w-3.5 h-3.5 text-sky-400" />,
        onSelect: () => {
          onToggleAgentMode();
          onClose();
        },
      },
      ...(onToggleDeepResearch
        ? [
            {
              id: 'action-deep-research',
              section: 'Actions & Toggles',
              label: `${deepResearch ? 'Disable' : 'Enable'} Deep Research Mode`,
              subtitle: 'Parallel multi-query web search & cited Markdown report',
              badge: deepResearch ? 'ON' : 'OFF',
              icon: <Search className="w-3.5 h-3.5 text-emerald-400" />,
              onSelect: () => {
                onToggleDeepResearch();
                onClose();
              },
            },
          ]
        : []),
      {
        id: 'action-escalate',
        section: 'Actions & Toggles',
        label: `${escalate ? 'Disable' : 'Enable'} Heavy / Escalate Tier`,
        subtitle: 'Upgrade model routing to high-capability tier on demand',
        badge: escalate ? 'ON' : 'OFF',
        icon: <Flame className="w-3.5 h-3.5 text-amber-400" />,
        onSelect: () => {
          onToggleEscalate();
          onClose();
        },
      },
    ];

    if (activeConversation) {
      if (onExtractMemory && !activeConversation.id.startsWith('temp-')) {
        actions.push({
          id: 'action-extract-memory',
          section: 'Actions & Toggles',
          label: 'Extract Memory from Current Chat',
          subtitle: 'Preview & save durable facts to Basic Memory',
          icon: <BookmarkPlus className="w-3.5 h-3.5 text-sky-400" />,
          onSelect: () => {
            onExtractMemory();
            onClose();
          },
        });
      }
      actions.push(
        {
          id: 'action-export-md',
          section: 'Actions & Toggles',
          label: 'Export Current Chat as Markdown (.md)',
          subtitle: activeConversation.title,
          icon: <FileCode2 className="w-3.5 h-3.5 text-sky-400" />,
          onSelect: () => {
            onExportChat('md');
            onClose();
          },
        },
        {
          id: 'action-export-pdf',
          section: 'Actions & Toggles',
          label: 'Export Current Chat as PDF (.pdf)',
          subtitle: activeConversation.title,
          icon: <Download className="w-3.5 h-3.5 text-rose-400" />,
          onSelect: () => {
            onExportChat('pdf');
            onClose();
          },
        }
      );
    }

    for (const a of actions) {
      if (
        !q ||
        a.label.toLowerCase().includes(q) ||
        (a.subtitle && a.subtitle.toLowerCase().includes(q))
      ) {
        list.push(a);
      }
    }

    // 3. Drawers
    const drawers: PaletteEntry[] = [
      {
        id: 'drawer-memory',
        section: 'Drawers',
        label: 'Open Memory Drawer',
        subtitle: 'Browse & edit Basic Memory MCP notes',
        icon: <BookOpen className="w-3.5 h-3.5 text-sky-400" />,
        onSelect: () => {
          onOpenMemoryDrawer();
          onClose();
        },
      },
      {
        id: 'drawer-files',
        section: 'Drawers',
        label: 'Open Files / Knowledge Drawer',
        subtitle: 'Manage indexed PDFs, Markdown & RAG files',
        icon: <FolderOpen className="w-3.5 h-3.5 text-indigo-400" />,
        onSelect: () => {
          onOpenKnowledgeDrawer();
          onClose();
        },
      },
      {
        id: 'drawer-connectors',
        section: 'Drawers',
        label: 'Open Connectors Drawer',
        subtitle: 'Manage MCP v2 tool servers & policy',
        icon: <Plug className="w-3.5 h-3.5 text-emerald-400" />,
        onSelect: () => {
          onOpenConnectorsDrawer();
          onClose();
        },
      },
      {
        id: 'drawer-tasks',
        section: 'Drawers',
        label: 'Open Background & Scheduled Tasks',
        subtitle: 'View, run, or schedule autonomous tasks',
        icon: <CalendarClock className="w-3.5 h-3.5 text-sky-400" />,
        onSelect: () => {
          onOpenTasksDrawer();
          onClose();
        },
      },
    ];

    for (const d of drawers) {
      if (
        !q ||
        d.label.toLowerCase().includes(q) ||
        (d.subtitle && d.subtitle.toLowerCase().includes(q))
      ) {
        list.push(d);
      }
    }

    // 4. Notebooks
    const matchingNotebooks = notebooks.filter(
      (nb) =>
        !q ||
        nb.name.toLowerCase().includes(q) ||
        nb.description.toLowerCase().includes(q)
    );
    for (const nb of matchingNotebooks.slice(0, 6)) {
      list.push({
        id: `nb-${nb.id}`,
        section: 'Notebooks',
        label: nb.name,
        subtitle: nb.description || `${nb.conversation_count} chats · ${nb.file_count} files`,
        icon: <BookMarked className="w-3.5 h-3.5 text-indigo-400" />,
        onSelect: () => {
          onSelectNotebook(nb.id);
          onClose();
        },
      });
    }

    // 5. Recent Chats
    const matchingChats = conversations.filter(
      (c) => !q || c.title.toLowerCase().includes(q)
    );
    for (const conv of matchingChats.slice(0, 8)) {
      list.push({
        id: `chat-${conv.id}`,
        section: 'Chats',
        label: conv.title,
        subtitle: conv.updatedAt,
        icon: <MessageSquare className="w-3.5 h-3.5 text-zinc-400" />,
        onSelect: () => {
          onSelectConversation(conv.id);
          onClose();
        },
      });
    }

    return list;
  }, [
    activeConversation,
    agentMode,
    conversations,
    escalate,
    ftsResults,
    isDark,
    notebooks,
    onClose,
    onExportChat,
    onExtractMemory,
    onNewChat,
    onOpenDashboard,
    onOpenConnectorsDrawer,
    onOpenKnowledgeDrawer,
    onOpenMemoryDrawer,
    onOpenTasksDrawer,
    onSelectConversation,
    onSelectNotebook,
    onToggleAgentMode,
    onToggleEscalate,
    onToggleTheme,
    query,
  ]);

  useEffect(() => {
    setSelectedIndex(0);
  }, [entries.length, query]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setSelectedIndex((prev) => (entries.length > 0 ? (prev + 1) % entries.length : 0));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setSelectedIndex((prev) =>
        entries.length > 0 ? (prev - 1 + entries.length) % entries.length : 0
      );
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const active = entries[selectedIndex];
      if (active) {
        active.onSelect();
      }
    }
  };

  let lastSection = '';
  const activeOptionId = entries[selectedIndex]?.id;

  return (
    <DialogRoot
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogPortal>
        <DialogBackdrop />
        <DialogPopup
          onKeyDown={handleKeyDown}
          className="top-[12vh] translate-y-0"
        >
          <DialogTitle className="sr-only">Command Palette and Search</DialogTitle>
        {/* Search Input */}
        <div className="flex items-center gap-3 px-4 py-3.5 border-b border-[var(--border-subtle)]">
          <Search className="w-4 h-4 text-[var(--accent-text)] shrink-0" />
          <input
            ref={inputRef}
            type="text"
            role="combobox"
            aria-expanded={entries.length > 0}
            aria-controls="command-palette-listbox"
            aria-activedescendant={activeOptionId}
            aria-autocomplete="list"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search messages across all chats, jump to notebooks, or run a command..."
            className="w-full bg-transparent text-sm text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none"
          />
          {searchingFts && (
            <Loader2 className="w-4 h-4 animate-spin text-[var(--accent-text)] shrink-0" />
          )}
          {query && (
            <button
              type="button"
              onClick={() => setQuery('')}
              className="p-1 rounded-md text-[var(--text-muted)] hover:text-[var(--text-primary)]"
              aria-label="Clear search"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
          <kbd className="text-[10px] font-mono px-1.5 py-0.5 rounded border border-[var(--border-subtle)] bg-[var(--bg-l3)] text-[var(--text-secondary)] shrink-0">
            ESC
          </kbd>
        </div>

        {/* Results List */}
        <div
          id="command-palette-listbox"
          role="listbox"
          aria-label="Command palette results"
          ref={listRef}
          className="max-h-[60vh] overflow-y-auto opensolen-scrollbar p-2 space-y-0.5"
        >
          {entries.length === 0 ? (
            <div
              className={`py-10 text-center text-xs ${
                isDark ? 'text-zinc-500' : 'text-slate-400'
              }`}
            >
              No matching messages, chats, or commands.
            </div>
          ) : (
            entries.map((entry, idx) => {
              const showSection = entry.section !== lastSection;
              lastSection = entry.section;
              const isSelected = idx === selectedIndex;
              return (
                <React.Fragment key={entry.id}>
                  {showSection && (
                    <div
                      className={`px-2.5 pt-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider ${
                        isDark ? 'text-zinc-500' : 'text-slate-400'
                      }`}
                    >
                      {entry.section}
                    </div>
                  )}
                  <button
                    id={entry.id}
                    role="option"
                    aria-selected={isSelected}
                    type="button"
                    onMouseEnter={() => setSelectedIndex(idx)}
                    onClick={entry.onSelect}
                    className={`w-full flex items-start gap-3 px-3 py-2.5 rounded-xl text-start transition-colors ${
                      isSelected
                        ? isDark
                          ? 'bg-indigo-500/15 text-white'
                          : 'bg-indigo-50 text-slate-900'
                        : isDark
                        ? 'text-zinc-300 hover:bg-white/[0.04]'
                        : 'text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    <div
                      className={`mt-0.5 p-1.5 rounded-lg shrink-0 ${
                        isDark ? 'bg-white/[0.05]' : 'bg-slate-100'
                      }`}
                    >
                      {entry.icon}
                    </div>
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-medium truncate">
                          {entry.label}
                        </span>
                        {entry.badge && (
                          <span
                            className={`text-[10px] font-mono px-1.5 py-0.2 rounded-md border shrink-0 ${
                              isDark
                                ? 'bg-white/[0.05] border-white/[0.1] text-zinc-300'
                                : 'bg-slate-100 border-slate-200 text-slate-600'
                            }`}
                          >
                            {entry.badge}
                          </span>
                        )}
                      </div>
                      {entry.snippetHtml ? (
                        <div
                          className={`text-[11px] mt-0.5 line-clamp-2 leading-relaxed ${
                            isDark ? 'text-zinc-400' : 'text-slate-600'
                          }`}
                        >
                          {renderHighlightedSnippet(entry.snippetHtml, isDark)}
                        </div>
                      ) : (
                        entry.subtitle && (
                          <div
                            className={`text-[11px] mt-0.5 truncate ${
                              isDark ? 'text-zinc-500' : 'text-slate-500'
                            }`}
                          >
                            {entry.subtitle}
                          </div>
                        )
                      )}
                    </div>
                  </button>
                </React.Fragment>
              );
            })
          )}
        </div>

        {/* Footer Hints */}
        <div
          className={`flex items-center justify-between px-4 py-2 border-t text-[11px] ${
            isDark
              ? 'border-white/[0.07] bg-white/[0.02] text-zinc-500'
              : 'border-slate-200 bg-slate-50 text-slate-500'
          }`}
        >
          <div className="flex items-center gap-3">
            <span>↑↓ Navigate</span>
            <span>↵ Select</span>
            <span>Esc Close</span>
          </div>
          <span>SQLite FTS5 Search</span>
        </div>
        </DialogPopup>
      </DialogPortal>
    </DialogRoot>
  );
};
