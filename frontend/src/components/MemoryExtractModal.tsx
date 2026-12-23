import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  BookOpen,
  Folder,
  Loader2,
  RefreshCw,
  Save,
  Sparkles,
  Tag,
  X,
} from 'lucide-react';
import {
  extractConversationMemory,
  fetchMemoryNotes,
  saveMemoryNote,
} from '../api/opensolen';
import {
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from './ui/Dialog';

interface MemoryExtractModalProps {
  isOpen: boolean;
  onClose: () => void;
  isDark: boolean;
  conversationId: string | null;
  conversationTitle?: string;
  onSaved: (savedPath: string) => void;
  onToast: (message: string) => void;
}

function slugifyTitle(title: string): string {
  const cleaned = title
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 64);
  return cleaned || `memory-${new Date().toISOString().slice(0, 10)}`;
}

export function normalizeNotePath(rawPath: string): string {
  return rawPath
    .trim()
    .replace(/\\/g, '/')
    .replace(/\/+/g, '/')
    .replace(/^\/+|\/+$/g, '')
    .toLowerCase();
}

export const MemoryExtractModal: React.FC<MemoryExtractModalProps> = ({
  isOpen,
  onClose,
  isDark,
  conversationId,
  conversationTitle,
  onSaved,
  onToast,
}) => {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [title, setTitle] = useState('');
  const [folder, setFolder] = useState('notes');
  const [tags, setTags] = useState<string[]>([]);
  const [content, setContent] = useState('');
  const [suggestedPathFromBackend, setSuggestedPathFromBackend] = useState<string | null>(null);
  const [initialTitle, setInitialTitle] = useState('');
  const [initialFolder, setInitialFolder] = useState('');
  const [pathConflictResolved, setPathConflictResolved] = useState(false);
  const [existingPaths, setExistingPaths] = useState<Set<string>>(() => new Set());

  const runExtraction = useCallback(async () => {
    if (!conversationId) return;
    setLoading(true);
    setError(null);
    try {
      const [proposal, notesList] = await Promise.all([
        extractConversationMemory(conversationId),
        fetchMemoryNotes().catch(() => []),
      ]);
      const nextTitle = proposal.title || conversationTitle || 'Memory Note';
      const nextFolder = proposal.folder || 'notes';
      setTitle(nextTitle);
      setFolder(nextFolder);
      setInitialTitle(nextTitle);
      setInitialFolder(nextFolder);
      setSuggestedPathFromBackend(proposal.suggested_path || null);
      setPathConflictResolved(Boolean(proposal.path_conflict_resolved));
      setTags(Array.isArray(proposal.tags) ? proposal.tags : []);
      setContent(proposal.content || '');
      setExistingPaths(new Set(notesList.map((n) => normalizeNotePath(n.path))));
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Failed to extract memory from conversation.'
      );
    } finally {
      setLoading(false);
    }
  }, [conversationId, conversationTitle]);

  useEffect(() => {
    if (isOpen && conversationId) {
      void runExtraction();
    }
  }, [isOpen, conversationId, runExtraction]);



  const targetPath = useMemo(() => {
    if (
      suggestedPathFromBackend &&
      title === initialTitle &&
      folder === initialFolder
    ) {
      return suggestedPathFromBackend;
    }
    const cleanFolder = folder.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
    const slug = slugifyTitle(title);
    return cleanFolder ? `${cleanFolder}/${slug}.md` : `${slug}.md`;
  }, [folder, initialFolder, initialTitle, suggestedPathFromBackend, title]);

  const willOverwriteExisting = useMemo(
    () => existingPaths.has(normalizeNotePath(targetPath)),
    [existingPaths, targetPath]
  );



  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!content.trim()) {
      onToast('Memory content cannot be empty');
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const saved = await saveMemoryNote(targetPath, content);
      onToast(`Saved memory note: ${saved.path}`);
      onSaved(saved.path);
      onClose();
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to save memory note.';
      setError(msg);
      onToast(msg);
    } finally {
      setSaving(false);
    }
  };

  return (
    <DialogRoot
      open={isOpen}
      onOpenChange={(open) => {
        if (!open && !saving) onClose();
      }}
    >
      <DialogPortal>
        <DialogBackdrop />
        <DialogPopup
          aria-label="Extract Memory to Basic Memory"
          className="flex flex-col max-h-[88vh]"
        >
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-[var(--border-subtle)]">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-8 h-8 rounded-xl flex items-center justify-center shrink-0 bg-[var(--accent-tint)] text-[var(--accent-text)] border border-[var(--border-subtle)]">
              <BookOpen className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <DialogTitle className="text-sm font-semibold truncate">Extract Memory</DialogTitle>
              <p className="text-[11px] truncate text-[var(--text-secondary)]">
                Review and edit before saving to Basic Memory
              </p>
            </div>
          </div>

          <DialogClose
            disabled={saving}
            className="p-1.5 rounded-lg transition-colors text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
            aria-label="Close extract memory modal"
          >
            <X className="w-4 h-4" />
          </DialogClose>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto opensolen-scrollbar p-5">
          {loading ? (
            <div className="py-16 flex flex-col items-center justify-center gap-3 text-center">
              <Loader2 className="w-7 h-7 animate-spin text-indigo-400" />
              <div className="text-sm font-medium">Distilling key facts &amp; decisions...</div>
              <p className={`text-xs max-w-sm ${isDark ? 'text-zinc-400' : 'text-slate-500'}`}>
                Nothing has been written to disk yet. You can review and edit the proposed note
                before saving.
              </p>
            </div>
          ) : error && !content ? (
            <div className="py-10 flex flex-col items-center justify-center gap-3 text-center">
              <AlertCircle className="w-7 h-7 text-rose-400" />
              <div className="text-sm font-medium text-rose-400">{error}</div>
              <button
                type="button"
                onClick={() => void runExtraction()}
                className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-medium border transition-colors ${
                  isDark
                    ? 'bg-white/[0.06] border-white/[0.1] hover:bg-white/[0.1] text-white'
                    : 'bg-slate-100 border-slate-200 hover:bg-slate-200 text-slate-900'
                }`}
              >
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Retry Extraction</span>
              </button>
            </div>
          ) : (
            <form id="memory-extract-form" onSubmit={(e) => void handleSave(e)} className="space-y-4">
              {error && (
                <div
                  className={`flex items-center gap-2 px-3 py-2 rounded-xl text-xs border ${
                    isDark
                      ? 'bg-rose-500/10 border-rose-500/25 text-rose-300'
                      : 'bg-rose-50 border-rose-200 text-rose-700'
                  }`}
                >
                  <AlertCircle className="w-3.5 h-3.5 shrink-0" />
                  <span>{error}</span>
                </div>
              )}

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label
                    htmlFor="memory-extract-title"
                    className={`block text-[11px] font-medium mb-1 ${
                      isDark ? 'text-zinc-400' : 'text-slate-600'
                    }`}
                  >
                    Title
                  </label>
                  <input
                    id="memory-extract-title"
                    type="text"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="Memory title"
                    className={`w-full px-3 py-2 rounded-xl border text-xs outline-none transition-colors ${
                      isDark
                        ? 'bg-white/[0.03] border-white/[0.1] focus:border-indigo-400 text-zinc-100'
                        : 'bg-slate-50 border-slate-200 focus:border-indigo-400 text-slate-900'
                    }`}
                  />
                </div>

                <div>
                  <label
                    htmlFor="memory-extract-folder"
                    className={`flex items-center gap-1 text-[11px] font-medium mb-1 ${
                      isDark ? 'text-zinc-400' : 'text-slate-600'
                    }`}
                  >
                    <Folder className="w-3 h-3" />
                    <span>Folder</span>
                  </label>
                  <input
                    id="memory-extract-folder"
                    type="text"
                    value={folder}
                    onChange={(e) => setFolder(e.target.value)}
                    placeholder="notes or notebooks/slug"
                    className={`w-full px-3 py-2 rounded-xl border text-xs font-mono outline-none transition-colors ${
                      isDark
                        ? 'bg-white/[0.03] border-white/[0.1] focus:border-indigo-400 text-zinc-100'
                        : 'bg-slate-50 border-slate-200 focus:border-indigo-400 text-slate-900'
                    }`}
                  />
                </div>
              </div>

              {willOverwriteExisting && (
                <div
                  role="alert"
                  className={`flex items-start gap-2 px-3 py-2.5 rounded-xl text-xs border ${
                    isDark
                      ? 'bg-amber-500/10 border-amber-500/35 text-amber-200'
                      : 'bg-amber-50 border-amber-300 text-amber-900'
                  }`}
                >
                  <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                  <span>
                    A note already exists at <strong className="font-mono">{targetPath}</strong>. Change the title/folder or click <strong>Overwrite &amp; Save</strong> to replace it.
                  </span>
                </div>
              )}

              <div
                className={`flex items-center justify-between flex-wrap gap-2 px-3 py-2 rounded-xl text-[11px] border ${
                  isDark
                    ? 'bg-white/[0.02] border-white/[0.07] text-zinc-400'
                    : 'bg-slate-50 border-slate-200 text-slate-600'
                }`}
              >
                <span className="font-mono truncate">
                  Target: <strong className={isDark ? 'text-zinc-200' : 'text-slate-900'}>{targetPath}</strong>
                  {pathConflictResolved && !willOverwriteExisting && (
                    <span className="ms-2 text-[10px] font-sans text-sky-400">
                      (auto-numbered to avoid overwrite)
                    </span>
                  )}
                </span>
                {tags.length > 0 && (
                  <div className="flex items-center gap-1 flex-wrap">
                    <Tag className="w-3 h-3 opacity-60" />
                    {tags.map((t) => (
                      <span
                        key={t}
                        className={`px-1.5 py-0.5 rounded text-[10px] ${
                          isDark
                            ? 'bg-indigo-500/15 text-indigo-300'
                            : 'bg-indigo-50 text-indigo-700'
                        }`}
                      >
                        #{t}
                      </span>
                    ))}
                  </div>
                )}
              </div>

              <div>
                <label
                  htmlFor="memory-extract-content"
                  className={`block text-[11px] font-medium mb-1 ${
                    isDark ? 'text-zinc-400' : 'text-slate-600'
                  }`}
                >
                  Markdown Content
                </label>
                <textarea
                  id="memory-extract-content"
                  rows={11}
                  value={content}
                  onChange={(e) => setContent(e.target.value)}
                  className={`w-full px-3.5 py-2.5 rounded-xl border text-xs font-mono leading-relaxed outline-none resize-y opensolen-scrollbar ${
                    isDark
                      ? 'bg-[#0A0A0E] border-white/[0.1] focus:border-indigo-400 text-zinc-100'
                      : 'bg-slate-50 border-slate-200 focus:border-indigo-400 text-slate-900'
                  }`}
                />
              </div>
            </form>
          )}
        </div>

        {/* Footer */}
        <div
          className={`flex items-center justify-between gap-2 px-5 py-3.5 border-t ${
            isDark ? 'border-white/[0.08] bg-white/[0.01]' : 'border-slate-200 bg-slate-50/60'
          }`}
        >
          <button
            type="button"
            disabled={loading || saving}
            onClick={() => void runExtraction()}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium transition-colors disabled:opacity-40 ${
              isDark
                ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                : 'text-slate-600 hover:text-slate-900 hover:bg-slate-200/70'
            }`}
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>Re-extract</span>
          </button>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={saving}
              onClick={onClose}
              className={`px-3.5 py-1.5 rounded-xl text-xs font-medium transition-colors ${
                isDark
                  ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-200/70'
              }`}
            >
              Cancel
            </button>
            <button
              type="submit"
              form="memory-extract-form"
              disabled={loading || saving || !content.trim()}
              className={`inline-flex items-center gap-1.5 px-4 py-1.5 rounded-xl text-xs font-medium text-white hover:brightness-110 disabled:opacity-40 transition-all ${
                willOverwriteExisting
                  ? 'bg-gradient-to-tr from-amber-600 to-orange-500'
                  : 'bg-gradient-to-tr from-blue-600 via-indigo-500 to-purple-500'
              }`}
            >
              {saving ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Save className="w-3.5 h-3.5" />
              )}
              <span>
                {saving
                  ? 'Saving...'
                  : willOverwriteExisting
                  ? 'Overwrite & Save'
                  : 'Save to Memory'}
              </span>
            </button>
          </div>
        </div>
        </DialogPopup>
      </DialogPortal>
    </DialogRoot>
  );
};
