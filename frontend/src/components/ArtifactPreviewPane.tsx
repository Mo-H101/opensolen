import React, { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Code2,
  Copy,
  Download,
  Eye,
  Loader2,
  X,
} from 'lucide-react';
import { copyTextToClipboard } from '../utils/clipboard';
import { showAppToast } from './ui/Toast';
import { sanitizeMermaidSvg } from '../utils/sanitizeSvg';

export type ArtifactLanguage = 'html' | 'svg' | 'mermaid';

export const ARTIFACT_SANDBOX_CSP =
  "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; connect-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none';";

const CSP_META_TAG = `<meta http-equiv="Content-Security-Policy" content="${ARTIFACT_SANDBOX_CSP}">`;

/**
 * Inject a strict network-closing CSP `<meta>` tag at the top of `srcdoc` HTML.
 */
export function injectArtifactCsp(html: string): string {
  const raw = html || '';
  const headMatch = /<head\b[^>]*>/i.exec(raw);
  if (headMatch) {
    const insertPos = headMatch.index + headMatch[0].length;
    return `${raw.slice(0, insertPos)}\n${CSP_META_TAG}\n${raw.slice(insertPos)}`;
  }
  const htmlMatch = /<html\b[^>]*>/i.exec(raw);
  if (htmlMatch) {
    const insertPos = htmlMatch.index + htmlMatch[0].length;
    return `${raw.slice(0, insertPos)}\n<head>${CSP_META_TAG}</head>\n${raw.slice(insertPos)}`;
  }
  return `<!DOCTYPE html>\n<html>\n<head>${CSP_META_TAG}</head>\n<body>${raw}</body>\n</html>`;
}

export interface ArtifactPayload {
  language: ArtifactLanguage;
  code: string;
  title?: string;
}

interface ArtifactPreviewPaneProps {
  artifact: ArtifactPayload;
  isDark: boolean;
  onClose: () => void;
}

function sanitizeDownloadFilename(title: string | undefined, lang: ArtifactLanguage): string {
  const ext = lang === 'mermaid' ? 'mmd' : lang;
  const base = (title || `opensolen-${lang}-artifact`)
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 48);
  return `${base || `opensolen-${lang}`}.${ext}`;
}

function buildSvgSrcDoc(svgCode: string, isDark: boolean): string {
  const bg = isDark ? '#0B0B0F' : '#FFFFFF';
  return `<!DOCTYPE html>
<html lang="en">
<head>
${CSP_META_TAG}
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<style>
  html, body {
    margin: 0;
    padding: 16px;
    min-height: 100%;
    box-sizing: border-box;
    display: flex;
    align-items: center;
    justify-content: center;
    background: ${bg};
  }
  svg {
    max-width: 100%;
    height: auto;
  }
</style>
</head>
<body>${svgCode}</body>
</html>`;
}

export const ArtifactPreviewPane: React.FC<ArtifactPreviewPaneProps> = ({
  artifact,
  isDark,
  onClose,
}) => {
  const [activeTab, setActiveTab] = useState<'preview' | 'code'>('preview');
  const [copied, setCopied] = useState(false);
  const [downloadState, setDownloadState] = useState<'idle' | 'downloading' | 'downloaded' | 'failed'>('idle');
  const [mermaidSvg, setMermaidSvg] = useState<string>('');
  const [mermaidError, setMermaidError] = useState<string | null>(null);
  const [mermaidLoading, setMermaidLoading] = useState(false);

  const uniqueId = useId().replace(/[^a-zA-Z0-9]/g, '');
  const copyTimerRef = useRef<number | null>(null);
  const downloadPhaseTimerRef = useRef<number | null>(null);
  const downloadResetTimerRef = useRef<number | null>(null);
  const iframeRef = useRef<HTMLIFrameElement | null>(null);

  // Strict postMessage origin/source validation (only accept messages from our sandboxed iframe)
  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      if (!iframeRef.current || event.source !== iframeRef.current.contentWindow) {
        return;
      }
      // Sandboxed artifact messages are ignored unless explicitly handled after source verification.
    };
    window.addEventListener('message', handleMessage);
    return () => window.removeEventListener('message', handleMessage);
  }, []);

  // Close on Escape (layered: defer if a higher-priority popover/dialog/menu is open)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !e.defaultPrevented) {
        if (
          document.querySelector(
            '[role="dialog"][data-open], [role="alertdialog"][data-open], [role="menu"][data-open], [role="listbox"][data-open]'
          )
        ) {
          return;
        }
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
      if (downloadPhaseTimerRef.current !== null) {
        window.clearTimeout(downloadPhaseTimerRef.current);
      }
      if (downloadResetTimerRef.current !== null) {
        window.clearTimeout(downloadResetTimerRef.current);
      }
    };
  }, []);

  // Reset to preview tab when a new artifact is opened
  useEffect(() => {
    setActiveTab('preview');
  }, [artifact.code, artifact.language]);

  // Render Mermaid diagrams dynamically with securityLevel: 'strict'
  useEffect(() => {
    if (artifact.language !== 'mermaid' || activeTab !== 'preview') {
      return;
    }

    let cancelled = false;
    setMermaidLoading(true);
    setMermaidError(null);

    const renderDiagram = async () => {
      try {
        const mermaidMod = await import('mermaid');
        const mermaid = mermaidMod.default;
        const mermaidConfig = {
          startOnLoad: false,
          securityLevel: 'strict' as const,
          htmlLabels: false,
          theme: isDark ? 'dark' : 'default',
        };
        mermaid.initialize(mermaidConfig as Parameters<typeof mermaid.initialize>[0]);
        const renderId = `opensolen-mermaid-${uniqueId}-${Date.now()}`;
        const result = await mermaid.render(renderId, artifact.code);
        const cleanSvg = sanitizeMermaidSvg(result.svg || '');
        if (!cancelled) {
          setMermaidSvg(cleanSvg);
          setMermaidError(null);
        }
      } catch (err) {
        if (!cancelled) {
          setMermaidSvg('');
          setMermaidError(
            err instanceof Error
              ? err.message
              : 'Could not render Mermaid diagram. Check the diagram syntax.'
          );
        }
      } finally {
        if (!cancelled) {
          setMermaidLoading(false);
        }
      }
    };

    void renderDiagram();
    return () => {
      cancelled = true;
    };
  }, [artifact.code, artifact.language, activeTab, isDark, uniqueId]);

  const iframeSrcDoc = useMemo(() => {
    if (artifact.language === 'html') {
      return injectArtifactCsp(artifact.code);
    }
    if (artifact.language === 'svg') {
      return buildSvgSrcDoc(artifact.code, isDark);
    }
    return '';
  }, [artifact.code, artifact.language, isDark]);

  const handleCopy = async () => {
    const ok = await copyTextToClipboard(artifact.code);
    if (!ok) {
      setCopied(false);
      return;
    }
    setCopied(true);
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = window.setTimeout(() => {
      setCopied(false);
      copyTimerRef.current = null;
    }, 1800);
  };

  const handleDownload = () => {
    if (downloadPhaseTimerRef.current !== null) {
      window.clearTimeout(downloadPhaseTimerRef.current);
      downloadPhaseTimerRef.current = null;
    }
    if (downloadResetTimerRef.current !== null) {
      window.clearTimeout(downloadResetTimerRef.current);
      downloadResetTimerRef.current = null;
    }
    const filename = sanitizeDownloadFilename(artifact.title, artifact.language);
    setDownloadState('downloading');
    try {
      const mime =
        artifact.language === 'html'
          ? 'text/html;charset=utf-8'
          : artifact.language === 'svg'
          ? 'image/svg+xml;charset=utf-8'
          : 'text/plain;charset=utf-8';
      const blob = new Blob([artifact.code], { type: mime });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      downloadPhaseTimerRef.current = window.setTimeout(() => {
        downloadPhaseTimerRef.current = null;
        setDownloadState('downloaded');
        showAppToast(`Downloaded ${filename}`);
        downloadResetTimerRef.current = window.setTimeout(() => {
          setDownloadState('idle');
          downloadResetTimerRef.current = null;
        }, 2200);
      }, 120);
    } catch {
      setDownloadState('failed');
      showAppToast(`Download failed (${filename})`);
      downloadResetTimerRef.current = window.setTimeout(() => {
        setDownloadState('idle');
        downloadResetTimerRef.current = null;
      }, 2200);
    }
  };

  const [widthPercent, setWidthPercent] = useState<number>(46);
  const draggingRef = useRef(false);

  useEffect(() => {
    const handlePointerMove = (e: MouseEvent) => {
      if (!draggingRef.current) return;
      const vw = window.innerWidth || 1280;
      const rawPct = ((vw - e.clientX) / vw) * 100;
      const clamped = Math.max(28, Math.min(72, Math.round(rawPct)));
      setWidthPercent(clamped);
    };
    const handlePointerUp = () => {
      draggingRef.current = false;
    };
    window.addEventListener('mousemove', handlePointerMove);
    window.addEventListener('mouseup', handlePointerUp);
    return () => {
      window.removeEventListener('mousemove', handlePointerMove);
      window.removeEventListener('mouseup', handlePointerUp);
    };
  }, []);

  const handleSeparatorKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key === 'ArrowLeft') {
      e.preventDefault();
      setWidthPercent((w) => Math.min(72, w + 4));
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      setWidthPercent((w) => Math.max(28, w - 4));
    } else if (e.key === 'Home') {
      e.preventDefault();
      setWidthPercent(46);
    }
  };

  const languageLabel =
    artifact.language === 'html'
      ? 'HTML'
      : artifact.language === 'svg'
      ? 'SVG'
      : 'Mermaid';

  return (
    <aside
      aria-label="Artifact preview pane"
      style={{ flexBasis: `${widthPercent}%` }}
      className="fixed inset-0 z-40 lg:static lg:inset-auto lg:z-auto flex flex-row h-full w-full lg:w-auto shrink-0 border-s border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] pt-safe pb-safe opensolen-slide-in-right"
    >
      {/* Keyboard-operable & draggable vertical resize handle (desktop) */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- WAI-ARIA 1.2 interactive window splitter */}
      <div
        role="separator"
        tabIndex={0}
        aria-orientation="vertical"
        aria-label="Resize artifact preview pane"
        aria-valuemin={28}
        aria-valuemax={72}
        aria-valuenow={widthPercent}
        title="Drag or use Left/Right arrows to resize (double-click to reset)"
        onMouseDown={(e) => {
          e.preventDefault();
          draggingRef.current = true;
        }}
        onDoubleClick={() => setWidthPercent(46)}
        onKeyDown={handleSeparatorKeyDown}
        className="hidden lg:flex w-1.5 cursor-col-resize items-center justify-center hover:bg-[var(--accent-fill)] focus-visible:bg-[var(--focus-ring)] transition-colors shrink-0 select-none"
      >
        <span className="w-0.5 h-8 rounded-full bg-[var(--border-interactive)] opacity-60" />
      </div>

      <div className="flex-1 flex flex-col min-w-0 h-full">
      {/* Header */}
      <div className="flex items-center justify-between gap-2 px-4 h-14 border-b border-[var(--border-subtle)] bg-[var(--bg-l2)] shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          <span
            className={`text-[10px] font-mono uppercase tracking-wider px-2 py-0.5 rounded-md border ${
              isDark
                ? 'bg-indigo-500/15 border-indigo-500/30 text-indigo-300'
                : 'bg-indigo-50 border-indigo-200 text-indigo-700'
            }`}
          >
            {languageLabel}
          </span>
          <span className="text-xs font-semibold truncate">
            {artifact.title || `${languageLabel} Preview`}
          </span>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {/* Preview / Code Tabs */}
          <div
            className={`inline-flex items-center p-0.5 rounded-lg border text-xs ${
              isDark
                ? 'bg-white/[0.03] border-white/[0.08]'
                : 'bg-slate-100 border-slate-200'
            }`}
          >
            <button
              type="button"
              onClick={() => setActiveTab('preview')}
              className={`flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium transition-colors ${
                activeTab === 'preview'
                  ? isDark
                    ? 'bg-white/[0.1] text-white'
                    : 'bg-white text-slate-900 shadow-sm'
                  : isDark
                  ? 'text-zinc-400 hover:text-white'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <Eye className="w-3.5 h-3.5" />
              <span>Preview</span>
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('code')}
              className={`flex items-center gap-1 px-2.5 py-1 rounded-md text-xs font-medium transition-colors ${
                activeTab === 'code'
                  ? isDark
                    ? 'bg-white/[0.1] text-white'
                    : 'bg-white text-slate-900 shadow-sm'
                  : isDark
                  ? 'text-zinc-400 hover:text-white'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <Code2 className="w-3.5 h-3.5" />
              <span>Code</span>
            </button>
          </div>

          <button
            type="button"
            onClick={() => void handleCopy()}
            className={`p-1.5 rounded-lg transition-colors ${
              isDark
                ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                : 'text-slate-500 hover:text-slate-900 hover:bg-slate-200/70'
            }`}
            title="Copy source code"
            aria-label="Copy source code"
          >
            {copied ? (
              <Check className="w-4 h-4 text-emerald-400" />
            ) : (
              <Copy className="w-4 h-4" />
            )}
          </button>

          <button
            type="button"
            onClick={handleDownload}
            disabled={downloadState === 'downloading'}
            aria-live="polite"
            data-testid="artifact-download-btn"
            className={`inline-flex items-center gap-1 px-2 py-1.5 rounded-lg text-xs transition-colors disabled:opacity-75 ${
              isDark
                ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                : 'text-slate-500 hover:text-slate-900 hover:bg-slate-200/70'
            }`}
            title={`Download .${artifact.language === 'mermaid' ? 'mmd' : artifact.language}`}
            aria-label={
              downloadState === 'downloading'
                ? 'Downloading artifact'
                : downloadState === 'downloaded'
                ? `Downloaded .${artifact.language === 'mermaid' ? 'mmd' : artifact.language}`
                : 'Download artifact'
            }
          >
            {downloadState === 'downloading' ? (
              <>
                <Loader2 className="w-3.5 h-3.5 animate-spin text-[var(--accent-text)]" />
                <span>Downloading…</span>
              </>
            ) : downloadState === 'downloaded' ? (
              <>
                <Check className="w-3.5 h-3.5 text-emerald-500" />
                <span className="text-emerald-500 font-medium">Downloaded</span>
              </>
            ) : downloadState === 'failed' ? (
              <>
                <Download className="w-3.5 h-3.5 text-[var(--danger)]" />
                <span className="text-[var(--danger)]">Failed</span>
              </>
            ) : (
              <Download className="w-4 h-4" />
            )}
          </button>

          <button
            type="button"
            onClick={onClose}
            className={`p-1.5 rounded-lg transition-colors ${
              isDark
                ? 'text-zinc-400 hover:text-white hover:bg-white/[0.06]'
                : 'text-slate-500 hover:text-slate-900 hover:bg-slate-200/70'
            }`}
            title="Close preview (Esc)"
            aria-label="Close preview"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 min-h-0 overflow-hidden">
        {activeTab === 'code' ? (
          <pre
            dir="ltr"
            className={`h-full w-full p-4 overflow-auto opensolen-scrollbar text-[13px] leading-relaxed font-mono ${
              isDark ? 'bg-[#09090D] text-zinc-200' : 'bg-slate-950 text-zinc-100'
            }`}
          >
            <code>{artifact.code}</code>
          </pre>
        ) : artifact.language === 'mermaid' ? (
          <div className="h-full w-full overflow-auto opensolen-scrollbar p-6 flex items-center justify-center">
            {mermaidLoading ? (
              <div className="text-xs text-zinc-400 animate-pulse">
                Rendering Mermaid diagram...
              </div>
            ) : mermaidError ? (
              <div
                className={`max-w-md rounded-2xl border p-4 space-y-2.5 text-xs ${
                  isDark
                    ? 'bg-rose-500/10 border-rose-500/25 text-rose-200'
                    : 'bg-rose-50 border-rose-200 text-rose-800'
                }`}
              >
                <div className="flex items-center gap-2 font-semibold">
                  <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
                  <span>Invalid Mermaid Syntax</span>
                </div>
                <p className="leading-relaxed opacity-90 break-words">{mermaidError}</p>
                <button
                  type="button"
                  onClick={() => setActiveTab('code')}
                  className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
                    isDark
                      ? 'bg-white/[0.06] border-white/[0.1] hover:bg-white/[0.1] text-white'
                      : 'bg-white border-rose-200 hover:bg-rose-100 text-rose-900'
                  }`}
                >
                  Inspect Code
                </button>
              </div>
            ) : (
              <div
                className="w-full flex items-center justify-center [&_svg]:max-w-full [&_svg]:h-auto"
                dangerouslySetInnerHTML={{ __html: mermaidSvg }}
              />
            )}
          </div>
        ) : (
          <iframe
            ref={iframeRef}
            title={`${languageLabel} Artifact Preview`}
            sandbox="allow-scripts"
            srcDoc={iframeSrcDoc}
            className={`w-full h-full border-0 ${
              isDark ? 'bg-[#0B0B0F]' : 'bg-white'
            }`}
          />
        )}
      </div>
      </div>
    </aside>
  );
};

export default ArtifactPreviewPane;
