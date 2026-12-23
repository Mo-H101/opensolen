import React from 'react';
import { Tooltip as BaseTooltip } from '@base-ui/react/tooltip';

export const DEFAULT_TOOLTIP_DELAY_MS = 250;

export const TooltipProvider: React.FC<
  React.ComponentPropsWithoutRef<typeof BaseTooltip.Provider>
> = ({ delay = DEFAULT_TOOLTIP_DELAY_MS, ...props }) => (
  <BaseTooltip.Provider delay={delay} {...props} />
);

export const TooltipRoot = BaseTooltip.Root;
export const TooltipTrigger = BaseTooltip.Trigger;
export const TooltipPortal = BaseTooltip.Portal;

export const TooltipPositioner = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseTooltip.Positioner>
>(({ className = '', sideOffset = 6, ...props }, ref) => (
  <BaseTooltip.Positioner
    ref={ref}
    sideOffset={sideOffset}
    className={`z-50 outline-none ${className}`}
    {...props}
  />
));
TooltipPositioner.displayName = 'TooltipPositioner';

export const TooltipPopup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseTooltip.Popup>
>(({ className = '', ...props }, ref) => (
  <BaseTooltip.Popup
    ref={ref}
    className={`rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l3)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-primary)] shadow-lg outline-none data-[open]:opensolen-fade-in ${className}`}
    {...props}
  />
));
TooltipPopup.displayName = 'TooltipPopup';

export interface TooltipProps {
  content: React.ReactNode;
  children: React.ReactElement;
  delay?: number;
  side?: React.ComponentPropsWithoutRef<typeof BaseTooltip.Positioner>['side'];
}

export const Tooltip: React.FC<TooltipProps> = ({
  content,
  children,
  delay = DEFAULT_TOOLTIP_DELAY_MS,
  side = 'top',
}) => (
  <BaseTooltip.Root>
    <BaseTooltip.Trigger delay={delay} render={children} />
    <BaseTooltip.Portal>
      <TooltipPositioner side={side}>
        <TooltipPopup>{content}</TooltipPopup>
      </TooltipPositioner>
    </BaseTooltip.Portal>
  </BaseTooltip.Root>
);
