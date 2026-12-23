import React from 'react';
import { Slider as BaseSlider } from '@base-ui/react/slider';

export interface SliderProps
  extends Omit<React.ComponentPropsWithoutRef<typeof BaseSlider.Root>, 'children'> {
  'aria-label'?: string;
}

export const Slider = React.forwardRef<HTMLDivElement, SliderProps>(
  ({ className = '', 'aria-label': ariaLabel, ...props }, ref) => (
    <BaseSlider.Root
      ref={ref}
      className={`relative flex w-full touch-none select-none items-center py-2 ${className}`}
      {...props}
    >
      <BaseSlider.Control className="flex w-full items-center">
        <BaseSlider.Track className="relative h-1.5 w-full grow overflow-hidden rounded-full bg-[var(--bg-l3)] border border-[var(--border-subtle)]">
          <BaseSlider.Indicator className="h-full rounded-full bg-[var(--accent-fill)]" />
        </BaseSlider.Track>
        <BaseSlider.Thumb
          aria-label={ariaLabel}
          className="block h-4 w-4 rounded-full border-2 border-[var(--accent-fill)] bg-[var(--bg-l2)] shadow-sm transition-transform hover:scale-105 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--focus-ring)]"
        />
      </BaseSlider.Control>
    </BaseSlider.Root>
  )
);
Slider.displayName = 'Slider';
