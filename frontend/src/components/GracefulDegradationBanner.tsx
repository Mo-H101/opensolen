import React from 'react';
import { BRAND } from '../config/brand';
import {
  AlertTriangle,
  Download,
  FileText,
  Settings,
  ShieldAlert,
  Volume2,
  X,
} from 'lucide-react';

export interface GracefulDegradationBannerProps {
  kind: 'pdf_direct_read' | 'tts_browser_fallback' | 'tts_runtime_error';
  detail?: string;
  packInstalled?: boolean;
  onInstallPack: () => void;
  onDismiss: () => void;
}

export const GracefulDegradationBanner: React.FC<GracefulDegradationBannerProps> = ({
  kind,
  detail,
  packInstalled = false,
  onInstallPack,
  onDismiss,
}) => {
  const isPdf = kind === 'pdf_direct_read';
  const isTtsRuntimeError = kind === 'tts_runtime_error' || (kind === 'tts_browser_fallback' && packInstalled);
  const Icon = isPdf ? FileText : Volume2;
  const title = isPdf
    ? 'Direct PDF Read Active (<= 12k tokens)'
    : isTtsRuntimeError
    ? 'Neural Voice Error — Using Browser Speech'
    : 'Using Browser Speech Fallback';
  const message =
    detail ||
    (isPdf
      ? 'Document RAG pack is not installed yet — reading this PDF directly in context. Install the optional RAG pack for multi-document semantic search.'
      : isTtsRuntimeError
      ? 'An installed offline neural voice pack failed during synthesis — temporarily using built-in browser speechSynthesis.'
      : 'No offline neural voice pack is installed — using built-in browser speechSynthesis. Install Kokoro EN or Piper FA for offline neural speech.');

  return (
    <aside
      aria-label={title}
      data-testid={`graceful-degradation-${kind}`}
      className="mx-3 sm:mx-6 my-2 rounded-xl border border-[var(--border-interactive)] bg-[var(--bg-l2)] px-3.5 py-2.5 flex items-center justify-between gap-3 flex-wrap"
    >
      <div className="flex items-start gap-2.5 min-w-0 flex-1">
        <div className="w-7 h-7 rounded-lg bg-[var(--accent-tint)] text-[var(--accent-text)] flex items-center justify-center shrink-0 mt-0.5">
          <Icon className="w-3.5 h-3.5" />
        </div>
        <div className="min-w-0">
          <div className="text-xs font-semibold text-[var(--text-primary)]">{title}</div>
          <p className="text-[11px] leading-relaxed text-[var(--text-secondary)]">
            {message}
          </p>
        </div>
      </div>

      <div className="flex items-center gap-1.5 shrink-0">
        {!isTtsRuntimeError && (
          <button
            type="button"
            onClick={onInstallPack}
            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-all"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Install Pack</span>
          </button>
        )}
        <button
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss notice"
          title="Dismiss notice"
          className="p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-colors"
        >
          <X className="w-3.5 h-3.5" />
        </button>
      </div>
    </aside>
  );
};

export interface TerminalRecoveryCardProps {
  configuredMode: 'docker' | 'wsl' | string;
  reason?: string;
  onOpenConnectorsSettings: () => void;
  onReprobe?: () => void;
  reprobing?: boolean;
  onSwitchToAuto?: () => void;
  onDismiss?: () => void;
}

export const TerminalRecoveryCard: React.FC<TerminalRecoveryCardProps> = ({
  configuredMode,
  reason,
  onOpenConnectorsSettings,
  onReprobe,
  reprobing = false,
  onSwitchToAuto,
  onDismiss,
}) => {
  const modeLabel = configuredMode === 'docker' ? 'Docker Desktop' : configuredMode === 'wsl' ? 'WSL2' : configuredMode;
  const steps =
    configuredMode === 'docker'
      ? [
          'Start Docker Desktop and wait until the Linux engine is running.',
          'Verify `docker info` succeeds from a terminal, then click Re-check.',
          'Or switch Terminal Isolation mode to Auto below.',
        ]
      : [
          'Ensure WSL2 is installed and a default distro is available (`wsl --status`).',
          'Start your default distro once if it is stopped, then click Re-check.',
          'Or switch Terminal Isolation mode to Auto below.',
        ];

  return (
    <section
      role="alert"
      aria-label="Terminal sandbox recovery required"
      data-testid="terminal-recovery-card"
      className="mx-3 sm:mx-6 my-2 rounded-2xl border border-[var(--danger)] bg-[var(--bg-l2)] p-4 space-y-3 shadow-sm"
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-start gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded-xl border border-[var(--danger)] bg-[var(--bg-l3)] text-[var(--danger)] flex items-center justify-center shrink-0">
            <ShieldAlert className="w-4 h-4" />
          </div>
          <div className="min-w-0 space-y-1">
            <div className="flex items-center gap-2 flex-wrap">
              <h3 className="text-xs font-semibold text-[var(--text-primary)]">
                Terminal Execution Paused (Fail-Closed)
              </h3>
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold border border-[var(--warning)] text-[var(--warning)] bg-[var(--bg-l1)]">
                <AlertTriangle className="w-3 h-3" />
                <span>{modeLabel} Unavailable</span>
              </span>
            </div>
            <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
              {reason ||
                `${BRAND.display_name} is configured for explicit ${modeLabel} isolation and paused safely instead of silently downgrading to Local Workspace Jail.`}
            </p>
          </div>
        </div>
        {onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            aria-label="Dismiss recovery notice"
            className="p-1 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)]"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
      </div>

      <ol className="list-decimal ps-5 space-y-1 text-[11px] text-[var(--text-secondary)]">
        {steps.map((step, i) => (
          <li key={i}>{step}</li>
        ))}
      </ol>

      <div className="flex items-center justify-end gap-2 flex-wrap">
        {onReprobe && (
          <button
            type="button"
            disabled={reprobing}
            onClick={onReprobe}
            data-testid="terminal-recovery-recheck"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border border-[var(--border-interactive)] bg-[var(--bg-l1)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-colors"
          >
            <span>{reprobing ? 'Checking…' : 'Re-check'}</span>
          </button>
        )}
        {onSwitchToAuto && (
          <button
            type="button"
            onClick={onSwitchToAuto}
            data-testid="terminal-recovery-switch-auto"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold border border-[var(--accent-fill)] text-[var(--accent-text)] bg-[var(--accent-tint)] hover:brightness-105 focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-all"
          >
            <span>Switch to Auto</span>
          </button>
        )}
        <button
          type="button"
          onClick={onOpenConnectorsSettings}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-all"
        >
          <Settings className="w-3.5 h-3.5" />
          <span>Open Connectors &amp; Tools</span>
        </button>
      </div>
    </section>
  );
};

export default GracefulDegradationBanner;
