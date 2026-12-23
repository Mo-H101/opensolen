import React from 'react';
import { Combobox as BaseCombobox } from '@base-ui/react/combobox';

export const ComboboxRoot = BaseCombobox.Root;
export const ComboboxTrigger = BaseCombobox.Trigger;
export const ComboboxPortal = BaseCombobox.Portal;
export const ComboboxValue = BaseCombobox.Value;
export const ComboboxIcon = BaseCombobox.Icon;
export const ComboboxClear = BaseCombobox.Clear;
export const ComboboxGroup = BaseCombobox.Group;
export const ComboboxCollection = BaseCombobox.Collection;
export const ComboboxItemIndicator = BaseCombobox.ItemIndicator;

export const ComboboxInput = React.forwardRef<
  HTMLInputElement,
  React.ComponentPropsWithoutRef<typeof BaseCombobox.Input>
>(({ className = '', ...props }, ref) => (
  <BaseCombobox.Input
    ref={ref}
    className={`w-full bg-transparent text-xs text-[var(--text-primary)] placeholder:text-[var(--text-muted)] outline-none ${className}`}
    {...props}
  />
));
ComboboxInput.displayName = 'ComboboxInput';

export const ComboboxPositioner = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseCombobox.Positioner>
>(({ className = '', sideOffset = 8, ...props }, ref) => (
  <BaseCombobox.Positioner
    ref={ref}
    sideOffset={sideOffset}
    className={`z-50 outline-none ${className}`}
    {...props}
  />
));
ComboboxPositioner.displayName = 'ComboboxPositioner';

export const ComboboxPopup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseCombobox.Popup>
>(({ className = '', ...props }, ref) => (
  <BaseCombobox.Popup
    ref={ref}
    className={`w-80 sm:w-96 max-w-[calc(100vw-1.5rem)] overflow-hidden rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] shadow-2xl outline-none data-[open]:opensolen-scale-in ${className}`}
    {...props}
  />
));
ComboboxPopup.displayName = 'ComboboxPopup';

export const ComboboxList = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseCombobox.List>
>(({ className = '', ...props }, ref) => (
  <BaseCombobox.List
    ref={ref}
    className={`max-h-80 overflow-y-auto opensolen-scrollbar p-1.5 space-y-0.5 ${className}`}
    {...props}
  />
));
ComboboxList.displayName = 'ComboboxList';

export const ComboboxGroupLabel = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseCombobox.GroupLabel>
>(({ className = '', ...props }, ref) => (
  <BaseCombobox.GroupLabel
    ref={ref}
    className={`px-2.5 pt-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)] ${className}`}
    {...props}
  />
));
ComboboxGroupLabel.displayName = 'ComboboxGroupLabel';

export const ComboboxItem = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseCombobox.Item>
>(({ className = '', ...props }, ref) => (
  <BaseCombobox.Item
    ref={ref}
    className={`flex w-full cursor-pointer select-none items-start gap-2.5 rounded-xl px-2.5 py-2 text-start text-xs text-[var(--text-primary)] outline-none transition-colors data-[highlighted]:bg-[var(--bg-l3)] data-[selected]:bg-[var(--accent-tint)] ${className}`}
    {...props}
  />
));
ComboboxItem.displayName = 'ComboboxItem';

export const ComboboxEmpty = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseCombobox.Empty>
>(({ className = '', ...props }, ref) => (
  <BaseCombobox.Empty
    ref={ref}
    className={`px-3 py-6 text-center text-xs text-[var(--text-muted)] empty:hidden ${className}`}
    {...props}
  />
));
ComboboxEmpty.displayName = 'ComboboxEmpty';
