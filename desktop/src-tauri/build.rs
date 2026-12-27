fn main() {
    println!("cargo:rerun-if-changed=icons");
    println!("cargo:rerun-if-changed=icons/icon.ico");
    println!("cargo:rerun-if-changed=icons/icon.png");

    tauri_build::try_build(
        tauri_build::Attributes::new().app_manifest(
            tauri_build::AppManifest::new().commands(&[
                "get_desktop_bootstrap",
                "get_startup_status",
                "retry_services",
                "restart_services",
                "open_logs_folder",
                "set_window_theme",
                "set_desktop_active_work",
                "export_pdf_from_html",
                "get_update_capabilities",
                "get_app_version",
                "check_for_update",
                "download_update",
                "install_downloaded_update",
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
            ]),
        ),
    )
    .expect("failed to build OpenSolen Tauri application");
}
