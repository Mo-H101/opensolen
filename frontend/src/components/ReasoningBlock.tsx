import React, { useEffect, useRef, useState } from 'react';
import { Brain, ChevronRight } from 'lucide-react';
import {
  CollapsiblePanel,
  CollapsibleRoot,
  CollapsibleTrigger,
} from './ui/Collapsible';

interface ReasoningBlockProps {
  reasoning?: string | null;
  isDark: boolean;
  isStreaming?: boolean;
  hasFinalAnswer?: boolean;
}

export const ReasoningBlock: React.FC<ReasoningBlockProps> = ({
  reasoning,
  isStreaming = false,
  hasFinalAnswer = false,
}) => {
  const [open, setOpen] = useState(false);
  const [elapsedSeconds, setElapsedSeconds] = useState<number>(0);
  const startTimeRef = useRef<number | null>(null);
  const userToggledRef = useRef(false);

  const isActivelyThinking = Boolean(isStreaming && reasoning && !hasFinalAnswer);

  // Track thinking duration while actively reasoning (keep collapsed by default so raw CoT stays hidden)
  useEffect(() => {
    if (isActivelyThinking) {
      if (startTimeRef.current === null) {
        startTimeRef.current = Date.now();
      }
      const interval = window.setInterval(() => {
        if (startTimeRef.current !== null) {
          setElapsedSeconds(Math.max(1, Math.round((Date.now() - startTimeRef.current) / 1000)));
        }
      }, 500);
      return () => window.clearInterval(interval);
    }

    if (startTimeRef.current !== null) {
      setElapsedSeconds(Math.max(1, Math.round((Date.now() - startTimeRef.current) / 1000)));
      startTimeRef.current = null;
    }
  }, [isActivelyThinking]);

  // Auto-collapse once the final answer completes (unless user manually toggled after completion)
  useEffect(() => {
    if (!isStreaming && hasFinalAnswer && !userToggledRef.current) {
      setOpen(false);
    }
  }, [isStreaming, hasFinalAnswer]);

  if (!reasoning) return null;

  const label = isActivelyThinking
    ? elapsedSeconds > 0
      ? `Thinking… ${elapsedSeconds}s`
      : 'Thinking…'
    : elapsedSeconds > 0
    ? `Thought for ${elapsedSeconds}s`
    : 'Reasoning trace';

  return (
    <CollapsibleRoot
      open={open}
      onOpenChange={(next) => {
        userToggledRef.current = true;
        setOpen(next);
      }}
      className="mb-3 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] overflow-hidden transition-colors"
    >
      <CollapsibleTrigger className="px-3.5 py-2 text-xs text-[var(--text-secondary)]">
        <Brain
          className={`w-3.5 h-3.5 text-[var(--accent-text)] shrink-0 ${
            isActivelyThinking ? 'animate-pulse' : ''
          }`}
        />
        <span className={isActivelyThinking ? 'opensolen-shimmer-text' : ''}>{label}</span>
        <ChevronRight className="w-3.5 h-3.5 ms-auto transition-transform duration-200 rtl:-scale-x-100 group-data-[panel-open]:rotate-90 rtl:group-data-[panel-open]:-rotate-90" />
      </CollapsibleTrigger>
      <CollapsiblePanel className="px-3.5 pb-3 pt-1.5 text-xs text-[var(--text-secondary)] leading-relaxed border-t border-[var(--border-subtle)] whitespace-pre-wrap">
        {reasoning}
      </CollapsiblePanel>
    </CollapsibleRoot>
  );
};
