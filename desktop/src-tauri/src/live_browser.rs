//! Native Child WebView2 Live Browser Manager for OpenSolen Desktop (Task S / Task X).
//!
//! Embeds a real, interactive Chromium/Edge WebView2 browser inside OpenSolen's
//! resizable right-side split pane via Tauri v2 `Window::add_child` +
//! `WebviewBuilder`, using:
//! - A dedicated isolated `data_directory` (`<app_data_dir>/browser-profile`)
//!   strictly separate from OpenSolen's `"main"` UI WebView2 profile.
//! - A dedicated loopback-only Chrome DevTools Protocol port
//!   (`--remote-debugging-port=<port> --remote-debugging-address=127.0.0.1`)
//!   so Playwright MCP can attach via `--cdp-endpoint` while the user interacts
//!   directly with the same live browser.
//!
//! Lifecycle invariants (Task X):
//! - Hiding or closing NEVER parks at negative coordinates (`-20000`) and NEVER
//!   destroys the child WebView2 on normal close or `Ctrl+R`.
//! - Instead, `hide_child_webview` zeroes the child `ICoreWebView2Controller`
//!   bounds to `(0, 0, 0, 0)`, calls `SetIsVisible(false)`, and calls `webview.hide()`
//!   (never touching `ParentWindow()`).
//! - `close_embedded_browser` hides the child and navigates it to `about:blank`
//!   while keeping it alive and reusable so reopening after close or `Ctrl+R`
//!   never hits `WebviewAlreadyExists` or profile locks.

use std::io::{Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use tauri::webview::{PageLoadEvent, WebviewBuilder};
use tauri::{AppHandle, Emitter, LogicalPosition, LogicalSize, Manager, Rect, Url, WebviewUrl};

pub const LIVE_BROWSER_LABEL: &str = "live-browser";
pub const EVENT_BROWSER_NAVIGATED: &str = "opensolen-browser-navigated";
pub const MIN_BROWSER_WIDTH: f64 = 320.0;
pub const MIN_BROWSER_HEIGHT: f64 = 240.0;

/// Connection metadata for the active embedded child WebView2 browser.
#[derive(Debug, Clone, serde::Serialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct EmbeddedBrowserInfo {
    pub cdp_port: u16,
    pub cdp_url: String,
    pub url: String,
}

/// Live navigation/title sync payload emitted to the `"main"` webview.
#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct BrowserNavigatedPayload {
    pub url: String,
    pub title: String,
}

#[derive(Debug)]
struct EmbeddedBrowserInner {
    active_label: String,
    label_gen: u64,
    cdp_port: Option<u16>,
    current_url: String,
    current_title: String,
    is_open: bool,
    is_visible: bool,
    last_bounds: Option<(f64, f64, f64, f64)>,
}

impl Default for EmbeddedBrowserInner {
    fn default() -> Self {
        Self {
            active_label: LIVE_BROWSER_LABEL.to_string(),
            label_gen: 0,
            cdp_port: None,
            current_url: String::new(),
            current_title: String::new(),
            is_open: false,
            is_visible: false,
            last_bounds: None,
        }
    }
}

/// Managed Tauri state tracking the isolated child WebView2 browser & CDP port.
#[derive(Default)]
pub struct EmbeddedBrowserState {
    inner: Mutex<EmbeddedBrowserInner>,
    session_gen: AtomicU64,
}

impl EmbeddedBrowserState {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn active_label(&self) -> String {
        self.inner
            .lock()
            .map(|g| g.active_label.clone())
            .unwrap_or_else(|_| LIVE_BROWSER_LABEL.to_string())
    }

    pub fn cdp_port(&self) -> Option<u16> {
        self.inner.lock().ok().and_then(|g| g.cdp_port)
    }

    pub fn is_open(&self) -> bool {
        self.inner.lock().map(|g| g.is_open).unwrap_or(false)
    }

    pub fn is_visible(&self) -> bool {
        self.inner.lock().map(|g| g.is_visible).unwrap_or(false)
    }

    pub fn last_bounds(&self) -> Option<(f64, f64, f64, f64)> {
        self.inner.lock().ok().and_then(|g| g.last_bounds)
    }

    pub fn record_bounds(&self, x: f64, y: f64, width: f64, height: f64) {
        if let Ok(mut guard) = self.inner.lock() {
            guard.last_bounds = Some((x, y, width, height));
        }
    }

    pub fn get_or_alloc_cdp_port(&self) -> Result<u16, String> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| "Embedded browser state lock poisoned.".to_string())?;
        if let Some(port) = guard.cdp_port {
            return Ok(port);
        }
        let port = allocate_loopback_cdp_port()?;
        guard.cdp_port = Some(port);
        Ok(port)
    }

    /// Allocates a fresh unique label (`live-browser-{gen}`) and fresh CDP port when an
    /// existing child WebView2 died and must be recreated cleanly.
    pub fn rotate_label_and_cdp_port(&self) -> Result<(String, u16), String> {
        let mut guard = self
            .inner
            .lock()
            .map_err(|_| "Embedded browser state lock poisoned.".to_string())?;
        guard.label_gen += 1;
        let next_label = format!("{LIVE_BROWSER_LABEL}-{}", guard.label_gen);
        let next_port = allocate_loopback_cdp_port()?;
        guard.active_label = next_label.clone();
        guard.cdp_port = Some(next_port);
        Ok((next_label, next_port))
    }

    pub fn get_info(&self) -> Option<EmbeddedBrowserInfo> {
        let guard = self.inner.lock().ok()?;
        let port = guard.cdp_port?;
        if !guard.is_open {
            return None;
        }
        Some(EmbeddedBrowserInfo {
            cdp_port: port,
            cdp_url: format!("http://127.0.0.1:{port}"),
            url: guard.current_url.clone(),
        })
    }

    pub fn record_opened(&self, cdp_port: u16, url: String) {
        if let Ok(mut guard) = self.inner.lock() {
            guard.cdp_port = Some(cdp_port);
            guard.current_url = url;
            guard.is_open = true;
            guard.is_visible = true;
        }
    }

    pub fn record_navigated(&self, url: String, title: Option<String>) -> BrowserNavigatedPayload {
        if let Ok(mut guard) = self.inner.lock() {
            if !url.trim().is_empty() {
                guard.current_url = url.trim().to_string();
            }
            if let Some(t) = title {
                if !t.trim().is_empty() {
                    guard.current_title = t.trim().to_string();
                }
            }
            BrowserNavigatedPayload {
                url: guard.current_url.clone(),
                title: guard.current_title.clone(),
            }
        } else {
            BrowserNavigatedPayload {
                url,
                title: title.unwrap_or_default(),
            }
        }
    }

    pub fn current_session_gen(&self) -> u64 {
        self.session_gen.load(Ordering::SeqCst)
    }

    pub fn bump_session_gen(&self) -> u64 {
        self.session_gen.fetch_add(1, Ordering::SeqCst) + 1
    }

    pub fn is_session_gen_current(&self, expected: u64) -> bool {
        self.current_session_gen() == expected
    }

    pub fn record_visible(&self, visible: bool) {
        if !visible {
            self.session_gen.fetch_add(1, Ordering::SeqCst);
        }
        if let Ok(mut guard) = self.inner.lock() {
            guard.is_visible = visible;
        }
    }

    /// Marks the browser hidden during a `main` page reload (`Ctrl+R`) while keeping
    /// the child WebView2 label and CDP port intact for seamless reuse on reopen.
    pub fn record_hidden_for_reload(&self) {
        self.session_gen.fetch_add(1, Ordering::SeqCst);
        if let Ok(mut guard) = self.inner.lock() {
            guard.is_visible = false;
            guard.is_open = false;
        }
    }

    /// Marks the browser closed while keeping the child WebView2 label and CDP port
    /// alive and reusable (navigated to `about:blank` and zero-bounded).
    pub fn record_closed(&self) {
        self.session_gen.fetch_add(1, Ordering::SeqCst);
        if let Ok(mut guard) = self.inner.lock() {
            guard.is_visible = false;
            guard.is_open = false;
            guard.current_url = "about:blank".to_string();
            guard.current_title.clear();
        }
    }
}

/// Validates that an embedded browser command is invoked strictly by the `"main"` window.
pub fn validate_embedded_browser_caller(
    window_label: &str,
    command_name: &str,
) -> Result<(), String> {
    crate::validate_main_window_caller(window_label, command_name)
}

/// Validates that a URL for the embedded browser strictly uses `http://`, `https://`,
/// or `about:blank`. Rejects `file://`, `javascript:`, `data:`, `cmd:`, and malformed URLs.
pub fn validate_embedded_browser_url(raw_url: &str) -> Result<Url, String> {
    let trimmed = raw_url.trim();
    if trimmed.is_empty() {
        return Err("Embedded browser URL cannot be empty.".to_string());
    }
    if trimmed.eq_ignore_ascii_case("about:blank") {
        return Url::parse("about:blank")
            .map_err(|_| "Failed to parse about:blank.".to_string());
    }
    let parsed = Url::parse(trimmed).map_err(|_| "Invalid embedded browser URL.".to_string())?;
    let scheme = parsed.scheme();
    if scheme != "http" && scheme != "https" {
        return Err(format!(
            "Blocked unsupported URL scheme '{scheme}': only http://, https://, and about:blank are allowed."
        ));
    }
    if parsed
        .host_str()
        .map(str::trim)
        .filter(|h| !h.is_empty())
        .is_none()
    {
        return Err("Embedded browser URL must include a valid host.".to_string());
    }
    Ok(parsed)
}

/// Validates a browser navigation action (`back`, `forward`, or `reload`).
pub fn validate_nav_action(action: &str) -> Result<&'static str, String> {
    match action.trim().to_ascii_lowercase().as_str() {
        "back" => Ok("back"),
        "forward" => Ok("forward"),
        "reload" => Ok("reload"),
        other => Err(format!(
            "Unsupported browser navigation action '{other}': expected back, forward, or reload."
        )),
    }
}

/// Reserves an ephemeral loopback TCP port on `127.0.0.1` for WebView2 CDP.
fn allocate_loopback_cdp_port() -> Result<u16, String> {
    let listener = TcpListener::bind(("127.0.0.1", 0))
        .map_err(|e| format!("Failed to allocate loopback CDP port: {e}"))?;
    let port = listener
        .local_addr()
        .map_err(|e| format!("Failed to read allocated CDP port: {e}"))?
        .port();
    drop(listener);
    if port < 1024 {
        return Err(format!("Allocated unexpected privileged CDP port {port}."));
    }
    Ok(port)
}

pub fn sanitize_bounds(
    x: f64,
    y: f64,
    width: f64,
    height: f64,
) -> (LogicalPosition<f64>, LogicalSize<f64>) {
    let sx = if x.is_finite() { x.max(0.0) } else { 0.0 };
    let sy = if y.is_finite() { y.max(0.0) } else { 0.0 };
    let sw = if width.is_finite() {
        width.max(MIN_BROWSER_WIDTH)
    } else {
        MIN_BROWSER_WIDTH
    };
    let sh = if height.is_finite() {
        height.max(MIN_BROWSER_HEIGHT)
    } else {
        MIN_BROWSER_HEIGHT
    };
    (LogicalPosition::new(sx, sy), LogicalSize::new(sw, sh))
}

/// Normalizes and clamps CSS logical bounds `(x, y, width, height)` within the parent window's
/// logical client size (`inner_size / scale_factor`).
///
/// Crucially, this NEVER multiplies `(x, y, width, height)` by `scale_factor` — Tauri's
/// `Webview::set_bounds(Rect { position: Logical, size: Logical })` performs the single
/// logical-to-physical conversion internally on Windows/macOS/Linux.
pub fn normalize_logical_bounds(
    x: f64,
    y: f64,
    width: f64,
    height: f64,
    window_physical_size: Option<(u32, u32)>,
    scale_factor: f64,
) -> (LogicalPosition<f64>, LogicalSize<f64>) {
    let (pos, size) = sanitize_bounds(x, y, width, height);
    let mut sx = pos.x;
    let mut sy = pos.y;
    let mut sw = size.width;
    let mut sh = size.height;

    if let Some((phys_w, phys_h)) = window_physical_size {
        if phys_w > 0 && phys_h > 0 {
            let scale = if scale_factor.is_finite() && scale_factor > 0.0 {
                scale_factor
            } else {
                1.0
            };
            let win_w = (phys_w as f64) / scale;
            let win_h = (phys_h as f64) / scale;
            if win_w.is_finite() && win_w >= 1.0 {
                sx = sx.clamp(0.0, (win_w - 1.0).max(0.0));
                let avail_w = (win_w - sx).max(1.0);
                sw = sw.min(avail_w);
            }
            if win_h.is_finite() && win_h >= 1.0 {
                sy = sy.clamp(0.0, (win_h - 1.0).max(0.0));
                let avail_h = (win_h - sy).max(1.0);
                sh = sh.min(avail_h);
            }
        }
    }

    (LogicalPosition::new(sx, sy), LogicalSize::new(sw, sh))
}

/// Converts logical CSS pixel bounds `(pos, size)` into physical pixel `(left, top, right, bottom)`
/// coordinates (retained for unit test coverage; child WebView2 bounds are applied strictly via
/// Tauri's single-conversion logical `set_bounds` API).
pub fn logical_to_physical_rect(
    pos: LogicalPosition<f64>,
    size: LogicalSize<f64>,
    scale_factor: f64,
) -> (i32, i32, i32, i32) {
    let scale = if scale_factor.is_finite() && scale_factor > 0.0 {
        scale_factor
    } else {
        1.0
    };
    let left = (pos.x * scale).round() as i32;
    let top = (pos.y * scale).round() as i32;
    let right = ((pos.x + size.width) * scale).round() as i32;
    let bottom = ((pos.y + size.height) * scale).round() as i32;
    (left, top, right, bottom)
}

fn make_logical_rect(pos: LogicalPosition<f64>, size: LogicalSize<f64>) -> Rect {
    Rect {
        position: tauri::Position::Logical(pos),
        size: tauri::Size::Logical(size),
    }
}

/// Guaranteed Windows child WebView2 hide on the UI thread:
/// - Sets `ICoreWebView2Controller::SetIsVisible(false)`
/// - Zeroes `ICoreWebView2Controller::SetBounds(RECT { 0, 0, 0, 0 })`
/// - Calls `webview.hide()`
///
/// NEVER calls `ShowWindow(SW_HIDE)` on `controller.ParentWindow()` (that is the main window).
pub fn hide_child_webview(webview: &tauri::Webview) {
    #[cfg(target_os = "windows")]
    {
        use windows::Win32::Foundation::RECT;
        let _ = webview.with_webview(move |wv| unsafe {
            let controller = wv.controller();
            let _ = controller.SetIsVisible(false);
            let _ = controller.SetBounds(RECT {
                left: 0,
                top: 0,
                right: 0,
                bottom: 0,
            });
        });
    }
    let _ = webview.hide();
}

/// Applies single-source-of-truth logical bounds via Tauri's `Webview::set_bounds`
/// (clamped within the parent window's logical client size so DPI scaling is never doubled
/// and the child WebView2 cannot shift off-screen), then optionally shows it.
fn apply_child_bounds_and_visibility(
    parent_window: Option<&tauri::Window>,
    webview: &tauri::Webview,
    pos: LogicalPosition<f64>,
    size: LogicalSize<f64>,
    show: bool,
) -> Result<(), String> {
    let (window_phys_size, scale) = match parent_window {
        Some(w) => {
            let phys = w.inner_size().ok().map(|s| (s.width, s.height));
            let sf = w.scale_factor().ok().unwrap_or(1.0);
            (phys, sf)
        }
        None => (None, 1.0),
    };
    let (clamped_pos, clamped_size) =
        normalize_logical_bounds(pos.x, pos.y, size.width, size.height, window_phys_size, scale);

    webview
        .set_bounds(make_logical_rect(clamped_pos, clamped_size))
        .map_err(|e| format!("Failed to update embedded browser bounds: {e}"))?;

    if show {
        #[cfg(target_os = "windows")]
        {
            let _ = webview.with_webview(move |wv| unsafe {
                let _ = wv.controller().SetIsVisible(true);
            });
        }
        let _ = webview.show();
    }
    Ok(())
}

/// Hides the active embedded child WebView2 if it exists (without destroying it).
pub fn hide_embedded_browser_if_present(app: &AppHandle, state: &Arc<EmbeddedBrowserState>) {
    let label = state.active_label();
    if let Some(wv) = app.get_webview(&label) {
        hide_child_webview(&wv);
    }
}

/// Hides the embedded child WebView2 on `"main"` page reload (`Ctrl+R`) without
/// destroying it or permanently invalidating subsequent `open_embedded_browser` calls.
pub fn hide_embedded_browser_for_reload(app: &AppHandle, state: &Arc<EmbeddedBrowserState>) {
    state.record_hidden_for_reload();
    hide_embedded_browser_if_present(app, state);
}

/// Probes `http://127.0.0.1:<port>/json/version` once to check if WebView2's CDP server is listening.
pub fn is_cdp_endpoint_ready(port: u16) -> bool {
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let timeout = Duration::from_millis(250);
    let mut stream = match TcpStream::connect_timeout(&addr, timeout) {
        Ok(s) => s,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));
    let req = format!(
        "GET /json/version HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let mut buf = [0u8; 512];
    match stream.read(&mut buf) {
        Ok(n) if n > 0 => {
            let head = String::from_utf8_lossy(&buf[..n]);
            head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")
        }
        _ => false,
    }
}

/// Polls `http://127.0.0.1:<port>/json/version` until ready or `timeout` elapses.
pub fn wait_for_cdp_endpoint_ready(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    loop {
        if is_cdp_endpoint_ready(port) {
            return true;
        }
        let now = Instant::now();
        if now >= deadline {
            return false;
        }
        let remaining = deadline.saturating_duration_since(now);
        std::thread::sleep(Duration::from_millis(120).min(remaining));
    }
}

fn resolve_browser_profile_dir(
    app: &AppHandle,
    fallback_root: &std::path::Path,
) -> Result<PathBuf, String> {
    let base = app
        .path()
        .app_data_dir()
        .unwrap_or_else(|_| fallback_root.join("data"));
    let profile_dir = base.join("browser-profile");
    if let Err(primary_err) = std::fs::create_dir_all(&profile_dir) {
        let fallback_dir = fallback_root.join("data").join("browser-profile");
        std::fs::create_dir_all(&fallback_dir).map_err(|fallback_err| {
            format!(
                "Failed to create browser profile directory '{}' ({primary_err}) and fallback '{}' ({fallback_err}).",
                profile_dir.display(),
                fallback_dir.display()
            )
        })?;
        return Ok(fallback_dir);
    }
    Ok(profile_dir)
}

fn emit_browser_navigated(app: &AppHandle, payload: &BrowserNavigatedPayload) {
    let _ = app.emit_to("main", EVENT_BROWSER_NAVIGATED, payload);
}

/// Opens (or reuses, updates bounds & shows) the isolated child WebView2 inside `"main"`.
pub fn open_or_update_embedded_browser(
    parent_window: &tauri::Window,
    app: &AppHandle,
    fallback_root: &std::path::Path,
    state: &Arc<EmbeddedBrowserState>,
    raw_url: &str,
    x: f64,
    y: f64,
    width: f64,
    height: f64,
) -> Result<(EmbeddedBrowserInfo, u64), String> {
    let target_url = if raw_url.trim().is_empty() {
        validate_embedded_browser_url("about:blank")?
    } else {
        validate_embedded_browser_url(raw_url)?
    };
    let (pos, size) = sanitize_bounds(x, y, width, height);
    state.record_bounds(pos.x, pos.y, size.width, size.height);
    let mut cdp_port = state.get_or_alloc_cdp_port()?;
    let mut active_label = state.active_label();
    let open_gen = state.bump_session_gen();

    if let Some(existing) = app.get_webview(&active_label) {
        // Reuse existing child webview without calling add_child again!
        let bounds_ok =
            apply_child_bounds_and_visibility(Some(parent_window), &existing, pos, size, true).is_ok();
        let url_ok = existing.url().is_ok();
        let cdp_alive = is_cdp_endpoint_ready(cdp_port);

        if bounds_ok && url_ok && (cdp_alive || existing.navigate(target_url.clone()).is_ok()) {
            if !raw_url.trim().is_empty() {
                let should_nav = existing
                    .url()
                    .ok()
                    .map(|cur| cur.as_str() != target_url.as_str())
                    .unwrap_or(true);
                if should_nav {
                    let _ = existing.navigate(target_url.clone());
                }
            }
            state.record_opened(cdp_port, target_url.to_string());
            return Ok((
                EmbeddedBrowserInfo {
                    cdp_port,
                    cdp_url: format!("http://127.0.0.1:{cdp_port}"),
                    url: target_url.to_string(),
                },
                open_gen,
            ));
        }

        // Child webview somehow died: destroy cleanly and recreate with a fresh unique label & CDP port.
        let _ = existing.close();
        let (next_label, next_port) = state.rotate_label_and_cdp_port()?;
        active_label = next_label;
        cdp_port = next_port;
    }

    let profile_dir = resolve_browser_profile_dir(app, fallback_root)?;
    let cdp_args = format!(
        "--remote-debugging-port={cdp_port} --remote-debugging-address=127.0.0.1"
    );

    let app_for_nav = app.clone();
    let state_for_nav = Arc::clone(state);
    let app_for_load = app.clone();
    let state_for_load = Arc::clone(state);
    let app_for_title = app.clone();
    let state_for_title = Arc::clone(state);

    let builder = WebviewBuilder::new(active_label, WebviewUrl::External(target_url.clone()))
        .data_directory(profile_dir)
        .additional_browser_args(&cdp_args)
        .on_navigation(move |nav_url| {
            let allowed = matches!(nav_url.scheme(), "http" | "https")
                || nav_url.as_str().eq_ignore_ascii_case("about:blank");
            if allowed && state_for_nav.is_open() {
                let payload = state_for_nav.record_navigated(nav_url.to_string(), None);
                emit_browser_navigated(&app_for_nav, &payload);
            }
            allowed
        })
        .on_page_load(move |_wv, load_payload| {
            if matches!(load_payload.event(), PageLoadEvent::Finished) && state_for_load.is_open() {
                let payload =
                    state_for_load.record_navigated(load_payload.url().to_string(), None);
                emit_browser_navigated(&app_for_load, &payload);
            }
        })
        .on_document_title_changed(move |wv, title| {
            if state_for_title.is_open() {
                let cur_url = wv.url().ok().map(|u| u.to_string()).unwrap_or_default();
                let payload = state_for_title.record_navigated(cur_url, Some(title));
                emit_browser_navigated(&app_for_title, &payload);
            }
        });

    let child_wv = parent_window
        .add_child(builder, pos, size)
        .map_err(|e| format!("Failed to create embedded live-browser child webview: {e}"))?;

    // Explicitly apply DPI-consistent bounds and show after creation so WebView2 never starts hidden or 0x0.
    let _ = apply_child_bounds_and_visibility(Some(parent_window), &child_wv, pos, size, true);

    state.record_opened(cdp_port, target_url.to_string());
    Ok((
        EmbeddedBrowserInfo {
            cdp_port,
            cdp_url: format!("http://127.0.0.1:{cdp_port}"),
            url: target_url.to_string(),
        },
        open_gen,
    ))
}

pub fn update_embedded_browser_bounds(
    parent_window: &tauri::Window,
    app: &AppHandle,
    state: &Arc<EmbeddedBrowserState>,
    x: f64,
    y: f64,
    width: f64,
    height: f64,
) -> Result<(), String> {
    let (pos, size) = sanitize_bounds(x, y, width, height);
    state.record_bounds(pos.x, pos.y, size.width, size.height);
    // Do not un-zero a hidden child WebView2 while dragging a resizer or showing a modal overlay.
    if !state.is_visible() {
        return Ok(());
    }
    let label = state.active_label();
    if let Some(wv) = app.get_webview(&label) {
        apply_child_bounds_and_visibility(Some(parent_window), &wv, pos, size, false)?;
    }
    Ok(())
}

pub fn update_embedded_browser_visible(
    parent_window: &tauri::Window,
    app: &AppHandle,
    state: &Arc<EmbeddedBrowserState>,
    visible: bool,
) -> Result<(), String> {
    state.record_visible(visible);
    let label = state.active_label();
    if let Some(wv) = app.get_webview(&label) {
        if visible {
            if let Some((bx, by, bw, bh)) = state.last_bounds() {
                let (pos, size) = sanitize_bounds(bx, by, bw, bh);
                let _ = apply_child_bounds_and_visibility(Some(parent_window), &wv, pos, size, true);
            } else {
                #[cfg(target_os = "windows")]
                {
                    let _ = wv.with_webview(move |child| unsafe {
                        let _ = child.controller().SetIsVisible(true);
                    });
                }
                let _ = wv.show();
            }
        } else {
            hide_child_webview(&wv);
        }
    }
    Ok(())
}

pub fn navigate_embedded_browser(
    app: &AppHandle,
    state: &Arc<EmbeddedBrowserState>,
    raw_url: &str,
) -> Result<EmbeddedBrowserInfo, String> {
    let parsed = validate_embedded_browser_url(raw_url)?;
    let cdp_port = state.get_or_alloc_cdp_port()?;
    let label = state.active_label();
    if let Some(wv) = app.get_webview(&label) {
        wv.navigate(parsed.clone())
            .map_err(|e| format!("Failed to navigate embedded browser: {e}"))?;
    }
    let payload = state.record_navigated(parsed.to_string(), None);
    emit_browser_navigated(app, &payload);
    Ok(EmbeddedBrowserInfo {
        cdp_port,
        cdp_url: format!("http://127.0.0.1:{cdp_port}"),
        url: parsed.to_string(),
    })
}

pub fn run_embedded_browser_nav_action(
    app: &AppHandle,
    state: &Arc<EmbeddedBrowserState>,
    action: &str,
) -> Result<(), String> {
    let validated = validate_nav_action(action)?;
    let label = state.active_label();
    if let Some(wv) = app.get_webview(&label) {
        match validated {
            "back" => wv
                .eval("window.history.back()")
                .map_err(|e| format!("Failed to navigate back: {e}"))?,
            "forward" => wv
                .eval("window.history.forward()")
                .map_err(|e| format!("Failed to navigate forward: {e}"))?,
            "reload" => wv
                .reload()
                .map_err(|e| format!("Failed to reload embedded browser: {e}"))?,
            _ => {}
        }
    }
    Ok(())
}

/// Hides the child WebView2 (zero-bounds + `SetIsVisible(false)` + `hide()`) and navigates it
/// to `about:blank` while keeping the child WebView2 alive and reusable.
pub fn hide_and_close_embedded_browser(
    app: &AppHandle,
    state: &Arc<EmbeddedBrowserState>,
) -> Result<(), String> {
    state.record_closed();
    let label = state.active_label();
    if let Some(wv) = app.get_webview(&label) {
        hide_child_webview(&wv);
        if let Ok(blank) = Url::parse("about:blank") {
            let _ = wv.navigate(blank);
        }
    }
    Ok(())
}
