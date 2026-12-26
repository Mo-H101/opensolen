import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  BookMarked,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  ExternalLink,
  FileCode2,
  FileText,
  ListTree,
  Loader2,
  PanelRightOpen,
  Plus,
  X,
} from 'lucide-react';
import {
  NotebookSummary,
  ResearchReport,
  WebSourceCitation,
  exportResearchReport,
} from '../api/opensolen';
import { exportHtmlToDesktopPdf, openDesktopExportedFile } from '../api/desktopIpc';
import { copyTextToClipboard } from '../utils/clipboard';
import { handleExternalLinkClick } from '../utils/externalLinks';
import { MarkdownMessage, slugifyHeading } from './MarkdownMessage';
import {
  extractDomainLabel,
  getDomainMonogramClass,
  sanitizeExternalUrl,
} from './SourceCitationsPills';
import { showAppToast } from './ui/Toast';

interface ResearchReportPaneProps {
  report: ResearchReport;
  isDark: boolean;
  onClose: () => void;
  notebooks?: NotebookSummary[];
  onSaveResearchToNotebook?: (payload: {
    title: string;
    content: string;
    notebook_id?: number | null;
    new_notebook_name?: string | null;
  }) => Promise<void>;
  onOpenInSideBrowser?: (url: string, title?: string) => void;
  embeddedInSplit?: boolean;
}


function triggerBrowserFileDownload(content: string, filename: string, mimeType: string): void {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  window.setTimeout(() => URL.revokeObjectURL(url), 1500);
}

export const ResearchReportPane: React.FC<ResearchReportPaneProps> = ({
  report,
  isDark,
  onClose,
  notebooks = [],
  onSaveResearchToNotebook,
  onOpenInSideBrowser,
  embeddedInSplit = false,
}) => {
  const [tocOpen, setTocOpen] = useState(false);
  const [activeHeadingId, setActiveHeadingId] = useState<string>('');
  const [exportOpen, setExportOpen] = useState(false);
  const [showNotebookPicker, setShowNotebookPicker] = useState(false);
  const [newNotebookName, setNewNotebookName] = useState('');
  const [savingToNotebook, setSavingToNotebook] = useState(false);
  const [downloadState, setDownloadState] = useState<'idle' | 'downloading' | 'downloaded'>('idle');
  const [downloadLabel, setDownloadLabel] = useState<string>('');
  const [usedOpen, setUsedOpen] = useState(true);
  const [browsedOpen, setBrowsedOpen] = useState(false);

  const bodyRef = useRef<HTMLDivElement | null>(null);
  const resetTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (resetTimerRef.current) window.clearTimeout(resetTimerRef.current);
    };
  }, []);

  // Derive headings from report.headings or parse from markdown if absent
  const headings = useMemo(() => {
    if (report.headings && report.headings.length > 0) return report.headings;
    const out: Array<{ id: string; level: number; text: string }> = [];
    const seen = new Map<string, number>();
    const re = /^(#{2,3})\s+(.+?)\s*#*$/gm;
    let m: RegExpExecArray | null;
    while ((m = re.exec(report.markdown || '')) !== null) {
      const level = m[1].length;
      const text = m[2].replace(/[*_`~]/g, '').trim();
      if (!text) continue;
      const base = slugifyHeading(text);
      const count = (seen.get(base) || 0) + 1;
      seen.set(base, count);
      out.push({ id: count === 1 ? base : `${base}-${count}`, level, text });
    }
    return out;
  }, [report.headings, report.markdown]);

  // Attach deterministic IDs to rendered H2/H3 elements inside bodyRef & track active heading on scroll
  useEffect(() => {
    const container = bodyRef.current;
    if (!container) return;
    const headingEls = Array.from(container.querySelectorAll<HTMLElement>('h2, h3'));
    const seen = new Map<string, number>();
    headingEls.forEach((el) => {
      const txt = (el.textContent || '').trim();
      if (!txt) return;
      const base = slugifyHeading(txt);
      const count = (seen.get(base) || 0) + 1;
      seen.set(base, count);
      el.id = count === 1 ? base : `${base}-${count}`;
      el.style.scrollMarginTop = '16px';
    });
    if (headingEls.length > 0) {
      setActiveHeadingId((prev) => prev || headingEls[0].id);
    }

    const updateActiveHeading = () => {
      const containerTop = container.getBoundingClientRect().top;
      let currentId = headingEls[0]?.id || '';
      for (const el of headingEls) {
        const offset = el.getBoundingClientRect().top - containerTop;
        if (offset <= 80) {
          currentId = el.id;
        } else {
          break;
        }
      }
      if (currentId) {
        setActiveHeadingId(currentId);
      }
    };

    container.addEventListener('scroll', updateActiveHeading, { passive: true });
    return () => {
      container.removeEventListener('scroll', updateActiveHeading);
    };
  }, [report.markdown]);

  const handleJumpToHeading = (headingId: string) => {
    setTocOpen(false);
    setActiveHeadingId(headingId);
    const container = bodyRef.current;
    if (!container) return;
    const safeSelector = `#${typeof CSS !== 'undefined' && typeof CSS.escape === 'function' ? CSS.escape(headingId) : headingId.replace(/[^a-zA-Z0-9_-]/g, '\\$&')}`;
    const target =
      container.querySelector<HTMLElement>(safeSelector) ||
      Array.from(container.querySelectorAll<HTMLElement>('h2, h3')).find(
        (el) => el.id === headingId || slugifyHeading(el.textContent || '') === headingId
      );
    if (target && typeof target.scrollIntoView === 'function') {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  const setTransientDownloaded = (label: string) => {
    setDownloadState('downloaded');
    setDownloadLabel(label);
    if (resetTimerRef.current) window.clearTimeout(resetTimerRef.current);
    resetTimerRef.current = window.setTimeout(() => {
      setDownloadState('idle');
      setDownloadLabel('');
    }, 2400);
  };

  const handleExportFormat = async (fmt: 'md' | 'pdf' | 'txt') => {
    setExportOpen(false);
    setDownloadState('downloading');
    setDownloadLabel(`Downloading ${fmt.toUpperCase()}…`);
    try {
      if (fmt === 'pdf') {
        const { content, filename } = await exportResearchReport({
          title: report.title,
          markdown: report.markdown,
          used_sources: report.used_sources,
          browsed_sources: report.browsed_sources,
          completed_at: report.completed_at,
          budget: report.budget,
          format: 'html',
          pdf_mode: true,
        });
        const res = await exportHtmlToDesktopPdf(content, filename);
        setTransientDownloaded('Downloaded');
        if (res.exported && res.path) {
          const exportedPath = res.path;
          showAppToast('PDF exported', {
            timeout: 8000,
            action: {
              label: 'Open',
              onClick: () => {
                void openDesktopExportedFile(exportedPath);
              },
            },
          });
        } else {
          showAppToast(res.message || `Downloaded ${filename}`);
        }
      } else {
        const { content, filename, contentType } = await exportResearchReport({
          title: report.title,
          markdown: report.markdown,
          used_sources: report.used_sources,
          browsed_sources: report.browsed_sources,
          completed_at: report.completed_at,
          budget: report.budget,
          format: fmt,
        });
        triggerBrowserFileDownload(content, filename, contentType);
        setTransientDownloaded('Downloaded');
        showAppToast(`Downloaded ${filename}`);
      }
    } catch (err) {
      setDownloadState('idle');
      setDownloadLabel('');
      showAppToast(err instanceof Error ? err.message : 'Report export failed');
    }
  };

  const handleCopyReport = async () => {
    setExportOpen(false);
    await copyTextToClipboard(report.markdown);
    setTransientDownloaded('Copied');
    showAppToast('Copied full research report to clipboard');
  };

  const handleSaveNotebook = async (notebookId?: number | null) => {
    if (!onSaveResearchToNotebook || savingToNotebook) return;
    const trimmed = newNotebookName.trim();
    if (notebookId == null && !trimmed) return;
    setSavingToNotebook(true);
    try {
      await onSaveResearchToNotebook({
        title: report.title,
        content: report.markdown,
        notebook_id: notebookId ?? null,
        new_notebook_name: notebookId == null ? trimmed : null,
      });
      setShowNotebookPicker(false);
      setNewNotebookName('');
      showAppToast('Saved report to Notebook');
    } finally {
      setSavingToNotebook(false);
    }
  };

  const renderSourceRow = (src: WebSourceCitation, idx: number) => {
    const safeUrl = sanitizeExternalUrl(src.url);
    if (!safeUrl) return null;
    const domain = extractDomainLabel(safeUrl, src.domain);
    return (
      <li key={`${idx}-${safeUrl}`} className="flex items-start gap-1">
        <a
          href={safeUrl}
          target="_blank"
          rel="noopener noreferrer"
          onClick={(e) => handleExternalLinkClick(e, safeUrl)}
          className="group/row flex-1 min-w-0 flex items-start gap-2.5 p-2 rounded-xl border border-transparent hover:border-[var(--border-subtle)] hover:bg-[var(--bg-l3)] transition-colors text-start"
        >
          <span
            aria-hidden="true"
            className={`mt-0.5 inline-flex items-center justify-center w-6 h-6 rounded-full border text-[11px] font-bold uppercase shrink-0 ${getDomainMonogramClass(domain, isDark)}`}
          >
            {domain.charAt(0) || 'W'}
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-1.5">
              <span className="text-xs font-semibold text-[var(--text-primary)] group-hover/row:text-[var(--accent-text)] truncate">
                {src.title}
              </span>
              <ExternalLink className="w-3 h-3 text-[var(--text-muted)] shrink-0 rtl:-scale-x-100" />
            </div>
            <div className="text-[11px] text-[var(--text-muted)] truncate">{domain}</div>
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
            onClick={() => onOpenInSideBrowser(safeUrl, src.title)}
            className="mt-1.5 p-1.5 rounded-lg text-[var(--text-muted)] hover:text-[var(--accent-text)] hover:bg-[var(--bg-l3)] transition-colors shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)]"
          >
            <PanelRightOpen className="w-3.5 h-3.5 rtl:-scale-x-100" aria-hidden="true" />
          </button>
        )}
      </li>
    );
  };

  const usedSources = report.used_sources || [];
  const browsedSources = report.browsed_sources || [];

  return (
    <aside
      data-testid="research-report-pane"
      aria-label="Research Report Viewer"
      className={
        embeddedInSplit
          ? 'w-full h-full border-s border-[var(--border-subtle)] bg-[var(--bg-l0)] flex flex-col min-h-0'
          : 'fixed inset-0 z-40 lg:static lg:z-auto w-full lg:w-[48%] xl:w-[50%] shrink-0 border-s border-[var(--border-subtle)] bg-[var(--bg-l0)] flex flex-col min-h-0'
      }
    >
      {/* Sticky Opaque Top Toolbar */}
      <header className="sticky top-0 z-20 shrink-0 px-4 py-2.5 border-b border-[var(--border-subtle)] bg-[var(--bg-l1)] flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <FileText className="w-4 h-4 text-[var(--accent-text)] shrink-0" />
          <h2 className="text-sm font-semibold text-[var(--text-primary)] truncate">
            {report.title}
          </h2>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {/* Download Status Feedback */}
          {downloadState !== 'idle' && (
            <span
              data-testid="report-download-status"
              aria-live="polite"
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--accent-text)]"
            >
              {downloadState === 'downloading' ? (
                <Loader2 className="w-3 h-3 animate-spin" />
              ) : (
                <Check className="w-3 h-3 text-[var(--success)]" />
              )}
              <span>{downloadLabel || (downloadState === 'downloading' ? 'Downloading…' : 'Downloaded')}</span>
            </span>
          )}

          {/* Contents (TOC) Dropdown */}
          <div className="relative">
            <button
              type="button"
              data-testid="report-contents-btn"
              aria-expanded={tocOpen}
              onClick={() => {
                setTocOpen((prev) => !prev);
                setExportOpen(false);
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] text-[var(--text-primary)] transition-colors"
            >
              <ListTree className="w-3.5 h-3.5 text-[var(--text-secondary)]" />
              <span>Contents</span>
              <ChevronDown className="w-3 h-3 text-[var(--text-muted)]" />
            </button>

            {tocOpen && (
              <div
                data-testid="report-contents-menu"
                className="absolute end-0 mt-1.5 w-72 max-h-80 overflow-y-auto rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] shadow-lg p-1.5 z-30 opensolen-scrollbar"
              >
                {headings.length === 0 ? (
                  <div className="px-2.5 py-2 text-xs text-[var(--text-muted)]">
                    No section headings
                  </div>
                ) : (
                  headings.map((h) => {
                    const isActive = activeHeadingId === h.id;
                    return (
                      <button
                        key={h.id}
                        type="button"
                        aria-current={isActive ? 'location' : undefined}
                        onClick={() => handleJumpToHeading(h.id)}
                        className={`w-full text-start px-2.5 py-1.5 rounded-lg text-xs truncate transition-colors ${
                          isActive
                            ? 'bg-[var(--bg-l3)] text-[var(--accent-text)] font-semibold'
                            : 'hover:bg-[var(--bg-l2)] text-[var(--text-primary)]'
                        } ${h.level === 3 ? 'ps-5 text-[var(--text-secondary)]' : 'font-medium'}`}
                      >
                        {h.text}
                      </button>
                    );
                  })
                )}
              </div>
            )}
          </div>

          {/* Export Dropdown */}
          <div className="relative">
            <button
              type="button"
              data-testid="report-export-btn"
              aria-expanded={exportOpen}
              onClick={() => {
                setExportOpen((prev) => !prev);
                setTocOpen(false);
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] text-[var(--text-primary)] transition-colors"
            >
              <Download className="w-3.5 h-3.5 text-[var(--text-secondary)]" />
              <span>Export</span>
              <ChevronDown className="w-3 h-3 text-[var(--text-muted)]" />
            </button>

            {exportOpen && (
              <div
                data-testid="report-export-menu"
                className="absolute end-0 mt-1.5 w-56 rounded-xl border border-[var(--border-subtle)] bg-[var(--bg-l1)] shadow-lg p-1.5 z-30 space-y-0.5"
              >
                <button
                  type="button"
                  data-testid="export-report-md"
                  onClick={() => void handleExportFormat('md')}
                  className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs text-start text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                >
                  <FileCode2 className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                  <span>Download Markdown (.md)</span>
                </button>
                <button
                  type="button"
                  data-testid="export-report-pdf"
                  onClick={() => void handleExportFormat('pdf')}
                  className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs text-start text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                >
                  <FileText className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                  <span>Download PDF (.pdf)</span>
                </button>
                <button
                  type="button"
                  data-testid="export-report-txt"
                  onClick={() => void handleExportFormat('txt')}
                  className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs text-start text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                >
                  <FileText className="w-3.5 h-3.5 text-[var(--text-secondary)] shrink-0" />
                  <span>Download Plain Text (.txt)</span>
                </button>
                <div className="my-1 border-t border-[var(--border-subtle)]" />
                <button
                  type="button"
                  data-testid="export-report-copy"
                  onClick={() => void handleCopyReport()}
                  className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs text-start text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                >
                  <Copy className="w-3.5 h-3.5 text-[var(--text-secondary)] shrink-0" />
                  <span>Copy Report</span>
                </button>
                {onSaveResearchToNotebook && (
                  <button
                    type="button"
                    data-testid="export-report-notebook"
                    onClick={() => {
                      setExportOpen(false);
                      setShowNotebookPicker((prev) => !prev);
                    }}
                    className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs text-start text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
                  >
                    <BookMarked className="w-3.5 h-3.5 text-[var(--accent-text)] shrink-0" />
                    <span>Save to Notebook</span>
                  </button>
                )}
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={onClose}
            aria-label="Close research report"
            title="Close"
            className="p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </header>

      {/* Optional inline Save to Notebook picker */}
      {showNotebookPicker && onSaveResearchToNotebook && (
        <div className="px-4 py-3 border-b border-[var(--border-subtle)] bg-[var(--bg-l2)] space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
              Save Report to Notebook
            </span>
            <button
              type="button"
              onClick={() => setShowNotebookPicker(false)}
              className="text-xs text-[var(--text-muted)] hover:text-[var(--text-primary)]"
            >
              Cancel
            </button>
          </div>
          {notebooks.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {notebooks.map((nb) => (
                <button
                  key={nb.id}
                  type="button"
                  disabled={savingToNotebook}
                  onClick={() => void handleSaveNotebook(nb.id)}
                  className="px-2.5 py-1 rounded-lg text-xs border border-[var(--border-subtle)] bg-[var(--bg-l1)] hover:bg-[var(--bg-l3)] text-[var(--text-primary)]"
                >
                  {nb.name}
                </button>
              ))}
            </div>
          )}
          <div className="flex items-center gap-1.5">
            <input
              type="text"
              value={newNotebookName}
              onChange={(e) => setNewNotebookName(e.target.value)}
              placeholder="Or create new notebook…"
              className="flex-1 min-w-0 px-2.5 py-1.5 rounded-lg text-xs border border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] outline-none focus:border-[var(--focus-ring)]"
            />
            <button
              type="button"
              disabled={savingToNotebook || !newNotebookName.trim()}
              onClick={() => void handleSaveNotebook(null)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-medium bg-[var(--accent-fill)] text-[var(--accent-fill-text)] disabled:opacity-40"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Save</span>
            </button>
          </div>
        </div>
      )}

      {/* Scrollable Report Body + Collapsible Source Boxes */}
      <div
        ref={bodyRef}
        className="flex-1 min-w-0 overflow-y-auto px-5 sm:px-7 py-6 opensolen-scrollbar space-y-6"
      >
        <div className="min-w-0 text-[var(--text-primary)] text-[15px] leading-[1.7]">
          <MarkdownMessage content={report.markdown} isDark={isDark} isStreaming={false} />
        </div>

        {/* Collapsible Sources Used Box */}
        <section
          data-testid="report-used-sources-box"
          className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] overflow-hidden"
        >
          <button
            type="button"
            aria-expanded={usedOpen}
            onClick={() => setUsedOpen((prev) => !prev)}
            className="w-full flex items-center justify-between px-4 py-3 text-start text-xs font-semibold text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
          >
            <span>Sources used in the report ({usedSources.length})</span>
            {usedOpen ? (
              <ChevronDown className="w-4 h-4 text-[var(--text-muted)]" />
            ) : (
              <ChevronRight className="w-4 h-4 text-[var(--text-muted)] rtl:-scale-x-100" />
            )}
          </button>
          {usedOpen && (
            <div className="px-3 pb-3 pt-1 border-t border-[var(--border-subtle)]">
              {usedSources.length === 0 ? (
                <p className="px-2 py-2 text-xs text-[var(--text-muted)]">
                  No cited web sources recorded.
                </p>
              ) : (
                <ul className="space-y-1">{usedSources.map(renderSourceRow)}</ul>
              )}
            </div>
          )}
        </section>

        {/* Collapsible Sources Browsed But Not Used Box */}
        {browsedSources.length > 0 && (
          <section
            data-testid="report-browsed-sources-box"
            className="rounded-2xl border border-[var(--border-subtle)] bg-[var(--bg-l2)] overflow-hidden"
          >
            <button
              type="button"
              aria-expanded={browsedOpen}
              onClick={() => setBrowsedOpen((prev) => !prev)}
              className="w-full flex items-center justify-between px-4 py-3 text-start text-xs font-semibold text-[var(--text-secondary)] hover:bg-[var(--bg-l3)] transition-colors"
            >
              <span>Sources browsed but not used ({browsedSources.length})</span>
              {browsedOpen ? (
                <ChevronDown className="w-4 h-4 text-[var(--text-muted)]" />
              ) : (
                <ChevronRight className="w-4 h-4 text-[var(--text-muted)] rtl:-scale-x-100" />
              )}
            </button>
            {browsedOpen && (
              <div className="px-3 pb-3 pt-1 border-t border-[var(--border-subtle)]">
                <ul className="space-y-1">{browsedSources.map(renderSourceRow)}</ul>
              </div>
            )}
          </section>
        )}
      </div>
    </aside>
  );
};

export default ResearchReportPane;
