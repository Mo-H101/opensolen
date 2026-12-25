import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import { ChevronDown, ChevronRight, ExternalLink, FileText, Globe, PanelRightOpen } from 'lucide-react';
import { RagSourceCitation, WebSourceCitation } from '../api/opensolen';
import { handleExternalLinkClick } from '../utils/externalLinks';

interface SourceCitationsPillsProps {
  sources?: RagSourceCitation[];
  webSources?: WebSourceCitation[];
  isDark: boolean;
  onOpenInSideBrowser?: (url: string, title?: string) => void;
}

const MONOGRAM_PALETTE = [
  'bg-amber-600/20 text-amber-300 border-amber-500/30',
  'bg-emerald-600/20 text-emerald-300 border-emerald-500/30',
  'bg-sky-600/20 text-sky-300 border-sky-500/30',
  'bg-rose-600/20 text-rose-300 border-rose-500/30',
  'bg-violet-600/20 text-violet-300 border-violet-500/30',
  'bg-teal-600/20 text-teal-300 border-teal-500/30',
];

const MONOGRAM_PALETTE_LIGHT = [
  'bg-amber-100 text-amber-800 border-amber-200',
  'bg-emerald-100 text-emerald-800 border-emerald-200',
  'bg-sky-100 text-sky-800 border-sky-200',
  'bg-rose-100 text-rose-800 border-rose-200',
  'bg-violet-100 text-violet-800 border-violet-200',
  'bg-teal-100 text-teal-800 border-teal-200',
];

export function sanitizeExternalUrl(raw: string): string | null {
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

export function extractDomainLabel(rawUrl: string, fallbackDomain?: string): string {
  if (fallbackDomain && fallbackDomain.trim()) {
    return fallbackDomain.trim().replace(/^www\./i, '');
  }
  try {
    return new URL(rawUrl).hostname.replace(/^www\./i, '');
  } catch {
    return 'web';
  }
}

export function getDomainMonogramClass(domain: string, isDark: boolean): string {
  let hash = 0;
  for (let i = 0; i < domain.length; i += 1) {
    hash = (hash * 31 + domain.charCodeAt(i)) >>> 0;
  }
  const palette = isDark ? MONOGRAM_PALETTE : MONOGRAM_PALETTE_LIGHT;
  return palette[hash % palette.length];
}

function formatPages(pages: number[]): string {
  if (!pages || pages.length === 0) return '';
  if (pages.length === 1) return `p. ${pages[0]}`;
  return `p. ${pages.join(', ')}`;
}

export const SourceCitationsPills: React.FC<SourceCitationsPillsProps> = ({
  sources,
  webSources,
  isDark,
  onOpenInSideBrowser,
}) => {
  const [webExpanded, setWebExpanded] = useState(false);
  const [ragExpanded, setRagExpanded] = useState(false);
  const webPanelId = useId();
  const containerRef = useRef<HTMLDivElement | null>(null);

  const safeWebSources = useMemo(() => {
    if (!webSources || webSources.length === 0) return [];
    return webSources
      .map((src, idx) => {
        const safeUrl = sanitizeExternalUrl(src.url);
        if (!safeUrl) return null;
        const domain = extractDomainLabel(safeUrl, src.domain);
        return {
          ...src,
          index: src.index ?? idx + 1,
          url: safeUrl,
          domain,
        };
      })
      .filter((item): item is NonNullable<typeof item> => item !== null);
  }, [webSources]);

  const uniqueDomains = useMemo(() => {
    const seen = new Set<string>();
    const out: string[] = [];
    for (const s of safeWebSources) {
      const key = s.domain.toLowerCase();
      if (!seen.has(key)) {
        seen.add(key);
        out.push(s.domain);
      }
    }
    return out;
  }, [safeWebSources]);

  useEffect(() => {
    if (!webExpanded) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setWebExpanded(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [webExpanded]);

  const hasRag = Boolean(sources && sources.length > 0);
  const hasWeb = safeWebSources.length > 0;

  if (!hasRag && !hasWeb) return null;

  const previewDomains = uniqueDomains.slice(0, 2);
  const extraCount = Math.max(0, safeWebSources.length - previewDomains.length);

  return (
    <div ref={containerRef} className="mt-3 space-y-2">
      {hasWeb && (
        <div data-testid="web-sources-pill-container">
          <button
            type="button"
            data-testid="web-sources-pill-toggle"
            aria-expanded={webExpanded}
            aria-controls={webPanelId}
            onClick={() => setWebExpanded((prev) => !prev)}
            className="inline-flex items-center gap-2 max-w-full px-3 py-1.5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:border-[var(--border-interactive)] hover:bg-[var(--bg-l3)] text-[var(--text-primary)] text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)]"
          >
            {/* Stacked local domain monogram dots (zero external images) */}
            <span className="inline-flex items-center -space-x-1.5 rtl:space-x-reverse shrink-0" aria-hidden="true">
              {previewDomains.slice(0, 3).map((dom) => (
                <span
                  key={dom}
                  className={`inline-flex items-center justify-center w-5 h-5 rounded-full border text-[10px] font-bold uppercase ring-2 ring-[var(--bg-l2)] ${getDomainMonogramClass(dom, isDark)}`}
                >
                  {dom.charAt(0) || 'W'}
                </span>
              ))}
              {previewDomains.length === 0 && (
                <span className="inline-flex items-center justify-center w-5 h-5 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-l3)] text-[var(--text-secondary)]">
                  <Globe className="w-3 h-3" />
                </span>
              )}
            </span>

            <span className="truncate max-w-[240px] text-[var(--text-primary)]">
              {previewDomains.join(' · ')}
            </span>

            <span className="inline-flex items-center px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-[var(--bg-l3)] text-[var(--text-secondary)] border border-[var(--border-subtle)] shrink-0">
              {extraCount > 0
                ? `+${extraCount} ${extraCount === 1 ? 'source' : 'sources'}`
                : `${safeWebSources.length} ${safeWebSources.length === 1 ? 'source' : 'sources'}`}
            </span>

            {webExpanded ? (
              <ChevronDown className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0" />
            ) : (
              <ChevronRight className="w-3.5 h-3.5 text-[var(--text-muted)] shrink-0 rtl:-scale-x-100" />
            )}
          </button>

          {webExpanded && (
            <div
              id={webPanelId}
              data-testid="web-sources-panel"
              role="region"
              aria-label="Web sources"
              className="mt-2 rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] p-2.5 space-y-1.5 shadow-sm opensolen-fade-in"
            >
              <div className="flex items-center justify-between px-1.5 pb-1 border-b border-[var(--border-subtle)]">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
                  Sources ({safeWebSources.length})
                </span>
                <span className="text-[10px] text-[var(--text-muted)]">
                  Press Esc to close
                </span>
              </div>
              <ul className="space-y-1.5 max-h-64 overflow-y-auto opensolen-scrollbar">
                {safeWebSources.map((src) => (
                  <li key={`${src.index}-${src.url}`} className="flex items-start gap-1">
                    <a
                      href={src.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      onClick={(e) => handleExternalLinkClick(e, src.url)}
                      className="group/src flex-1 min-w-0 flex items-start gap-2.5 p-2 rounded-xl border border-transparent hover:border-[var(--border-subtle)] hover:bg-[var(--bg-l3)] transition-colors text-start"
                    >
                      <span
                        aria-hidden="true"
                        className={`mt-0.5 inline-flex items-center justify-center w-6 h-6 rounded-full border text-[11px] font-bold uppercase shrink-0 ${getDomainMonogramClass(src.domain, isDark)}`}
                      >
                        {src.domain.charAt(0) || 'W'}
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <span className="text-xs font-semibold text-[var(--text-primary)] group-hover/src:text-[var(--accent-text)] truncate">
                            {src.title}
                          </span>
                          <ExternalLink className="w-3 h-3 text-[var(--text-muted)] shrink-0 rtl:-scale-x-100" />
                        </div>
                        <div className="text-[11px] text-[var(--text-muted)] truncate">
                          {src.domain}
                        </div>
                        {src.snippet && (
                          <p className="mt-0.5 text-[11px] leading-snug text-[var(--text-secondary)] line-clamp-2">
                            {src.snippet}
                          </p>
                        )}
                      </div>
                    </a>
                    {onOpenInSideBrowser && (
                      <button
                        type="button"
                        data-testid="open-in-side-browser-btn"
                        aria-label="Open in side browser"
                        title="Open in side browser"
                        onClick={() => onOpenInSideBrowser(src.url, src.title)}
                        className="mt-1.5 p-1.5 rounded-lg text-[var(--text-muted)] hover:text-[var(--accent-text)] hover:bg-[var(--bg-l3)] transition-colors shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)]"
                      >
                        <PanelRightOpen className="w-3.5 h-3.5 rtl:-scale-x-100" aria-hidden="true" />
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}

      {hasRag && sources && (
        <div>
          <button
            type="button"
            aria-expanded={ragExpanded}
            onClick={() => setRagExpanded((prev) => !prev)}
            className="inline-flex items-center gap-1.5 text-[11px] font-medium px-2.5 py-1 rounded-full border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:border-[var(--border-interactive)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] transition-colors"
          >
            <FileText className="w-3 h-3 text-[var(--accent-text)]" />
            <span>
              {sources.length === 1
                ? '1 document source'
                : `${sources.length} document sources`}
            </span>
            {ragExpanded ? (
              <ChevronDown className="w-3 h-3 opacity-70" />
            ) : (
              <ChevronRight className="w-3 h-3 opacity-70 rtl:-scale-x-100" />
            )}
          </button>

          {ragExpanded && (
            <div className="mt-2 flex flex-wrap gap-1.5 animate-fadeIn">
              {sources.map((src) => {
                const pageLabel = formatPages(src.pages);
                return (
                  <span
                    key={src.source_id}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-[11px] border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)]"
                    title={`${src.display_name} (${src.chunks} chunk${src.chunks === 1 ? '' : 's'} retrieved)`}
                  >
                    <FileText className="w-3 h-3 text-[var(--accent-text)] shrink-0" />
                    <span className="font-medium max-w-[200px] truncate">
                      {src.display_name}
                    </span>
                    {pageLabel && (
                      <span className="text-[var(--text-muted)]">· {pageLabel}</span>
                    )}
                  </span>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
