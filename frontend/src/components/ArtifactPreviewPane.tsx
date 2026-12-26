import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Code2,
  Copy,
  Download,
  Eye,
  Loader2,
  Maximize2,
  Minus,
  Plus,
  RotateCcw,
  X,
} from 'lucide-react';
import { copyTextToClipboard } from '../utils/clipboard';
import { showAppToast } from './ui/Toast';
import { sanitizeMermaidSvg } from '../utils/sanitizeSvg';
import { sanitizeMermaidCode } from './MarkdownMessage';

const ZOOM_MIN = 0.25;
const ZOOM_MAX = 4.0;
const ZOOM_STEP = 0.15;

function clampZoom(value: number): number {
  const clamped = Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, value));
  return Math.round(clamped * 100) / 100;
}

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
  embeddedInSplit?: boolean;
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
  const safeSvg = sanitizeMermaidSvg(svgCode || '') || svgCode || '';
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
    overflow: hidden;
  }
  svg {
    max-width: 100%;
    height: auto;
  }
</style>
</head>
<body>${safeSvg}</body>
</html>`;
}

export const ArtifactPreviewPane: React.FC<ArtifactPreviewPaneProps> = ({
  artifact,
  isDark,
  onClose,
  embeddedInSplit = false,
}) => {
  const [activeTab, setActiveTab] = useState<'preview' | 'code'>('preview');
  const [copied, setCopied] = useState(false);
  const [downloadState, setDownloadState] = useState<'idle' | 'downloading' | 'downloaded' | 'failed'>('idle');
  const [mermaidSvg, setMermaidSvg] = useState<string>('');
  const [mermaidError, setMermaidError] = useState<string | null>(null);
  const [mermaidLoading, setMermaidLoading] = useState(false);

  // Interactive zoom & pan state for Mermaid diagrams and SVG previews
  const [zoom, setZoom] = useState<number>(1);
  const [pan, setPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [isPanning, setIsPanning] = useState(false);

  const uniqueId = useId().replace(/[^a-zA-Z0-9]/g, '');
  const copyTimerRef = useRef<number | null>(null);
  const downloadPhaseTimerRef = useRef<number | null>(null);
  const downloadResetTimerRef = useRef<number | null>(null);
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const diagramViewportRef = useRef<HTMLDivElement | null>(null);
  const diagramContentRef = useRef<HTMLDivElement | null>(null);
  const zoomRef = useRef<number>(1);
  const panRef = useRef<{ x: number; y: number }>({ x: 0, y: 0 });
  const panDragRef = useRef<{ startX: number; startY: number; originX: number; originY: number } | null>(null);
  const activePointersRef = useRef<Map<number, { x: number; y: number }>>(new Map());
  const lastPinchDistRef = useRef<number | null>(null);

  zoomRef.current = zoom;
  panRef.current = pan;

  const isZoomablePreview =
    activeTab === 'preview' && (artifact.language === 'mermaid' || artifact.language === 'svg');

  const computeFitScale = useCallback((): number => {
    const viewport = diagramViewportRef.current;
    const content = diagramContentRef.current;
    if (!viewport || !content) return 1;
    const vw = Math.max(0, viewport.clientWidth - 32);
    const vh = Math.max(0, viewport.clientHeight - 32);
    if (vw <= 0 || vh <= 0) return 1;
    const svgEl = content.querySelector('svg');
    if (!svgEl) return 1;
    let intrinsicW = 0;
    let intrinsicH = 0;
    const vb = svgEl.getAttribute('viewBox');
    if (vb) {
      const parts = vb.trim().split(/[\s,]+/).map(Number);
      if (parts.length === 4 && parts[2] > 0 && parts[3] > 0) {
        intrinsicW = parts[2];
        intrinsicH = parts[3];
      }
    }
    if (!intrinsicW || !intrinsicH) {
      const rect = svgEl.getBoundingClientRect();
      const currentScale = zoomRef.current || 1;
      intrinsicW = rect.width / currentScale;
      intrinsicH = rect.height / currentScale;
    }
    if (intrinsicW <= 0 || intrinsicH <= 0) return 1;
    const fit = Math.min(vw / intrinsicW, vh / intrinsicH, 1);
    return clampZoom(fit);
  }, []);

  const handleFitToView = useCallback(() => {
    setZoom(computeFitScale());
    setPan({ x: 0, y: 0 });
  }, [computeFitScale]);

  const handleResetZoom = useCallback(() => {
    setZoom(1);
    setPan({ x: 0, y: 0 });
  }, []);

  const handleStepZoom = useCallback((delta: number) => {
    setZoom((prev) => clampZoom(prev + delta));
  }, []);

  // Auto-fit when a new artifact opens or Mermaid SVG finishes rendering
  useEffect(() => {
    if (!isZoomablePreview) return;
    const rafId = window.requestAnimationFrame(() => {
      setZoom(computeFitScale());
      setPan({ x: 0, y: 0 });
    });
    return () => window.cancelAnimationFrame(rafId);
  }, [artifact.code, artifact.language, isZoomablePreview, mermaidSvg, computeFitScale]);

  // Window-level non-passive capture-phase wheel listener for smooth Windows WebView2
  // trackpad pinch-to-zoom (ctrlKey/metaKey) & two-finger pan without zooming the app window.
  useEffect(() => {
    if (!isZoomablePreview) return;

    const isPointInsideViewport = (e: WheelEvent, viewport: HTMLDivElement): boolean => {
      const rect = viewport.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        return (
          e.clientX >= rect.left &&
          e.clientX <= rect.right &&
          e.clientY >= rect.top &&
          e.clientY <= rect.bottom
        );
      }
      // Fallback for zero-sized layout environments (e.g. jsdom unit tests)
      return e.target instanceof Node && viewport.contains(e.target);
    };

    const handleWheel = (e: WheelEvent) => {
      const viewport = diagramViewportRef.current;
      if (!viewport || !isPointInsideViewport(e, viewport)) return;

      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        e.stopPropagation();
        const rect = viewport.getBoundingClientRect();
        const cx = e.clientX - (rect.left + rect.width / 2);
        const cy = e.clientY - (rect.top + rect.height / 2);
        const prevZoom = zoomRef.current;
        const clampedDelta = Math.max(-12, Math.min(12, e.deltaY));
        const factor = Math.exp(-clampedDelta * 0.015);
        const nextZoom = clampZoom(prevZoom * factor);
        if (nextZoom !== prevZoom) {
          const ratio = nextZoom / prevZoom;
          const nextPan = {
            x: Math.round((cx - (cx - panRef.current.x) * ratio) * 100) / 100,
            y: Math.round((cy - (cy - panRef.current.y) * ratio) * 100) / 100,
          };
          setZoom(nextZoom);
          setPan(nextPan);
        }
      } else {
        if (e.cancelable) {
          e.preventDefault();
        }
        setPan((prev) => ({
          x: prev.x - e.deltaX,
          y: prev.y - e.deltaY,
        }));
      }
    };

    window.addEventListener('wheel', handleWheel, { passive: false, capture: true });
    return () => window.removeEventListener('wheel', handleWheel, { capture: true });
  }, [isZoomablePreview]);

  // Two-finger PointerEvent pinch-to-zoom for touchscreens and touchpads emitting touch pointers
  useEffect(() => {
    const viewport = diagramViewportRef.current;
    if (!viewport || !isZoomablePreview) return;

    const pointers = activePointersRef.current;

    const getPinchDistance = (): number | null => {
      if (pointers.size < 2) return null;
      const iter = pointers.values();
      const p1 = iter.next().value;
      const p2 = iter.next().value;
      if (!p1 || !p2) return null;
      return Math.hypot(p2.x - p1.x, p2.y - p1.y);
    };

    const handlePointerDown = (e: PointerEvent) => {
      if (e.pointerType === 'mouse') return;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pointers.size === 2) {
        lastPinchDistRef.current = getPinchDistance();
      }
    };

    const handlePointerMove = (e: PointerEvent) => {
      if (!pointers.has(e.pointerId)) return;
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pointers.size === 2) {
        const nextDist = getPinchDistance();
        const prevDist = lastPinchDistRef.current;
        if (nextDist && prevDist && prevDist > 0) {
          const ratio = nextDist / prevDist;
          const nextZoom = clampZoom(zoomRef.current * ratio);
          if (nextZoom !== zoomRef.current) {
            setZoom(nextZoom);
          }
        }
        lastPinchDistRef.current = nextDist;
      }
    };

    const handlePointerEnd = (e: PointerEvent) => {
      pointers.delete(e.pointerId);
      if (pointers.size < 2) {
        lastPinchDistRef.current = null;
      }
    };

    viewport.addEventListener('pointerdown', handlePointerDown);
    viewport.addEventListener('pointermove', handlePointerMove);
    viewport.addEventListener('pointerup', handlePointerEnd);
    viewport.addEventListener('pointercancel', handlePointerEnd);
    return () => {
      pointers.clear();
      lastPinchDistRef.current = null;
      viewport.removeEventListener('pointerdown', handlePointerDown);
      viewport.removeEventListener('pointermove', handlePointerMove);
      viewport.removeEventListener('pointerup', handlePointerEnd);
      viewport.removeEventListener('pointercancel', handlePointerEnd);
    };
  }, [isZoomablePreview]);

  // Click-and-drag panning listeners
  useEffect(() => {
    const handleMouseMove = (e: MouseEvent) => {
      const drag = panDragRef.current;
      if (!drag) return;
      setPan({
        x: drag.originX + (e.clientX - drag.startX),
        y: drag.originY + (e.clientY - drag.startY),
      });
    };
    const handleMouseUp = () => {
      if (panDragRef.current) {
        panDragRef.current = null;
        setIsPanning(false);
      }
    };
    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
    return () => {
      window.removeEventListener('mousemove', handleMouseMove);
      window.removeEventListener('mouseup', handleMouseUp);
    };
  }, []);

  const handleDiagramKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLDivElement>) => {
      const step = e.shiftKey ? 120 : 48;
      if (e.key === '+' || e.key === '=') {
        e.preventDefault();
        handleStepZoom(ZOOM_STEP);
      } else if (e.key === '-' || e.key === '_') {
        e.preventDefault();
        handleStepZoom(-ZOOM_STEP);
      } else if (e.key === '0') {
        e.preventDefault();
        handleFitToView();
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        setPan((prev) => ({ x: prev.x, y: prev.y + step }));
      } else if (e.key === 'ArrowDown') {
        e.preventDefault();
        setPan((prev) => ({ x: prev.x, y: prev.y - step }));
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        setPan((prev) => ({ x: prev.x + step, y: prev.y }));
      } else if (e.key === 'ArrowRight') {
        e.preventDefault();
        setPan((prev) => ({ x: prev.x - step, y: prev.y }));
      }
    },
    [handleFitToView, handleStepZoom]
  );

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
        const sanitizedCode = sanitizeMermaidCode(artifact.code);
        const result = await mermaid.render(renderId, sanitizedCode);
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
      style={embeddedInSplit ? undefined : { flexBasis: `${widthPercent}%` }}
      className={
        embeddedInSplit
          ? 'flex flex-row h-full w-full border-s border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] pt-safe pb-safe opensolen-slide-in-right'
          : 'fixed inset-0 z-40 lg:static lg:inset-auto lg:z-auto flex flex-row h-full w-full lg:w-auto shrink-0 border-s border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[var(--text-primary)] pt-safe pb-safe opensolen-slide-in-right'
      }
    >
      {!embeddedInSplit && (
        /* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- WAI-ARIA 1.2 interactive window splitter */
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
      )}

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
      <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
        {activeTab === 'code' ? (
          <pre
            dir="ltr"
            className={`h-full w-full p-4 overflow-auto opensolen-scrollbar text-[13px] leading-relaxed font-mono ${
              isDark ? 'bg-[#09090D] text-zinc-200' : 'bg-slate-950 text-zinc-100'
            }`}
          >
            <code>{artifact.code}</code>
          </pre>
        ) : artifact.language === 'mermaid' || artifact.language === 'svg' ? (
          <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
            {/* Opaque sticky zoom & pan toolbar */}
            <div
              role="toolbar"
              aria-label="Diagram zoom controls"
              className="sticky top-0 z-10 flex items-center justify-between gap-2 px-3 py-1.5 border-b border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-primary)] shrink-0"
            >
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => handleStepZoom(-ZOOM_STEP)}
                  disabled={zoom <= ZOOM_MIN}
                  data-testid="artifact-zoom-out"
                  aria-label="Zoom out"
                  title="Zoom out (-)"
                  className="p-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-l1)] hover:bg-[var(--bg-l3)] disabled:opacity-40 transition-colors"
                >
                  <Minus className="w-3.5 h-3.5" />
                </button>
                <span
                  data-testid="artifact-zoom-level"
                  aria-live="polite"
                  className="min-w-[46px] text-center text-[11px] font-mono tabular-nums text-[var(--text-secondary)]"
                >
                  {Math.round(zoom * 100)}%
                </span>
                <button
                  type="button"
                  onClick={() => handleStepZoom(ZOOM_STEP)}
                  disabled={zoom >= ZOOM_MAX}
                  data-testid="artifact-zoom-in"
                  aria-label="Zoom in"
                  title="Zoom in (+)"
                  className="p-1 rounded-md border border-[var(--border-subtle)] bg-[var(--bg-l1)] hover:bg-[var(--bg-l3)] disabled:opacity-40 transition-colors"
                >
                  <Plus className="w-3.5 h-3.5" />
                </button>
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={handleFitToView}
                  data-testid="artifact-zoom-fit"
                  aria-label="Fit to view"
                  title="Fit to view (0)"
                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] hover:bg-[var(--bg-l3)] transition-colors"
                >
                  <Maximize2 className="w-3 h-3" />
                  <span>Fit</span>
                </button>
                <button
                  type="button"
                  onClick={handleResetZoom}
                  data-testid="artifact-zoom-reset"
                  aria-label="Reset zoom to 1:1"
                  title="Reset 1:1"
                  className="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l1)] hover:bg-[var(--bg-l3)] transition-colors"
                >
                  <RotateCcw className="w-3 h-3" />
                  <span>1:1</span>
                </button>
              </div>
            </div>

            {/* Interactive zoom/pan diagram viewport */}
            {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- Keyboard-navigable zoom and pan diagram preview region */}
            <div
              ref={diagramViewportRef}
              role="region"
              // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard-navigable zoom and pan diagram preview region
              tabIndex={0}
              aria-label="Diagram preview"
              data-testid="artifact-diagram-viewport"
              onKeyDown={handleDiagramKeyDown}
              onMouseDown={(e) => {
                if (e.button !== 0) return;
                e.preventDefault();
                diagramViewportRef.current?.focus();
                panDragRef.current = {
                  startX: e.clientX,
                  startY: e.clientY,
                  originX: panRef.current.x,
                  originY: panRef.current.y,
                };
                setIsPanning(true);
              }}
              className={`relative flex-1 min-h-0 overflow-hidden select-none touch-none flex items-center justify-center focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--focus-ring)] ${
                isPanning ? 'cursor-grabbing' : 'cursor-grab'
              } ${isDark ? 'bg-[#0B0B0F]' : 'bg-white'}`}
            >
              {artifact.language === 'mermaid' ? (
                mermaidLoading ? (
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
                    <details
                      data-testid="mermaid-raw-source-details"
                      className="rounded-lg border border-current/15 bg-black/15 p-2"
                    >
                      <summary className="cursor-pointer font-medium select-none">
                        Show raw Mermaid source
                      </summary>
                      <pre
                        dir="ltr"
                        className="mt-2 max-h-40 overflow-auto text-[11px] leading-relaxed font-mono whitespace-pre-wrap break-words"
                      >
                        <code>{artifact.code}</code>
                      </pre>
                    </details>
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
                    ref={diagramContentRef}
                    data-testid="artifact-diagram-stage"
                    style={{
                      transform: `translate3d(${pan.x}px, ${pan.y}px, 0) scale(${zoom})`,
                      transformOrigin: 'center center',
                    }}
                    className="p-4 transition-transform duration-75 ease-out will-change-transform [&_svg]:max-w-none [&_svg]:h-auto"
                    dangerouslySetInnerHTML={{ __html: mermaidSvg }}
                  />
                )
              ) : (
                <div
                  ref={diagramContentRef}
                  data-testid="artifact-diagram-stage"
                  style={{
                    transform: `translate3d(${pan.x}px, ${pan.y}px, 0) scale(${zoom})`,
                    transformOrigin: 'center center',
                  }}
                  className="w-full h-full transition-transform duration-75 ease-out will-change-transform"
                >
                  <iframe
                    ref={iframeRef}
                    title={`${languageLabel} Artifact Preview`}
                    sandbox="allow-scripts"
                    srcDoc={iframeSrcDoc}
                    className={`w-full h-full border-0 pointer-events-none ${
                      isDark ? 'bg-[#0B0B0F]' : 'bg-white'
                    }`}
                  />
                </div>
              )}
            </div>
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
