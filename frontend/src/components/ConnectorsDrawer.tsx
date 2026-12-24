import React, { useState } from 'react';
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Database,
  FolderOpen,
  GitBranch,
  Globe,
  Loader2,
  Mail,
  Plug,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  X,
} from 'lucide-react';
import { approveToolPin, ToolServerInfo } from '../api/opensolen';
import {
  CollapsiblePanel,
  CollapsibleRoot,
  CollapsibleTrigger,
} from './ui/Collapsible';
import {
  DrawerBackdrop,
  DrawerPopup,
  DrawerPortal,
  DrawerRoot,
  DrawerTitle,
} from './ui/Drawer';
import { Switch } from './ui/Switch';

interface ConnectorsDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  isDark: boolean;
  servers: ToolServerInfo[];
  loading: boolean;
  onToggleServer: (serverId: string, enabled: boolean) => Promise<void>;
  onReconnectServer: (serverId: string) => Promise<void>;
  onRefresh: () => Promise<void>;
  onChangeWorkspaceFolder?: () => void;
}

function getServerIcon(serverId: string) {
  switch (serverId) {
    case 'memory':
      return <Database className="w-4 h-4 text-sky-400" />;
    case 'web_search':
    case 'duckduckgo':
    case 'searxng':
    case 'you_search':
      return <Search className="w-4 h-4 text-emerald-400" />;
    case 'filesystem':
      return <FolderOpen className="w-4 h-4 text-amber-400" />;
    case 'github':
      return <GitBranch className="w-4 h-4 text-purple-400" />;
    case 'email':
      return <Mail className="w-4 h-4 text-rose-400" />;
    case 'playwright':
      return <Globe className="w-4 h-4 text-indigo-400" />;
    default:
      return <Plug className="w-4 h-4 text-indigo-400" />;
  }
}

export const ConnectorsDrawer: React.FC<ConnectorsDrawerProps> = ({
  isOpen,
  onClose,
  isDark,
  servers,
  loading,
  onToggleServer,
  onReconnectServer,
  onRefresh,
  onChangeWorkspaceFolder,
}) => {
  const [busyIds, setBusyIds] = useState<Record<string, boolean>>({});
  const [expandedIds, setExpandedIds] = useState<Record<string, boolean>>({});

  const connectedCount = servers.filter((s) => s.connected).length;
  const totalTools = servers.reduce((acc, s) => acc + (s.connected ? s.tool_count : 0), 0);

  const runServerAction = async (serverId: string, fn: () => Promise<void>) => {
    setBusyIds((prev) => ({ ...prev, [serverId]: true }));
    try {
      await fn();
    } finally {
      setBusyIds((prev) => ({ ...prev, [serverId]: false }));
    }
  };

  return (
    <DrawerRoot
      open={isOpen}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <DrawerPortal>
        <DrawerBackdrop />
        <DrawerPopup className="max-w-lg">
        {/* Header */}
        <div
          className={`flex items-center justify-between px-5 py-4 border-b ${
            isDark ? 'border-white/[0.07]' : 'border-slate-200'
          }`}
        >
          <div className="flex items-center gap-2.5">
            <div
              className={`w-8 h-8 rounded-xl flex items-center justify-center border ${
                isDark
                  ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-300'
                  : 'bg-emerald-50 border-emerald-200 text-emerald-600'
              }`}
            >
              <Plug className="w-4 h-4" />
            </div>
            <div>
              <DrawerTitle className="text-sm font-semibold tracking-tight">MCP Connectors</DrawerTitle>
              <p className={`text-[11px] ${isDark ? 'text-zinc-500' : 'text-slate-500'}`}>
                {connectedCount} of {servers.length} connected &middot; {totalTools} active tool
                {totalTools === 1 ? '' : 's'}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => void onRefresh()}
              disabled={loading}
              className={`p-1.5 rounded-lg transition-colors ${
                isDark
                  ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                  : 'text-slate-400 hover:text-slate-900 hover:bg-slate-100'
              }`}
              title="Refresh connector status"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>
            <button
              type="button"
              onClick={onClose}
              className={`p-1.5 rounded-lg transition-colors ${
                isDark
                  ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                  : 'text-slate-400 hover:text-slate-900 hover:bg-slate-100'
              }`}
              aria-label="Close connectors drawer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Policy Note */}
        <div
          className={`px-5 py-2.5 text-[11px] flex items-center gap-2 border-b ${
            isDark
              ? 'bg-white/[0.02] border-white/[0.06] text-zinc-400'
              : 'bg-slate-50 border-slate-200/80 text-slate-600'
          }`}
        >
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
          <span>
            Server commands are locked in <code className="font-mono">mcp_servers.json</code>.
            Mutating tools pause for your approval.
          </span>
        </div>

        {/* Server List */}
        <div className="flex-1 overflow-y-auto opensolen-scrollbar p-4 space-y-3">
          {servers.length === 0 ? (
            <div
              className={`text-center py-12 text-xs ${
                isDark ? 'text-zinc-500' : 'text-slate-500'
              }`}
            >
              No MCP connectors configured.
            </div>
          ) : (
            servers.map((server) => {
              const isBusy = Boolean(busyIds[server.id]);
              const isExpanded = Boolean(expandedIds[server.id]);
              const isChain = server.transport.toLowerCase() === 'chain';
              const isHttp = server.transport.toLowerCase().includes('http');

              return (
                <div
                  key={server.id}
                  className={`rounded-2xl border p-3.5 transition-all ${
                    server.connected
                      ? isDark
                        ? 'bg-white/[0.03] border-white/[0.09]'
                        : 'bg-white border-slate-200 shadow-sm'
                      : isDark
                      ? 'bg-white/[0.015] border-white/[0.06]'
                      : 'bg-slate-50/70 border-slate-200/80'
                  }`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-start gap-2.5 min-w-0">
                      <div
                        className={`w-8 h-8 rounded-xl flex items-center justify-center shrink-0 border mt-0.5 ${
                          isDark
                            ? 'bg-white/[0.04] border-white/[0.08]'
                            : 'bg-slate-100 border-slate-200'
                        }`}
                      >
                        {getServerIcon(server.id)}
                      </div>
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-xs font-semibold truncate">
                            {server.label || server.id}
                          </span>
                          <span
                            className={`px-1.5 py-0.5 rounded-md text-[9px] font-mono font-semibold uppercase tracking-wider border ${
                              isChain
                                ? isDark
                                  ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-300'
                                  : 'bg-emerald-50 border-emerald-200 text-emerald-700'
                                : isHttp
                                ? isDark
                                  ? 'bg-sky-500/10 border-sky-500/25 text-sky-300'
                                  : 'bg-sky-50 border-sky-200 text-sky-700'
                                : isDark
                                ? 'bg-purple-500/10 border-purple-500/25 text-purple-300'
                                : 'bg-purple-50 border-purple-200 text-purple-700'
                            }`}
                          >
                            {isChain ? 'CHAIN' : isHttp ? 'HTTP' : 'STDIO'}
                          </span>
                          <span
                            className="inline-flex items-center gap-1 text-[10px]"
                            title={
                              server.connected
                                ? 'Connected'
                                : server.enabled
                                ? 'Disconnected'
                                : 'Disabled'
                            }
                          >
                            <span
                              className={`w-1.5 h-1.5 rounded-full ${
                                server.connected
                                  ? 'bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.65)]'
                                  : server.enabled
                                  ? 'bg-rose-400'
                                  : isDark
                                  ? 'bg-zinc-600'
                                  : 'bg-slate-300'
                              }`}
                            />
                            <span className={isDark ? 'text-zinc-500' : 'text-slate-500'}>
                              {server.connected
                                ? `${server.tool_count} tool${server.tool_count === 1 ? '' : 's'}`
                                : server.enabled
                                ? 'Offline'
                                : 'Disabled'}
                            </span>
                          </span>
                        </div>
                        {server.description && (
                          <p
                            className={`text-[11px] mt-1 leading-relaxed ${
                              isDark ? 'text-zinc-400' : 'text-slate-500'
                            }`}
                          >
                            {server.description}
                          </p>
                        )}
                        {server.id === 'filesystem' && onChangeWorkspaceFolder && (
                          <button
                            type="button"
                            data-testid="connector-change-workspace-folder"
                            onClick={onChangeWorkspaceFolder}
                            className={`mt-1.5 inline-flex items-center gap-1 text-[11px] font-medium underline-offset-2 hover:underline transition-colors ${
                              isDark
                                ? 'text-indigo-300 hover:text-indigo-200'
                                : 'text-indigo-600 hover:text-indigo-700'
                            }`}
                          >
                            <FolderOpen className="w-3 h-3" />
                            <span>Change folder</span>
                          </button>
                        )}
                      </div>
                    </div>

                    {/* Controls: Reconnect + Toggle */}
                    <div className="flex items-center gap-2 shrink-0">
                      {server.enabled && (
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() =>
                            void runServerAction(server.id, () =>
                              onReconnectServer(server.id)
                            )
                          }
                          className={`p-1.5 rounded-lg border text-xs transition-colors ${
                            isDark
                              ? 'border-white/[0.08] text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                              : 'border-slate-200 text-slate-500 hover:text-slate-900 hover:bg-slate-100'
                          } disabled:opacity-40`}
                          title="Reconnect server"
                        >
                          {isBusy ? (
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          ) : (
                            <RefreshCw className="w-3.5 h-3.5" />
                          )}
                        </button>
                      )}

                      <Switch
                        checked={server.enabled}
                        disabled={isBusy}
                        onCheckedChange={(checked) =>
                          void runServerAction(server.id, () =>
                            onToggleServer(server.id, checked)
                          )
                        }
                        aria-label={server.enabled ? `Disable ${server.label || server.id}` : `Enable ${server.label || server.id}`}
                        title={server.enabled ? 'Disable connector' : 'Enable connector'}
                      />
                    </div>
                  </div>

                  {/* Priority Fallback Chain Strip */}
                  {isChain && server.providers && server.providers.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                      {server.providers.map((provider, pIdx) => (
                        <React.Fragment key={provider.id}>
                          <span
                            className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-medium border ${
                              provider.connected
                                ? isDark
                                  ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-300'
                                  : 'bg-emerald-50 border-emerald-200 text-emerald-700'
                                : isDark
                                ? 'bg-white/[0.03] border-white/[0.08] text-zinc-500'
                                : 'bg-slate-100 border-slate-200 text-slate-500'
                            }`}
                            title={
                              provider.connected
                                ? `${provider.label}: Ready (${provider.tool_count} tools)`
                                : `${provider.label}: ${provider.last_error || 'Offline'}`
                            }
                          >
                            <span
                              className={`w-1.5 h-1.5 rounded-full ${
                                provider.connected
                                  ? 'bg-emerald-400'
                                  : isDark
                                  ? 'bg-zinc-600'
                                  : 'bg-slate-400'
                              }`}
                            />
                            <span>{provider.label}</span>
                          </span>
                          {pIdx < (server.providers?.length || 0) - 1 && (
                            <span
                              className={`text-[10px] ${
                                isDark ? 'text-zinc-600' : 'text-slate-400'
                              }`}
                            >
                              →
                            </span>
                          )}
                        </React.Fragment>
                      ))}
                    </div>
                  )}

                  {/* Error Banner */}
                  {server.last_error && (
                    <div
                      className={`mt-2.5 px-2.5 py-2 rounded-xl border text-[11px] flex items-start gap-2 ${
                        isDark
                          ? 'bg-rose-500/10 border-rose-500/25 text-rose-300'
                          : 'bg-rose-50 border-rose-200 text-rose-700'
                      }`}
                    >
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                      <span className="break-words min-w-0">{server.last_error}</span>
                    </div>
                  )}

                  {/* Quarantined Tools Banner with One-Click Review & Re-approve */}
                  {(server.quarantined_tools?.length || server.quarantined_count || 0) > 0 && (
                    <div
                      data-testid={`connector-quarantined-${server.id}`}
                      className={`mt-2.5 px-2.5 py-2 rounded-xl border text-[11px] flex items-center justify-between gap-2 flex-wrap ${
                        isDark
                          ? 'bg-amber-500/10 border-amber-500/25 text-amber-200'
                          : 'bg-amber-50 border-amber-200 text-amber-800'
                      }`}
                    >
                      <span className="inline-flex items-center gap-1.5 font-medium">
                        <ShieldAlert className="w-3.5 h-3.5 shrink-0" />
                        <span>
                          {server.quarantined_tools?.length || server.quarantined_count} tool
                          {(server.quarantined_tools?.length || server.quarantined_count) === 1 ? '' : 's'} quarantined
                        </span>
                      </span>
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() =>
                          void runServerAction(server.id, async () => {
                            for (const pin of server.quarantined_tools || []) {
                              await approveToolPin(pin.server_id, pin.tool_name);
                            }
                            await onReconnectServer(server.id);
                            await onRefresh();
                          })
                        }
                        className="px-2 py-0.5 rounded-lg text-[10px] font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 disabled:opacity-50"
                      >
                        Review &amp; Re-approve
                      </button>
                    </div>
                  )}

                  {/* Blocked Unsafe Tools Count & Expandable Tools */}
                  {(server.tools.length > 0 || server.blocked_tool_count > 0) && (
                    <CollapsibleRoot
                      open={isExpanded}
                      onOpenChange={(open) =>
                        setExpandedIds((prev) => ({
                          ...prev,
                          [server.id]: open,
                        }))
                      }
                      className="mt-2.5 pt-2.5 border-t border-[var(--border-subtle)] flex flex-col gap-2"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <CollapsibleTrigger className="w-auto gap-1 text-[11px]">
                          {isExpanded ? (
                            <ChevronDown className="w-3.5 h-3.5" />
                          ) : (
                            <ChevronRight className="w-3.5 h-3.5 rtl:-scale-x-100" />
                          )}
                          <span>
                            {isExpanded ? 'Hide' : 'Inspect'} {server.tools.length} tool
                            {server.tools.length === 1 ? '' : 's'}
                          </span>
                        </CollapsibleTrigger>

                        {server.blocked_tool_count > 0 && (
                          <span
                            title={`${server.blocked_tool_count} unsafe ${
                              server.blocked_tool_count === 1 ? 'tool' : 'tools'
                            } blocked by safety policy`}
                            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium border ${
                              isDark
                                ? 'bg-white/[0.04] border-white/[0.1] text-zinc-400'
                                : 'bg-slate-100 border-slate-200 text-slate-600'
                            }`}
                          >
                            <ShieldCheck className="w-3 h-3 text-emerald-500" />
                            {server.blocked_tool_count} blocked by safety policy
                          </span>
                        )}
                      </div>

                      <CollapsiblePanel className="space-y-1.5 max-h-60 overflow-y-auto opensolen-scrollbar pe-1">
                        {server.tools.map((tool) => (
                          <div
                            key={tool.full_name}
                            className="rounded-xl px-2.5 py-2 border border-[var(--border-subtle)] bg-[var(--bg-l3)] text-[11px]"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-mono font-medium truncate text-[var(--text-primary)]">
                                {tool.name}
                              </span>
                              {tool.requires_approval ? (
                                <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[9px] font-semibold uppercase tracking-wider shrink-0 border border-[var(--warning)] text-[var(--warning)]">
                                  <ShieldAlert className="w-2.5 h-2.5" />
                                  Approval
                                </span>
                              ) : (
                                <span className="text-[9px] uppercase tracking-wider shrink-0 text-[var(--success)]">
                                  Auto
                                </span>
                              )}
                            </div>
                            {tool.description && (
                              <p className="mt-0.5 text-[10px] leading-relaxed line-clamp-2 text-[var(--text-secondary)]">
                                {tool.description}
                              </p>
                            )}
                          </div>
                        ))}
                      </CollapsiblePanel>
                    </CollapsibleRoot>
                  )}
                </div>
              );
            })
          )}
        </div>
        </DrawerPopup>
      </DrawerPortal>
    </DrawerRoot>
  );
};
