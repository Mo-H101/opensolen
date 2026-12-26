import React, { useState } from 'react';
import {
  CheckCircle2,
  ChevronRight,
  ExternalLink,
  Globe,
  Loader2,
  Search,
  Sparkles,
} from 'lucide-react';
import { ResearchProgressEvent } from '../api/opensolen';
import { handleExternalLinkClick } from '../utils/externalLinks';
import {
  CollapsiblePanel,
  CollapsibleRoot,
  CollapsibleTrigger,
} from './ui/Collapsible';

interface ResearchProgressCardProps {
  progress?: ResearchProgressEvent | null;
  isDark: boolean;
}

function sanitizeHref(raw: string): string | null {
  try {
    const parsed = new URL(raw);
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.href;
    }
    return null;
  } catch {
    return null;
  }
}

export const ResearchProgressCard: React.FC<ResearchProgressCardProps> = ({
  progress,
}) => {
  const [open, setOpen] = useState(true);

  if (!progress) return null;

  const isComplete = progress.stage === 'complete';

  return (
    <CollapsibleRoot
      open={open}
      onOpenChange={setOpen}
      className="mb-3 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] overflow-hidden transition-colors opensolen-fade-in"
    >
      <CollapsibleTrigger className="justify-between px-3.5 py-2.5 text-start text-[var(--text-primary)] hover:bg-[var(--bg-l3)]">
        <div className="flex items-center gap-2 min-w-0">
          {isComplete ? (
            <CheckCircle2 className="w-4 h-4 text-[var(--success)] shrink-0" />
          ) : (
            <Loader2 className="w-4 h-4 text-[var(--accent-text)] animate-spin shrink-0" />
          )}
          <span className="text-xs font-semibold tracking-tight">Deep Research</span>
          <span className="text-[11px] truncate text-[var(--text-secondary)]">
            {progress.message}
          </span>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {progress.source_count > 0 && (
            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium border border-[var(--border-subtle)] bg-[var(--accent-tint)] text-[var(--accent-text)]">
              <Globe className="w-2.5 h-2.5" />
              <span>{progress.source_count} sources</span>
            </span>
          )}
          <ChevronRight className="w-3.5 h-3.5 text-[var(--text-muted)] transition-transform duration-200 rtl:-scale-x-100 group-data-[panel-open]:rotate-90 rtl:group-data-[panel-open]:-rotate-90" />
        </div>
      </CollapsibleTrigger>

      <CollapsiblePanel className="px-3.5 pb-3 pt-2 space-y-2.5 border-t border-[var(--border-subtle)]">
        {progress.queries.length > 0 && (
          <div>
            <div className="flex items-center gap-1 text-[10px] uppercase tracking-wider font-semibold mb-1.5 text-[var(--text-muted)]">
              <Search className="w-2.5 h-2.5" />
              <span>Planned Queries ({progress.queries.length})</span>
            </div>
            <div className="flex flex-wrap gap-1.5">
              {progress.queries.map((q, i) => (
                <span
                  key={`${q}-${i}`}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-[11px] border border-[var(--border-subtle)] bg-[var(--bg-l3)] text-[var(--text-primary)]"
                >
                  <Sparkles className="w-2.5 h-2.5 text-[var(--accent-text)] shrink-0" />
                  <span className="truncate max-w-[260px]">{q}</span>
                </span>
              ))}
            </div>
          </div>
        )}

        {progress.sources.length > 0 && (
          <div>
            <div className="text-[10px] uppercase tracking-wider font-semibold mb-1.5 text-[var(--text-muted)]">
              Verified Sources
            </div>
            <ul className="space-y-1 max-h-40 overflow-y-auto opensolen-scrollbar">
              {progress.sources.map((src) => {
                const safeUrl = sanitizeHref(src.url);
                if (!safeUrl) return null;
                const domain = (() => {
                  try {
                    return new URL(safeUrl).hostname.replace(/^www\./i, '');
                  } catch {
                    return '';
                  }
                })();
                const showDomain = Boolean(
                  domain && !String(src.title || '').toLowerCase().includes(domain.toLowerCase())
                );
                return (
                  <li
                    key={`${src.index}-${safeUrl}`}
                    className="text-[11px] flex items-center gap-1.5"
                  >
                    <span className="font-mono text-[10px] px-1 rounded bg-[var(--accent-tint)] text-[var(--accent-text)]">
                      [{src.index}]
                    </span>
                    <a
                      href={safeUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      onClick={(e) => handleExternalLinkClick(e, safeUrl)}
                      className="inline-flex items-center gap-1 truncate hover:underline text-[var(--text-primary)] hover:text-[var(--accent-text)]"
                    >
                      <span className="truncate max-w-[300px]">{src.title}</span>
                      {showDomain && (
                        <span className="text-[10px] text-[var(--text-muted)] shrink-0">
                          ({domain})
                        </span>
                      )}
                      <ExternalLink className="w-2.5 h-2.5 shrink-0 text-[var(--text-muted)] rtl:-scale-x-100" />
                    </a>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </CollapsiblePanel>
    </CollapsibleRoot>
  );
};
