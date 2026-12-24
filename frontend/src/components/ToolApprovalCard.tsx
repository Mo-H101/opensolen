import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Container,
  Loader2,
  Shield,
  ShieldAlert,
  Terminal,
  X,
} from 'lucide-react';
import { ToolApprovalRequest } from '../api/opensolen';
import { scanUnicodeXray, type UnicodeXrayMode } from '../utils/unicodeXray';

interface ToolApprovalCardProps {
  approval: ToolApprovalRequest;
  isDark: boolean;
  onDecision: (approvalId: string, approved: boolean) => Promise<void>;
}

const SERVER_LABELS: Record<string, string> = {
  memory: 'Memory',
  web_search: 'Web Search',
  duckduckgo: 'Web Search',
  searxng: 'Web Search',
  filesystem: 'Filesystem',
  github: 'GitHub',
  email: 'Email',
  playwright: 'Browser',
  terminal: 'Terminal',
};

const XrayText: React.FC<{
  text: string;
  mode: UnicodeXrayMode;
  isDark: boolean;
}> = ({ text, mode, isDark }) => {
  const result = useMemo(() => scanUnicodeXray(text, { mode }), [text, mode]);
  if (!result.hasSuspicious) {
    return <>{text}</>;
  }
  return (
    <>
      {result.segments.map((seg, idx) =>
        seg.flagged ? (
          <span
            key={idx}
            data-testid="unicode-xray-badge"
            title={`Hidden Unicode ${seg.hex} (${seg.category})`}
            className={`inline-block mx-0.5 px-1 py-0 rounded text-[10px] font-mono font-bold border ${
              isDark
                ? 'bg-rose-500/25 border-rose-400/60 text-rose-200'
                : 'bg-rose-100 border-rose-400 text-rose-800'
            }`}
          >
            {seg.text}
          </span>
        ) : (
          <React.Fragment key={idx}>{seg.text}</React.Fragment>
        )
      )}
    </>
  );
};

export const ToolApprovalCard: React.FC<ToolApprovalCardProps> = ({
  approval,
  isDark,
  onDecision,
}) => {
  const [submitting, setSubmitting] = useState<'approve' | 'deny' | null>(null);

  const serverLabel =
    SERVER_LABELS[approval.server_id] ||
    approval.server_id.charAt(0).toUpperCase() + approval.server_id.slice(1);

  const handleClick = async (approved: boolean) => {
    setSubmitting(approved ? 'approve' : 'deny');
    try {
      await onDecision(approval.approval_id, approved);
    } finally {
      setSubmitting(null);
    }
  };

  const isTerminalCmd = approval.tool_name === 'opensolen_run_command';
  const terminalBackend = (approval.isolation_backend || 'local').toLowerCase();
  const terminalDockerNet = (approval.docker_network || 'none').toLowerCase();
  const displayReason = isTerminalCmd
    ? terminalBackend === 'docker'
      ? `Executes a terminal command inside an isolated Docker container (${
          terminalDockerNet === 'bridge' ? 'bridge network' : 'no network'
        }, workspace mounted at /workspace). Explicit user approval is always required.`
      : terminalBackend === 'wsl'
      ? 'Executes a terminal command inside a WSL2 Linux sandbox (workspace-scoped). Explicit user approval is always required.'
      : terminalBackend === 'unavailable'
      ? approval.reason ||
        'Requested terminal isolation backend is unavailable; execution will fail closed.'
      : approval.reason
    : approval.reason;

  const serializedArgs = useMemo(
    () => JSON.stringify(approval.arguments || {}, null, 2),
    [approval.arguments]
  );

  const canonicalArgv = useMemo(() => {
    if (!isTerminalCmd) return [] as string[];
    const exe = String(approval.arguments?.executable || '');
    const rawArgs = Array.isArray(approval.arguments?.args)
      ? (approval.arguments.args as unknown[]).map((a) => String(a))
      : [];
    return exe ? [exe, ...rawArgs] : rawArgs;
  }, [isTerminalCmd, approval.arguments]);

  const plainSummary = (approval.summary || '').trim();

  const detectedUnicodeCodes = useMemo(() => {
    const codes = new Set<string>();
    if (plainSummary) {
      scanUnicodeXray(plainSummary, { mode: 'prose' }).uniqueHexCodes.forEach((c) => codes.add(c));
    }
    const reasonScan = scanUnicodeXray(displayReason || '', { mode: 'prose' });
    reasonScan.uniqueHexCodes.forEach((c) => codes.add(c));

    const toolNameScan = scanUnicodeXray(approval.tool_name || '', { mode: 'command' });
    toolNameScan.uniqueHexCodes.forEach((c) => codes.add(c));

    const argsScan = scanUnicodeXray(serializedArgs, { mode: 'command' });
    argsScan.uniqueHexCodes.forEach((c) => codes.add(c));

    return Array.from(codes);
  }, [plainSummary, displayReason, approval.tool_name, serializedArgs]);

  return (
    <section
      aria-label={`Tool approval required for ${approval.display_name || approval.tool_name}`}
      data-tool-approval-card="true"
      data-opensolen-approval-pending="true"
      className={`opensolen-approval-card mb-3 rounded-2xl border p-4 shadow-lg opensolen-fade-in ${
        isDark
          ? 'bg-[#121016] border-amber-500/40 text-zinc-100 shadow-amber-950/20'
          : 'bg-amber-50/70 border-amber-300 text-slate-900 shadow-amber-100/60'
      }`}
    >
      <div className="flex items-start justify-between gap-3 mb-2.5">
        <div className="flex items-start gap-2.5 min-w-0">
          <div
            className={`w-8 h-8 rounded-xl flex items-center justify-center shrink-0 border ${
              isDark
                ? 'bg-amber-500/15 border-amber-500/35 text-amber-300'
                : 'bg-amber-100 border-amber-300 text-amber-700'
            }`}
          >
            <ShieldAlert className="w-4 h-4" />
          </div>
          <div className="min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <h3
                tabIndex={-1}
                data-tool-approval-heading="true"
                className="text-xs font-semibold tracking-tight"
              >
                Approval Required
              </h3>
              <span
                className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border ${
                  isDark
                    ? 'bg-white/[0.06] border-white/[0.12] text-zinc-200'
                    : 'bg-white border-amber-200 text-slate-700'
                }`}
              >
                {serverLabel}
              </span>
              <span
                dir="ltr"
                style={{ unicodeBidi: 'isolate' }}
                className="opensolen-ltr-isolate font-mono text-[11px] font-medium text-amber-400"
              >
                <XrayText
                  text={approval.display_name || approval.tool_name}
                  mode="command"
                  isDark={isDark}
                />
              </span>
            </div>
            {plainSummary && (
              <p
                dir="auto"
                data-testid="tool-approval-summary"
                className={`text-[13px] font-medium mt-1.5 leading-snug ${
                  isDark ? 'text-zinc-100' : 'text-slate-900'
                }`}
              >
                <XrayText text={plainSummary} mode="prose" isDark={isDark} />
              </p>
            )}
            {displayReason && displayReason !== plainSummary && (
              <p
                dir="auto"
                className={`text-[11px] mt-1 leading-relaxed ${
                  isDark ? 'text-zinc-400' : 'text-slate-600'
                }`}
              >
                <XrayText text={displayReason} mode="prose" isDark={isDark} />
              </p>
            )}
          </div>
        </div>
      </div>

      {detectedUnicodeCodes.length > 0 && (
        <div
          role="alert"
          data-testid="unicode-xray-warning"
          className={`mb-3 rounded-xl border px-3 py-2 text-[11px] flex items-start gap-2 ${
            isDark
              ? 'bg-rose-500/15 border-rose-500/45 text-rose-200'
              : 'bg-rose-50 border-rose-300 text-rose-800'
          }`}
        >
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-rose-400" />
          <div className="leading-relaxed">
            <span className="font-semibold">Hidden Unicode characters detected: </span>
            <span className="font-mono">{detectedUnicodeCodes.join(', ')}</span>
            <span> — review carefully before approving.</span>
          </div>
        </div>
      )}

      {isTerminalCmd && (() => {
        let badgeLabel = 'Local Workspace Jail';
        let badgeCls = isDark
          ? 'bg-amber-500/15 border-amber-500/35 text-amber-300'
          : 'bg-amber-50 border-amber-300 text-amber-800';
        let BadgeIcon = Shield;
        if (terminalBackend === 'docker') {
          badgeLabel =
            terminalDockerNet === 'bridge'
              ? 'Docker Sandbox (Bridge)'
              : 'Docker Sandbox (No Net)';
          badgeCls = isDark
            ? 'bg-emerald-500/15 border-emerald-500/35 text-emerald-300'
            : 'bg-emerald-50 border-emerald-300 text-emerald-800';
          BadgeIcon = Container;
        } else if (terminalBackend === 'wsl') {
          badgeLabel = 'WSL2 Sandbox';
          badgeCls = isDark
            ? 'bg-cyan-500/15 border-cyan-500/35 text-cyan-300'
            : 'bg-cyan-50 border-cyan-300 text-cyan-800';
          BadgeIcon = Terminal;
        } else if (terminalBackend === 'unavailable') {
          badgeLabel = 'Sandbox Unavailable';
          badgeCls = isDark
            ? 'bg-rose-500/15 border-rose-500/35 text-rose-300'
            : 'bg-rose-50 border-rose-300 text-rose-800';
          BadgeIcon = ShieldAlert;
        }
        const rawCwd =
          typeof approval.arguments?.cwd === 'string' ? approval.arguments.cwd : '';
        const cwdDisplay =
          terminalBackend === 'docker'
            ? rawCwd
              ? `cwd: /workspace (mounted from ${rawCwd})`
              : 'cwd: /workspace'
            : terminalBackend === 'wsl'
            ? rawCwd
              ? `wsl cwd: ${rawCwd}`
              : ''
            : rawCwd
            ? `cwd: ${rawCwd}`
            : '';
        return (
          <div
            className={`mb-3 rounded-xl border p-2.5 font-mono text-[11px] space-y-2 ${
              isDark
                ? 'bg-black/55 border-amber-500/30 text-amber-200'
                : 'bg-white border-amber-300 text-slate-900'
            }`}
          >
            <div className="flex items-start justify-between gap-2 flex-wrap">
              <div className="text-[10px] uppercase tracking-wider opacity-70">
                Canonical Argv (non-truncated, one arg per line)
              </div>
              <div className="flex items-center gap-1.5 flex-wrap">
                <span
                  data-testid="terminal-isolation-badge"
                  className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-sans font-semibold border shrink-0 ${badgeCls}`}
                >
                  <BadgeIcon className="w-3 h-3" />
                  <span>{badgeLabel}</span>
                </span>
                {approval.degraded_to_local && (
                  <span
                    data-testid="terminal-degraded-local-badge"
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-sans font-semibold border border-[var(--warning)] text-[var(--warning)] bg-[var(--bg-l1)] shrink-0"
                  >
                    <AlertTriangle className="w-3 h-3" />
                    <span>Degraded to Local Jail</span>
                  </span>
                )}
              </div>
            </div>

            <ol
              dir="ltr"
              style={{ unicodeBidi: 'isolate' }}
              data-testid="canonical-argv"
              className="opensolen-ltr-isolate space-y-1 font-mono text-[11px] break-all whitespace-pre-wrap"
            >
              {canonicalArgv.map((arg, idx) => (
                <li
                  key={idx}
                  data-testid={`canonical-argv-item-${idx}`}
                  className={`flex items-start gap-2 rounded-md px-2 py-0.5 ${
                    isDark ? 'bg-white/[0.04]' : 'bg-amber-50/70'
                  }`}
                >
                  <span className="opacity-55 select-none shrink-0">argv[{idx}]</span>
                  <span className={idx === 0 ? 'font-semibold' : ''}>
                    <XrayText text={arg} mode="command" isDark={isDark} />
                  </span>
                </li>
              ))}
            </ol>

            {cwdDisplay && (
              <div
                dir="ltr"
                style={{ unicodeBidi: 'isolate' }}
                className={`opensolen-ltr-isolate text-[10px] break-all ${isDark ? 'text-zinc-400' : 'text-slate-500'}`}
              >
                <XrayText text={cwdDisplay} mode="command" isDark={isDark} />
              </div>
            )}
          </div>
        );
      })()}

      <div className="mb-3">
        <div
          dir="ltr"
          style={{ unicodeBidi: 'isolate' }}
          className={`opensolen-ltr-isolate text-[10px] uppercase tracking-wider font-mono mb-1 ${
            isDark ? 'text-zinc-500' : 'text-slate-500'
          }`}
        >
          Arguments ({approval.server_id}__{approval.tool_name})
        </div>
        <pre
          dir="ltr"
          style={{ unicodeBidi: 'isolate' }}
          className={`opensolen-ltr-isolate p-2.5 rounded-xl font-mono text-[11px] leading-relaxed whitespace-pre-wrap break-words max-h-52 overflow-y-auto opensolen-scrollbar border ${
            isDark
              ? 'bg-black/45 border-white/[0.08] text-zinc-200'
              : 'bg-white border-amber-200/80 text-slate-800'
          }`}
        >
          <XrayText text={serializedArgs} mode="command" isDark={isDark} />
        </pre>
      </div>

      <div className="flex items-center justify-end gap-2">
        <button
          type="button"
          data-tool-approval-deny="true"
          disabled={submitting !== null}
          onClick={() => void handleClick(false)}
          className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium border transition-colors disabled:opacity-50 ${
            isDark
              ? 'bg-white/[0.04] hover:bg-rose-500/15 border-white/[0.1] hover:border-rose-500/40 text-zinc-200 hover:text-rose-200'
              : 'bg-white hover:bg-rose-50 border-slate-300 hover:border-rose-300 text-slate-700 hover:text-rose-700'
          }`}
        >
          {submitting === 'deny' ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <X className="w-3.5 h-3.5" />
          )}
          <span>Deny</span>
        </button>

        {/* Approve button MUST NEVER be auto-focused on mount */}
        <button
          type="button"
          disabled={submitting !== null}
          onClick={() => void handleClick(true)}
          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-emerald-500 hover:bg-emerald-400 text-zinc-950 shadow-sm transition-colors disabled:opacity-50"
        >
          {submitting === 'approve' ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Check className="w-3.5 h-3.5" />
          )}
          <span>Approve</span>
        </button>
      </div>
    </section>
  );
};
