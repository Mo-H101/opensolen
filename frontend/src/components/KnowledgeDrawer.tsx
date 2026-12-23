import React, { useMemo, useRef, useState } from 'react';
import {
  Check,
  Clock,
  FileText,
  FolderOpen,
  Loader2,
  Paperclip,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { KnowledgeSource, NotebookSummary } from '../api/opensolen';
import {
  DrawerBackdrop,
  DrawerPopup,
  DrawerPortal,
  DrawerRoot,
  DrawerTitle,
} from './ui/Drawer';

interface KnowledgeDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  isDark: boolean;
  sources: KnowledgeSource[];
  notebooks?: NotebookSummary[];
  ttlDays?: number;
  attachedIds: string[];
  searchAllDocs: boolean;
  uploading: boolean;
  onToggleSearchAll: () => void;
  onToggleAttach: (sourceId: string) => void;
  onUploadFiles: (files: FileList | File[], forcePermanent?: boolean) => Promise<void>;
  onDeleteSource: (sourceId: string) => Promise<void>;
}

export const KnowledgeDrawer: React.FC<KnowledgeDrawerProps> = ({
  isOpen,
  onClose,
  isDark,
  sources,
  notebooks = [],
  ttlDays = 7,
  attachedIds,
  searchAllDocs,
  uploading,
  onToggleSearchAll,
  onToggleAttach,
  onUploadFiles,
  onDeleteSource,
}) => {
  const [query, setQuery] = useState('');
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const notebookMap = useMemo(() => {
    const map = new Map<number, string>();
    for (const nb of notebooks) {
      map.set(nb.id, nb.name);
    }
    return map;
  }, [notebooks]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return sources;
    return sources.filter((s) => s.display_name.toLowerCase().includes(q));
  }, [sources, query]);

  const handleDelete = async (sourceId: string) => {
    setDeletingId(sourceId);
    try {
      await onDeleteSource(sourceId);
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <DrawerRoot
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DrawerPortal>
        <DrawerBackdrop />
        <DrawerPopup className="max-w-lg">
        {/* Header */}
        <div
          className={`flex items-center justify-between px-5 py-4 border-b ${
            isDark ? 'border-white/[0.07]' : 'border-slate-200'
          }`}
        >
          <div className="flex items-center gap-2.5">
            <div
              className={`w-8 h-8 rounded-xl flex items-center justify-center border ${
                isDark
                  ? 'bg-indigo-500/10 border-indigo-500/25 text-indigo-300'
                  : 'bg-indigo-50 border-indigo-200 text-indigo-600'
              }`}
            >
              <FolderOpen className="w-4 h-4" />
            </div>
            <div>
              <DrawerTitle className="text-sm font-semibold tracking-tight">
                Knowledge &amp; Files
              </DrawerTitle>
              <p
                className={`text-[11px] ${
                  isDark ? 'text-zinc-500' : 'text-slate-500'
                }`}
              >
                {sources.length} indexed document{sources.length === 1 ? '' : 's'} · standalone chat files auto-clean after {ttlDays}d idle
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClose}
            className={`p-1.5 rounded-lg transition-colors ${
              isDark
                ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                : 'text-slate-400 hover:text-slate-900 hover:bg-slate-100'
            }`}
            aria-label="Close knowledge drawer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Actions Bar */}
        <div
          className={`px-5 py-3 border-b space-y-2.5 ${
            isDark ? 'border-white/[0.06]' : 'border-slate-100'
          }`}
        >
          <div className="flex items-center gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.txt,.md"
              multiple
              className="hidden"
              onChange={(e) => {
                if (e.target.files && e.target.files.length > 0) {
                  void onUploadFiles(e.target.files, true);
                }
                e.target.value = '';
              }}
            />
            <button
              type="button"
              disabled={uploading}
              onClick={() => fileInputRef.current?.click()}
              className={`flex-1 inline-flex items-center justify-center gap-2 px-3 py-2 rounded-xl text-xs font-medium transition-all ${
                uploading
                  ? isDark
                    ? 'bg-indigo-500/20 text-indigo-300 cursor-wait'
                    : 'bg-indigo-100 text-indigo-600 cursor-wait'
                  : 'bg-gradient-to-tr from-blue-600 via-indigo-500 to-purple-500 text-white shadow-[0_4px_14px_rgba(99,102,241,0.35)] hover:brightness-110'
              }`}
            >
              {uploading ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  <span>Indexing document...</span>
                </>
              ) : (
                <>
                  <Upload className="w-3.5 h-3.5" />
                  <span>Upload Permanent Doc</span>
                </>
              )}
            </button>

            <button
              type="button"
              onClick={onToggleSearchAll}
              className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium border transition-all ${
                searchAllDocs
                  ? isDark
                    ? 'bg-emerald-500/15 border-emerald-500/35 text-emerald-300'
                    : 'bg-emerald-50 border-emerald-200 text-emerald-700'
                  : isDark
                  ? 'bg-white/[0.03] border-white/[0.08] text-zinc-400 hover:text-zinc-200 hover:bg-white/[0.06]'
                  : 'bg-slate-50 border-slate-200 text-slate-600 hover:bg-slate-100'
              }`}
              title="Automatically search all indexed documents on every message"
            >
              <Sparkles className="w-3.5 h-3.5" />
              <span>{searchAllDocs ? 'Searching All' : 'Search All'}</span>
            </button>
          </div>

          <div
            className={`flex items-center gap-2 px-3 py-2 rounded-xl border text-xs ${
              isDark
                ? 'bg-white/[0.02] border-white/[0.07] focus-within:border-white/[0.16] text-zinc-200'
                : 'bg-slate-50 border-slate-200 focus-within:border-slate-300 text-slate-800'
            }`}
          >
            <Search className="w-3.5 h-3.5 opacity-50 shrink-0" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter documents..."
              className="w-full bg-transparent outline-none placeholder:opacity-50"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery('')}
                className="opacity-50 hover:opacity-100"
              >
                <X className="w-3 h-3" />
              </button>
            )}
          </div>
        </div>

        {/* Document List */}
        <div className="flex-1 overflow-y-auto opensolen-scrollbar p-4 space-y-2">
          {filtered.length === 0 ? (
            <div
              className={`text-center py-14 px-6 rounded-2xl border border-dashed ${
                isDark
                  ? 'border-white/[0.08] text-zinc-500'
                  : 'border-slate-200 text-slate-400'
              }`}
            >
              <FileText className="w-8 h-8 mx-auto mb-3 opacity-40" />
              <p className="text-xs font-medium">
                {sources.length === 0
                  ? 'No indexed documents yet'
                  : 'No documents match your filter'}
              </p>
              <p className="text-[11px] mt-1 opacity-75">
                Upload a PDF, Markdown, or text file to ground OpenSolen&apos;s answers locally.
              </p>
            </div>
          ) : (
            filtered.map((doc) => {
              const isAttached = attachedIds.includes(doc.id);
              const isDeleting = deletingId === doc.id;
              const isPermanent =
                doc.retention_policy === 'permanent' || doc.notebook_id != null;
              const nbName =
                doc.notebook_id != null ? notebookMap.get(doc.notebook_id) : undefined;

              return (
                <div
                  key={doc.id}
                  className={`p-3 rounded-xl border transition-all ${
                    isAttached
                      ? isDark
                        ? 'bg-indigo-500/10 border-indigo-500/35'
                        : 'bg-indigo-50/70 border-indigo-200'
                      : isDark
                      ? 'bg-white/[0.02] border-white/[0.07] hover:bg-white/[0.04]'
                      : 'bg-slate-50/70 border-slate-200/80 hover:bg-slate-100/70'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-start gap-2.5 min-w-0">
                      <div
                        className={`mt-0.5 w-7 h-7 rounded-lg flex items-center justify-center shrink-0 ${
                          isDark
                            ? 'bg-white/[0.05] text-indigo-400'
                            : 'bg-white border border-slate-200 text-indigo-600'
                        }`}
                      >
                        <FileText className="w-3.5 h-3.5" />
                      </div>
                      <div className="min-w-0">
                        <div className="text-xs font-medium truncate" title={doc.display_name}>
                          {doc.display_name}
                        </div>
                        <div
                          className={`flex items-center flex-wrap gap-1.5 mt-1 text-[10px] ${
                            isDark ? 'text-zinc-500' : 'text-slate-500'
                          }`}
                        >
                          <span>
                            {doc.page_count} {doc.page_count === 1 ? 'page' : 'pages'}
                          </span>
                          <span>·</span>
                          {isPermanent ? (
                            <span
                              className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md font-medium ${
                                isDark
                                  ? 'bg-emerald-500/10 text-emerald-300 border border-emerald-500/20'
                                  : 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                              }`}
                            >
                              <ShieldCheck className="w-2.5 h-2.5" />
                              <span>{nbName ? `Permanent · ${nbName}` : 'Permanent'}</span>
                            </span>
                          ) : (
                            <span
                              className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md font-medium ${
                                isDark
                                  ? 'bg-amber-500/10 text-amber-300 border border-amber-500/20'
                                  : 'bg-amber-50 text-amber-700 border border-amber-200'
                              }`}
                              title={`Standalone chat attachment — automatically cleaned up ${ttlDays} days after the last message in its chat`}
                            >
                              <Clock className="w-2.5 h-2.5" />
                              <span>Auto-cleans after {ttlDays}d idle</span>
                            </span>
                          )}
                        </div>
                      </div>
                    </div>

                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        type="button"
                        onClick={() => onToggleAttach(doc.id)}
                        className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium border transition-colors ${
                          isAttached
                            ? isDark
                              ? 'bg-indigo-500/20 border-indigo-400/40 text-indigo-200'
                              : 'bg-indigo-600 border-indigo-600 text-white'
                            : isDark
                            ? 'bg-white/[0.04] border-white/[0.09] text-zinc-300 hover:bg-white/[0.08]'
                            : 'bg-white border-slate-200 text-slate-700 hover:bg-slate-100'
                        }`}
                        title={isAttached ? 'Detach from chat' : 'Attach to chat'}
                      >
                        {isAttached ? (
                          <>
                            <Check className="w-3 h-3" />
                            <span>Attached</span>
                          </>
                        ) : (
                          <>
                            <Paperclip className="w-3 h-3" />
                            <span>Attach</span>
                          </>
                        )}
                      </button>

                      <button
                        type="button"
                        disabled={isDeleting}
                        onClick={() => void handleDelete(doc.id)}
                        className={`p-1.5 rounded-lg transition-colors ${
                          isDark
                            ? 'text-zinc-500 hover:text-rose-400 hover:bg-rose-500/10'
                            : 'text-slate-400 hover:text-rose-600 hover:bg-rose-50'
                        }`}
                        title="Delete document from ChromaDB & SQLite"
                      >
                        {isDeleting ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <Trash2 className="w-3.5 h-3.5" />
                        )}
                      </button>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
        </DrawerPopup>
      </DrawerPortal>
    </DrawerRoot>
  );
};
