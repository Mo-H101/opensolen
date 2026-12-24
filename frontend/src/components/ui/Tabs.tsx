import React from 'react';
import { Tabs as BaseTabs } from '@base-ui/react/tabs';

export const TabsRoot = BaseTabs.Root;

export const TabsList = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseTabs.List>
>(({ className = '', ...props }, ref) => (
  <BaseTabs.List
    ref={ref}
    className={`relative inline-flex items-center gap-1 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-1 ${className}`}
    {...props}
  />
));
TabsList.displayName = 'TabsList';

export const TabsTab = React.forwardRef<
  HTMLButtonElement,
  React.ComponentPropsWithoutRef<typeof BaseTabs.Tab>
>(({ className = '', ...props }, ref) => (
  <BaseTabs.Tab
    ref={ref}
    className={`relative z-10 inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] data-[active]:bg-[var(--accent-tint)] data-[active]:text-[var(--text-primary)] aria-selected:bg-[var(--accent-tint)] aria-selected:text-[var(--text-primary)] ${className}`}
    {...props}
  />
));
TabsTab.displayName = 'TabsTab';

export const TabsIndicator = React.forwardRef<
  HTMLSpanElement,
  React.ComponentPropsWithoutRef<typeof BaseTabs.Indicator>
>(({ className = '', ...props }, ref) => (
  <BaseTabs.Indicator
    ref={ref}
    className={`rounded-lg bg-[var(--accent-tint)] transition-all duration-150 ${className}`}
    {...props}
  />
));
TabsIndicator.displayName = 'TabsIndicator';

export const TabsPanel = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseTabs.Panel>
>(({ className = '', ...props }, ref) => (
  <BaseTabs.Panel
    ref={ref}
    className={`outline-none focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] ${className}`}
    {...props}
  />
));
TabsPanel.displayName = 'TabsPanel';
