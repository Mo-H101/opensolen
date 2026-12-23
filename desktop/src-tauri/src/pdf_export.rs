//! Hidden Tauri v2 WebView2 `PrintToPdf` native export module (M5.1 / SPEC_04 §5 & SPEC_06 §3).
//!
//! Security & Reliability Invariants:
//! - NEVER uses `NavigateToString` (hits Chromium's 2 MB IPC limit & breaks embedded fonts).
//! - Maps a unique temporary staging directory to virtual host `export.local` via
//!   `ICoreWebView2_3::SetVirtualHostNameToFolderMapping` (`DENY_CORS`).
//! - Hidden window is locked down with `visible(false)`, `skip_taskbar(true)`,
//!   `SetIsScriptEnabled(false)`, `SetIsWebMessageEnabled(false)`,
//!   `SetAreDevToolsEnabled(false)`, and `SetAreDefaultContextMenusEnabled(false)`.
//! - `WebResourceRequested` blocks every URI not starting with `export.local` HTTPS origin.
//! - `NavigationStarting` cancels every URI except `export.local/export.html` and `about:blank`.
//! - Enforces a strict 30-second timeout, always destroys the hidden window, and removes the staging dir.

use std::fs;
use std::path::{Component, Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use tauri::{AppHandle, WebviewUrl, WebviewWindowBuilder};

const EXPORT_VIRTUAL_HOST: &str = "export.local";
const EXPORT_ENTRY_PATH: &str = "export.html";
const PRINT_TIMEOUT: Duration = Duration::from_secs(30);

fn export_uri_prefix() -> String {
    format!("{}://{}/", "https", EXPORT_VIRTUAL_HOST)
}

fn export_entry_uri() -> String {
    format!("{}{}", export_uri_prefix(), EXPORT_ENTRY_PATH)
}

/// Validates that `export_pdf_from_html` is invoked ONLY by the `main` window.
pub fn validate_pdf_export_caller(window_label: &str) -> Result<(), String> {
    if window_label == "main" {
        Ok(())
    } else {
        Err(format!(
            "Forbidden: export_pdf_from_html denied for window '{window_label}'"
        ))
    }
}

/// Returns `true` iff `uri` is strictly under the `export.local` HTTPS virtual host.
pub fn is_allowed_export_subresource_uri(uri: &str) -> bool {
    let trimmed = uri.trim();
    let prefix = export_uri_prefix();
    if trimmed.len() <= prefix.len() {
        return false;
    }
    trimmed[..prefix.len()].eq_ignore_ascii_case(&prefix)
}

/// Returns `true` iff `uri` is the `export.local` entry HTML or `about:blank`.
pub fn is_allowed_export_navigation_uri(uri: &str) -> bool {
    let trimmed = uri.trim();
    trimmed.eq_ignore_ascii_case(&export_entry_uri()) || trimmed.eq_ignore_ascii_case("about:blank")
}

/// Validates that a destination PDF path has a `.pdf` extension and no `..` traversal.
pub fn validate_pdf_output_path(path: &Path) -> Result<PathBuf, String> {
    if path.as_os_str().is_empty() {
        return Err("Output PDF path cannot be empty.".to_string());
    }
    for comp in path.components() {
        if matches!(comp, Component::ParentDir) {
            return Err("Output PDF path must not contain parent traversal ('..').".to_string());
        }
    }
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .map(|s| s.to_ascii_lowercase());
    if ext.as_deref() != Some("pdf") {
        return Err("Output path must end with a .pdf extension.".to_string());
    }
    Ok(path.to_path_buf())
}

fn sanitize_pdf_basename(raw: &str) -> String {
    let stripped = raw
        .trim()
        .trim_end_matches(".pdf")
        .trim_end_matches(".PDF")
        .trim_end_matches(".html")
        .trim_end_matches(".HTML");
    let cleaned: String = stripped
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || c == '-' || c == '_' || c == ' ' {
                c
            } else {
                '-'
            }
        })
        .collect();
    let collapsed = cleaned.trim().trim_matches(|c| c == '.' || c == '-' || c == '_');
    if collapsed.is_empty() {
        "opensolen-export".to_string()
    } else {
        collapsed.chars().take(80).collect()
    }
}

/// Resolves the output PDF path from an optional explicit destination or defaults
/// into the user's Downloads folder (falling back to system temp).
pub fn resolve_pdf_output_path(
    suggested_filename: &str,
    output_path: Option<&str>,
) -> Result<PathBuf, String> {
    if let Some(raw_out) = output_path.map(str::trim).filter(|s| !s.is_empty()) {
        return validate_pdf_output_path(Path::new(raw_out));
    }

    let base_name = sanitize_pdf_basename(suggested_filename);
    let target_dir = std::env::var_os("USERPROFILE")
        .map(PathBuf::from)
        .map(|p| p.join("Downloads"))
        .filter(|p| p.is_dir())
        .unwrap_or_else(std::env::temp_dir);

    let mut candidate = target_dir.join(format!("{base_name}.pdf"));
    if candidate.exists() {
        let ts = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        candidate = target_dir.join(format!("{base_name}-{ts}.pdf"));
    }
    validate_pdf_output_path(&candidate)
}

fn generate_staging_id() -> String {
    let mut bytes = [0u8; 8];
    if getrandom::fill(&mut bytes).is_ok() {
        let mut out = String::with_capacity(16);
        for b in bytes {
            out.push_str(&format!("{b:02x}"));
        }
        return out;
    }
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_nanos())
        .unwrap_or(0);
    format!("{}-{nanos}", std::process::id())
}

/// Stages bundled local `.woff2` variable fonts into `<staging_dir>/fonts/` so
/// `@font-face` rules in `export.html` resolve offline via `export.local`.
fn stage_export_fonts(opensolen_root: &Path, staging_fonts_dir: &Path) {
    let _ = fs::create_dir_all(staging_fonts_dir);

    let font_mappings: [(&str, &str); 3] = [
        ("inter-latin-wght-normal", "Inter-Variable.woff2"),
        ("vazirmatn-arabic-wght-normal", "Vazirmatn-Arabic-Variable.woff2"),
        ("jetbrains-mono-latin-wght-normal", "JetBrainsMono-Variable.woff2"),
    ];

    let search_dirs = [
        opensolen_root.join("frontend").join("dist").join("assets"),
        opensolen_root
            .join("desktop")
            .join("src-tauri")
            .join("resources")
            .join("fonts"),
    ];

    for dir in search_dirs {
        let Ok(entries) = fs::read_dir(&dir) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            let Some(file_name) = path.file_name().and_then(|n| n.to_str()) else {
                continue;
            };
            let lower = file_name.to_ascii_lowercase();
            if !lower.ends_with(".woff2") {
                continue;
            }
            for (prefix, target_name) in &font_mappings {
                let target_path = staging_fonts_dir.join(target_name);
                if !target_path.exists()
                    && (lower.starts_with(prefix) || lower == target_name.to_ascii_lowercase())
                {
                    let _ = fs::copy(&path, &target_path);
                }
            }
        }
    }
}

/// Renders static, script-free HTML to a native PDF file using a single-use hidden
/// WebView2 window backed by `export.local` virtual host mapping.
pub async fn export_html_to_pdf(
    app: &AppHandle,
    opensolen_root: &Path,
    html_content: &str,
    output_path: &Path,
    a4_paper: bool,
) -> Result<PathBuf, String> {
    let validated_output = validate_pdf_output_path(output_path)?;
    if let Some(parent) = validated_output.parent() {
        fs::create_dir_all(parent)
            .map_err(|e| format!("Failed to create output directory {}: {e}", parent.display()))?;
    }

    let id = generate_staging_id();
    let staging_dir = std::env::temp_dir().join(format!("opensolen-pdf-{id}"));
    fs::create_dir_all(&staging_dir)
        .map_err(|e| format!("Failed to create PDF staging dir: {e}"))?;

    let html_file = staging_dir.join(EXPORT_ENTRY_PATH);
    if let Err(err) = fs::write(&html_file, html_content.as_bytes()) {
        let _ = fs::remove_dir_all(&staging_dir);
        return Err(format!("Failed to write staged export.html: {err}"));
    }
    stage_export_fonts(opensolen_root, &staging_dir.join("fonts"));

    let win_label = format!("opensolen-pdf-export-{id}");
    let blank_url = "about:blank"
        .parse()
        .map_err(|e| format!("Failed to parse about:blank URL: {e}"))?;

    let win = match WebviewWindowBuilder::new(app, &win_label, WebviewUrl::External(blank_url))
        .title("OpenSolen PDF Export")
        .visible(false)
        .skip_taskbar(true)
        .inner_size(900.0, 1200.0)
        .build()
    {
        Ok(w) => w,
        Err(err) => {
            let _ = fs::remove_dir_all(&staging_dir);
            return Err(format!(
                "Failed to spawn hidden PDF export WebView2 window: {err}"
            ));
        }
    };

    let render_result =
        run_platform_print_to_pdf(&win, &staging_dir, &validated_output, a4_paper).await;

    // Always destroy the hidden WebView2 window and delete the staging directory
    let _ = win.destroy();
    let _ = fs::remove_dir_all(&staging_dir);

    render_result.map(|_| validated_output)
}

#[cfg(target_os = "windows")]
async fn run_platform_print_to_pdf(
    win: &tauri::WebviewWindow,
    staging_dir: &Path,
    output_path: &Path,
    a4_paper: bool,
) -> Result<(), String> {
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::{mpsc, Arc};

    use webview2_com::Microsoft::Web::WebView2::Win32::{
        ICoreWebView2Environment, ICoreWebView2Environment6, ICoreWebView2_2, ICoreWebView2_3,
        ICoreWebView2_7, COREWEBVIEW2_HOST_RESOURCE_ACCESS_KIND_DENY_CORS,
        COREWEBVIEW2_PRINT_ORIENTATION_PORTRAIT, COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL,
    };
    use webview2_com::{
        NavigationCompletedEventHandler, NavigationStartingEventHandler,
        PrintToPdfCompletedHandler, WebResourceRequestedEventHandler,
    };
    use windows_core::{w, Interface, HSTRING, PWSTR};

    let (tx, rx) = mpsc::sync_channel::<Result<(), String>>(1);
    let staging_str = staging_dir.to_string_lossy().into_owned();
    let output_str = output_path.to_string_lossy().into_owned();
    let entry_uri = export_entry_uri();
    let tx_outer = tx.clone();

    win.with_webview(move |webview| {
        let setup_res: Result<(), String> = (|| unsafe {
            let controller = webview.controller();
            let core = controller
                .CoreWebView2()
                .map_err(|e| format!("CoreWebView2 unavailable: {e}"))?;

            // 1. Lock down WebView2 settings (zero script, zero messaging, zero DevTools)
            let settings = core
                .Settings()
                .map_err(|e| format!("Failed to get ICoreWebView2Settings: {e}"))?;
            settings
                .SetIsScriptEnabled(false)
                .map_err(|e| format!("SetIsScriptEnabled(false) failed: {e}"))?;
            settings
                .SetIsWebMessageEnabled(false)
                .map_err(|e| format!("SetIsWebMessageEnabled(false) failed: {e}"))?;
            settings
                .SetAreDevToolsEnabled(false)
                .map_err(|e| format!("SetAreDevToolsEnabled(false) failed: {e}"))?;
            settings
                .SetAreDefaultContextMenusEnabled(false)
                .map_err(|e| format!("SetAreDefaultContextMenusEnabled(false) failed: {e}"))?;

            // 2. Map staging folder to export.local (DENY_CORS, zero NavigateToString)
            let core3: ICoreWebView2_3 = core
                .cast()
                .map_err(|e| format!("ICoreWebView2_3 unavailable: {e}"))?;
            let host_h = HSTRING::from(EXPORT_VIRTUAL_HOST);
            let folder_h = HSTRING::from(&staging_str);
            core3
                .SetVirtualHostNameToFolderMapping(
                    &host_h,
                    &folder_h,
                    COREWEBVIEW2_HOST_RESOURCE_ACCESS_KIND_DENY_CORS,
                )
                .map_err(|e| format!("SetVirtualHostNameToFolderMapping failed: {e}"))?;

            let core2: ICoreWebView2_2 = core
                .cast()
                .map_err(|e| format!("ICoreWebView2_2 unavailable: {e}"))?;
            let env: ICoreWebView2Environment = core2
                .Environment()
                .map_err(|e| format!("ICoreWebView2Environment unavailable: {e}"))?;

            // 3. Block ALL external subresources (allow ONLY export.local HTTPS)
            core.AddWebResourceRequestedFilter(w!("*"), COREWEBVIEW2_WEB_RESOURCE_CONTEXT_ALL)
                .map_err(|e| format!("AddWebResourceRequestedFilter failed: {e}"))?;
            let env_for_req = env.clone();
            let mut req_token = 0i64;
            let req_handler = WebResourceRequestedEventHandler::create(Box::new(
                move |_sender, args| {
                    if let Some(args) = args {
                        if let Ok(req) = args.Request() {
                            let mut uri_ptr = PWSTR::null();
                            if req.Uri(&mut uri_ptr).is_ok() {
                                let uri = uri_ptr.to_string().unwrap_or_default();
                                if !is_allowed_export_subresource_uri(&uri) {
                                    if let Ok(resp) = env_for_req.CreateWebResourceResponse(
                                        None,
                                        403,
                                        w!("Forbidden"),
                                        w!("Content-Type: text/plain"),
                                    ) {
                                        let _ = args.SetResponse(&resp);
                                    }
                                }
                            }
                        }
                    }
                    Ok(())
                },
            ));
            core.add_WebResourceRequested(&req_handler, &mut req_token)
                .map_err(|e| format!("add_WebResourceRequested failed: {e}"))?;

            // 4. Block ALL navigations except export.local/export.html and about:blank
            let mut nav_start_token = 0i64;
            let nav_start_handler = NavigationStartingEventHandler::create(Box::new(
                move |_sender, args| {
                    if let Some(args) = args {
                        let mut uri_ptr = PWSTR::null();
                        if args.Uri(&mut uri_ptr).is_ok() {
                            let uri = uri_ptr.to_string().unwrap_or_default();
                            if !is_allowed_export_navigation_uri(&uri) {
                                let _ = args.SetCancel(true);
                            }
                        }
                    }
                    Ok(())
                },
            ));
            core.add_NavigationStarting(&nav_start_handler, &mut nav_start_token)
                .map_err(|e| format!("add_NavigationStarting failed: {e}"))?;

            // 5. On NavigationCompleted, configure ICoreWebView2PrintSettings and call PrintToPdf
            let printed_once = Arc::new(AtomicBool::new(false));
            let env_for_print = env.clone();
            let core_for_print = core.clone();
            let output_for_print = output_str.clone();
            let tx_nav = tx.clone();
            let mut nav_done_token = 0i64;
            let nav_done_handler = NavigationCompletedEventHandler::create(Box::new(
                move |_sender, args| {
                    if printed_once.swap(true, Ordering::SeqCst) {
                        return Ok(());
                    }
                    if let Some(args) = args {
                        let mut is_success = windows_core::BOOL(0);
                        if args.IsSuccess(&mut is_success).is_ok() && !is_success.as_bool() {
                            let _ =
                                tx_nav.send(Err("Hidden WebView2 navigation failed.".to_string()));
                            return Ok(());
                        }
                    }

                    let print_res: Result<(), String> = (|| {
                        let env6: ICoreWebView2Environment6 = env_for_print
                            .cast()
                            .map_err(|e| format!("ICoreWebView2Environment6 unavailable: {e}"))?;
                        let print_settings = env6
                            .CreatePrintSettings()
                            .map_err(|e| format!("CreatePrintSettings failed: {e}"))?;
                        print_settings
                            .SetOrientation(COREWEBVIEW2_PRINT_ORIENTATION_PORTRAIT)
                            .map_err(|e| format!("SetOrientation failed: {e}"))?;
                        print_settings
                            .SetShouldPrintBackgrounds(true)
                            .map_err(|e| format!("SetShouldPrintBackgrounds failed: {e}"))?;
                        print_settings
                            .SetShouldPrintHeaderAndFooter(false)
                            .map_err(|e| format!("SetShouldPrintHeaderAndFooter failed: {e}"))?;
                        if a4_paper {
                            let _ = print_settings.SetPageWidth(8.27);
                            let _ = print_settings.SetPageHeight(11.69);
                        } else {
                            let _ = print_settings.SetPageWidth(8.5);
                            let _ = print_settings.SetPageHeight(11.0);
                        }
                        let _ = print_settings.SetMarginTop(0.5);
                        let _ = print_settings.SetMarginBottom(0.5);
                        let _ = print_settings.SetMarginLeft(0.5);
                        let _ = print_settings.SetMarginRight(0.5);

                        let core7: ICoreWebView2_7 = core_for_print
                            .cast()
                            .map_err(|e| format!("ICoreWebView2_7 unavailable: {e}"))?;
                        let out_h = HSTRING::from(&output_for_print);
                        let tx_done = tx_nav.clone();
                        let done_handler = PrintToPdfCompletedHandler::create(Box::new(
                            move |hr, is_successful| {
                                if hr.is_ok() && is_successful {
                                    let _ = tx_done.send(Ok(()));
                                } else {
                                    let _ = tx_done.send(Err(format!(
                                        "WebView2 PrintToPdf failed (hr={hr:?}, success={is_successful})"
                                    )));
                                }
                                Ok(())
                            },
                        ));
                        core7
                            .PrintToPdf(&out_h, &print_settings, &done_handler)
                            .map_err(|e| format!("PrintToPdf invocation failed: {e}"))?;
                        Ok(())
                    })();

                    if let Err(err) = print_res {
                        let _ = tx_nav.send(Err(err));
                    }
                    Ok(())
                },
            ));
            core.add_NavigationCompleted(&nav_done_handler, &mut nav_done_token)
                .map_err(|e| format!("add_NavigationCompleted failed: {e}"))?;

            // 6. Navigate to virtual host entry point (NEVER NavigateToString)
            let entry_h = HSTRING::from(&entry_uri);
            core.Navigate(&entry_h)
                .map_err(|e| format!("Navigate(export.local) failed: {e}"))?;
            Ok(())
        })();

        if let Err(err) = setup_res {
            let _ = tx_outer.send(Err(err));
        }
    })
    .map_err(|e| format!("with_webview failed: {e}"))?;

    // Await PrintToPdf completion off the UI thread with a strict 30-second timeout
    tauri::async_runtime::spawn_blocking(move || match rx.recv_timeout(PRINT_TIMEOUT) {
        Ok(res) => res,
        Err(mpsc::RecvTimeoutError::Timeout) => {
            Err("PDF export timed out after 30 seconds.".to_string())
        }
        Err(mpsc::RecvTimeoutError::Disconnected) => {
            Err("PDF export channel closed before completion.".to_string())
        }
    })
    .await
    .map_err(|e| format!("PDF export task join failed: {e}"))?
}

#[cfg(not(target_os = "windows"))]
async fn run_platform_print_to_pdf(
    _win: &tauri::WebviewWindow,
    _staging_dir: &Path,
    _output_path: &Path,
    _a4_paper: bool,
) -> Result<(), String> {
    Err("Native WebView2 PrintToPdf is supported on Windows desktop builds only.".to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn main_window_guard_rejects_non_main_windows() {
        assert!(validate_pdf_export_caller("main").is_ok());
        assert!(validate_pdf_export_caller("opensolen-pdf-export-1").is_err());
        assert!(validate_pdf_export_caller("preview").is_err());
        assert!(validate_pdf_export_caller("").is_err());
    }

    #[test]
    fn export_local_uri_allowlist_filters_subresources_and_navigations() {
        let allowed_html = format!("{}://{}/export.html", "https", EXPORT_VIRTUAL_HOST);
        let allowed_inter = format!(
            "{}://{}/fonts/Inter-Variable.woff2",
            "https", EXPORT_VIRTUAL_HOST
        );
        let allowed_vazir = format!(
            "{}://{}/fonts/Vazirmatn-Arabic-Variable.woff2",
            "https", EXPORT_VIRTUAL_HOST
        );
        let evil_site = format!("{}://{}/", "https", "evil.example");
        let spoofed_host = format!(
            "{}://{}.{}/font.woff2",
            "https", EXPORT_VIRTUAL_HOST, "evil.example"
        );
        let file_uri = format!("{}:///C:/Windows/win.ini", "file");
        let loopback_uri = format!("{}://127.0.0.1:8080/api/health", "http");
        let insecure_export = format!("{}://{}/export.html", "http", EXPORT_VIRTUAL_HOST);
        let bare_root = format!("{}://{}/", "https", EXPORT_VIRTUAL_HOST);
        let other_page = format!("{}://{}/other.html", "https", EXPORT_VIRTUAL_HOST);

        // Allowed subresources
        assert!(is_allowed_export_subresource_uri(&allowed_html));
        assert!(is_allowed_export_subresource_uri(&allowed_inter));
        assert!(is_allowed_export_subresource_uri(&allowed_vazir));

        // Rejected subresources
        assert!(!is_allowed_export_subresource_uri(&evil_site));
        assert!(!is_allowed_export_subresource_uri(&spoofed_host));
        assert!(!is_allowed_export_subresource_uri(&file_uri));
        assert!(!is_allowed_export_subresource_uri(&loopback_uri));
        assert!(!is_allowed_export_subresource_uri(&insecure_export));
        assert!(!is_allowed_export_subresource_uri(&bare_root));

        // Navigation allowlist
        assert!(is_allowed_export_navigation_uri(&allowed_html));
        assert!(is_allowed_export_navigation_uri("about:blank"));
        assert!(!is_allowed_export_navigation_uri(&other_page));
        assert!(!is_allowed_export_navigation_uri(&evil_site));
        assert!(!is_allowed_export_navigation_uri("javascript:alert(1)"));
    }

    #[test]
    fn pdf_output_path_validation_blocks_traversal_and_non_pdf_extensions() {
        assert!(validate_pdf_output_path(Path::new(r"C:\Users\demo\Downloads\chat.pdf")).is_ok());
        assert!(validate_pdf_output_path(Path::new("notes.PDF")).is_ok());

        // Reject missing or non-PDF extensions
        assert!(validate_pdf_output_path(Path::new(r"C:\Users\demo\Downloads\chat.html")).is_err());
        assert!(validate_pdf_output_path(Path::new(r"C:\Users\demo\Downloads\chat.exe")).is_err());
        assert!(validate_pdf_output_path(Path::new(r"C:\Users\demo\Downloads\chat")).is_err());
        assert!(validate_pdf_output_path(Path::new("")).is_err());

        // Reject path traversal
        assert!(validate_pdf_output_path(Path::new(r"..\escape.pdf")).is_err());
        assert!(validate_pdf_output_path(Path::new(r"C:\Users\demo\..\secret.pdf")).is_err());
    }
}
