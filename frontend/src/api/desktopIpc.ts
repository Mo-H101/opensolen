/**
 * Module-private desktop IPC bootstrap closure for OpenSolen v2.0 (Milestone 2.1).
 *
 * Security invariants:
 * - On Tauri v2 desktop boot, calls `invoke("get_desktop_bootstrap")` ONCE.
 * - Stores `{ apiBaseUrl, ipcToken, ipcHeader }` strictly inside this
 *   module-private ES closure — NEVER on `window`, `globalThis`,
 *   `localStorage`, or `sessionStorage`.
 * - Performs one boot-time `POST /api/auth/desktop-exchange` with the ephemeral
 *   IPC token header to mint the `HttpOnly; SameSite=Strict` desktop cookie so
 *   `<img>` and media tags can load `/api/files/{id}/content` without exposing
 *   `ipcToken` to DOM or URLs.
 */

export interface DesktopBootstrapPayload {
  apiBaseUrl: string;
  ipcToken: string;
  ipcHeader: string;
}

interface TauriEventPayload<T> {
  payload: T;
}

interface TauriInvokeRuntime {
  core?: {
    invoke?: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
  };
  event?: {
    listen?: <T>(
      event: string,
      handler: (event: TauriEventPayload<T>) => void
    ) => Promise<() => void>;
  };
}

interface TauriInternalsRuntime {
  invoke?: <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
}

// Strictly module-private state (never exported or attached to global objects)
let _bootstrapState: DesktopBootstrapPayload | null = null;
let _bootstrapPromise: Promise<DesktopBootstrapPayload | null> | null = null;
let _exchangeDone = false;
let _lastActiveWorkKey: string | null = null;
let _lastBootstrapError: string | null = null;

function getTauriInvoke(): (<T>(cmd: string, args?: Record<string, unknown>) => Promise<T>) | null {
  if (typeof window === 'undefined') {
    return null;
  }
  const win = window as unknown as {
    __TAURI__?: TauriInvokeRuntime;
    __TAURI_INTERNALS__?: TauriInternalsRuntime;
  };
  if (typeof win.__TAURI__?.core?.invoke === 'function') {
    return win.__TAURI__.core.invoke.bind(win.__TAURI__.core);
  }
  if (typeof win.__TAURI_INTERNALS__?.invoke === 'function') {
    return win.__TAURI_INTERNALS__.invoke.bind(win.__TAURI_INTERNALS__);
  }
  return null;
}

export function isTauriDesktopRuntime(): boolean {
  if (typeof window === 'undefined') {
    return false;
  }
  return (
    getTauriInvoke() !== null ||
    '__TAURI_INTERNALS__' in window ||
    '__TAURI__' in window
  );
}

export function isTauriDesktop(): boolean {
  return isTauriDesktopRuntime();
}

function extractPortLabel(apiBaseUrl: string): string {
  const match = apiBaseUrl.match(/:(\d+)(?:\/|$)/);
  return match ? ` on :${match[1]}` : '';
}

async function performDesktopCookieExchange(state: DesktopBootstrapPayload): Promise<boolean> {
  if (_exchangeDone) return true;
  const base = state.apiBaseUrl.replace(/\/+$/, '');
  const exchangeUrl = base ? `${base}/api/auth/desktop-exchange` : '/api/auth/desktop-exchange';
  try {
    const res = await fetch(exchangeUrl, {
      method: 'POST',
      credentials: 'include',
      headers: {
        [state.ipcHeader]: state.ipcToken,
      },
    });
    if (res.ok) {
      _exchangeDone = true;
      _lastBootstrapError = null;
      return true;
    }
    _lastBootstrapError = `desktop-exchange HTTP ${res.status}`;
    console.warn(
      `[OpenSolen Desktop] desktop-exchange returned HTTP ${res.status}; falling back to IPC header auth.`
    );
    return false;
  } catch (err) {
    // Non-fatal: subsequent API requests still carry the module-private IPC header
    const detail = err instanceof Error ? err.message : String(err);
    _lastBootstrapError = `Backend unreachable${extractPortLabel(base)} (${detail})`;
    console.warn(`[OpenSolen Desktop] desktop-exchange request failed: ${detail}`);
    return false;
  }
}

/**
 * Initialize desktop IPC bootstrap once (idempotent). Returns `true` if running
 * in Tauri desktop mode with an active ephemeral IPC token, `false` otherwise.
 * Never returns the raw `ipcToken` to callers outside this module.
 */
export async function initDesktopBootstrap(): Promise<boolean> {
  if (_bootstrapState) {
    if (!_exchangeDone) {
      await performDesktopCookieExchange(_bootstrapState);
    }
    return true;
  }
  if (_bootstrapPromise) {
    const resolved = await _bootstrapPromise;
    return resolved !== null;
  }

  const invoke = getTauriInvoke();
  if (!invoke) {
    return false;
  }

  _bootstrapPromise = (async () => {
    try {
      const payload = await invoke<DesktopBootstrapPayload>('get_desktop_bootstrap');
      if (
        !payload ||
        typeof payload.ipcToken !== 'string' ||
        !payload.ipcToken.trim() ||
        typeof payload.ipcHeader !== 'string' ||
        !payload.ipcHeader.trim()
      ) {
        _lastBootstrapError = 'get_desktop_bootstrap returned an incomplete payload';
        console.warn('[OpenSolen Desktop] get_desktop_bootstrap returned an incomplete payload.');
        return null;
      }
      const normalized: DesktopBootstrapPayload = {
        apiBaseUrl: typeof payload.apiBaseUrl === 'string'
          ? payload.apiBaseUrl.trim().replace(/\/+$/, '')
          : '',
        ipcToken: payload.ipcToken.trim(),
        ipcHeader: payload.ipcHeader.trim(),
      };
      _bootstrapState = normalized;
      await performDesktopCookieExchange(normalized);
      return normalized;
    } catch (err) {
      const detail = err instanceof Error ? err.message : String(err);
      _lastBootstrapError = `get_desktop_bootstrap failed: ${detail}`;
      console.warn(`[OpenSolen Desktop] get_desktop_bootstrap IPC failed: ${detail}`);
      return null;
    } finally {
      _bootstrapPromise = null;
    }
  })();

  const result = await _bootstrapPromise;
  return result !== null;
}

/**
 * Force a fresh desktop IPC bootstrap + cookie exchange (e.g. after Tray
 * Restart Services invalidates the previous backend's session cookie/token).
 */
export async function reinitDesktopBootstrap(): Promise<boolean> {
  _bootstrapState = null;
  _bootstrapPromise = null;
  _exchangeDone = false;
  _lastBootstrapError = null;
  const ok = await initDesktopBootstrap();
  return ok && _exchangeDone;
}

export function getLastDesktopBootstrapError(): string | null {
  return _lastBootstrapError;
}

export interface StartupServiceStateSnapshot {
  state: string;
  detail: string;
  port: number;
  managed: boolean;
}

export interface StartupStatusSnapshot {
  freellmapi: StartupServiceStateSnapshot;
  backend: StartupServiceStateSnapshot;
  backend_ready: boolean;
  warning?: string | null;
  error?: string | null;
  opensolen_root?: string;
  logs_dir?: string;
}

/** Query live backend/router process status from the Tauri ServiceSupervisor. */
export async function getDesktopStartupStatus(): Promise<StartupStatusSnapshot | null> {
  const invoke = getTauriInvoke();
  if (!invoke) return null;
  try {
    return await invoke<StartupStatusSnapshot>('get_startup_status');
  } catch {
    return null;
  }
}

/** Trigger the Tauri ServiceSupervisor to respawn failed or stopped services. */
export async function retryDesktopServices(): Promise<void> {
  const invoke = getTauriInvoke();
  if (!invoke) return;
  await invoke<void>('retry_services');
}

export function getDesktopApiBaseUrl(): string | null {
  return _bootstrapState?.apiBaseUrl || null;
}

export function applyDesktopIpcHeaders(headers: Headers): void {
  if (_bootstrapState && !headers.has(_bootstrapState.ipcHeader)) {
    headers.set(_bootstrapState.ipcHeader, _bootstrapState.ipcToken);
  }
}

export function hasDesktopBootstrap(): boolean {
  return _bootstrapState !== null;
}

/**
 * Sync the native Win32/Tauri titlebar theme when running in desktop mode.
 * Clean no-op in browser and unit-test environments.
 */
export async function syncDesktopWindowTheme(dark: boolean): Promise<void> {
  const invoke = getTauriInvoke();
  if (!invoke) {
    return;
  }
  try {
    await invoke<void>('set_window_theme', { dark });
  } catch {
    // Non-fatal: UI theme still updates even if native titlebar IPC fails
  }
}

/**
 * Report active SSE stream count and TTS playback state to the Tauri desktop
 * power manager so WebView2 `TrySuspend()` never interrupts live streams or audio.
 * Deduplicates identical consecutive transitions and is a safe no-op in browser mode.
 */
export async function syncDesktopActiveWork(
  activeStreams: number,
  ttsPlaying: boolean
): Promise<void> {
  const normalizedStreams = Math.max(
    0,
    Math.floor(Number.isFinite(activeStreams) ? activeStreams : 0)
  );
  const normalizedTts = Boolean(ttsPlaying);
  const nextKey = `${normalizedStreams}:${normalizedTts ? 1 : 0}`;
  if (_lastActiveWorkKey === nextKey) {
    return;
  }

  const invoke = getTauriInvoke();
  if (!invoke) {
    return;
  }

  _lastActiveWorkKey = nextKey;
  try {
    await invoke<void>('set_desktop_active_work', {
      activeStreams: normalizedStreams,
      ttsPlaying: normalizedTts,
    });
  } catch {
    // Reset cached key on failure so the next transition retries cleanly
    _lastActiveWorkKey = null;
  }
}

/**
 * Request Tauri to restart background backend/router services off-thread.
 * Returns `{ restarted: true, mode: 'desktop' }` in Tauri mode or
 * `{ restarted: false, mode: 'browser', message }` in browser mode.
 */
export interface DesktopRestartServicesPayload {
  restarted?: boolean;
  backendReady?: boolean;
  backendUrl?: string;
  message?: string;
}

export async function restartDesktopServices(): Promise<{
  restarted: boolean;
  mode: 'desktop' | 'browser';
  message: string;
}> {
  const invoke = getTauriInvoke();
  if (!invoke) {
    return {
      restarted: false,
      mode: 'browser',
      message: 'Restart services manually in browser mode to apply server-level changes.',
    };
  }
  try {
    const RESTART_TIMEOUT_MS = 40_000;
    const payload = await Promise.race<DesktopRestartServicesPayload | void>([
      invoke<DesktopRestartServicesPayload | void>('restart_services'),
      new Promise<never>((_, reject) =>
        window.setTimeout(
          () => reject(new Error('Service restart timed out. Please check desktop logs and try again.')),
          RESTART_TIMEOUT_MS
        )
      ),
    ]);
    // Reset cached desktop bootstrap so fresh ephemeral IPC credentials are fetched on reload
    _bootstrapState = null;
    _exchangeDone = false;
    if (payload && typeof payload === 'object') {
      return {
        restarted: payload.restarted !== false,
        mode: 'desktop',
        message: payload.message || 'OpenSolen services restarted cleanly.',
      };
    }
    return {
      restarted: true,
      mode: 'desktop',
      message: 'OpenSolen services restarted cleanly.',
    };
  } catch (err) {
    return {
      restarted: false,
      mode: 'desktop',
      message: err instanceof Error ? err.message : String(err || 'Service restart failed.'),
    };
  }
}

export interface DesktopPdfExportResult {
  exported: boolean;
  mode: 'desktop' | 'browser';
  path: string | null;
  message: string;
}

/**
 * Export script-free print HTML to a native PDF via Tauri's hidden WebView2
 * `export_pdf_from_html` command in desktop mode, or open the print-ready HTML
 * document cleanly in browser mode.
 */
export async function exportHtmlToDesktopPdf(
  html: string,
  suggestedFilename: string,
  a4Paper = true
): Promise<DesktopPdfExportResult> {
  const safeName = (suggestedFilename || 'opensolen-export.pdf').trim() || 'opensolen-export.pdf';
  const invoke = getTauriInvoke();
  if (invoke) {
    try {
      const savedPath = await invoke<string>('export_pdf_from_html', {
        html,
        suggestedFilename: safeName,
        a4Paper,
      });
      return {
        exported: true,
        mode: 'desktop',
        path: typeof savedPath === 'string' && savedPath.trim() ? savedPath : null,
        message: savedPath ? `Saved PDF to ${savedPath}` : 'Saved PDF successfully.',
      };
    } catch (err) {
      return {
        exported: false,
        mode: 'desktop',
        path: null,
        message: err instanceof Error ? err.message : 'Native PDF export failed.',
      };
    }
  }

  // Browser mode fallback: open print-ready HTML via Blob URL (or download if popup blocked)
  if (typeof window !== 'undefined' && typeof Blob !== 'undefined' && typeof URL !== 'undefined') {
    const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
    const blobUrl = URL.createObjectURL(blob);
    const opened = typeof window.open === 'function'
      ? window.open(blobUrl, '_blank', 'noopener,noreferrer')
      : null;
    if (!opened && typeof document !== 'undefined') {
      const a = document.createElement('a');
      a.href = blobUrl;
      a.download = safeName.replace(/\.pdf$/i, '.html');
      a.rel = 'noopener noreferrer';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
    }
    window.setTimeout(() => {
      try {
        URL.revokeObjectURL(blobUrl);
      } catch {
        // ignore
      }
    }, 60_000);
  }

  return {
    exported: true,
    mode: 'browser',
    path: null,
    message: 'Opened print-ready PDF view (use Print -> Save as PDF).',
  };
}

/**
 * Open a validated external `http://` or `https://` URL in the OS default browser
 * via Tauri's `open_external_url` command. Returns `true` if handled natively.
 */
export async function openDesktopExternalUrl(url: string): Promise<boolean> {
  const invoke = getTauriInvoke();
  if (!invoke) {
    return false;
  }
  try {
    await invoke<void>('open_external_url', { url });
    return true;
  } catch {
    return false;
  }
}

/**
 * Open a session-exported `.pdf`, `.md`, or `.txt` file in the OS default viewer
 * via Tauri's `open_exported_file` command. Returns `true` if handled natively.
 */
export async function openDesktopExportedFile(path: string): Promise<boolean> {
  const invoke = getTauriInvoke();
  if (!invoke || !path.trim()) {
    return false;
  }
  try {
    await invoke<void>('open_exported_file', { path });
    return true;
  } catch {
    return false;
  }
}

/**
 * Open the native Windows Select Folder dialog via Tauri's `pick_workspace_folder`
 * command. Returns the selected folder path, or `null` if cancelled or running in browser mode.
 */
export async function pickDesktopWorkspaceFolder(): Promise<string | null> {
  const invoke = getTauriInvoke();
  if (!invoke) {
    return null;
  }
  try {
    const selected = await invoke<string | null>('pick_workspace_folder');
    if (typeof selected === 'string' && selected.trim()) {
      return selected.trim();
    }
    return null;
  } catch {
    return null;
  }
}

export interface EmbeddedBrowserInfo {
  cdpPort: number;
  cdpUrl: string;
  url: string;
}

export interface BrowserNavigatedEvent {
  url: string;
  title: string;
}

export async function openEmbeddedBrowser(
  url: string,
  x: number,
  y: number,
  width: number,
  height: number
): Promise<EmbeddedBrowserInfo | null> {
  const invoke = getTauriInvoke();
  if (!invoke) return null;
  return invoke<EmbeddedBrowserInfo>('open_embedded_browser', {
    url,
    x,
    y,
    width,
    height,
  });
}

export async function setEmbeddedBrowserBounds(
  x: number,
  y: number,
  width: number,
  height: number
): Promise<void> {
  const invoke = getTauriInvoke();
  if (!invoke) return;
  await invoke<void>('set_embedded_browser_bounds', { x, y, width, height });
}

export async function setEmbeddedBrowserVisible(visible: boolean): Promise<void> {
  const invoke = getTauriInvoke();
  if (!invoke) return;
  await invoke<void>('set_embedded_browser_visible', { visible });
}

export async function embeddedBrowserNavigate(url: string): Promise<EmbeddedBrowserInfo | null> {
  const invoke = getTauriInvoke();
  if (!invoke) return null;
  return invoke<EmbeddedBrowserInfo>('embedded_browser_navigate', { url });
}

export async function embeddedBrowserNavAction(
  action: 'back' | 'forward' | 'reload'
): Promise<void> {
  const invoke = getTauriInvoke();
  if (!invoke) return;
  await invoke<void>('embedded_browser_nav_action', { action });
}

export async function closeEmbeddedBrowser(): Promise<void> {
  const invoke = getTauriInvoke();
  if (!invoke) return;
  await invoke<void>('close_embedded_browser');
}

export async function getEmbeddedBrowserCdpInfo(): Promise<EmbeddedBrowserInfo | null> {
  const invoke = getTauriInvoke();
  if (!invoke) return null;
  return invoke<EmbeddedBrowserInfo | null>('get_embedded_browser_cdp_info');
}

export async function listenEmbeddedBrowserNavigated(
  handler: (payload: BrowserNavigatedEvent) => void
): Promise<(() => void) | null> {
  if (typeof window === 'undefined') return null;
  const win = window as unknown as { __TAURI__?: TauriInvokeRuntime };
  const listenFn = win.__TAURI__?.event?.listen;
  if (typeof listenFn !== 'function') return null;
  try {
    return await listenFn<BrowserNavigatedEvent>('opensolen-browser-navigated', (evt) => {
      if (evt && evt.payload) {
        handler(evt.payload);
      }
    });
  } catch {
    return null;
  }
}

export async function listenDesktopServicesRestarted(
  handler: () => void
): Promise<(() => void) | null> {
  if (typeof window === 'undefined') return null;
  const win = window as unknown as { __TAURI__?: TauriInvokeRuntime };
  const listenFn = win.__TAURI__?.event?.listen;
  if (typeof listenFn !== 'function') return null;
  try {
    return await listenFn<unknown>('opensolen-services-restarted', () => {
      handler();
    });
  } catch {
    return null;
  }
}

export interface UpdateCapabilitiesSnapshot {
  canSelfUpdate: boolean;
  managedBy: string | null;
  guidanceUrl: string;
  autoCheck: boolean;
  requireSignedVersion: boolean;
  currentVersion: string;
}

export interface DesktopUpdateCheckResult {
  status: 'up_to_date' | 'available' | 'managed' | 'offline' | string;
  currentVersion: string;
  availableVersion: string | null;
  releaseNotes: string | null;
  downloadUrl: string | null;
  message: string;
  canSelfUpdate: boolean;
  managedBy: string | null;
  guidanceUrl: string;
}

export interface DesktopUpdateDownloadResult {
  downloaded: boolean;
  version: string;
  verifiedSignature: boolean;
  message: string;
}

export interface DesktopUpdateInstallResult {
  started: boolean;
  walCheckpointed: boolean;
  message: string;
}

export async function getDesktopAppVersion(): Promise<string | null> {
  const invoke = getTauriInvoke();
  if (!invoke) return null;
  try {
    const version = await invoke<string>('get_app_version');
    return typeof version === 'string' && version.trim() ? version.trim() : null;
  } catch {
    return null;
  }
}

export async function getDesktopUpdateCapabilities(): Promise<UpdateCapabilitiesSnapshot | null> {
  const invoke = getTauriInvoke();
  if (!invoke) return null;
  try {
    return await invoke<UpdateCapabilitiesSnapshot>('get_update_capabilities');
  } catch {
    return null;
  }
}

export async function checkDesktopForUpdate(): Promise<DesktopUpdateCheckResult | null> {
  const invoke = getTauriInvoke();
  if (!invoke) return null;
  try {
    return await invoke<DesktopUpdateCheckResult>('check_for_update');
  } catch {
    return null;
  }
}

export async function downloadDesktopUpdate(
  version?: string
): Promise<DesktopUpdateDownloadResult | null> {
  const invoke = getTauriInvoke();
  if (!invoke) return null;
  return invoke<DesktopUpdateDownloadResult>('download_update', {
    version: version ?? null,
  });
}

export async function installDesktopDownloadedUpdate(): Promise<DesktopUpdateInstallResult | null> {
  const invoke = getTauriInvoke();
  if (!invoke) return null;
  return invoke<DesktopUpdateInstallResult>('install_downloaded_update');
}

export async function listenDesktopUpdateProgress(
  handler: (payload: { percent: number; version?: string }) => void
): Promise<(() => void) | null> {
  if (typeof window === 'undefined') return null;
  const win = window as unknown as { __TAURI__?: TauriInvokeRuntime };
  const listenFn = win.__TAURI__?.event?.listen;
  if (typeof listenFn !== 'function') return null;
  try {
    return await listenFn<{ percent: number; version?: string }>(
      'opensolen-update-progress',
      (evt) => {
        if (evt && evt.payload) {
          handler(evt.payload);
        }
      }
    );
  } catch {
    return null;
  }
}

export async function openDesktopLogsFolder(): Promise<boolean> {
  const invoke = getTauriInvoke();
  if (!invoke) return false;
  try {
    await invoke<void>('open_logs_folder');
    return true;
  } catch {
    return false;
  }
}

/** Test-only reset helper for Vitest isolation. */
export function resetDesktopBootstrapForTests(): void {
  _bootstrapState = null;
  _bootstrapPromise = null;
  _exchangeDone = false;
  _lastActiveWorkKey = null;
  _lastBootstrapError = null;
}
