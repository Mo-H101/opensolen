import React from 'react';
import { Collapsible as BaseCollapsible } from '@base-ui/react/collapsible';

export const CollapsibleRoot = BaseCollapsible.Root;

export const CollapsibleTrigger = React.forwardRef<
  HTMLButtonElement,
  React.ComponentPropsWithoutRef<typeof BaseCollapsible.Trigger>
>(({ className = '', ...props }, ref) => (
  <BaseCollapsible.Trigger
    ref={ref}
    className={`group flex w-full items-center gap-2 text-start text-xs font-medium text-[var(--text-secondary)] hover:text-[var(--text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-colors ${className}`}
    {...props}
  />
));
CollapsibleTrigger.displayName = 'CollapsibleTrigger';

export const CollapsiblePanel = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseCollapsible.Panel>
>(({ className = '', ...props }, ref) => (
  <BaseCollapsible.Panel
    ref={ref}
    className={`overflow-hidden text-xs text-[var(--text-secondary)] transition-all duration-200 ${className}`}
    {...props}
  />
));
CollapsiblePanel.displayName = 'CollapsiblePanel';
