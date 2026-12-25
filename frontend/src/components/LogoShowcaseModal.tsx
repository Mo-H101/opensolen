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
          <div className="pointer-events-none absolute -top-24 start-1/2 -translate-x-1/2 w-96 h-48 rounded-full bg-gradient-to-r from-[#C86446]/20 via-[#E88D6B]/20 to-[#10B981]/20 blur-3xl" />

          <div className="relative flex items-start justify-between mb-6">
            <div>
              <div className="inline-flex items-center gap-1.5 text-xs font-medium uppercase tracking-widest text-[var(--accent-text)] mb-1">
                <Sparkles className="w-3.5 h-3.5" />
                <span>Brand Identity</span>
              </div>
              <DialogTitle className="text-xl sm:text-2xl font-semibold tracking-tight">
                The {BRAND.display_name} Solenoid Mark
              </DialogTitle>
              <p className="text-sm mt-1 text-[var(--text-secondary)]">
                Interlocking &ldquo;S&rdquo; solenoid loop in Atelier Clay and Emerald Pine, engineered for clarity at every scale.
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
            <div className="rounded-xl bg-[#141413] border border-white/[0.1] p-6 flex flex-col items-center justify-center gap-3 relative overflow-hidden group">
              <div className="absolute inset-0 bg-[radial-gradient(circle_at_50%_40%,rgba(200,100,70,0.22),transparent_70%)] opacity-80 group-hover:opacity-100 transition-opacity" />
              <OpenSolenLogo
                size={64}
                variant="color"
                palette="atelier-clay"
                surface="dark"
                idPrefix="modal-clay-dark"
                className="relative z-10 group-hover:scale-105"
              />
              <span className="relative z-10 text-xs font-medium text-zinc-300 tracking-wide">
                Atelier Clay
              </span>
            </div>

            <div className="rounded-xl bg-[#101614] border border-emerald-400/20 p-6 flex flex-col items-center justify-center gap-3 relative overflow-hidden group">
              <div className="absolute inset-0 bg-[radial-gradient(circle_at_50%_40%,rgba(16,185,129,0.22),transparent_70%)] opacity-80 group-hover:opacity-100 transition-opacity" />
              <OpenSolenLogo
                size={64}
                variant="color"
                palette="emerald-pine"
                surface="dark"
                idPrefix="modal-emerald-dark"
                className="relative z-10 group-hover:scale-105"
              />
              <span className="relative z-10 text-xs font-medium text-emerald-200 tracking-wide">
                Emerald Pine
              </span>
            </div>

            <div className="rounded-xl bg-[#FAF8F5] border border-stone-200 p-6 flex flex-col items-center justify-center gap-3 group">
              <div className="flex items-center gap-3">
                <OpenSolenLogo
                  size={48}
                  variant="color"
                  palette="atelier-clay"
                  surface="light"
                  idPrefix="modal-clay-light"
                  className="group-hover:scale-105"
                />
                <OpenSolenLogo
                  size={48}
                  variant="color"
                  palette="emerald-pine"
                  surface="light"
                  idPrefix="modal-emerald-light"
                  className="group-hover:scale-105"
                />
              </div>
              <span className="text-xs font-medium text-stone-600 tracking-wide">
                Light Surface
              </span>
            </div>
          </div>

          <div
            className={`rounded-xl p-4 border ${
              isDark ? 'bg-white/[0.02] border-white/[0.06]' : 'bg-stone-50 border-stone-200/80'
            }`}
          >
            <div className="text-xs font-medium uppercase tracking-wider opacity-60 mb-3">
              Atelier Clay &amp; Emerald Pine Spectrum
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              {[
                { name: 'Kiln Terracotta', hex: '#C86446' },
                { name: 'Warm Clay', hex: '#E88D6B' },
                { name: 'Deep Emerald', hex: '#10B981' },
                { name: 'Vibrant Jade', hex: '#34D399' },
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
