import React, { useEffect, useRef, useState } from 'react';
import { ArrowDownCircle, Check, RefreshCw, X } from 'lucide-react';
import type { AppUpdatePhase } from '../hooks/useAppUpdater';

export interface UpdateStatusPillProps {
  currentVersion: string;
  phase: AppUpdatePhase;
  availableVersion: string | null;
  downloadPercent: number;
  dismissedForSession: boolean;
  pendingActiveWorkConfirm: boolean;
  hasActiveWork: boolean;
  onOpenAbout: () => void;
  onDownloadUpdate: () => void;
  onRequestInstall: (hasActiveWork: boolean) => void;
  onConfirmInstallNow: () => void;
  onCancelInstallConfirm: () => void;
  onDismissPill: () => void;
}

/**
 * Bottom-left Sidebar footer live version chip + 6-state non-intrusive Update Pill (Task AI).
 *
 * States:
 * 1. Idle: quiet 11.5px monospace version chip (`v2.0.0`) — left-click opens About & Updates,
 *    right-click copies `OpenSolen v<version> (Windows x64)` with inline `Copied` confirmation.
 * 2. Checking: silent in sidebar during background check (stays as quiet version chip).
 * 3. Update Available: expands to accent-tinted pill `Update vX.Y.Z available` + `Update` + `×`.
 * 4. Downloading: `Downloading vX.Y.Z · 64%` with slim inline progress bar.
 * 5. Ready to Install: `Restart to update (vX.Y.Z)`.
 * 6. Guarded Active-Work Restart: inline confirmation before restarting while a stream/task runs.
 */
export const UpdateStatusPill: React.FC<UpdateStatusPillProps> = ({
  currentVersion,
  phase,
  availableVersion,
  downloadPercent,
  dismissedForSession,
  pendingActiveWorkConfirm,
  hasActiveWork,
  onOpenAbout,
  onDownloadUpdate,
  onRequestInstall,
  onConfirmInstallNow,
  onCancelInstallConfirm,
  onDismissPill,
}) => {
  const [copied, setCopied] = useState(false);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const cleanVersion = (currentVersion || '').replace(/^v/i, '');
  const versionLabel = cleanVersion ? `v${cleanVersion}` : 'v—';
  const cleanAvailable = (availableVersion || '').replace(/^v/i, '');

  const handleCopyVersion = (e: React.MouseEvent) => {
    e.preventDefault();
    const text = `OpenSolen v${cleanVersion || 'unknown'} (Windows x64)`;
    try {
      if (navigator?.clipboard?.writeText) {
        void navigator.clipboard.writeText(text);
      }
    } catch {
      // ignore clipboard errors in restricted contexts
    }
    setCopied(true);
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = window.setTimeout(() => {
      setCopied(false);
    }, 1500);
  };

  // State 6: Guarded Active-Work Restart inline confirmation
  if (pendingActiveWorkConfirm) {
    return (
      <div
        data-testid="update-active-work-confirm"
        role="alertdialog"
        aria-label="Confirm restart while response is running"
        className="w-full rounded-[10px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-2.5 space-y-2 text-[11.5px]"
      >
        <p className="text-[var(--text-primary)] leading-snug">
          A response is still running. Wait to finish, or restart now?
        </p>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={onCancelInstallConfirm}
            className="flex-1 px-2 py-1 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors duration-150 font-medium"
          >
            Wait
          </button>
          <button
            type="button"
            onClick={onConfirmInstallNow}
            className="flex-1 px-2 py-1 rounded-[8px] bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all duration-150 font-semibold"
          >
            Restart now
          </button>
        </div>
      </div>
    );
  }

  // State 5: Ready to Install
  if (phase === 'ready' && cleanAvailable) {
    return (
      <button
        type="button"
        data-testid="update-pill-ready"
        onClick={() => onRequestInstall(hasActiveWork)}
        className="w-full flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-[8px] bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all duration-150 text-[11.5px] font-semibold"
      >
        <span className="flex items-center gap-1.5 min-w-0">
          <RefreshCw className="w-3.5 h-3.5 shrink-0" />
          <span className="truncate">Restart to update (v{cleanAvailable})</span>
        </span>
      </button>
    );
  }

  // State 4: Downloading
  if (phase === 'downloading' && cleanAvailable) {
    const pct = Math.max(0, Math.min(100, Math.round(downloadPercent)));
    return (
      <div
        data-testid="update-pill-downloading"
        className="w-full rounded-[8px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] px-2.5 py-1.5 space-y-1.5"
      >
        <div className="flex items-center justify-between gap-2 text-[11.5px] text-[var(--text-primary)]">
          <span className="truncate font-medium">
            Downloading v{cleanAvailable} · {pct}%
          </span>
        </div>
        <div
          role="progressbar"
          aria-valuenow={pct}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label="Update download progress"
          className="h-1 w-full rounded-full bg-[var(--bg-l3)] overflow-hidden"
        >
          <div
            className="h-full rounded-full bg-[var(--accent-fill)] transition-[width] duration-150"
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>
    );
  }

  // State 3: Update Available (unless dismissed for this session)
  if (phase === 'available' && cleanAvailable && !dismissedForSession) {
    return (
      <div
        data-testid="update-pill-available"
        className="w-full flex items-center justify-between gap-1.5 px-2.5 py-1.5 rounded-[8px] border border-[var(--border-subtle)] bg-[var(--accent-tint)] text-[11.5px]"
      >
        <button
          type="button"
          onClick={onOpenAbout}
          className="flex items-center gap-1.5 min-w-0 text-start text-[var(--accent-text)] hover:underline font-medium"
          title="View update details in About & Updates"
        >
          <ArrowDownCircle className="w-3.5 h-3.5 shrink-0" />
          <span className="truncate">Update v{cleanAvailable} available</span>
        </button>
        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={onDownloadUpdate}
            className="px-2 py-0.5 rounded-[6px] bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all duration-150 font-semibold text-[11px]"
          >
            Update
          </button>
          <button
            type="button"
            onClick={onDismissPill}
            aria-label="Dismiss update notification for this session"
            title="Dismiss for this session"
            className="p-0.5 rounded-[6px] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors duration-150"
          >
            <X className="w-3 h-3" />
          </button>
        </div>
      </div>
    );
  }

  // States 1 & 2: Idle (or silent background checking) — Quiet 11.5px monospace version chip
  return (
    <button
      type="button"
      data-testid="sidebar-version-chip"
      onClick={onOpenAbout}
      onContextMenu={handleCopyVersion}
      title="About & Updates (right-click to copy version)"
      aria-label={`OpenSolen ${versionLabel} — Open About and Updates`}
      className="inline-flex items-center gap-1 px-2 py-1 rounded-[8px] text-[11.5px] font-mono text-[var(--text-muted)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors duration-150 shrink-0"
    >
      {copied ? (
        <>
          <Check className="w-3 h-3 text-[var(--success)]" />
          <span className="text-[var(--success)] font-sans">Copied</span>
        </>
      ) : (
        <span>{versionLabel}</span>
      )}
    </button>
  );
};
