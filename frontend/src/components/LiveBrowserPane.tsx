import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CornerDownLeft,
  ExternalLink,
  Eye,
  EyeOff,
  Globe,
  Hand,
  Loader2,
  Play,
  RotateCw,
  Send,
  X,
} from 'lucide-react';
import {
  BrowserLiveState,
  closeBrowserLive,
  fetchBrowserState,
  registerBrowserCdp,
  sendBrowserInput,
  setBrowserControl,
  streamBrowserEvents,
} from '../api/opensolen';
import {
  closeEmbeddedBrowser,
  embeddedBrowserNavAction,
  embeddedBrowserNavigate,
  isTauriDesktop,
  listenEmbeddedBrowserNavigated,
  openEmbeddedBrowser,
  setEmbeddedBrowserBounds,
  setEmbeddedBrowserVisible,
} from '../api/desktopIpc';
import { showAppToast } from './ui/Toast';
import { openExternalUrl } from '../utils/externalLinks';

/**
 * Normalize user-entered URL bar text:
 * - Full `http://`/`https://` URLs and `about:blank` are kept as-is.
 * - Domain-like inputs (e.g. `amazon.com`, `localhost:3000`) get `https://` prepended.
 * - Plain words without a dot (e.g. `facebook`) become a DuckDuckGo search.
 */
export function normalizeBrowserUrlInput(raw: string): string {
  const trimmed = (raw || '').trim();
  if (!trimmed) return '';
  if (/^https?:\/\//i.test(trimmed) || trimmed.toLowerCase() === 'about:blank') {
    return trimmed;
  }
  if (/^localhost(?::\d+)?(\/|$)/i.test(trimmed)) {
    return `http://${trimmed}`;
  }
  if (/^[^\s]+\.[^\s]+$/.test(trimmed)) {
    return `https://${trimmed}`;
  }
  return `https://duckduckgo.com/?q=${encodeURIComponent(trimmed)}`;
}

function formatIpcError(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message.trim()) return err.message.trim();
  if (typeof err === 'string' && err.trim()) return err.trim();
  if (
    err &&
    typeof err === 'object' &&
    'message' in err &&
    typeof (err as { message?: unknown }).message === 'string'
  ) {
    const m = ((err as { message: string }).message || '').trim();
    if (m) return m;
  }
  return fallback;
}

export interface LiveBrowserPaneProps {
  conversationId: string;
  initialState?: BrowserLiveState | null;
  isDark: boolean;
  onClose: () => void;
  embeddedInSplit?: boolean;
  overlayObscured?: boolean;
  isResizing?: boolean;
  rightPaneWidthPct?: number;
  isAgentBrowsing?: boolean;
  onUrlChange?: (url: string) => void;
}

const FORWARDED_KEYS = new Set([
  'Enter',
  'Tab',
  'Backspace',
  'Escape',
  'ArrowDown',
  'ArrowUp',
  'ArrowLeft',
  'ArrowRight',
  'PageDown',
  'PageUp',
]);

interface ClickRipple {
  id: number;
  xPct: number;
  yPct: number;
}

export const LiveBrowserPane: React.FC<LiveBrowserPaneProps> = ({
  conversationId,
  initialState = null,
  onClose,
  embeddedInSplit = false,
  overlayObscured = false,
  isResizing = false,
  rightPaneWidthPct,
  isAgentBrowsing,
  onUrlChange,
}) => {
  const isNativeDesktop = isTauriDesktop();

  const [state, setState] = useState<BrowserLiveState | null>(initialState);
  const [urlInput, setUrlInput] = useState<string>(initialState?.url || '');
  const [busyAction, setBusyAction] = useState<boolean>(false);
  const [togglingControl, setTogglingControl] = useState<boolean>(false);
  const [quickText, setQuickText] = useState<string>('');
  const [maskQuickText, setMaskQuickText] = useState<boolean>(false);
  const [submitOnSend, setSubmitOnSend] = useState<boolean>(true);
  const [ripple, setRipple] = useState<ClickRipple | null>(null);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [nativeError, setNativeError] = useState<string | null>(null);
  const [nativeRetryNonce, setNativeRetryNonce] = useState<number>(0);

  const imgRef = useRef<HTMLImageElement | null>(null);
  const nativeViewportRef = useRef<HTMLDivElement | null>(null);
  const lastScrollTsRef = useRef<number>(0);
  const rippleTimerRef = useRef<number | null>(null);
  const registeredCdpUrlRef = useRef<string | null>(null);
  const overlayObscuredRef = useRef<boolean>(overlayObscured);
  overlayObscuredRef.current = overlayObscured;
  const isResizingRef = useRef<boolean>(isResizing);
  isResizingRef.current = isResizing;
  const wasResizingRef = useRef<boolean>(false);
  const onUrlChangeRef = useRef(onUrlChange);
  onUrlChangeRef.current = onUrlChange;
  const [legacyAgentSession, setLegacyAgentSession] = useState<boolean>(() =>
    Boolean(
      isAgentBrowsing === undefined &&
        initialState?.status !== 'idle' &&
        initialState?.agent_browsing !== false &&
        (initialState?.control_mode === 'agent' ||
          /agent browsing/i.test(initialState?.status_text || ''))
    )
  );

  // Sync when initialState updates from parent (e.g., new browser_state event or side-browser click)
  useEffect(() => {
    if (!initialState) return;
    setState((prev) => {
      if (!prev || prev.conversation_id !== initialState.conversation_id) {
        return initialState;
      }
      return {
        ...prev,
        ...initialState,
        last_frame_b64: initialState.last_frame_b64 ?? prev.last_frame_b64,
        last_frame_mime: initialState.last_frame_mime || prev.last_frame_mime,
      };
    });
    if (initialState.url) {
      setUrlInput(initialState.url);
    }
    if (initialState.status === 'browsing' || initialState.agent_browsing === true) {
      setLegacyAgentSession(true);
    } else if (initialState.status === 'idle' || initialState.agent_browsing === false) {
      setLegacyAgentSession(false);
    }
  }, [initialState]);

  // Native Desktop Child WebView2 lifecycle: open, register CDP with backend, sync bounds & navigation events
  useEffect(() => {
    if (!isNativeDesktop) return;
    let cancelled = false;
    let unlistenNav: (() => void) | null = null;

    const getViewportRect = () => {
      const el = nativeViewportRef.current;
      if (!el) return { left: 0, top: 0, width: 640, height: 480 };
      // Pass raw CSS logical pixels from getBoundingClientRect() — NEVER multiply by devicePixelRatio.
      const rect = el.getBoundingClientRect();
      return {
        left: Math.max(0, Math.round(rect.left)),
        top: Math.max(0, Math.round(rect.top)),
        width: Math.max(1, Math.round(rect.width || 640)),
        height: Math.max(1, Math.round(rect.height || 480)),
      };
    };

    const syncBounds = () => {
      if (cancelled || isResizingRef.current || overlayObscuredRef.current) return;
      const r = getViewportRect();
      void setEmbeddedBrowserBounds(r.left, r.top, r.width, r.height).catch(() => {});
    };

    const initialUrl = initialState?.url || 'https://duckduckgo.com';
    const r0 = getViewportRect();
    setNativeError(null);
    setErrorBanner(null);

    void (async () => {
      try {
        const info = await openEmbeddedBrowser(initialUrl, r0.left, r0.top, r0.width, r0.height);
        if (cancelled) {
          void closeEmbeddedBrowser().catch(() => {});
          return;
        }
        if (!info) {
          const msg = 'Embedded WebView2 browser could not be initialized.';
          console.error('[LiveBrowserPane]', msg);
          setNativeError(msg);
          setErrorBanner(msg);
          return;
        }
        if (overlayObscuredRef.current || isResizingRef.current) {
          await setEmbeddedBrowserVisible(false).catch(() => {});
        }
        if (info.cdpUrl && registeredCdpUrlRef.current !== info.cdpUrl) {
          registeredCdpUrlRef.current = info.cdpUrl;
          try {
            await registerBrowserCdp(info.cdpUrl);
          } catch (err) {
            const msg =
              err instanceof Error ? err.message : 'Failed to attach Playwright to embedded browser';
            console.error('[LiveBrowserPane] registerBrowserCdp failed:', err);
            if (!cancelled) {
              setErrorBanner(msg);
            }
          }
        }
      } catch (err) {
        if (cancelled) {
          void closeEmbeddedBrowser().catch(() => {});
          return;
        }
        const errMessage = formatIpcError(err, 'Unknown IPC error');
        const msg = `Failed to open native embedded browser: ${errMessage}`;
        console.error('[LiveBrowserPane] openEmbeddedBrowser failed:', err);
        setNativeError(msg);
        setErrorBanner(msg);
      }
    })();

    void listenEmbeddedBrowserNavigated((payload) => {
      if (cancelled) return;
      if (payload.url) {
        setUrlInput(payload.url);
        onUrlChangeRef.current?.(payload.url);
      }
      setState((prev) => ({
        conversation_id: prev?.conversation_id || conversationId,
        active: true,
        url: payload.url || prev?.url || '',
        title: payload.title || prev?.title || '',
        viewport_width: prev?.viewport_width || 1280,
        viewport_height: prev?.viewport_height || 720,
        control_mode: prev?.control_mode || 'user',
        status: prev?.status,
        agent_browsing: prev?.agent_browsing,
        status_text: prev?.status_text || '',
        updated_at: new Date().toISOString(),
      }));
    }).then((fn) => {
      if (cancelled) {
        fn?.();
      } else {
        unlistenNav = fn;
      }
    });

    let resizeObserver: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined' && nativeViewportRef.current) {
      resizeObserver = new ResizeObserver(() => {
        syncBounds();
      });
      resizeObserver.observe(nativeViewportRef.current);
    }
    window.addEventListener('resize', syncBounds);

    return () => {
      cancelled = true;
      window.removeEventListener('resize', syncBounds);
      resizeObserver?.disconnect();
      unlistenNav?.();
      void closeEmbeddedBrowser().catch(() => {});
    };
    // Intentionally mount/unmount per conversationId or explicit retry in native desktop mode
  }, [isNativeDesktop, conversationId, nativeRetryNonce]);

  // Hide native child webview during split-pane resize drag and restore bounds + visibility after layout commits on release
  useEffect(() => {
    if (!isNativeDesktop) return;
    if (isResizing) {
      wasResizingRef.current = true;
      void setEmbeddedBrowserVisible(false).catch(() => {});
      return;
    }
    if (!wasResizingRef.current) return;
    wasResizingRef.current = false;
    let cancelled = false;
    let settleTimerId: number | null = null;

    const syncBoundsAndShow = async () => {
      if (cancelled || isResizingRef.current) return;
      const el = nativeViewportRef.current;
      if (el) {
        const rect = el.getBoundingClientRect();
        await setEmbeddedBrowserBounds(
          Math.max(0, Math.round(rect.left)),
          Math.max(0, Math.round(rect.top)),
          Math.max(1, Math.round(rect.width || 640)),
          Math.max(1, Math.round(rect.height || 480))
        ).catch(() => {});
      }
      if (!cancelled && !overlayObscuredRef.current && !isResizingRef.current) {
        await setEmbeddedBrowserVisible(true).catch(() => {});
      }
    };

    const rafId = window.requestAnimationFrame(() => {
      if (cancelled) return;
      void syncBoundsAndShow();
      settleTimerId = window.setTimeout(() => {
        if (!cancelled) {
          void syncBoundsAndShow();
        }
      }, 60);
    });
    return () => {
      cancelled = true;
      window.cancelAnimationFrame(rafId);
      if (settleTimerId !== null) {
        window.clearTimeout(settleTimerId);
      }
    };
  }, [isNativeDesktop, isResizing]);

  // Sync bounds on keyboard resize (ArrowLeft/ArrowRight/Home) or double-click reset
  useEffect(() => {
    if (!isNativeDesktop || isResizing || rightPaneWidthPct === undefined) return;
    const el = nativeViewportRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    void setEmbeddedBrowserBounds(
      Math.max(0, Math.round(rect.left)),
      Math.max(0, Math.round(rect.top)),
      Math.max(1, Math.round(rect.width || 640)),
      Math.max(1, Math.round(rect.height || 480))
    ).catch(() => {});
  }, [isNativeDesktop, isResizing, rightPaneWidthPct]);

  // Hide/show native child webview whenever an HTML overlay modal/drawer/menu opens or closes
  // (never race ahead of the post-resize bounds-before-visible effect when only isResizing flips).
  const prevOverlayObscuredRef = useRef<boolean>(overlayObscured);
  useEffect(() => {
    const prevObscured = prevOverlayObscuredRef.current;
    prevOverlayObscuredRef.current = overlayObscured;
    if (!isNativeDesktop || isResizing) return;
    if (prevObscured === overlayObscured) return;
    void setEmbeddedBrowserVisible(!overlayObscured).catch(() => {});
  }, [isNativeDesktop, overlayObscured, isResizing]);

  // Fetch initial full state + subscribe to live SSE frame/control updates
  useEffect(() => {
    if (!conversationId) return;
    const controller = new AbortController();
    let cancelled = false;

    const applyIncoming = (incoming: BrowserLiveState) => {
      if (cancelled) return;
      setState((prev) => ({
        ...(prev || incoming),
        ...incoming,
        last_frame_b64:
          incoming.last_frame_b64 !== undefined
            ? incoming.last_frame_b64
            : prev?.last_frame_b64 ?? null,
      }));
      if (incoming.url) {
        setUrlInput(incoming.url);
      }
    };

    void fetchBrowserState(conversationId, controller.signal)
      .then((fetched) => {
        if (!cancelled && fetched) {
          applyIncoming(fetched);
        }
      })
      .catch(() => {
        // Initial fetch failure is non-fatal when SSE connects or in offline tests
      });

    void streamBrowserEvents(
      conversationId,
      {
        onFrame: applyIncoming,
        onControl: applyIncoming,
        onClosed: (closedState) => {
          applyIncoming(closedState);
        },
      },
      controller.signal
    ).catch(() => {
      // Stream aborted or ended
    });

    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [conversationId]);

  useEffect(() => {
    return () => {
      if (rippleTimerRef.current) {
        window.clearTimeout(rippleTimerRef.current);
      }
    };
  }, []);

  const effectiveAgentBrowsing = (
    isAgentBrowsing !== undefined
      ? isAgentBrowsing
      : state?.status === 'browsing' || state?.agent_browsing === true
      ? true
      : state?.status === 'idle' || state?.agent_browsing === false
      ? false
      : legacyAgentSession
  );
  const controlMode = effectiveAgentBrowsing ? (state?.control_mode ?? 'agent') : 'user';
  const isUserControl = controlMode === 'user';
  const frameB64 = state?.last_frame_b64 || null;
  const frameMime = state?.last_frame_mime || 'image/png';
  const frameSrc = frameB64 ? `data:${frameMime};base64,${frameB64}` : null;

  const runInput = useCallback(
    async (
      payload: Omit<Parameters<typeof sendBrowserInput>[0], 'conversation_id'>
    ) => {
      if (!conversationId) return;
      setBusyAction(true);
      setErrorBanner(null);
      try {
        if (isNativeDesktop) {
          if (payload.action === 'navigate' && payload.url) {
            await embeddedBrowserNavigate(payload.url);
            onUrlChangeRef.current?.(payload.url);
            setState((prev) =>
              prev ? { ...prev, url: payload.url || prev.url } : prev
            );
          } else if (
            payload.action === 'back' ||
            payload.action === 'forward' ||
            payload.action === 'reload'
          ) {
            await embeddedBrowserNavAction(payload.action);
          }
          return;
        }
        const res = await sendBrowserInput({
          conversation_id: conversationId,
          ...payload,
        });
        if (res.state) {
          setState(res.state);
          if (res.state.url) setUrlInput(res.state.url);
        }
        if (res.ok === false && res.message) {
          setErrorBanner(res.message);
        }
      } catch (err) {
        const errMessage = formatIpcError(err, '');
        const msg = errMessage ? `Browser action failed: ${errMessage}` : 'Browser action failed';
        setErrorBanner(msg);
        showAppToast(msg);
      } finally {
        setBusyAction(false);
      }
    },
    [conversationId, isNativeDesktop]
  );

  const handleToggleControl = async () => {
    if (!conversationId || togglingControl) return;
    const nextMode = isUserControl ? 'agent' : 'user';
    setTogglingControl(true);
    setErrorBanner(null);
    try {
      const res = await setBrowserControl(conversationId, nextMode);
      if (res.state) {
        setState(res.state);
        if (res.state.url) setUrlInput(res.state.url);
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to switch browser control';
      setErrorBanner(msg);
      showAppToast(msg);
    } finally {
      setTogglingControl(false);
    }
  };

  const handleClosePane = () => {
    if (isNativeDesktop) {
      void closeEmbeddedBrowser().catch(() => {});
    }
    if (conversationId) {
      void closeBrowserLive(conversationId).catch(() => {});
    }
    onClose();
  };

  const handleUrlSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!isUserControl && !isNativeDesktop) return;
    const normalized = normalizeBrowserUrlInput(urlInput);
    if (!normalized) return;
    setUrlInput(normalized);
    void runInput({ action: 'navigate', url: normalized });
  };

  const handleViewportClick = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!isUserControl) return;
    const target = imgRef.current || e.currentTarget;
    const rect = target.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const xRatio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    const yRatio = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));

    setRipple({
      id: Date.now(),
      xPct: xRatio * 100,
      yPct: yRatio * 100,
    });
    if (rippleTimerRef.current) window.clearTimeout(rippleTimerRef.current);
    rippleTimerRef.current = window.setTimeout(() => setRipple(null), 500);

    void runInput({
      action: 'click',
      x_ratio: Number(xRatio.toFixed(4)),
      y_ratio: Number(yRatio.toFixed(4)),
    });
  };

  const handleViewportWheel = (e: React.WheelEvent<HTMLDivElement>) => {
    if (!isUserControl) return;
    const now = Date.now();
    if (now - lastScrollTsRef.current < 260) return;
    lastScrollTsRef.current = now;
    const dy = Math.round(e.deltaY || 240);
    const dx = Math.round(e.deltaX || 0);
    void runInput({ action: 'scroll', delta_x: dx, delta_y: dy });
  };

  const handleViewportKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (!isUserControl) return;
    if (FORWARDED_KEYS.has(e.key)) {
      e.preventDefault();
      void runInput({ action: 'key', key: e.key });
    }
  };

  const handleQuickInputSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!isUserControl) return;
    if (!quickText && !submitOnSend) return;
    const textToSend = quickText;
    setQuickText('');
    void runInput({
      action: 'type',
      text: textToSend,
      submit: submitOnSend,
    });
  };

  const navButtonsEnabled = isNativeDesktop ? !busyAction : isUserControl && !busyAction;

  return (
    <aside
      data-testid="live-browser-pane"
      aria-label="Live Playwright Browser"
      className={
        embeddedInSplit
          ? 'w-full h-full border-s border-[var(--border-subtle)] bg-[var(--bg-l0)] flex flex-col min-h-0'
          : 'fixed inset-0 z-40 lg:static lg:z-auto w-full lg:w-[48%] shrink-0 border-s border-[var(--border-subtle)] bg-[var(--bg-l0)] flex flex-col min-h-0'
      }
    >
      {/* Sticky Opaque Top Browser Toolbar */}
      <header className="sticky top-0 z-20 shrink-0 px-3 py-2 border-b border-[var(--border-subtle)] bg-[var(--bg-l1)] flex flex-col gap-2">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Globe className="w-4 h-4 text-[var(--accent-text)] shrink-0" aria-hidden="true" />
            <span className="text-xs font-semibold text-[var(--text-primary)] truncate">
              {state?.title || 'Live Browser'}
            </span>
            {effectiveAgentBrowsing && (
              isUserControl ? (
                <span
                  data-testid="browser-status-badge"
                  className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-medium border border-[var(--border-interactive)] bg-[var(--accent-tint)] text-[var(--accent-text)] shrink-0"
                >
                  <Hand className="w-3 h-3" aria-hidden="true" />
                  <span>You have control</span>
                </span>
              ) : (
                <span
                  data-testid="browser-status-badge"
                  className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[11px] font-medium border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] shrink-0"
                >
                  <span
                    aria-hidden="true"
                    className="w-2 h-2 rounded-full bg-[var(--accent-fill)] animate-pulse"
                  />
                  <span>Agent browsing…</span>
                </span>
              )
            )}
          </div>

          <div className="flex items-center gap-1.5 shrink-0">
            {effectiveAgentBrowsing && (
              <button
                type="button"
                data-testid="browser-control-toggle"
                disabled={togglingControl}
                onClick={() => void handleToggleControl()}
                className={
                  isUserControl
                    ? 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)] disabled:opacity-60'
                    : 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold border border-[var(--border-interactive)] bg-[var(--bg-l2)] hover:bg-[var(--bg-l3)] text-[var(--text-primary)] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)] disabled:opacity-60'
                }
              >
                {togglingControl ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" aria-hidden="true" />
                ) : isUserControl ? (
                  <Play className="w-3.5 h-3.5" aria-hidden="true" />
                ) : (
                  <Hand className="w-3.5 h-3.5" aria-hidden="true" />
                )}
                <span>{isUserControl ? 'Hand back control' : 'Take over control'}</span>
              </button>
            )}

            <button
              type="button"
              data-testid="live-browser-close-btn"
              aria-label="Close live browser"
              onClick={handleClosePane}
              className="p-1.5 rounded-lg text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l2)] transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)]"
            >
              <X className="w-4 h-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        {/* Navigation + Editable URL Bar */}
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            aria-label="Back"
            title="Back"
            disabled={!navButtonsEnabled}
            onClick={() => void runInput({ action: 'back' })}
            className="p-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            <ArrowLeft className="w-3.5 h-3.5 rtl:-scale-x-100" aria-hidden="true" />
          </button>
          <button
            type="button"
            aria-label="Forward"
            title="Forward"
            disabled={!navButtonsEnabled}
            onClick={() => void runInput({ action: 'forward' })}
            className="p-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            <ArrowRight className="w-3.5 h-3.5 rtl:-scale-x-100" aria-hidden="true" />
          </button>
          <button
            type="button"
            aria-label="Reload page"
            title="Reload page"
            disabled={!navButtonsEnabled}
            onClick={() => void runInput({ action: 'reload' })}
            className="p-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            <RotateCw
              className={`w-3.5 h-3.5 ${busyAction ? 'animate-spin' : ''}`}
              aria-hidden="true"
            />
          </button>

          <form onSubmit={handleUrlSubmit} className="flex-1 min-w-0">
            <input
              type="text"
              data-testid="browser-url-input"
              aria-label="Browser URL"
              value={urlInput}
              readOnly={!isUserControl && !isNativeDesktop}
              onChange={(e) => setUrlInput(e.target.value)}
              placeholder="https://example.com"
              className="w-full px-2.5 py-1 rounded-lg text-xs border border-[var(--border-subtle)] bg-[var(--bg-l0)] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none focus:ring-2 focus:ring-[var(--focus-ring)] read-only:opacity-80 read-only:cursor-default text-start"
            />
          </form>
        </div>

        {errorBanner && (
          <div
            role="alert"
            className="px-2.5 py-1.5 rounded-lg text-[11px] bg-red-500/10 border border-red-500/30 text-red-400"
          >
            {errorBanner}
          </div>
        )}
      </header>

      {/* Native Embedded WebView2 Viewport (Tauri Desktop) vs Remote Screenshot Fallback (Web/Mobile) */}
      {isNativeDesktop ? (
        <div
          ref={nativeViewportRef}
          data-testid="native-browser-viewport-host"
          aria-label="Embedded live browser viewport"
          className="relative flex-1 min-h-0 bg-[var(--bg-l0)]"
        >
          {isResizing && !nativeError && (
            <div
              data-testid="live-browser-resizing-placeholder"
              className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-2 p-6 text-center bg-[var(--bg-l0)] text-[var(--text-secondary)]"
            >
              <Globe className="w-6 h-6 text-[var(--accent-text)] opacity-80" aria-hidden="true" />
              <p className="text-xs font-medium">Resizing browser…</p>
            </div>
          )}
          {nativeError && (
            <div
              data-testid="live-browser-error-diagnostic"
              role="alert"
              className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 p-6 text-center bg-[var(--bg-l0)]"
            >
              <AlertTriangle className="w-7 h-7 text-[var(--danger)]" aria-hidden="true" />
              <div className="space-y-1 max-w-sm">
                <p className="text-sm font-semibold text-[var(--text-primary)]">
                  Embedded browser unavailable
                </p>
                <p className="text-xs text-[var(--text-secondary)] break-words">
                  {nativeError}
                </p>
              </div>
              <div className="flex flex-wrap items-center justify-center gap-2">
                <button
                  type="button"
                  data-testid="live-browser-retry-btn"
                  onClick={() => {
                    registeredCdpUrlRef.current = null;
                    setNativeRetryNonce((n) => n + 1);
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all"
                >
                  <RotateCw className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>Retry</span>
                </button>
                <button
                  type="button"
                  data-testid="live-browser-system-fallback-btn"
                  onClick={() => {
                    const fallbackTarget =
                      normalizeBrowserUrlInput(urlInput || state?.url || '') ||
                      'https://duckduckgo.com';
                    void openExternalUrl(fallbackTarget);
                  }}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border border-[var(--border-interactive)] bg-[var(--bg-l2)] text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
                >
                  <ExternalLink className="w-3.5 h-3.5" aria-hidden="true" />
                  <span>Open in system browser</span>
                </button>
              </div>
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="flex-1 min-h-0 overflow-auto opensolen-scrollbar bg-[var(--bg-l0)] p-3 flex items-center justify-center">
            {frameSrc ? (
              /* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- Interactive remote browser viewport when user holds control */
              <div
                data-testid="browser-viewport"
                role="application"
                aria-label={
                  isUserControl
                    ? 'Interactive Playwright browser viewport'
                    : 'Read-only live Playwright browser viewport'
                }
                // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
                tabIndex={isUserControl ? 0 : -1}
                onClick={handleViewportClick}
                onWheel={handleViewportWheel}
                onKeyDown={handleViewportKeyDown}
                className={`relative max-w-full max-h-full rounded-xl overflow-hidden border border-[var(--border-subtle)] shadow-sm bg-black/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus-ring)] ${
                  isUserControl ? 'cursor-pointer' : 'cursor-default'
                }`}
              >
                <img
                  ref={imgRef}
                  data-testid="browser-live-frame"
                  src={frameSrc}
                  alt={state?.title ? `Live view of ${state.title}` : 'Live Playwright browser frame'}
                  draggable={false}
                  className="block max-w-full max-h-full object-contain select-none"
                />
                {ripple && (
                  <span
                    key={ripple.id}
                    aria-hidden="true"
                    style={{ left: `${ripple.xPct}%`, top: `${ripple.yPct}%` }}
                    className="pointer-events-none absolute -translate-x-1/2 -translate-y-1/2 w-6 h-6 rounded-full border-2 border-[var(--accent-fill)] bg-[var(--accent-tint)] animate-ping"
                  />
                )}
              </div>
            ) : (
              <div
                data-testid="browser-viewport-empty"
                className="flex flex-col items-center justify-center gap-2 text-center px-6 py-10 text-[var(--text-muted)]"
              >
                <Loader2 className="w-5 h-5 animate-spin text-[var(--accent-text)]" aria-hidden="true" />
                <p className="text-xs font-medium text-[var(--text-secondary)]">
                  {state?.status_text || 'Connecting to live Playwright browser…'}
                </p>
                {state?.url && (
                  <p className="text-[11px] text-[var(--text-muted)] truncate max-w-xs">
                    {state.url}
                  </p>
                )}
              </div>
            )}
          </div>

          {/* Bottom Footer: Quick Input Bar (Remote Web/Mobile Fallback Only) */}
          {isUserControl ? (
            <form
              data-testid="browser-quick-input-bar"
              onSubmit={handleQuickInputSubmit}
              className="shrink-0 px-3 py-2 border-t border-[var(--border-subtle)] bg-[var(--bg-l1)] flex items-center gap-1.5"
            >
              <input
                type={maskQuickText ? 'password' : 'text'}
                data-testid="browser-quick-text-input"
                aria-label="Type into focused field"
                value={quickText}
                onChange={(e) => setQuickText(e.target.value)}
                placeholder="Type into focused field…"
                className="flex-1 min-w-0 px-2.5 py-1.5 rounded-lg text-xs border border-[var(--border-subtle)] bg-[var(--bg-l0)] text-[var(--text-primary)] placeholder:text-[var(--text-muted)] focus:outline-none focus:ring-2 focus:ring-[var(--focus-ring)] text-start"
              />
              <button
                type="button"
                aria-label={maskQuickText ? 'Show typed text' : 'Mask typed text'}
                title={maskQuickText ? 'Show typed text' : 'Mask as password'}
                onClick={() => setMaskQuickText((prev) => !prev)}
                className="p-1.5 rounded-lg border border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-secondary)] hover:text-[var(--text-primary)] hover:bg-[var(--bg-l3)] transition-colors"
              >
                {maskQuickText ? (
                  <EyeOff className="w-3.5 h-3.5" aria-hidden="true" />
                ) : (
                  <Eye className="w-3.5 h-3.5" aria-hidden="true" />
                )}
              </button>
              <button
                type="button"
                data-testid="browser-submit-enter-toggle"
                aria-pressed={submitOnSend}
                title="Press Enter after sending"
                onClick={() => setSubmitOnSend((prev) => !prev)}
                className={`inline-flex items-center gap-1 px-2 py-1.5 rounded-lg text-[11px] font-medium border transition-colors ${
                  submitOnSend
                    ? 'border-[var(--border-interactive)] bg-[var(--accent-tint)] text-[var(--accent-text)]'
                    : 'border-[var(--border-subtle)] bg-[var(--bg-l2)] text-[var(--text-muted)]'
                }`}
              >
                <CornerDownLeft className="w-3 h-3" aria-hidden="true" />
                <span>Enter</span>
              </button>
              <button
                type="submit"
                data-testid="browser-quick-send-btn"
                disabled={busyAction || (!quickText && !submitOnSend)}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-xs font-semibold bg-[var(--accent-fill)] text-[var(--accent-fill-text)] hover:brightness-110 transition-all disabled:opacity-50"
              >
                <Send className="w-3 h-3" aria-hidden="true" />
                <span>Send</span>
              </button>
            </form>
          ) : (
            <footer
              data-testid="browser-readonly-hint"
              className="shrink-0 px-3 py-2 border-t border-[var(--border-subtle)] bg-[var(--bg-l1)] text-[11px] text-[var(--text-muted)] text-center"
            >
              Live view of Playwright — click Take over control to interact
            </footer>
          )}
        </>
      )}
    </aside>
  );
};

export default LiveBrowserPane;
