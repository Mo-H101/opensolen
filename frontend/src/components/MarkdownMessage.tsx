import React, { useEffect, useMemo, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import 'katex/dist/katex.min.css';
import {
  Check,
  Copy,
  Download,
  ExternalLink,
  Eye,
  Image as ImageIcon,
  Loader2,
  WrapText,
} from 'lucide-react';
import { showAppToast } from './ui/Toast';
import { extractProseTextFromNode, resolveBlockDir } from '../utils/bidi';
import { copyTextToClipboard } from '../utils/clipboard';
import { handleExternalLinkClick } from '../utils/externalLinks';
import {
  getExtensionForLanguage,
  highlightCodeWithShiki,
} from '../utils/shikiHighlighter';
import { completeStreamingMarkdown } from '../utils/streamingMarkdown';
import type { ArtifactLanguage, ArtifactPayload } from './ArtifactPreviewPane';

interface MarkdownMessageProps {
  content: string;
  isDark: boolean;
  isStreaming?: boolean;
  onPreviewArtifact?: (artifact: ArtifactPayload) => void;
  hasAttachedImages?: boolean;
}

export function slugifyHeading(text: string): string {
  return (
    (text || '')
      .toLowerCase()
      .replace(/[^\p{L}\p{N}]+/gu, '-')
      .replace(/^-+|-+$/g, '') || 'section'
  );
}

/**
 * Deterministic Mermaid sanitizer that repairs common LLM syntax slips
 * before passing diagram code to `mermaid.render()`.
 */
const MERMAID_NODE_SENSITIVE_RE = /[()\/:,+{}<>;#@=&"]/;
const MERMAID_EDGE_SENSITIVE_RE = /[()\/:,+{};"']/;

export function sanitizeMermaidCode(raw: string): string {
  if (!raw) return '';
  return raw
    .split('\n')
    .map((line) => {
      const trimmedLine = line.trim();
      if (!trimmedLine || trimmedLine.startsWith('%%')) {
        return line;
      }

      let out = line;
      // 1. Sequence diagram arrow typos like `A-->>[label]() B` or `A-->>[label] B` -> `A-->>B: label`
      out = out.replace(
        /([A-Za-z0-9_.-]+)\s*(-->>|->>|-->|->)\s*\[([^\]\n]+)\]\s*(?:\(\))?\s+([A-Za-z0-9_.-]+)(?!\s*\[)/g,
        (_m, src: string, arrow: string, label: string, dst: string) => {
          const cleanLabel = label.trim();
          if (arrow === '-->>' || arrow === '->>') {
            return `${src}${arrow}${dst}: ${cleanLabel}`;
          }
          return `${src} ${arrow}|${cleanLabel}| ${dst}`;
        }
      );
      // 2. Flowchart edge-label typo `-->[label] Node` -> `-->|label| Node`
      out = out.replace(
        /(-->|---|==>|-.->|->)\s*\[([^\]\n]+)\]\s*/g,
        (_m, arrow: string, label: string) => `${arrow}|${label.trim()}| `
      );
      // 3. Sequence arrow dangling `-->>[label]()` without target -> `-->>`
      out = out.replace(/(-->>|->>)\[[^\]\n]*\]\(\)/g, '$1');

      // 4. Quote unquoted edge labels `|label|` containing Mermaid-sensitive characters
      out = out.replace(
        /(-->|---|==>|-.->|->|<-->|o--o|x--x|--x|--o)\s*\|([^|\n]+)\|/g,
        (_m, arrow: string, rawLabel: string) => {
          const trimmed = rawLabel.trim();
          if (trimmed.length >= 2 && trimmed.startsWith('"') && trimmed.endsWith('"')) {
            return `${arrow}|${trimmed}|`;
          }
          if (MERMAID_EDGE_SENSITIVE_RE.test(trimmed)) {
            return `${arrow}|"${trimmed.replace(/"/g, "'")}"|`;
          }
          return `${arrow}|${trimmed}|`;
        }
      );

      // 5. Quote rectangular node labels `ID[label]` containing Mermaid-sensitive characters
      //    while excluding already-quoted `["..."]`, subroutines `[[...]]`, cylinders `[(...)]`,
      //    and parallelograms/trapezoids `[/.../]`, `[\...\]`, `[/...\]`, `[\.../]`.
      out = out.replace(
        /(\b[A-Za-z0-9_]+)\[(?!\[)([^\]\n]+)\](?!\])/g,
        (match, nodeId: string, rawLabel: string) => {
          const trimmed = rawLabel.trim();
          if (!trimmed) return match;
          // Already quoted
          if (trimmed.length >= 2 && trimmed.startsWith('"') && trimmed.endsWith('"')) {
            return match;
          }
          // Cylinder syntax `ID[(label)]`
          if (trimmed.length >= 2 && trimmed.startsWith('(') && trimmed.endsWith(')')) {
            return match;
          }
          // Parallelogram / trapezoid syntax `ID[/label/]`, `ID[\label\]`, `ID[/label\]`, `ID[\label/]`
          if (
            trimmed.length >= 2 &&
            (trimmed.startsWith('/') || trimmed.startsWith('\\')) &&
            (trimmed.endsWith('/') || trimmed.endsWith('\\'))
          ) {
            return match;
          }
          if (MERMAID_NODE_SENSITIVE_RE.test(trimmed)) {
            return `${nodeId}["${trimmed.replace(/"/g, "'")}"]`;
          }
          return match;
        }
      );

      return out;
    })
    .join('\n');
}

function resolveArtifactLanguage(rawLang: string): ArtifactLanguage | null {
  const lower = (rawLang || '').trim().toLowerCase();
  if (lower === 'html' || lower === 'htm') return 'html';
  if (lower === 'svg') return 'svg';
  if (lower === 'mermaid') return 'mermaid';
  return null;
}

function sanitizeHref(rawHref?: string): string | undefined {
  if (!rawHref) return undefined;
  const trimmed = rawHref.trim();
  if (!trimmed) return undefined;
  if (
    trimmed.startsWith('#') ||
    trimmed.startsWith('/') ||
    trimmed.startsWith('./') ||
    trimmed.startsWith('../')
  ) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed);
    const protocol = parsed.protocol.toLowerCase();
    if (protocol === 'http:' || protocol === 'https:' || protocol === 'mailto:') {
      return trimmed;
    }
  } catch {
    return undefined;
  }
  return undefined;
}

const RASTER_DATA_IMAGE_RE = /^data:image\/(?:png|jpeg|jpg|webp|gif);base64,[a-z0-9+/=\s]+$/i;

/**
 * EchoLeak Defense (M2.3 / SPEC_04):
 * Returns true ONLY for safe inline-renderable image sources:
 * - Relative OpenSolen local API file URLs (`/api/files/...`, no `..` traversal)
 * - Raster base64 data URIs (`data:image/(png|jpeg|jpg|webp|gif);base64,...`)
 * External `http(s)://` URLs and `data:image/svg+xml` return false to prevent
 * zero-click exfiltration and SVG XSS.
 */
export function isRenderableImageSrc(rawSrc?: string): boolean {
  if (!rawSrc) return false;
  const trimmed = rawSrc.trim();
  if (!trimmed) return false;
  const lower = trimmed.toLowerCase();
  if (lower.startsWith('/api/files/') && !trimmed.includes('..') && !trimmed.includes('\\')) {
    return true;
  }
  if (RASTER_DATA_IMAGE_RE.test(trimmed)) {
    return true;
  }
  return false;
}

/**
 * Returns `{ url, hostname }` if `rawSrc` is an external `http://` or `https://` URL
 * that must be rendered as a zero-fetch click-to-open chip instead of an `<img>` tag.
 */
export function parseExternalImageUrl(rawSrc?: string): { url: string; hostname: string } | null {
  if (!rawSrc) return null;
  const trimmed = rawSrc.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    const protocol = parsed.protocol.toLowerCase();
    if (protocol === 'http:' || protocol === 'https:') {
      return { url: parsed.href, hostname: parsed.hostname || parsed.host };
    }
  } catch {
    return null;
  }
  return null;
}

function sanitizeMarkdownUrl(url: string, key: string): string {
  const trimmed = (url || '').trim();
  if (!trimmed) return '';
  if (key === 'src') {
    if (isRenderableImageSrc(trimmed)) {
      return trimmed;
    }
    // Allow external http(s) URLs through to our custom `img` component so it can
    // render a zero-fetch click-to-open external image chip (never an <img> tag).
    if (parseExternalImageUrl(trimmed)) {
      return trimmed;
    }
    // Block unsafe executable / SVG data protocols while preserving bare local filenames
    if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(trimmed)) {
      return '';
    }
    return trimmed;
  }
  return sanitizeHref(trimmed) ?? '';
}

const CodeBlock: React.FC<{
  language: string;
  code: string;
  isDark: boolean;
  isStreaming?: boolean;
  onPreviewArtifact?: (artifact: ArtifactPayload) => void;
}> = ({ language, code, isDark, isStreaming = false, onPreviewArtifact }) => {
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const [downloadState, setDownloadState] = useState<'idle' | 'downloading' | 'downloaded' | 'failed'>('idle');
  const [wrapped, setWrapped] = useState(false);
  const [highlightedHtml, setHighlightedHtml] = useState<string | null>(null);
  const timerRef = useRef<number | null>(null);
  const downloadPhaseTimerRef = useRef<number | null>(null);
  const downloadResetTimerRef = useRef<number | null>(null);
  const previewLang = resolveArtifactLanguage(language);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      if (downloadPhaseTimerRef.current !== null) {
        window.clearTimeout(downloadPhaseTimerRef.current);
      }
      if (downloadResetTimerRef.current !== null) {
        window.clearTimeout(downloadResetTimerRef.current);
      }
    };
  }, []);

  // Lazily highlight with pure-JS AA-patched Shiki (throttled lightly during streaming)
  useEffect(() => {
    let cancelled = false;
    const delay = isStreaming ? 120 : 0;

    const timer = window.setTimeout(() => {
      void highlightCodeWithShiki(code, language, isDark).then((html) => {
        if (!cancelled) {
          setHighlightedHtml(html);
        }
      });
    }, delay);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [code, language, isDark, isStreaming]);

  const handleCopy = async () => {
    const ok = await copyTextToClipboard(code);
    setCopyState(ok ? 'copied' : 'failed');
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
    }
    timerRef.current = window.setTimeout(() => {
      setCopyState('idle');
      timerRef.current = null;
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
    const ext = getExtensionForLanguage(language);
    const filename = ext === 'mmd' ? 'diagram.mmd' : `snippet.${ext}`;
    setDownloadState('downloading');
    try {
      const blob = new Blob([code], { type: 'text/plain;charset=utf-8' });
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

  return (
    <div
      dir="ltr"
      style={{ unicodeBidi: 'isolate' }}
      className="opensolen-wide-block opensolen-ltr-isolate my-3 rounded-xl overflow-hidden border border-[var(--border-subtle)] bg-[var(--bg-code)] text-start"
    >
      {/* Crisp 36px Code Header Strip */}
      <div className="flex items-center justify-between h-9 px-3.5 border-b border-[var(--border-subtle)] bg-[var(--bg-code-header)]">
        <span className="text-[11px] font-mono uppercase tracking-wider text-[var(--text-muted)] truncate">
          {language || 'code'}
        </span>
        <div className="flex items-center gap-1 shrink-0">
          {previewLang && onPreviewArtifact && (
            <button
              type="button"
              onClick={() =>
                onPreviewArtifact({
                  language: previewLang,
                  code,
                  title: `${previewLang.toUpperCase()} Preview`,
                })
              }
              className="flex items-center gap-1 text-xs text-[var(--accent-text)] hover:text-[var(--text-primary)] transition-colors px-2 py-0.5 rounded-md bg-[var(--accent-tint)] border border-[var(--border-subtle)]"
              title={`Preview ${previewLang.toUpperCase()} artifact`}
            >
              <Eye className="w-3.5 h-3.5" />
              <span>Preview</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setWrapped((w) => !w)}
            aria-pressed={wrapped}
            className={`flex items-center gap-1 text-xs transition-colors px-2 py-0.5 rounded-md ${
              wrapped
                ? 'bg-[var(--accent-tint)] text-[var(--accent-text)]'
                : 'text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)]'
            }`}
            title={wrapped ? 'Disable line wrapping' : 'Wrap long lines'}
            aria-label={wrapped ? 'Disable line wrapping' : 'Wrap long lines'}
          >
            <WrapText className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Wrap</span>
          </button>
          <button
            type="button"
            onClick={handleDownload}
            disabled={downloadState === 'downloading'}
            aria-live="polite"
            data-testid="code-download-btn"
            className="flex items-center gap-1 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors px-2 py-0.5 rounded-md disabled:opacity-75"
            title={`Download .${getExtensionForLanguage(language)}`}
            aria-label={
              downloadState === 'downloading'
                ? 'Downloading code snippet'
                : downloadState === 'downloaded'
                ? `Downloaded .${getExtensionForLanguage(language)}`
                : 'Download code snippet'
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
                <span className="text-emerald-500 font-medium">
                  Downloaded .{getExtensionForLanguage(language)}
                </span>
              </>
            ) : downloadState === 'failed' ? (
              <>
                <Download className="w-3.5 h-3.5 text-[var(--danger)]" />
                <span className="text-[var(--danger)]">Failed</span>
              </>
            ) : (
              <>
                <Download className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Download</span>
              </>
            )}
          </button>
          <button
            type="button"
            onClick={() => void handleCopy()}
            className="flex items-center gap-1 text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors px-2 py-0.5 rounded-md"
          >
            {copyState === 'copied' ? (
              <>
                <Check className="w-3.5 h-3.5 text-[var(--success)]" />
                <span className="text-[var(--success)]">Copied</span>
              </>
            ) : copyState === 'failed' ? (
              <>
                <Copy className="w-3.5 h-3.5 text-[var(--danger)]" />
                <span className="text-[var(--danger)]">Copy failed</span>
              </>
            ) : (
              <>
                <Copy className="w-3.5 h-3.5" />
                <span>Copy</span>
              </>
            )}
          </button>
        </div>
      </div>

      {highlightedHtml ? (
        <div
          className={`p-4 overflow-x-auto opensolen-scrollbar text-[13px] leading-relaxed font-mono ${
            wrapped ? 'shiki-wrap' : ''
          }`}
          dangerouslySetInnerHTML={{ __html: highlightedHtml }}
        />
      ) : (
        <pre
          dir="ltr"
          style={{ unicodeBidi: 'isolate' }}
          className={`opensolen-ltr-isolate p-4 overflow-x-auto opensolen-scrollbar text-[13px] leading-relaxed font-mono text-[var(--text-primary)] ${
            wrapped ? 'whitespace-pre-wrap break-words' : ''
          }`}
        >
          <code dir="ltr" style={{ unicodeBidi: 'isolate' }}>{code}</code>
        </pre>
      )}
    </div>
  );
};

/**
 * Normalize LaTeX delimiters (`\[ ... \]` and `\( ... \)`) into remark-math's
 * `$$ ... $$` and `$ ... $` syntax while leaving fenced and inline code blocks
 * completely untouched.
 */
function normalizeMathDelimiters(raw: string): string {
  if (!raw) return '';

  // Split by fenced code blocks first, then inline code spans
  const segments = raw.split(/(```[\s\S]*?```|`[^`\n]+`)/g);
  return segments
    .map((segment, idx) => {
      // Odd indices are code blocks / inline code — leave verbatim
      if (idx % 2 === 1) return segment;

      let out = segment;

      // Convert display math \[ ... \] -> \n$$\n...\n$$\n
      out = out.replace(/\\\[([\s\S]*?)\\\]/g, (_match, inner: string) => {
        const trimmed = inner.trim();
        return trimmed ? `\n$$\n${trimmed}\n$$\n` : '';
      });

      // Convert inline math \( ... \) -> $...$ (trim inner spaces so remark-math parses it)
      out = out.replace(/\\\(([\s\S]*?)\\\)/g, (_match, inner: string) => {
        const trimmed = inner.trim();
        return trimmed ? `$${trimmed}$` : '';
      });

      return out;
    })
    .join('');
}

export const MarkdownMessage: React.FC<MarkdownMessageProps> = ({
  content,
  isDark,
  isStreaming = false,
  onPreviewArtifact,
  hasAttachedImages = false,
}) => {
  const normalized = useMemo(() => {
    const completed = completeStreamingMarkdown(content, isStreaming);
    return normalizeMathDelimiters(completed);
  }, [content, isStreaming]);

  // Per-render deterministic slug counter so duplicate headings match ResearchReportPane TOC IDs
  const headingSlugCounts = new Map<string, number>();
  const nextHeadingId = (text: string): string => {
    const base = slugifyHeading(text);
    const count = (headingSlugCounts.get(base) || 0) + 1;
    headingSlugCounts.set(base, count);
    return count === 1 ? base : `${base}-${count}`;
  };

  return (
    <div
      dir="auto"
      className="opensolen-markdown space-y-3 text-[var(--prose-font-size,15px)] leading-[1.75] tracking-[-0.005em] text-[var(--text-primary)]"
    >
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[
          [
            rehypeKatex,
            {
              strict: false,
              throwOnError: false,
              trust: false,
              maxSize: 10,
              maxExpand: 1000,
            },
          ],
        ]}
        urlTransform={(url, key) => sanitizeMarkdownUrl(url, key)}
        components={{
          img: ({ src, alt }) => {
            const rawSrc = (src || '').trim();
            if (isRenderableImageSrc(rawSrc)) {
              return (
                <img
                  src={rawSrc}
                  alt={alt || ''}
                  loading="lazy"
                  className="max-w-full rounded-xl my-2 border border-[var(--border-subtle)] block"
                />
              );
            }

            const externalImg = parseExternalImageUrl(rawSrc);
            if (externalImg) {
              const label = (alt || '').trim();
              return (
                <a
                  href={externalImg.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={(e) => handleExternalLinkClick(e, externalImg.url)}
                  data-testid="external-image-chip"
                  title={externalImg.url}
                  aria-label={`Open external image on ${externalImg.hostname}: ${externalImg.url}`}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 my-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] text-[var(--accent-text)] text-xs align-middle transition-colors"
                >
                  <ImageIcon className="w-3.5 h-3.5 shrink-0" />
                  <span className="font-medium truncate max-w-[180px]">
                    {label || 'External image'}
                  </span>
                  <span
                    dir="ltr"
                    style={{ unicodeBidi: 'isolate' }}
                    className="opensolen-ltr-isolate text-[var(--text-muted)] font-mono text-[11px] truncate max-w-[180px]"
                  >
                    ({externalImg.hostname})
                  </span>
                  <ExternalLink className="w-3 h-3 shrink-0 rtl:-scale-x-100" />
                </a>
              );
            }

            if (hasAttachedImages) {
              return null;
            }
            const label = (alt || rawSrc || 'Captured screenshot').trim();
            return (
              <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] text-xs align-middle">
                <ImageIcon className="w-3.5 h-3.5 shrink-0" />
                <span className="truncate max-w-[260px]">{label}</span>
              </span>
            );
          },
          h1: ({ children }) => (
            <h1
              dir={resolveBlockDir(extractProseTextFromNode(children))}
              className="text-xl font-semibold tracking-tight pt-2 pb-1 border-b border-[var(--border-subtle)] text-[var(--text-primary)]"
            >
              {children}
            </h1>
          ),
          h2: ({ children }) => {
            const headingText = extractProseTextFromNode(children);
            return (
              <h2
                id={nextHeadingId(headingText)}
                dir={resolveBlockDir(headingText)}
                className="scroll-mt-4 text-lg font-semibold tracking-tight pt-2 text-[var(--text-primary)]"
              >
                {children}
              </h2>
            );
          },
          h3: ({ children }) => {
            const headingText = extractProseTextFromNode(children);
            return (
              <h3
                id={nextHeadingId(headingText)}
                dir={resolveBlockDir(headingText)}
                className="scroll-mt-4 text-base font-semibold tracking-tight pt-1.5 text-[var(--text-primary)]"
              >
                {children}
              </h3>
            );
          },
          h4: ({ children }) => (
            <h4
              dir={resolveBlockDir(extractProseTextFromNode(children))}
              className="text-sm font-semibold tracking-tight pt-1 text-[var(--text-primary)]"
            >
              {children}
            </h4>
          ),
          h5: ({ children }) => (
            <h5
              dir={resolveBlockDir(extractProseTextFromNode(children))}
              className="text-xs font-semibold tracking-tight pt-1 text-[var(--text-primary)]"
            >
              {children}
            </h5>
          ),
          h6: ({ children }) => (
            <h6
              dir={resolveBlockDir(extractProseTextFromNode(children))}
              className="text-xs font-medium tracking-tight pt-1 text-[var(--text-secondary)]"
            >
              {children}
            </h6>
          ),
          p: ({ children }) => (
            <p dir={resolveBlockDir(extractProseTextFromNode(children))} className="leading-[1.75]">
              {children}
            </p>
          ),
          ul: ({ children }) => (
            <ul dir={resolveBlockDir(extractProseTextFromNode(children))} className="list-disc ps-5 space-y-1.5 my-2">
              {children}
            </ul>
          ),
          ol: ({ children }) => (
            <ol dir={resolveBlockDir(extractProseTextFromNode(children))} className="list-decimal ps-5 space-y-1.5 my-2">
              {children}
            </ol>
          ),
          li: ({ children }) => (
            <li dir={resolveBlockDir(extractProseTextFromNode(children))} className="leading-[1.7] marker:text-[var(--accent-text)]">
              {children}
            </li>
          ),
          blockquote: ({ children }) => (
            <blockquote
              dir={resolveBlockDir(extractProseTextFromNode(children))}
              className="my-2.5 ps-4 py-1.5 border-s-2 border-[var(--accent-fill)] text-[var(--text-secondary)] bg-[var(--bg-l2)] rounded-e-lg italic"
            >
              {children}
            </blockquote>
          ),
          hr: () => <hr className="my-4 border-t border-[var(--border-subtle)]" />,
          a: ({ href, children }) => {
            const safeHref = sanitizeHref(href);
            if (!safeHref) {
              return <span className="underline decoration-dotted text-[var(--text-muted)]">{children}</span>;
            }
            return (
              <a
                href={safeHref}
                target="_blank"
                rel="noopener noreferrer"
                onClick={(e) => handleExternalLinkClick(e, safeHref)}
                className="underline underline-offset-2 text-[var(--accent-text)] hover:text-[var(--text-primary)] transition-colors"
              >
                {children}
              </a>
            );
          },
          strong: ({ children }) => <strong className="font-semibold">{children}</strong>,
          pre: ({ children }) => <>{children}</>,
          code: ({ className, children, ...props }) => {
            const match = /language-([\w+-]+)/.exec(className || '');
            const text = String(children ?? '').replace(/\n$/, '');
            const isBlock = Boolean(match) || text.includes('\n');

            if (isBlock) {
              return (
                <CodeBlock
                  language={match ? match[1] : 'code'}
                  code={text}
                  isDark={isDark}
                  isStreaming={isStreaming}
                  onPreviewArtifact={onPreviewArtifact}
                />
              );
            }

            return (
              <code
                dir="ltr"
                style={{ unicodeBidi: 'isolate' }}
                className="opensolen-ltr-isolate px-1.5 py-0.5 rounded-md text-[0.86em] font-mono inline-block align-baseline bg-[var(--bg-code)] text-[var(--accent-text)] border border-[var(--border-subtle)]"
                {...props}
              >
                {children}
              </code>
            );
          },
          table: ({ children }) => (
            <div className="opensolen-wide-block overflow-x-auto opensolen-scrollbar rounded-xl border border-[var(--border-subtle)] my-3">
              <table className="w-full text-start border-collapse text-[13.5px]">
                {children}
              </table>
            </div>
          ),
          thead: ({ children }) => (
            <thead className="bg-[var(--bg-l2)] border-b border-[var(--border-subtle)]">
              {children}
            </thead>
          ),
          tbody: ({ children }) => (
            <tbody className="divide-y divide-[var(--border-subtle)]">{children}</tbody>
          ),
          tr: ({ children }) => (
            <tr className="hover:bg-[var(--bg-l2)] transition-colors">{children}</tr>
          ),
          th: ({ children }) => (
            <th
              dir={resolveBlockDir(extractProseTextFromNode(children))}
              className="px-3.5 py-2.5 font-semibold text-start text-[var(--text-primary)]"
            >
              {children}
            </th>
          ),
          td: ({ children }) => (
            <td
              dir={resolveBlockDir(extractProseTextFromNode(children))}
              className="px-3.5 py-2 align-top text-start text-[var(--text-secondary)]"
            >
              {children}
            </td>
          ),
        }}
      >
        {normalized}
      </ReactMarkdown>
    </div>
  );
};
