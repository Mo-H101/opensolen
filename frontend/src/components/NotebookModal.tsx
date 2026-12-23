import React, { useEffect, useState } from 'react';
import { BookMarked, Loader2, Trash2, X } from 'lucide-react';
import { NotebookSummary } from '../api/opensolen';
import {
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from './ui/Dialog';

interface NotebookModalProps {
  isOpen: boolean;
  onClose: () => void;
  isDark: boolean;
  editingNotebook: NotebookSummary | null;
  onSave: (payload: {
    name: string;
    description: string;
    instructions: string;
  }) => Promise<void>;
  onDelete?: (notebookId: number) => Promise<void>;
}

export const NotebookModal: React.FC<NotebookModalProps> = ({
  isOpen,
  onClose,
  isDark,
  editingNotebook,
  onSave,
  onDelete,
}) => {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [instructions, setInstructions] = useState('');
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    if (isOpen) {
      setName(editingNotebook?.name || '');
      setDescription(editingNotebook?.description || '');
      setInstructions(editingNotebook?.instructions || '');
    }
  }, [isOpen, editingNotebook]);



  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || saving) return;
    setSaving(true);
    try {
      await onSave({
        name: name.trim(),
        description: description.trim(),
        instructions: instructions.trim(),
      });
      onClose();
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!editingNotebook || !onDelete || deleting) return;
    setDeleting(true);
    try {
      await onDelete(editingNotebook.id);
      onClose();
    } finally {
      setDeleting(false);
    }
  };

  return (
    <DialogRoot
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogPortal>
        <DialogBackdrop />
        <DialogPopup className="max-w-lg">
      <form onSubmit={(e) => void handleSubmit(e)}>
        {/* Header */}
        <div className="flex items-center justify-between px-5 py-4 border-b border-[var(--border-subtle)]">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl flex items-center justify-center border border-[var(--border-subtle)] bg-[var(--accent-tint)] text-[var(--accent-text)]">
              <BookMarked className="w-4 h-4" />
            </div>
            <div>
              <DialogTitle className="text-sm font-semibold tracking-tight">
                {editingNotebook ? 'Edit Notebook' : 'New Notebook'}
              </DialogTitle>
              <p className="text-[11px] text-[var(--text-secondary)]">
                Permanent shared files, scoped Basic Memory, and custom instructions
              </p>
            </div>
          </div>

          <DialogClose
            aria-label="Close notebook modal"
            className="p-1.5 rounded-lg transition-colors text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
          >
            <X className="w-4 h-4" />
          </DialogClose>
        </div>

        {/* Body */}
        <div className="p-5 space-y-4">
          <div>
            <label htmlFor="notebook-name-input" className="block text-xs font-medium mb-1.5">
              Notebook Name <span className="text-rose-400">*</span>
            </label>
            <input
              id="notebook-name-input"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., Home Renovation, ML Research, Tax 2026"
              required
              className={`w-full px-3 py-2 rounded-xl border text-sm outline-none transition-colors ${
                isDark
                  ? 'bg-white/[0.03] border-white/[0.09] focus:border-indigo-400 text-zinc-100 placeholder:text-zinc-500'
                  : 'bg-slate-50 border-slate-200 focus:border-indigo-400 text-slate-900 placeholder:text-slate-400'
              }`}
            />
          </div>

          <div>
            <label htmlFor="notebook-description-input" className="block text-xs font-medium mb-1.5">
              Description <span className="opacity-50 font-normal">(optional)</span>
            </label>
            <input
              id="notebook-description-input"
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Brief summary of this project or topic"
              className={`w-full px-3 py-2 rounded-xl border text-sm outline-none transition-colors ${
                isDark
                  ? 'bg-white/[0.03] border-white/[0.09] focus:border-indigo-400 text-zinc-100 placeholder:text-zinc-500'
                  : 'bg-slate-50 border-slate-200 focus:border-indigo-400 text-slate-900 placeholder:text-slate-400'
              }`}
            />
          </div>

          <div>
            <label htmlFor="notebook-instructions-input" className="block text-xs font-medium mb-1.5">
              Custom Instructions <span className="opacity-50 font-normal">(optional)</span>
            </label>
            <textarea
              id="notebook-instructions-input"
              rows={4}
              value={instructions}
              onChange={(e) => setInstructions(e.target.value)}
              placeholder="Always injected into chats in this Notebook (e.g., preferred stack, formatting rules, project constraints)..."
              className={`w-full px-3 py-2 rounded-xl border text-xs leading-relaxed outline-none resize-y transition-colors ${
                isDark
                  ? 'bg-white/[0.03] border-white/[0.09] focus:border-indigo-400 text-zinc-100 placeholder:text-zinc-500'
                  : 'bg-slate-50 border-slate-200 focus:border-indigo-400 text-slate-900 placeholder:text-slate-400'
              }`}
            />
          </div>
        </div>

        {/* Footer */}
        <div
          className={`flex items-center justify-between px-5 py-3.5 border-t ${
            isDark ? 'border-white/[0.07] bg-white/[0.01]' : 'border-slate-100 bg-slate-50/60'
          }`}
        >
          <div>
            {editingNotebook && onDelete && (
              <button
                type="button"
                disabled={deleting}
                onClick={() => void handleDelete()}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium transition-colors ${
                  isDark
                    ? 'text-rose-400 hover:bg-rose-500/10'
                    : 'text-rose-600 hover:bg-rose-50'
                }`}
                title="Delete Notebook (chats are kept as standalone)"
              >
                {deleting ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Trash2 className="w-3.5 h-3.5" />
                )}
                <span>Delete Notebook</span>
              </button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className={`px-3.5 py-1.5 rounded-xl text-xs font-medium transition-colors ${
                isDark
                  ? 'text-zinc-400 hover:text-zinc-100 hover:bg-white/[0.06]'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-200/70'
              }`}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!name.trim() || saving}
              className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-xl text-xs font-medium bg-gradient-to-tr from-blue-600 via-indigo-500 to-purple-500 text-white shadow-[0_4px_14px_rgba(99,102,241,0.35)] hover:brightness-110 disabled:opacity-50"
            >
              {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{editingNotebook ? 'Save Changes' : 'Create Notebook'}</span>
            </button>
          </div>
        </div>
      </form>
        </DialogPopup>
      </DialogPortal>
    </DialogRoot>
  );
};
