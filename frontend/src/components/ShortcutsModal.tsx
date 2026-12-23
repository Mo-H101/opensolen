import React from 'react';
import { Keyboard, X } from 'lucide-react';
import { BRAND } from '../config/brand';
import {
  DialogBackdrop,
  DialogClose,
  DialogDescription,
  DialogPopup,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from './ui/Dialog';

export interface ShortcutsModalProps {
  isOpen: boolean;
  onClose: () => void;
}

interface ShortcutEntry {
  keys: string[];
  description: string;
}

interface ShortcutSection {
  title: string;
  items: ShortcutEntry[];
}

const SHORTCUT_SECTIONS: ShortcutSection[] = [
  {
    title: 'Global & Navigation',
    items: [
      { keys: ['Ctrl', 'Shift', 'V'], description: `Summon or hide ${BRAND.display_name} (desktop OS)` },
      { keys: ['Ctrl', 'K'], description: 'Open Command Palette' },
      { keys: ['Ctrl', ','], description: 'Open Settings' },
      { keys: ['Ctrl', '/'], description: 'Open Keyboard Shortcuts' },
      { keys: ['Ctrl', 'Shift', 'O'], description: 'Start a New Chat' },
    ],
  },
  {
    title: 'Chat & Accessibility',
    items: [
      { keys: ['Alt', 'L'], description: 'Jump focus to latest assistant reply' },
      { keys: ['Alt', 'A'], description: 'Jump focus to oldest pending tool approval' },
      { keys: ['Alt', 'C'], description: 'Focus message composer' },
      {
        keys: ['Esc'],
        description: 'Dismiss popover, modal, artifact pane, or stop streaming',
      },
    ],
  },
];

export const ShortcutsModal: React.FC<ShortcutsModalProps> = ({ isOpen, onClose }) => {
  return (
    <DialogRoot
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogPortal>
        <DialogBackdrop />
        <DialogPopup className="max-w-lg p-0">
          <div className="flex items-center justify-between gap-3 px-5 py-4 border-b border-[var(--border-subtle)] bg-[var(--bg-l1)]">
            <div className="flex items-center gap-2.5 min-w-0">
              <span className="w-8 h-8 rounded-xl border border-[var(--border-subtle)] bg-[var(--accent-tint)] text-[var(--accent-text)] flex items-center justify-center shrink-0">
                <Keyboard className="w-4 h-4" />
              </span>
              <div className="min-w-0">
                <DialogTitle>Keyboard Shortcuts</DialogTitle>
                <DialogDescription>
                  Desktop navigation, chat focus jumps, and layered Escape controls.
                </DialogDescription>
              </div>
            </div>
            <DialogClose
              aria-label="Close keyboard shortcuts"
              className="p-2 sm:p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
            >
              <X className="w-4 h-4" />
            </DialogClose>
          </div>

          <div className="p-5 space-y-5 max-h-[70vh] overflow-y-auto opensolen-scrollbar">
            {SHORTCUT_SECTIONS.map((section) => (
              <section key={section.title} aria-label={section.title} className="space-y-2">
                <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                  {section.title}
                </h3>
                <ul className="divide-y divide-[var(--border-subtle)] rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)]">
                  {section.items.map((item) => (
                    <li
                      key={item.keys.join('+')}
                      className="flex items-center justify-between gap-4 px-3.5 py-2.5 text-xs"
                    >
                      <span className="text-[var(--text-primary)]">{item.description}</span>
                      <span
                        dir="ltr"
                        style={{ unicodeBidi: 'isolate' }}
                        className="opensolen-ltr-isolate inline-flex items-center gap-1 shrink-0"
                      >
                        {item.keys.map((keyLabel) => (
                          <kbd
                            key={keyLabel}
                            className="inline-flex items-center justify-center min-w-[24px] px-1.5 py-0.5 rounded-md border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[11px] font-mono font-medium text-[var(--text-primary)] shadow-[0_1px_0_var(--border-subtle)]"
                          >
                            {keyLabel}
                          </kbd>
                        ))}
                      </span>
                    </li>
                  ))}
                </ul>
              </section>
            ))}
          </div>
        </DialogPopup>
      </DialogPortal>
    </DialogRoot>
  );
};
