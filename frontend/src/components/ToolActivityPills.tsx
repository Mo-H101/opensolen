import React, { useState } from 'react';
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Database,
  FolderOpen,
  GitBranch,
  Globe,
  Loader2,
  Mail,
  Plug,
  Search,
  XCircle,
} from 'lucide-react';
import { ToolActivityItem } from '../api/opensolen';

interface ToolActivityPillsProps {
  activities?: ToolActivityItem[];
  isDark: boolean;
}

const MEMORY_FRIENDLY_LABELS: Record<string, string> = {
  bm_write: 'Save Memory',
  bm_edit: 'Edit Memory',
  bm_read: 'Read Memory',
  bm_search: 'Search Memory',
  bm_delete: 'Delete Memory',
  bm_project_list: 'List Projects',
  bm_build_context: 'Build Context',
  bm_recent_activity: 'Recent Activity',
};

const SERVER_DISPLAY_NAMES: Record<string, string> = {
  memory: 'Memory',
  web_search: 'Web Search',
  duckduckgo: 'Web Search',
  searxng: 'Web Search',
  you_search: 'Web Search',
  filesystem: 'Filesystem',
  github: 'GitHub',
  email: 'Email',
  playwright: 'Browser',
};

function parseToolParts(name: string): { serverId: string; rawTool: string } {
  const idx = name.indexOf('__');
  if (idx !== -1) {
    return {
      serverId: name.slice(0, idx),
      rawTool: name.slice(idx + 2),
    };
  }
  return { serverId: 'memory', rawTool: name };
}

function formatToolLabel(name: string): string {
  const { serverId, rawTool } = parseToolParts(name);

  if (serverId === 'memory') {
    if (MEMORY_FRIENDLY_LABELS[rawTool]) {
      return MEMORY_FRIENDLY_LABELS[rawTool];
    }
    const clean = rawTool.replace(/^bm_/, '').replace(/_/g, ' ');
    return clean.charAt(0).toUpperCase() + clean.slice(1);
  }

  const serverLabel =
    SERVER_DISPLAY_NAMES[serverId] ||
    serverId.charAt(0).toUpperCase() + serverId.slice(1);
  const cleanTool = rawTool
    .replace(/^browser_/, '')
    .replace(/_/g, ' ')
    .trim();
  const formattedTool = cleanTool
    ? cleanTool.charAt(0).toUpperCase() + cleanTool.slice(1)
    : 'Tool';
  return `${serverLabel}: ${formattedTool}`;
}

function getConnectorIcon(name: string) {
  const { serverId } = parseToolParts(name);
  switch (serverId) {
    case 'memory':
      return <Database className="w-3 h-3 opacity-65" />;
    case 'web_search':
    case 'duckduckgo':
    case 'searxng':
    case 'you_search':
      return <Search className="w-3 h-3 opacity-65" />;
    case 'filesystem':
      return <FolderOpen className="w-3 h-3 opacity-65" />;
    case 'github':
      return <GitBranch className="w-3 h-3 opacity-65" />;
    case 'email':
      return <Mail className="w-3 h-3 opacity-65" />;
    case 'playwright':
      return <Globe className="w-3 h-3 opacity-65" />;
    default:
      return <Plug className="w-3 h-3 opacity-65" />;
  }
}

export const ToolActivityPills: React.FC<ToolActivityPillsProps> = ({
  activities,
  isDark,
}) => {
  const [expandedId, setExpandedId] = useState<string | null>(null);

  if (!activities || activities.length === 0) return null;

  return (
    <div className="mb-3 space-y-1.5">
      <div className="flex flex-wrap gap-1.5">
        {activities.map((item) => {
          const isOpen = expandedId === item.id;
          const isFailed = item.status === 'error' || item.status === 'denied';
          return (
            <button
              key={item.id}
              type="button"
              aria-expanded={isOpen}
              onClick={() => setExpandedId(isOpen ? null : item.id)}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium border transition-all ${
                item.status === 'running'
                  ? isDark
                    ? 'bg-sky-500/10 border-sky-500/30 text-sky-300'
                    : 'bg-sky-50 border-sky-200 text-sky-700'
                  : isFailed
                  ? isDark
                    ? 'bg-rose-500/10 hover:bg-rose-500/15 border-rose-500/30 text-rose-300'
                    : 'bg-rose-50 hover:bg-rose-100/80 border-rose-200 text-rose-700'
                  : isDark
                  ? 'bg-white/[0.04] hover:bg-white/[0.08] border-white/[0.09] text-zinc-300'
                  : 'bg-slate-100/90 hover:bg-slate-200/70 border-slate-200 text-slate-700'
              }`}
              title={`Click to inspect ${item.name}`}
            >
              {item.status === 'running' ? (
                <Loader2 className="w-3 h-3 animate-spin text-sky-400" />
              ) : isFailed ? (
                <XCircle className="w-3 h-3 text-rose-400" />
              ) : (
                <CheckCircle2 className="w-3 h-3 text-emerald-400" />
              )}
              {getConnectorIcon(item.name)}
              <span>{formatToolLabel(item.name)}</span>
              {isOpen ? (
                <ChevronDown className="w-3 h-3 opacity-60" />
              ) : (
                <ChevronRight className="w-3 h-3 opacity-60 rtl:-scale-x-100" />
              )}
            </button>
          );
        })}
      </div>

      {expandedId &&
        (() => {
          const active = activities.find((a) => a.id === expandedId);
          if (!active) return null;
          const statusLabel =
            active.status === 'done'
              ? 'Success'
              : active.status === 'denied'
              ? 'Denied'
              : active.status === 'error'
              ? 'Failed'
              : 'Running';
          const isFailed = active.status === 'error' || active.status === 'denied';
          const argsText =
            active.argsPreview ||
            JSON.stringify(active.arguments || {}, null, 2);
          const outputText = active.errorMessage || active.resultPreview || active.summary;

          return (
            <div
              role="region"
              aria-label={`Tool details for ${active.name}`}
              className={`rounded-xl border p-3 text-xs font-mono space-y-2 animate-fadeIn ${
                isDark
                  ? 'bg-[#0E0E13] border-white/[0.08] text-zinc-300'
                  : 'bg-slate-50 border-slate-200 text-slate-700'
              }`}
            >
              <div className="flex items-center justify-between gap-2 text-[11px]">
                <span className="font-semibold text-indigo-400 truncate">
                  {active.name}
                </span>
                <span
                  className={`uppercase tracking-wider shrink-0 ${
                    isFailed
                      ? 'text-rose-400'
                      : active.status === 'done'
                      ? 'text-emerald-400'
                      : 'text-sky-400'
                  }`}
                >
                  {statusLabel}
                </span>
              </div>

              <div>
                <div className="text-[10px] uppercase tracking-wider opacity-50 mb-1">
                  Arguments
                </div>
                <pre
                  className={`p-2.5 rounded-lg whitespace-pre-wrap break-words max-h-56 overflow-y-auto opensolen-scrollbar text-[11px] leading-relaxed ${
                    isDark
                      ? 'bg-black/40 text-zinc-300'
                      : 'bg-white text-slate-800 border border-slate-200/80'
                  }`}
                >
                  {argsText}
                </pre>
              </div>

              {outputText && (
                <div>
                  <div className="text-[10px] uppercase tracking-wider opacity-50 mb-1">
                    {isFailed ? 'Error' : 'Result'}
                  </div>
                  <div
                    className={`p-2.5 rounded-lg text-[11px] leading-relaxed whitespace-pre-wrap break-words max-h-48 overflow-y-auto opensolen-scrollbar ${
                      isFailed
                        ? isDark
                          ? 'bg-rose-500/10 border border-rose-500/25 text-rose-200'
                          : 'bg-rose-50 border border-rose-200 text-rose-800'
                        : isDark
                        ? 'bg-black/40 text-zinc-300'
                        : 'bg-white text-slate-800 border border-slate-200/80'
                    }`}
                  >
                    {outputText}
                  </div>
                </div>
              )}
            </div>
          );
        })()}
    </div>
  );
};
