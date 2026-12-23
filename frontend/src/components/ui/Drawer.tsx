import React from 'react';
import { Dialog as BaseDialog } from '@base-ui/react/dialog';

export const DrawerRoot = BaseDialog.Root;
export const DrawerTrigger = BaseDialog.Trigger;
export const DrawerPortal = BaseDialog.Portal;
export const DrawerClose = BaseDialog.Close;
export const DrawerTitle = BaseDialog.Title;
export const DrawerDescription = BaseDialog.Description;

export const DrawerBackdrop = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseDialog.Backdrop>
>(({ className = '', ...props }, ref) => (
  <BaseDialog.Backdrop
    ref={ref}
    className={`fixed inset-0 z-50 bg-black/55 backdrop-blur-sm data-[open]:opensolen-backdrop-in ${className}`}
    {...props}
  />
));
DrawerBackdrop.displayName = 'DrawerBackdrop';

export interface DrawerPopupProps
  extends React.ComponentPropsWithoutRef<typeof BaseDialog.Popup> {
  side?: 'end' | 'start';
}

export const DrawerPopup = React.forwardRef<HTMLDivElement, DrawerPopupProps>(
  ({ className = '', side = 'end', ...props }, ref) => {
    const positionClasses =
      side === 'start'
        ? 'inset-y-0 start-0 border-e'
        : 'inset-y-0 end-0 border-s data-[open]:opensolen-slide-in-right';

    return (
      <BaseDialog.Popup
        ref={ref}
        className={`fixed z-50 flex h-full w-full max-w-lg flex-col border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] shadow-2xl outline-none ${positionClasses} ${className}`}
        {...props}
      />
    );
  }
);
DrawerPopup.displayName = 'DrawerPopup';
