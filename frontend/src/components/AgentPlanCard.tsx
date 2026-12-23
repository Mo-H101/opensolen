import React, { useState } from 'react';
import {
  CheckCircle2,
  ChevronRight,
  Circle,
  ListChecks,
  Loader2,
  XCircle,
} from 'lucide-react';
import { AgentPlanStep } from '../api/opensolen';
import {
  CollapsiblePanel,
  CollapsibleRoot,
  CollapsibleTrigger,
} from './ui/Collapsible';
import { Progress } from './ui/Progress';

interface AgentPlanCardProps {
  steps?: AgentPlanStep[];
  isDark: boolean;
  defaultExpanded?: boolean;
  compact?: boolean;
}

export const AgentPlanCard: React.FC<AgentPlanCardProps> = ({
  steps,
  isDark,
  defaultExpanded = true,
  compact = false,
}) => {
  const [open, setOpen] = useState(defaultExpanded);

  if (!steps || steps.length === 0) return null;

  const completedCount = steps.filter((s) => s.status === 'completed').length;
  const failedCount = steps.filter((s) => s.status === 'failed').length;
  const activeStep = steps.find((s) => s.status === 'in_progress');
  const progressPct = Math.round((completedCount / steps.length) * 100);

  return (
    <CollapsibleRoot
      open={open}
      onOpenChange={setOpen}
      className={`${compact ? 'mt-2' : 'mb-3'} rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] overflow-hidden transition-colors opensolen-fade-in`}
    >
      <CollapsibleTrigger
        className={`${compact ? 'px-2.5 py-1.5' : 'px-3.5 py-2.5'} text-xs font-medium text-[var(--text-primary)] hover:bg-[var(--bg-l3)]`}
      >
        <ListChecks className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
        <span className="font-semibold tracking-tight">Agent Plan</span>
        {activeStep && !open && (
          <span className="truncate text-[11px] font-normal text-[var(--text-secondary)]">
            &middot; {activeStep.title}
          </span>
        )}
        <span
          className={`ms-auto text-[10px] font-mono px-1.5 py-0.5 rounded-md border shrink-0 ${
            failedCount > 0
              ? 'bg-[var(--bg-l3)] border-[var(--danger)] text-[var(--danger)]'
              : completedCount === steps.length
              ? 'bg-[var(--bg-l3)] border-[var(--success)] text-[var(--success)]'
              : 'bg-[var(--accent-tint)] border-[var(--border-subtle)] text-[var(--accent-text)]'
          }`}
        >
          {completedCount}/{steps.length}
        </span>
        <ChevronRight className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0 transition-transform duration-200 rtl:-scale-x-100 group-data-[panel-open]:rotate-90 rtl:group-data-[panel-open]:-rotate-90" />
      </CollapsibleTrigger>

      {/* Progress bar via Base UI Progress */}
      <Progress
        value={progressPct}
        max={100}
        aria-label="Agent plan completion progress"
        className="px-3.5 pb-1.5"
      />

      <CollapsiblePanel className="border-t border-[var(--border-subtle)]">
        <ul className={`${compact ? 'px-2.5 py-2 space-y-1.5' : 'px-3.5 py-2.5 space-y-2'}`}>
          {steps.map((step) => {
            const isDone = step.status === 'completed';
            const isRunning = step.status === 'in_progress';
            const isFailed = step.status === 'failed';
            return (
              <li
                key={`${step.id}-${step.title}`}
                className="flex items-start gap-2 text-xs leading-snug"
              >
                <span className="mt-0.5 shrink-0">
                  {isRunning ? (
                    <Loader2 className="w-3.5 h-3.5 text-[var(--accent-text)] animate-spin" />
                  ) : isDone ? (
                    <CheckCircle2 className="w-3.5 h-3.5 text-[var(--success)]" />
                  ) : isFailed ? (
                    <XCircle className="w-3.5 h-3.5 text-[var(--danger)]" />
                  ) : (
                    <Circle
                      className={`w-3.5 h-3.5 ${
                        isDark ? 'text-zinc-600' : 'text-slate-400'
                      }`}
                    />
                  )}
                </span>
                <span
                  className={`flex-1 min-w-0 ${
                    isDone
                      ? 'text-[var(--text-muted)] line-through'
                      : isFailed
                      ? 'text-[var(--danger)]'
                      : isRunning
                      ? 'text-[var(--text-primary)] font-medium'
                      : 'text-[var(--text-secondary)]'
                  }`}
                >
                  {step.title}
                </span>
              </li>
            );
          })}
        </ul>
      </CollapsiblePanel>
    </CollapsibleRoot>
  );
};
