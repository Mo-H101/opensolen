import React from 'react';
import { Popover as BasePopover } from '@base-ui/react/popover';

export const PopoverRoot = BasePopover.Root;
export const PopoverTrigger = BasePopover.Trigger;
export const PopoverPortal = BasePopover.Portal;
export const PopoverClose = BasePopover.Close;
export const PopoverTitle = BasePopover.Title;
export const PopoverDescription = BasePopover.Description;

export const PopoverPositioner = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BasePopover.Positioner>
>(({ className = '', sideOffset = 8, ...props }, ref) => (
  <BasePopover.Positioner
    ref={ref}
    sideOffset={sideOffset}
    className={`z-50 outline-none ${className}`}
    {...props}
  />
));
PopoverPositioner.displayName = 'PopoverPositioner';

export const PopoverPopup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BasePopover.Popup>
>(({ className = '', ...props }, ref) => (
  <BasePopover.Popup
    ref={ref}
    className={`max-w-[calc(100vw-1.5rem)] rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-2.5 text-[var(--text-primary)] shadow-2xl outline-none data-[open]:opensolen-scale-in ${className}`}
    {...props}
  />
));
PopoverPopup.displayName = 'PopoverPopup';
