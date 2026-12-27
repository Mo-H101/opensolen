//! Opt-in signed updater guard for OpenSolen Desktop (M6.1 / SPEC_05 §4).
//!
//! Enforces:
//! - Portable (`.portable`) and Scoop (`.managed-by-scoop`) installations disable
//!   NSIS self-updating and direct Settings -> About to GitHub Releases or `scoop update`.
//! - Manual opt-in only (`auto_check: false`, `require_signed_version: true`).
//! - Scoped strictly to the `"main"` window (`validate_updater_caller`).
//! - Split WAL-safe install handoff: `download()` -> `ServiceSupervisor::shutdown()`
//!   -> `on_before_exit(|| {})` -> `install()`.

use std::path::Path;
use std::sync::atomic::{AtomicBool, Ordering};

use serde::Serialize;

use crate::services::ServiceSupervisor;

pub const DEFAULT_RELEASES_HOST: &str = "github.com";
pub const DEFAULT_RELEASES_PATH: &str = "/Mo-H101/opensolen/releases";
pub const SCOOP_UPDATE_GUIDANCE: &str = "scoop update opensolen";

/// Single-execution latch preventing concurrent WAL-safe shutdown / update installs.
static UPDATE_INSTALLING: AtomicBool = AtomicBool::new(false);

pub fn try_acquire_update_install_latch() -> bool {
    UPDATE_INSTALLING
        .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
        .is_ok()
}

pub fn release_update_install_latch() {
    UPDATE_INSTALLING.store(false, Ordering::SeqCst);
}

pub fn current_app_version() -> String {
    env!("CARGO_PKG_VERSION").to_string()
}

fn default_releases_url() -> String {
    if let Some(url) = option_env!("OPENSOLEN_RELEASES_URL") {
        if !url.trim().is_empty() {
            return url.trim().to_string();
        }
    }
    format!("https://{DEFAULT_RELEASES_HOST}{DEFAULT_RELEASES_PATH}")
}

/// Capabilities returned to Settings -> About by `get_update_capabilities`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateCapabilities {
    pub can_self_update: bool,
    pub managed_by: Option<String>,
    pub guidance_url: String,
    pub auto_check: bool,
    pub require_signed_version: bool,
    pub current_version: String,
}

/// Structured result returned by `check_for_update`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateCheckResult {
    pub status: String,
    pub current_version: String,
    pub available_version: Option<String>,
    pub release_notes: Option<String>,
    pub download_url: Option<String>,
    pub message: String,
    pub can_self_update: bool,
    pub managed_by: Option<String>,
    pub guidance_url: String,
}

/// Structured result returned by `download_update`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateDownloadResult {
    pub downloaded: bool,
    pub version: String,
    pub verified_signature: bool,
    pub message: String,
}

/// Structured result returned by `install_downloaded_update`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateInstallResult {
    pub started: bool,
    pub wal_checkpointed: bool,
    pub message: String,
}

/// Validates that updater IPC commands are invoked ONLY by the `"main"` window.
pub fn validate_updater_caller(window_label: &str) -> Result<(), String> {
    if window_label == "main" {
        Ok(())
    } else {
        Err(format!(
            "Forbidden: updater command denied for window '{window_label}'"
        ))
    }
}

/// Detects whether the installation beside `exe_path` is managed as `.portable`
/// or `.managed-by-scoop`, disabling NSIS self-update when either marker exists.
pub fn detect_update_capabilities_for_exe(
    exe_path: &Path,
    current_version: &str,
) -> UpdateCapabilities {
    let exe_dir = exe_path.parent().unwrap_or_else(|| Path::new("."));

    if exe_dir.join(".portable").exists() {
        return UpdateCapabilities {
            can_self_update: false,
            managed_by: Some("portable".to_string()),
            guidance_url: default_releases_url(),
            auto_check: false,
            require_signed_version: true,
            current_version: current_version.to_string(),
        };
    }

    if exe_dir.join(".managed-by-scoop").exists() {
        return UpdateCapabilities {
            can_self_update: false,
            managed_by: Some("scoop".to_string()),
            guidance_url: SCOOP_UPDATE_GUIDANCE.to_string(),
            auto_check: false,
            require_signed_version: true,
            current_version: current_version.to_string(),
        };
    }

    UpdateCapabilities {
        can_self_update: true,
        managed_by: None,
        guidance_url: default_releases_url(),
        auto_check: false,
        require_signed_version: true,
        current_version: current_version.to_string(),
    }
}

/// Resolves update capabilities for the currently running executable.
pub fn current_update_capabilities() -> UpdateCapabilities {
    let version = env!("CARGO_PKG_VERSION");
    match std::env::current_exe() {
        Ok(exe) => detect_update_capabilities_for_exe(&exe, version),
        Err(_) => UpdateCapabilities {
            can_self_update: false,
            managed_by: Some("unknown".to_string()),
            guidance_url: default_releases_url(),
            auto_check: false,
            require_signed_version: true,
            current_version: version.to_string(),
        },
    }
}

/// Prepares the local runtime for a split `tauri-plugin-updater` install:
/// after `download()` completes and before calling `install()` with
/// `on_before_exit(|| {})`, cleanly shuts down the FastAPI backend and
/// FreeLLMAPI router so all SQLite WAL files are checkpointed and truncated.
pub fn prepare_wal_safe_update_install(supervisor: &ServiceSupervisor) {
    supervisor.shutdown();
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn make_temp_dir(label: &str) -> std::path::PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!(
            "opensolen-updater-test-{label}-{}-{nanos}",
            std::process::id()
        ));
        fs::create_dir_all(&dir).expect("create temp dir");
        dir
    }

    #[test]
    fn detects_portable_marker_and_disables_self_update() {
        let dir = make_temp_dir("portable");
        let exe = dir.join("OpenSolen.exe");
        fs::write(&exe, b"stub").unwrap();
        fs::write(dir.join(".portable"), b"").unwrap();

        let caps = detect_update_capabilities_for_exe(&exe, "1.8.0");
        assert!(!caps.can_self_update);
        assert_eq!(caps.managed_by.as_deref(), Some("portable"));
        assert!(caps.guidance_url.contains("github.com"));
        assert!(!caps.auto_check);
        assert!(caps.require_signed_version);
        assert_eq!(caps.current_version, "1.8.0");

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn detects_scoop_marker_and_disables_self_update() {
        let dir = make_temp_dir("scoop");
        let exe = dir.join("OpenSolen.exe");
        fs::write(&exe, b"stub").unwrap();
        fs::write(dir.join(".managed-by-scoop"), b"").unwrap();

        let caps = detect_update_capabilities_for_exe(&exe, "1.8.0");
        assert!(!caps.can_self_update);
        assert_eq!(caps.managed_by.as_deref(), Some("scoop"));
        assert!(caps.guidance_url.contains("scoop update"));
        assert!(!caps.auto_check);
        assert!(caps.require_signed_version);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn standard_install_allows_manual_signed_self_update() {
        let dir = make_temp_dir("standard");
        let exe = dir.join("OpenSolen.exe");
        fs::write(&exe, b"stub").unwrap();

        let caps = detect_update_capabilities_for_exe(&exe, "1.8.0");
        assert!(caps.can_self_update);
        assert_eq!(caps.managed_by, None);
        assert!(!caps.auto_check);
        assert!(caps.require_signed_version);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn updater_guard_rejects_non_main_windows() {
        assert!(validate_updater_caller("main").is_ok());
        assert!(validate_updater_caller("preview").is_err());
        assert!(validate_updater_caller("settings-popup").is_err());
        assert!(validate_updater_caller("").is_err());
    }

    #[test]
    fn update_install_latch_prevents_concurrent_execution() {
        release_update_install_latch();
        assert!(try_acquire_update_install_latch());
        assert!(!try_acquire_update_install_latch());
        release_update_install_latch();
        assert!(try_acquire_update_install_latch());
        release_update_install_latch();
    }

    #[test]
    fn current_app_version_matches_cargo_package_version() {
        assert_eq!(current_app_version(), env!("CARGO_PKG_VERSION"));
        assert!(!current_app_version().trim().is_empty());
    }
}
