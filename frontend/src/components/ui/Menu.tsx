import React from 'react';
import { Menu as BaseMenu } from '@base-ui/react/menu';

export const MenuRoot = BaseMenu.Root;
export const MenuTrigger = BaseMenu.Trigger;
export const MenuPortal = BaseMenu.Portal;
export const MenuGroup = BaseMenu.Group;

export const MenuGroupLabel = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseMenu.GroupLabel>
>(({ className = '', ...props }, ref) => (
  <BaseMenu.GroupLabel
    ref={ref}
    className={`px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)] ${className}`}
    {...props}
  />
));
MenuGroupLabel.displayName = 'MenuGroupLabel';

export const MenuPositioner = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseMenu.Positioner>
>(({ className = '', sideOffset = 8, ...props }, ref) => (
  <BaseMenu.Positioner
    ref={ref}
    sideOffset={sideOffset}
    className={`z-50 outline-none ${className}`}
    {...props}
  />
));
MenuPositioner.displayName = 'MenuPositioner';

export const MenuPopup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseMenu.Popup>
>(({ className = '', ...props }, ref) => (
  <BaseMenu.Popup
    ref={ref}
    className={`min-w-[12rem] max-w-[calc(100vw-1.5rem)] rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-1.5 text-[var(--text-primary)] shadow-2xl outline-none data-[open]:opensolen-scale-in ${className}`}
    {...props}
  />
));
MenuPopup.displayName = 'MenuPopup';

export const MenuItem = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseMenu.Item>
>(({ className = '', ...props }, ref) => (
  <BaseMenu.Item
    ref={ref}
    className={`flex w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2.5 py-2 text-start text-xs text-[var(--text-primary)] outline-none transition-colors data-[highlighted]:bg-[var(--bg-l3)] data-[disabled]:pointer-events-none data-[disabled]:text-[var(--text-muted)] ${className}`}
    {...props}
  />
));
MenuItem.displayName = 'MenuItem';

export const MenuSeparator = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseMenu.Separator>
>(({ className = '', ...props }, ref) => (
  <BaseMenu.Separator
    ref={ref}
    className={`my-1 h-px bg-[var(--border-subtle)] ${className}`}
    {...props}
  />
));
MenuSeparator.displayName = 'MenuSeparator';
