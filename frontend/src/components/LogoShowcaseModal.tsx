import React from 'react';
import { Sparkles, X } from 'lucide-react';
import {
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogRoot,
  DialogTitle,
} from './ui/Dialog';
import { BRAND } from '../config/brand';
import { OpenSolenLogo } from './OpenSolenLogo';

interface LogoShowcaseModalProps {
  isOpen: boolean;
  onClose: () => void;
  isDark: boolean;
}

export const LogoShowcaseModal: React.FC<LogoShowcaseModalProps> = ({
  isOpen,
  onClose,
  isDark,
}) => {
  return (
    <DialogRoot
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DialogPortal>
        <DialogBackdrop className="bg-black/70 backdrop-blur-md" />
        <DialogPopup className="p-6 sm:p-8">
          <div className="pointer-events-none absolute -top-24 start-1/2 -translate-x-1/2 w-96 h-48 rounded-full bg-gradient-to-r from-sky-500/20 via-indigo-500/20 to-purple-500/20 blur-3xl" />

          <div className="relative flex items-start justify-between mb-6">
            <div>
              <div className="inline-flex items-center gap-1.5 text-xs font-medium uppercase tracking-widest text-[var(--accent-text)] mb-1">
                <Sparkles className="w-3.5 h-3.5" />
                <span>Brand Identity</span>
              </div>
              <DialogTitle className="text-xl sm:text-2xl font-semibold tracking-tight">
                The {BRAND.display_name} Emblem
              </DialogTitle>
              <p className="text-sm mt-1 text-[var(--text-secondary)]">
                Interlocking prism sails calibrated for local-first precision and clarity.
              </p>
            </div>
            <DialogClose
              className="p-2 rounded-xl transition-colors text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)]"
              aria-label="Close modal"
            >
              <X className="w-5 h-5" />
            </DialogClose>
          </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-6">
          <div className="rounded-xl bg-[#09090B] border border-white/[0.1] p-6 flex flex-col items-center justify-center gap-3 relative overflow-hidden group">
            <div className="absolute inset-0 bg-[radial-gradient(circle_at_50%_40%,rgba(99,102,241,0.18),transparent_70%)] opacity-80 group-hover:opacity-100 transition-opacity" />
            <OpenSolenLogo size={64} variant="color" idPrefix="modal-dark" className="relative z-10 group-hover:scale-105" />
            <span className="relative z-10 text-xs font-medium text-zinc-400 tracking-wide">
              Obsidian Dark
            </span>
          </div>

          <div className="rounded-xl bg-[#FAF9F7] border border-slate-200 p-6 flex flex-col items-center justify-center gap-3 group">
            <OpenSolenLogo size={64} variant="color" idPrefix="modal-light" className="group-hover:scale-105" />
            <span className="text-xs font-medium text-slate-500 tracking-wide">
              Warm Alabaster
            </span>
          </div>

          <div className="rounded-xl bg-gradient-to-br from-zinc-900 to-zinc-950 border border-white/[0.1] p-6 flex flex-col items-center justify-center gap-3 group">
            <div className="flex items-center gap-3">
              <OpenSolenLogo size={48} variant="mono-light" idPrefix="modal-mono-l" className="group-hover:scale-105" />
              <div className="p-2 rounded-lg bg-white">
                <OpenSolenLogo size={36} variant="mono-dark" idPrefix="modal-mono-d" />
              </div>
            </div>
            <span className="text-xs font-medium text-zinc-400 tracking-wide">
              Monochrome
            </span>
          </div>
        </div>

        <div
          className={`rounded-xl p-4 border ${
            isDark ? 'bg-white/[0.02] border-white/[0.06]' : 'bg-slate-50 border-slate-200/80'
          }`}
        >
          <div className="text-xs font-medium uppercase tracking-wider opacity-60 mb-3">
            Luminous Prism Spectrum
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            {[
              { name: 'Pearl Cyan', hex: '#38BDF8' },
              { name: 'Electric Sapphire', hex: '#3B82F6' },
              { name: 'Luminous Indigo', hex: '#6366F1' },
              { name: 'Soft Orchid', hex: '#A855F7' },
            ].map((swatch) => (
              <div key={swatch.hex} className="flex items-center gap-2.5">
                <span
                  className="w-6 h-6 rounded-lg shadow-inner border border-white/20 shrink-0"
                  style={{ backgroundColor: swatch.hex }}
                />
                <div className="min-w-0">
                  <div className="text-xs font-medium truncate">{swatch.name}</div>
                  <div className="text-[11px] font-mono opacity-60">{swatch.hex}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
        </DialogPopup>
      </DialogPortal>
    </DialogRoot>
  );
};
