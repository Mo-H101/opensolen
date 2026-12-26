//! Security unit tests for Tauri v2 CSP, least-privilege capabilities, and release DevTools lockdown (M2.3 / SPEC_04).

use serde_json::Value;
use std::fs;
use std::path::PathBuf;

fn manifest_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
}

#[test]
fn tauri_conf_enforces_strict_csp_and_asset_modification() {
    let conf_path = manifest_dir().join("tauri.conf.json");
    let raw = fs::read_to_string(&conf_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", conf_path.display()));
    let json: Value = serde_json::from_str(&raw)
        .unwrap_or_else(|e| panic!("Invalid JSON in tauri.conf.json: {e}"));

    let security = json
        .get("app")
        .and_then(|a| a.get("security"))
        .expect("app.security must be present in tauri.conf.json");

    assert_eq!(
        security.get("dangerousDisableAssetCspModification"),
        Some(&Value::Bool(false)),
        "dangerousDisableAssetCspModification must be explicitly false"
    );

    let csp = security
        .get("csp")
        .and_then(|c| c.as_str())
        .expect("app.security.csp must be a non-empty string");

    assert!(
        csp.contains("img-src 'self' blob: data:"),
        "CSP must restrict img-src to 'self' blob: data: (got: {csp})"
    );
    assert!(
        csp.contains("object-src 'none'"),
        "CSP must set object-src 'none' (got: {csp})"
    );
    assert!(
        csp.contains("script-src 'self'"),
        "CSP must enforce script-src 'self' (got: {csp})"
    );
    assert!(
        csp.contains("base-uri 'none'"),
        "CSP must set base-uri 'none' (got: {csp})"
    );
    assert!(
        csp.contains("form-action 'none'"),
        "CSP must set form-action 'none' (got: {csp})"
    );
    assert!(
        csp.contains("frame-ancestors 'none'"),
        "CSP must set frame-ancestors 'none' (got: {csp})"
    );
}

#[test]
fn capabilities_bind_strictly_to_main_with_least_privilege() {
    let caps_dir = manifest_dir().join("capabilities");
    let entries = fs::read_dir(&caps_dir)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", caps_dir.display()));

    let mut checked = 0usize;
    for entry in entries {
        let path = entry.expect("dir entry").path();
        if path.extension().and_then(|s| s.to_str()) != Some("json") {
            continue;
        }
        checked += 1;
        let raw = fs::read_to_string(&path)
            .unwrap_or_else(|e| panic!("Failed to read {}: {e}", path.display()));
        let json: Value = serde_json::from_str(&raw)
            .unwrap_or_else(|e| panic!("Invalid JSON in {}: {e}", path.display()));

        let windows: Vec<&str> = json
            .get("windows")
            .and_then(|w| w.as_array())
            .expect("capability must declare windows array")
            .iter()
            .filter_map(|v| v.as_str())
            .collect();
        assert_eq!(
            windows,
            vec!["main"],
            "Capability {} must bind strictly to [\"main\"]",
            path.display()
        );

        assert_eq!(
            json.get("local"),
            Some(&Value::Bool(true)),
            "Capability {} must explicitly keep local: true",
            path.display()
        );

        let perms: Vec<&str> = json
            .get("permissions")
            .and_then(|p| p.as_array())
            .expect("capability must declare permissions array")
            .iter()
            .filter_map(|v| v.as_str())
            .collect();

        assert!(
            !perms.is_empty(),
            "Capability {} must declare explicit permissions",
            path.display()
        );
        for required_perm in [
            "allow-get-desktop-bootstrap",
            "allow-get-startup-status",
            "allow-retry-services",
            "allow-restart-services",
            "allow-open-logs-folder",
            "allow-set-window-theme",
            "allow-set-desktop-active-work",
            "allow-export-pdf-from-html",
            "allow-get-update-capabilities",
            "allow-open-external-url",
            "allow-open-exported-file",
            "allow-pick-workspace-folder",
            "allow-open-embedded-browser",
            "allow-set-embedded-browser-bounds",
            "allow-set-embedded-browser-visible",
            "allow-embedded-browser-navigate",
            "allow-embedded-browser-nav-action",
            "allow-close-embedded-browser",
            "allow-get-embedded-browser-cdp-info",
        ] {
            assert!(
                perms.contains(&required_perm),
                "Capability {} must explicitly grant {required_perm} (got: {perms:?})",
                path.display()
            );
        }
        for perm in &perms {
            let low = perm.to_ascii_lowercase();
            assert_ne!(
                low, "core:default",
                "Capability {} must not grant broad core:default",
                path.display()
            );
            assert!(
                !low.contains("shell:allow-execute") && !low.starts_with("shell:"),
                "Capability {} must not grant shell permissions (found {perm})",
                path.display()
            );
            assert!(
                !low.starts_with("fs:"),
                "Capability {} must not grant fs:* WebView permissions (found {perm})",
                path.display()
            );
        }

        // Enforce strict loopback-only remote.urls scoping (required for main window IPC
        // after navigating from loading.html to the local loopback backend)
        let remote_urls: Vec<&str> = json
            .get("remote")
            .and_then(|r| r.get("urls"))
            .and_then(|u| u.as_array())
            .expect("Capability must declare remote.urls strictly scoped to loopback")
            .iter()
            .filter_map(|v| v.as_str())
            .collect();
        assert!(
            !remote_urls.is_empty(),
            "Capability {} remote.urls must not be empty",
            path.display()
        );
        let expected_root = format!("{}://127.0.0.1:*", "http");
        let expected_subpath = format!("{}://127.0.0.1:*/*", "http");
        for pat in &remote_urls {
            assert!(
                *pat == expected_root || *pat == expected_subpath,
                "Capability {} must restrict remote.urls strictly to loopback patterns (found: {pat})",
                path.display()
            );
        }
        assert!(
            remote_urls.contains(&expected_subpath.as_str()),
            "Capability {} must include loopback subpath pattern for SPA routes (got: {remote_urls:?})",
            path.display()
        );
    }
    assert!(checked >= 1, "Expected at least one capability JSON file");
}

#[test]
fn build_rs_registers_app_manifest_commands_for_tauri_acl() {
    let build_rs_path = manifest_dir().join("build.rs");
    let raw = fs::read_to_string(&build_rs_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", build_rs_path.display()));

    assert!(
        raw.contains("AppManifest::new()") && raw.contains(".commands("),
        "build.rs must register custom commands via tauri_build::AppManifest::new().commands(...)"
    );
    for cmd in [
        "get_desktop_bootstrap",
        "get_startup_status",
        "retry_services",
        "restart_services",
        "open_logs_folder",
        "set_window_theme",
        "set_desktop_active_work",
        "export_pdf_from_html",
        "get_update_capabilities",
        "open_external_url",
        "open_exported_file",
        "pick_workspace_folder",
        "open_embedded_browser",
        "set_embedded_browser_bounds",
        "set_embedded_browser_visible",
        "embedded_browser_navigate",
        "embedded_browser_nav_action",
        "close_embedded_browser",
        "get_embedded_browser_cdp_info",
    ] {
        let quoted = format!("\"{cmd}\"");
        assert!(
            raw.contains(&quoted),
            "build.rs AppManifest::commands must register {quoted}"
        );
    }
}

#[test]
#[allow(deprecated)]
fn remote_url_pattern_matches_loopback_and_rejects_external_origins() {
    use std::str::FromStr;
    use tauri::utils::acl::RemoteUrlPattern;
    use tauri::Url;

    let cap_path = manifest_dir().join("capabilities").join("default.json");
    let raw = fs::read_to_string(&cap_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", cap_path.display()));
    let json: Value = serde_json::from_str(&raw)
        .unwrap_or_else(|e| panic!("Invalid JSON in {}: {e}", cap_path.display()));

    let patterns: Vec<RemoteUrlPattern> = json
        .get("remote")
        .and_then(|r| r.get("urls"))
        .and_then(|u| u.as_array())
        .expect("default.json must declare remote.urls")
        .iter()
        .filter_map(|v| v.as_str())
        .map(|s| {
            RemoteUrlPattern::from_str(s)
                .unwrap_or_else(|e| panic!("Invalid Tauri URLPattern '{s}': {e}"))
        })
        .collect();

    let matches_any = |raw_url: &str| {
        let parsed = Url::parse(raw_url).expect("valid test URL");
        patterns.iter().any(|p| p.test(&parsed))
    };

    let loopback_root = format!("{}://127.0.0.1:8080/", "http");
    let loopback_spa = format!("{}://127.0.0.1:18080/chat/123", "http");
    let evil_https = format!("{}://evil.example/", "https");
    let evil_http_port = format!("{}://evil.example:8080/", "http");
    let evil_lookalike = format!("{}://127.0.0.1.evil.example:8080/", "http");

    assert!(
        matches_any(&loopback_root),
        "Tauri URLPattern must match {loopback_root}"
    );
    assert!(
        matches_any(&loopback_spa),
        "Tauri URLPattern must match loopback SPA subpaths"
    );
    assert!(
        !matches_any(&evil_https),
        "Tauri URLPattern must reject {evil_https}"
    );
    assert!(
        !matches_any(&evil_http_port),
        "Tauri URLPattern must reject {evil_http_port}"
    );
    assert!(
        !matches_any(&evil_lookalike),
        "Tauri URLPattern must reject lookalike subdomain origins"
    );
}

#[test]
fn cargo_toml_does_not_enable_release_devtools_feature() {
    let cargo_path = manifest_dir().join("Cargo.toml");
    let raw = fs::read_to_string(&cargo_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", cargo_path.display()));
    assert!(
        !raw.contains("\"devtools\""),
        "Cargo.toml must not enable the Tauri devtools feature in release builds"
    );
}

#[test]
fn tauri_conf_enforces_nsis_lzma_webview2_bootstrapper_and_no_unsigned_updater_artifacts() {
    let conf_path = manifest_dir().join("tauri.conf.json");
    let raw = fs::read_to_string(&conf_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", conf_path.display()));
    let json: Value = serde_json::from_str(&raw)
        .unwrap_or_else(|e| panic!("Invalid JSON in tauri.conf.json: {e}"));

    let bundle = json
        .get("bundle")
        .expect("bundle section must be present in tauri.conf.json");
    assert_eq!(
        bundle.get("createUpdaterArtifacts"),
        Some(&Value::Bool(false)),
        "bundle.createUpdaterArtifacts must be false (signing runs in M6.2 release workflow)"
    );

    let windows = bundle
        .get("windows")
        .expect("bundle.windows must be present in tauri.conf.json");
    assert_eq!(
        windows
            .get("webviewInstallMode")
            .and_then(|m| m.get("type"))
            .and_then(|t| t.as_str()),
        Some("embedBootstrapper"),
        "bundle.windows.webviewInstallMode.type must be embedBootstrapper"
    );
    assert_eq!(
        windows.get("minimumWebview2Version").and_then(|v| v.as_str()),
        Some("120.0.2210.61"),
        "bundle.windows.minimumWebview2Version must be pinned to 120.0.2210.61"
    );

    let nsis = windows
        .get("nsis")
        .expect("bundle.windows.nsis must be present in tauri.conf.json");
    assert_eq!(
        nsis.get("compression").and_then(|c| c.as_str()),
        Some("lzma"),
        "bundle.windows.nsis.compression must be lzma"
    );
    assert_eq!(
        nsis.get("installerHooks").and_then(|h| h.as_str()),
        Some("nsis/installer-hooks.nsh"),
        "bundle.windows.nsis.installerHooks must point to nsis/installer-hooks.nsh"
    );
    assert_eq!(
        nsis.get("displayLanguageSelector"),
        Some(&Value::Bool(false)),
        "bundle.windows.nsis.displayLanguageSelector must be false"
    );

    let updater = json
        .get("plugins")
        .and_then(|p| p.get("updater"))
        .expect("plugins.updater must be present in tauri.conf.json");
    let pubkey = updater
        .get("pubkey")
        .and_then(|v| v.as_str())
        .expect("plugins.updater.pubkey must be a string");
    assert!(
        !pubkey.trim().is_empty(),
        "plugins.updater.pubkey must be non-empty"
    );
    let endpoints: Vec<&str> = updater
        .get("endpoints")
        .and_then(|e| e.as_array())
        .expect("plugins.updater.endpoints must be an array")
        .iter()
        .filter_map(|v| v.as_str())
        .collect();
    assert!(
        endpoints
            .iter()
            .any(|u| u.starts_with("https://github.com/Mo-H101/opensolen/")),
        "plugins.updater.endpoints must point to https://github.com/Mo-H101/opensolen/... (got: {endpoints:?})"
    );
    assert_eq!(
        updater
            .get("windows")
            .and_then(|w| w.get("installMode"))
            .and_then(|m| m.as_str()),
        Some("passive"),
        "plugins.updater.windows.installMode must be passive"
    );
}

#[test]
fn nsis_installer_hooks_enforce_static_safety_invariants() {
    let hooks_path = manifest_dir().join("nsis").join("installer-hooks.nsh");
    let raw = fs::read_to_string(&hooks_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", hooks_path.display()));
    // Strip comment lines (`; ...`) so safety assertions inspect executable NSIS instructions.
    let code_only: String = raw
        .lines()
        .filter(|line| !line.trim_start().starts_with(';'))
        .collect::<Vec<_>>()
        .join("\n");
    let lower = code_only.to_ascii_lowercase();

    assert!(
        !lower.contains("wmic"),
        "installer-hooks.nsh must never invoke deprecated wmic.exe"
    );
    assert!(
        !lower.contains("taskkill /im python.exe") && !lower.contains("taskkill /f /im python.exe"),
        "installer-hooks.nsh must never issue global taskkill /IM python.exe"
    );
    assert!(
        !lower.contains("invoke-webrequest")
            && !lower.contains("curl")
            && !lower.contains("-encodedcommand"),
        "installer-hooks.nsh must never perform network downloads or encoded PowerShell"
    );
    assert!(
        code_only.contains("NSIS_HOOK_PREINSTALL")
            && code_only.contains("NSIS_HOOK_POSTINSTALL")
            && code_only.contains("NSIS_HOOK_POSTUNINSTALL"),
        "installer-hooks.nsh must define PREINSTALL, POSTINSTALL, and POSTUNINSTALL hooks"
    );
    assert!(
        code_only.contains("/UPDATE"),
        "NSIS_HOOK_POSTUNINSTALL must guard app data deletion against /UPDATE"
    );
    assert!(
        code_only.contains("$DeleteAppDataCheckboxState == 1"),
        "NSIS_HOOK_POSTUNINSTALL must guard app data deletion behind $DeleteAppDataCheckboxState == 1"
    );
    assert!(
        code_only.contains("runtime-manifest.json"),
        "NSIS_HOOK_POSTINSTALL must verify runtime-manifest.json before swapping runtime"
    );
}

#[test]
fn tauri_bundle_conf_includes_runtime_tar_for_nsis_hook() {
    let conf_path = manifest_dir().join("tauri.bundle.conf.json");
    let raw = fs::read_to_string(&conf_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", conf_path.display()));
    let json: Value = serde_json::from_str(&raw)
        .unwrap_or_else(|e| panic!("Invalid JSON in tauri.bundle.conf.json: {e}"));

    let resources: Vec<&str> = json
        .get("bundle")
        .and_then(|b| b.get("resources"))
        .and_then(|r| r.as_array())
        .expect("bundle.resources must be an array in tauri.bundle.conf.json")
        .iter()
        .filter_map(|v| v.as_str())
        .collect();
    assert!(
        resources.contains(&"resources/runtime.tar"),
        "tauri.bundle.conf.json must include resources/runtime.tar (got: {resources:?})"
    );
}

#[test]
fn nsis_english_lang_file_defines_create_desktop_and_delete_app_data() {
    let lang_path = manifest_dir().join("nsis").join("English.nsh");
    let raw = fs::read_to_string(&lang_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", lang_path.display()));
    assert!(
        raw.contains("LangString createDesktop ${LANG_ENGLISH}"),
        "English.nsh must define createDesktop so the NSIS Finish page shortcut checkbox is never blank"
    );
    assert!(
        raw.contains("LangString deleteAppData ${LANG_ENGLISH}"),
        "English.nsh must define deleteAppData for the opt-in uninstall checkbox"
    );
}

#[test]
fn open_external_url_allows_http_https_and_rejects_unsafe_schemes() {
    assert!(crate::validate_external_url("https://example.com/docs").is_ok());
    assert!(crate::validate_external_url("http://example.com/path?a=1").is_ok());
    assert!(crate::validate_external_url("file:///C:/Windows/win.ini").is_err());
    assert!(crate::validate_external_url("javascript:alert(1)").is_err());
    assert!(crate::validate_external_url("cmd:calc.exe").is_err());
    assert!(crate::validate_external_url("").is_err());
    assert!(crate::validate_main_window_caller("main", "open_external_url").is_ok());
    assert!(crate::validate_main_window_caller("popup", "open_external_url").is_err());
}

#[test]
fn open_exported_file_rejects_unlisted_paths_and_allows_registered_pdf() {
    let allowlist = crate::ExportedFileAllowlist::new();
    let temp_dir = std::env::temp_dir();
    let test_pdf = temp_dir.join(format!("opensolen-test-export-{}.pdf", std::process::id()));
    fs::write(&test_pdf, b"%PDF-1.4\n%test\n").expect("write temp test pdf");

    // Must reject before registration
    let rejected = allowlist.validate_exported_file(&test_pdf.to_string_lossy());
    assert!(rejected.is_err(), "Unregistered file path must be rejected");

    // Must allow after registration
    allowlist
        .register_exported_file(&test_pdf)
        .expect("register temp test pdf");
    let accepted = allowlist.validate_exported_file(&test_pdf.to_string_lossy());
    assert!(accepted.is_ok(), "Registered exported PDF must be allowed");

    // Must reject non-exported extensions even if file exists
    let test_exe = temp_dir.join(format!("opensolen-test-export-{}.exe", std::process::id()));
    fs::write(&test_exe, b"MZ").expect("write temp exe");
    assert!(allowlist.register_exported_file(&test_exe).is_err());
    assert!(allowlist.validate_exported_file(&test_exe.to_string_lossy()).is_err());

    let _ = fs::remove_file(&test_pdf);
    let _ = fs::remove_file(&test_exe);
}

#[test]
fn restart_services_enforces_main_window_and_trusted_origin() {
    let loopback = format!("{}://127.0.0.1:8080/", "http");
    let bundled = format!("{}://tauri.localhost/", "http");
    let untrusted = format!("{}://evil.example/", "https");

    assert!(crate::validate_restart_services_caller("main", Some(&loopback), 8080).is_ok());
    assert!(crate::validate_restart_services_caller("main", Some(&bundled), 8080).is_ok());
    assert!(crate::validate_restart_services_caller("pdf-export", Some(&loopback), 8080).is_err());
    assert!(crate::validate_restart_services_caller("main", Some(&untrusted), 8080).is_err());
}

#[test]
fn main_window_disables_tauri_drag_drop_interception_for_html5_uploads() {
    let conf_path = manifest_dir().join("tauri.conf.json");
    let raw = fs::read_to_string(&conf_path)
        .unwrap_or_else(|e| panic!("Failed to read {}: {e}", conf_path.display()));
    let json: Value = serde_json::from_str(&raw)
        .unwrap_or_else(|e| panic!("Invalid JSON in tauri.conf.json: {e}"));
    let windows = json
        .get("app")
        .and_then(|a| a.get("windows"))
        .and_then(|w| w.as_array())
        .expect("app.windows array must exist");
    let main_win = windows
        .iter()
        .find(|w| w.get("label").and_then(|l| l.as_str()) == Some("main"))
        .expect("main window must exist");
    assert_eq!(
        main_win.get("dragDropEnabled"),
        Some(&Value::Bool(false)),
        "main window must set dragDropEnabled: false so HTML5 drag-and-drop works in WebView2"
    );
    assert!(crate::validate_main_window_caller("main", "pick_workspace_folder").is_ok());
    assert!(crate::validate_main_window_caller("popup", "pick_workspace_folder").is_err());
}

#[test]
fn embedded_browser_validates_schemes_nav_actions_and_main_window_only() {
    use crate::live_browser::{
        validate_embedded_browser_caller, validate_embedded_browser_url, validate_nav_action,
    };

    // Allowed URL schemes
    assert!(validate_embedded_browser_url("https://example.com/docs").is_ok());
    assert!(validate_embedded_browser_url("http://example.com/path?x=1").is_ok());
    assert!(validate_embedded_browser_url("about:blank").is_ok());

    // Blocked URL schemes
    assert!(validate_embedded_browser_url("file:///C:/Windows/win.ini").is_err());
    assert!(validate_embedded_browser_url("javascript:alert(1)").is_err());
    assert!(validate_embedded_browser_url("data:text/html,<script>alert(1)</script>").is_err());
    assert!(validate_embedded_browser_url("cmd:calc.exe").is_err());
    assert!(validate_embedded_browser_url("").is_err());

    // Main window caller enforcement
    for cmd in [
        "open_embedded_browser",
        "set_embedded_browser_bounds",
        "set_embedded_browser_visible",
        "embedded_browser_navigate",
        "embedded_browser_nav_action",
        "close_embedded_browser",
        "get_embedded_browser_cdp_info",
    ] {
        assert!(validate_embedded_browser_caller("main", cmd).is_ok());
        assert!(validate_embedded_browser_caller("live-browser", cmd).is_err());
        assert!(validate_embedded_browser_caller("popup", cmd).is_err());
    }

    // Nav actions
    assert_eq!(validate_nav_action("back").as_deref(), Ok("back"));
    assert_eq!(validate_nav_action("forward").as_deref(), Ok("forward"));
    assert_eq!(validate_nav_action("reload").as_deref(), Ok("reload"));
    assert!(validate_nav_action("eval").is_err());
}

#[test]
fn embedded_browser_clamps_non_zero_minimum_bounds() {
    use crate::live_browser::{sanitize_bounds, MIN_BROWSER_HEIGHT, MIN_BROWSER_WIDTH};

    let (pos0, size0) = sanitize_bounds(0.0, 0.0, 0.0, 0.0);
    assert_eq!(pos0.x, 0.0);
    assert_eq!(pos0.y, 0.0);
    assert_eq!(size0.width, MIN_BROWSER_WIDTH);
    assert_eq!(size0.height, MIN_BROWSER_HEIGHT);

    let (pos_neg, size_neg) = sanitize_bounds(-25.0, f64::NAN, -10.0, f64::INFINITY);
    assert_eq!(pos_neg.x, 0.0);
    assert_eq!(pos_neg.y, 0.0);
    assert_eq!(size_neg.width, MIN_BROWSER_WIDTH);
    assert_eq!(size_neg.height, MIN_BROWSER_HEIGHT);

    let (pos_ok, size_ok) = sanitize_bounds(420.0, 96.0, 780.0, 640.0);
    assert_eq!(pos_ok.x, 420.0);
    assert_eq!(pos_ok.y, 96.0);
    assert_eq!(size_ok.width, 780.0);
    assert_eq!(size_ok.height, 640.0);
}

#[test]
fn restart_services_rotates_ipc_token_cleanly_for_desktop_bootstrap_and_backend_env() {
    let temp_root = std::env::temp_dir().join(format!(
        "opensolen-restart-token-test-{}",
        std::process::id()
    ));
    let _ = fs::create_dir_all(&temp_root);
    let supervisor = crate::services::ServiceSupervisor::new(temp_root.clone());

    let before = supervisor.desktop_bootstrap();
    assert_eq!(before.ipc_token.len(), 43);

    let (rotated_ipc, rotated_router) = supervisor.rotate_ephemeral_tokens();
    assert_eq!(rotated_ipc.len(), 43);
    assert_eq!(rotated_router.len(), 43);
    assert_ne!(rotated_ipc, before.ipc_token);
    assert_ne!(rotated_ipc, rotated_router);

    let after = supervisor.desktop_bootstrap();
    assert_eq!(after.ipc_token, rotated_ipc);
    assert_ne!(after.ipc_token, before.ipc_token);

    // prepare_startup_specs() must rotate to a fresh non-empty ipc_token matching both
    // desktop_bootstrap() and OPENSOLEN_IPC_TOKEN in the spawned backend's env.
    let specs = supervisor.prepare_startup_specs();
    let bootstrap_after_prep = supervisor.desktop_bootstrap();
    assert_eq!(bootstrap_after_prep.ipc_token.len(), 43);
    assert_ne!(bootstrap_after_prep.ipc_token, rotated_ipc);

    let backend_spec = specs
        .iter()
        .find(|s| s.kind == crate::services::ServiceKind::Backend)
        .expect("backend spec must exist");
    let injected_ipc = backend_spec
        .env
        .iter()
        .find(|(k, _)| k == "OPENSOLEN_IPC_TOKEN")
        .map(|(_, v)| v.as_str())
        .expect("OPENSOLEN_IPC_TOKEN must be injected into backend env");
    assert_eq!(injected_ipc, bootstrap_after_prep.ipc_token);

    // wait_for_port_free must return false while bound and true immediately after release.
    let listener = std::net::TcpListener::bind("127.0.0.1:0").expect("bind ephemeral test port");
    let port = listener.local_addr().unwrap().port();
    assert!(
        !crate::services::wait_for_port_free(
            port,
            std::time::Duration::from_millis(120),
            std::time::Duration::from_millis(30),
        ),
        "wait_for_port_free must return false while port is still listening"
    );
    drop(listener);
    assert!(
        crate::services::wait_for_port_free(
            port,
            std::time::Duration::from_secs(2),
            std::time::Duration::from_millis(25),
        ),
        "wait_for_port_free must return true once port is released"
    );

    let _ = fs::remove_dir_all(&temp_root);
}

#[test]
fn embedded_browser_state_machine_reuses_child_across_close_and_reload_and_scales_dpi() {
    use crate::live_browser::{
        logical_to_physical_rect, EmbeddedBrowserState, LIVE_BROWSER_LABEL,
    };
    use tauri::{LogicalPosition, LogicalSize};

    let state = EmbeddedBrowserState::new();
    assert_eq!(state.active_label(), LIVE_BROWSER_LABEL);

    // 1. Initial open allocates CDP port, sets bounds, and marks open + visible
    let port1 = state.get_or_alloc_cdp_port().expect("alloc cdp port");
    let gen1 = state.bump_session_gen();
    state.record_bounds(420.0, 96.0, 780.0, 640.0);
    state.record_opened(port1, "https://example.com".to_string());
    assert!(state.is_session_gen_current(gen1));
    assert!(state.is_open());
    assert!(state.is_visible());
    assert_eq!(state.last_bounds(), Some((420.0, 96.0, 780.0, 640.0)));

    // 2. Close hides and navigates to about:blank while keeping label & CDP port reusable
    state.record_closed();
    assert!(
        !state.is_session_gen_current(gen1),
        "record_closed() must invalidate any in-flight open_embedded_browser generation"
    );
    assert!(!state.is_open());
    assert!(!state.is_visible());
    assert_eq!(state.active_label(), LIVE_BROWSER_LABEL);
    assert_eq!(state.cdp_port(), Some(port1));

    // 3. Reopen after close reuses the same label & CDP port cleanly with a fresh session_gen
    let gen2 = state.bump_session_gen();
    state.record_opened(port1, "https://duckduckgo.com".to_string());
    assert!(state.is_session_gen_current(gen2));
    assert!(state.is_open());
    assert!(state.is_visible());

    // 4. Ctrl+R reload hides without destroying child or breaking subsequent reopen
    state.record_hidden_for_reload();
    assert!(!state.is_session_gen_current(gen2));
    assert!(!state.is_open());
    assert!(!state.is_visible());
    assert_eq!(state.active_label(), LIVE_BROWSER_LABEL);
    assert_eq!(state.cdp_port(), Some(port1));

    let gen3 = state.bump_session_gen();
    state.record_opened(port1, "https://duckduckgo.com".to_string());
    assert!(state.is_session_gen_current(gen3));
    assert!(state.is_open());
    assert!(state.is_visible());
    assert_eq!(state.get_info().map(|i| i.cdp_port), Some(port1));

    // 5. Hiding (visible = false) invalidates stale opens; showing does not
    state.record_visible(true);
    assert!(state.is_session_gen_current(gen3));
    state.record_visible(false);
    assert!(!state.is_session_gen_current(gen3));

    // 6. Fallback label + CDP rotation produces unique label live-browser-1 when needed
    let (next_label, next_port) = state.rotate_label_and_cdp_port().expect("rotate label");
    assert_eq!(next_label, "live-browser-1");
    assert!(next_port >= 1024);

    // 7. DPI scaling conversion for Win32 ICoreWebView2Controller::SetBounds (100%, 125%, 150%)
    let pos = LogicalPosition::new(400.0, 100.0);
    let size = LogicalSize::new(600.0, 500.0);
    assert_eq!(logical_to_physical_rect(pos, size, 1.0), (400, 100, 1000, 600));
    assert_eq!(logical_to_physical_rect(pos, size, 1.25), (500, 125, 1250, 750));
    assert_eq!(logical_to_physical_rect(pos, size, 1.5), (600, 150, 1500, 900));
}

/// Permanent Task Z multi-webview regression guard:
/// Once `Window::add_child(...)` attaches `"live-browser"` to `"main"`, Tauri v2 no longer
/// treats `"main"` as a single-webview `WebviewWindow`. Any `#[tauri::command]` taking
/// `WebviewWindow` fails with `"current webview is not a WebviewWindow"`, and any runtime
/// `.get_webview_window(...)` call silently returns `None`.
#[test]
fn no_webview_window_extractor_or_lookup_in_multi_webview_app() {
    fn collect_rs_files(dir: &std::path::Path, out: &mut Vec<std::path::PathBuf>) {
        let entries = fs::read_dir(dir)
            .unwrap_or_else(|e| panic!("Failed to read {}: {e}", dir.display()));
        for entry in entries.flatten() {
            let path = entry.path();
            if path.is_dir() {
                collect_rs_files(&path, out);
            } else if path.extension().and_then(|e| e.to_str()) == Some("rs") {
                out.push(path);
            }
        }
    }

    fn strip_test_modules_and_comments(src: &str) -> String {
        let runtime_part = src.split("#[cfg(test)]").next().unwrap_or(src);
        let mut cleaned = String::with_capacity(runtime_part.len());
        for line in runtime_part.lines() {
            let code_only = line.split("//").next().unwrap_or("");
            cleaned.push_str(code_only);
            cleaned.push('\n');
        }
        cleaned
    }

    let src_dir = manifest_dir().join("src");
    let mut rs_files = Vec::new();
    collect_rs_files(&src_dir, &mut rs_files);
    assert!(!rs_files.is_empty(), "Expected Rust source files under {}", src_dir.display());

    let mut command_violations = Vec::new();
    let mut lookup_violations = Vec::new();

    for path in rs_files {
        let file_name = path.file_name().and_then(|n| n.to_str()).unwrap_or("");
        if file_name == "security_tests.rs" || file_name.ends_with("_tests.rs") {
            continue;
        }
        let raw = fs::read_to_string(&path)
            .unwrap_or_else(|e| panic!("Failed to read {}: {e}", path.display()));
        let cleaned = strip_test_modules_and_comments(&raw);
        let rel = path
            .strip_prefix(&src_dir)
            .unwrap_or(&path)
            .display()
            .to_string();

        // 1. Assert zero runtime `.get_webview_window(` calls.
        for (idx, line) in cleaned.lines().enumerate() {
            if line.contains(".get_webview_window(") {
                lookup_violations.push(format!("{rel}:{}: {}", idx + 1, line.trim()));
            }
        }

        // 2. Assert zero `#[tauri::command]` functions take `WebviewWindow`.
        let mut search_from = 0usize;
        while let Some(pos) = cleaned[search_from..].find("#[tauri::command]") {
            let abs_pos = search_from + pos;
            let after_attr = &cleaned[abs_pos..];
            let sig_end = after_attr.find('{').unwrap_or(after_attr.len());
            let signature = &after_attr[..sig_end];
            if signature.contains("WebviewWindow") {
                let line_no = cleaned[..abs_pos].lines().count() + 1;
                let compact_sig = signature.split_whitespace().collect::<Vec<_>>().join(" ");
                command_violations.push(format!("{rel}:{line_no}: {compact_sig}"));
            }
            search_from = abs_pos + "#[tauri::command]".len();
        }
    }

    assert!(
        command_violations.is_empty(),
        "Found #[tauri::command] taking WebviewWindow (must use tauri::Webview for multi-webview mode):\n{}",
        command_violations.join("\n")
    );
    assert!(
        lookup_violations.is_empty(),
        "Found runtime .get_webview_window(...) lookup (must use .get_webview(...) or .get_window(...)):\n{}",
        lookup_violations.join("\n")
    );
}

/// Permanent Task AA regression guard:
/// `normalize_logical_bounds` must clamp child WebView2 bounds cleanly within the parent window's
/// logical client size (`inner_size / scale_factor`) and NEVER double-scale at 1.0, 1.25, 1.5, or 2.0.
#[test]
fn embedded_browser_bounds_normalization_clamps_without_double_scaling() {
    use crate::live_browser::normalize_logical_bounds;

    // A 1280x720 logical window across 100%, 125%, 150%, and 200% Windows DPI scaling
    let scales = [1.0_f64, 1.25_f64, 1.5_f64, 2.0_f64];
    for scale in scales {
        let phys_w = (1280.0 * scale).round() as u32;
        let phys_h = (720.0 * scale).round() as u32;

        // Standard split-pane logical rect must stay exact logical coordinates (never multiplied by scale)
        let (pos, size) =
            normalize_logical_bounds(520.0, 96.0, 680.0, 580.0, Some((phys_w, phys_h)), scale);
        assert!(
            (pos.x - 520.0).abs() < 1e-6 && (pos.y - 96.0).abs() < 1e-6,
            "scale={scale}: expected logical pos (520, 96), got ({}, {})",
            pos.x,
            pos.y
        );
        assert!(
            (size.width - 680.0).abs() < 1e-6 && (size.height - 580.0).abs() < 1e-6,
            "scale={scale}: expected logical size (680, 580), got ({}, {})",
            size.width,
            size.height
        );

        // Overflowing right/bottom edge must clamp cleanly inside the parent logical client rect
        let (clamped_pos, clamped_size) =
            normalize_logical_bounds(1000.0, 600.0, 600.0, 400.0, Some((phys_w, phys_h)), scale);
        assert!(clamped_pos.x >= 0.0 && clamped_pos.y >= 0.0);
        assert!(
            clamped_pos.x + clamped_size.width <= 1280.0 + 1e-6,
            "scale={scale}: right edge {} exceeded logical width 1280",
            clamped_pos.x + clamped_size.width
        );
        assert!(
            clamped_pos.y + clamped_size.height <= 720.0 + 1e-6,
            "scale={scale}: bottom edge {} exceeded logical height 720",
            clamped_pos.y + clamped_size.height
        );

        // Negative / out-of-window origin clamps to >= 0.0 and stays within window bounds
        let (neg_pos, neg_size) =
            normalize_logical_bounds(-50.0, -20.0, 500.0, 400.0, Some((phys_w, phys_h)), scale);
        assert_eq!(neg_pos.x, 0.0);
        assert_eq!(neg_pos.y, 0.0);
        assert_eq!(neg_size.width, 500.0);
        assert_eq!(neg_size.height, 400.0);
    }
}

/// Permanent Task AE regression guard:
/// 1. `read_saved_bind_host` strictly allows ONLY `0.0.0.0` or `127.0.0.1` (defaulting to
///    `127.0.0.1` when absent or containing any untrusted IP/garbage), and passes `--host 0.0.0.0`
///    + `OPENSOLEN_BIND_HOST=0.0.0.0` to the backend while keeping Model Router strictly on `127.0.0.1`.
/// 2. When `runtime/node/node.exe` is present, `OPENSOLEN_NODE_BIN` is injected into the backend
///    service spec env and `runtime/node` is prepended to `PATH`.
#[test]
fn task_ae_saved_bind_host_and_bundled_node_env_in_service_specs() {
    use crate::services::{
        build_service_specs_with_tokens, read_saved_bind_host, ServiceKind, RUNTIME_BIND_FILENAME,
    };

    let temp_root = std::env::temp_dir().join(format!(
        "opensolen-task-ae-test-{}",
        std::process::id()
    ));
    let _ = fs::remove_dir_all(&temp_root);
    let data_dir = temp_root.join("data");
    let node_dir = temp_root.join("runtime").join("node");
    fs::create_dir_all(&data_dir).unwrap();
    fs::create_dir_all(&node_dir).unwrap();
    let staged_node_exe = node_dir.join("node.exe");
    fs::write(&staged_node_exe, b"").unwrap();

    // 1. Absent runtime-bind.json -> defaults strictly to 127.0.0.1
    assert_eq!(read_saved_bind_host(&temp_root), "127.0.0.1");

    // 2. Untrusted IP or malformed JSON -> defaults strictly to 127.0.0.1
    let bind_file = data_dir.join(RUNTIME_BIND_FILENAME);
    fs::write(&bind_file, r#"{"bind_host":"192.168.1.5"}"#).unwrap();
    assert_eq!(read_saved_bind_host(&temp_root), "127.0.0.1");
    fs::write(&bind_file, "not-valid-json{{{").unwrap();
    assert_eq!(read_saved_bind_host(&temp_root), "127.0.0.1");

    // 3. Valid 0.0.0.0 -> backend binds 0.0.0.0 while Model Router stays locked to 127.0.0.1
    fs::write(&bind_file, r#"{"bind_host":"0.0.0.0"}"#).unwrap();
    assert_eq!(read_saved_bind_host(&temp_root), "0.0.0.0");

    let specs = build_service_specs_with_tokens(&temp_root, Some("rtok"), Some("itok"));
    let router_spec = specs
        .iter()
        .find(|s| s.kind == ServiceKind::FreeLlmApi)
        .expect("router spec must exist");
    let backend_spec = specs
        .iter()
        .find(|s| s.kind == ServiceKind::Backend)
        .expect("backend spec must exist");

    // Router remains strictly loopback-only
    for key in ["HOST", "HOST_BIND"] {
        let val = router_spec
            .env
            .iter()
            .find(|(k, _)| k == key)
            .map(|(_, v)| v.as_str());
        assert_eq!(val, Some("127.0.0.1"), "Router {key} must stay 127.0.0.1");
    }

    // Backend receives --host 0.0.0.0 and OPENSOLEN_BIND_HOST=0.0.0.0
    let host_flag_pos = backend_spec
        .args
        .iter()
        .position(|a| a == "--host")
        .expect("backend args must contain --host");
    assert_eq!(
        backend_spec.args.get(host_flag_pos + 1).map(String::as_str),
        Some("0.0.0.0")
    );
    let env_bind = backend_spec
        .env
        .iter()
        .find(|(k, _)| k == "OPENSOLEN_BIND_HOST")
        .map(|(_, v)| v.as_str());
    assert_eq!(env_bind, Some("0.0.0.0"));

    // Backend receives OPENSOLEN_NODE_BIN and prepended PATH containing runtime/node
    let env_node_bin = backend_spec
        .env
        .iter()
        .find(|(k, _)| k == "OPENSOLEN_NODE_BIN")
        .map(|(_, v)| v.as_str())
        .expect("OPENSOLEN_NODE_BIN must be injected when runtime/node/node.exe exists");
    assert_eq!(PathBuf::from(env_node_bin), staged_node_exe);

    let env_path = backend_spec
        .env
        .iter()
        .find(|(k, _)| k == "PATH")
        .map(|(_, v)| v.as_str())
        .expect("PATH must be injected with prepended runtime/node dir");
    assert!(
        env_path.starts_with(&node_dir.to_string_lossy().into_owned()),
        "PATH must start with bundled node dir (got: {env_path})"
    );

    let _ = fs::remove_dir_all(&temp_root);
}

/// Permanent Task AG regression guard:
/// Verifies canonical `runtime-bind.json` path parity between Dev checkout layout and
/// Installed/Packaged layout (`runtime/python/python.exe` + `runtime/backend/app/main.py`)
/// and verifies `OPENSOLEN_DATA_DIR` is injected into the backend service spec.
#[test]
fn task_ag_installed_and_dev_bind_host_path_parity() {
    use crate::services::{
        build_service_specs_with_tokens, resolve_app_data_dir_with_env,
        resolve_saved_bind_host_with_env, ServiceKind, RUNTIME_BIND_FILENAME,
    };

    let base = std::env::temp_dir().join(format!(
        "opensolen-task-ag-parity-{}",
        std::process::id()
    ));
    let _ = fs::remove_dir_all(&base);

    // 1. Dev checkout layout -> <dev_root>/data/runtime-bind.json
    let dev_root = base.join("dev");
    fs::create_dir_all(dev_root.join("backend").join("app")).unwrap();
    fs::write(dev_root.join("backend").join("app").join("main.py"), b"").unwrap();
    fs::create_dir_all(dev_root.join("data")).unwrap();
    fs::write(
        dev_root.join("data").join(RUNTIME_BIND_FILENAME),
        r#"{"bind_host":"0.0.0.0"}"#,
    )
    .unwrap();

    let dev_data = resolve_app_data_dir_with_env(&dev_root, None, None);
    assert_eq!(dev_data, dev_root.join("data"));
    let (dev_host, dev_path) = resolve_saved_bind_host_with_env(&dev_root, None, None);
    assert_eq!(dev_host, "0.0.0.0");
    assert_eq!(dev_path, dev_root.join("data").join(RUNTIME_BIND_FILENAME));

    // Also verify build_service_specs_with_tokens injects OPENSOLEN_DATA_DIR & OPENSOLEN_BIND_HOST
    let dev_specs = build_service_specs_with_tokens(&dev_root, Some("rtok"), Some("itok"));
    let dev_backend = dev_specs
        .iter()
        .find(|s| s.kind == ServiceKind::Backend)
        .expect("backend spec must exist");
    let dev_env_data_dir = dev_backend
        .env
        .iter()
        .find(|(k, _)| k == "OPENSOLEN_DATA_DIR")
        .map(|(_, v)| PathBuf::from(v))
        .expect("backend spec must inject OPENSOLEN_DATA_DIR");
    assert_eq!(dev_env_data_dir, dev_root.join("data"));
    let dev_env_bind = dev_backend
        .env
        .iter()
        .find(|(k, _)| k == "OPENSOLEN_BIND_HOST")
        .map(|(_, v)| v.as_str());
    assert_eq!(dev_env_bind, Some("0.0.0.0"));

    // 2. Installed/packaged layout -> %LOCALAPPDATA%\OpenSolen\runtime-bind.json (zero env mutation!)
    let install_root = base.join("installed");
    fs::create_dir_all(install_root.join("runtime").join("python")).unwrap();
    fs::write(
        install_root.join("runtime").join("python").join("python.exe"),
        b"",
    )
    .unwrap();
    fs::create_dir_all(install_root.join("runtime").join("backend").join("app")).unwrap();
    fs::write(
        install_root
            .join("runtime")
            .join("backend")
            .join("app")
            .join("main.py"),
        b"",
    )
    .unwrap();

    let local_app_data = base.join("LocalAppData");
    let app_data_dir = local_app_data.join("OpenSolen");
    fs::create_dir_all(&app_data_dir).unwrap();
    fs::write(
        app_data_dir.join(RUNTIME_BIND_FILENAME),
        r#"{"bind_host":"0.0.0.0"}"#,
    )
    .unwrap();

    let lad_str = local_app_data.to_string_lossy().into_owned();
    let resolved_data = resolve_app_data_dir_with_env(&install_root, None, Some(&lad_str));
    let (installed_host, installed_path) =
        resolve_saved_bind_host_with_env(&install_root, None, Some(&lad_str));

    assert_eq!(resolved_data, app_data_dir);
    assert_eq!(installed_host, "0.0.0.0");
    assert_eq!(installed_path, app_data_dir.join(RUNTIME_BIND_FILENAME));

    // Explicit OPENSOLEN_DATA_DIR override takes precedence over LOCALAPPDATA
    let override_dir = base.join("CustomDataDir");
    fs::create_dir_all(&override_dir).unwrap();
    fs::write(
        override_dir.join(RUNTIME_BIND_FILENAME),
        r#"{"bind_host":"127.0.0.1"}"#,
    )
    .unwrap();
    let ov_str = override_dir.to_string_lossy().into_owned();
    let (ov_host, ov_path) =
        resolve_saved_bind_host_with_env(&install_root, Some(&ov_str), Some(&lad_str));
    assert_eq!(ov_host, "127.0.0.1");
    assert_eq!(ov_path, override_dir.join(RUNTIME_BIND_FILENAME));

    let _ = fs::remove_dir_all(&base);
}
