import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  BookOpen,
  Brain,
  Check,
  Edit3,
  FilePlus2,
  FileText,
  History,
  Loader2,
  PauseCircle,
  Pin,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Shield,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import {
  MemoryNoteSummary,
  MemoryStatus,
  PersonalDirective,
  PersonalMemoryFact,
  PersonalMemorySnapshot,
  approvePersonalDirective,
  clearAllPersonalMemories,
  createPersonalFact,
  deleteMemoryNote,
  deletePersonalDirective,
  deletePersonalFact,
  dismissPersonalDirective,
  fetchMemoryNote,
  fetchMemoryNotes,
  fetchPersonalMemories,
  patchSettings,
  reconnectMemoryMcp,
  resetPersonaDirectives,
  restorePersonalSnapshot,
  saveMemoryNote,
  updatePersonalFact,
} from '../api/opensolen';
import {
  DrawerBackdrop,
  DrawerPopup,
  DrawerPortal,
  DrawerRoot,
  DrawerTitle,
} from './ui/Drawer';

type MemoryDrawerTab = 'facts' | 'intelligence' | 'notes';

const PERSONA_GROUPS: Array<{ id: string; label: string }> = [
  { id: 'global', label: 'Global (All Personas)' },
  { id: 'general', label: 'General Assistant' },
  { id: 'code_architect', label: 'Code Architect' },
  { id: 'writing_editor', label: 'Writing Editor' },
  { id: 'research_analyst', label: 'Research Analyst' },
  { id: 'translator', label: 'Bilingual EN/FA Translator' },
  { id: 'concise_tutor', label: 'Concise Tutor' },
  { id: 'local_sysadmin', label: 'Local SysAdmin' },
];

const FACT_CATEGORIES = [
  'identity',
  'project',
  'tech_stack',
  'environment',
  'domain_knowledge',
  'life_context',
] as const;

interface MemoryDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  isDark: boolean;
  memoryStatus: MemoryStatus | null;
  onStatusChange: (status: MemoryStatus) => void;
  onToast: (message: string) => void;
  refreshTrigger?: number;
}

export const MemoryDrawer: React.FC<MemoryDrawerProps> = ({
  isOpen,
  onClose,
  isDark,
  memoryStatus,
  onStatusChange,
  onToast,
  refreshTrigger = 0,
}) => {
  const [activeTab, setActiveTab] = useState<MemoryDrawerTab>('facts');

  // Dual-Track Personal Memory & Intelligence State
  const [facts, setFacts] = useState<PersonalMemoryFact[]>([]);
  const [directives, setDirectives] = useState<PersonalDirective[]>([]);
  const [pendingDirectives, setPendingDirectives] = useState<PersonalDirective[]>([]);
  const [snapshots, setSnapshots] = useState<PersonalMemorySnapshot[]>([]);
  const [crossChatEnabled, setCrossChatEnabled] = useState(true);
  const [piEnabled, setPiEnabled] = useState(true);
  const [workspaceStrict, setWorkspaceStrict] = useState(false);
  const [loadingPersonal, setLoadingPersonal] = useState(false);
  const [factQuery, setFactQuery] = useState('');

  // Manual Add Fact Form
  const [showAddFact, setShowAddFact] = useState(false);
  const [newFactStatement, setNewFactStatement] = useState('');
  const [newFactCategory, setNewFactCategory] = useState<string>('identity');
  const [newFactScope, setNewFactScope] = useState<'global' | 'workspace'>('global');
  const [newFactPinned, setNewFactPinned] = useState(false);
  const [savingFact, setSavingFact] = useState(false);

  // Inline Edit Fact
  const [editingFactId, setEditingFactId] = useState<string | null>(null);
  const [editingFactText, setEditingFactText] = useState('');

  // Existing Markdown Memory Notes State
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

  const loadPersonalData = useCallback(
    async (searchText?: string) => {
      setLoadingPersonal(true);
      try {
        const data = await fetchPersonalMemories(searchText ? { q: searchText } : undefined);
        setFacts(data.facts || []);
        setDirectives(data.directives || []);
        setPendingDirectives(data.pending_directives || []);
        setSnapshots(data.snapshots || []);
        if (data.settings) {
          setCrossChatEnabled(Boolean(data.settings.cross_chat_memory_enabled));
          setPiEnabled(Boolean(data.settings.personal_intelligence_enabled));
          setWorkspaceStrict(Boolean(data.settings.memory_workspace_strict));
        }
      } catch {
        // Keep existing state quietly if offline
      } finally {
        setLoadingPersonal(false);
      }
    },
    []
  );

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
    void loadPersonalData(factQuery);
  }, [isOpen, factQuery, loadPersonalData, refreshTrigger]);

  useEffect(() => {
    if (!isOpen || activeTab !== 'notes') return;
    const timer = setTimeout(() => {
      void loadNotes(query);
    }, 150);
    return () => clearTimeout(timer);
  }, [isOpen, activeTab, query, loadNotes, refreshTrigger]);

  const handleTogglePrivacySetting = async (
    key: 'cross_chat_memory_enabled' | 'personal_intelligence_enabled' | 'memory_workspace_strict',
    nextVal: boolean
  ) => {
    if (key === 'cross_chat_memory_enabled') setCrossChatEnabled(nextVal);
    if (key === 'personal_intelligence_enabled') setPiEnabled(nextVal);
    if (key === 'memory_workspace_strict') setWorkspaceStrict(nextVal);
    try {
      await patchSettings({ privacy: { [key]: nextVal } });
      if (key === 'cross_chat_memory_enabled') {
        onToast(nextVal ? 'Cross-Chat Memory active' : 'Cross-Chat Memory paused');
      } else if (key === 'personal_intelligence_enabled') {
        onToast(nextVal ? 'Personal Intelligence enabled' : 'Personal Intelligence paused');
      } else {
        onToast(nextVal ? 'Workspace-Strict memory enabled' : 'Global + Workspace memory enabled');
      }
    } catch {
      onToast('Failed to update memory privacy setting');
      void loadPersonalData(factQuery);
    }
  };

  const handleAddFact = async (e: React.FormEvent) => {
    e.preventDefault();
    const stmt = newFactStatement.trim();
    if (!stmt) return;
    setSavingFact(true);
    try {
      const created = await createPersonalFact({
        statement: stmt,
        category: newFactCategory,
        scope: newFactScope,
        is_pinned: newFactPinned,
      });
      setFacts((prev) => [created, ...prev.filter((f) => f.id !== created.id)]);
      setNewFactStatement('');
      setNewFactPinned(false);
      setShowAddFact(false);
      onToast('Saved personal fact');
    } catch (err) {
      onToast((err as Error).message || 'Could not save fact');
    } finally {
      setSavingFact(false);
    }
  };

  const handleTogglePinFact = async (fact: PersonalMemoryFact) => {
    try {
      const updated = await updatePersonalFact(fact.id, { is_pinned: !fact.is_pinned });
      setFacts((prev) => prev.map((f) => (f.id === fact.id ? updated : f)));
      onToast(updated.is_pinned ? 'Fact pinned' : 'Fact unpinned');
    } catch {
      onToast('Could not update pin state');
    }
  };

  const handleSaveEditFact = async (factId: string) => {
    const trimmed = editingFactText.trim();
    if (!trimmed) return;
    try {
      const updated = await updatePersonalFact(factId, { statement: trimmed });
      setFacts((prev) => prev.map((f) => (f.id === factId ? updated : f)));
      setEditingFactId(null);
      setEditingFactText('');
      onToast('Updated fact');
    } catch (err) {
      onToast((err as Error).message || 'Could not update fact');
    }
  };

  const handleDeleteFact = async (factId: string) => {
    try {
      await deletePersonalFact(factId);
      setFacts((prev) => prev.filter((f) => f.id !== factId));
      onToast('Memory forgotten');
    } catch {
      onToast('Could not delete fact');
    }
  };

  const handleApproveDirective = async (directiveId: string) => {
    try {
      const approved = await approvePersonalDirective(directiveId);
      setPendingDirectives((prev) => prev.filter((d) => d.id !== directiveId));
      setDirectives((prev) => [approved, ...prev.filter((d) => d.id !== approved.id)]);
      onToast('Style directive approved');
    } catch {
      onToast('Failed to approve directive');
    }
  };

  const handleDismissDirective = async (directiveId: string) => {
    try {
      await dismissPersonalDirective(directiveId);
      setPendingDirectives((prev) => prev.filter((d) => d.id !== directiveId));
      onToast('Suggestion dismissed');
    } catch {
      onToast('Failed to dismiss suggestion');
    }
  };

  const handleDeleteDirective = async (directiveId: string) => {
    try {
      await deletePersonalDirective(directiveId);
      setDirectives((prev) => prev.filter((d) => d.id !== directiveId));
      onToast('Directive deleted');
    } catch {
      onToast('Failed to delete directive');
    }
  };

  const handleResetPersona = async (targetPersona: string, label: string) => {
    try {
      await resetPersonaDirectives(targetPersona);
      setDirectives((prev) => prev.filter((d) => d.target_persona !== targetPersona));
      onToast(`Reset directives for ${label}`);
      void loadPersonalData(factQuery);
    } catch {
      onToast('Failed to reset persona directives');
    }
  };

  const handleRestoreSnapshot = async (snapshotId: string) => {
    try {
      const res = await restorePersonalSnapshot(snapshotId);
      onToast(`Restored ${res.fact_count} facts & ${res.directive_count} directives`);
      void loadPersonalData(factQuery);
    } catch {
      onToast('Failed to restore snapshot');
    }
  };

  const handleClearAllPersonal = async () => {
    try {
      await clearAllPersonalMemories();
      setFacts([]);
      setDirectives([]);
      setPendingDirectives([]);
      onToast('Cleared personal memory (rollback snapshot saved)');
      void loadPersonalData(factQuery);
    } catch {
      onToast('Failed to clear personal memory');
    }
  };

  const directivesByPersona = useMemo(() => {
    const grouped: Record<string, PersonalDirective[]> = {};
    for (const d of directives) {
      const key = d.target_persona || 'global';
      if (!grouped[key]) grouped[key] = [];
      grouped[key].push(d);
    }
    return grouped;
  }, [directives]);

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
    setActiveTab('notes');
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
                <Brain className="w-4 h-4" />
              </div>
              <div className="min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <DrawerTitle className="text-sm font-semibold tracking-tight">
                    Memory &amp; Personal Intelligence
                  </DrawerTitle>
                  <span
                    className={`inline-flex items-center gap-1.5 text-[11px] px-2 py-0.5 rounded-full border ${
                      crossChatEnabled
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
                        crossChatEnabled ? 'bg-emerald-400' : 'bg-amber-400'
                      }`}
                    />
                    {crossChatEnabled ? 'Active' : 'Paused'}
                  </span>
                </div>
                <p
                  className={`text-[11px] truncate mt-0.5 ${
                    isDark ? 'text-zinc-400' : 'text-slate-500'
                  }`}
                >
                  100% local SQLite + Markdown mirror · OWASP ASI06 hardened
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

          {/* Tabs */}
          <div
            role="tablist"
            aria-label="Memory inspector tabs"
            className={`flex items-center gap-1 px-5 py-2 border-b ${
              isDark ? 'border-white/[0.07] bg-white/[0.01]' : 'border-slate-200/80 bg-slate-50/70'
            }`}
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'facts'}
              onClick={() => setActiveTab('facts')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                activeTab === 'facts'
                  ? isDark
                    ? 'bg-indigo-500/20 text-indigo-200'
                    : 'bg-indigo-100 text-indigo-900'
                  : isDark
                  ? 'text-zinc-400 hover:text-zinc-200 hover:bg-white/[0.05]'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-200/60'
              }`}
            >
              <BookOpen className="w-3.5 h-3.5" />
              <span>Facts ({facts.length})</span>
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'intelligence'}
              onClick={() => setActiveTab('intelligence')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                activeTab === 'intelligence'
                  ? isDark
                    ? 'bg-indigo-500/20 text-indigo-200'
                    : 'bg-indigo-100 text-indigo-900'
                  : isDark
                  ? 'text-zinc-400 hover:text-zinc-200 hover:bg-white/[0.05]'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-200/60'
              }`}
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>Personal Intelligence ({directives.length})</span>
              {pendingDirectives.length > 0 && (
                <span className="ms-1 px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-amber-500/20 text-amber-300">
                  {pendingDirectives.length}
                </span>
              )}
            </button>

            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'notes'}
              onClick={() => setActiveTab('notes')}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors ${
                activeTab === 'notes'
                  ? isDark
                    ? 'bg-indigo-500/20 text-indigo-200'
                    : 'bg-indigo-100 text-indigo-900'
                  : isDark
                  ? 'text-zinc-400 hover:text-zinc-200 hover:bg-white/[0.05]'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-200/60'
              }`}
            >
              <History className="w-3.5 h-3.5" />
              <span>Notes &amp; Snapshots</span>
            </button>
          </div>

          {/* TAB 1: FACTS (KNOWLEDGE MAP) */}
          {activeTab === 'facts' && (
            <div className="flex-1 flex flex-col min-h-0 overflow-y-auto p-5 space-y-4 opensolen-scrollbar">
              {/* Top Controls: Cross-Chat Memory & Workspace-Strict */}
              <div
                className={`rounded-xl border p-3.5 space-y-3 ${
                  isDark ? 'border-white/[0.08] bg-white/[0.02]' : 'border-slate-200 bg-slate-50/70'
                }`}
              >
                <div className="flex items-center justify-between gap-3 flex-wrap">
                  <div className="min-w-0">
                    <div className="text-xs font-semibold">Cross-Chat Memory</div>
                    <div className={`text-[11px] ${isDark ? 'text-zinc-400' : 'text-slate-600'}`}>
                      Remember durable facts across chats with hybrid FTS5 + local vector search.
                    </div>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={crossChatEnabled}
                    aria-label="Toggle Cross-Chat Memory"
                    onClick={() =>
                      void handleTogglePrivacySetting('cross_chat_memory_enabled', !crossChatEnabled)
                    }
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition-colors ${
                      crossChatEnabled
                        ? 'bg-emerald-500/15 border-emerald-500/35 text-emerald-300'
                        : 'bg-amber-500/15 border-amber-500/35 text-amber-300'
                    }`}
                  >
                    {crossChatEnabled ? 'Active' : 'Paused'}
                  </button>
                </div>

                {!crossChatEnabled && (
                  <div
                    role="status"
                    data-testid="memory-paused-banner"
                    className={`flex items-center gap-2 px-3 py-2 rounded-lg text-xs border ${
                      isDark
                        ? 'bg-amber-500/10 border-amber-500/30 text-amber-200'
                        : 'bg-amber-50 border-amber-200 text-amber-900'
                    }`}
                  >
                    <PauseCircle className="w-4 h-4 shrink-0" />
                    <span>Paused — saved memories are kept but unused</span>
                  </div>
                )}

                <div className="flex items-center justify-between gap-3 pt-2 border-t border-white/[0.06]">
                  <div className="min-w-0">
                    <div className="text-xs font-medium">Workspace-Strict Mode</div>
                    <div className={`text-[11px] ${isDark ? 'text-zinc-400' : 'text-slate-600'}`}>
                      Only inject facts scoped to the active workspace folder.
                    </div>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={workspaceStrict}
                    aria-label="Toggle Workspace-Strict Memory"
                    onClick={() =>
                      void handleTogglePrivacySetting('memory_workspace_strict', !workspaceStrict)
                    }
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold border transition-colors ${
                      workspaceStrict
                        ? 'bg-indigo-500/20 border-indigo-500/40 text-indigo-200'
                        : isDark
                        ? 'bg-white/[0.04] border-white/[0.1] text-zinc-400'
                        : 'bg-white border-slate-200 text-slate-600'
                    }`}
                  >
                    {workspaceStrict ? 'Strict' : 'Standard'}
                  </button>
                </div>
              </div>

              {/* Search + Add Bar */}
              <div className="flex items-center gap-2 flex-wrap">
                <div
                  className={`flex-1 min-w-[200px] flex items-center gap-2 px-3 py-2 rounded-xl border text-xs ${
                    isDark
                      ? 'bg-white/[0.03] border-white/[0.08] text-zinc-200'
                      : 'bg-white border-slate-200 text-slate-800'
                  }`}
                >
                  <Search className="w-3.5 h-3.5 opacity-60 shrink-0" />
                  <input
                    type="text"
                    value={factQuery}
                    onChange={(e) => setFactQuery(e.target.value)}
                    placeholder="Search saved facts..."
                    aria-label="Search saved facts"
                    className="w-full bg-transparent outline-none placeholder:opacity-50"
                  />
                  {factQuery && (
                    <button
                      type="button"
                      onClick={() => setFactQuery('')}
                      aria-label="Clear fact search"
                      className="opacity-60 hover:opacity-100"
                    >
                      <X className="w-3 h-3" />
                    </button>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => setShowAddFact((v) => !v)}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-500 transition-colors"
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>Add Fact</span>
                </button>
              </div>

              {/* Manual Add Fact Form */}
              {showAddFact && (
                <form
                  onSubmit={(e) => void handleAddFact(e)}
                  className={`rounded-xl border p-3.5 space-y-2.5 ${
                    isDark ? 'border-indigo-500/30 bg-indigo-500/5' : 'border-indigo-200 bg-indigo-50/50'
                  }`}
                >
                  <textarea
                    rows={2}
                    value={newFactStatement}
                    onChange={(e) => setNewFactStatement(e.target.value)}
                    placeholder="e.g. I develop on Windows 11 with PowerShell 5.1 and prefer pytest."
                    aria-label="New personal fact statement"
                    className={`w-full rounded-lg border px-3 py-2 text-xs outline-none ${
                      isDark
                        ? 'bg-black/30 border-white/[0.12] text-zinc-100'
                        : 'bg-white border-slate-300 text-slate-900'
                    }`}
                  />
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-2 flex-wrap">
                      <select
                        value={newFactCategory}
                        onChange={(e) => setNewFactCategory(e.target.value)}
                        aria-label="Fact category"
                        className={`rounded-lg border px-2 py-1 text-xs ${
                          isDark
                            ? 'bg-[#121218] border-white/[0.12] text-zinc-200'
                            : 'bg-white border-slate-300 text-slate-800'
                        }`}
                      >
                        {FACT_CATEGORIES.map((cat) => (
                          <option key={cat} value={cat}>
                            {cat.replace('_', ' ')}
                          </option>
                        ))}
                      </select>

                      <select
                        value={newFactScope}
                        onChange={(e) => setNewFactScope(e.target.value as 'global' | 'workspace')}
                        aria-label="Fact scope"
                        className={`rounded-lg border px-2 py-1 text-xs ${
                          isDark
                            ? 'bg-[#121218] border-white/[0.12] text-zinc-200'
                            : 'bg-white border-slate-300 text-slate-800'
                        }`}
                      >
                        <option value="global">Global</option>
                        <option value="workspace">Workspace</option>
                      </select>

                      <label className="inline-flex items-center gap-1.5 text-xs cursor-pointer">
                        <input
                          type="checkbox"
                          checked={newFactPinned}
                          onChange={(e) => setNewFactPinned(e.target.checked)}
                        />
                        <span>Pin fact</span>
                      </label>
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => setShowAddFact(false)}
                        className="px-2.5 py-1 rounded-lg text-xs opacity-75 hover:opacity-100"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        disabled={savingFact || !newFactStatement.trim()}
                        className="px-3 py-1 rounded-lg text-xs font-semibold bg-indigo-600 text-white hover:bg-indigo-500 disabled:opacity-50"
                      >
                        {savingFact ? 'Saving…' : 'Save Fact'}
                      </button>
                    </div>
                  </div>
                </form>
              )}

              {/* Facts List */}
              {loadingPersonal && facts.length === 0 ? (
                <div className="flex items-center justify-center py-10 opacity-60">
                  <Loader2 className="w-5 h-5 animate-spin" />
                </div>
              ) : facts.length === 0 ? (
                <div
                  className={`text-center py-10 rounded-xl border border-dashed text-xs ${
                    isDark ? 'border-white/[0.1] text-zinc-400' : 'border-slate-300 text-slate-500'
                  }`}
                >
                  No personal facts saved yet. Add one manually or chat naturally to build your local Knowledge Map.
                </div>
              ) : (
                <div className="space-y-2">
                  {facts.map((fact) => {
                    const isEditing = editingFactId === fact.id;
                    return (
                      <div
                        key={fact.id}
                        className={`rounded-xl border p-3 transition-colors ${
                          isDark
                            ? 'border-white/[0.08] bg-white/[0.02] hover:bg-white/[0.03]'
                            : 'border-slate-200 bg-white hover:bg-slate-50/60'
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex-1 min-w-0 space-y-1.5">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span
                                className={`text-[10px] font-semibold uppercase tracking-wider px-1.5 py-0.5 rounded ${
                                  isDark
                                    ? 'bg-white/[0.07] text-zinc-300'
                                    : 'bg-slate-100 text-slate-700'
                                }`}
                              >
                                {fact.category.replace('_', ' ')}
                              </span>
                              <span
                                className={`text-[10px] font-medium px-1.5 py-0.5 rounded ${
                                  fact.provenance === 'user_declared'
                                    ? isDark
                                      ? 'bg-emerald-500/15 text-emerald-300'
                                      : 'bg-emerald-50 text-emerald-800'
                                    : isDark
                                    ? 'bg-sky-500/15 text-sky-300'
                                    : 'bg-sky-50 text-sky-800'
                                }`}
                              >
                                {fact.provenance === 'user_declared' ? 'Declared' : 'Inferred'}
                              </span>
                              {fact.scope === 'workspace' && (
                                <span className="text-[10px] px-1.5 py-0.5 rounded bg-purple-500/15 text-purple-300">
                                  Workspace
                                </span>
                              )}
                            </div>

                            {isEditing ? (
                              <div className="flex items-center gap-2">
                                <input
                                  type="text"
                                  value={editingFactText}
                                  onChange={(e) => setEditingFactText(e.target.value)}
                                  aria-label="Edit fact statement"
                                  className={`flex-1 rounded-lg border px-2.5 py-1 text-xs outline-none ${
                                    isDark
                                      ? 'bg-black/40 border-white/[0.15] text-zinc-100'
                                      : 'bg-white border-slate-300 text-slate-900'
                                  }`}
                                />
                                <button
                                  type="button"
                                  onClick={() => void handleSaveEditFact(fact.id)}
                                  className="px-2 py-1 rounded-lg text-xs font-medium bg-indigo-600 text-white"
                                >
                                  Save
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setEditingFactId(null)}
                                  className="px-2 py-1 rounded-lg text-xs opacity-70"
                                >
                                  Cancel
                                </button>
                              </div>
                            ) : (
                              <p className="text-xs leading-relaxed">{fact.statement}</p>
                            )}
                          </div>

                          <div className="flex items-center gap-1 shrink-0">
                            <button
                              type="button"
                              onClick={() => void handleTogglePinFact(fact)}
                              aria-label={fact.is_pinned ? 'Unpin fact' : 'Pin fact'}
                              title={fact.is_pinned ? 'Unpin' : 'Pin'}
                              className={`p-1.5 rounded-lg transition-colors ${
                                fact.is_pinned
                                  ? 'text-amber-400 bg-amber-500/15'
                                  : isDark
                                  ? 'text-zinc-400 hover:text-amber-300 hover:bg-white/[0.06]'
                                  : 'text-slate-500 hover:text-amber-600 hover:bg-slate-100'
                              }`}
                            >
                              <Pin className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingFactId(fact.id);
                                setEditingFactText(fact.statement);
                              }}
                              aria-label="Edit fact"
                              title="Edit"
                              className={`p-1.5 rounded-lg transition-colors ${
                                isDark
                                  ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                                  : 'text-slate-500 hover:text-slate-900 hover:bg-slate-100'
                              }`}
                            >
                              <Edit3 className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => void handleDeleteFact(fact.id)}
                              aria-label="Delete fact"
                              title="Forget fact"
                              className={`p-1.5 rounded-lg transition-colors ${
                                isDark
                                  ? 'text-zinc-400 hover:text-rose-400 hover:bg-rose-500/10'
                                  : 'text-slate-500 hover:text-rose-600 hover:bg-rose-50'
                              }`}
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* TAB 2: PERSONAL INTELLIGENCE (STYLE & WORKFLOW DIRECTIVES) */}
          {activeTab === 'intelligence' && (
            <div className="flex-1 flex flex-col min-h-0 overflow-y-auto p-5 space-y-4 opensolen-scrollbar">
              {/* Personal Intelligence Toggle */}
              <div
                className={`rounded-xl border p-3.5 flex items-center justify-between gap-3 ${
                  isDark ? 'border-white/[0.08] bg-white/[0.02]' : 'border-slate-200 bg-slate-50/70'
                }`}
              >
                <div className="min-w-0">
                  <div className="text-xs font-semibold">Personal Intelligence (Style Directives)</div>
                  <div className={`text-[11px] ${isDark ? 'text-zinc-400' : 'text-slate-600'}`}>
                    Learn tone, formatting, and workflow preferences per persona. Inferred corrections require your approval.
                  </div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={piEnabled}
                  aria-label="Toggle Personal Intelligence"
                  onClick={() =>
                    void handleTogglePrivacySetting('personal_intelligence_enabled', !piEnabled)
                  }
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition-colors ${
                    piEnabled
                      ? 'bg-emerald-500/15 border-emerald-500/35 text-emerald-300'
                      : 'bg-amber-500/15 border-amber-500/35 text-amber-300'
                  }`}
                >
                  {piEnabled ? 'Active' : 'Paused'}
                </button>
              </div>

              {/* Pending Suggestions Banner */}
              {pendingDirectives.length > 0 && (
                <div
                  data-testid="pending-directives-banner"
                  className={`rounded-xl border p-3.5 space-y-2.5 ${
                    isDark
                      ? 'border-amber-500/30 bg-amber-500/10'
                      : 'border-amber-300 bg-amber-50'
                  }`}
                >
                  <div className="flex items-center gap-2 text-xs font-semibold">
                    <Sparkles className="w-4 h-4 text-amber-400" />
                    <span>Pending Suggestions ({pendingDirectives.length})</span>
                  </div>
                  <div className="space-y-2">
                    {pendingDirectives.map((dir) => (
                      <div
                        key={dir.id}
                        className={`flex items-center justify-between gap-3 p-2.5 rounded-lg border ${
                          isDark
                            ? 'bg-black/30 border-white/[0.08]'
                            : 'bg-white border-amber-200'
                        }`}
                      >
                        <div className="min-w-0">
                          <div className="text-[10px] uppercase tracking-wider opacity-70">
                            {dir.target_persona.replace('_', ' ')} · {dir.dimension.replace('_', ' ')}
                          </div>
                          <div className="text-xs font-medium mt-0.5">{dir.rule}</div>
                        </div>
                        <div className="flex items-center gap-1.5 shrink-0">
                          <button
                            type="button"
                            onClick={() => void handleApproveDirective(dir.id)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold bg-emerald-600 text-white hover:bg-emerald-500"
                          >
                            <Check className="w-3 h-3" />
                            <span>Approve</span>
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDismissDirective(dir.id)}
                            className={`px-2.5 py-1 rounded-lg text-xs font-medium border ${
                              isDark
                                ? 'border-white/[0.12] text-zinc-300 hover:bg-white/[0.06]'
                                : 'border-slate-300 text-slate-700 hover:bg-slate-100'
                            }`}
                          >
                            Dismiss
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Active Directives Grouped by Global + 7 Personas */}
              <div className="space-y-3">
                {PERSONA_GROUPS.map((group) => {
                  const items = directivesByPersona[group.id] || [];
                  return (
                    <div
                      key={group.id}
                      className={`rounded-xl border p-3 space-y-2 ${
                        isDark ? 'border-white/[0.07] bg-white/[0.02]' : 'border-slate-200 bg-white'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <Shield className="w-3.5 h-3.5 text-indigo-400" />
                          <span className="text-xs font-semibold">{group.label}</span>
                          <span className="text-[11px] opacity-60">({items.length})</span>
                        </div>
                        {items.length > 0 && (
                          <button
                            type="button"
                            onClick={() => void handleResetPersona(group.id, group.label)}
                            className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] border transition-colors ${
                              isDark
                                ? 'border-white/[0.08] text-zinc-400 hover:text-rose-300 hover:border-rose-500/30'
                                : 'border-slate-200 text-slate-600 hover:text-rose-600 hover:border-rose-200'
                            }`}
                          >
                            <RotateCcw className="w-3 h-3" />
                            <span>Reset Persona</span>
                          </button>
                        )}
                      </div>

                      {items.length === 0 ? (
                        <p className={`text-[11px] ${isDark ? 'text-zinc-500' : 'text-slate-400'}`}>
                          No custom directives yet.
                        </p>
                      ) : (
                        <div className="space-y-1.5">
                          {items.map((dir) => (
                            <div
                              key={dir.id}
                              className={`flex items-center justify-between gap-2 px-2.5 py-2 rounded-lg text-xs ${
                                isDark ? 'bg-white/[0.03]' : 'bg-slate-50'
                              }`}
                            >
                              <div className="min-w-0">
                                <span className="text-[10px] font-semibold uppercase tracking-wider opacity-70 me-2">
                                  [{dir.dimension}]
                                </span>
                                <span>{dir.rule}</span>
                              </div>
                              <button
                                type="button"
                                onClick={() => void handleDeleteDirective(dir.id)}
                                aria-label="Delete directive"
                                className="p-1 rounded hover:text-rose-400 shrink-0"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* TAB 3: NOTES & SNAPSHOTS (Preserving existing Markdown Memory Notes editor) */}
          {activeTab === 'notes' && (
            <div className="flex-1 flex min-h-0 flex-col sm:flex-row">
              {/* Left Notes + Snapshots Column */}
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

                  {/* Rollback Snapshots Section */}
                  <div className="pt-3 mt-3 border-t border-white/[0.08] px-1 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-[10px] font-semibold uppercase tracking-wider opacity-70">
                        Rollback Snapshots ({snapshots.length})
                      </span>
                      <button
                        type="button"
                        onClick={() => void handleClearAllPersonal()}
                        className="text-[10px] text-rose-400 hover:underline"
                      >
                        Clear All
                      </button>
                    </div>
                    {snapshots.length === 0 ? (
                      <p className="text-[11px] opacity-50">
                        Snapshots are created automatically before bulk resets.
                      </p>
                    ) : (
                      snapshots.map((snap) => (
                        <div
                          key={snap.id}
                          className={`rounded-lg border p-2 text-[11px] space-y-1 ${
                            isDark ? 'border-white/[0.08] bg-white/[0.02]' : 'border-slate-200 bg-white'
                          }`}
                        >
                          <div className="font-medium truncate">{snap.label}</div>
                          <div className="flex items-center justify-between opacity-70">
                            <span>
                              {snap.fact_count}f · {snap.directive_count}d
                            </span>
                            <button
                              type="button"
                              onClick={() => void handleRestoreSnapshot(snap.id)}
                              className="text-indigo-400 hover:underline font-medium"
                            >
                              Restore
                            </button>
                          </div>
                        </div>
                      ))
                    )}
                  </div>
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
          )}
        </DrawerPopup>
      </DrawerPortal>
    </DrawerRoot>
  );
};
