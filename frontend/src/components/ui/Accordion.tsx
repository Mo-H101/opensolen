import React from 'react';
import { Accordion as BaseAccordion } from '@base-ui/react/accordion';

/**
 * Base UI Accordion wrapper.
 * Note: Base UI v1.x Accordion takes array `value` / `defaultValue` (`string[]`)
 * even in single-open mode (`multiple={false}`).
 */
export const AccordionRoot = BaseAccordion.Root;

export const AccordionItem = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseAccordion.Item>
>(({ className = '', ...props }, ref) => (
  <BaseAccordion.Item
    ref={ref}
    className={`rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] overflow-hidden transition-colors ${className}`}
    {...props}
  />
));
AccordionItem.displayName = 'AccordionItem';

export const AccordionHeader = React.forwardRef<
  HTMLHeadingElement,
  React.ComponentPropsWithoutRef<typeof BaseAccordion.Header>
>(({ className = '', ...props }, ref) => (
  <BaseAccordion.Header ref={ref} className={`m-0 ${className}`} {...props} />
));
AccordionHeader.displayName = 'AccordionHeader';

export const AccordionTrigger = React.forwardRef<
  HTMLButtonElement,
  React.ComponentPropsWithoutRef<typeof BaseAccordion.Trigger>
>(({ className = '', ...props }, ref) => (
  <BaseAccordion.Trigger
    ref={ref}
    className={`group flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-start text-xs font-medium text-[var(--text-primary)] hover:bg-[var(--bg-l3)] focus-visible:outline-2 focus-visible:outline-[var(--focus-ring)] transition-colors ${className}`}
    {...props}
  />
));
AccordionTrigger.displayName = 'AccordionTrigger';

export const AccordionPanel = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseAccordion.Panel>
>(({ className = '', ...props }, ref) => (
  <BaseAccordion.Panel
    ref={ref}
    className={`overflow-hidden border-t border-[var(--border-subtle)] px-3.5 py-2.5 text-xs text-[var(--text-secondary)] ${className}`}
    {...props}
  />
));
AccordionPanel.displayName = 'AccordionPanel';
