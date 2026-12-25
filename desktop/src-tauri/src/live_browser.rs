//! Native Child WebView2 Live Browser Manager for OpenSolen Desktop (Task S).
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
pub const OFFSCREEN_PARK_X: f64 = -20000.0;
pub const OFFSCREEN_PARK_Y: f64 = -20000.0;
pub const OFFSCREEN_PARK_SIZE: f64 = 1.0;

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

#[derive(Debug, Default)]
struct EmbeddedBrowserInner {
    cdp_port: Option<u16>,
    current_url: String,
    current_title: String,
    is_open: bool,
    is_visible: bool,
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

    pub fn record_closed(&self) {
        self.session_gen.fetch_add(1, Ordering::SeqCst);
        if let Ok(mut guard) = self.inner.lock() {
            guard.is_visible = false;
            guard.is_open = false;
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

fn make_logical_rect(pos: LogicalPosition<f64>, size: LogicalSize<f64>) -> Rect {
    Rect {
        position: pos.into(),
        size: size.into(),
    }
}

/// Returns off-screen park bounds `(-20000, -20000, 1x1)` used to ensure a hidden
/// child WebView2 HWND can never visually paint or intercept pointer events.
pub fn offscreen_park_bounds() -> (LogicalPosition<f64>, LogicalSize<f64>) {
    (
        LogicalPosition::new(OFFSCREEN_PARK_X, OFFSCREEN_PARK_Y),
        LogicalSize::new(OFFSCREEN_PARK_SIZE, OFFSCREEN_PARK_SIZE),
    )
}

fn offscreen_park_rect() -> Rect {
    let (pos, size) = offscreen_park_bounds();
    make_logical_rect(pos, size)
}

/// Forces both Tauri webview visibility and native Windows `ICoreWebView2Controller::SetIsVisible`.
pub fn apply_native_visibility(webview: &tauri::Webview, visible: bool) {
    if visible {
        let _ = webview.show();
    } else {
        let _ = webview.hide();
    }
    #[cfg(target_os = "windows")]
    {
        let _ = webview.with_webview(move |wv| unsafe {
            let _ = wv.controller().SetIsVisible(visible);
        });
    }
}

/// Immediately hides and parks a child WebView2 off-screen.
pub fn park_webview_offscreen(webview: &tauri::Webview) {
    apply_native_visibility(webview, false);
    let _ = webview.set_bounds(offscreen_park_rect());
}

/// Hides and parks the embedded `live-browser` child WebView2 if it exists.
pub fn park_embedded_browser_if_present(app: &AppHandle) {
    if let Some(wv) = app.get_webview(LIVE_BROWSER_LABEL) {
        park_webview_offscreen(&wv);
    }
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

fn resolve_browser_profile_dir(app: &AppHandle, fallback_root: &std::path::Path) -> Result<PathBuf, String> {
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

/// Opens (or updates & shows) the isolated `"live-browser"` child WebView2 inside `"main"`.
pub fn open_or_update_embedded_browser(
    window: &tauri::WebviewWindow,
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
    let rect = make_logical_rect(pos, size);
    let cdp_port = state.get_or_alloc_cdp_port()?;
    let open_gen = state.bump_session_gen();

    if let Some(existing) = app.get_webview(LIVE_BROWSER_LABEL) {
        let _ = existing.set_bounds(rect);
        apply_native_visibility(&existing, true);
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

    let builder = WebviewBuilder::new(LIVE_BROWSER_LABEL, WebviewUrl::External(target_url.clone()))
        .data_directory(profile_dir)
        .additional_browser_args(&cdp_args)
        .on_navigation(move |nav_url| {
            let allowed = matches!(nav_url.scheme(), "http" | "https")
                || nav_url.as_str().eq_ignore_ascii_case("about:blank");
            if allowed {
                let payload = state_for_nav.record_navigated(nav_url.to_string(), None);
                emit_browser_navigated(&app_for_nav, &payload);
            }
            allowed
        })
        .on_page_load(move |_wv, load_payload| {
            if matches!(load_payload.event(), PageLoadEvent::Finished) {
                let payload =
                    state_for_load.record_navigated(load_payload.url().to_string(), None);
                emit_browser_navigated(&app_for_load, &payload);
            }
        })
        .on_document_title_changed(move |wv, title| {
            let cur_url = wv.url().ok().map(|u| u.to_string()).unwrap_or_default();
            let payload = state_for_title.record_navigated(cur_url, Some(title));
            emit_browser_navigated(&app_for_title, &payload);
        });

    let parent_window = app
        .get_window(window.label())
        .ok_or_else(|| "Main window unavailable for embedded live-browser.".to_string())?;

    let child_wv = parent_window
        .add_child(builder, pos, size)
        .map_err(|e| format!("Failed to create embedded live-browser child webview: {e}"))?;

    // Explicitly apply bounds and show after creation so WebView2 never starts hidden or 0x0.
    let _ = child_wv.set_bounds(rect);
    apply_native_visibility(&child_wv, true);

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
    app: &AppHandle,
    x: f64,
    y: f64,
    width: f64,
    height: f64,
) -> Result<(), String> {
    if let Some(wv) = app.get_webview(LIVE_BROWSER_LABEL) {
        let (pos, size) = sanitize_bounds(x, y, width, height);
        wv.set_bounds(make_logical_rect(pos, size))
            .map_err(|e| format!("Failed to update embedded browser bounds: {e}"))?;
    }
    Ok(())
}

pub fn update_embedded_browser_visible(
    app: &AppHandle,
    state: &Arc<EmbeddedBrowserState>,
    visible: bool,
) -> Result<(), String> {
    state.record_visible(visible);
    if let Some(wv) = app.get_webview(LIVE_BROWSER_LABEL) {
        if visible {
            apply_native_visibility(&wv, true);
        } else {
            park_webview_offscreen(&wv);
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
    if let Some(wv) = app.get_webview(LIVE_BROWSER_LABEL) {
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

pub fn run_embedded_browser_nav_action(app: &AppHandle, action: &str) -> Result<(), String> {
    let validated = validate_nav_action(action)?;
    if let Some(wv) = app.get_webview(LIVE_BROWSER_LABEL) {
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

pub fn hide_and_close_embedded_browser(
    app: &AppHandle,
    state: &Arc<EmbeddedBrowserState>,
) -> Result<(), String> {
    state.record_closed();
    park_embedded_browser_if_present(app);
    Ok(())
}
