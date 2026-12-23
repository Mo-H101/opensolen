import React from 'react';
import { Progress as BaseProgress } from '@base-ui/react/progress';

export interface ProgressProps
  extends Omit<React.ComponentPropsWithoutRef<typeof BaseProgress.Root>, 'children'> {
  label?: string;
  showValue?: boolean;
}

export const Progress = React.forwardRef<HTMLDivElement, ProgressProps>(
  ({ className = '', label, showValue = false, value, ...props }, ref) => {
    const isIndeterminate = value === null || value === undefined;
    return (
      <BaseProgress.Root
        ref={ref}
        value={isIndeterminate ? null : value}
        aria-valuenow={isIndeterminate ? undefined : value}
        className={`w-full space-y-1.5 ${className}`}
        {...props}
      >
        {(label || showValue) && (
          <div className="flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
            {label ? <BaseProgress.Label>{label}</BaseProgress.Label> : <span />}
            {showValue && <BaseProgress.Value className="tabular-nums text-[var(--text-muted)]" />}
          </div>
        )}
        <BaseProgress.Track className="relative h-1.5 w-full overflow-hidden rounded-full bg-[var(--bg-l3)] border border-[var(--border-subtle)]">
          <BaseProgress.Indicator className="h-full rounded-full bg-[var(--accent-fill)] transition-all duration-200" />
        </BaseProgress.Track>
      </BaseProgress.Root>
    );
  }
);
Progress.displayName = 'Progress';
