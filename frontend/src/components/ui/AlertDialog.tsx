import React from 'react';
import { AlertDialog as BaseAlertDialog } from '@base-ui/react/alert-dialog';

export const AlertDialogRoot = BaseAlertDialog.Root;
export const AlertDialogTrigger = BaseAlertDialog.Trigger;
export const AlertDialogPortal = BaseAlertDialog.Portal;
export const AlertDialogClose = BaseAlertDialog.Close;

export const AlertDialogBackdrop = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseAlertDialog.Backdrop>
>(({ className = '', ...props }, ref) => (
  <BaseAlertDialog.Backdrop
    ref={ref}
    className={`fixed inset-0 z-50 bg-black/65 backdrop-blur-sm data-[open]:opensolen-backdrop-in ${className}`}
    {...props}
  />
));
AlertDialogBackdrop.displayName = 'AlertDialogBackdrop';

export const AlertDialogPopup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseAlertDialog.Popup>
>(({ className = '', ...props }, ref) => (
  <BaseAlertDialog.Popup
    ref={ref}
    className={`fixed start-1/2 top-1/2 z-50 w-[calc(100vw-2rem)] max-w-md -translate-x-1/2 rtl:translate-x-1/2 -translate-y-1/2 overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-5 text-[var(--text-primary)] shadow-2xl outline-none data-[open]:opensolen-scale-in ${className}`}
    {...props}
  />
));
AlertDialogPopup.displayName = 'AlertDialogPopup';

export const AlertDialogTitle = React.forwardRef<
  HTMLHeadingElement,
  React.ComponentPropsWithoutRef<typeof BaseAlertDialog.Title>
>(({ className = '', ...props }, ref) => (
  <BaseAlertDialog.Title
    ref={ref}
    className={`text-sm font-semibold tracking-tight text-[var(--text-primary)] ${className}`}
    {...props}
  />
));
AlertDialogTitle.displayName = 'AlertDialogTitle';

export const AlertDialogDescription = React.forwardRef<
  HTMLParagraphElement,
  React.ComponentPropsWithoutRef<typeof BaseAlertDialog.Description>
>(({ className = '', ...props }, ref) => (
  <BaseAlertDialog.Description
    ref={ref}
    className={`mt-1.5 text-xs leading-relaxed text-[var(--text-secondary)] ${className}`}
    {...props}
  />
));
AlertDialogDescription.displayName = 'AlertDialogDescription';
