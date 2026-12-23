import React from 'react';
import { Switch as BaseSwitch } from '@base-ui/react/switch';

export interface SwitchProps
  extends Omit<React.ComponentPropsWithoutRef<typeof BaseSwitch.Root>, 'children'> {
  size?: 'sm' | 'md';
}

export const Switch = React.forwardRef<HTMLButtonElement, SwitchProps>(
  ({ className = '', size = 'md', ...props }, ref) => {
    const trackSize = size === 'sm' ? 'h-4 w-7' : 'h-5 w-9';
    const thumbSize =
      size === 'sm'
        ? 'h-3 w-3 data-[checked]:translate-x-3 rtl:data-[checked]:-translate-x-3'
        : 'h-3.5 w-3.5 data-[checked]:translate-x-4 rtl:data-[checked]:-translate-x-4';

    return (
      <BaseSwitch.Root
        ref={ref}
        className={`relative inline-flex shrink-0 cursor-pointer items-center rounded-full border border-[var(--border-subtle)] bg-[var(--bg-l3)] p-0.5 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--focus-ring)] data-[checked]:border-[var(--accent-fill)] data-[checked]:bg-[var(--accent-fill)] disabled:cursor-not-allowed ${trackSize} ${className}`}
        {...props}
      >
        <BaseSwitch.Thumb
          className={`pointer-events-none block rounded-full bg-[var(--text-primary)] data-[checked]:bg-[var(--accent-fill-text)] shadow-sm transition-transform duration-150 ${thumbSize}`}
        />
      </BaseSwitch.Root>
    );
  }
);
Switch.displayName = 'Switch';
