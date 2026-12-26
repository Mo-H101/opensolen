import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Play, Square } from 'lucide-react';

export interface AutoContinueBarProps {
  onContinue: () => void;
  disabled?: boolean;
  durationSeconds?: number;
  reasonText?: string;
  conversationKey?: string;
}

const TICK_INTERVAL_MS = 100;

export const AutoContinueBar: React.FC<AutoContinueBarProps> = ({
  onContinue,
  disabled = false,
  durationSeconds = 10,
  reasonText,
  conversationKey = '',
}) => {
  const totalMs = Math.max(1000, Math.round(durationSeconds * 1000));
  const [remainingMs, setRemainingMs] = useState<number>(totalMs);
  const [stopped, setStopped] = useState<boolean>(false);
  const [triggered, setTriggered] = useState<boolean>(false);

  const onContinueRef = useRef(onContinue);
  onContinueRef.current = onContinue;
  const firedRef = useRef<boolean>(false);

  // Reset countdown cleanly if the message/conversation identity changes
  useEffect(() => {
    firedRef.current = false;
    setRemainingMs(totalMs);
    setStopped(false);
    setTriggered(false);
  }, [conversationKey, totalMs]);

  useEffect(() => {
    if (disabled || stopped || triggered || firedRef.current) {
      return;
    }
    const startedAt = Date.now();
    const timerId = window.setInterval(() => {
      const elapsed = Date.now() - startedAt;
      const nextRemaining = Math.max(0, totalMs - elapsed);
      setRemainingMs(nextRemaining);
      if (nextRemaining <= 0) {
        window.clearInterval(timerId);
        if (!firedRef.current) {
          firedRef.current = true;
          setTriggered(true);
          onContinueRef.current();
        }
      }
    }, TICK_INTERVAL_MS);

    return () => {
      window.clearInterval(timerId);
    };
  }, [disabled, stopped, triggered, totalMs, conversationKey]);

  const handleStop = useCallback(() => {
    firedRef.current = true;
    setStopped(true);
  }, []);

  const handleContinueNow = useCallback(() => {
    if (disabled) return;
    firedRef.current = true;
    setTriggered(true);
    onContinueRef.current();
  }, [disabled]);

  const remainingSeconds = Math.ceil(remainingMs / 1000);
  const elapsedPct = Math.min(100, Math.max(0, ((totalMs - remainingMs) / totalMs) * 100));

  return (
    <div
      data-testid="incomplete-recovery-banner"
      className="mt-3 flex flex-col gap-2 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] px-3.5 py-2.5 text-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-col gap-0.5 min-w-0">
          {reasonText && (
            <span className="text-[var(--text-secondary)]">{reasonText}</span>
          )}
          <span
            data-testid="auto-continue-status"
            className="text-[11px] font-medium text-[var(--text-muted)] tabular-nums"
          >
            {stopped
              ? 'Auto-continue stopped. Click Continue now when ready.'
              : triggered || disabled
              ? 'Continuing…'
              : `Continuing automatically in ${remainingSeconds}s…`}
          </span>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {!stopped && !triggered && !disabled && (
            <button
              type="button"
              data-testid="auto-continue-stop-btn"
              onClick={handleStop}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)]"
            >
              <Square className="w-3 h-3 fill-current" aria-hidden="true" />
              <span>Stop</span>
            </button>
          )}
          <button
            type="button"
            disabled={disabled}
            onClick={handleContinueNow}
            data-testid="continue-generation-btn"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)]"
          >
            <Play className="w-3 h-3 fill-current" aria-hidden="true" />
            <span>Continue now</span>
          </button>
        </div>
      </div>

      {!stopped && (
        <div
          role="progressbar"
          aria-label="Auto-continue countdown"
          aria-valuemin={0}
          aria-valuemax={durationSeconds}
          aria-valuenow={remainingSeconds}
          data-testid="auto-continue-progressbar"
          className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-l3)]"
        >
          <div
            className="h-full rounded-full bg-[var(--accent-fill)] transition-[width] duration-100 ease-linear"
            style={{ width: `${elapsedPct}%` }}
          />
        </div>
      )}
    </div>
  );
};

export default AutoContinueBar;
