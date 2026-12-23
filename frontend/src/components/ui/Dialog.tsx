import React from 'react';
import { Dialog as BaseDialog } from '@base-ui/react/dialog';

export const DialogRoot = BaseDialog.Root;
export const DialogTrigger = BaseDialog.Trigger;
export const DialogPortal = BaseDialog.Portal;
export const DialogClose = BaseDialog.Close;

export const DialogBackdrop = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseDialog.Backdrop>
>(({ className = '', ...props }, ref) => (
  <BaseDialog.Backdrop
    ref={ref}
    className={`fixed inset-0 z-50 bg-black/65 backdrop-blur-sm data-[open]:opensolen-backdrop-in ${className}`}
    {...props}
  />
));
DialogBackdrop.displayName = 'DialogBackdrop';

export const DialogPopup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseDialog.Popup>
>(({ className = '', ...props }, ref) => (
  <BaseDialog.Popup
    ref={ref}
    className={`fixed start-1/2 top-1/2 z-50 w-[calc(100vw-2rem)] max-w-2xl -translate-x-1/2 rtl:translate-x-1/2 -translate-y-1/2 overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] shadow-2xl outline-none data-[open]:opensolen-scale-in ${className}`}
    {...props}
  />
));
DialogPopup.displayName = 'DialogPopup';

export const DialogTitle = React.forwardRef<
  HTMLHeadingElement,
  React.ComponentPropsWithoutRef<typeof BaseDialog.Title>
>(({ className = '', ...props }, ref) => (
  <BaseDialog.Title
    ref={ref}
    className={`text-sm font-semibold tracking-tight text-[var(--text-primary)] ${className}`}
    {...props}
  />
));
DialogTitle.displayName = 'DialogTitle';

export const DialogDescription = React.forwardRef<
  HTMLParagraphElement,
  React.ComponentPropsWithoutRef<typeof BaseDialog.Description>
>(({ className = '', ...props }, ref) => (
  <BaseDialog.Description
    ref={ref}
    className={`text-xs text-[var(--text-secondary)] ${className}`}
    {...props}
  />
));
DialogDescription.displayName = 'DialogDescription';
