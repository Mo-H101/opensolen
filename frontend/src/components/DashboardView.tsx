import React, { useCallback, useEffect, useState } from 'react';
import { BRAND } from '../config/brand';
import {
  AlertTriangle,
  ArrowRight,
  BookMarked,
  BookOpen,
  Bot,
  CalendarClock,
  CheckCircle2,
  Clock,
  FolderOpen,
  Globe,
  Loader2,
  Menu,
  MessageSquare,
  Pause,
  Plug,
  Plus,
  RefreshCw,
  Search,
  Shield,
  Sparkles,
  XCircle,
} from 'lucide-react';
import {
  DashboardSummary,
  fetchDashboardSummary,
} from '../api/opensolen';
import { OpenSolenLogo } from './OpenSolenLogo';

export interface DashboardViewProps {
  isDark: boolean;
  refreshTrigger?: number;
  fallbackRouterOnline?: boolean;
  onOpenMobileDrawer?: () => void;
  onOpenLogoModal: () => void;
  onStartAgentMode: () => void;
  onStartDeepResearch: () => void;
  onCreateNotebook: () => void;
  onOpenCommandPalette: () => void;
  onOpenMemoryDrawer: () => void;
  onOpenKnowledgeDrawer: () => void;
  onOpenConnectorsDrawer: () => void;
  onOpenTasksDrawer: () => void;
  onSelectNotebook: (notebookId: number) => void;
  onSelectConversation: (conversationId: string) => void;
}

export function getTimeOfDayGreeting(hour = new Date().getHours()): string {
  if (hour < 12) return 'Good morning';
  if (hour < 18) return 'Good afternoon';
  return 'Good evening';
}

function formatRelativeTime(iso?: string | null): string {
  if (!iso) return '';
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return '';
  const diffSec = Math.round((Date.now() - ts) / 1000);
  if (diffSec < 0) {
    const aheadMin = Math.round(Math.abs(diffSec) / 60);
    if (aheadMin < 60) return `in ${Math.max(1, aheadMin)}m`;
    const aheadHr = Math.round(aheadMin / 60);
    if (aheadHr < 24) return `in ${aheadHr}h`;
    return `in ${Math.round(aheadHr / 24)}d`;
  }
  if (diffSec < 60) return 'Just now';
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 7) return `${diffDay}d ago`;
  return new Date(ts).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
}

function taskStatusMeta(status: string, isDark: boolean) {
  switch (status) {
    case 'running':
      return {
        label: 'Running',
        cls: isDark
          ? 'bg-sky-500/15 border-sky-500/30 text-sky-300'
          : 'bg-sky-50 border-sky-200 text-sky-700',
        icon: <Loader2 className="w-2.5 h-2.5 animate-spin" />,
      };
    case 'waiting_approval':
      return {
        label: 'Needs Approval',
        cls: isDark
          ? 'bg-amber-500/15 border-amber-500/35 text-amber-300'
          : 'bg-amber-50 border-amber-300 text-amber-700',
        icon: <AlertTriangle className="w-2.5 h-2.5" />,
      };
    case 'completed':
      return {
        label: 'Completed',
        cls: isDark
          ? 'bg-emerald-500/15 border-emerald-500/30 text-emerald-300'
          : 'bg-emerald-50 border-emerald-200 text-emerald-700',
        icon: <CheckCircle2 className="w-2.5 h-2.5" />,
      };
    case 'failed':
      return {
        label: 'Failed',
        cls: isDark
          ? 'bg-rose-500/15 border-rose-500/30 text-rose-300'
          : 'bg-rose-50 border-rose-200 text-rose-700',
        icon: <XCircle className="w-2.5 h-2.5" />,
      };
    case 'paused':
      return {
        label: 'Paused',
        cls: isDark
          ? 'bg-zinc-500/15 border-zinc-500/30 text-zinc-400'
          : 'bg-slate-100 border-slate-300 text-slate-600',
        icon: <Pause className="w-2.5 h-2.5" />,
      };
    default:
      return {
        label: 'Scheduled',
        cls: isDark
          ? 'bg-indigo-500/15 border-indigo-500/30 text-indigo-300'
          : 'bg-indigo-50 border-indigo-200 text-indigo-700',
        icon: <Clock className="w-2.5 h-2.5" />,
      };
  }
}

export const DashboardView: React.FC<DashboardViewProps> = ({
  isDark,
  refreshTrigger = 0,
  fallbackRouterOnline = false,
  onOpenMobileDrawer,
  onOpenLogoModal,
  onStartAgentMode,
  onStartDeepResearch,
  onCreateNotebook,
  onOpenCommandPalette,
  onOpenMemoryDrawer,
  onOpenKnowledgeDrawer,
  onOpenConnectorsDrawer,
  onOpenTasksDrawer,
  onSelectNotebook,
  onSelectConversation,
}) => {
  const [summary, setSummary] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [loadFailed, setLoadFailed] = useState<boolean>(false);

  const loadSummary = useCallback(async (forceRefresh = false) => {
    if (forceRefresh) {
      setRefreshing(true);
    }
    try {
      const data = await fetchDashboardSummary(forceRefresh);
      setSummary(data);
      setLoadFailed(false);
    } catch {
      setLoadFailed(true);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    const run = async () => {
      try {
        const data = await fetchDashboardSummary(false);
        if (active) {
          setSummary(data);
          setLoadFailed(false);
        }
      } catch {
        if (active) {
          setLoadFailed(true);
        }
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    };
    void run();
    return () => {
      active = false;
    };
  }, [refreshTrigger]);

  const greeting = getTimeOfDayGreeting();
  const routerOnline = summary
    ? summary.health.router === 'online'
    : fallbackRouterOnline;
  const mcpConnected = summary?.health.mcp_servers.connected ?? 0;
  const mcpTotal = summary?.health.mcp_servers.total ?? 0;
  const memoryNotesCount = summary?.counts.memory_notes ?? 0;
  const pendingApprovals = summary?.counts.pending_approvals ?? 0;
  const terminalIsolation = summary?.health.terminal_isolation;
  const sandboxEffective = (terminalIsolation?.effective_mode || 'local').toLowerCase();
  const sandboxLabel =
    sandboxEffective === 'docker'
      ? 'Docker'
      : sandboxEffective === 'wsl'
      ? 'WSL2'
      : sandboxEffective === 'unavailable'
      ? 'Unavailable'
      : 'Local';
  const sandboxPillCls =
    sandboxEffective === 'docker'
      ? isDark
        ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-300'
        : 'bg-emerald-50 border-emerald-200 text-emerald-700'
      : sandboxEffective === 'wsl'
      ? isDark
        ? 'bg-cyan-500/10 border-cyan-500/25 text-cyan-300'
        : 'bg-cyan-50 border-cyan-200 text-cyan-700'
      : sandboxEffective === 'unavailable'
      ? isDark
        ? 'bg-rose-500/10 border-rose-500/25 text-rose-300'
        : 'bg-rose-50 border-rose-200 text-rose-700'
      : isDark
      ? 'bg-white/[0.03] border-white/[0.08] text-zinc-300'
      : 'bg-white border-slate-200 text-slate-700';
  const sandboxTooltip = terminalIsolation
    ? `Terminal Sandbox (mode: ${terminalIsolation.configured_mode}) · Docker: ${terminalIsolation.docker_available ? 'available' : 'unavailable'} · WSL2: ${terminalIsolation.wsl_available ? 'available' : 'unavailable'}`
    : 'Terminal Sandbox: Local Workspace Jail';

  const surfaceCard = isDark
    ? 'bg-[#121216]/80 border-white/[0.08] shadow-[inset_0_1px_0_rgba(255,255,255,0.05)]'
    : 'bg-white border-slate-200/90 shadow-sm';

  const subtleRow = isDark
    ? 'hover:bg-white/[0.05] border-white/[0.05]'
    : 'hover:bg-slate-50 border-slate-100';

  const quickLaunchItems = [
    {
      id: 'agent',
      label: 'Agent Mode',
      desc: 'Plan & run tools',
      icon: Bot,
      accent: isDark
        ? 'bg-sky-500/15 text-sky-300 border-sky-500/25'
        : 'bg-sky-50 text-sky-600 border-sky-200',
      onClick: onStartAgentMode,
    },
    {
      id: 'research',
      label: 'Deep Research',
      desc: 'Multi-source report',
      icon: Globe,
      accent: isDark
        ? 'bg-indigo-500/15 text-indigo-300 border-indigo-500/25'
        : 'bg-indigo-50 text-indigo-600 border-indigo-200',
      onClick: onStartDeepResearch,
    },
    {
      id: 'notebook',
      label: 'New Notebook',
      desc: 'Files & memory hub',
      icon: BookMarked,
      accent: isDark
        ? 'bg-purple-500/15 text-purple-300 border-purple-500/25'
        : 'bg-purple-50 text-purple-600 border-purple-200',
      onClick: onCreateNotebook,
    },
    {
      id: 'command',
      label: 'Command Search',
      desc: 'Ctrl+K palette',
      icon: Search,
      accent: isDark
        ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/25'
        : 'bg-emerald-50 text-emerald-600 border-emerald-200',
      onClick: onOpenCommandPalette,
    },
    {
      id: 'memory',
      label: 'Memory Vault',
      desc: 'Browse local notes',
      icon: BookOpen,
      accent: isDark
        ? 'bg-amber-500/15 text-amber-300 border-amber-500/25'
        : 'bg-amber-50 text-amber-600 border-amber-200',
      onClick: onOpenMemoryDrawer,
    },
  ];

  return (
    <div className="min-h-full w-full max-w-4xl mx-auto px-4 sm:px-6 py-7 sm:py-9 space-y-6 opensolen-fade-in">
      {/* Hero Header + System Health Strip */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          {onOpenMobileDrawer && (
            <button
              type="button"
              onClick={onOpenMobileDrawer}
              className={`md:hidden flex items-center justify-center min-w-[40px] min-h-[40px] rounded-xl border transition-colors shrink-0 ${
                isDark
                  ? 'bg-white/[0.04] border-white/[0.08] text-zinc-300 hover:text-white hover:bg-white/[0.08]'
                  : 'bg-white border-slate-200 text-slate-600 hover:text-slate-900 hover:bg-slate-50'
              }`}
              aria-label="Open navigation menu"
            >
              <Menu className="w-5 h-5" />
            </button>
          )}
          <button
            type="button"
            onClick={onOpenLogoModal}
            className="relative group focus:outline-none shrink-0"
            title={`Inspect the ${BRAND.display_name} Emblem`}
            aria-label={`Inspect ${BRAND.display_name} emblem`}
          >
            <div className="absolute -inset-2.5 rounded-2xl bg-gradient-to-tr from-sky-500/20 via-indigo-500/20 to-purple-500/20 blur-xl opacity-70 group-hover:opacity-100 transition-opacity duration-300" />
            <div
              className={`relative p-2.5 rounded-2xl border transition-transform duration-200 group-hover:scale-105 ${
                isDark
                  ? 'bg-[#121216]/90 border-white/[0.1] shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]'
                  : 'bg-white border-slate-200/90 shadow-sm'
              }`}
            >
              <OpenSolenLogo size={36} variant="color" idPrefix="dashboard-hero" />
            </div>
          </button>

          <div>
            <h1 className="text-xl sm:text-2xl font-semibold tracking-tight">
              {greeting}
            </h1>
            <p
              className={`text-xs sm:text-[13px] mt-0.5 ${
                isDark ? 'text-zinc-400' : 'text-slate-500'
              }`}
            >
              Start typing below or jump back into your workspace.
            </p>
          </div>
        </div>

        {/* Live Health Strip */}
        <div className="flex items-center flex-wrap gap-1.5">
          <span
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
              routerOnline
                ? isDark
                  ? 'bg-emerald-500/10 border-emerald-500/25 text-emerald-300'
                  : 'bg-emerald-50 border-emerald-200 text-emerald-700'
                : isDark
                ? 'bg-amber-500/10 border-amber-500/25 text-amber-300'
                : 'bg-amber-50 border-amber-200 text-amber-700'
            }`}
          >
            <span
              className={`w-1.5 h-1.5 rounded-full ${
                routerOnline
                  ? 'bg-emerald-400 shadow-[0_0_6px_rgba(52,211,153,0.75)]'
                  : 'bg-amber-400'
              }`}
            />
            <span>Router: {routerOnline ? 'Online' : 'Offline'}</span>
          </span>

          <button
            type="button"
            onClick={onOpenConnectorsDrawer}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
              isDark
                ? 'bg-white/[0.03] hover:bg-white/[0.07] border-white/[0.08] text-zinc-300'
                : 'bg-white hover:bg-slate-50 border-slate-200 text-slate-700'
            }`}
            title="Open MCP Connectors"
          >
            <Plug className="w-3 h-3 text-emerald-400" />
            <span>
              MCP {mcpConnected}/{mcpTotal}
            </span>
          </button>

          <button
            type="button"
            onClick={onOpenMemoryDrawer}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${
              isDark
                ? 'bg-white/[0.03] hover:bg-white/[0.07] border-white/[0.08] text-zinc-300'
                : 'bg-white hover:bg-slate-50 border-slate-200 text-slate-700'
            }`}
            title="Open Memory Vault"
          >
            <BookOpen className="w-3 h-3 text-sky-400" />
            <span>{memoryNotesCount} Notes</span>
          </button>

          {summary && (
            <span
              data-testid="dashboard-sandbox-pill"
              title={sandboxTooltip}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors ${sandboxPillCls}`}
            >
              <Shield className="w-3 h-3 opacity-80" />
              <span>Sandbox: {sandboxLabel}</span>
            </span>
          )}

          <button
            type="button"
            onClick={() => void loadSummary(true)}
            disabled={refreshing}
            className={`p-1.5 rounded-full border transition-colors ${
              isDark
                ? 'bg-white/[0.03] hover:bg-white/[0.08] border-white/[0.08] text-zinc-400 hover:text-zinc-100'
                : 'bg-white hover:bg-slate-50 border-slate-200 text-slate-500 hover:text-slate-900'
            }`}
            title="Refresh dashboard metrics"
            aria-label="Refresh dashboard"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {/* Conditional Pending Approvals Banner */}
      {pendingApprovals > 0 && (
        <button
          type="button"
          onClick={onOpenTasksDrawer}
          className={`w-full flex items-center justify-between gap-3 px-4 py-3 rounded-2xl border text-start transition-all opensolen-card-hover ${
            isDark
              ? 'bg-amber-500/10 hover:bg-amber-500/15 border-amber-500/35 text-amber-200'
              : 'bg-amber-50 hover:bg-amber-100/80 border-amber-300 text-amber-900'
          }`}
        >
          <div className="flex items-center gap-2.5 min-w-0">
            <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
            <span className="text-xs sm:text-sm font-medium truncate">
              {pendingApprovals} background task tool{' '}
              {pendingApprovals === 1 ? 'approval' : 'approvals'} waiting for your review
            </span>
          </div>
          <span className="inline-flex items-center gap-1 text-xs font-semibold shrink-0">
            <span>Review</span>
            <ArrowRight className="w-3.5 h-3.5 rtl:-scale-x-100" />
          </span>
        </button>
      )}

      {/* Subtle Offline / Degradation Banner (non-blocking) */}
      {loadFailed && !summary && (
        <div
          className={`flex items-center justify-between gap-3 px-4 py-2.5 rounded-xl border text-xs ${
            isDark
              ? 'bg-white/[0.03] border-white/[0.08] text-zinc-400'
              : 'bg-slate-100/80 border-slate-200 text-slate-600'
          }`}
        >
          <span>Dashboard metrics are currently unavailable. You can still start chatting below.</span>
          <button
            type="button"
            onClick={() => void loadSummary(true)}
            className="font-medium text-indigo-400 hover:text-indigo-300 shrink-0"
          >
            Retry
          </button>
        </div>
      )}

      {/* Quick-Launch Mode Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2.5">
        {quickLaunchItems.map((item) => {
          const Icon = item.icon;
          return (
            <button
              key={item.id}
              type="button"
              onClick={item.onClick}
              className={`group text-start p-3 rounded-2xl border opensolen-card-hover ${surfaceCard} ${
                isDark ? 'hover:border-white/[0.16]' : 'hover:border-slate-300'
              }`}
            >
              <div
                className={`w-7 h-7 rounded-xl border flex items-center justify-center mb-2.5 ${item.accent}`}
              >
                <Icon className="w-3.5 h-3.5" />
              </div>
              <div className="text-xs font-semibold tracking-tight group-hover:text-indigo-400 transition-colors">
                {item.label}
              </div>
              <div
                className={`text-[11px] mt-0.5 truncate ${
                  isDark ? 'text-zinc-500' : 'text-slate-500'
                }`}
              >
                {item.desc}
              </div>
            </button>
          );
        })}
      </div>

      {/* Responsive 2-Column Bento Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {/* Card 1: Recent Notebooks */}
        <section
          className={`rounded-2xl border p-4 flex flex-col justify-between transition-colors ${surfaceCard}`}
        >
          <div>
            <div className="flex items-center justify-between gap-2 mb-3">
              <div className="flex items-center gap-2">
                <BookMarked className="w-4 h-4 text-indigo-400" />
                <h2 className="text-xs font-semibold uppercase tracking-wider opacity-80">
                  Recent Notebooks
                </h2>
              </div>
              <button
                type="button"
                onClick={onCreateNotebook}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium transition-colors ${
                  isDark
                    ? 'text-indigo-300 hover:bg-indigo-500/15'
                    : 'text-indigo-600 hover:bg-indigo-50'
                }`}
              >
                <Plus className="w-3 h-3" />
                <span>New</span>
              </button>
            </div>

            {loading ? (
              <div className="space-y-2" aria-label="Loading notebooks">
                {[0, 1, 2].map((n) => (
                  <div
                    key={n}
                    className={`h-11 rounded-xl animate-pulse ${
                      isDark ? 'bg-white/[0.04]' : 'bg-slate-100'
                    }`}
                  />
                ))}
              </div>
            ) : !summary || summary.recent_notebooks.length === 0 ? (
              <div
                className={`rounded-xl border border-dashed p-5 text-center space-y-2.5 ${
                  isDark ? 'border-white/[0.08]' : 'border-slate-200'
                }`}
              >
                <p className={`text-xs ${isDark ? 'text-zinc-400' : 'text-slate-500'}`}>
                  Group chats, permanent files, and scoped memory in one place.
                </p>
                <button
                  type="button"
                  onClick={onCreateNotebook}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-medium transition-colors ${
                    isDark
                      ? 'bg-indigo-500/20 hover:bg-indigo-500/30 text-indigo-200 border border-indigo-400/30'
                      : 'bg-indigo-600 hover:bg-indigo-700 text-white'
                  }`}
                >
                  <Plus className="w-3.5 h-3.5" />
                  <span>Create your first Notebook</span>
                </button>
              </div>
            ) : (
              <div className="space-y-1.5">
                {summary.recent_notebooks.map((nb) => (
                  <button
                    key={nb.id}
                    type="button"
                    onClick={() => onSelectNotebook(nb.id)}
                    className={`w-full flex items-center justify-between gap-3 px-3 py-2.5 rounded-xl border text-start transition-colors ${subtleRow}`}
                  >
                    <div className="min-w-0">
                      <div className="text-xs sm:text-[13px] font-medium truncate">
                        {nb.name}
                      </div>
                      {nb.description && (
                        <div
                          className={`text-[11px] truncate mt-0.5 ${
                            isDark ? 'text-zinc-500' : 'text-slate-500'
                          }`}
                        >
                          {nb.description}
                        </div>
                      )}
                    </div>
                    <span
                      className={`text-[10px] font-mono px-2 py-0.5 rounded-md shrink-0 ${
                        isDark
                          ? 'bg-white/[0.05] text-zinc-400'
                          : 'bg-slate-100 text-slate-600'
                      }`}
                    >
                      {nb.chat_count}c · {nb.file_count}f
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Card 2: Recent Conversations */}
        <section
          className={`rounded-2xl border p-4 flex flex-col justify-between transition-colors ${surfaceCard}`}
        >
          <div>
            <div className="flex items-center justify-between gap-2 mb-3">
              <div className="flex items-center gap-2">
                <MessageSquare className="w-4 h-4 text-sky-400" />
                <h2 className="text-xs font-semibold uppercase tracking-wider opacity-80">
                  Recent Conversations
                </h2>
              </div>
              <button
                type="button"
                onClick={onOpenCommandPalette}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium transition-colors ${
                  isDark
                    ? 'text-zinc-400 hover:text-zinc-100 hover:bg-white/[0.06]'
                    : 'text-slate-500 hover:text-slate-900 hover:bg-slate-100'
                }`}
              >
                <Search className="w-3 h-3" />
                <span>Search</span>
              </button>
            </div>

            {loading ? (
              <div className="space-y-2" aria-label="Loading conversations">
                {[0, 1, 2].map((n) => (
                  <div
                    key={n}
                    className={`h-10 rounded-xl animate-pulse ${
                      isDark ? 'bg-white/[0.04]' : 'bg-slate-100'
                    }`}
                  />
                ))}
              </div>
            ) : !summary || summary.recent_conversations.length === 0 ? (
              <div
                className={`rounded-xl border border-dashed p-5 text-center ${
                  isDark ? 'border-white/[0.08] text-zinc-400' : 'border-slate-200 text-slate-500'
                }`}
              >
                <p className="text-xs">
                  No conversations yet. Ask anything in the composer below to get started.
                </p>
              </div>
            ) : (
              <div className="space-y-1.5">
                {summary.recent_conversations.map((conv) => (
                  <button
                    key={conv.id}
                    type="button"
                    onClick={() => onSelectConversation(conv.id)}
                    className={`w-full flex items-center justify-between gap-2.5 px-3 py-2 rounded-xl border text-start transition-colors ${subtleRow}`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="text-xs sm:text-[13px] font-medium truncate">
                        {conv.title}
                      </div>
                      <div className="flex items-center gap-1.5 mt-0.5">
                        {conv.notebook_name && (
                          <span
                            className={`inline-flex items-center gap-1 px-1.5 py-0.2 rounded text-[10px] font-medium ${
                              isDark
                                ? 'bg-indigo-500/15 text-indigo-300'
                                : 'bg-indigo-50 text-indigo-700'
                            }`}
                          >
                            {conv.notebook_name}
                          </span>
                        )}
                        <span
                          className={`text-[10px] ${
                            isDark ? 'text-zinc-500' : 'text-slate-400'
                          }`}
                        >
                          {conv.message_count} msg{conv.message_count === 1 ? '' : 's'}
                        </span>
                      </div>
                    </div>
                    <span
                      className={`text-[10px] font-mono shrink-0 ${
                        isDark ? 'text-zinc-500' : 'text-slate-400'
                      }`}
                    >
                      {formatRelativeTime(conv.updated_at)}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </section>

        {/* Card 3: Tasks & Automations Pulse */}
        <section
          className={`rounded-2xl border p-4 flex flex-col justify-between transition-colors ${surfaceCard}`}
        >
          <div>
            <div className="flex items-center justify-between gap-2 mb-3">
              <div className="flex items-center gap-2">
                <CalendarClock className="w-4 h-4 text-sky-400" />
                <h2 className="text-xs font-semibold uppercase tracking-wider opacity-80">
                  Tasks &amp; Automations
                </h2>
              </div>
              <button
                type="button"
                onClick={onOpenTasksDrawer}
                className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium transition-colors ${
                  isDark
                    ? 'text-sky-300 hover:bg-sky-500/15'
                    : 'text-sky-600 hover:bg-sky-50'
                }`}
              >
                <span>Manage</span>
                <ArrowRight className="w-3 h-3 rtl:-scale-x-100" />
              </button>
            </div>

            {loading ? (
              <div className="space-y-2" aria-label="Loading tasks">
                {[0, 1].map((n) => (
                  <div
                    key={n}
                    className={`h-10 rounded-xl animate-pulse ${
                      isDark ? 'bg-white/[0.04]' : 'bg-slate-100'
                    }`}
                  />
                ))}
              </div>
            ) : !summary || summary.recent_tasks.length === 0 ? (
              <div
                className={`rounded-xl border border-dashed p-5 text-center space-y-2 ${
                  isDark ? 'border-white/[0.08]' : 'border-slate-200'
                }`}
              >
                <p className={`text-xs ${isDark ? 'text-zinc-400' : 'text-slate-500'}`}>
                  No scheduled or background tasks yet.
                </p>
                <button
                  type="button"
                  onClick={onOpenTasksDrawer}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-medium transition-colors ${
                    isDark
                      ? 'bg-white/[0.06] hover:bg-white/[0.1] text-zinc-200'
                      : 'bg-slate-100 hover:bg-slate-200 text-slate-700'
                  }`}
                >
                  <Plus className="w-3 h-3" />
                  <span>Schedule a Task</span>
                </button>
              </div>
            ) : (
              <div className="space-y-1.5">
                {summary.recent_tasks.map((task) => {
                  const badge = taskStatusMeta(task.last_status, isDark);
                  return (
                    <button
                      key={task.id}
                      type="button"
                      onClick={onOpenTasksDrawer}
                      className={`w-full flex items-center justify-between gap-2.5 px-3 py-2 rounded-xl border text-start transition-colors ${subtleRow}`}
                    >
                      <div className="min-w-0 flex-1">
                        <div className="text-xs sm:text-[13px] font-medium truncate">
                          {task.name}
                        </div>
                        <div
                          className={`text-[10px] mt-0.5 ${
                            isDark ? 'text-zinc-500' : 'text-slate-400'
                          }`}
                        >
                          {task.schedule_type}
                          {task.next_run_at
                            ? ` · Next ${formatRelativeTime(task.next_run_at)}`
                            : task.last_run_at
                            ? ` · Last ${formatRelativeTime(task.last_run_at)}`
                            : ''}
                        </div>
                      </div>
                      <span
                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium border shrink-0 ${badge.cls}`}
                      >
                        {badge.icon}
                        <span>{badge.label}</span>
                      </span>
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </section>

        {/* Card 4: Knowledge & Vault Snapshot */}
        <section
          className={`rounded-2xl border p-4 flex flex-col justify-between transition-colors ${surfaceCard}`}
        >
          <div>
            <div className="flex items-center justify-between gap-2 mb-3">
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-purple-400" />
                <h2 className="text-xs font-semibold uppercase tracking-wider opacity-80">
                  Knowledge &amp; Vault
                </h2>
              </div>
              {summary?.health.version && (
                <span
                  className={`text-[10px] font-mono px-1.5 py-0.5 rounded ${
                    isDark
                      ? 'bg-white/[0.05] text-zinc-500'
                      : 'bg-slate-100 text-slate-500'
                  }`}
                >
                  v{summary.health.version}
                </span>
              )}
            </div>

            <div className="grid grid-cols-3 gap-2 mb-3.5">
              <div
                className={`p-2.5 rounded-xl border ${
                  isDark
                    ? 'bg-white/[0.02] border-white/[0.06]'
                    : 'bg-slate-50/80 border-slate-200/70'
                }`}
              >
                <div className="text-lg font-semibold tabular-nums">
                  {loading ? '—' : summary?.counts.memory_notes ?? 0}
                </div>
                <div
                  className={`text-[10px] uppercase tracking-wider mt-0.5 ${
                    isDark ? 'text-zinc-500' : 'text-slate-500'
                  }`}
                >
                  Memory Notes
                </div>
              </div>

              <div
                className={`p-2.5 rounded-xl border ${
                  isDark
                    ? 'bg-white/[0.02] border-white/[0.06]'
                    : 'bg-slate-50/80 border-slate-200/70'
                }`}
              >
                <div className="text-lg font-semibold tabular-nums">
                  {loading ? '—' : summary?.counts.vault_files ?? 0}
                </div>
                <div
                  className={`text-[10px] uppercase tracking-wider mt-0.5 ${
                    isDark ? 'text-zinc-500' : 'text-slate-500'
                  }`}
                >
                  Vault Files
                </div>
              </div>

              <div
                className={`p-2.5 rounded-xl border ${
                  isDark
                    ? 'bg-white/[0.02] border-white/[0.06]'
                    : 'bg-slate-50/80 border-slate-200/70'
                }`}
              >
                <div className="text-lg font-semibold tabular-nums">
                  {loading ? '—' : summary?.counts.conversations ?? 0}
                </div>
                <div
                  className={`text-[10px] uppercase tracking-wider mt-0.5 ${
                    isDark ? 'text-zinc-500' : 'text-slate-500'
                  }`}
                >
                  Chats
                </div>
              </div>
            </div>

            <div className="grid grid-cols-3 gap-2">
              <button
                type="button"
                onClick={onOpenMemoryDrawer}
                className={`flex items-center justify-center gap-1.5 px-2.5 py-2 rounded-xl border text-xs font-medium transition-colors ${
                  isDark
                    ? 'bg-white/[0.03] hover:bg-white/[0.08] border-white/[0.07] text-zinc-200'
                    : 'bg-slate-50 hover:bg-slate-100 border-slate-200 text-slate-700'
                }`}
              >
                <BookOpen className="w-3.5 h-3.5 text-sky-400" />
                <span>Memory</span>
              </button>

              <button
                type="button"
                onClick={onOpenKnowledgeDrawer}
                className={`flex items-center justify-center gap-1.5 px-2.5 py-2 rounded-xl border text-xs font-medium transition-colors ${
                  isDark
                    ? 'bg-white/[0.03] hover:bg-white/[0.08] border-white/[0.07] text-zinc-200'
                    : 'bg-slate-50 hover:bg-slate-100 border-slate-200 text-slate-700'
                }`}
              >
                <FolderOpen className="w-3.5 h-3.5 text-indigo-400" />
                <span>Files</span>
              </button>

              <button
                type="button"
                onClick={onOpenConnectorsDrawer}
                className={`flex items-center justify-center gap-1.5 px-2.5 py-2 rounded-xl border text-xs font-medium transition-colors ${
                  isDark
                    ? 'bg-white/[0.03] hover:bg-white/[0.08] border-white/[0.07] text-zinc-200'
                    : 'bg-slate-50 hover:bg-slate-100 border-slate-200 text-slate-700'
                }`}
              >
                <Plug className="w-3.5 h-3.5 text-emerald-400" />
                <span>Connectors</span>
              </button>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
};
