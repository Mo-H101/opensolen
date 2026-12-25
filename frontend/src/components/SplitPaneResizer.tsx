import React, { useCallback, useEffect, useRef } from 'react';

export const RIGHT_PANE_WIDTH_STORAGE_KEY = 'opensolen.right_pane_width';
export const RIGHT_PANE_MIN_PCT = 30;
export const RIGHT_PANE_MAX_PCT = 72;
export const RIGHT_PANE_DEFAULT_PCT = 48;

export function clampRightPaneWidth(value: number): number {
  if (!Number.isFinite(value)) return RIGHT_PANE_DEFAULT_PCT;
  return Math.max(RIGHT_PANE_MIN_PCT, Math.min(RIGHT_PANE_MAX_PCT, Math.round(value)));
}

export function loadStoredRightPaneWidth(): number {
  try {
    const raw = window.localStorage.getItem(RIGHT_PANE_WIDTH_STORAGE_KEY);
    if (!raw) return RIGHT_PANE_DEFAULT_PCT;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? clampRightPaneWidth(parsed) : RIGHT_PANE_DEFAULT_PCT;
  } catch {
    return RIGHT_PANE_DEFAULT_PCT;
  }
}

export function saveStoredRightPaneWidth(widthPct: number): void {
  try {
    window.localStorage.setItem(
      RIGHT_PANE_WIDTH_STORAGE_KEY,
      String(clampRightPaneWidth(widthPct))
    );
  } catch {
    // Ignore storage quota errors
  }
}

interface SplitPaneResizerProps {
  widthPct: number;
  onChangeWidthPct: (nextWidthPct: number) => void;
  onDraggingChange?: (dragging: boolean) => void;
  onDragStateChange?: (dragging: boolean) => void;
  containerRef: React.RefObject<HTMLElement | null>;
  ariaLabel?: string;
}

export const SplitPaneResizer: React.FC<SplitPaneResizerProps> = ({
  widthPct,
  onChangeWidthPct,
  onDraggingChange,
  onDragStateChange,
  containerRef,
  ariaLabel = 'Resize side panel',
}) => {
  const draggingRef = useRef(false);
  const activePointerIdRef = useRef<number | null>(null);

  const computeWidthFromClientX = useCallback(
    (clientX: number): number => {
      const container = containerRef.current;
      const rect = container?.getBoundingClientRect();
      const totalWidth = rect && rect.width > 0 ? rect.width : window.innerWidth || 1280;
      const leftEdge = rect && rect.width > 0 ? rect.left : 0;
      const rightEdge = rect && rect.width > 0 ? rect.right : totalWidth;
      const isRtl =
        typeof document !== 'undefined' &&
        (document.documentElement.dir === 'rtl' ||
          (container ? window.getComputedStyle(container).direction === 'rtl' : false));
      const rawPct = isRtl
        ? ((clientX - leftEdge) / totalWidth) * 100
        : ((rightEdge - clientX) / totalWidth) * 100;
      return clampRightPaneWidth(rawPct);
    },
    [containerRef]
  );

  const stopDragging = useCallback(() => {
    if (!draggingRef.current) return;
    draggingRef.current = false;
    activePointerIdRef.current = null;
    onDraggingChange?.(false);
    onDragStateChange?.(false);
  }, [onDraggingChange, onDragStateChange]);

  useEffect(() => {
    const handleWindowPointerMove = (e: PointerEvent) => {
      if (!draggingRef.current) return;
      onChangeWidthPct(computeWidthFromClientX(e.clientX));
    };
    const handleWindowMouseMove = (e: MouseEvent) => {
      if (!draggingRef.current) return;
      onChangeWidthPct(computeWidthFromClientX(e.clientX));
    };
    const handleWindowUp = () => {
      stopDragging();
    };
    window.addEventListener('pointermove', handleWindowPointerMove);
    window.addEventListener('pointerup', handleWindowUp);
    window.addEventListener('pointercancel', handleWindowUp);
    window.addEventListener('mousemove', handleWindowMouseMove);
    window.addEventListener('mouseup', handleWindowUp);
    window.addEventListener('blur', handleWindowUp);
    return () => {
      window.removeEventListener('pointermove', handleWindowPointerMove);
      window.removeEventListener('pointerup', handleWindowUp);
      window.removeEventListener('pointercancel', handleWindowUp);
      window.removeEventListener('mousemove', handleWindowMouseMove);
      window.removeEventListener('mouseup', handleWindowUp);
      window.removeEventListener('blur', handleWindowUp);
    };
  }, [computeWidthFromClientX, onChangeWidthPct, stopDragging]);

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    draggingRef.current = true;
    activePointerIdRef.current = e.pointerId;
    onDraggingChange?.(true);
    onDragStateChange?.(true);
    try {
      e.currentTarget.setPointerCapture?.(e.pointerId);
    } catch {
      // Ignore environments without pointer capture support
    }
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!draggingRef.current) return;
    if (activePointerIdRef.current !== null && e.pointerId !== activePointerIdRef.current) return;
    onChangeWidthPct(computeWidthFromClientX(e.clientX));
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!draggingRef.current) return;
    try {
      if (e.currentTarget.hasPointerCapture?.(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
    } catch {
      // Ignore environments without pointer capture support
    }
    stopDragging();
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    const isRtl = typeof document !== 'undefined' && document.documentElement.dir === 'rtl';
    if (e.key === 'ArrowLeft') {
      e.preventDefault();
      onChangeWidthPct(clampRightPaneWidth(widthPct + (isRtl ? -4 : 4)));
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      onChangeWidthPct(clampRightPaneWidth(widthPct + (isRtl ? 4 : -4)));
    } else if (e.key === 'Home') {
      e.preventDefault();
      onChangeWidthPct(RIGHT_PANE_DEFAULT_PCT);
    }
  };

  return (
    /* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- WAI-ARIA 1.2 interactive window splitter */
    <div
      role="separator"
      tabIndex={0}
      data-testid="right-pane-resizer"
      aria-orientation="vertical"
      aria-label={ariaLabel}
      aria-valuemin={RIGHT_PANE_MIN_PCT}
      aria-valuemax={RIGHT_PANE_MAX_PCT}
      aria-valuenow={widthPct}
      title="Drag or use Left/Right arrows to resize (double-click to reset)"
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
      onDoubleClick={() => onChangeWidthPct(RIGHT_PANE_DEFAULT_PCT)}
      onKeyDown={handleKeyDown}
      className="hidden lg:flex w-2 -mx-0.5 z-20 cursor-col-resize items-center justify-center group hover:bg-[var(--accent-tint)] focus-visible:outline-none focus-visible:bg-[var(--accent-tint)] transition-colors shrink-0 select-none touch-none"
    >
      <span
        aria-hidden="true"
        className="w-0.5 h-10 rounded-full bg-[var(--border-interactive)] opacity-60 group-hover:opacity-100 group-hover:bg-[var(--accent-fill)] group-focus-visible:opacity-100 group-focus-visible:bg-[var(--focus-ring)] transition-all"
      />
    </div>
  );
};

export default SplitPaneResizer;
