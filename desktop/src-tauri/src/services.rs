//! Silent background service supervisor for OpenSolen Desktop (v2.0 M2.1).
//!
//! 2-service architecture (memory is built into FastAPI):
//!   1. FreeLLMAPI Router (:3001) — locked down to 127.0.0.1 with ephemeral router_token
//!   2. OpenSolen FastAPI Backend (dynamic SO_EXCLUSIVEADDRUSE port, OPENSOLEN_SERVE_FRONTEND=true,
//!      ephemeral ipc_token + router_token passed ONLY via stdin pipe)
//!
//! All managed child processes are launched with `CREATE_NO_WINDOW` (0x08000000),
//! attached to a Windows Job Object with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`,
//! and have stdout/stderr redirected to truncated log files in `<root>/data/logs/`.

use std::collections::HashMap;
use std::fs::{self, File, OpenOptions};
use std::io::{BufRead, BufReader, Read, Write};
use std::net::{SocketAddr, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicU16, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use base64::engine::general_purpose::URL_SAFE_NO_PAD;
use base64::Engine as _;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};

use crate::brand;
use crate::job_object::{try_assign, JobObject};

pub const FREELLMAPI_PORT: u16 = 3001;
pub const BACKEND_PORT: u16 = 8080;
pub const DEFAULT_FALLBACK_ROOT: &str = r"D:\Projects\OpenSolen";

#[cfg(windows)]
pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;

/// Generates a 256-bit CSPRNG token encoded as unpadded base64url (43 ASCII chars).
pub fn generate_ephemeral_token() -> Result<String, String> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|err| format!("CSPRNG failed: {err}"))?;
    Ok(URL_SAFE_NO_PAD.encode(bytes))
}

/// Generates a 128-bit CSPRNG health challenge nonce encoded as 32 lowercase hex chars.
pub fn generate_health_challenge() -> Result<String, String> {
    let mut bytes = [0u8; 16];
    getrandom::fill(&mut bytes).map_err(|err| format!("CSPRNG failed: {err}"))?;
    Ok(bytes_to_lower_hex(&bytes))
}

fn bytes_to_lower_hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0x0f) as usize] as char);
    }
    out
}

/// Pure RFC 2104 HMAC-SHA256 returning lowercase hex (64 chars).
pub fn compute_hmac_sha256_hex(key: &[u8], message: &[u8]) -> String {
    const BLOCK_SIZE: usize = 64;
    let mut key_block = [0u8; BLOCK_SIZE];
    if key.len() > BLOCK_SIZE {
        let mut hasher = Sha256::new();
        hasher.update(key);
        let hashed = hasher.finalize();
        let hashed_slice: &[u8] = hashed.as_ref();
        key_block[..hashed_slice.len()].copy_from_slice(hashed_slice);
    } else {
        key_block[..key.len()].copy_from_slice(key);
    }

    let mut ipad = [0x36u8; BLOCK_SIZE];
    let mut opad = [0x5cu8; BLOCK_SIZE];
    for i in 0..BLOCK_SIZE {
        ipad[i] ^= key_block[i];
        opad[i] ^= key_block[i];
    }

    let mut inner = Sha256::new();
    inner.update(ipad);
    inner.update(message);
    let inner_digest = inner.finalize();

    let inner_bytes: &[u8] = inner_digest.as_ref();
    let mut outer = Sha256::new();
    outer.update(opad);
    outer.update(inner_bytes);
    let outer_digest = outer.finalize();

    bytes_to_lower_hex(outer_digest.as_ref())
}

fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff = 0u8;
    for (&x, &y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

/// Verifies `X-OpenSolen-Health-Proof == HMAC-SHA256(ipc_token, "{challenge}:{port}")` in constant time.
pub fn verify_health_proof(
    ipc_token: &str,
    challenge: &str,
    port: u16,
    received_proof: &str,
) -> bool {
    if ipc_token.is_empty() || challenge.is_empty() || received_proof.trim().is_empty() {
        return false;
    }
    let msg = format!("{challenge}:{port}");
    let expected = compute_hmac_sha256_hex(ipc_token.as_bytes(), msg.as_bytes());
    let received_lower = received_proof.trim().to_ascii_lowercase();
    constant_time_eq(expected.as_bytes(), received_lower.as_bytes())
}

#[derive(Debug, Deserialize)]
struct ReadyMessage {
    port: u16,
    #[allow(dead_code)]
    pid: Option<u32>,
}

/// Parses a `READY {"port": 8080, "pid": 1234}` stdout line emitted by FastAPI.
pub fn parse_ready_port(line: &str) -> Option<u16> {
    let trimmed = line.trim();
    let json_part = trimmed.strip_prefix("READY ")?.trim();
    let msg: ReadyMessage = serde_json::from_str(json_part).ok()?;
    if msg.port == 0 {
        return None;
    }
    Some(msg.port)
}

#[derive(Debug, Deserialize)]
struct RouterReadyMessage {
    host: String,
    port: u16,
}

/// Parses an `OPENSOLEN_ROUTER_READY {"host":"127.0.0.1","port":<actual_port>}` stdout line.
/// Only accepts loopback `127.0.0.1` and non-zero ports.
pub fn parse_router_ready_port(line: &str) -> Option<(String, u16)> {
    let trimmed = line.trim();
    let json_part = trimmed.strip_prefix("OPENSOLEN_ROUTER_READY ")?.trim();
    let msg: RouterReadyMessage = serde_json::from_str(json_part).ok()?;
    let host = msg.host.trim();
    if host != "127.0.0.1" || msg.port == 0 {
        return None;
    }
    Some((host.to_string(), msg.port))
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DesktopBootstrap {
    pub api_base_url: String,
    pub ipc_token: String,
    pub ipc_header: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum ServiceKind {
    FreeLlmApi,
    Backend,
}

impl ServiceKind {
    pub fn port(self) -> u16 {
        match self {
            ServiceKind::FreeLlmApi => FREELLMAPI_PORT,
            ServiceKind::Backend => BACKEND_PORT,
        }
    }

    pub fn log_filename(self) -> &'static str {
        match self {
            ServiceKind::FreeLlmApi => "desktop-router.log",
            ServiceKind::Backend => "desktop-backend.log",
        }
    }

    pub fn display_name(self) -> &'static str {
        match self {
            ServiceKind::FreeLlmApi => "Model Router",
            ServiceKind::Backend => "OpenSolen Backend",
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ServiceSpec {
    pub kind: ServiceKind,
    pub program: PathBuf,
    pub args: Vec<String>,
    pub working_dir: PathBuf,
    pub env: Vec<(String, String)>,
    pub env_remove: Vec<String>,
    pub log_path: PathBuf,
    pub available: bool,
    pub unavailable_reason: Option<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ServiceStateSnapshot {
    pub state: String,
    pub detail: String,
    pub port: u16,
    pub managed: bool,
}

#[derive(Debug, Clone, Serialize)]
pub struct StartupSnapshot {
    pub freellmapi: ServiceStateSnapshot,
    pub backend: ServiceStateSnapshot,
    pub backend_ready: bool,
    pub warning: Option<String>,
    pub error: Option<String>,
    pub opensolen_root: String,
    pub logs_dir: String,
}

#[derive(Debug)]
enum ManagedSlot {
    NotStarted,
    External,
    Skipped(String),
    Failed(String),
    Managed(Child),
}

struct SupervisorInner {
    opensolen_root: PathBuf,
    job: Option<JobObject>,
    slots: HashMap<ServiceKind, ManagedSlot>,
    last_error: Option<String>,
    ipc_token: String,
    router_token: String,
    router_admin_password: String,
}

pub struct ServiceSupervisor {
    inner: Mutex<SupervisorInner>,
    router_port: Arc<AtomicU16>,
    router_ready_emitted: Arc<AtomicBool>,
    backend_port: Arc<AtomicU16>,
    backend_ready_emitted: Arc<AtomicBool>,
    shutdown_requested: AtomicBool,
    shutdown_completed: AtomicBool,
    restart_in_progress: AtomicBool,
}

/// Checks if a directory looks like a valid OpenSolen root (dev checkout or packaged runtime layout).
pub fn is_opensolen_root(candidate: &Path) -> bool {
    let is_dev_root = candidate.join("backend").join("app").join("main.py").is_file()
        && candidate.join("start-opensolen.ps1").is_file();
    let is_packaged_root = candidate
        .join("runtime")
        .join("python")
        .join("python.exe")
        .is_file()
        && candidate
            .join("runtime")
            .join("backend")
            .join("app")
            .join("main.py")
            .is_file();
    is_dev_root || is_packaged_root
}

/// Pure, testable OpenSolen root resolution:
/// 1. `OPENSOLEN_ROOT` env override (if set and non-empty)
/// 2. Walk up from `exe_path` until either dev (`backend/app/main.py` + `start-opensolen.ps1`)
///    or packaged (`runtime/python/python.exe` + `runtime/backend/app/main.py`) layout exists
/// 3. Fallback path (e.g. `D:\Projects\OpenSolen`) if present
pub fn resolve_opensolen_root_from(
    env_override: Option<&str>,
    exe_path: Option<&Path>,
    fallback: &Path,
) -> PathBuf {
    if let Some(raw) = env_override {
        let trimmed = raw.trim();
        if !trimmed.is_empty() {
            let p = PathBuf::from(trimmed);
            if p.exists() {
                return p;
            }
        }
    }

    if let Some(exe) = exe_path {
        let mut current = exe.parent();
        while let Some(dir) = current {
            if is_opensolen_root(dir) {
                return dir.to_path_buf();
            }
            current = dir.parent();
        }
    }

    if fallback.exists() {
        return fallback.to_path_buf();
    }

    std::env::current_dir().unwrap_or_else(|_| fallback.to_path_buf())
}

/// Resolve OpenSolen root using process environment, current executable path, and `D:\Projects\OpenSolen`.
pub fn resolve_opensolen_root() -> PathBuf {
    let env_val = std::env::var("OPENSOLEN_ROOT").ok();
    let exe_path = std::env::current_exe().ok();
    resolve_opensolen_root_from(
        env_val.as_deref(),
        exe_path.as_deref(),
        Path::new(DEFAULT_FALLBACK_ROOT),
    )
}

/// Returns the logs directory `<root>/data/logs`.
pub fn logs_dir_for(root: &Path) -> PathBuf {
    root.join("data").join("logs")
}

/// Returns `true` if `index.html` exists in packaged (`runtime/frontend/dist`) or dev (`frontend/dist`) layout under `root`.
pub fn has_frontend_dist(root: &Path) -> bool {
    root.join("runtime")
        .join("frontend")
        .join("dist")
        .join("index.html")
        .is_file()
        || root
            .join("frontend")
            .join("dist")
            .join("index.html")
            .is_file()
}

/// Build lean Node.js V8 launch flags for FreeLLMAPI Router targeting a specific entry script.
pub fn build_node_router_args_for(entry: &str) -> Vec<String> {
    vec![
        "--max-old-space-size=256".to_string(),
        "--optimize-for-size".to_string(),
        entry.to_string(),
    ]
}

/// Build lean Node.js V8 launch flags for FreeLLMAPI Router (M5.2 / SPEC_06 §4).
pub fn build_node_router_args() -> Vec<String> {
    build_node_router_args_for("server/dist/index.js")
}

pub const RUNTIME_BIND_FILENAME: &str = "runtime-bind.json";

/// Strictly validates a saved bind host, allowing ONLY `0.0.0.0` or `127.0.0.1`.
pub fn sanitize_bind_host(raw: &str) -> &'static str {
    match raw.trim() {
        "0.0.0.0" => "0.0.0.0",
        _ => "127.0.0.1",
    }
}

/// Parses `runtime-bind.json` (`{"bind_host": "0.0.0.0"}` or `{"bind_host": "127.0.0.1"}`),
/// defaulting to `127.0.0.1` on invalid JSON or any untrusted value.
pub fn parse_runtime_bind_host(raw_json: &str) -> &'static str {
    let parsed: serde_json::Value = match serde_json::from_str(raw_json) {
        Ok(v) => v,
        Err(_) => return "127.0.0.1",
    };
    match parsed.get("bind_host").and_then(|v| v.as_str()) {
        Some(host) => sanitize_bind_host(host),
        None => "127.0.0.1",
    }
}

/// Pure, thread-safe resolver for the canonical OpenSolen app data directory matching
/// backend `config.py` precedence:
/// 1. Explicit `<ENV_PREFIX>_DATA_DIR` (e.g. `OPENSOLEN_DATA_DIR`)
/// 2. Portable mode (`.portable` marker or `portable-data/` dir)
/// 3. Packaged/Installed mode (`runtime/python/python.exe` present) -> `%LOCALAPPDATA%\OpenSolen`
/// 4. Source-repo Dev mode (`backend/app/main.py` present) -> `<root>/data`
/// 5. Fallback -> `<root>/data`
pub fn resolve_app_data_dir_with_env(
    root: &Path,
    explicit_data_dir: Option<&str>,
    local_app_data: Option<&str>,
) -> PathBuf {
    if let Some(explicit) = explicit_data_dir {
        let trimmed = explicit.trim();
        if !trimmed.is_empty() {
            let p = PathBuf::from(trimmed);
            return if p.is_absolute() { p } else { root.join(p) };
        }
    }
    if root.join(".portable").exists() || root.join("portable-data").is_dir() {
        return root.join("portable-data");
    }
    let is_packaged_root = root
        .join("runtime")
        .join("python")
        .join("python.exe")
        .is_file();
    if is_packaged_root {
        if let Some(lad) = local_app_data {
            let trimmed = lad.trim();
            if !trimmed.is_empty() {
                return PathBuf::from(trimmed).join(&brand::brand().app_data_dir_name);
            }
        }
        return root.join("data");
    }
    if root.join("backend").join("app").join("main.py").is_file() {
        return root.join("data");
    }
    root.join("data")
}

/// Resolves the canonical OpenSolen app data directory using process environment variables.
pub fn resolve_app_data_dir_for_root(root: &Path) -> PathBuf {
    let env_key = format!("{}_DATA_DIR", brand::brand().env_prefix);
    let explicit = std::env::var(&env_key).ok();
    let local_app_data = std::env::var("LOCALAPPDATA").ok();
    resolve_app_data_dir_with_env(root, explicit.as_deref(), local_app_data.as_deref())
}

/// Pure, thread-safe resolver for the saved remote-access bind host and checked `runtime-bind.json` path.
pub fn resolve_saved_bind_host_with_env(
    root: &Path,
    explicit_data_dir: Option<&str>,
    local_app_data: Option<&str>,
) -> (&'static str, PathBuf) {
    let canonical_path =
        resolve_app_data_dir_with_env(root, explicit_data_dir, local_app_data)
            .join(RUNTIME_BIND_FILENAME);
    if let Ok(raw) = fs::read_to_string(&canonical_path) {
        return (parse_runtime_bind_host(&raw), canonical_path);
    }
    let direct_data = root.join("data").join(RUNTIME_BIND_FILENAME);
    if direct_data != canonical_path {
        if let Ok(raw) = fs::read_to_string(&direct_data) {
            return (parse_runtime_bind_host(&raw), direct_data);
        }
    }
    let portable_data = root.join("portable-data").join(RUNTIME_BIND_FILENAME);
    if portable_data != canonical_path {
        if let Ok(raw) = fs::read_to_string(&portable_data) {
            return (parse_runtime_bind_host(&raw), portable_data);
        }
    }
    ("127.0.0.1", canonical_path)
}

/// Resolves the saved remote-access bind host and the exact `runtime-bind.json` path checked.
pub fn resolve_saved_bind_host(root: &Path) -> (&'static str, PathBuf) {
    let env_key = format!("{}_DATA_DIR", brand::brand().env_prefix);
    let explicit = std::env::var(&env_key).ok();
    let local_app_data = std::env::var("LOCALAPPDATA").ok();
    resolve_saved_bind_host_with_env(root, explicit.as_deref(), local_app_data.as_deref())
}

/// Reads the saved remote-access bind host from `runtime-bind.json` (defaulting to `127.0.0.1`).
#[allow(dead_code)]
pub fn read_saved_bind_host(root: &Path) -> &'static str {
    resolve_saved_bind_host(root).0
}

fn prepend_dir_to_path_value(dir: &Path, existing: Option<&str>) -> String {
    let dir_str = dir.to_string_lossy().into_owned();
    let sep = if cfg!(windows) { ";" } else { ":" };
    match existing {
        Some(cur) if !cur.trim().is_empty() => format!("{dir_str}{sep}{cur}"),
        _ => dir_str,
    }
}

/// Build lean Python launch flags for OpenSolen FastAPI Backend targeting a validated bind host.
pub fn build_python_launch_args_for_host(
    is_embedded_runtime: bool,
    bind_host: &str,
    port: u16,
) -> Vec<String> {
    let safe_host = sanitize_bind_host(bind_host);
    let mut args = Vec::with_capacity(10);
    if is_embedded_runtime {
        args.push("-I".to_string());
    }
    args.push("-s".to_string());
    args.push("-B".to_string());
    args.extend([
        "-m".to_string(),
        "app.main".to_string(),
        "--host".to_string(),
        safe_host.to_string(),
        "--port".to_string(),
        port.to_string(),
        "--ipc-stdin".to_string(),
    ]);
    args
}

/// Build lean Python launch flags for OpenSolen FastAPI Backend (M5.2 / SPEC_06 §4).
///
/// Passes `-s -B` in dev `.venv` mode (preserving `.venv` compatibility) and
/// `-I -s -B` when launching a packaged embedded Python runtime.
#[allow(dead_code)]
pub fn build_python_launch_args(is_embedded_runtime: bool, port: u16) -> Vec<String> {
    build_python_launch_args_for_host(is_embedded_runtime, "127.0.0.1", port)
}

pub const ROUTER_ADMIN_EMAIL: &str = "opensolen@local.invalid";
const ROUTER_ENCRYPTION_KEY_DPAPI_FILE: &str = ".router-encryption-key.dpapi";
const ROUTER_ADMIN_PASSWORD_DPAPI_FILE: &str = ".router-admin-password.dpapi";
const ROUTER_ADMIN_PROVISIONED_MARKER: &str = ".router-admin-provisioned";

#[cfg(windows)]
#[repr(C)]
struct CryptIntegerBlob {
    cb_data: u32,
    pb_data: *mut u8,
}

#[cfg(windows)]
#[link(name = "crypt32")]
extern "system" {
    fn CryptProtectData(
        p_data_in: *const CryptIntegerBlob,
        sz_data_descr: *const u16,
        p_optional_entropy: *const CryptIntegerBlob,
        pv_reserved: *mut core::ffi::c_void,
        p_prompt_struct: *const core::ffi::c_void,
        dw_flags: u32,
        p_data_out: *mut CryptIntegerBlob,
    ) -> i32;

    fn CryptUnprotectData(
        p_data_in: *const CryptIntegerBlob,
        ppsz_data_descr: *mut *mut u16,
        p_optional_entropy: *const CryptIntegerBlob,
        pv_reserved: *mut core::ffi::c_void,
        p_prompt_struct: *const core::ffi::c_void,
        dw_flags: u32,
        p_data_out: *mut CryptIntegerBlob,
    ) -> i32;
}

#[cfg(windows)]
fn dpapi_protect(plaintext: &[u8]) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Foundation::LocalFree;
    const CRYPTPROTECT_UI_FORBIDDEN: u32 = 0x01;
    let mut in_buf = plaintext.to_vec();
    let in_blob = CryptIntegerBlob {
        cb_data: in_buf.len() as u32,
        pb_data: in_buf.as_mut_ptr(),
    };
    let mut out_blob = CryptIntegerBlob {
        cb_data: 0,
        pb_data: std::ptr::null_mut(),
    };
    let ok = unsafe {
        CryptProtectData(
            &in_blob,
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null_mut(),
            std::ptr::null(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut out_blob,
        )
    };
    if ok == 0 || out_blob.pb_data.is_null() {
        return Err("Win32 CryptProtectData failed".to_string());
    }
    let protected = unsafe {
        let slice = std::slice::from_raw_parts(out_blob.pb_data, out_blob.cb_data as usize);
        let vec = slice.to_vec();
        LocalFree(out_blob.pb_data as *mut core::ffi::c_void);
        vec
    };
    Ok(protected)
}

#[cfg(windows)]
fn dpapi_unprotect(ciphertext: &[u8]) -> Result<Vec<u8>, String> {
    use windows_sys::Win32::Foundation::LocalFree;
    const CRYPTPROTECT_UI_FORBIDDEN: u32 = 0x01;
    let mut in_buf = ciphertext.to_vec();
    let in_blob = CryptIntegerBlob {
        cb_data: in_buf.len() as u32,
        pb_data: in_buf.as_mut_ptr(),
    };
    let mut out_blob = CryptIntegerBlob {
        cb_data: 0,
        pb_data: std::ptr::null_mut(),
    };
    let ok = unsafe {
        CryptUnprotectData(
            &in_blob,
            std::ptr::null_mut(),
            std::ptr::null(),
            std::ptr::null_mut(),
            std::ptr::null(),
            CRYPTPROTECT_UI_FORBIDDEN,
            &mut out_blob,
        )
    };
    if ok == 0 || out_blob.pb_data.is_null() {
        return Err("Win32 CryptUnprotectData failed".to_string());
    }
    let plain = unsafe {
        let slice = std::slice::from_raw_parts(out_blob.pb_data, out_blob.cb_data as usize);
        let vec = slice.to_vec();
        LocalFree(out_blob.pb_data as *mut core::ffi::c_void);
        vec
    };
    Ok(plain)
}

#[cfg(not(windows))]
fn dpapi_protect(plaintext: &[u8]) -> Result<Vec<u8>, String> {
    Ok(plaintext.to_vec())
}

#[cfg(not(windows))]
fn dpapi_unprotect(ciphertext: &[u8]) -> Result<Vec<u8>, String> {
    Ok(ciphertext.to_vec())
}

fn write_dpapi_secret(path: &Path, secret: &str) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .map_err(|err| format!("failed to create {}: {err}", parent.display()))?;
    }
    let sealed = dpapi_protect(secret.as_bytes())?;
    let tmp_path = path.with_extension(format!("dpapi.tmp-{}", std::process::id()));
    if fs::write(&tmp_path, &sealed).is_ok() {
        if fs::rename(&tmp_path, path).is_err() {
            let _ = fs::remove_file(&tmp_path);
            fs::write(path, &sealed)
                .map_err(|err| format!("failed to write {}: {err}", path.display()))?;
        }
    } else {
        fs::write(path, &sealed)
            .map_err(|err| format!("failed to write {}: {err}", path.display()))?;
    }
    Ok(())
}

fn read_dpapi_hex64(path: &Path) -> Option<String> {
    let raw = fs::read(path).ok()?;
    let plain = dpapi_unprotect(&raw).ok()?;
    let text = String::from_utf8(plain).ok()?;
    let trimmed = text.trim();
    if trimmed.len() == 64 && trimmed.bytes().all(|b| b.is_ascii_hexdigit()) {
        return Some(trimmed.to_ascii_lowercase());
    }
    None
}

/// Returns the canonical router state directory (`<app_data_dir>/router`).
pub fn resolve_router_state_dir(root: &Path) -> PathBuf {
    resolve_app_data_dir_for_root(root).join("router")
}

/// Best-effort owner-only Windows NTFS ACL hardening on `<app_data_dir>/router`.
pub fn ensure_router_dir_owner_only_acl(dir: &Path) {
    if fs::create_dir_all(dir).is_err() {
        return;
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let user = std::env::var("USERNAME").unwrap_or_default();
        if user.trim().is_empty() {
            return;
        }
        let grant_user = format!("{}:(OI)(CI)F", user.trim());
        let _ = Command::new("icacls")
            .arg(dir)
            .args([
                "/inheritance:r",
                "/grant:r",
                "*S-1-5-18:(OI)(CI)F",
                &grant_user,
            ])
            .creation_flags(CREATE_NO_WINDOW)
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
}

/// Loads or creates a persistent 32-byte (64 lowercase hex chars) AES-256-GCM
/// encryption key for the local Model Router sealed with Windows DPAPI.
/// Preserves any existing legacy `.router-encryption-key` so existing user
/// databases remain 100% decryptable. Never logs the key value or writes
/// plaintext `.encryption-key` to disk.
pub fn load_or_create_router_encryption_key(root: &Path) -> Result<String, String> {
    let router_dir = resolve_router_state_dir(root);
    ensure_router_dir_owner_only_acl(&router_dir);
    let dpapi_path = router_dir.join(ROUTER_ENCRYPTION_KEY_DPAPI_FILE);

    if let Some(existing) = read_dpapi_hex64(&dpapi_path) {
        return Ok(existing);
    }

    // Migrate any existing plaintext router encryption key into DPAPI so existing DBs stay decryptable.
    let legacy_candidates = [
        router_dir.join(".router-encryption-key"),
        resolve_app_data_dir_for_root(root).join(".router-encryption-key"),
        root.join("data").join(".router-encryption-key"),
    ];
    for candidate in &legacy_candidates {
        if let Ok(existing) = fs::read_to_string(candidate) {
            let trimmed = existing.trim();
            if trimmed.len() == 64 && trimmed.bytes().all(|b| b.is_ascii_hexdigit()) {
                let normalized = trimmed.to_ascii_lowercase();
                let _ = write_dpapi_secret(&dpapi_path, &normalized);
                return Ok(normalized);
            }
        }
    }

    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|err| format!("CSPRNG failed: {err}"))?;
    let hex_key = bytes_to_lower_hex(&bytes);
    write_dpapi_secret(&dpapi_path, &hex_key)?;
    Ok(hex_key)
}

/// Loads or creates a DPAPI-sealed 32-byte random hex admin password for the local Model Router.
pub fn load_or_create_router_admin_password(root: &Path) -> Result<String, String> {
    let router_dir = resolve_router_state_dir(root);
    ensure_router_dir_owner_only_acl(&router_dir);
    let dpapi_path = router_dir.join(ROUTER_ADMIN_PASSWORD_DPAPI_FILE);
    if let Some(existing) = read_dpapi_hex64(&dpapi_path) {
        return Ok(existing);
    }
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).map_err(|err| format!("CSPRNG failed: {err}"))?;
    let hex_pass = bytes_to_lower_hex(&bytes);
    write_dpapi_secret(&dpapi_path, &hex_pass)?;
    Ok(hex_pass)
}

/// One-time safe upgrade migration from v2.1.0 `<data_dir>/freeapi.db` into
/// `<router_dir>/freeapi.db` (plus `-wal` and `-shm` sidecars if present).
/// Leaves the legacy copy intact for rollback safety and never overwrites an
/// existing `<router_dir>/freeapi.db`. Returns `Ok(true)` when a migration ran.
pub fn migrate_legacy_router_db_if_needed(
    data_dir: &Path,
    router_dir: &Path,
) -> Result<bool, String> {
    let target_db = router_dir.join("freeapi.db");
    if target_db.is_file() {
        return Ok(false);
    }
    let legacy_db = data_dir.join("freeapi.db");
    if !legacy_db.is_file() {
        return Ok(false);
    }
    fs::create_dir_all(router_dir)
        .map_err(|err| format!("failed to create {}: {err}", router_dir.display()))?;
    fs::copy(&legacy_db, &target_db).map_err(|err| {
        format!(
            "failed to migrate {} -> {}: {err}",
            legacy_db.display(),
            target_db.display()
        )
    })?;
    for sidecar in ["freeapi.db-wal", "freeapi.db-shm"] {
        let src = data_dir.join(sidecar);
        if src.is_file() {
            let dst = router_dir.join(sidecar);
            let _ = fs::copy(&src, &dst);
        }
    }
    Ok(true)
}

/// Reads `models.auto_check_cooldowns` from `<data_dir>/settings.json` (defaulting to `true`).
pub fn read_auto_check_cooldowns_from_settings(data_dir: &Path) -> bool {
    let settings_path = data_dir.join("settings.json");
    let raw = match fs::read_to_string(&settings_path) {
        Ok(text) => text,
        Err(_) => return true,
    };
    let parsed: serde_json::Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(_) => return true,
    };
    parsed
        .get("models")
        .and_then(|m| m.get("auto_check_cooldowns"))
        .and_then(|v| v.as_bool())
        .unwrap_or(true)
}

/// Resolves `COOLDOWN_PROBE_DISABLED` (`"0"` enabled, `"1"` disabled) honoring an
/// explicit `OPENSOLEN_COOLDOWN_PROBE_DISABLED` env override first, then
/// `<data_dir>/settings.json` (`models.auto_check_cooldowns`, default `true` -> `"0"`).
pub fn resolve_cooldown_probe_disabled(data_dir: &Path, env_override: Option<&str>) -> &'static str {
    if let Some(raw) = env_override {
        let trimmed = raw.trim();
        if trimmed == "1" || trimmed.eq_ignore_ascii_case("true") {
            return "1";
        }
        if trimmed == "0" || trimmed.eq_ignore_ascii_case("false") {
            return "0";
        }
    }
    if read_auto_check_cooldowns_from_settings(data_dir) {
        "0"
    } else {
        "1"
    }
}

/// Build the 2 service command specs with scoped lockdown env vars and lean runtime flags.
pub fn build_service_specs_with_tokens(
    root: &Path,
    router_token: Option<&str>,
    ipc_token: Option<&str>,
) -> Vec<ServiceSpec> {
    let logs_dir = logs_dir_for(root);
    let canonical_data_dir = resolve_app_data_dir_for_root(root);
    let router_state_dir = resolve_router_state_dir(root);
    ensure_router_dir_owner_only_acl(&router_state_dir);

    match migrate_legacy_router_db_if_needed(&canonical_data_dir, &router_state_dir) {
        Ok(true) => {
            eprintln!(
                "[OpenSolen] Migrated legacy router DB {} -> {} (legacy copy preserved)",
                canonical_data_dir.join("freeapi.db").display(),
                router_state_dir.join("freeapi.db").display(),
            );
        }
        Ok(false) => {}
        Err(err) => {
            eprintln!("[OpenSolen] Warning: legacy router DB migration skipped: {err}");
        }
    }

    let router_db_path = router_state_dir.join("freeapi.db");
    let router_db_path_str = router_db_path.to_string_lossy().into_owned();
    let admin_provisioned_marker = router_state_dir.join(ROUTER_ADMIN_PROVISIONED_MARKER);
    let needs_first_boot_admin = !router_db_path.is_file() || !admin_provisioned_marker.is_file();

    // 1. FreeLLMAPI Router (ephemeral 127.0.0.1:0) — full lockdown env contract.
    // Prefer staged embedded runtime (runtime/node/node.exe + runtime/router/router.mjs or router.cjs),
    // then dev bundle (router/dist/router.mjs), then legacy dev checkout (router/freellmapi/server/dist/index.js).
    let staged_node_exe = root.join("runtime").join("node").join("node.exe");
    let staged_router_dir = root.join("runtime").join("router");
    let staged_router_mjs = staged_router_dir.join("router.mjs");
    let staged_router_cjs = staged_router_dir.join("router.cjs");
    let staged_router_modules = staged_router_dir.join("node_modules");
    let staged_entry_name = if staged_router_mjs.is_file() {
        Some("router.mjs")
    } else if staged_router_cjs.is_file() {
        Some("router.cjs")
    } else {
        None
    };
    let staged_freellm_available = staged_node_exe.is_file() && staged_entry_name.is_some();

    let dev_router_dist_dir = root.join("router").join("dist");
    let dev_router_mjs = dev_router_dist_dir.join("router.mjs");
    let dev_freellm_dir = root.join("router").join("freellmapi");
    let dev_freellm_modules = dev_freellm_dir.join("node_modules");
    let dev_freellm_entry = dev_freellm_dir.join("server").join("dist").join("index.js");
    let dev_bundle_available = dev_router_mjs.is_file();
    let dev_freellm_available = dev_freellm_dir.is_dir() && dev_freellm_entry.is_file();

    let env_cooldown_override = std::env::var("OPENSOLEN_COOLDOWN_PROBE_DISABLED").ok();
    let cooldown_probe_disabled =
        resolve_cooldown_probe_disabled(&canonical_data_dir, env_cooldown_override.as_deref());

    let mut freellm_env = vec![
        ("NODE_ENV".to_string(), "production".to_string()),
        ("HOST".to_string(), "127.0.0.1".to_string()),
        ("HOST_BIND".to_string(), "127.0.0.1".to_string()),
        ("PORT".to_string(), "0".to_string()),
        ("ALLOWED_HOSTS".to_string(), "localhost,127.0.0.1".to_string()),
        ("TRUST_PROXY".to_string(), "false".to_string()),
        ("FREEAPI_DB_PATH".to_string(), router_db_path_str.clone()),
        ("FREEAPI_DB_DIR_HARDENING".to_string(), "0".to_string()),
        ("CATALOG_SYNC_DISABLED".to_string(), "1".to_string()),
        ("FREELLMAPI_UPDATE_CHECK".to_string(), "off".to_string()),
        ("COOLDOWN_PROBE_DISABLED".to_string(), cooldown_probe_disabled.to_string()),
        ("CLOUDFLARE_NEURON_ANALYTICS".to_string(), "0".to_string()),
        ("MODEL_PROBE_ENABLED".to_string(), "0".to_string()),
        ("WRAPPED_ENABLED".to_string(), "false".to_string()),
        ("FREEAPI_DB_BACKUP_TARGET".to_string(), "".to_string()),
        ("FALLBACK_DETAIL_HEADER".to_string(), "0".to_string()),
        ("IMAGE_NORMALIZE".to_string(), "off".to_string()),
        ("IMAGE_NORMALIZE_MAX_PIXELS".to_string(), "67108864".to_string()),
        ("REQUEST_BODY_LIMIT_MB".to_string(), "25".to_string()),
        ("PROXY_RATE_LIMIT_RPM".to_string(), "0".to_string()),
        ("ADMIN_RATE_LIMIT_RPM".to_string(), "0".to_string()),
        ("FALLBACK_MAX_ATTEMPTS".to_string(), "16".to_string()),
        ("FALLBACK_TIME_BUDGET_MS".to_string(), "45000".to_string()),
        ("HEALTH_TRANSPORT_PARK_AFTER".to_string(), "6".to_string()),
        ("STREAM_KEEPALIVE_MS".to_string(), "0".to_string()),
    ];
    let enc_key_res = load_or_create_router_encryption_key(root);
    if let Ok(ref enc_key) = enc_key_res {
        freellm_env.push(("ENCRYPTION_KEY".to_string(), enc_key.clone()));
    }
    if needs_first_boot_admin {
        if let Ok(admin_pw) = load_or_create_router_admin_password(root) {
            let cfg_json = serde_json::json!({
                "admin": {
                    "email": ROUTER_ADMIN_EMAIL,
                    "password": admin_pw,
                }
            });
            freellm_env.push(("FREEAPI_CONFIG_JSON".to_string(), cfg_json.to_string()));
        }
    }
    if let Some(tok) = router_token {
        if !tok.is_empty() {
            freellm_env.push(("FREELLMAPI_API_KEY".to_string(), tok.to_string()));
            freellm_env.push(("ROUTER_TOKEN".to_string(), tok.to_string()));
        }
    }
    let (freellm_program, freellm_args, freellm_cwd, freellm_available, freellm_reason) =
        if let Some(entry_name) = staged_entry_name.filter(|_| staged_freellm_available) {
            if staged_router_modules.is_dir() {
                freellm_env.push((
                    "NODE_PATH".to_string(),
                    staged_router_modules.to_string_lossy().into_owned(),
                ));
            }
            (
                staged_node_exe.clone(),
                build_node_router_args_for(entry_name),
                staged_router_dir,
                true,
                None,
            )
        } else if dev_bundle_available {
            if dev_freellm_modules.is_dir() {
                freellm_env.push((
                    "NODE_PATH".to_string(),
                    dev_freellm_modules.to_string_lossy().into_owned(),
                ));
            }
            (
                PathBuf::from("node"),
                build_node_router_args_for("router.mjs"),
                dev_router_dist_dir,
                true,
                None,
            )
        } else if dev_freellm_available {
            (
                PathBuf::from("node"),
                build_node_router_args(),
                dev_freellm_dir,
                true,
                None,
            )
        } else {
            (
                PathBuf::from("node"),
                build_node_router_args(),
                dev_freellm_dir,
                false,
                Some(
                    "runtime/node/node.exe + runtime/router/router.mjs or router/dist/router.mjs not installed"
                        .to_string(),
                ),
            )
        };
    let freellm_spec = ServiceSpec {
        kind: ServiceKind::FreeLlmApi,
        program: freellm_program,
        args: freellm_args,
        working_dir: freellm_cwd,
        env: freellm_env,
        env_remove: vec!["FREEAPI_DESKTOP".to_string()],
        log_path: logs_dir.join(ServiceKind::FreeLlmApi.log_filename()),
        available: freellm_available,
        unavailable_reason: freellm_reason,
    };

    // 2. OpenSolen Backend (SO_EXCLUSIVEADDRUSE dynamic binding + --ipc-stdin)
    // Prefer staged embedded runtime (runtime/python/python.exe + runtime/backend/app/main.py)
    // in installed and portable layouts; fall back to dev checkout (backend/.venv).
    let staged_backend_dir = root.join("runtime").join("backend");
    let staged_backend_main = staged_backend_dir.join("app").join("main.py");
    let embedded_python = root.join("runtime").join("python").join("python.exe");
    let staged_backend_available = embedded_python.is_file() && staged_backend_main.is_file();

    let dev_backend_dir = root.join("backend");
    let venv_python = dev_backend_dir
        .join(".venv")
        .join("Scripts")
        .join("python.exe");
    let dev_backend_available = dev_backend_dir.is_dir() && venv_python.is_file();

    let (python_exe, backend_dir, is_embedded_runtime, backend_available, backend_reason) =
        if staged_backend_available {
            (embedded_python, staged_backend_dir, true, true, None)
        } else if dev_backend_available {
            (venv_python, dev_backend_dir, false, true, None)
        } else if dev_backend_dir.is_dir() && embedded_python.is_file() {
            (embedded_python, dev_backend_dir, true, true, None)
        } else {
            (
                venv_python,
                dev_backend_dir,
                false,
                false,
                Some(
                    "runtime/python/python.exe + runtime/backend/app/main.py or backend/.venv/Scripts/python.exe not found"
                        .to_string(),
                ),
            )
        };
    let (bind_host, _bind_host_path) = resolve_saved_bind_host(root);
    let mut backend_env = vec![
        ("OPENSOLEN_SERVE_FRONTEND".to_string(), "true".to_string()),
        ("OPENSOLEN_IPC_STDIN".to_string(), "1".to_string()),
        ("OPENSOLEN_DATA_DIR".to_string(), canonical_data_dir.to_string_lossy().into_owned()),
        ("OPENSOLEN_BIND_HOST".to_string(), bind_host.to_string()),
        ("OPENSOLEN_HOST".to_string(), bind_host.to_string()),
        ("FREEAPI_DB_PATH".to_string(), router_db_path_str),
        ("HF_HUB_OFFLINE".to_string(), "1".to_string()),
        ("TRANSFORMERS_OFFLINE".to_string(), "1".to_string()),
        ("HF_HUB_DISABLE_TELEMETRY".to_string(), "1".to_string()),
    ];
    if let Ok(enc_key) = enc_key_res {
        backend_env.push(("ENCRYPTION_KEY".to_string(), enc_key));
    }
    if staged_node_exe.is_file() {
        backend_env.push((
            "OPENSOLEN_NODE_BIN".to_string(),
            staged_node_exe.to_string_lossy().into_owned(),
        ));
        if let Some(node_dir) = staged_node_exe.parent() {
            let existing_path = std::env::var("PATH").ok();
            backend_env.push((
                "PATH".to_string(),
                prepend_dir_to_path_value(node_dir, existing_path.as_deref()),
            ));
        }
    }
    if let Some(tok) = ipc_token {
        if !tok.is_empty() {
            backend_env.push(("OPENSOLEN_IPC_TOKEN".to_string(), tok.to_string()));
        }
    }
    let backend_spec = ServiceSpec {
        kind: ServiceKind::Backend,
        program: python_exe,
        args: build_python_launch_args_for_host(is_embedded_runtime, bind_host, BACKEND_PORT),
        working_dir: backend_dir,
        env: backend_env,
        env_remove: Vec::new(),
        log_path: logs_dir.join(ServiceKind::Backend.log_filename()),
        available: backend_available,
        unavailable_reason: backend_reason,
    };

    vec![freellm_spec, backend_spec]
}

/// Build the 2 service command specs with router token only (wrapper for tests).
#[allow(dead_code)]
pub fn build_service_specs_with_router_token(
    root: &Path,
    router_token: Option<&str>,
) -> Vec<ServiceSpec> {
    build_service_specs_with_tokens(root, router_token, None)
}

/// Build the 2 service command specs (wrapper without tokens for inspection/tests).
#[allow(dead_code)]
pub fn build_service_specs(root: &Path) -> Vec<ServiceSpec> {
    build_service_specs_with_tokens(root, None, None)
}

/// Probes TCP loopback (`127.0.0.1` then `[::1]`) to see if `port` is listening.
pub fn is_port_listening(port: u16) -> bool {
    let timeout = Duration::from_millis(220);
    let v4: SocketAddr = ([127, 0, 0, 1], port).into();
    if TcpStream::connect_timeout(&v4, timeout).is_ok() {
        return true;
    }
    let v6: SocketAddr = ([0, 0, 0, 0, 0, 0, 0, 1], port).into();
    TcpStream::connect_timeout(&v6, timeout).is_ok()
}

/// Polls `127.0.0.1:<port>` every `poll_interval` up to `timeout`, aborting early
/// if `should_abort()` returns `true`.
pub fn wait_for_port_ready_until<F>(
    port: u16,
    timeout: Duration,
    poll_interval: Duration,
    mut should_abort: F,
) -> bool
where
    F: FnMut() -> bool,
{
    let deadline = Instant::now() + timeout;
    let step = if poll_interval.is_zero() {
        Duration::from_millis(10)
    } else {
        poll_interval
    };

    loop {
        if is_port_listening(port) {
            return true;
        }
        if should_abort() {
            return false;
        }
        let now = Instant::now();
        if now >= deadline {
            return false;
        }
        let remaining = deadline.saturating_duration_since(now);
        std::thread::sleep(step.min(remaining));
    }
}

/// Polls `127.0.0.1:<port>` every `poll_interval` up to `timeout`.
#[allow(dead_code)]
pub fn wait_for_port_ready(port: u16, timeout: Duration, poll_interval: Duration) -> bool {
    wait_for_port_ready_until(port, timeout, poll_interval, || false)
}

/// Polls loopback TCP until `port` is no longer listening, or `timeout` elapses.
#[allow(dead_code)]
pub fn wait_for_port_free(port: u16, timeout: Duration, poll_interval: Duration) -> bool {
    wait_for_ports_free(&[port], timeout, poll_interval)
}

/// Polls loopback TCP until ALL given `ports` are no longer listening, or `timeout` elapses.
pub fn wait_for_ports_free(ports: &[u16], timeout: Duration, poll_interval: Duration) -> bool {
    if ports.is_empty() {
        return true;
    }
    let deadline = Instant::now() + timeout;
    let step = if poll_interval.is_zero() {
        Duration::from_millis(10)
    } else {
        poll_interval
    };

    loop {
        let all_free = ports.iter().all(|&p| p == 0 || !is_port_listening(p));
        if all_free {
            return true;
        }
        let now = Instant::now();
        if now >= deadline {
            return false;
        }
        let remaining = deadline.saturating_duration_since(now);
        std::thread::sleep(step.min(remaining));
    }
}

fn read_http_response_head(port: u16, path_and_query: &str) -> Option<String> {
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let timeout = Duration::from_millis(800);
    let mut stream = TcpStream::connect_timeout(&addr, timeout).ok()?;
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));

    let req = format!(
        "GET {path_and_query} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
    );
    stream.write_all(req.as_bytes()).ok()?;

    let mut raw = Vec::with_capacity(2048);
    let mut chunk = [0u8; 512];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                raw.extend_from_slice(&chunk[..n]);
                if raw.windows(4).any(|w| w == b"\r\n\r\n") || raw.len() >= 8192 {
                    break;
                }
            }
            Err(_) => break,
        }
    }
    if raw.is_empty() {
        return None;
    }
    Some(String::from_utf8_lossy(&raw).into_owned())
}

/// Sends a lightweight HTTP/1.1 `GET /api/health` to `127.0.0.1:<port>` and
/// returns `true` only when the response status line begins with `HTTP/1.x 200`.
pub fn is_backend_health_ok(port: u16) -> bool {
    match read_http_response_head(port, "/api/health") {
        Some(head) => head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200"),
        None => false,
    }
}

/// Sends `GET /api/health?challenge=<128-bit_nonce>` and verifies the `X-OpenSolen-Health-Proof`
/// response header matches `HMAC-SHA256(ipc_token, "{challenge}:{port}")`.
pub fn is_backend_health_verified(port: u16, ipc_token: &str) -> bool {
    if ipc_token.is_empty() {
        return false;
    }
    let challenge = match generate_health_challenge() {
        Ok(c) => c,
        Err(_) => return false,
    };
    let path = format!("/api/health?challenge={challenge}");
    let head = match read_http_response_head(port, &path) {
        Some(h) => h,
        None => return false,
    };
    if !(head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")) {
        return false;
    }

    let proof_header_lower = brand::brand().health_proof_header.to_ascii_lowercase();
    let header_section = head.split("\r\n\r\n").next().unwrap_or(&head);
    for line in header_section.lines().skip(1) {
        if let Some((name, val)) = line.split_once(':') {
            if name.trim().to_ascii_lowercase() == proof_header_lower {
                return verify_health_proof(ipc_token, &challenge, port, val.trim());
            }
        }
    }
    false
}

/// Sends an authenticated `POST /internal/shutdown` to the loopback FastAPI backend
/// with `X-OpenSolen-IPC-Token` so SQLite WAL files are cleanly checkpointed before exit.
pub fn send_authenticated_shutdown(port: u16, ipc_token: &str, timeout: Duration) -> bool {
    if port == 0 {
        return false;
    }
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let connect_timeout = timeout.min(Duration::from_secs(2));
    let mut stream = match TcpStream::connect_timeout(&addr, connect_timeout) {
        Ok(s) => s,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));

    let ipc_header = &brand::brand().ipc_header;
    let mut req = format!(
        "POST /internal/shutdown HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 0\r\nConnection: close\r\n"
    );
    if !ipc_token.is_empty() {
        req.push_str(&format!("{ipc_header}: {ipc_token}\r\n"));
    }
    req.push_str("\r\n");

    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let _ = stream.flush();

    let mut raw = Vec::with_capacity(1024);
    let mut chunk = [0u8; 512];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                raw.extend_from_slice(&chunk[..n]);
                if raw.windows(4).any(|w| w == b"\r\n\r\n") || raw.len() >= 4096 {
                    break;
                }
            }
            Err(_) => break,
        }
    }
    let head = String::from_utf8_lossy(&raw);
    head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")
}

/// Sends an authenticated `POST /internal/system-resume` to the loopback FastAPI backend
/// with `X-OpenSolen-IPC-Token` after Windows resumes from sleep or hibernate, recycling stale
/// HTTP pools and waking APScheduler immediately.
pub fn send_authenticated_system_resume_with_timeout(
    port: u16,
    ipc_token: &str,
    timeout: Duration,
) -> bool {
    if port == 0 || ipc_token.trim().is_empty() {
        return false;
    }
    let addr: SocketAddr = ([127, 0, 0, 1], port).into();
    let connect_timeout = timeout.min(Duration::from_secs(2));
    let mut stream = match TcpStream::connect_timeout(&addr, connect_timeout) {
        Ok(s) => s,
        Err(_) => return false,
    };
    let _ = stream.set_read_timeout(Some(timeout));
    let _ = stream.set_write_timeout(Some(timeout));

    let ipc_header = &brand::brand().ipc_header;
    let req = format!(
        "POST /internal/system-resume HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{ipc_header}: {ipc_token}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
    );

    if stream.write_all(req.as_bytes()).is_err() {
        return false;
    }
    let _ = stream.flush();

    let mut raw = Vec::with_capacity(1024);
    let mut chunk = [0u8; 512];
    loop {
        match stream.read(&mut chunk) {
            Ok(0) => break,
            Ok(n) => {
                raw.extend_from_slice(&chunk[..n]);
                if raw.windows(4).any(|w| w == b"\r\n\r\n") || raw.len() >= 4096 {
                    break;
                }
            }
            Err(_) => break,
        }
    }
    let head = String::from_utf8_lossy(&raw);
    head.starts_with("HTTP/1.1 200") || head.starts_with("HTTP/1.0 200")
}

/// Sends an authenticated `POST http://127.0.0.1:<port>/internal/system-resume` with a 3s timeout.
pub fn send_authenticated_system_resume(port: u16, ipc_token: &str) -> bool {
    send_authenticated_system_resume_with_timeout(port, ipc_token, Duration::from_secs(3))
}

/// Checks whether SQLite WAL sidecar files (`opensolen.db-wal`, `app.db-wal`,
/// `memory_index.db-wal`) under `data_dir` are absent or truncated to 0 bytes.
pub fn verify_wal_truncated(data_dir: &Path) -> bool {
    const WAL_CANDIDATES: [&str; 3] = ["opensolen.db-wal", "app.db-wal", "memory_index.db-wal"];
    for name in WAL_CANDIDATES {
        let path = data_dir.join(name);
        if let Ok(meta) = fs::metadata(&path) {
            if meta.len() > 0 {
                return false;
            }
        }
    }
    true
}

/// Append a timestamped line to `<root>/data/logs/desktop-app.log`.
pub fn append_desktop_log(root: &Path, message: &str) {
    let dir = logs_dir_for(root);
    let _ = fs::create_dir_all(&dir);
    let path = dir.join("desktop-app.log");
    if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) {
        let secs = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map(|d| d.as_secs())
            .unwrap_or(0);
        let _ = writeln!(file, "[{secs}] {message}");
    }
}

fn prepare_truncated_log(path: &Path) -> Result<(File, File), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)
            .map_err(|e| format!("failed to create log dir {}: {e}", parent.display()))?;
    }
    let stdout_file = OpenOptions::new()
        .create(true)
        .write(true)
        .truncate(true)
        .open(path)
        .map_err(|e| format!("failed to open log {}: {e}", path.display()))?;
    let stderr_file = stdout_file
        .try_clone()
        .map_err(|e| format!("failed to clone log handle {}: {e}", path.display()))?;
    Ok((stdout_file, stderr_file))
}

fn terminate_child(child: &mut Child) {
    let pid = child.id();
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        // Terminate the entire process tree silently so child Python/Node workers exit too.
        let _ = Command::new("taskkill")
            .args(["/F", "/T", "/PID", &pid.to_string()])
            .creation_flags(CREATE_NO_WINDOW)
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
    let _ = child.kill();
    let _ = child.wait();
}

impl ServiceSupervisor {
    pub fn new(opensolen_root: PathBuf) -> Self {
        let job = match JobObject::new() {
            Ok(j) => Some(j),
            Err(err) => {
                append_desktop_log(
                    &opensolen_root,
                    &format!("WARN: Windows Job Object unavailable ({err}); relying on explicit process-tree cleanup."),
                );
                None
            }
        };

        let mut slots = HashMap::new();
        slots.insert(ServiceKind::FreeLlmApi, ManagedSlot::NotStarted);
        slots.insert(ServiceKind::Backend, ManagedSlot::NotStarted);

        let ipc_token = generate_ephemeral_token().unwrap_or_default();
        let router_token = generate_ephemeral_token().unwrap_or_default();
        let router_admin_password = load_or_create_router_admin_password(&opensolen_root).unwrap_or_default();

        Self {
            inner: Mutex::new(SupervisorInner {
                opensolen_root,
                job,
                slots,
                last_error: None,
                ipc_token,
                router_token,
                router_admin_password,
            }),
            router_port: Arc::new(AtomicU16::new(0)),
            router_ready_emitted: Arc::new(AtomicBool::new(false)),
            backend_port: Arc::new(AtomicU16::new(BACKEND_PORT)),
            backend_ready_emitted: Arc::new(AtomicBool::new(false)),
            shutdown_requested: AtomicBool::new(false),
            shutdown_completed: AtomicBool::new(false),
            restart_in_progress: AtomicBool::new(false),
        }
    }

    pub fn try_begin_restart(&self) -> bool {
        self.restart_in_progress
            .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
            .is_ok()
    }

    pub fn finish_restart(&self) {
        self.restart_in_progress.store(false, Ordering::SeqCst);
    }

    pub fn opensolen_root(&self) -> PathBuf {
        self.inner.lock().unwrap().opensolen_root.clone()
    }

    pub fn logs_dir(&self) -> PathBuf {
        logs_dir_for(&self.opensolen_root())
    }

    pub fn router_port(&self) -> u16 {
        self.router_port.load(Ordering::SeqCst)
    }

    pub fn router_base_url(&self) -> Option<String> {
        let port = self.router_port();
        if port > 0 {
            Some(format!("http://127.0.0.1:{port}/v1"))
        } else {
            None
        }
    }

    pub fn backend_port(&self) -> u16 {
        self.backend_port.load(Ordering::SeqCst)
    }

    pub fn backend_url(&self) -> String {
        format!("http://127.0.0.1:{}", self.backend_port())
    }

    pub fn ipc_token(&self) -> String {
        self.inner.lock().unwrap().ipc_token.clone()
    }

    /// Returns scoped WebView2 bootstrap credentials (NEVER includes `router_token`).
    pub fn desktop_bootstrap(&self) -> DesktopBootstrap {
        let port = self.backend_port();
        let ipc_token = self.ipc_token();
        DesktopBootstrap {
            api_base_url: format!("http://127.0.0.1:{port}"),
            ipc_token,
            ipc_header: brand::brand().ipc_header.clone(),
        }
    }

    pub fn is_backend_ready_now(&self) -> bool {
        let port = self.backend_port();
        let (is_external, ipc_token) = {
            let guard = self.inner.lock().unwrap();
            let ext = matches!(guard.slots.get(&ServiceKind::Backend), Some(ManagedSlot::External));
            (ext, guard.ipc_token.clone())
        };
        if is_external {
            is_backend_health_ok(port)
        } else {
            self.backend_ready_emitted.load(Ordering::SeqCst)
                && is_backend_health_verified(port, &ipc_token)
        }
    }

    /// Spawns a single service with tiny mutex lock scopes (never holds locks across
    /// port probes, filesystem log prep, or `Command::spawn`).
    fn spawn_single_service(&self, spec: ServiceSpec) {
        let (opensolen_root, ipc_token, router_token, router_admin_password) = {
            let mut guard = self.inner.lock().unwrap();
            if let Some(ManagedSlot::Managed(child)) = guard.slots.get_mut(&spec.kind) {
                if matches!(child.try_wait(), Ok(None)) {
                    return;
                }
            }
            (
                guard.opensolen_root.clone(),
                guard.ipc_token.clone(),
                guard.router_token.clone(),
                guard.router_admin_password.clone(),
            )
        };

        if self.shutdown_requested.load(Ordering::SeqCst) {
            return;
        }

        // Only skip spawning the Model Router when the developer explicitly configured
        // an external router URL in the parent environment. Otherwise always spawn our
        // locked-down sidecar on an OS-assigned ephemeral 127.0.0.1:0 port.
        if spec.kind == ServiceKind::FreeLlmApi {
            if let Ok(ext_url) = std::env::var("FREELLMAPI_BASE_URL") {
                if !ext_url.trim().is_empty() {
                    append_desktop_log(
                        &opensolen_root,
                        &format!(
                            "Model Router: using explicitly configured external FREELLMAPI_BASE_URL={}",
                            ext_url.trim()
                        ),
                    );
                    let mut guard = self.inner.lock().unwrap();
                    guard.slots.insert(spec.kind, ManagedSlot::External);
                    return;
                }
            }
        }

        if !spec.available {
            let reason = spec
                .unavailable_reason
                .unwrap_or_else(|| "unavailable".to_string());
            append_desktop_log(
                &opensolen_root,
                &format!(
                    "{} (:{}): skipped ({reason})",
                    spec.kind.display_name(),
                    spec.kind.port()
                ),
            );
            let mut guard = self.inner.lock().unwrap();
            if spec.kind == ServiceKind::Backend {
                guard.last_error = Some(format!("Backend cannot start: {reason}"));
            }
            guard.slots.insert(spec.kind, ManagedSlot::Skipped(reason));
            return;
        }

        let (stdout_file, stderr_file) = match prepare_truncated_log(&spec.log_path) {
            Ok(files) => files,
            Err(err) => {
                append_desktop_log(
                    &opensolen_root,
                    &format!("ERROR preparing log for {}: {err}", spec.kind.display_name()),
                );
                let mut guard = self.inner.lock().unwrap();
                if spec.kind == ServiceKind::Backend {
                    guard.last_error = Some(err.clone());
                }
                guard.slots.insert(spec.kind, ManagedSlot::Failed(err));
                return;
            }
        };

        let mut cmd = Command::new(&spec.program);
        cmd.args(&spec.args)
            .current_dir(&spec.working_dir)
            .stderr(Stdio::from(stderr_file));

        let mut piped_stdout_log: Option<File> = None;
        if spec.kind == ServiceKind::Backend {
            cmd.stdin(Stdio::piped()).stdout(Stdio::piped());
            piped_stdout_log = Some(stdout_file);
        } else if spec.kind == ServiceKind::FreeLlmApi {
            cmd.stdin(Stdio::null()).stdout(Stdio::piped());
            piped_stdout_log = Some(stdout_file);
        } else {
            cmd.stdin(Stdio::null()).stdout(Stdio::from(stdout_file));
        }

        for removed in &spec.env_remove {
            cmd.env_remove(removed);
        }
        for (k, v) in &spec.env {
            cmd.env(k, v);
        }
        if spec.kind == ServiceKind::Backend {
            let has_explicit_router_url = std::env::var("FREELLMAPI_BASE_URL")
                .map(|v| !v.trim().is_empty())
                .unwrap_or(false);
            if !has_explicit_router_url {
                if let Some(dynamic_url) = self.router_base_url() {
                    cmd.env("FREELLMAPI_BASE_URL", dynamic_url);
                }
            }
        }

        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        match cmd.spawn() {
            Ok(mut child) => {
                let pid = child.id();

                // If shutdown raced with process spawn, reap immediately without storing.
                if self.shutdown_requested.load(Ordering::SeqCst) {
                    terminate_child(&mut child);
                    return;
                }

                if spec.kind == ServiceKind::FreeLlmApi {
                    // Stream stdout to desktop-router.log while capturing OPENSOLEN_ROUTER_READY
                    if let (Some(child_stdout), Some(mut log_file)) =
                        (child.stdout.take(), piped_stdout_log.take())
                    {
                        let port_slot = Arc::clone(&self.router_port);
                        let ready_slot = Arc::clone(&self.router_ready_emitted);
                        let root_for_log = opensolen_root.clone();
                        let marker_path = resolve_router_state_dir(&opensolen_root)
                            .join(ROUTER_ADMIN_PROVISIONED_MARKER);
                        std::thread::spawn(move || {
                            let reader = BufReader::new(child_stdout);
                            for line_res in reader.lines() {
                                match line_res {
                                    Ok(line) => {
                                        if let Some((host, port)) = parse_router_ready_port(&line) {
                                            port_slot.store(port, Ordering::SeqCst);
                                            ready_slot.store(true, Ordering::SeqCst);
                                            let _ = fs::write(&marker_path, b"1\n");
                                            append_desktop_log(
                                                &root_for_log,
                                                &format!("Model Router READY on {host}:{port}"),
                                            );
                                        }
                                        let _ = writeln!(log_file, "{line}");
                                        let _ = log_file.flush();
                                    }
                                    Err(_) => break,
                                }
                            }
                        });
                    }
                } else if spec.kind == ServiceKind::Backend {
                    // Pass ephemeral tokens + DPAPI router admin credentials strictly via stdin pipe
                    // and close write end immediately.
                    if let Some(mut child_stdin) = child.stdin.take() {
                        let mut payload = serde_json::json!({
                            "ipc_token": ipc_token,
                            "router_token": router_token,
                            "router_admin_email": ROUTER_ADMIN_EMAIL,
                            "router_admin_password": router_admin_password,
                        });
                        if let Some(dynamic_url) = self.router_base_url() {
                            payload["router_base_url"] = serde_json::Value::String(dynamic_url);
                        }
                        let line = format!("{payload}\n");
                        let _ = child_stdin.write_all(line.as_bytes());
                        let _ = child_stdin.flush();
                        drop(child_stdin);
                    }

                    // Stream stdout to desktop-backend.log while capturing READY {"port": ...}
                    if let (Some(child_stdout), Some(mut log_file)) =
                        (child.stdout.take(), piped_stdout_log.take())
                    {
                        let port_slot = Arc::clone(&self.backend_port);
                        let ready_slot = Arc::clone(&self.backend_ready_emitted);
                        let root_for_log = opensolen_root.clone();
                        std::thread::spawn(move || {
                            let reader = BufReader::new(child_stdout);
                            for line_res in reader.lines() {
                                match line_res {
                                    Ok(line) => {
                                        if let Some(port) = parse_ready_port(&line) {
                                            port_slot.store(port, Ordering::SeqCst);
                                            ready_slot.store(true, Ordering::SeqCst);
                                            append_desktop_log(
                                                &root_for_log,
                                                &format!("Backend READY on 127.0.0.1:{port}"),
                                            );
                                        }
                                        let _ = writeln!(log_file, "{line}");
                                        let _ = log_file.flush();
                                    }
                                    Err(_) => break,
                                }
                            }
                        });
                    }
                }

                let job_assign_err = {
                    let mut guard = self.inner.lock().unwrap();
                    let err = try_assign(guard.job.as_ref(), &child).err();
                    guard.slots.insert(spec.kind, ManagedSlot::Managed(child));
                    err
                };

                if let Some(err) = job_assign_err {
                    append_desktop_log(
                        &opensolen_root,
                        &format!(
                            "WARN: could not assign {} (PID {pid}) to Job Object: {err}",
                            spec.kind.display_name()
                        ),
                    );
                }

                append_desktop_log(
                    &opensolen_root,
                    &format!(
                        "Spawned {}, PID={pid}, log={}",
                        spec.kind.display_name(),
                        spec.log_path.display()
                    ),
                );
            }
            Err(err) => {
                let msg = format!("failed to spawn: {err}");
                append_desktop_log(
                    &opensolen_root,
                    &format!(
                        "ERROR: {} (:{}): {msg}",
                        spec.kind.display_name(),
                        spec.kind.port()
                    ),
                );
                let mut guard = self.inner.lock().unwrap();
                if spec.kind == ServiceKind::Backend {
                    guard.last_error = Some(format!("OpenSolen Backend {msg}"));
                }
                guard.slots.insert(spec.kind, ManagedSlot::Failed(msg));
            }
        }
    }

    /// Rotates ephemeral `ipc_token` and `router_token` cleanly so `get_desktop_bootstrap`
    /// always serves the fresh credentials belonging to the newly started backend instance.
    pub fn rotate_ephemeral_tokens(&self) -> (String, String) {
        let mut guard = self.inner.lock().unwrap();
        if let Ok(tok) = generate_ephemeral_token() {
            guard.ipc_token = tok;
        }
        if let Ok(rtok) = generate_ephemeral_token() {
            guard.router_token = rtok;
        }
        (guard.ipc_token.clone(), guard.router_token.clone())
    }

    /// Records an explicit startup or restart error so `get_startup_status()` exposes it cleanly.
    pub fn record_startup_error(&self, message: String) {
        let mut guard = self.inner.lock().unwrap();
        guard.last_error = Some(message);
    }

    pub fn prepare_startup_specs(&self) -> Vec<ServiceSpec> {
        self.shutdown_requested.store(false, Ordering::SeqCst);
        self.shutdown_completed.store(false, Ordering::SeqCst);
        self.router_port.store(0, Ordering::SeqCst);
        self.router_ready_emitted.store(false, Ordering::SeqCst);
        self.backend_port.store(BACKEND_PORT, Ordering::SeqCst);
        self.backend_ready_emitted.store(false, Ordering::SeqCst);
        let root = self.opensolen_root();
        let _ = fs::create_dir_all(logs_dir_for(&root));
        let _ = fs::create_dir_all(root.join("data").join("memories"));
        append_desktop_log(
            &root,
            &format!(
                "Starting OpenSolen services from root: {}",
                root.display()
            ),
        );

        {
            let mut guard = self.inner.lock().unwrap();
            guard.last_error = None;
            if let Ok(pw) = load_or_create_router_admin_password(&root) {
                guard.router_admin_password = pw;
            }
            if guard.job.is_none() {
                guard.job = JobObject::new().ok();
            }
            // Clear stale Failed/Skipped/External markers before spawning fresh replacements
            for slot in guard.slots.values_mut() {
                if !matches!(slot, ManagedSlot::Managed(_)) {
                    *slot = ManagedSlot::NotStarted;
                }
            }
        }
        let (ipc_token, router_token) = self.rotate_ephemeral_tokens();
        let canonical_data_dir = resolve_app_data_dir_for_root(&root);
        let (resolved_bind_host, resolved_bind_path) = resolve_saved_bind_host(&root);
        append_desktop_log(
            &root,
            &format!(
                "Resolved backend bind_host={resolved_bind_host} from {} (OPENSOLEN_DATA_DIR={})",
                resolved_bind_path.display(),
                canonical_data_dir.display()
            ),
        );

        build_service_specs_with_tokens(&root, Some(&router_token), Some(&ipc_token))
    }

    fn wait_for_router_ready(&self, timeout: Duration) {
        let deadline = Instant::now() + timeout;
        while Instant::now() < deadline {
            if self.shutdown_requested.load(Ordering::SeqCst)
                || self.router_ready_emitted.load(Ordering::SeqCst)
            {
                return;
            }
            let still_starting = {
                let mut guard = self.inner.lock().unwrap();
                match guard.slots.get_mut(&ServiceKind::FreeLlmApi) {
                    Some(ManagedSlot::Managed(child)) => matches!(child.try_wait(), Ok(None)),
                    _ => false,
                }
            };
            if !still_starting {
                return;
            }
            std::thread::sleep(Duration::from_millis(25));
        }
    }

    /// Spawns Model Router first so its ephemeral loopback port (`OPENSOLEN_ROUTER_READY`) is
    /// passed dynamically to FastAPI via `FREELLMAPI_BASE_URL` (no hardcoded `:3001` conflicts).
    pub async fn start_all_parallel(self: Arc<Self>) {
        let specs = self.prepare_startup_specs();
        let mut router_spec = None;
        let mut backend_spec = None;
        for spec in specs {
            match spec.kind {
                ServiceKind::FreeLlmApi => router_spec = Some(spec),
                ServiceKind::Backend => backend_spec = Some(spec),
            }
        }
        if let Some(spec) = router_spec {
            if !self.shutdown_requested.load(Ordering::SeqCst) {
                let sup = Arc::clone(&self);
                let _ = tokio::task::spawn_blocking(move || {
                    sup.spawn_single_service(spec);
                    sup.wait_for_router_ready(Duration::from_secs(5));
                })
                .await;
            }
        }
        if let Some(spec) = backend_spec {
            if !self.shutdown_requested.load(Ordering::SeqCst) {
                let sup = Arc::clone(&self);
                let _ = tokio::task::spawn_blocking(move || {
                    sup.spawn_single_service(spec);
                })
                .await;
            }
        }
    }

    /// Synchronous launcher (starts Model Router, waits briefly for `OPENSOLEN_ROUTER_READY`,
    /// then starts OpenSolen Backend with the exact ephemeral router URL).
    pub fn start_all(&self) {
        let specs = self.prepare_startup_specs();
        let mut router_spec = None;
        let mut backend_spec = None;
        for spec in specs {
            match spec.kind {
                ServiceKind::FreeLlmApi => router_spec = Some(spec),
                ServiceKind::Backend => backend_spec = Some(spec),
            }
        }
        if let Some(spec) = router_spec {
            if !self.shutdown_requested.load(Ordering::SeqCst) {
                self.spawn_single_service(spec);
                self.wait_for_router_ready(Duration::from_secs(5));
            }
        }
        if let Some(spec) = backend_spec {
            if !self.shutdown_requested.load(Ordering::SeqCst) {
                self.spawn_single_service(spec);
            }
        }
    }

    /// Internal WAL-safe shutdown that stops managed children and returns the TCP ports
    /// previously owned by those stopped processes so `restart_all()` can wait for port release.
    fn shutdown_internal(&self) -> Vec<u16> {
        self.shutdown_requested.store(true, Ordering::SeqCst);
        if self.shutdown_completed.swap(true, Ordering::SeqCst) {
            return Vec::new();
        }

        let backend_port = self.backend_port();
        let (root, ipc_token, mut backend_child, mut freellm_child) = {
            let mut guard = self.inner.lock().unwrap();
            let root = guard.opensolen_root.clone();
            let ipc_token = guard.ipc_token.clone();
            let take_managed = |slots: &mut HashMap<ServiceKind, ManagedSlot>, kind: ServiceKind| {
                if let Some(slot) = slots.get_mut(&kind) {
                    if matches!(slot, ManagedSlot::Managed(_)) {
                        if let ManagedSlot::Managed(child) =
                            std::mem::replace(slot, ManagedSlot::NotStarted)
                        {
                            return Some(child);
                        }
                    }
                }
                None
            };
            let backend = take_managed(&mut guard.slots, ServiceKind::Backend);
            let freellm = take_managed(&mut guard.slots, ServiceKind::FreeLlmApi);
            (root, ipc_token, backend, freellm)
        };

        let mut stopped_ports = Vec::new();

        if let Some(mut child) = backend_child.take() {
            if backend_port > 0 {
                stopped_ports.push(backend_port);
            }
            if backend_port != BACKEND_PORT {
                stopped_ports.push(BACKEND_PORT);
            }
            let pid = child.id();
            let graceful_ack = if backend_port > 0 && !ipc_token.is_empty() {
                append_desktop_log(
                    &root,
                    &format!("Requesting WAL-safe POST /internal/shutdown on 127.0.0.1:{backend_port} (PID {pid})"),
                );
                send_authenticated_shutdown(backend_port, &ipc_token, Duration::from_millis(700))
            } else {
                false
            };

            let mut exited_cleanly = false;
            if graceful_ack {
                // Keep total graceful shutdown wait <= 1,500 ms so open SSE streams
                // or Playwright MCP children never stall tray Restart Services.
                let deadline = Instant::now() + Duration::from_millis(800);
                while Instant::now() < deadline {
                    if let Ok(Some(_)) = child.try_wait() {
                        exited_cleanly = true;
                        break;
                    }
                    std::thread::sleep(Duration::from_millis(40));
                }
            }

            if exited_cleanly {
                append_desktop_log(
                    &root,
                    &format!("OpenSolen Backend (PID {pid}) exited cleanly after /internal/shutdown."),
                );
            } else {
                append_desktop_log(
                    &root,
                    &format!("Stopping managed OpenSolen Backend (PID {pid}) via fast process-tree termination."),
                );
                terminate_child(&mut child);
            }
        }

        if let Some(mut child) = freellm_child.take() {
            let rport = self.router_port();
            if rport > 0 {
                stopped_ports.push(rport);
            }
            append_desktop_log(
                &root,
                &format!("Stopping managed Model Router (PID {})", child.id()),
            );
            terminate_child(&mut child);
        }

        // Close the Windows Job Object so any orphaned descendants are reaped immediately.
        {
            let mut guard = self.inner.lock().unwrap();
            guard.job = None;
        }

        let data_dir = root.join("data");
        let wal_clean = verify_wal_truncated(&data_dir);
        append_desktop_log(
            &root,
            &format!(
                "Shutdown WAL check ({}): {}",
                data_dir.display(),
                if wal_clean { "all WAL files absent or 0 bytes" } else { "WARN: non-empty WAL file remaining" }
            ),
        );

        stopped_ports
    }

    /// WAL-safe idempotent shutdown sequence (M5.1 / SPEC_06):
    ///   1. POST /internal/shutdown with X-OpenSolen-IPC-Token and wait for clean exit.
    ///   2. Fall back to process termination only if FastAPI does not exit cleanly.
    ///   3. Stop managed FreeLLMAPI sidecar and close the Windows Job Object.
    ///   4. Verify and log SQLite WAL truncation (`opensolen.db-wal` / `app.db-wal` / `memory_index.db-wal`).
    pub fn shutdown(&self) {
        let _ = self.shutdown_internal();
    }

    /// Cleanly restarts all managed services while preserving externally managed services.
    /// Explicitly waits for stopped backend & router TCP ports to release (up to 4s) before
    /// spawning replacements so Windows `SO_EXCLUSIVEADDRUSE` never hits `WinError 10048`.
    pub fn restart_all(&self) {
        let root = self.opensolen_root();
        append_desktop_log(&root, "Restarting managed OpenSolen services...");
        let stopped_ports = self.shutdown_internal();
        if !stopped_ports.is_empty() {
            let ports_free = wait_for_ports_free(
                &stopped_ports,
                Duration::from_secs(4),
                Duration::from_millis(80),
            );
            append_desktop_log(
                &root,
                &format!(
                    "Port release wait for {:?}: {}",
                    stopped_ports,
                    if ports_free {
                        "all ports free"
                    } else {
                        "timed out after 4s; proceeding with restart"
                    }
                ),
            );
        } else {
            std::thread::sleep(Duration::from_millis(100));
        }
        self.start_all();
    }

    /// Captures live health and process status for the splash UI and diagnostics.
    pub fn snapshot(&self) -> StartupSnapshot {
        let router_port = self.router_port();
        let backend_port = self.backend_port();
        let backend_ready = self.is_backend_ready_now();
        let freellm_up = router_port > 0 && is_port_listening(router_port);
        let backend_port_up = backend_ready || is_port_listening(backend_port);

        let mut guard = self.inner.lock().unwrap();
        let root = guard.opensolen_root.clone();
        let warning = if !has_frontend_dist(&root) {
            Some(
                "frontend/dist/index.html is missing. Run 'build-desktop.ps1' or 'npm run build' in frontend/ so OpenSolen can serve the UI."
                    .to_string(),
            )
        } else {
            None
        };

        let make_state = |port: u16, port_up: bool, slot: Option<&mut ManagedSlot>| match slot {
            Some(ManagedSlot::External) => ServiceStateSnapshot {
                state: "external".to_string(),
                detail: "running (external)".to_string(),
                port,
                managed: false,
            },
            Some(ManagedSlot::Skipped(reason)) => ServiceStateSnapshot {
                state: "skipped".to_string(),
                detail: reason.clone(),
                port,
                managed: false,
            },
            Some(ManagedSlot::Failed(reason)) => ServiceStateSnapshot {
                state: "failed".to_string(),
                detail: reason.clone(),
                port,
                managed: false,
            },
            Some(ManagedSlot::Managed(child)) => {
                if port_up {
                    ServiceStateSnapshot {
                        state: "ready".to_string(),
                        detail: "online".to_string(),
                        port,
                        managed: true,
                    }
                } else if let Ok(Some(exit_status)) = child.try_wait() {
                    ServiceStateSnapshot {
                        state: "failed".to_string(),
                        detail: format!("exited ({exit_status})"),
                        port,
                        managed: true,
                    }
                } else {
                    ServiceStateSnapshot {
                        state: "starting".to_string(),
                        detail: "starting...".to_string(),
                        port,
                        managed: true,
                    }
                }
            }
            _ => {
                if port_up {
                    ServiceStateSnapshot {
                        state: "ready".to_string(),
                        detail: "online".to_string(),
                        port,
                        managed: false,
                    }
                } else {
                    ServiceStateSnapshot {
                        state: "starting".to_string(),
                        detail: "starting...".to_string(),
                        port,
                        managed: false,
                    }
                }
            }
        };

        let freellmapi = make_state(
            router_port,
            freellm_up,
            guard.slots.get_mut(&ServiceKind::FreeLlmApi),
        );
        let backend = make_state(
            backend_port,
            backend_port_up,
            guard.slots.get_mut(&ServiceKind::Backend),
        );

        let error = guard.last_error.clone().or_else(|| {
            if backend.state == "failed" {
                let tail = read_last_log_line(&logs_dir_for(&root).join(ServiceKind::Backend.log_filename()));
                match tail {
                    Some(line) => Some(format!("OpenSolen Backend failed ({}): {line}", backend.detail)),
                    None => Some(format!("OpenSolen Backend failed: {}", backend.detail)),
                }
            } else if freellmapi.state == "failed" {
                Some(format!("Model Router failed: {}", freellmapi.detail))
            } else {
                None
            }
        });

        StartupSnapshot {
            freellmapi,
            backend,
            backend_ready,
            warning,
            error,
            opensolen_root: root.to_string_lossy().into_owned(),
            logs_dir: logs_dir_for(&root).to_string_lossy().into_owned(),
        }
    }
}

fn read_last_log_line(path: &Path) -> Option<String> {
    let raw = fs::read_to_string(path).ok()?;
    let last = raw
        .lines()
        .rev()
        .map(str::trim)
        .find(|line| !line.is_empty())?;
    let truncated: String = last.chars().take(200).collect();
    if truncated.is_empty() {
        None
    } else {
        Some(truncated)
    }
}

impl Drop for ServiceSupervisor {
    fn drop(&mut self) {
        self.shutdown();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::TcpListener;
    use std::thread;

    fn make_temp_dir(label: &str) -> PathBuf {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!(
            "opensolen-desktop-test-{label}-{}-{nanos}",
            std::process::id()
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn generates_unique_256bit_base64url_ephemeral_tokens() {
        let t1 = generate_ephemeral_token().unwrap();
        let t2 = generate_ephemeral_token().unwrap();
        // 32 random bytes encoded as unpadded base64url is always 43 chars
        assert_eq!(t1.len(), 43);
        assert_eq!(t2.len(), 43);
        assert_ne!(t1, t2);
        assert!(t1
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_'));
        assert!(!t1.contains('='));
    }

    #[test]
    fn verifies_valid_and_rejects_tampered_hmac_health_proof() {
        let token = generate_ephemeral_token().unwrap();
        let challenge = generate_health_challenge().unwrap();
        assert_eq!(challenge.len(), 32);

        let port = 18080u16;
        let msg = format!("{challenge}:{port}");
        let valid_proof = compute_hmac_sha256_hex(token.as_bytes(), msg.as_bytes());
        assert_eq!(valid_proof.len(), 64);

        assert!(verify_health_proof(&token, &challenge, port, &valid_proof));
        assert!(verify_health_proof(
            &token,
            &challenge,
            port,
            &valid_proof.to_ascii_uppercase()
        ));
        // Wrong port fails
        assert!(!verify_health_proof(&token, &challenge, 8080, &valid_proof));
        // Wrong token fails
        assert!(!verify_health_proof("wrong-token", &challenge, port, &valid_proof));
        // Tampered proof fails
        let mut tampered = valid_proof.clone();
        tampered.pop();
        tampered.push(if valid_proof.ends_with('a') { 'b' } else { 'a' });
        assert!(!verify_health_proof(&token, &challenge, port, &tampered));
    }

    #[test]
    fn parses_ready_line_and_verifies_http_health_proof_end_to_end() {
        assert_eq!(
            parse_ready_port(r#"READY {"port":18080,"pid":4242}"#),
            Some(18080)
        );
        assert_eq!(parse_ready_port("INFO: Uvicorn running"), None);
        assert_eq!(parse_ready_port(r#"READY {"port":0,"pid":1}"#), None);

        let token = generate_ephemeral_token().unwrap();
        let token_for_server = token.clone();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let handle = thread::spawn(move || {
            if let Ok((mut stream, _)) = listener.accept() {
                let mut req = [0u8; 512];
                let n = stream.read(&mut req).unwrap_or(0);
                let req_str = String::from_utf8_lossy(&req[..n]);
                let challenge = req_str
                    .split("challenge=")
                    .nth(1)
                    .and_then(|s| s.split(|c: char| c.is_whitespace() || c == '&').next())
                    .unwrap_or("");
                let proof = compute_hmac_sha256_hex(
                    token_for_server.as_bytes(),
                    format!("{challenge}:{port}").as_bytes(),
                );
                let proof_header = &brand::brand().health_proof_header;
                let resp = format!(
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n{proof_header}: {proof}\r\nContent-Length: 15\r\n\r\n{{\"status\":\"ok\"}}"
                );
                let _ = stream.write_all(resp.as_bytes());
            }
        });

        assert!(is_backend_health_verified(port, &token));
        handle.join().unwrap();
    }

    #[test]
    fn resolves_opensolen_root_via_env_override_and_parent_walk() {
        let temp_root = make_temp_dir("root-discovery");
        let main_py = temp_root.join("backend").join("app").join("main.py");
        fs::create_dir_all(main_py.parent().unwrap()).unwrap();
        fs::write(&main_py, "# stub").unwrap();
        fs::write(temp_root.join("start-opensolen.ps1"), "# stub").unwrap();

        let nested_exe = temp_root
            .join("desktop")
            .join("src-tauri")
            .join("target")
            .join("release")
            .join("OpenSolen.exe");
        fs::create_dir_all(nested_exe.parent().unwrap()).unwrap();
        fs::write(&nested_exe, b"").unwrap();

        // 1. Env override wins when valid.
        let env_dir = make_temp_dir("env-override");
        let resolved_env = resolve_opensolen_root_from(
            Some(env_dir.to_str().unwrap()),
            Some(&nested_exe),
            Path::new("Z:\\nonexistent-opensolen-fallback"),
        );
        assert_eq!(resolved_env, env_dir);

        // 2. Parent traversal from nested OpenSolen.exe discovers temp_root.
        let resolved_walk = resolve_opensolen_root_from(
            None,
            Some(&nested_exe),
            Path::new("Z:\\nonexistent-opensolen-fallback"),
        );
        assert_eq!(resolved_walk, temp_root);

        // 3. Fallback used when neither env nor exe ancestors match.
        let fallback_dir = make_temp_dir("fallback");
        let resolved_fallback = resolve_opensolen_root_from(None, None, &fallback_dir);
        assert_eq!(resolved_fallback, fallback_dir);

        let _ = fs::remove_dir_all(&temp_root);
        let _ = fs::remove_dir_all(&env_dir);
        let _ = fs::remove_dir_all(&fallback_dir);
    }

    #[test]
    fn probes_loopback_tcp_ports_accurately() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        assert!(is_port_listening(port));

        drop(listener);
        assert!(!is_port_listening(port));
    }

    #[test]
    fn probes_backend_http_health_endpoint() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let handle = thread::spawn(move || {
            if let Ok((mut stream, _)) = listener.accept() {
                let mut req = [0u8; 256];
                let _ = stream.read(&mut req);
                let _ = stream.write_all(
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 15\r\n\r\n{\"status\":\"ok\"}",
                );
            }
        });

        assert!(is_backend_health_ok(port));
        handle.join().unwrap();
    }

    #[test]
    fn builds_isolated_service_specs_and_log_paths() {
        let root = make_temp_dir("service-specs");

        let router_entry = root
            .join("router")
            .join("freellmapi")
            .join("server")
            .join("dist")
            .join("index.js");
        fs::create_dir_all(router_entry.parent().unwrap()).unwrap();
        fs::write(&router_entry, "// stub").unwrap();

        let python_exe = root
            .join("backend")
            .join(".venv")
            .join("Scripts")
            .join("python.exe");
        fs::create_dir_all(python_exe.parent().unwrap()).unwrap();
        fs::write(&python_exe, b"").unwrap();

        assert!(!has_frontend_dist(&root));
        let dist_index = root.join("frontend").join("dist").join("index.html");
        fs::create_dir_all(dist_index.parent().unwrap()).unwrap();
        fs::write(&dist_index, "<html></html>").unwrap();
        assert!(has_frontend_dist(&root));

        let specs = build_service_specs_with_router_token(&root, Some("ephemeral-router-tok"));
        assert_eq!(specs.len(), 2);

        let freellm = &specs[0];
        assert_eq!(freellm.kind, ServiceKind::FreeLlmApi);
        assert!(freellm.available);
        assert_eq!(freellm.program, PathBuf::from("node"));
        assert_eq!(
            freellm.args,
            vec![
                "--max-old-space-size=256",
                "--optimize-for-size",
                "server/dist/index.js",
            ]
        );
        assert!(freellm
            .env
            .iter()
            .any(|(k, v)| k == "HOST" && v == "127.0.0.1"));
        assert!(freellm
            .env
            .iter()
            .any(|(k, v)| k == "HOST_BIND" && v == "127.0.0.1"));
        assert!(freellm
            .env
            .iter()
            .any(|(k, v)| k == "ALLOWED_HOSTS" && v == "localhost,127.0.0.1"));
        assert!(freellm
            .env
            .iter()
            .any(|(k, v)| k == "CATALOG_SYNC_DISABLED" && v == "1"));
        assert!(freellm
            .env
            .iter()
            .any(|(k, v)| k == "FREEAPI_DB_PATH" && Path::new(v) == root.join("data").join("router").join("freeapi.db").as_path()));
        let enc_key = freellm
            .env
            .iter()
            .find(|(k, _)| k == "ENCRYPTION_KEY")
            .map(|(_, v)| v.as_str())
            .expect("ENCRYPTION_KEY must be set on router ServiceSpec");
        assert_eq!(enc_key.len(), 64);
        assert!(enc_key.bytes().all(|b| b.is_ascii_hexdigit()));
        assert_eq!(
            load_or_create_router_encryption_key(&root).unwrap(),
            enc_key,
            "ENCRYPTION_KEY must persist across restarts"
        );
        assert!(freellm
            .env
            .iter()
            .any(|(k, v)| k == "FREELLMAPI_API_KEY" && v == "ephemeral-router-tok"));
        assert_eq!(
            freellm.log_path,
            root.join("data").join("logs").join("desktop-router.log")
        );

        let backend = &specs[1];
        assert_eq!(backend.kind, ServiceKind::Backend);
        assert!(backend.available);
        assert_eq!(backend.program, python_exe);
        assert_eq!(
            backend.args,
            vec![
                "-s",
                "-B",
                "-m",
                "app.main",
                "--host",
                "127.0.0.1",
                "--port",
                "8080",
                "--ipc-stdin",
            ]
        );
        assert!(backend
            .env
            .iter()
            .any(|(k, v)| k == "OPENSOLEN_SERVE_FRONTEND" && v == "true"));
        assert!(backend
            .env
            .iter()
            .any(|(k, v)| k == "OPENSOLEN_IPC_STDIN" && v == "1"));
        assert_eq!(
            backend.log_path,
            root.join("data").join("logs").join("desktop-backend.log")
        );

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn prefers_staged_embedded_router_with_node_path_over_dev_fallback() {
        let root = make_temp_dir("staged-router");

        // 1. Neither staged nor dev exists -> unavailable (Skipped)
        let missing_specs = build_service_specs_with_router_token(&root, None);
        let missing_freellm = &missing_specs[0];
        assert_eq!(missing_freellm.kind, ServiceKind::FreeLlmApi);
        assert!(!missing_freellm.available);
        assert!(missing_freellm.unavailable_reason.is_some());

        // 2. Both staged embedded runtime and dev checkout exist -> staged wins
        let dev_entry = root
            .join("router")
            .join("freellmapi")
            .join("server")
            .join("dist")
            .join("index.js");
        fs::create_dir_all(dev_entry.parent().unwrap()).unwrap();
        fs::write(&dev_entry, "// dev stub").unwrap();

        let staged_node = root.join("runtime").join("node").join("node.exe");
        let staged_router_dir = root.join("runtime").join("router");
        let staged_router_cjs = staged_router_dir.join("router.cjs");
        let staged_modules = staged_router_dir.join("node_modules");
        fs::create_dir_all(staged_node.parent().unwrap()).unwrap();
        fs::write(&staged_node, b"").unwrap();
        fs::create_dir_all(&staged_modules).unwrap();
        fs::write(&staged_router_cjs, "// staged stub").unwrap();

        let specs = build_service_specs_with_router_token(&root, Some("tok-staged"));
        let freellm = &specs[0];
        assert_eq!(freellm.kind, ServiceKind::FreeLlmApi);
        assert!(freellm.available);
        assert_eq!(freellm.unavailable_reason, None);
        assert_eq!(freellm.program, staged_node);
        assert_eq!(freellm.working_dir, staged_router_dir);
        assert_eq!(
            freellm.args,
            vec![
                "--max-old-space-size=256",
                "--optimize-for-size",
                "router.cjs",
            ]
        );
        assert!(freellm
            .env
            .iter()
            .any(|(k, v)| k == "NODE_PATH" && Path::new(v) == staged_modules.as_path()));
        assert!(freellm
            .env
            .iter()
            .any(|(k, v)| k == "FREELLMAPI_API_KEY" && v == "tok-staged"));
        assert!(freellm
            .env
            .iter()
            .any(|(k, v)| k == "ROUTER_TOKEN" && v == "tok-staged"));

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn discovers_packaged_runtime_root_and_builds_backend_spec_without_dev_files() {
        let root = make_temp_dir("packaged-root");
        let exe_path = root.join("OpenSolen.exe");
        fs::write(&exe_path, b"").unwrap();

        // Only packaged runtime layout exists: no start-opensolen.ps1, no <root>/backend/
        let embedded_python = root.join("runtime").join("python").join("python.exe");
        let staged_backend_dir = root.join("runtime").join("backend");
        let staged_main_py = staged_backend_dir.join("app").join("main.py");
        fs::create_dir_all(embedded_python.parent().unwrap()).unwrap();
        fs::write(&embedded_python, b"").unwrap();
        fs::create_dir_all(staged_main_py.parent().unwrap()).unwrap();
        fs::write(&staged_main_py, "# stub").unwrap();

        assert!(!root.join("start-opensolen.ps1").exists());
        assert!(!root.join("backend").exists());
        assert!(is_opensolen_root(&root));

        assert!(!has_frontend_dist(&root));
        let staged_dist_index = root
            .join("runtime")
            .join("frontend")
            .join("dist")
            .join("index.html");
        fs::create_dir_all(staged_dist_index.parent().unwrap()).unwrap();
        fs::write(&staged_dist_index, "<html></html>").unwrap();
        assert!(has_frontend_dist(&root));

        let resolved = resolve_opensolen_root_from(
            None,
            Some(&exe_path),
            Path::new("Z:\\nonexistent-opensolen-fallback"),
        );
        assert_eq!(resolved, root);

        // Isolate test data dir from the host machine's real %LOCALAPPDATA%\OpenSolen
        // (e.g. a saved LAN runtime-bind.json with 0.0.0.0) without mutating process env.
        fs::write(root.join(".portable"), b"").unwrap();

        let specs = build_service_specs_with_router_token(&root, Some("tok-pkg"));
        let backend = &specs[1];
        assert_eq!(backend.kind, ServiceKind::Backend);
        assert!(backend.available);
        assert_eq!(backend.unavailable_reason, None);
        assert_eq!(backend.program, embedded_python);
        assert_eq!(backend.working_dir, staged_backend_dir);
        assert_eq!(
            backend.args,
            vec![
                "-I",
                "-s",
                "-B",
                "-m",
                "app.main",
                "--host",
                "127.0.0.1",
                "--port",
                "8080",
                "--ipc-stdin",
            ]
        );

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn lean_runtime_launch_flags_match_dev_and_embedded_targets() {
        let node_args = build_node_router_args();
        assert!(node_args.contains(&"--max-old-space-size=256".to_string()));
        assert!(node_args.contains(&"--optimize-for-size".to_string()));
        assert_eq!(
            node_args.last().map(String::as_str),
            Some("server/dist/index.js")
        );

        let dev_py = build_python_launch_args(false, 8080);
        assert!(dev_py.contains(&"-s".to_string()));
        assert!(dev_py.contains(&"-B".to_string()));
        assert!(!dev_py.contains(&"-I".to_string()));
        let s_pos = dev_py.iter().position(|a| a == "-s").unwrap();
        let b_pos = dev_py.iter().position(|a| a == "-B").unwrap();
        let m_pos = dev_py.iter().position(|a| a == "-m").unwrap();
        assert!(s_pos < m_pos && b_pos < m_pos);

        let embedded_py = build_python_launch_args(true, 18080);
        assert!(embedded_py.contains(&"-I".to_string()));
        assert!(embedded_py.contains(&"-s".to_string()));
        assert!(embedded_py.contains(&"-B".to_string()));
        assert!(embedded_py.contains(&"18080".to_string()));
    }

    #[test]
    fn parallel_startup_state_transitions_are_thread_safe() {
        let root = make_temp_dir("parallel-startup");
        let sup = Arc::new(ServiceSupervisor::new(root.clone()));

        let sup_reader = Arc::clone(&sup);
        let reader = thread::spawn(move || {
            for _ in 0..5 {
                let _ = sup_reader.snapshot();
                thread::sleep(Duration::from_millis(5));
            }
        });
        sup.start_all();
        reader.join().unwrap();

        let snap = sup.snapshot();
        assert_eq!(snap.backend.state, "skipped");
        assert!(!snap.backend_ready);

        let rt = tokio::runtime::Builder::new_multi_thread()
            .worker_threads(2)
            .enable_all()
            .build()
            .unwrap();
        rt.block_on(Arc::clone(&sup).start_all_parallel());

        let snap_after = sup.snapshot();
        assert_eq!(snap_after.backend.state, "skipped");
        assert!(!snap_after.backend_ready);

        sup.shutdown();
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn wait_for_port_ready_returns_true_for_immediate_and_delayed_bind() {
        let immediate = TcpListener::bind("127.0.0.1:0").unwrap();
        let immediate_port = immediate.local_addr().unwrap().port();
        assert!(wait_for_port_ready(
            immediate_port,
            Duration::from_millis(500),
            Duration::from_millis(20),
        ));
        drop(immediate);

        let probe = TcpListener::bind("127.0.0.1:0").unwrap();
        let delayed_port = probe.local_addr().unwrap().port();
        drop(probe);

        let done = std::sync::Arc::new(AtomicBool::new(false));
        let done_for_binder = std::sync::Arc::clone(&done);
        let binder = thread::spawn(move || {
            thread::sleep(Duration::from_millis(75));
            let listener = TcpListener::bind(("127.0.0.1", delayed_port)).unwrap();
            let max_wait = Instant::now() + Duration::from_secs(3);
            while !done_for_binder.load(Ordering::SeqCst) && Instant::now() < max_wait {
                thread::sleep(Duration::from_millis(20));
            }
            drop(listener);
        });

        let started = Instant::now();
        let ready = wait_for_port_ready(
            delayed_port,
            Duration::from_secs(2),
            Duration::from_millis(25),
        );
        done.store(true, Ordering::SeqCst);
        binder.join().unwrap();

        assert!(ready);
        assert!(started.elapsed() < Duration::from_secs(2));
    }

    #[test]
    fn wait_for_port_ready_returns_false_after_timeout_on_unbound_port() {
        let probe = TcpListener::bind("127.0.0.1:0").unwrap();
        let unused_port = probe.local_addr().unwrap().port();
        drop(probe);

        let started = Instant::now();
        let ready = wait_for_port_ready(
            unused_port,
            Duration::from_millis(150),
            Duration::from_millis(30),
        );
        assert!(!ready);
        assert!(started.elapsed() >= Duration::from_millis(120));
        assert!(started.elapsed() < Duration::from_secs(2));
    }

    #[test]
    fn serializes_concurrent_restart_attempts_cleanly() {
        let root = make_temp_dir("restart-guard");
        let sup = ServiceSupervisor::new(root.clone());
        assert!(sup.try_begin_restart());
        assert!(!sup.try_begin_restart());
        sup.finish_restart();
        assert!(sup.try_begin_restart());
        sup.finish_restart();
        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn verify_wal_truncated_checks_absent_zero_and_nonempty_wal_files() {
        let data_dir = make_temp_dir("wal-check");
        // Absent WAL files -> truncated/clean
        assert!(verify_wal_truncated(&data_dir));

        // 0-byte WAL files -> truncated/clean
        fs::write(data_dir.join("opensolen.db-wal"), b"").unwrap();
        fs::write(data_dir.join("memory_index.db-wal"), b"").unwrap();
        assert!(verify_wal_truncated(&data_dir));

        // Non-empty WAL file -> not truncated
        fs::write(data_dir.join("opensolen.db-wal"), b"uncheckpointed-wal-pages").unwrap();
        assert!(!verify_wal_truncated(&data_dir));

        // Truncating back to 0 bytes -> clean again
        fs::write(data_dir.join("opensolen.db-wal"), b"").unwrap();
        assert!(verify_wal_truncated(&data_dir));

        let _ = fs::remove_dir_all(&data_dir);
    }

    #[test]
    fn send_authenticated_shutdown_posts_with_ipc_token_header() {
        let token = generate_ephemeral_token().unwrap();
        let expected_header = format!("{}: {token}", brand::brand().ipc_header);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let handle = thread::spawn(move || {
            if let Ok((mut stream, _)) = listener.accept() {
                let mut buf = [0u8; 1024];
                let n = stream.read(&mut buf).unwrap_or(0);
                let req = String::from_utf8_lossy(&buf[..n]);
                let ok = req.starts_with("POST /internal/shutdown HTTP/1.1")
                    && req.contains(&expected_header);
                let resp = if ok {
                    "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 48\r\n\r\n{\"status\":\"shutting_down\",\"wal_checkpointed\":true}"
                } else {
                    "HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n"
                };
                let _ = stream.write_all(resp.as_bytes());
            }
        });

        assert!(send_authenticated_shutdown(
            port,
            &token,
            Duration::from_secs(2),
        ));
        handle.join().unwrap();
    }

    #[test]
    fn parses_opensolen_router_ready_line_strictly() {
        assert_eq!(
            parse_router_ready_port(r#"OPENSOLEN_ROUTER_READY {"host":"127.0.0.1","port":54321}"#),
            Some(("127.0.0.1".to_string(), 54321))
        );
        assert_eq!(
            parse_router_ready_port(r#"OPENSOLEN_ROUTER_READY {"host":"0.0.0.0","port":54321}"#),
            None
        );
        assert_eq!(
            parse_router_ready_port(r#"OPENSOLEN_ROUTER_READY {"host":"127.0.0.1","port":0}"#),
            None
        );
        assert_eq!(parse_router_ready_port("INFO: router listening on 127.0.0.1:3001"), None);
    }

    #[test]
    fn enforces_full_router_lockdown_env_contract_and_first_boot_admin() {
        let root = make_temp_dir("lockdown-env");
        let staged_node = root.join("runtime").join("node").join("node.exe");
        let staged_router_mjs = root.join("runtime").join("router").join("router.mjs");
        fs::create_dir_all(staged_node.parent().unwrap()).unwrap();
        fs::create_dir_all(staged_router_mjs.parent().unwrap()).unwrap();
        fs::write(&staged_node, b"").unwrap();
        fs::write(&staged_router_mjs, b"// mjs").unwrap();

        let specs = build_service_specs_with_tokens(&root, Some("rtok"), Some("itok"));
        let router = &specs[0];
        assert_eq!(router.kind, ServiceKind::FreeLlmApi);
        assert!(router.available);
        assert_eq!(router.args.last().map(String::as_str), Some("router.mjs"));
        assert!(router.env_remove.contains(&"FREEAPI_DESKTOP".to_string()));

        let env_map: HashMap<&str, &str> = router
            .env
            .iter()
            .map(|(k, v)| (k.as_str(), v.as_str()))
            .collect();
        assert_eq!(env_map.get("NODE_ENV"), Some(&"production"));
        assert_eq!(env_map.get("HOST"), Some(&"127.0.0.1"));
        assert_eq!(env_map.get("PORT"), Some(&"0"));
        assert_eq!(env_map.get("ALLOWED_HOSTS"), Some(&"localhost,127.0.0.1"));
        assert_eq!(env_map.get("TRUST_PROXY"), Some(&"false"));
        assert_eq!(env_map.get("FREEAPI_DB_DIR_HARDENING"), Some(&"0"));
        assert_eq!(env_map.get("CATALOG_SYNC_DISABLED"), Some(&"1"));
        assert_eq!(env_map.get("FREELLMAPI_UPDATE_CHECK"), Some(&"off"));
        assert_eq!(env_map.get("COOLDOWN_PROBE_DISABLED"), Some(&"0"));
        assert_eq!(env_map.get("CLOUDFLARE_NEURON_ANALYTICS"), Some(&"0"));
        assert_eq!(env_map.get("MODEL_PROBE_ENABLED"), Some(&"0"));
        assert_eq!(env_map.get("WRAPPED_ENABLED"), Some(&"false"));
        assert_eq!(env_map.get("FREEAPI_DB_BACKUP_TARGET"), Some(&""));
        assert_eq!(env_map.get("FALLBACK_DETAIL_HEADER"), Some(&"0"));
        assert_eq!(env_map.get("IMAGE_NORMALIZE"), Some(&"off"));
        assert_eq!(env_map.get("IMAGE_NORMALIZE_MAX_PIXELS"), Some(&"67108864"));
        assert_eq!(env_map.get("REQUEST_BODY_LIMIT_MB"), Some(&"25"));
        assert_eq!(env_map.get("PROXY_RATE_LIMIT_RPM"), Some(&"0"));
        assert_eq!(env_map.get("ADMIN_RATE_LIMIT_RPM"), Some(&"0"));
        assert_eq!(env_map.get("FALLBACK_MAX_ATTEMPTS"), Some(&"16"));
        assert_eq!(env_map.get("FALLBACK_TIME_BUDGET_MS"), Some(&"45000"));
        assert_eq!(env_map.get("HEALTH_TRANSPORT_PARK_AFTER"), Some(&"6"));
        assert_eq!(env_map.get("STREAM_KEEPALIVE_MS"), Some(&"0"));

        // First boot must include FREEAPI_CONFIG_JSON with admin email & 64-hex password
        let cfg_raw = env_map.get("FREEAPI_CONFIG_JSON").expect("first-boot FREEAPI_CONFIG_JSON missing");
        let cfg_val: serde_json::Value = serde_json::from_str(cfg_raw).unwrap();
        assert_eq!(cfg_val["admin"]["email"].as_str(), Some(ROUTER_ADMIN_EMAIL));
        let admin_pw = cfg_val["admin"]["password"].as_str().unwrap();
        assert_eq!(admin_pw.len(), 64);

        // Once DB + provisioned marker exist, subsequent launches omit FREEAPI_CONFIG_JSON
        let router_dir = resolve_router_state_dir(&root);
        fs::write(router_dir.join("freeapi.db"), b"sqlite").unwrap();
        fs::write(router_dir.join(ROUTER_ADMIN_PROVISIONED_MARKER), b"1\n").unwrap();
        let specs_after = build_service_specs_with_tokens(&root, Some("rtok"), Some("itok"));
        assert!(!specs_after[0].env.iter().any(|(k, _)| k == "FREEAPI_CONFIG_JSON"));

        let _ = fs::remove_dir_all(&root);
    }

    #[test]
    fn migrates_legacy_freeapi_db_and_sidecars_without_overwriting_existing_router_db() {
        let data_dir = make_temp_dir("legacy-db-migrate");
        let router_dir = data_dir.join("router");

        // No legacy DB -> no-op
        assert_eq!(
            migrate_legacy_router_db_if_needed(&data_dir, &router_dir).unwrap(),
            false
        );

        // Populate legacy v2.1.0 DB + WAL/SHM sidecars
        fs::write(data_dir.join("freeapi.db"), b"legacy-v210-sqlite-db").unwrap();
        fs::write(data_dir.join("freeapi.db-wal"), b"legacy-wal").unwrap();
        fs::write(data_dir.join("freeapi.db-shm"), b"legacy-shm").unwrap();

        assert_eq!(
            migrate_legacy_router_db_if_needed(&data_dir, &router_dir).unwrap(),
            true
        );
        assert_eq!(
            fs::read(router_dir.join("freeapi.db")).unwrap(),
            b"legacy-v210-sqlite-db"
        );
        assert_eq!(
            fs::read(router_dir.join("freeapi.db-wal")).unwrap(),
            b"legacy-wal"
        );
        assert_eq!(
            fs::read(router_dir.join("freeapi.db-shm")).unwrap(),
            b"legacy-shm"
        );
        // Legacy copy stays intact for rollback safety
        assert!(data_dir.join("freeapi.db").is_file());

        // Subsequent calls must NOT overwrite router/freeapi.db
        fs::write(router_dir.join("freeapi.db"), b"updated-v211-db").unwrap();
        assert_eq!(
            migrate_legacy_router_db_if_needed(&data_dir, &router_dir).unwrap(),
            false
        );
        assert_eq!(
            fs::read(router_dir.join("freeapi.db")).unwrap(),
            b"updated-v211-db"
        );

        let _ = fs::remove_dir_all(&data_dir);
    }

    #[test]
    fn reads_auto_check_cooldowns_from_settings_json_for_cooldown_probe_env() {
        let data_dir = make_temp_dir("settings-cooldowns");

        // Missing settings.json defaults to true -> COOLDOWN_PROBE_DISABLED=0
        assert!(read_auto_check_cooldowns_from_settings(&data_dir));
        assert_eq!(resolve_cooldown_probe_disabled(&data_dir, None), "0");

        // Explicit false in settings.json -> COOLDOWN_PROBE_DISABLED=1
        fs::write(
            data_dir.join("settings.json"),
            r#"{"models": {"auto_check_cooldowns": false}}"#,
        )
        .unwrap();
        assert!(!read_auto_check_cooldowns_from_settings(&data_dir));
        assert_eq!(resolve_cooldown_probe_disabled(&data_dir, None), "1");

        // Explicit true in settings.json -> COOLDOWN_PROBE_DISABLED=0
        fs::write(
            data_dir.join("settings.json"),
            r#"{"models": {"auto_check_cooldowns": true}}"#,
        )
        .unwrap();
        assert!(read_auto_check_cooldowns_from_settings(&data_dir));
        assert_eq!(resolve_cooldown_probe_disabled(&data_dir, None), "0");

        // Env override takes precedence over settings.json
        assert_eq!(resolve_cooldown_probe_disabled(&data_dir, Some("1")), "1");

        let _ = fs::remove_dir_all(&data_dir);
    }
}
