import React, { useEffect, useState } from 'react';
import {
  Bot,
  CalendarClock,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  ExternalLink,
  Loader2,
  Pause,
  Play,
  Plus,
  RefreshCw,
  ShieldAlert,
  Square,
  Trash2,
  X,
  XCircle,
} from 'lucide-react';
import {
  NotebookSummary,
  TaskItem,
  TaskRun,
  ToolApprovalRequest,
  fetchTaskRuns,
} from '../api/opensolen';
import { AgentPlanCard } from './AgentPlanCard';
import { ToolApprovalCard } from './ToolApprovalCard';
import {
  DrawerBackdrop,
  DrawerPopup,
  DrawerPortal,
  DrawerRoot,
  DrawerTitle,
} from './ui/Drawer';

interface TasksDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  isDark: boolean;
  tasks: TaskItem[];
  pendingApprovals: ToolApprovalRequest[];
  notebooks: NotebookSummary[];
  selectedModel: string;
  loading: boolean;
  onRefresh: () => Promise<void>;
  onCreateTask: (payload: {
    title: string;
    prompt: string;
    notebook_id?: number | null;
    model?: string;
    agent_mode: boolean;
    schedule_type: 'once' | 'interval' | 'cron';
    schedule_expr?: string | null;
    run_immediately?: boolean;
  }) => Promise<void>;
  onToggleEnabled: (task: TaskItem) => Promise<void>;
  onRunNow: (taskId: string) => Promise<void>;
  onCancelRun: (taskId: string) => Promise<void>;
  onDeleteTask: (taskId: string) => Promise<void>;
  onApprovalDecision: (approvalId: string, approved: boolean) => Promise<void>;
  onOpenConversation: (conversationId: string, notebookId?: number | null) => Promise<void>;
}

type SchedulePickerMode = 'once' | 'interval' | 'daily' | 'cron';

function formatDateTime(iso?: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  });
}

function formatScheduleLabel(task: TaskItem): string {
  if (task.schedule_type === 'interval' && task.schedule_expr) {
    const mins = parseInt(task.schedule_expr, 10);
    if (!Number.isNaN(mins) && mins >= 60 && mins % 60 === 0) {
      const hrs = mins / 60;
      return `Every ${hrs} ${hrs === 1 ? 'hour' : 'hours'}`;
    }
    return `Every ${task.schedule_expr} min`;
  }
  if (task.schedule_type === 'cron' && task.schedule_expr) {
    return `Cron: ${task.schedule_expr}`;
  }
  return 'One-shot';
}

function getStatusBadge(status: string, isDark: boolean) {
  switch (status) {
    case 'running':
      return {
        label: 'Running',
        cls: isDark
          ? 'bg-sky-500/15 border-sky-500/35 text-sky-300'
          : 'bg-sky-50 border-sky-200 text-sky-700',
        icon: <Loader2 className="w-3 h-3 animate-spin" />,
      };
    case 'waiting_approval':
      return {
        label: 'Waiting Approval',
        cls: isDark
          ? 'bg-amber-500/15 border-amber-500/35 text-amber-300'
          : 'bg-amber-50 border-amber-300 text-amber-800',
        icon: <ShieldAlert className="w-3 h-3" />,
      };
    case 'completed':
      return {
        label: 'Completed',
        cls: isDark
          ? 'bg-emerald-500/15 border-emerald-500/30 text-emerald-300'
          : 'bg-emerald-50 border-emerald-200 text-emerald-700',
        icon: <CheckCircle2 className="w-3 h-3" />,
      };
    case 'failed':
      return {
        label: 'Failed',
        cls: isDark
          ? 'bg-rose-500/15 border-rose-500/30 text-rose-300'
          : 'bg-rose-50 border-rose-200 text-rose-700',
        icon: <XCircle className="w-3 h-3" />,
      };
    case 'paused':
      return {
        label: 'Paused',
        cls: isDark
          ? 'bg-zinc-500/15 border-zinc-500/30 text-zinc-400'
          : 'bg-slate-100 border-slate-300 text-slate-600',
        icon: <Pause className="w-3 h-3" />,
      };
    case 'cancelled':
      return {
        label: 'Cancelled',
        cls: isDark
          ? 'bg-zinc-500/15 border-zinc-500/30 text-zinc-400'
          : 'bg-slate-100 border-slate-300 text-slate-600',
        icon: <Square className="w-2.5 h-2.5" />,
      };
    default:
      return {
        label: 'Scheduled',
        cls: isDark
          ? 'bg-indigo-500/15 border-indigo-500/30 text-indigo-300'
          : 'bg-indigo-50 border-indigo-200 text-indigo-700',
        icon: <Clock className="w-3 h-3" />,
      };
  }
}

export const TasksDrawer: React.FC<TasksDrawerProps> = ({
  isOpen,
  onClose,
  isDark,
  tasks,
  pendingApprovals,
  notebooks,
  selectedModel,
  loading,
  onRefresh,
  onCreateTask,
  onToggleEnabled,
  onRunNow,
  onCancelRun,
  onDeleteTask,
  onApprovalDecision,
  onOpenConversation,
}) => {
  const [showNewForm, setShowNewForm] = useState(false);
  const [title, setTitle] = useState('');
  const [prompt, setPrompt] = useState('');
  const [notebookId, setNotebookId] = useState<string>('');
  const [agentMode, setAgentMode] = useState(true);
  const [scheduleMode, setScheduleMode] = useState<SchedulePickerMode>('once');
  const [intervalValue, setIntervalValue] = useState('60');
  const [intervalUnit, setIntervalUnit] = useState<'minutes' | 'hours'>('minutes');
  const [dailyTime, setDailyTime] = useState('08:00');
  const [customCron, setCustomCron] = useState('0 8 * * 1-5');
  const [creating, setCreating] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const [busyTaskIds, setBusyTaskIds] = useState<Record<string, boolean>>({});
  const [expandedRunsTaskId, setExpandedRunsTaskId] = useState<string | null>(null);
  const [runsByTask, setRunsByTask] = useState<Record<string, TaskRun[]>>({});
  const [loadingRunsId, setLoadingRunsId] = useState<string | null>(null);

  const expandedTask = expandedRunsTaskId
    ? tasks.find((t) => t.id === expandedRunsTaskId) || null
    : null;
  const expandedTaskSyncKey = expandedTask
    ? `${expandedTask.status}|${expandedTask.run_count}|${expandedTask.latest_run?.id || ''}|${expandedTask.latest_run?.status || ''}|${expandedTask.latest_run?.finished_at || ''}`
    : '';

  // Keep expanded run history live whenever the task updates (e.g. running -> completed)
  useEffect(() => {
    if (!isOpen || !expandedRunsTaskId) return;
    let cancelled = false;
    fetchTaskRuns(expandedRunsTaskId)
      .then((runs) => {
        if (!cancelled) {
          setRunsByTask((prev) => ({ ...prev, [expandedRunsTaskId]: runs }));
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [isOpen, expandedRunsTaskId, expandedTaskSyncKey]);



  const activeCount = tasks.filter(
    (t) => t.status === 'running' || t.status === 'waiting_approval'
  ).length;

  const runTaskAction = async (taskId: string, fn: () => Promise<void>) => {
    setBusyTaskIds((prev) => ({ ...prev, [taskId]: true }));
    try {
      await fn();
    } finally {
      setBusyTaskIds((prev) => ({ ...prev, [taskId]: false }));
    }
  };

  const handleToggleRuns = async (taskId: string) => {
    if (expandedRunsTaskId === taskId) {
      setExpandedRunsTaskId(null);
      return;
    }
    setExpandedRunsTaskId(taskId);
    setLoadingRunsId(taskId);
    try {
      const runs = await fetchTaskRuns(taskId);
      setRunsByTask((prev) => ({ ...prev, [taskId]: runs }));
    } catch {
      // Keep existing state
    } finally {
      setLoadingRunsId(null);
    }
  };

  const handleCreateSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const trimmedTitle = title.trim();
    const trimmedPrompt = prompt.trim();
    if (!trimmedTitle || !trimmedPrompt) {
      setFormError('Title and prompt are required.');
      return;
    }

    let schedule_type: 'once' | 'interval' | 'cron' = 'once';
    let schedule_expr: string | null = null;

    if (scheduleMode === 'interval') {
      const parsed = parseInt(intervalValue, 10);
      if (Number.isNaN(parsed) || parsed < 1) {
        setFormError('Interval must be a positive number.');
        return;
      }
      schedule_type = 'interval';
      schedule_expr = String(intervalUnit === 'hours' ? parsed * 60 : parsed);
    } else if (scheduleMode === 'daily') {
      const [hh, mm] = (dailyTime || '08:00').split(':').map((n) => parseInt(n, 10));
      if (Number.isNaN(hh) || Number.isNaN(mm)) {
        setFormError('Please select a valid daily time.');
        return;
      }
      schedule_type = 'cron';
      schedule_expr = `${mm} ${hh} * * *`;
    } else if (scheduleMode === 'cron') {
      const trimmedCron = customCron.trim();
      if (trimmedCron.split(/\s+/).length !== 5) {
        setFormError('Cron expression must have 5 fields (min hr day month weekday).');
        return;
      }
      schedule_type = 'cron';
      schedule_expr = trimmedCron;
    }

    setCreating(true);
    try {
      await onCreateTask({
        title: trimmedTitle,
        prompt: trimmedPrompt,
        notebook_id: notebookId ? Number(notebookId) : null,
        model: selectedModel || 'auto',
        agent_mode: agentMode,
        schedule_type,
        schedule_expr,
        run_immediately: schedule_type === 'once',
      });
      setTitle('');
      setPrompt('');
      setNotebookId('');
      setAgentMode(true);
      setScheduleMode('once');
      setShowNewForm(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'Failed to create task');
    } finally {
      setCreating(false);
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
        <DrawerPopup className="max-w-xl">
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
                  ? 'bg-sky-500/10 border-sky-500/25 text-sky-300'
                  : 'bg-sky-50 border-sky-200 text-sky-600'
              }`}
            >
              <CalendarClock className="w-4 h-4" />
            </div>
            <div>
              <DrawerTitle className="text-sm font-semibold tracking-tight">Background &amp; Scheduled Tasks</DrawerTitle>
              <p className={`text-[11px] ${isDark ? 'text-zinc-500' : 'text-slate-500'}`}>
                {tasks.length} {tasks.length === 1 ? 'task' : 'tasks'}
                {activeCount > 0 ? ` · ${activeCount} active` : ''}
                {pendingApprovals.length > 0
                  ? ` · ${pendingApprovals.length} awaiting approval`
                  : ''}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setShowNewForm((prev) => !prev)}
              className={`inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl text-xs font-medium transition-all ${
                showNewForm
                  ? isDark
                    ? 'bg-white/[0.1] text-white'
                    : 'bg-slate-200 text-slate-900'
                  : 'bg-gradient-to-tr from-blue-600 via-indigo-500 to-purple-500 text-white hover:brightness-110 shadow-sm'
              }`}
            >
              <Plus className={`w-3.5 h-3.5 transition-transform ${showNewForm ? 'rotate-45' : ''}`} />
              <span>{showNewForm ? 'Cancel' : 'New Task'}</span>
            </button>

            <button
              type="button"
              onClick={() => void onRefresh()}
              disabled={loading}
              className={`p-2 rounded-xl transition-colors ${
                isDark
                  ? 'hover:bg-white/[0.06] text-zinc-400 hover:text-white'
                  : 'hover:bg-slate-100 text-slate-500 hover:text-slate-900'
              }`}
              title="Refresh tasks"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>

            <button
              type="button"
              onClick={onClose}
              className={`p-2 rounded-xl transition-colors ${
                isDark
                  ? 'hover:bg-white/[0.06] text-zinc-400 hover:text-white'
                  : 'hover:bg-slate-100 text-slate-500 hover:text-slate-900'
              }`}
              aria-label="Close tasks drawer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Scrollable Body */}
        <div className="flex-1 overflow-y-auto opensolen-scrollbar p-5 space-y-4">
          {/* Pending Approvals Banner */}
          {pendingApprovals.length > 0 && (
            <div className="space-y-2.5">
              <div className="flex items-center gap-2 text-xs font-semibold text-amber-400">
                <ShieldAlert className="w-4 h-4" />
                <span>
                  Pending Task Approvals ({pendingApprovals.length})
                </span>
              </div>
              {pendingApprovals.map((apr) => (
                <div key={apr.approval_id}>
                  {apr.task_title && (
                    <div
                      className={`text-[11px] font-medium mb-1 px-1 ${
                        isDark ? 'text-amber-300/90' : 'text-amber-800'
                      }`}
                    >
                      Task: {apr.task_title}
                    </div>
                  )}
                  <ToolApprovalCard
                    approval={apr}
                    isDark={isDark}
                    onDecision={onApprovalDecision}
                  />
                </div>
              ))}
            </div>
          )}

          {/* New Task Form */}
          {showNewForm && (
            <form
              onSubmit={(e) => void handleCreateSubmit(e)}
              className={`rounded-2xl border p-4 space-y-3 animate-fadeIn ${
                isDark
                  ? 'bg-[#121218] border-indigo-500/30'
                  : 'bg-slate-50 border-indigo-200'
              }`}
            >
              <div className="text-xs font-semibold tracking-tight flex items-center gap-1.5">
                <Bot className="w-3.5 h-3.5 text-indigo-400" />
                <span>Create Background or Scheduled Task</span>
              </div>

              {formError && (
                <div className="px-3 py-2 rounded-xl bg-rose-500/15 border border-rose-500/30 text-rose-300 text-xs">
                  {formError}
                </div>
              )}

              <div>
                <label htmlFor="task-title-input" className={`block text-[11px] font-medium mb-1 ${isDark ? 'text-zinc-400' : 'text-slate-600'}`}>
                  Title
                </label>
                <input
                  id="task-title-input"
                  type="text"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="e.g. Morning GitHub & Memory Digest"
                  className={`w-full px-3 py-2 rounded-xl border text-xs outline-none ${
                    isDark
                      ? 'bg-black/40 border-white/[0.1] focus:border-indigo-400 text-zinc-100'
                      : 'bg-white border-slate-200 focus:border-indigo-400 text-slate-900'
                  }`}
                />
              </div>

              <div>
                <label htmlFor="task-prompt-input" className={`block text-[11px] font-medium mb-1 ${isDark ? 'text-zinc-400' : 'text-slate-600'}`}>
                  Prompt
                </label>
                <textarea
                  id="task-prompt-input"
                  rows={3}
                  value={prompt}
                  onChange={(e) => setPrompt(e.target.value)}
                  placeholder="What should OpenSolen research, summarize, or execute?"
                  className={`w-full px-3 py-2 rounded-xl border text-xs outline-none resize-y ${
                    isDark
                      ? 'bg-black/40 border-white/[0.1] focus:border-indigo-400 text-zinc-100'
                      : 'bg-white border-slate-200 focus:border-indigo-400 text-slate-900'
                  }`}
                />
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="task-notebook-select" className={`block text-[11px] font-medium mb-1 ${isDark ? 'text-zinc-400' : 'text-slate-600'}`}>
                    Target Notebook (optional)
                  </label>
                  <select
                    id="task-notebook-select"
                    value={notebookId}
                    onChange={(e) => setNotebookId(e.target.value)}
                    className={`w-full px-2.5 py-2 rounded-xl border text-xs outline-none ${
                      isDark
                        ? 'bg-[#0C0C10] border-white/[0.1] text-zinc-100'
                        : 'bg-white border-slate-200 text-slate-900'
                    }`}
                  >
                    <option value="">Standalone (No Notebook)</option>
                    {notebooks.map((nb) => (
                      <option key={nb.id} value={String(nb.id)}>
                        {nb.name}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label htmlFor="task-schedule-select" className={`block text-[11px] font-medium mb-1 ${isDark ? 'text-zinc-400' : 'text-slate-600'}`}>
                    Schedule
                  </label>
                  <select
                    id="task-schedule-select"
                    value={scheduleMode}
                    onChange={(e) => setScheduleMode(e.target.value as SchedulePickerMode)}
                    className={`w-full px-2.5 py-2 rounded-xl border text-xs outline-none ${
                      isDark
                        ? 'bg-[#0C0C10] border-white/[0.1] text-zinc-100'
                        : 'bg-white border-slate-200 text-slate-900'
                    }`}
                  >
                    <option value="once">Run Now (One-shot)</option>
                    <option value="interval">Every N Minutes / Hours</option>
                    <option value="daily">Daily at HH:MM</option>
                    <option value="cron">Custom Cron (5-field)</option>
                  </select>
                </div>
              </div>

              {scheduleMode === 'interval' && (
                <div className="flex items-center gap-2">
                  <span className="text-xs opacity-70">Every</span>
                  <input
                    type="number"
                    min={1}
                    max={43200}
                    value={intervalValue}
                    onChange={(e) => setIntervalValue(e.target.value)}
                    className={`w-24 px-2.5 py-1.5 rounded-xl border text-xs outline-none ${
                      isDark
                        ? 'bg-black/40 border-white/[0.1] text-zinc-100'
                        : 'bg-white border-slate-200 text-slate-900'
                    }`}
                  />
                  <select
                    value={intervalUnit}
                    onChange={(e) => setIntervalUnit(e.target.value as 'minutes' | 'hours')}
                    className={`px-2.5 py-1.5 rounded-xl border text-xs outline-none ${
                      isDark
                        ? 'bg-[#0C0C10] border-white/[0.1] text-zinc-100'
                        : 'bg-white border-slate-200 text-slate-900'
                    }`}
                  >
                    <option value="minutes">Minutes</option>
                    <option value="hours">Hours</option>
                  </select>
                </div>
              )}

              {scheduleMode === 'daily' && (
                <div className="flex items-center gap-2">
                  <span className="text-xs opacity-70">Run daily at</span>
                  <input
                    type="time"
                    value={dailyTime}
                    onChange={(e) => setDailyTime(e.target.value)}
                    className={`px-2.5 py-1.5 rounded-xl border text-xs outline-none ${
                      isDark
                        ? 'bg-black/40 border-white/[0.1] text-zinc-100'
                        : 'bg-white border-slate-200 text-slate-900'
                    }`}
                  />
                </div>
              )}

              {scheduleMode === 'cron' && (
                <div>
                  <input
                    type="text"
                    value={customCron}
                    onChange={(e) => setCustomCron(e.target.value)}
                    placeholder="0 8 * * *"
                    className={`w-full px-3 py-1.5 rounded-xl border font-mono text-xs outline-none ${
                      isDark
                        ? 'bg-black/40 border-white/[0.1] text-zinc-100'
                        : 'bg-white border-slate-200 text-slate-900'
                    }`}
                  />
                  <p className={`text-[10px] mt-1 ${isDark ? 'text-zinc-500' : 'text-slate-500'}`}>
                    5-field cron: minute hour day-of-month month day-of-week (e.g. 0 8 * * *)
                  </p>
                </div>
              )}

              <div className="flex items-center justify-between pt-1">
                <label className="inline-flex items-center gap-2 cursor-pointer text-xs">
                  <input
                    type="checkbox"
                    checked={agentMode}
                    onChange={(e) => setAgentMode(e.target.checked)}
                    className="rounded border-white/20 text-indigo-500 focus:ring-indigo-500"
                  />
                  <span>Enable Agent Mode (25 tool rounds + live plan)</span>
                </label>

                <button
                  type="submit"
                  disabled={creating}
                  className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl text-xs font-semibold bg-gradient-to-tr from-blue-600 via-indigo-500 to-purple-500 text-white hover:brightness-110 disabled:opacity-50"
                >
                  {creating && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>{scheduleMode === 'once' ? 'Launch Task' : 'Save Schedule'}</span>
                </button>
              </div>
            </form>
          )}

          {/* Task List */}
          {tasks.length === 0 ? (
            <div
              className={`rounded-2xl border border-dashed p-8 text-center space-y-2 ${
                isDark ? 'border-white/[0.08] text-zinc-400' : 'border-slate-300 text-slate-500'
              }`}
            >
              <CalendarClock className="w-7 h-7 mx-auto opacity-50" />
              <div className="text-sm font-medium">No background or scheduled tasks yet</div>
              <p className="text-xs opacity-75 max-w-sm mx-auto">
                Launch long-running research jobs in the background or schedule recurring digests while you keep chatting.
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {tasks.map((task) => {
                const badge = getStatusBadge(task.status, isDark);
                const isActive =
                  task.status === 'running' || task.status === 'waiting_approval';
                const isBusy = Boolean(busyTaskIds[task.id]);
                const isExpanded = expandedRunsTaskId === task.id;
                const nb =
                  task.notebook_id != null
                    ? notebooks.find((n) => n.id === task.notebook_id)
                    : null;
                const taskRuns = runsByTask[task.id] || [];

                return (
                  <div
                    key={task.id}
                    className={`rounded-2xl border p-4 transition-colors ${
                      isDark
                        ? 'bg-white/[0.02] border-white/[0.08] hover:border-white/[0.13]'
                        : 'bg-white border-slate-200 hover:border-slate-300 shadow-sm'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-sm font-semibold truncate">{task.title}</span>
                          <span
                            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-semibold border ${badge.cls}`}
                          >
                            {badge.icon}
                            <span>{badge.label}</span>
                          </span>
                          {task.agent_mode && (
                            <span
                              className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[10px] font-medium border ${
                                isDark
                                  ? 'bg-indigo-500/10 border-indigo-500/25 text-indigo-300'
                                  : 'bg-indigo-50 border-indigo-200 text-indigo-700'
                              }`}
                            >
                              <Bot className="w-2.5 h-2.5" />
                              <span>Agent</span>
                            </span>
                          )}
                        </div>

                        <p
                          className={`text-xs mt-1 line-clamp-2 ${
                            isDark ? 'text-zinc-400' : 'text-slate-600'
                          }`}
                        >
                          {task.prompt}
                        </p>

                        <div
                          className={`flex items-center flex-wrap gap-x-3 gap-y-1 mt-2 text-[11px] ${
                            isDark ? 'text-zinc-500' : 'text-slate-500'
                          }`}
                        >
                          <span className="inline-flex items-center gap-1">
                            <Clock className="w-3 h-3" />
                            <span>{formatScheduleLabel(task)}</span>
                          </span>
                          {task.next_run_at && task.enabled && (
                            <span>Next: {formatDateTime(task.next_run_at)}</span>
                          )}
                          {task.last_run_at && (
                            <span>Last: {formatDateTime(task.last_run_at)}</span>
                          )}
                          {nb && (
                            <span className="text-indigo-400">Notebook: {nb.name}</span>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* Live Plan Progress when running or latest run has steps */}
                    {task.latest_run &&
                      task.latest_run.plan &&
                      task.latest_run.plan.length > 0 && (
                        <AgentPlanCard
                          steps={task.latest_run.plan}
                          isDark={isDark}
                          compact
                          defaultExpanded={isActive}
                        />
                      )}

                    {/* Latest Output Summary */}
                    {!isActive && task.latest_run?.output_summary && (
                      <div
                        className={`mt-2.5 px-3 py-2 rounded-xl text-xs line-clamp-2 border ${
                          isDark
                            ? 'bg-black/30 border-white/[0.06] text-zinc-300'
                            : 'bg-slate-50 border-slate-200/80 text-slate-700'
                        }`}
                      >
                        {task.latest_run.output_summary}
                      </div>
                    )}

                    {/* Error banner */}
                    {!isActive && task.latest_run?.error_message && (
                      <div className="mt-2 px-3 py-1.5 rounded-xl bg-rose-500/10 border border-rose-500/25 text-rose-300 text-[11px]">
                        {task.latest_run.error_message}
                      </div>
                    )}

                    {/* Action Bar */}
                    <div className="flex items-center justify-between gap-2 mt-3 pt-2.5 border-t border-white/[0.06]">
                      <div className="flex items-center gap-1.5 flex-wrap">
                        {isActive ? (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void runTaskAction(task.id, () => onCancelRun(task.id))}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium bg-rose-500/15 border border-rose-500/35 text-rose-300 hover:bg-rose-500/25 transition-colors disabled:opacity-50"
                          >
                            <Square className="w-3 h-3 fill-current" />
                            <span>Cancel</span>
                          </button>
                        ) : (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void runTaskAction(task.id, () => onRunNow(task.id))}
                            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium border transition-colors disabled:opacity-50 ${
                              isDark
                                ? 'bg-indigo-500/15 border-indigo-500/30 text-indigo-200 hover:bg-indigo-500/25'
                                : 'bg-indigo-50 border-indigo-200 text-indigo-700 hover:bg-indigo-100'
                            }`}
                          >
                            <Play className="w-3 h-3" />
                            <span>Run Now</span>
                          </button>
                        )}

                        {task.schedule_type !== 'once' && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => void runTaskAction(task.id, () => onToggleEnabled(task))}
                            className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-medium border transition-colors disabled:opacity-50 ${
                              isDark
                                ? 'bg-white/[0.04] border-white/[0.09] text-zinc-300 hover:bg-white/[0.08]'
                                : 'bg-slate-100 border-slate-200 text-slate-700 hover:bg-slate-200'
                            }`}
                          >
                            {task.enabled ? (
                              <>
                                <Pause className="w-3 h-3" />
                                <span>Pause</span>
                              </>
                            ) : (
                              <>
                                <Play className="w-3 h-3" />
                                <span>Resume</span>
                              </>
                            )}
                          </button>
                        )}

                        <button
                          type="button"
                          onClick={() => void handleToggleRuns(task.id)}
                          className={`inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-medium transition-colors ${
                            isDark
                              ? 'text-zinc-400 hover:text-zinc-100 hover:bg-white/[0.06]'
                              : 'text-slate-500 hover:text-slate-900 hover:bg-slate-100'
                          }`}
                        >
                          {isExpanded ? (
                            <ChevronDown className="w-3 h-3" />
                          ) : (
                            <ChevronRight className="w-3 h-3 rtl:-scale-x-100" />
                          )}
                          <span>
                            History ({task.run_count})
                          </span>
                        </button>
                      </div>

                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={() => void runTaskAction(task.id, () => onDeleteTask(task.id))}
                        className={`p-1.5 rounded-lg transition-colors disabled:opacity-50 ${
                          isDark
                            ? 'text-zinc-500 hover:text-rose-400 hover:bg-rose-500/10'
                            : 'text-slate-400 hover:text-rose-600 hover:bg-rose-50'
                        }`}
                        title="Delete task"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>

                    {/* Expandable Run History */}
                    {isExpanded && (
                      <div
                        className={`mt-2.5 pt-2.5 border-t space-y-1.5 ${
                          isDark ? 'border-white/[0.06]' : 'border-slate-200/80'
                        }`}
                      >
                        {loadingRunsId === task.id ? (
                          <div className="flex items-center gap-2 text-xs opacity-60 py-2">
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            <span>Loading run history...</span>
                          </div>
                        ) : taskRuns.length === 0 ? (
                          <div className="text-[11px] opacity-60 py-1">No runs recorded yet.</div>
                        ) : (
                          taskRuns.map((run) => {
                            const rb = getStatusBadge(run.status, isDark);
                            return (
                              <button
                                key={run.id}
                                type="button"
                                disabled={!run.conversation_id}
                                onClick={() => {
                                  if (run.conversation_id) {
                                    void onOpenConversation(run.conversation_id, task.notebook_id);
                                  }
                                }}
                                className={`w-full text-start px-2.5 py-2 rounded-xl border transition-colors flex items-start justify-between gap-2 disabled:opacity-60 ${
                                  isDark
                                    ? 'bg-black/30 border-white/[0.06] hover:border-indigo-500/40 hover:bg-indigo-500/[0.06]'
                                    : 'bg-slate-50 border-slate-200 hover:border-indigo-300 hover:bg-indigo-50/40'
                                }`}
                              >
                                <div className="min-w-0 flex-1">
                                  <div className="flex items-center gap-2">
                                    <span
                                      className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[10px] font-medium border ${rb.cls}`}
                                    >
                                      {rb.icon}
                                      <span>{rb.label}</span>
                                    </span>
                                    <span className="text-[10px] opacity-60">
                                      {formatDateTime(run.started_at)}
                                    </span>
                                  </div>
                                  {(run.output_summary || run.error_message) && (
                                    <p className="text-[11px] mt-1 line-clamp-2 opacity-80">
                                      {run.output_summary || run.error_message}
                                    </p>
                                  )}
                                </div>
                                {run.conversation_id && (
                                  <ExternalLink className="w-3.5 h-3.5 opacity-50 shrink-0 mt-1 rtl:-scale-x-100" />
                                )}
                              </button>
                            );
                          })
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
        </DrawerPopup>
      </DrawerPortal>
    </DrawerRoot>
  );
};
