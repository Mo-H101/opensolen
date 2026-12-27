import React, { useEffect, useRef } from 'react';
import { Check, ChevronRight, Loader2, RefreshCw, X } from 'lucide-react';

/**
 * IME composition guard for Enter-to-save / submit handlers (Persian, CJK safety).
 */
export function isImeComposing(
  e: React.KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>
): boolean {
  const native = e.nativeEvent as KeyboardEvent & { keyCode?: number };
  return Boolean(native.isComposing || e.keyCode === 229 || native.keyCode === 229);
}

export interface SettingsSectionProps {
  title: string;
  description?: string;
  action?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}

export const SettingsSection: React.FC<SettingsSectionProps> = ({
  title,
  description,
  action,
  children,
  className = '',
}) => (
  <section className={`space-y-3 ${className}`}>
    <div className="flex items-start justify-between gap-4">
      <div className="min-w-0">
        <h3 className="text-[14px] font-semibold text-[var(--text-primary)] tracking-[-0.01em]">
          {title}
        </h3>
        {description && (
          <p className="mt-0.5 text-[12.5px] text-[var(--text-secondary)] leading-relaxed">
            {description}
          </p>
        )}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
    <div className="space-y-2">{children}</div>
  </section>
);

export interface SettingsSummaryRowProps {
  icon?: React.ReactNode;
  title: string;
  subtitle?: string;
  badge?: React.ReactNode;
  meta?: React.ReactNode;
  trailing?: React.ReactNode;
  actionLabel?: string;
  onAction?: (triggerEl: HTMLElement | null) => void;
  disabled?: boolean;
  testId?: string;
}

/**
 * Crisp `min-h-[56px]` progressive-disclosure summary row with single-stroke 1px border,
 * 10px radius, and <= 150ms hover transition.
 */
export const SettingsSummaryRow: React.FC<SettingsSummaryRowProps> = ({
  icon,
  title,
  subtitle,
  badge,
  meta,
  trailing,
  actionLabel,
  onAction,
  disabled = false,
  testId,
}) => {
  const btnRef = useRef<HTMLButtonElement | null>(null);

  return (
    <div
      data-testid={testId}
      className="min-h-[56px] flex items-center justify-between gap-3 px-4 py-3 rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] transition-colors duration-150"
    >
      <div className="flex items-center gap-3 min-w-0 flex-1">
        {icon && (
          <div className="w-8 h-8 rounded-[8px] bg-[var(--bg-l1)] border border-[var(--border-subtle)] flex items-center justify-center shrink-0 text-[var(--accent-text)]">
            {icon}
          </div>
        )}
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-[13.5px] font-medium text-[var(--text-primary)] truncate">
              {title}
            </span>
            {badge}
          </div>
          {subtitle && (
            <p className="text-[12px] text-[var(--text-secondary)] truncate mt-0.5">{subtitle}</p>
          )}
        </div>
      </div>

      <div className="flex items-center gap-2.5 shrink-0">
        {meta && <span className="text-[12px] text-[var(--text-muted)] hidden sm:inline">{meta}</span>}
        {trailing}
        {onAction && actionLabel && (
          <button
            ref={btnRef}
            type="button"
            disabled={disabled}
            onClick={() => onAction(btnRef.current)}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-[8px] text-[12.5px] font-medium text-[var(--text-primary)] bg-[var(--bg-l1)] border border-[var(--border-subtle)] hover:border-[var(--border-interactive)] hover:bg-[var(--bg-l2)] transition-colors duration-150 disabled:opacity-50"
          >
            <span>{actionLabel}</span>
            <ChevronRight className="w-3.5 h-3.5 text-[var(--text-muted)] rtl:-scale-x-100" />
          </button>
        )}
      </div>
    </div>
  );
};

export interface SettingsSlideOverDrawerProps {
  open: boolean;
  title: string;
  subtitle?: string;
  onClose: () => void;
  returnFocusTo?: HTMLElement | null;
  footer?: React.ReactNode;
  children: React.ReactNode;
  testId?: string;
}

/**
 * 480px Right Slide-Over Drawer for Settings progressive disclosure.
 * - Captures `Esc` before parent Settings closes, restoring focus to the originating row.
 * - Uses native scroll (`flex-1 min-h-0 overflow-y-auto overscroll-contain`).
 */
export const SettingsSlideOverDrawer: React.FC<SettingsSlideOverDrawerProps> = ({
  open,
  title,
  subtitle,
  onClose,
  returnFocusTo,
  footer,
  children,
  testId = 'settings-slide-over-drawer',
}) => {
  const closeBtnRef = useRef<HTMLButtonElement | null>(null);
  const wasOpenRef = useRef(false);

  useEffect(() => {
    if (open) {
      wasOpenRef.current = true;
      closeBtnRef.current?.focus();
    } else if (wasOpenRef.current) {
      wasOpenRef.current = false;
      if (returnFocusTo && typeof returnFocusTo.focus === 'function') {
        returnFocusTo.focus();
      }
    }
  }, [open, returnFocusTo]);

  useEffect(() => {
    if (!open) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        e.stopPropagation();
        e.stopImmediatePropagation();
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown, true);
    return () => window.removeEventListener('keydown', handleKeyDown, true);
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="presentation">
      <button
        type="button"
        aria-label={`Close ${title} drawer`}
        onClick={onClose}
        className="fixed inset-0 bg-black/45 backdrop-blur-[2px] transition-opacity duration-150"
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={title}
        data-testid={testId}
        className="relative z-10 flex h-full w-full max-w-[480px] flex-col border-s border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] shadow-2xl overflow-hidden"
      >
        <div className="shrink-0 flex items-start justify-between gap-3 px-5 py-4 border-b border-[var(--border-subtle)] bg-[var(--bg-l1)]">
          <div className="min-w-0">
            <h2 className="text-[15px] font-semibold text-[var(--text-primary)] truncate">
              {title}
            </h2>
            {subtitle && (
              <p className="mt-0.5 text-[12px] text-[var(--text-secondary)] truncate">{subtitle}</p>
            )}
          </div>
          <button
            ref={closeBtnRef}
            type="button"
            onClick={onClose}
            aria-label="Close drawer"
            className="p-1.5 rounded-[8px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors duration-150"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain px-5 py-5 space-y-5">
          {children}
        </div>

        {footer && (
          <div className="shrink-0 px-5 py-3.5 border-t border-[var(--border-subtle)] bg-[var(--bg-l1)] flex items-center justify-between gap-3">
            {footer}
          </div>
        )}
      </aside>
    </div>
  );
};

export type QuietSaveState = 'idle' | 'saving' | 'saved' | 'error';

export interface QuietSaveIndicatorProps {
  state: QuietSaveState;
  errorMessage?: string | null;
  onRetry?: () => void;
}

export const QuietSaveIndicator: React.FC<QuietSaveIndicatorProps> = ({
  state,
  errorMessage,
  onRetry,
}) => (
  <div
    data-testid="settings-quiet-save-status"
    aria-live="polite"
    className="min-w-[110px] flex items-center justify-end gap-1.5 text-[12px] font-medium"
  >
    {state === 'saving' && (
      <span className="inline-flex items-center gap-1.5 text-[var(--text-muted)]">
        <Loader2 className="w-3.5 h-3.5 animate-spin" />
        <span>Saving…</span>
      </span>
    )}
    {state === 'saved' && (
      <span className="inline-flex items-center gap-1 text-[var(--success)]">
        <Check className="w-3.5 h-3.5" />
        <span>Saved</span>
      </span>
    )}
    {state === 'error' && (
      <span className="inline-flex items-center gap-1.5 text-[var(--danger)]">
        <span className="truncate max-w-[160px]" title={errorMessage || 'Save failed'}>
          Save failed
        </span>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-0.5 underline hover:no-underline"
          >
            <RefreshCw className="w-3 h-3" />
            <span>Retry</span>
          </button>
        )}
      </span>
    )}
  </div>
);
