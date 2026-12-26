import React, { useCallback, useEffect, useState } from 'react';
import {
  BookOpen,
  FilePlus2,
  FileText,
  Loader2,
  RefreshCw,
  Save,
  Search,
  Settings,
  Trash2,
  X,
} from 'lucide-react';
import {
  MemoryNoteSummary,
  MemoryStatus,
  deleteMemoryNote,
  fetchMemoryNote,
  fetchMemoryNotes,
  fetchPersonalMemories,
  reconnectMemoryMcp,
  saveMemoryNote,
} from '../api/opensolen';
import {
  DrawerBackdrop,
  DrawerPopup,
  DrawerPortal,
  DrawerRoot,
  DrawerTitle,
} from './ui/Drawer';

interface MemoryDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  isDark: boolean;
  memoryStatus: MemoryStatus | null;
  onStatusChange: (status: MemoryStatus) => void;
  onToast: (message: string) => void;
  onOpenPrivacySettings?: () => void;
  refreshTrigger?: number;
}

export const MemoryDrawer: React.FC<MemoryDrawerProps> = ({
  isOpen,
  onClose,
  isDark,
  memoryStatus,
  onStatusChange,
  onToast,
  onOpenPrivacySettings,
  refreshTrigger = 0,
}) => {
  const [adaptiveMemoryActive, setAdaptiveMemoryActive] = useState(true);

  // Markdown Notes Vault State
  const [notes, setNotes] = useState<MemoryNoteSummary[]>([]);
  const [query, setQuery] = useState('');
  const [loadingList, setLoadingList] = useState(false);
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [draftPath, setDraftPath] = useState('');
  const [draftContent, setDraftContent] = useState('');
  const [isNewNote, setIsNewNote] = useState(false);
  const [loadingNote, setLoadingNote] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [reconnecting, setReconnecting] = useState(false);
  const [dirty, setDirty] = useState(false);

  const loadAdaptiveStatus = useCallback(async () => {
    try {
      const data = await fetchPersonalMemories();
      if (data?.settings) {
        const active =
          Boolean(data.settings.cross_chat_memory_enabled) ||
          Boolean(data.settings.personal_intelligence_enabled);
        setAdaptiveMemoryActive(active);
      }
    } catch {
      // Quiet fallback when offline
    }
  }, []);

  const loadNotes = useCallback(
    async (searchText?: string) => {
      setLoadingList(true);
      try {
        const list = await fetchMemoryNotes(searchText);
        setNotes(list);
      } catch {
        onToast('Failed to load memory notes');
      } finally {
        setLoadingList(false);
      }
    },
    [onToast]
  );

  useEffect(() => {
    if (!isOpen) return;
    void loadAdaptiveStatus();
  }, [isOpen, loadAdaptiveStatus, refreshTrigger]);

  useEffect(() => {
    if (!isOpen) return;
    const timer = setTimeout(() => {
      void loadNotes(query);
    }, 150);
    return () => clearTimeout(timer);
  }, [isOpen, query, loadNotes, refreshTrigger]);

  const handleSelectNote = async (notePath: string) => {
    setLoadingNote(true);
    setIsNewNote(false);
    setSelectedPath(notePath);
    setDraftPath(notePath);
    try {
      const detail = await fetchMemoryNote(notePath);
      setDraftContent(detail.content);
      setDirty(false);
    } catch {
      onToast('Could not read memory note');
    } finally {
      setLoadingNote(false);
    }
  };

  const handleNewNote = () => {
    const slug = `note-${new Date().toISOString().slice(0, 10)}.md`;
    setIsNewNote(true);
    setSelectedPath(null);
    setDraftPath(slug);
    setDraftContent('# New Note\n\n');
    setDirty(true);
  };

  const handleSave = async () => {
    let targetPath = (isNewNote ? draftPath : selectedPath || draftPath).trim();
    if (!targetPath) {
      onToast('Enter a file path (e.g. projects/opensolen.md)');
      return;
    }
    if (!targetPath.toLowerCase().endsWith('.md')) {
      targetPath = `${targetPath}.md`;
      setDraftPath(targetPath);
    }

    setSaving(true);
    try {
      const saved = await saveMemoryNote(targetPath, draftContent);
      setSelectedPath(saved.path);
      setDraftPath(saved.path);
      setIsNewNote(false);
      setDirty(false);
      onToast(`Saved ${saved.path}`);
      await loadNotes(query);
    } catch (err) {
      onToast(`Save failed: ${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!selectedPath) return;
    setDeleting(true);
    try {
      await deleteMemoryNote(selectedPath);
      onToast(`Deleted ${selectedPath}`);
      setSelectedPath(null);
      setDraftPath('');
      setDraftContent('');
      setIsNewNote(false);
      setDirty(false);
      await loadNotes(query);
    } catch (err) {
      onToast(`Delete failed: ${(err as Error).message}`);
    } finally {
      setDeleting(false);
    }
  };

  const handleReconnect = async () => {
    setReconnecting(true);
    try {
      const status = await reconnectMemoryMcp();
      onStatusChange(status);
      onToast(
        status.connected
          ? `Memory engine synced (${status.tool_count} tools)`
          : 'Memory engine offline'
      );
    } catch {
      onToast('Reconnect request failed');
    } finally {
      setReconnecting(false);
    }
  };

  const connected = Boolean(memoryStatus?.connected ?? true);

  return (
    <DrawerRoot
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DrawerPortal>
        <DrawerBackdrop />
        <DrawerPopup className="max-w-4xl">
          {/* Header */}
          <div
            className={`flex items-center justify-between gap-3 px-5 py-4 border-b ${
              isDark ? 'border-white/[0.07]' : 'border-slate-200/80'
            }`}
          >
            <div className="flex items-center gap-3 min-w-0">
              <div
                className={`p-2 rounded-xl border ${
                  isDark
                    ? 'bg-indigo-500/10 border-indigo-500/20 text-indigo-300'
                    : 'bg-indigo-50 border-indigo-200 text-indigo-700'
                }`}
              >
                <BookOpen className="w-4 h-4" />
              </div>
              <div className="min-w-0">
                <DrawerTitle className="text-sm font-semibold tracking-tight">
                  Memory Notes
                </DrawerTitle>
                <p
                  className={`text-[11px] truncate mt-0.5 ${
                    isDark ? 'text-zinc-400' : 'text-slate-500'
                  }`}
                >
                  Local Markdown knowledge vault
                </p>
              </div>
            </div>

            <div className="flex items-center gap-2">
              {!connected && (
                <button
                  type="button"
                  onClick={() => void handleReconnect()}
                  disabled={reconnecting}
                  className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border transition-colors ${
                    isDark
                      ? 'bg-amber-500/10 hover:bg-amber-500/20 border-amber-500/30 text-amber-300'
                      : 'bg-amber-50 hover:bg-amber-100 border-amber-200 text-amber-800'
                  }`}
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${reconnecting ? 'animate-spin' : ''}`} />
                  <span>Sync</span>
                </button>
              )}

              <button
                type="button"
                onClick={onClose}
                className={`p-1.5 rounded-lg transition-colors ${
                  isDark
                    ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                    : 'text-slate-500 hover:text-slate-900 hover:bg-slate-200/70'
                }`}
                aria-label="Close memory drawer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>

          {/* Quiet Compact Adaptive Memory Status Bar */}
          <div
            data-testid="adaptive-memory-status-bar"
            className={`flex items-center justify-between gap-2 px-5 py-2 border-b text-xs ${
              isDark
                ? 'border-white/[0.07] bg-white/[0.015] text-zinc-300'
                : 'border-slate-200/80 bg-slate-50/80 text-slate-700'
            }`}
          >
            <div className="flex items-center gap-2 min-w-0">
              <span className="font-medium">Adaptive Memory</span>
              <span
                data-testid="adaptive-memory-status-badge"
                className={`inline-flex items-center gap-1.5 text-[11px] px-2 py-0.5 rounded-full border ${
                  adaptiveMemoryActive
                    ? isDark
                      ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-300'
                      : 'bg-emerald-50 border-emerald-200 text-emerald-700'
                    : isDark
                    ? 'bg-amber-500/10 border-amber-500/25 text-amber-300'
                    : 'bg-amber-50 border-amber-200 text-amber-700'
                }`}
              >
                <span
                  className={`w-1.5 h-1.5 rounded-full ${
                    adaptiveMemoryActive ? 'bg-emerald-400' : 'bg-amber-400'
                  }`}
                />
                {adaptiveMemoryActive ? 'Active' : 'Paused'}
              </span>
            </div>
            {onOpenPrivacySettings && (
              <button
                type="button"
                data-testid="memory-drawer-privacy-link"
                onClick={onOpenPrivacySettings}
                className={`inline-flex items-center gap-1 text-[11px] font-medium transition-colors ${
                  isDark
                    ? 'text-indigo-300 hover:text-indigo-200'
                    : 'text-indigo-700 hover:text-indigo-900'
                }`}
              >
                <Settings className="w-3 h-3" />
                <span>Settings → Privacy</span>
              </button>
            )}
          </div>

          {/* Markdown Notes Vault Split Pane */}
          <div className="flex-1 flex min-h-0 flex-col sm:flex-row">
            {/* Left Notes Column */}
            <div
              className={`w-full sm:w-72 shrink-0 flex flex-col border-b sm:border-b-0 sm:border-e max-h-64 sm:max-h-none ${
                isDark
                  ? 'border-white/[0.07] bg-[#0A0A0D]'
                  : 'border-slate-200/80 bg-[#F4F2EE]'
              }`}
            >
              <div className="p-3 space-y-2">
                <div className="flex items-center gap-1.5">
                  <div
                    className={`flex-1 flex items-center gap-2 px-2.5 py-1.5 rounded-xl border text-xs ${
                      isDark
                        ? 'bg-white/[0.03] border-white/[0.07] text-zinc-200'
                        : 'bg-white border-slate-200 text-slate-800'
                    }`}
                  >
                    <Search className="w-3.5 h-3.5 opacity-50 shrink-0" />
                    <input
                      type="text"
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="Search notes..."
                      aria-label="Search memory notes"
                      className="w-full bg-transparent outline-none placeholder:opacity-50"
                    />
                  </div>
                  <button
                    type="button"
                    onClick={handleNewNote}
                    title="New Markdown note"
                    aria-label="New Markdown note"
                    className="p-2 rounded-xl bg-indigo-600 text-white hover:bg-indigo-500"
                  >
                    <FilePlus2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              <div className="flex-1 overflow-y-auto px-2 pb-3 space-y-1 opensolen-scrollbar">
                {loadingList ? (
                  <div className="flex items-center justify-center py-6 opacity-50">
                    <Loader2 className="w-4 h-4 animate-spin" />
                  </div>
                ) : notes.length === 0 ? (
                  <div
                    className={`px-3 py-6 text-center text-xs ${
                      isDark ? 'text-zinc-500' : 'text-slate-500'
                    }`}
                  >
                    No Markdown notes yet.
                  </div>
                ) : (
                  notes.map((note) => {
                    const active = !isNewNote && selectedPath === note.path;
                    return (
                      <button
                        key={note.path}
                        type="button"
                        onClick={() => void handleSelectNote(note.path)}
                        className={`w-full text-start px-3 py-2 rounded-xl transition-all border ${
                          active
                            ? isDark
                              ? 'bg-white/[0.08] border-white/[0.1] text-white'
                              : 'bg-white border-slate-200 text-slate-900 shadow-sm'
                            : isDark
                            ? 'border-transparent text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100'
                            : 'border-transparent text-slate-600 hover:bg-slate-900/[0.04] hover:text-slate-900'
                        }`}
                      >
                        <div className="flex items-center gap-2">
                          <FileText
                            className={`w-3.5 h-3.5 shrink-0 ${
                              active ? 'text-indigo-400' : 'opacity-40'
                            }`}
                          />
                          <span className="text-xs font-medium truncate">{note.title}</span>
                        </div>
                        <div
                          className={`text-[10px] font-mono truncate mt-0.5 ps-5 ${
                            isDark ? 'text-zinc-500' : 'text-slate-400'
                          }`}
                        >
                          {note.path}
                        </div>
                      </button>
                    );
                  })
                )}
              </div>
            </div>

            {/* Right Markdown Editor Pane */}
            <div className="flex-1 flex flex-col min-w-0 min-h-0">
              {!selectedPath && !isNewNote ? (
                <div
                  className={`flex-1 flex flex-col items-center justify-center p-8 text-center ${
                    isDark ? 'text-zinc-500' : 'text-slate-400'
                  }`}
                >
                  <BookOpen className="w-8 h-8 mb-3 opacity-30" />
                  <p className="text-sm font-medium mb-1">
                    Select a note or create a new one
                  </p>
                  <p className="text-xs max-w-xs opacity-80">
                    Edits write directly to Markdown files in your local memory vault without spending LLM tokens.
                  </p>
                </div>
              ) : loadingNote ? (
                <div className="flex-1 flex items-center justify-center opacity-60">
                  <Loader2 className="w-5 h-5 animate-spin" />
                </div>
              ) : (
                <>
                  <div
                    className={`flex items-center justify-between gap-2 px-4 py-3 border-b ${
                      isDark ? 'border-white/[0.07]' : 'border-slate-200/80'
                    }`}
                  >
                    <div className="flex-1 min-w-0">
                      {isNewNote ? (
                        <input
                          type="text"
                          value={draftPath}
                          onChange={(e) => {
                            setDraftPath(e.target.value);
                            setDirty(true);
                          }}
                          placeholder="folder/my-note.md"
                          aria-label="New note file path"
                          className={`w-full px-2.5 py-1.5 rounded-lg border text-xs font-mono outline-none ${
                            isDark
                              ? 'bg-white/[0.04] border-white/[0.1] text-zinc-100 focus:border-indigo-400'
                              : 'bg-white border-slate-200 text-slate-900 focus:border-indigo-500'
                          }`}
                        />
                      ) : (
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="text-xs font-mono truncate opacity-80">
                            {selectedPath}
                          </span>
                          {dirty && (
                            <span className="text-[10px] px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-400 font-medium">
                              Unsaved
                            </span>
                          )}
                        </div>
                      )}
                    </div>

                    <div className="flex items-center gap-1.5 shrink-0">
                      {!isNewNote && selectedPath && (
                        <button
                          type="button"
                          onClick={() => void handleDelete()}
                          disabled={deleting}
                          className={`flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                            isDark
                              ? 'border-white/[0.08] text-zinc-400 hover:text-rose-400 hover:bg-rose-500/10 hover:border-rose-500/30'
                              : 'border-slate-200 text-slate-600 hover:text-rose-600 hover:bg-rose-50 hover:border-rose-200'
                          }`}
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                          <span>Delete</span>
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => void handleSave()}
                        disabled={saving}
                        className="flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-medium bg-indigo-600 text-white hover:bg-indigo-500 disabled:opacity-50"
                      >
                        {saving ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <Save className="w-3.5 h-3.5" />
                        )}
                        <span>Save</span>
                      </button>
                    </div>
                  </div>

                  <textarea
                    value={draftContent}
                    onChange={(e) => {
                      setDraftContent(e.target.value);
                      setDirty(true);
                    }}
                    aria-label="Markdown note content"
                    className={`flex-1 w-full p-4 text-xs font-mono leading-relaxed resize-none outline-none bg-transparent opensolen-scrollbar ${
                      isDark ? 'text-zinc-200' : 'text-slate-800'
                    }`}
                  />
                </>
              )}
            </div>
          </div>
        </DrawerPopup>
      </DrawerPortal>
    </DrawerRoot>
  );
};
