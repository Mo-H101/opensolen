import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, Download, Pause, Play, X } from 'lucide-react';
import type { PackItem } from '../api/opensolen';
import { Progress } from './ui/Progress';

const ACTIVE_STATUSES = new Set([
  'queued',
  'downloading',
  'paused',
  'verifying',
  'extracting',
  'failed',
]);

const INDETERMINATE_STATUSES = new Set(['queued', 'verifying', 'extracting']);

export interface DownloadsPillProps {
  packs: PackItem[];
  onPause: (packId: string) => void | Promise<void>;
  onResume: (packId: string) => void | Promise<void>;
  onCancel: (packId: string) => void | Promise<void>;
  onOpenPacksSettings: () => void;
  onAnnounce?: (message: string) => void;
}

function getMilestoneKey(pack: PackItem): string | null {
  const st = pack.status;
  if (st === 'installed') return 'complete';
  if (st === 'failed') return 'failed';
  if (st === 'verifying') return 'verifying';
  if (st === 'extracting') return 'extracting';
  if (st === 'queued') return 'started';
  if (st === 'downloading') {
    const pct = Math.floor(pack.progress_pct || 0);
    if (pct >= 75) return '75';
    if (pct >= 50) return '50';
    if (pct >= 25) return '25';
    return 'started';
  }
  return null;
}

function formatMilestoneMessage(pack: PackItem, milestone: string): string {
  switch (milestone) {
    case 'started':
      return `${pack.name}: Started download.`;
    case '25':
      return `${pack.name}: 25% downloaded.`;
    case '50':
      return `${pack.name}: 50% downloaded.`;
    case '75':
      return `${pack.name}: 75% downloaded.`;
    case 'verifying':
      return `${pack.name}: Verifying SHA-256 integrity.`;
    case 'extracting':
      return `${pack.name}: Extracting files.`;
    case 'complete':
      return `${pack.name}: Complete and ready to use.`;
    case 'failed':
      return `${pack.name}: Failed${pack.error ? ` — ${pack.error}` : ''}.`;
    default:
      return '';
  }
}

function formatStatusLabel(pack: PackItem): string {
  switch (pack.status) {
    case 'queued':
      return 'Queued';
    case 'downloading':
      return `${Math.min(99, Math.round(pack.progress_pct || 0))}%`;
    case 'paused':
      return `Paused (${Math.round(pack.progress_pct || 0)}%)`;
    case 'verifying':
      return 'Verifying SHA-256…';
    case 'extracting':
      return 'Extracting…';
    default:
      return pack.status;
  }
}

export const DownloadsPill: React.FC<DownloadsPillProps> = ({
  packs,
  onPause,
  onResume,
  onCancel,
  onOpenPacksSettings,
  onAnnounce,
}) => {
  const lastMilestoneRef = useRef<Map<string, string>>(new Map());
  const [dismissedFailedIds, setDismissedFailedIds] = useState<Set<string>>(() => new Set());

  useEffect(() => {
    setDismissedFailedIds((prev) => {
      if (prev.size === 0) return prev;
      let changed = false;
      const next = new Set(prev);
      for (const pack of packs) {
        if (pack.status !== 'failed' && next.has(pack.id)) {
          next.delete(pack.id);
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [packs]);

  useEffect(() => {
    if (!onAnnounce) return;
    for (const pack of packs) {
      const milestone = getMilestoneKey(pack);
      if (!milestone) continue;
      const prev = lastMilestoneRef.current.get(pack.id);
      if (prev === milestone) continue;
      // Only announce terminal states if we previously observed the pack active
      if ((milestone === 'complete' || milestone === 'failed') && !prev) {
        lastMilestoneRef.current.set(pack.id, milestone);
        continue;
      }
      lastMilestoneRef.current.set(pack.id, milestone);
      const msg = formatMilestoneMessage(pack, milestone);
      if (msg) {
        onAnnounce(msg);
      }
    }
  }, [packs, onAnnounce]);

  const activePacks = packs.filter(
    (p) => ACTIVE_STATUSES.has(p.status) && !(p.status === 'failed' && dismissedFailedIds.has(p.id))
  );
  if (activePacks.length === 0) {
    return null;
  }

  const failedPacks = activePacks.filter((p) => p.status === 'failed');

  const handleClearFailed = () => {
    if (failedPacks.length === 0) return;
    setDismissedFailedIds((prev) => {
      const next = new Set(prev);
      for (const fp of failedPacks) {
        next.add(fp.id);
      }
      return next;
    });
    for (const fp of failedPacks) {
      void onCancel(fp.id);
    }
  };

  return (
    <section
      aria-label="Active pack downloads"
      data-testid="sidebar-downloads-pill"
      className="mx-3 mb-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-2.5 space-y-2 shadow-sm"
    >
      <div className="flex items-center justify-between gap-1.5">
        <button
          type="button"
          onClick={onOpenPacksSettings}
          className="flex-1 min-w-0 flex items-center justify-between gap-2 text-start rounded-lg px-1 py-0.5 hover:bg-[var(--bg-l3)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-colors"
        >
          <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-[var(--text-primary)] truncate">
            <Download className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
            <span className="truncate">
              Downloads ({activePacks.length})
            </span>
          </span>
          <span className="text-[10px] font-medium text-[var(--accent-text)] shrink-0">
            Manage
          </span>
        </button>

        {failedPacks.length > 0 && (
          <button
            type="button"
            onClick={handleClearFailed}
            data-testid="downloads-clear-failed"
            className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold border border-[var(--danger)]/40 text-[var(--danger)] hover:bg-[var(--danger)]/10 focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-colors shrink-0"
          >
            Clear failed
          </button>
        )}
      </div>

      <div className="space-y-2">
        {activePacks.map((pack) => {
          const isIndeterminate = INDETERMINATE_STATUSES.has(pack.status);
          const isPaused = pack.status === 'paused';
          const isFailed = pack.status === 'failed';
          const canPause = pack.status === 'downloading' || pack.status === 'queued';

          return (
            <div
              key={pack.id}
              data-testid={`download-item-${pack.id}`}
              className={`rounded-lg border bg-[var(--bg-l1)] p-2 space-y-1.5 ${
                isFailed ? 'border-[var(--danger)]/40' : 'border-[var(--border-subtle)]'
              }`}
            >
              <div className="flex items-center justify-between gap-1.5">
                <span className="text-[11px] font-medium text-[var(--text-primary)] truncate">
                  {pack.name}
                </span>
                <div className="flex items-center gap-1 shrink-0">
                  {canPause && (
                    <button
                      type="button"
                      onClick={() => void onPause(pack.id)}
                      aria-label={`Pause ${pack.name}`}
                      title={`Pause ${pack.name}`}
                      className="p-1 rounded-md text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-colors"
                    >
                      <Pause className="w-3 h-3" />
                    </button>
                  )}
                  {isPaused && (
                    <button
                      type="button"
                      onClick={() => void onResume(pack.id)}
                      aria-label={`Resume ${pack.name}`}
                      title={`Resume ${pack.name}`}
                      className="p-1 rounded-md text-[var(--accent-text)] hover:bg-[var(--accent-tint)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-colors"
                    >
                      <Play className="w-3 h-3" />
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => {
                      if (isFailed) {
                        setDismissedFailedIds((prev) => new Set(prev).add(pack.id));
                      }
                      void onCancel(pack.id);
                    }}
                    aria-label={isFailed ? `Dismiss ${pack.name}` : `Cancel ${pack.name}`}
                    title={isFailed ? `Dismiss ${pack.name}` : `Cancel ${pack.name}`}
                    className={
                      isFailed
                        ? 'inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md border border-[var(--danger)]/40 text-[var(--danger)] hover:bg-[var(--danger)]/10 focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-colors'
                        : 'p-1 rounded-md text-[var(--text-secondary)] hover:text-[var(--danger)] hover:bg-[var(--bg-l3)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-colors'
                    }
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              </div>

              {isFailed ? (
                <div className="flex items-start gap-1.5 text-[10px] text-[var(--danger)]">
                  <AlertTriangle className="w-3 h-3 shrink-0 mt-0.5" />
                  <span className="line-clamp-2">
                    {pack.error || 'Download failed. Open Optional Packs to retry.'}
                  </span>
                </div>
              ) : (
                <div className="space-y-1">
                  <Progress
                    value={isIndeterminate ? null : Math.min(99, Math.round(pack.progress_pct || 0))}
                    label={formatStatusLabel(pack)}
                    aria-label={`${pack.name} download progress`}
                  />
                  {pack.status_detail && (
                    <div className="text-[10px] text-[var(--text-secondary)] truncate">
                      {pack.status_detail}
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
};

export default DownloadsPill;
