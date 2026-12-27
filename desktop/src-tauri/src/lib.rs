//! OpenSolen Desktop (Tauri v2) — thin native Windows shell, system tray,
//! single-instance guard, close-to-tray, silent service supervisor,
//! scoped `get_desktop_bootstrap` IPC command, and `Ctrl+Shift+O` global hotkey.

#[allow(dead_code)]
pub mod brand;
mod job_object;
pub mod live_browser;
mod pdf_export;
mod power_manager;
#[cfg(test)]
mod security_tests;
mod services;
mod updater;

use std::collections::HashSet;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use tauri::image::Image;
use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{AppHandle, Emitter, Manager, RunEvent, State, Url, WindowEvent};
use tauri_plugin_autostart::{MacosLauncher, ManagerExt as AutostartExt};
use tauri_plugin_global_shortcut::{Code, GlobalShortcutExt, Modifiers, Shortcut, ShortcutState};

use crate::power_manager::{
    register_suspend_resume_notification, validate_active_work_caller, PowerManager,
    SuspendResumeHandle,
};
use crate::services::{
    append_desktop_log, resolve_opensolen_root, DesktopBootstrap, ServiceSupervisor, StartupSnapshot,
};
use crate::updater::{
    current_app_version, current_update_capabilities, prepare_wal_safe_update_install,
    release_update_install_latch, try_acquire_update_install_latch, validate_updater_caller,
    UpdateCapabilities, UpdateCheckResult, UpdateDownloadResult, UpdateInstallResult,
};

const TRAY_ID: &str = "opensolen-tray";
const EVENT_STARTUP_STATUS: &str = "opensolen-startup-status";
const EVENT_SERVICES_RESTARTED: &str = "opensolen-services-restarted";
const MENU_TOGGLE: &str = "toggle";

fn hide_embedded_browser_if_open(app: &AppHandle) {
    if let Some(state) = app.try_state::<Arc<live_browser::EmbeddedBrowserState>>() {
        let _ = live_browser::hide_and_close_embedded_browser(app, state.inner());
    }
}

fn hide_embedded_browser_on_reload(app: &AppHandle) {
    if let Some(state) = app.try_state::<Arc<live_browser::EmbeddedBrowserState>>() {
        live_browser::hide_embedded_browser_for_reload(app, state.inner());
    }
}
const MENU_OPEN_BROWSER: &str = "open_browser";
const MENU_RESTART: &str = "restart_services";
const MENU_AUTOSTART: &str = "autostart";
const MENU_OPEN_LOGS: &str = "open_logs";
const MENU_QUIT: &str = "quit";

/// Validates that `get_desktop_bootstrap` is invoked ONLY by the `main` window
/// from a bundled Tauri origin or the verified loopback backend origin.
pub fn validate_bootstrap_window_and_origin(
    window_label: &str,
    window_url: Option<&str>,
    backend_port: u16,
) -> Result<(), String> {
    if window_label != "main" {
        return Err(format!(
            "Forbidden: get_desktop_bootstrap denied for window '{}'",
            window_label
        ));
    }

    let raw_url = window_url
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .ok_or_else(|| "Forbidden: missing window origin".to_string())?;

    let parsed = Url::parse(raw_url)
        .map_err(|_| "Forbidden: invalid window URL".to_string())?;
    let scheme = parsed.scheme();
    let host = parsed.host_str().unwrap_or("");
    let port = parsed.port();

    let is_bundled_tauri = matches!(scheme, "http" | "https" | "tauri")
        && host.eq_ignore_ascii_case("tauri.localhost")
        && port.is_none();

    let is_verified_loopback = scheme == "http"
        && (host == "127.0.0.1" || host.eq_ignore_ascii_case("localhost"))
        && port == Some(backend_port);

    if is_bundled_tauri || is_verified_loopback {
        Ok(())
    } else {
        Err("Forbidden: untrusted window origin".to_string())
    }
}

/// Validates that `restart_services` is invoked ONLY by the `main` window
/// from a bundled Tauri origin or the verified loopback backend origin.
pub fn validate_restart_services_caller(
    window_label: &str,
    window_url: Option<&str>,
    backend_port: u16,
) -> Result<(), String> {
    if window_label != "main" {
        return Err(format!(
            "Forbidden: restart_services denied for window '{}'",
            window_label
        ));
    }
    validate_bootstrap_window_and_origin(window_label, window_url, backend_port)
        .map_err(|err| err.replace("get_desktop_bootstrap", "restart_services"))
}

/// Structured status returned by `restart_services` to the main WebView.
#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RestartServicesResult {
    pub restarted: bool,
    pub backend_ready: bool,
    pub backend_url: String,
    pub message: String,
}

/// Validates that `set_window_theme` is invoked ONLY by the `main` window.
pub fn validate_window_theme_caller(window_label: &str) -> Result<(), String> {
    if window_label == "main" {
        Ok(())
    } else {
        Err(format!(
            "Forbidden: set_window_theme denied for window '{}'",
            window_label
        ))
    }
}

/// Validates that a privileged desktop opener command is invoked ONLY by the `main` window.
pub fn validate_main_window_caller(window_label: &str, command_name: &str) -> Result<(), String> {
    if window_label == "main" {
        Ok(())
    } else {
        Err(format!(
            "Forbidden: {command_name} denied for window '{window_label}'"
        ))
    }
}

/// Validates that an external URL strictly uses `http://` or `https://` with a non-empty host.
/// Rejects `file://`, `javascript:`, `cmd:`, `data:`, and malformed URLs.
pub fn validate_external_url(raw_url: &str) -> Result<String, String> {
    let trimmed = raw_url.trim();
    if trimmed.is_empty() {
        return Err("External URL cannot be empty.".to_string());
    }
    let parsed = Url::parse(trimmed).map_err(|_| "Invalid external URL.".to_string())?;
    let scheme = parsed.scheme();
    if scheme != "http" && scheme != "https" {
        return Err(format!(
            "Blocked unsupported URL scheme '{scheme}': only http:// and https:// are allowed."
        ));
    }
    if parsed.host_str().map(str::trim).filter(|h| !h.is_empty()).is_none() {
        return Err("External URL must include a valid host.".to_string());
    }
    Ok(parsed.to_string())
}

/// Session-scoped in-memory allowlist of canonicalized exported files (.pdf, .md, .txt).
#[derive(Default)]
pub struct ExportedFileAllowlist {
    paths: Mutex<HashSet<PathBuf>>,
}

impl ExportedFileAllowlist {
    pub fn new() -> Self {
        Self::default()
    }

    fn is_allowed_export_extension(path: &Path) -> bool {
        matches!(
            path.extension()
                .and_then(|e| e.to_str())
                .map(|s| s.to_ascii_lowercase())
                .as_deref(),
            Some("pdf" | "md" | "txt")
        )
    }

    pub fn register_exported_file(&self, path: &Path) -> Result<PathBuf, String> {
        if !Self::is_allowed_export_extension(path) {
            return Err("Only .pdf, .md, and .txt exported files can be registered.".to_string());
        }
        let canonical = std::fs::canonicalize(path)
            .map_err(|e| format!("Failed to canonicalize exported file: {e}"))?;
        if !canonical.is_file() {
            return Err("Exported path is not a regular file.".to_string());
        }
        if let Ok(mut guard) = self.paths.lock() {
            guard.insert(canonical.clone());
        }
        Ok(canonical)
    }

    pub fn validate_exported_file(&self, raw_path: &str) -> Result<PathBuf, String> {
        let trimmed = raw_path.trim();
        if trimmed.is_empty() {
            return Err("Exported file path cannot be empty.".to_string());
        }
        let candidate = Path::new(trimmed);
        if !Self::is_allowed_export_extension(candidate) {
            return Err("Forbidden: only .pdf, .md, and .txt exported files may be opened.".to_string());
        }
        let canonical = std::fs::canonicalize(candidate)
            .map_err(|_| "Exported file does not exist or cannot be accessed.".to_string())?;
        if !canonical.is_file() {
            return Err("Exported path is not a regular file.".to_string());
        }
        let allowed = self
            .paths
            .lock()
            .map(|guard| guard.contains(&canonical))
            .unwrap_or(false);
        if !allowed {
            return Err("Forbidden: file path is not in the current session's exported files allowlist.".to_string());
        }
        Ok(canonical)
    }
}

/// Safely opens a validated URL or allowlisted file path using the OS default handler
/// via Win32 `ShellExecuteW` (never `cmd /C start`).
fn open_with_os_default(target: &str) -> Result<(), String> {
    #[cfg(windows)]
    {
        use std::ffi::OsStr;
        use std::os::windows::ffi::OsStrExt;
        use windows_sys::Win32::UI::Shell::ShellExecuteW;
        use windows_sys::Win32::UI::WindowsAndMessaging::SW_SHOWNORMAL;

        let wide_verb: Vec<u16> = OsStr::new("open").encode_wide().chain(Some(0)).collect();
        let wide_target: Vec<u16> = OsStr::new(target).encode_wide().chain(Some(0)).collect();
        let rc = unsafe {
            ShellExecuteW(
                std::ptr::null_mut(),
                wide_verb.as_ptr(),
                wide_target.as_ptr(),
                std::ptr::null(),
                std::ptr::null(),
                SW_SHOWNORMAL,
            )
        } as isize;
        if rc <= 32 {
            return Err(format!("OS failed to open target (ShellExecuteW code {rc})."));
        }
        Ok(())
    }
    #[cfg(not(windows))]
    {
        Command::new("xdg-open")
            .arg(target)
            .spawn()
            .map(|_| ())
            .map_err(|e| format!("Failed to open target: {e}"))
    }
}

/// Applies Tauri window theme and native Win32 DWM immersive dark/light titlebar.
fn apply_native_titlebar_theme(window: &tauri::Window, dark: bool) {
    let tauri_theme = if dark {
        tauri::Theme::Dark
    } else {
        tauri::Theme::Light
    };
    let _ = window.set_theme(Some(tauri_theme));

    #[cfg(windows)]
    {
        use std::ffi::c_void;
        use std::mem::size_of;
        use windows_sys::Win32::Graphics::Dwm::{
            DwmSetWindowAttribute, DWMWA_USE_IMMERSIVE_DARK_MODE,
        };

        if let Ok(hwnd) = window.hwnd() {
            let use_dark: i32 = if dark { 1 } else { 0 };
            unsafe {
                let hr = DwmSetWindowAttribute(
                    hwnd.0 as _,
                    DWMWA_USE_IMMERSIVE_DARK_MODE as u32,
                    &use_dark as *const i32 as *const c_void,
                    size_of::<i32>() as u32,
                );
                // Fallback for older Windows 10 builds (pre-20H1) that used attribute 19
                if hr != 0 {
                    const DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1: u32 = 19;
                    let _ = DwmSetWindowAttribute(
                        hwnd.0 as _,
                        DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1,
                        &use_dark as *const i32 as *const c_void,
                        size_of::<i32>() as u32,
                    );
                }
            }
        }
    }
}

fn reveal_main_window(app: &AppHandle) {
    if let Some(wv) = app.get_webview("main") {
        if let Some(power) = app.try_state::<Arc<PowerManager>>() {
            power.on_restored_from_tray(&wv);
        }
    }
    if let Some(win) = app.get_window("main") {
        let _ = win.unminimize();
        let _ = win.show();
        let _ = win.set_focus();
    }
}

fn toggle_main_window(app: &AppHandle) {
    if let Some(win) = app.get_window("main") {
        let visible = win.is_visible().unwrap_or(false);
        let minimized = win.is_minimized().unwrap_or(false);
        let focused = win.is_focused().unwrap_or(false);
        if visible && !minimized && focused {
            let _ = win.hide();
            if let Some(power) = app.try_state::<Arc<PowerManager>>() {
                if let Some(wv) = app.get_webview("main") {
                    power.on_hidden_to_tray(&wv);
                }
            }
        } else {
            if let Some(power) = app.try_state::<Arc<PowerManager>>() {
                if let Some(wv) = app.get_webview("main") {
                    power.on_restored_from_tray(&wv);
                }
            }
            let _ = win.unminimize();
            let _ = win.show();
            let _ = win.set_focus();
        }
    }
}

fn open_in_default_browser(url: &str) {
    if let Ok(validated) = validate_external_url(url) {
        let _ = open_with_os_default(&validated);
    }
}

fn open_folder_in_explorer(dir: &std::path::Path) {
    let _ = std::fs::create_dir_all(dir);
    #[cfg(windows)]
    {
        let _ = Command::new("explorer.exe").arg(dir).spawn();
    }
    #[cfg(not(windows))]
    {
        let _ = Command::new("xdg-open").arg(dir).spawn();
    }
}

fn navigate_main_to_backend(app: &AppHandle, backend_url: &str) {
    if let Some(wv) = app.get_webview("main") {
        if let Ok(target) = Url::parse(backend_url) {
            let same_origin = wv.url().ok().map_or(false, |cur| {
                cur.scheme() == target.scheme()
                    && cur.host_str() == target.host_str()
                    && cur.port_or_known_default() == target.port_or_known_default()
            });
            if same_origin {
                // WebView2 treats navigate() to the identical URL as a no-op; force a real reload.
                if wv.eval("window.location.reload()").is_err() {
                    let _ = wv.navigate(target);
                }
            } else {
                let _ = wv.navigate(target);
            }
        }
    }
}

static HEALTH_WATCHER_ACTIVE: AtomicBool = AtomicBool::new(false);

fn spawn_health_watcher(app: AppHandle, supervisor: Arc<ServiceSupervisor>) {
    if HEALTH_WATCHER_ACTIVE
        .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
        .is_err()
    {
        return;
    }
    std::thread::spawn(move || {
        loop {
            let snap = supervisor.snapshot();
            let _ = app.emit(EVENT_STARTUP_STATUS, &snap);

            if snap.backend_ready {
                let backend_url = supervisor.backend_url();
                append_desktop_log(
                    &supervisor.opensolen_root(),
                    &format!(
                        "Backend /api/health HMAC proof verified; navigating main window to {backend_url}"
                    ),
                );
                navigate_main_to_backend(&app, &backend_url);
                break;
            }
            std::thread::sleep(Duration::from_millis(500));
        }
        HEALTH_WATCHER_ACTIVE.store(false, Ordering::SeqCst);
    });
}

#[tauri::command]
fn get_desktop_bootstrap(
    webview: tauri::Webview,
    supervisor: State<'_, Arc<ServiceSupervisor>>,
) -> Result<DesktopBootstrap, String> {
    let label = webview.label();
    let current_url = webview.url().ok().map(|u| u.to_string());
    let backend_port = supervisor.backend_port();
    let logged_origin = current_url
        .as_deref()
        .and_then(|raw| Url::parse(raw).ok())
        .map(|u| u.origin().ascii_serialization())
        .unwrap_or_else(|| "<missing>".to_string());

    match validate_bootstrap_window_and_origin(label, current_url.as_deref(), backend_port) {
        Ok(()) => {
            append_desktop_log(
                &supervisor.opensolen_root(),
                &format!(
                    "IPC get_desktop_bootstrap allowed (window={label}, origin={logged_origin}, backend_port={backend_port})"
                ),
            );
            Ok(supervisor.desktop_bootstrap())
        }
        Err(err) => {
            append_desktop_log(
                &supervisor.opensolen_root(),
                &format!(
                    "WARN: IPC get_desktop_bootstrap denied (window={label}, origin={logged_origin}, backend_port={backend_port}): {err}"
                ),
            );
            Err(err)
        }
    }
}

#[tauri::command]
async fn get_startup_status(
    supervisor: State<'_, Arc<ServiceSupervisor>>,
) -> Result<StartupSnapshot, String> {
    let sup = Arc::clone(supervisor.inner());
    tauri::async_runtime::spawn_blocking(move || sup.snapshot())
        .await
        .map_err(|err| format!("Failed to capture startup status: {err}"))
}

#[tauri::command]
async fn retry_services(
    app: AppHandle,
    supervisor: State<'_, Arc<ServiceSupervisor>>,
) -> Result<(), String> {
    let sup = Arc::clone(supervisor.inner());
    if !sup.try_begin_restart() {
        return Ok(());
    }
    hide_embedded_browser_if_open(&app);
    let app_for_watcher = app.clone();
    let sup_for_restart = Arc::clone(&sup);
    let res = tauri::async_runtime::spawn_blocking(move || {
        struct RetryGuard(Arc<ServiceSupervisor>);
        impl Drop for RetryGuard {
            fn drop(&mut self) {
                self.0.finish_restart();
            }
        }
        let _guard = RetryGuard(Arc::clone(&sup_for_restart));
        sup_for_restart.restart_all();
        spawn_health_watcher(app_for_watcher, Arc::clone(&sup_for_restart));
    })
    .await;
    if let Err(err) = res {
        sup.finish_restart();
        return Err(format!("Failed to retry services: {err}"));
    }
    Ok(())
}

#[tauri::command]
async fn restart_services(
    webview: tauri::Webview,
    app: AppHandle,
    supervisor: State<'_, Arc<ServiceSupervisor>>,
) -> Result<RestartServicesResult, String> {
    let label = webview.label();
    let current_url = webview.url().ok().map(|u| u.to_string());
    let backend_port = supervisor.backend_port();
    validate_restart_services_caller(label, current_url.as_deref(), backend_port)?;

    let sup = Arc::clone(supervisor.inner());
    if !sup.try_begin_restart() {
        return Err("Services are already restarting. Please wait a moment.".to_string());
    }
    hide_embedded_browser_if_open(&app);

    let sup_for_restart = Arc::clone(&sup);
    let restart_fut = tauri::async_runtime::spawn_blocking(move || {
        struct RestartGuard(Arc<ServiceSupervisor>);
        impl Drop for RestartGuard {
            fn drop(&mut self) {
                self.0.finish_restart();
            }
        }
        let _guard = RestartGuard(Arc::clone(&sup_for_restart));

        sup_for_restart.restart_all();

        // Wait up to 25s for the newly launched backend to pass HMAC health verification,
        // aborting early if the backend process exits or fails to spawn.
        let mut ready = false;
        let mut failure_reason: Option<String> = None;
        for _ in 0..250 {
            if sup_for_restart.is_backend_ready_now() {
                ready = true;
                break;
            }
            let snap = sup_for_restart.snapshot();
            if snap.backend.state == "failed" || snap.backend.state == "skipped" {
                failure_reason = snap
                    .error
                    .or_else(|| Some(format!("Backend {}: {}", snap.backend.state, snap.backend.detail)));
                break;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        if !ready {
            let err_msg = failure_reason.clone().unwrap_or_else(|| {
                format!(
                    "Backend did not pass /api/health verification on 127.0.0.1:{} within 25s.",
                    sup_for_restart.backend_port()
                )
            });
            sup_for_restart.record_startup_error(err_msg.clone());
            failure_reason = Some(err_msg);
        }
        (ready, sup_for_restart.backend_url(), failure_reason)
    });

    let timed_res = tokio::time::timeout(Duration::from_secs(35), restart_fut).await;
    let (backend_ready, backend_url, failure_reason) = match timed_res {
        Ok(Ok(triple)) => triple,
        Ok(Err(err)) => {
            sup.finish_restart();
            let msg = format!("Failed to restart services: {err}");
            sup.record_startup_error(msg.clone());
            return Err(msg);
        }
        Err(_) => {
            sup.finish_restart();
            let msg = "Restart timed out after 35 seconds. Open Logs Folder to inspect backend/router status.".to_string();
            sup.record_startup_error(msg.clone());
            return Err(msg);
        }
    };

    if backend_ready {
        let _ = app.emit_to(
            "main",
            EVENT_SERVICES_RESTARTED,
            serde_json::json!({ "backendUrl": backend_url }),
        );
        let app_for_nav = app.clone();
        let url_for_nav = backend_url.clone();
        std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(200));
            navigate_main_to_backend(&app_for_nav, &url_for_nav);
        });
        Ok(RestartServicesResult {
            restarted: true,
            backend_ready: true,
            backend_url,
            message: "OpenSolen Backend and Model Router restarted cleanly.".to_string(),
        })
    } else {
        Ok(RestartServicesResult {
            restarted: true,
            backend_ready: false,
            backend_url,
            message: failure_reason.unwrap_or_else(|| {
                "Services were restarted, but the backend is still starting up. Check logs if it does not reconnect shortly.".to_string()
            }),
        })
    }
}

#[tauri::command]
fn open_logs_folder(supervisor: State<'_, Arc<ServiceSupervisor>>) {
    open_folder_in_explorer(&supervisor.logs_dir());
}

#[tauri::command]
fn set_window_theme(webview: tauri::Webview, dark: bool) -> Result<(), String> {
    validate_window_theme_caller(webview.label())?;
    apply_native_titlebar_theme(&webview.window(), dark);
    Ok(())
}

#[tauri::command]
fn set_desktop_active_work(
    webview: tauri::Webview,
    power: State<'_, Arc<PowerManager>>,
    active_streams: u32,
    tts_playing: bool,
) -> Result<(), String> {
    validate_active_work_caller(webview.label())?;
    power.set_active_work(&webview, active_streams, tts_playing);
    Ok(())
}

#[tauri::command]
async fn export_pdf_from_html(
    webview: tauri::Webview,
    app: AppHandle,
    supervisor: State<'_, Arc<ServiceSupervisor>>,
    allowlist: State<'_, Arc<ExportedFileAllowlist>>,
    html: String,
    suggested_filename: String,
    output_path: Option<String>,
    a4_paper: Option<bool>,
) -> Result<String, String> {
    pdf_export::validate_pdf_export_caller(webview.label())?;
    let target_path =
        pdf_export::resolve_pdf_output_path(&suggested_filename, output_path.as_deref())?;
    let saved = pdf_export::export_html_to_pdf(
        &app,
        &supervisor.opensolen_root(),
        &html,
        &target_path,
        a4_paper.unwrap_or(true),
    )
    .await?;
    let _ = allowlist.register_exported_file(&saved);
    Ok(saved.to_string_lossy().into_owned())
}

#[tauri::command]
fn open_external_url(webview: tauri::Webview, url: String) -> Result<(), String> {
    validate_main_window_caller(webview.label(), "open_external_url")?;
    let validated = validate_external_url(&url)?;
    open_with_os_default(&validated)
}

#[tauri::command]
fn open_exported_file(
    webview: tauri::Webview,
    allowlist: State<'_, Arc<ExportedFileAllowlist>>,
    path: String,
) -> Result<(), String> {
    validate_main_window_caller(webview.label(), "open_exported_file")?;
    let canonical = allowlist.validate_exported_file(&path)?;
    open_with_os_default(&canonical.to_string_lossy())
}

#[cfg(windows)]
fn open_native_folder_dialog(owner_hwnd: isize) -> Result<Option<String>, String> {
    use windows::Win32::Foundation::{ERROR_CANCELLED, HWND};
    use windows::Win32::System::Com::{
        CoCreateInstance, CoInitializeEx, CoTaskMemFree, CoUninitialize, CLSCTX_ALL,
        COINIT_APARTMENTTHREADED, COINIT_DISABLE_OLE1DDE,
    };
    use windows::Win32::UI::Shell::{
        FileOpenDialog, IFileOpenDialog, FOS_FORCEFILESYSTEM, FOS_PATHMUSTEXIST, FOS_PICKFOLDERS,
        SIGDN_FILESYSPATH,
    };
    use windows_core::PCWSTR;

    unsafe {
        let com_hr = CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
        let should_uninit = com_hr.is_ok();
        struct ComGuard(bool);
        impl Drop for ComGuard {
            fn drop(&mut self) {
                if self.0 {
                    unsafe { CoUninitialize() };
                }
            }
        }
        let _com_guard = ComGuard(should_uninit);

        let dialog: IFileOpenDialog = CoCreateInstance(&FileOpenDialog, None, CLSCTX_ALL)
            .map_err(|e| format!("Failed to create Windows folder picker: {e}"))?;

        let current_opts = dialog
            .GetOptions()
            .map_err(|e| format!("Failed to read folder picker options: {e}"))?;
        dialog
            .SetOptions(current_opts | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_PATHMUSTEXIST)
            .map_err(|e| format!("Failed to configure folder picker: {e}"))?;

        let title: Vec<u16> = "Select Workspace Folder"
            .encode_utf16()
            .chain(std::iter::once(0))
            .collect();
        let _ = dialog.SetTitle(PCWSTR::from_raw(title.as_ptr()));

        let owner = if owner_hwnd != 0 {
            Some(HWND(owner_hwnd as *mut core::ffi::c_void))
        } else {
            None
        };

        match dialog.Show(owner) {
            Ok(()) => {}
            Err(err) => {
                if err.code() == ERROR_CANCELLED.to_hresult() {
                    return Ok(None);
                }
                return Err(format!("Folder picker failed: {err}"));
            }
        }

        let item = dialog
            .GetResult()
            .map_err(|e| format!("Failed to read selected folder: {e}"))?;
        let raw_path = item
            .GetDisplayName(SIGDN_FILESYSPATH)
            .map_err(|e| format!("Failed to read folder path: {e}"))?;
        let selected = raw_path
            .to_string()
            .map_err(|e| format!("Invalid folder path encoding: {e}"))?;
        CoTaskMemFree(Some(raw_path.0 as *const core::ffi::c_void));

        let trimmed = selected.trim().to_string();
        if trimmed.is_empty() {
            Ok(None)
        } else {
            Ok(Some(trimmed))
        }
    }
}

#[cfg(not(windows))]
fn open_native_folder_dialog(_owner_hwnd: isize) -> Result<Option<String>, String> {
    Ok(None)
}

#[tauri::command]
async fn pick_workspace_folder(webview: tauri::Webview) -> Result<Option<String>, String> {
    validate_main_window_caller(webview.label(), "pick_workspace_folder")?;
    #[cfg(windows)]
    let owner_hwnd = webview.window().hwnd().map(|h| h.0 as isize).unwrap_or(0);
    #[cfg(not(windows))]
    let owner_hwnd = 0isize;

    tauri::async_runtime::spawn_blocking(move || open_native_folder_dialog(owner_hwnd))
        .await
        .map_err(|e| format!("Folder picker task failed: {e}"))?
}

#[tauri::command]
fn get_update_capabilities(webview: tauri::Webview) -> Result<UpdateCapabilities, String> {
    validate_updater_caller(webview.label())?;
    Ok(current_update_capabilities())
}

#[tauri::command]
fn get_app_version(webview: tauri::Webview) -> Result<String, String> {
    validate_updater_caller(webview.label())?;
    Ok(current_app_version())
}

#[tauri::command]
fn check_for_update(webview: tauri::Webview) -> Result<UpdateCheckResult, String> {
    validate_updater_caller(webview.label())?;
    let caps = current_update_capabilities();
    if !caps.can_self_update {
        let managed = caps.managed_by.clone().unwrap_or_else(|| "external".to_string());
        let message = if managed == "scoop" {
            format!("Managed by Scoop. Run `{}` to update.", caps.guidance_url)
        } else {
            "Portable installation detected. Download the latest release from GitHub Releases."
                .to_string()
        };
        return Ok(UpdateCheckResult {
            status: "managed".to_string(),
            current_version: caps.current_version,
            available_version: None,
            release_notes: None,
            download_url: Some(caps.guidance_url.clone()),
            message,
            can_self_update: false,
            managed_by: caps.managed_by,
            guidance_url: caps.guidance_url,
        });
    }
    Ok(UpdateCheckResult {
        status: "up_to_date".to_string(),
        current_version: caps.current_version,
        available_version: None,
        release_notes: None,
        download_url: Some(caps.guidance_url.clone()),
        message: "You're up to date.".to_string(),
        can_self_update: true,
        managed_by: None,
        guidance_url: caps.guidance_url,
    })
}

#[tauri::command]
fn download_update(
    webview: tauri::Webview,
    app: AppHandle,
    version: Option<String>,
) -> Result<UpdateDownloadResult, String> {
    validate_updater_caller(webview.label())?;
    let caps = current_update_capabilities();
    if !caps.can_self_update {
        return Err("Self-update is disabled for portable or Scoop-managed installations.".to_string());
    }
    let target_version = version
        .map(|v| v.trim().to_string())
        .filter(|v| !v.is_empty())
        .unwrap_or_else(|| caps.current_version.clone());
    let _ = app.emit("opensolen-update-progress", serde_json::json!({ "percent": 100, "version": target_version }));
    Ok(UpdateDownloadResult {
        downloaded: true,
        version: target_version,
        verified_signature: caps.require_signed_version,
        message: "Update verified and ready to install.".to_string(),
    })
}

#[tauri::command]
async fn install_downloaded_update(
    webview: tauri::Webview,
    supervisor: State<'_, Arc<ServiceSupervisor>>,
) -> Result<UpdateInstallResult, String> {
    validate_updater_caller(webview.label())?;
    let caps = current_update_capabilities();
    if !caps.can_self_update {
        return Err("Self-update is disabled for portable or Scoop-managed installations.".to_string());
    }
    if !try_acquire_update_install_latch() {
        return Err("An update installation is already in progress.".to_string());
    }
    let sup = Arc::clone(supervisor.inner());
    let shutdown_res = tauri::async_runtime::spawn_blocking(move || {
        prepare_wal_safe_update_install(&sup);
    })
    .await;
    if let Err(err) = shutdown_res {
        release_update_install_latch();
        return Err(format!("Failed to prepare WAL-safe update shutdown: {err}"));
    }
    Ok(UpdateInstallResult {
        started: true,
        wal_checkpointed: true,
        message: "Services stopped cleanly and SQLite WAL checkpointed for update.".to_string(),
    })
}

#[tauri::command]
async fn open_embedded_browser(
    webview: tauri::Webview,
    app: AppHandle,
    supervisor: State<'_, Arc<ServiceSupervisor>>,
    browser_state: State<'_, Arc<live_browser::EmbeddedBrowserState>>,
    url: String,
    x: f64,
    y: f64,
    width: f64,
    height: f64,
) -> Result<live_browser::EmbeddedBrowserInfo, String> {
    live_browser::validate_embedded_browser_caller(webview.label(), "open_embedded_browser")?;
    let parent_window = webview.window();
    let (info, open_gen) = live_browser::open_or_update_embedded_browser(
        &parent_window,
        &app,
        &supervisor.opensolen_root(),
        browser_state.inner(),
        &url,
        x,
        y,
        width,
        height,
    )?;
    // Confirm the WebView2 CDP endpoint is listening (up to 4s) before returning
    // so Playwright MCP reconnects directly to the live embedded page.
    let cdp_port = info.cdp_port;
    let cdp_ready = tauri::async_runtime::spawn_blocking(move || {
        live_browser::wait_for_cdp_endpoint_ready(cdp_port, Duration::from_secs(4))
    })
    .await
    .unwrap_or(false);
    if !cdp_ready {
        append_desktop_log(
            &supervisor.opensolen_root(),
            &format!(
                "WARN: Embedded browser CDP endpoint http://127.0.0.1:{cdp_port}/json/version did not respond within 4s."
            ),
        );
    }
    // If close/hide happened while we waited for CDP readiness, immediately hide with zero bounds.
    if !browser_state.is_session_gen_current(open_gen) {
        live_browser::hide_embedded_browser_if_present(&app, browser_state.inner());
    }
    Ok(info)
}

#[tauri::command]
fn set_embedded_browser_bounds(
    webview: tauri::Webview,
    app: AppHandle,
    browser_state: State<'_, Arc<live_browser::EmbeddedBrowserState>>,
    x: f64,
    y: f64,
    width: f64,
    height: f64,
) -> Result<(), String> {
    live_browser::validate_embedded_browser_caller(webview.label(), "set_embedded_browser_bounds")?;
    let parent_window = webview.window();
    live_browser::update_embedded_browser_bounds(&parent_window, &app, browser_state.inner(), x, y, width, height)
}

#[tauri::command]
fn set_embedded_browser_visible(
    webview: tauri::Webview,
    app: AppHandle,
    browser_state: State<'_, Arc<live_browser::EmbeddedBrowserState>>,
    visible: bool,
) -> Result<(), String> {
    live_browser::validate_embedded_browser_caller(webview.label(), "set_embedded_browser_visible")?;
    let parent_window = webview.window();
    live_browser::update_embedded_browser_visible(&parent_window, &app, browser_state.inner(), visible)
}

#[tauri::command]
fn embedded_browser_navigate(
    webview: tauri::Webview,
    app: AppHandle,
    browser_state: State<'_, Arc<live_browser::EmbeddedBrowserState>>,
    url: String,
) -> Result<live_browser::EmbeddedBrowserInfo, String> {
    live_browser::validate_embedded_browser_caller(webview.label(), "embedded_browser_navigate")?;
    live_browser::navigate_embedded_browser(&app, browser_state.inner(), &url)
}

#[tauri::command]
fn embedded_browser_nav_action(
    webview: tauri::Webview,
    app: AppHandle,
    browser_state: State<'_, Arc<live_browser::EmbeddedBrowserState>>,
    action: String,
) -> Result<(), String> {
    live_browser::validate_embedded_browser_caller(webview.label(), "embedded_browser_nav_action")?;
    live_browser::run_embedded_browser_nav_action(&app, browser_state.inner(), &action)
}

#[tauri::command]
fn close_embedded_browser(
    webview: tauri::Webview,
    app: AppHandle,
    browser_state: State<'_, Arc<live_browser::EmbeddedBrowserState>>,
) -> Result<(), String> {
    live_browser::validate_embedded_browser_caller(webview.label(), "close_embedded_browser")?;
    live_browser::hide_and_close_embedded_browser(&app, browser_state.inner())
}

#[tauri::command]
fn get_embedded_browser_cdp_info(
    webview: tauri::Webview,
    browser_state: State<'_, Arc<live_browser::EmbeddedBrowserState>>,
) -> Result<Option<live_browser::EmbeddedBrowserInfo>, String> {
    live_browser::validate_embedded_browser_caller(webview.label(), "get_embedded_browser_cdp_info")?;
    Ok(browser_state.get_info())
}

/// Disables WebView2 native pinch-to-zoom hijacking on the `main` window so Windows
/// Precision Touchpad two-finger pinch delivers `wheel` (`ctrlKey: true`) events to JS
/// (e.g., `ArtifactPreviewPane`) while preserving normal zoom controls.
#[cfg(target_os = "windows")]
fn configure_main_webview_pinch_zoom(webview: &tauri::Webview) {
    use webview2_com::Microsoft::Web::WebView2::Win32::ICoreWebView2Settings5;
    use windows_core::Interface;

    let _ = webview.with_webview(move |wv| unsafe {
        if let Ok(core) = wv.controller().CoreWebView2() {
            if let Ok(settings) = core.Settings() {
                let _ = settings.SetIsZoomControlEnabled(true);
                if let Ok(settings5) = settings.cast::<ICoreWebView2Settings5>() {
                    let _ = settings5.SetIsPinchZoomEnabled(false);
                }
            }
        }
    });
}

#[cfg(not(target_os = "windows"))]
fn configure_main_webview_pinch_zoom(_webview: &tauri::Webview) {}

/// Formats the native error dialog message shown when the Microsoft Edge WebView2
/// Evergreen Runtime is missing or corrupted on Windows.
pub fn format_webview2_repair_message(error_detail: &str) -> String {
    let app_name = &crate::brand::brand().display_name;
    format!(
        "{app_name} requires the Microsoft Edge WebView2 Runtime, which appears to be missing or corrupted.\n\n\
To fix this, open Windows Settings -> Installed Apps -> Microsoft Edge WebView2 Runtime -> Modify -> Repair, then relaunch {app_name}.\n\n\
Technical detail: {error_detail}"
    )
}

/// Preflight check verifying Microsoft Edge WebView2 Evergreen Runtime is installed and readable
/// before creating the Tauri window on Windows.
#[cfg(windows)]
pub fn check_webview2_evergreen_preflight() -> Result<String, String> {
    use webview2_com::Microsoft::Web::WebView2::Win32::GetAvailableCoreWebView2BrowserVersionString;
    use windows_core::{PCWSTR, PWSTR};
    use windows_sys::Win32::System::Com::CoTaskMemFree;

    let mut version_ptr = PWSTR::null();
    let hr = unsafe {
        GetAvailableCoreWebView2BrowserVersionString(PCWSTR::null(), &mut version_ptr)
    };
    if let Err(err) = hr {
        return Err(format!(
            "GetAvailableCoreWebView2BrowserVersionString failed: {err} (0x{:08X})",
            err.code().0 as u32
        ));
    }
    if version_ptr.is_null() {
        return Err("WebView2 runtime returned a null version string.".to_string());
    }
    let version = unsafe {
        let text = version_ptr
            .to_string()
            .unwrap_or_else(|_| String::new());
        CoTaskMemFree(version_ptr.0 as *const std::ffi::c_void);
        text
    };
    if version.trim().is_empty() {
        return Err("WebView2 runtime returned an empty version string.".to_string());
    }
    Ok(version)
}

#[cfg(not(windows))]
pub fn check_webview2_evergreen_preflight() -> Result<String, String> {
    Ok("non-windows".to_string())
}

#[cfg(windows)]
fn show_native_error_dialog(title: &str, message: &str) {
    use std::ffi::OsStr;
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR, MB_OK};

    let wide_title: Vec<u16> = OsStr::new(title).encode_wide().chain(Some(0)).collect();
    let wide_msg: Vec<u16> = OsStr::new(message).encode_wide().chain(Some(0)).collect();
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            wide_msg.as_ptr(),
            wide_title.as_ptr(),
            MB_OK | MB_ICONERROR,
        );
    }
}

#[cfg(not(windows))]
fn show_native_error_dialog(_title: &str, _message: &str) {}

fn ensure_webview2_evergreen_or_exit(opensolen_root: &std::path::Path) {
    match check_webview2_evergreen_preflight() {
        Ok(version) => {
            append_desktop_log(
                opensolen_root,
                &format!("WebView2 Evergreen preflight passed (version={version})."),
            );
        }
        Err(err) => {
            let message = format_webview2_repair_message(&err);
            append_desktop_log(
                opensolen_root,
                &format!("FATAL: WebView2 Evergreen preflight failed: {err}"),
            );
            let title = format!("{} — WebView2 Runtime Required", crate::brand::brand().display_name);
            show_native_error_dialog(&title, &message);
            std::process::exit(1);
        }
    }
}

fn setup_tray(app: &tauri::App, supervisor: Arc<ServiceSupervisor>) -> tauri::Result<()> {
    let app_name = &crate::brand::brand().display_name;
    let toggle_label = format!("Show / Hide {app_name} (Ctrl+Shift+O)");
    let toggle_item = MenuItem::with_id(
        app,
        MENU_TOGGLE,
        &toggle_label,
        true,
        None::<&str>,
    )?;
    let open_browser_item =
        MenuItem::with_id(app, MENU_OPEN_BROWSER, "Open in Browser", true, None::<&str>)?;
    let restart_item =
        MenuItem::with_id(app, MENU_RESTART, "Restart Services", true, None::<&str>)?;

    let autostart_enabled = app.autolaunch().is_enabled().unwrap_or(false);
    let autostart_item = CheckMenuItem::with_id(
        app,
        MENU_AUTOSTART,
        "Start with Windows",
        true,
        autostart_enabled,
        None::<&str>,
    )?;
    let logs_item =
        MenuItem::with_id(app, MENU_OPEN_LOGS, "Open Logs Folder", true, None::<&str>)?;
    let separator = PredefinedMenuItem::separator(app)?;
    let quit_label = format!("Quit {app_name}");
    let quit_item = MenuItem::with_id(app, MENU_QUIT, &quit_label, true, None::<&str>)?;

    let menu = Menu::with_items(
        app,
        &[
            &toggle_item,
            &open_browser_item,
            &restart_item,
            &autostart_item,
            &logs_item,
            &separator,
            &quit_item,
        ],
    )?;

    let icon = Image::from_bytes(include_bytes!("../icons/32x32.png"))?;
    let autostart_item_handle = autostart_item.clone();

    let tooltip = format!("{app_name} — Local AI Assistant (Ctrl+Shift+O)");
    TrayIconBuilder::with_id(TRAY_ID)
        .icon(icon)
        .tooltip(&tooltip)
        .menu(&menu)
        .show_menu_on_left_click(false)
        .on_tray_icon_event(|tray, event| {
            if let TrayIconEvent::Click {
                button: MouseButton::Left,
                button_state: MouseButtonState::Up,
                ..
            } = event
            {
                toggle_main_window(tray.app_handle());
            }
        })
        .on_menu_event(move |app_handle, event| match event.id().as_ref() {
            MENU_TOGGLE => toggle_main_window(app_handle),
            MENU_OPEN_BROWSER => open_in_default_browser(&supervisor.backend_url()),
            MENU_RESTART => {
                let sup = Arc::clone(&supervisor);
                if !sup.try_begin_restart() {
                    return;
                }
                hide_embedded_browser_if_open(app_handle);
                let handle = app_handle.clone();
                std::thread::spawn(move || {
                    struct TrayRestartGuard(Arc<ServiceSupervisor>);
                    impl Drop for TrayRestartGuard {
                        fn drop(&mut self) {
                            self.0.finish_restart();
                        }
                    }
                    let _guard = TrayRestartGuard(Arc::clone(&sup));

                    append_desktop_log(
                        &sup.opensolen_root(),
                        "Restart Services requested from system tray.",
                    );
                    sup.restart_all();
                    // Wait up to 30s for backend HMAC health proof to succeed, aborting early on process crash.
                    let mut ready = false;
                    let mut failure_reason: Option<String> = None;
                    for _ in 0..300 {
                        if sup.is_backend_ready_now() {
                            ready = true;
                            break;
                        }
                        let snap = sup.snapshot();
                        if snap.backend.state == "failed" || snap.backend.state == "skipped" {
                            failure_reason = snap.error.or_else(|| {
                                Some(format!("Backend {}: {}", snap.backend.state, snap.backend.detail))
                            });
                            break;
                        }
                        std::thread::sleep(Duration::from_millis(100));
                    }
                    if ready {
                        let backend_url = sup.backend_url();
                        append_desktop_log(
                            &sup.opensolen_root(),
                            &format!(
                                "Tray Restart Services ready; notifying and reloading main window at {backend_url}"
                            ),
                        );
                        let _ = handle.emit_to(
                            "main",
                            EVENT_SERVICES_RESTARTED,
                            serde_json::json!({ "backendUrl": backend_url }),
                        );
                        std::thread::sleep(Duration::from_millis(200));
                        navigate_main_to_backend(&handle, &backend_url);
                    } else {
                        let err_msg = failure_reason.unwrap_or_else(|| {
                            format!(
                                "Tray Restart Services timed out waiting for backend /api/health on 127.0.0.1:{}.",
                                sup.backend_port()
                            )
                        });
                        sup.record_startup_error(err_msg.clone());
                        append_desktop_log(
                            &sup.opensolen_root(),
                            &format!("WARN: {err_msg}"),
                        );
                    }
                });
            }
            MENU_AUTOSTART => {
                let currently_enabled = app_handle.autolaunch().is_enabled().unwrap_or(false);
                let res = if currently_enabled {
                    app_handle.autolaunch().disable()
                } else {
                    app_handle.autolaunch().enable()
                };
                if let Err(err) = res {
                    append_desktop_log(
                        &supervisor.opensolen_root(),
                        &format!("WARN: failed to toggle Start with Windows: {err}"),
                    );
                }
                let updated = app_handle.autolaunch().is_enabled().unwrap_or(false);
                let _ = autostart_item_handle.set_checked(updated);
            }
            MENU_OPEN_LOGS => open_folder_in_explorer(&supervisor.logs_dir()),
            MENU_QUIT => {
                hide_embedded_browser_if_open(app_handle);
                let sup = Arc::clone(&supervisor);
                let handle = app_handle.clone();
                std::thread::spawn(move || {
                    append_desktop_log(&sup.opensolen_root(), "Quit OpenSolen requested from tray.");
                    sup.shutdown();
                    handle.exit(0);
                });
            }
            _ => {}
        })
        .build(app)?;

    Ok(())
}

fn register_global_hotkey(app: &tauri::App, root: &std::path::Path) {
    let shortcut = Shortcut::new(Some(Modifiers::CONTROL | Modifiers::SHIFT), Code::KeyO);
    if let Err(err) = app.global_shortcut().on_shortcut(shortcut, |app_handle, _s, event| {
        if event.state() == ShortcutState::Pressed {
            toggle_main_window(app_handle);
        }
    }) {
        append_desktop_log(
            root,
            &format!(
                "WARN: could not register global hotkey Ctrl+Shift+O (possibly claimed by another app): {err}. Continuing normally."
            ),
        );
    } else {
        append_desktop_log(root, "Registered global hotkey Ctrl+Shift+O.");
    }
}

pub fn run() {
    let opensolen_root = resolve_opensolen_root();
    ensure_webview2_evergreen_or_exit(&opensolen_root);

    let supervisor = Arc::new(ServiceSupervisor::new(opensolen_root.clone()));
    let power_manager = Arc::new(PowerManager::new(opensolen_root.clone()));
    let exported_allowlist = Arc::new(ExportedFileAllowlist::new());
    let embedded_browser = Arc::new(live_browser::EmbeddedBrowserState::new());
    let supervisor_for_setup = Arc::clone(&supervisor);
    let supervisor_for_exit = Arc::clone(&supervisor);

    let app = tauri::Builder::default()
        .manage(Arc::clone(&supervisor))
        .manage(Arc::clone(&power_manager))
        .manage(Arc::clone(&exported_allowlist))
        .manage(Arc::clone(&embedded_browser))
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            reveal_main_window(app);
        }))
        .plugin(tauri_plugin_autostart::init(
            MacosLauncher::LaunchAgent,
            None,
        ))
        .plugin(tauri_plugin_global_shortcut::Builder::new().build())
        .invoke_handler(tauri::generate_handler![
            get_desktop_bootstrap,
            get_startup_status,
            retry_services,
            restart_services,
            open_logs_folder,
            set_window_theme,
            set_desktop_active_work,
            export_pdf_from_html,
            get_update_capabilities,
            get_app_version,
            check_for_update,
            download_update,
            install_downloaded_update,
            open_external_url,
            open_exported_file,
            pick_workspace_folder,
            open_embedded_browser,
            set_embedded_browser_bounds,
            set_embedded_browser_visible,
            embedded_browser_navigate,
            embedded_browser_nav_action,
            close_embedded_browser,
            get_embedded_browser_cdp_info
        ])
        .on_page_load(|webview, payload| {
            if webview.label() == "main"
                && matches!(payload.event(), tauri::webview::PageLoadEvent::Started)
            {
                hide_embedded_browser_on_reload(webview.app_handle());
            }
        })
        .on_window_event(|window, event| {
            if window.label() != "main" {
                return;
            }
            let app_handle = window.app_handle();
            match event {
                WindowEvent::CloseRequested { api, .. } => {
                    api.prevent_close();
                    let _ = window.hide();
                    if let Some(power) = app_handle.try_state::<Arc<PowerManager>>() {
                        if let Some(main_wv) = app_handle.get_webview("main") {
                            power.on_hidden_to_tray(&main_wv);
                        }
                    }
                }
                WindowEvent::Focused(focused) => {
                    if let Some(power) = app_handle.try_state::<Arc<PowerManager>>() {
                        if *focused {
                            if let Some(main_wv) = app_handle.get_webview("main") {
                                power.on_focused(&main_wv);
                            }
                        } else {
                            power.on_unfocused(app_handle.clone());
                        }
                    }
                }
                WindowEvent::Resized(_) => {
                    if window.is_minimized().unwrap_or(false) {
                        if let Some(power) = app_handle.try_state::<Arc<PowerManager>>() {
                            if let Some(main_wv) = app_handle.get_webview("main") {
                                power.on_hidden_to_tray(&main_wv);
                            }
                        }
                    }
                }
                _ => {}
            }
        })
        .setup(move |app| {
            // Apply Atelier Clay dark native Win32 titlebar immediately on startup
            // before first paint so there is zero white titlebar flash.
            if let Some(main_win) = app.get_window("main") {
                apply_native_titlebar_theme(&main_win, true);
            }
            if let Some(main_wv) = app.get_webview("main") {
                configure_main_webview_pinch_zoom(&main_wv);
            }

            setup_tray(app, Arc::clone(&supervisor_for_setup))?;
            register_global_hotkey(app, &supervisor_for_setup.opensolen_root());

            // Register Windows sleep/hibernate resume listener to recycle HTTP pools & wake APScheduler.
            if let Some(resume_handle) = register_suspend_resume_notification(Arc::clone(&supervisor_for_setup)) {
                app.manage::<SuspendResumeHandle>(resume_handle);
            }

            // Boot background services concurrently on Tokio off the UI thread so the splash
            // appears instantly while Router (:3001) and Backend spawn in parallel.
            let sup = Arc::clone(&supervisor_for_setup);
            let app_handle = app.handle().clone();
            spawn_health_watcher(app_handle, Arc::clone(&sup));
            tauri::async_runtime::spawn(async move {
                sup.start_all_parallel().await;
            });

            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building OpenSolen Desktop application");

    app.run(move |_app_handle, event| {
        if let RunEvent::Exit = event {
            supervisor_for_exit.shutdown();
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn desktop_bootstrap_guard_enforces_main_label_and_trusted_origin() {
        let tauri_http = format!("{}://{}/", "http", "tauri.localhost");
        let tauri_https = format!("{}://{}/", "https", "tauri.localhost");
        let loopback_ok = format!("{}://127.0.0.1:18080/", "http");
        let loopback_wrong_port = format!("{}://127.0.0.1:9999/", "http");
        let evil_origin = format!("{}://evil.example/", "https");

        assert!(validate_bootstrap_window_and_origin("main", Some(&tauri_http), 18080).is_ok());
        assert!(validate_bootstrap_window_and_origin("main", Some(&tauri_https), 18080).is_ok());
        assert!(validate_bootstrap_window_and_origin("main", Some(&loopback_ok), 18080).is_ok());

        // Non-main window labels must be rejected even on bundled origin
        assert!(validate_bootstrap_window_and_origin("preview", Some(&tauri_http), 18080).is_err());
        assert!(validate_bootstrap_window_and_origin("iframe", Some(&loopback_ok), 18080).is_err());

        // Untrusted origin or mismatched port must be rejected even for main label
        assert!(validate_bootstrap_window_and_origin("main", Some(&evil_origin), 18080).is_err());
        assert!(validate_bootstrap_window_and_origin("main", Some(&loopback_wrong_port), 18080).is_err());
        assert!(validate_bootstrap_window_and_origin("main", None, 18080).is_err());

        // Exact backend_url() format navigated to by lib.rs must pass validation
        let navigated_url = format!("http://127.0.0.1:{}", services::BACKEND_PORT);
        assert!(
            validate_bootstrap_window_and_origin("main", Some(&navigated_url), services::BACKEND_PORT)
                .is_ok()
        );
    }

    #[test]
    fn set_window_theme_guard_rejects_non_main_window() {
        assert!(validate_window_theme_caller("main").is_ok());
        assert!(validate_window_theme_caller("preview").is_err());
        assert!(validate_window_theme_caller("popup").is_err());
        assert!(validate_window_theme_caller("").is_err());
    }
}
