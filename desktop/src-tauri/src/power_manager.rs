//! WebView2 & Windows Idle RAM / CPU Power Manager for OpenSolen Desktop (M5.2 / SPEC_06 §4).
//!
//! Three-tier power state machine:
//!   - `Active`: focused or recently unfocused (< 60s) visible window.
//!       -> EcoQoS OFF, WebView2 `Resume()`, `SetMemoryUsageTargetLevel(NORMAL)`.
//!   - `UnfocusedLow`: visible & unfocused >= 60s, OR hidden in tray while SSE streams or TTS are active.
//!       -> `SetMemoryUsageTargetLevel(LOW)` (keeps JS timers, SSE, and audio alive; NEVER calls `TrySuspend()`).
//!   - `TraySuspended`: hidden/minimized to tray AND `active_streams == 0 && !tts_playing`.
//!       -> `ICoreWebView2_3::TrySuspend()`, `K32EmptyWorkingSet(GetCurrentProcess())`,
//!          and Windows EcoQoS Efficiency Mode (`ProcessPowerThrottling`).
//!
//! Safety Invariant ("Never Kill Live Work"):
//!   `TrySuspend()`, `K32EmptyWorkingSet`, and EcoQoS MUST ONLY engage when the main window is
//!   hidden/minimized to tray AND zero active SSE streams or TTS playback are running.

use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use tauri::{AppHandle, Manager, WebviewWindow};

use crate::services::append_desktop_log;

/// Delay (in seconds) after losing window focus before dropping WebView2 to `LOW` memory target.
pub const UNFOCUSED_LOW_MEMORY_DELAY_SECS: u64 = 60;

/// Coarse power tier for the main desktop window & WebView2 host.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PowerState {
    Active,
    UnfocusedLow,
    TraySuspended,
}

/// Validates that `set_desktop_active_work` is invoked ONLY by the `"main"` window.
pub fn validate_active_work_caller(window_label: &str) -> Result<(), String> {
    if window_label == "main" {
        Ok(())
    } else {
        Err(format!(
            "Forbidden: set_desktop_active_work denied for window '{window_label}'"
        ))
    }
}

/// Pure, OS-independent transition function determining the target [`PowerState`].
///
/// Guarantees:
/// - Visible + focused -> `Active`
/// - Visible + unfocused < 60s -> `Active`
/// - Visible + unfocused >= 60s (even with active SSE/TTS) -> `UnfocusedLow`
/// - Hidden in tray with `active_streams > 0 || tts_playing` -> `UnfocusedLow` (NEVER `TraySuspended`)
/// - Hidden in tray with `active_streams == 0 && !tts_playing` -> `TraySuspended`
pub fn decide_power_transition(
    is_visible: bool,
    is_focused: bool,
    unfocused_secs: u64,
    active_streams: u32,
    tts_playing: bool,
) -> PowerState {
    let has_active_work = active_streams > 0 || tts_playing;
    if !is_visible {
        if has_active_work {
            PowerState::UnfocusedLow
        } else {
            PowerState::TraySuspended
        }
    } else if !is_focused && unfocused_secs >= UNFOCUSED_LOW_MEMORY_DELAY_SECS {
        PowerState::UnfocusedLow
    } else {
        PowerState::Active
    }
}

#[derive(Debug)]
struct PowerInner {
    is_visible: bool,
    is_focused: bool,
    unfocused_since: Option<Instant>,
    active_streams: u32,
    tts_playing: bool,
    current_state: PowerState,
}

pub struct PowerManager {
    opensolen_root: PathBuf,
    inner: Mutex<PowerInner>,
    /// Atomic count of active SSE streams + TTS playback (0 == safe to suspend in tray).
    active_work_count: AtomicUsize,
    /// Monotonic generation counter used to cancel pending 60s unfocused debounce timers.
    debounce_gen: AtomicU64,
}

impl PowerManager {
    pub fn new(opensolen_root: PathBuf) -> Self {
        Self {
            opensolen_root,
            inner: Mutex::new(PowerInner {
                is_visible: true,
                is_focused: true,
                unfocused_since: None,
                active_streams: 0,
                tts_playing: false,
                current_state: PowerState::Active,
            }),
            active_work_count: AtomicUsize::new(0),
            debounce_gen: AtomicU64::new(0),
        }
    }

    /// Returns the current tracked count of active streams + TTS playback.
    pub fn active_work_count(&self) -> usize {
        self.active_work_count.load(Ordering::SeqCst)
    }

    /// Returns the current [`PowerState`].
    #[allow(dead_code)]
    pub fn current_state(&self) -> PowerState {
        self.inner.lock().unwrap().current_state
    }

    /// Updates active SSE stream count and TTS playback state from the `"main"` frontend.
    /// If the window is currently hidden in tray and active work drops to 0, smoothly
    /// transitions from `UnfocusedLow` to `TraySuspended`.
    pub fn set_active_work(
        &self,
        window: &WebviewWindow,
        active_streams: u32,
        tts_playing: bool,
    ) {
        let count = (active_streams as usize).saturating_add(usize::from(tts_playing));
        self.active_work_count.store(count, Ordering::SeqCst);

        let transition = {
            let mut guard = self.inner.lock().unwrap();
            guard.active_streams = active_streams;
            guard.tts_playing = tts_playing;
            let unfocused_secs = guard
                .unfocused_since
                .map(|t| t.elapsed().as_secs())
                .unwrap_or(0);
            let next = decide_power_transition(
                guard.is_visible,
                guard.is_focused,
                unfocused_secs,
                guard.active_streams,
                guard.tts_playing,
            );
            let prev = guard.current_state;
            if next != prev {
                guard.current_state = next;
                Some((prev, next))
            } else {
                None
            }
        };

        if let Some((prev, next)) = transition {
            self.apply_transition(window, prev, next);
        }
    }

    /// Called when the `"main"` window gains focus (`WindowEvent::Focused(true)`).
    /// Immediately cancels any pending 60s timer and restores `Active` mode.
    pub fn on_focused(&self, window: &WebviewWindow) {
        self.debounce_gen.fetch_add(1, Ordering::SeqCst);

        let transition = {
            let mut guard = self.inner.lock().unwrap();
            guard.is_visible = true;
            guard.is_focused = true;
            guard.unfocused_since = None;
            let prev = guard.current_state;
            let next = PowerState::Active;
            if next != prev {
                guard.current_state = next;
                Some((prev, next))
            } else {
                None
            }
        };

        if let Some((prev, next)) = transition {
            self.apply_transition(window, prev, next);
        }
    }

    /// Called when the `"main"` window loses focus (`WindowEvent::Focused(false)`).
    /// Starts a cancellable 60-second debounce timer to enter `UnfocusedLow` if still unfocused.
    pub fn on_unfocused(self: &Arc<Self>, app: AppHandle) {
        let gen = self.debounce_gen.fetch_add(1, Ordering::SeqCst) + 1;
        {
            let mut guard = self.inner.lock().unwrap();
            guard.is_focused = false;
            guard.unfocused_since = Some(Instant::now());
            // If already hidden in tray, tray logic governs state — no 60s timer needed.
            if !guard.is_visible {
                return;
            }
        }

        let pm = Arc::clone(self);
        tauri::async_runtime::spawn(async move {
            tokio::time::sleep(Duration::from_secs(UNFOCUSED_LOW_MEMORY_DELAY_SECS)).await;

            // Abort if focus returned, window hid to tray, or a newer unfocused cycle started.
            if pm.debounce_gen.load(Ordering::SeqCst) != gen {
                return;
            }

            let transition = {
                let mut guard = pm.inner.lock().unwrap();
                if !guard.is_visible || guard.is_focused {
                    None
                } else {
                    let next = decide_power_transition(
                        guard.is_visible,
                        guard.is_focused,
                        UNFOCUSED_LOW_MEMORY_DELAY_SECS,
                        guard.active_streams,
                        guard.tts_playing,
                    );
                    let prev = guard.current_state;
                    if next != prev {
                        guard.current_state = next;
                        Some((prev, next))
                    } else {
                        None
                    }
                }
            };

            if let Some((prev, next)) = transition {
                if let Some(win) = app.get_webview_window("main") {
                    pm.apply_transition(&win, prev, next);
                }
            }
        });
    }

    /// Called when the `"main"` window is hidden or minimized to the system tray.
    /// Enters `TraySuspended` when idle, or `UnfocusedLow` if SSE/TTS work is active.
    pub fn on_hidden_to_tray(&self, window: &WebviewWindow) {
        self.debounce_gen.fetch_add(1, Ordering::SeqCst);

        let transition = {
            let mut guard = self.inner.lock().unwrap();
            guard.is_visible = false;
            guard.is_focused = false;
            guard.unfocused_since = Some(Instant::now());
            let next = decide_power_transition(
                false,
                false,
                0,
                guard.active_streams,
                guard.tts_playing,
            );
            let prev = guard.current_state;
            if next != prev {
                guard.current_state = next;
                Some((prev, next))
            } else {
                None
            }
        };

        if let Some((prev, next)) = transition {
            self.apply_transition(window, prev, next);
        }
    }

    /// Called when the `"main"` window is restored from tray or via global hotkey `Ctrl+Shift+O`.
    /// Immediately disables EcoQoS, resumes WebView2 if suspended, and restores `NORMAL` memory target.
    pub fn on_restored_from_tray(&self, window: &WebviewWindow) {
        self.on_focused(window);
    }

    fn apply_transition(&self, window: &WebviewWindow, prev: PowerState, next: PowerState) {
        append_desktop_log(
            &self.opensolen_root,
            &format!(
                "PowerManager transition: {:?} -> {:?} (active_work={})",
                prev,
                next,
                self.active_work_count()
            ),
        );

        match next {
            PowerState::Active => {
                set_process_eco_qos(false);
                if prev == PowerState::TraySuspended {
                    resume_webview(window);
                }
                set_webview_memory_target_low(window, false);
            }
            PowerState::UnfocusedLow => {
                if prev == PowerState::TraySuspended {
                    set_process_eco_qos(false);
                    resume_webview(window);
                }
                set_webview_memory_target_low(window, true);
            }
            PowerState::TraySuspended => {
                set_webview_memory_target_low(window, true);
                try_suspend_webview(window, self.opensolen_root.clone());
                empty_current_process_working_set();
                set_process_eco_qos(true);
            }
        }
    }
}

#[cfg(target_os = "windows")]
fn set_webview_memory_target_low(window: &WebviewWindow, low: bool) {
    use webview2_com::Microsoft::Web::WebView2::Win32::{
        ICoreWebView2_19, COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_LOW,
        COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_NORMAL,
    };
    use windows_core::Interface;

    let _ = window.with_webview(move |webview| unsafe {
        if let Ok(core) = webview.controller().CoreWebView2() {
            if let Ok(core19) = core.cast::<ICoreWebView2_19>() {
                let level = if low {
                    COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_LOW
                } else {
                    COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_NORMAL
                };
                let _ = core19.SetMemoryUsageTargetLevel(level);
            }
        }
    });
}

#[cfg(not(target_os = "windows"))]
fn set_webview_memory_target_low(_window: &WebviewWindow, _low: bool) {}

#[cfg(target_os = "windows")]
fn try_suspend_webview(window: &WebviewWindow, opensolen_root: PathBuf) {
    use webview2_com::Microsoft::Web::WebView2::Win32::ICoreWebView2_3;
    use webview2_com::TrySuspendCompletedHandler;
    use windows_core::Interface;

    let _ = window.with_webview(move |webview| unsafe {
        if let Ok(core) = webview.controller().CoreWebView2() {
            if let Ok(core3) = core.cast::<ICoreWebView2_3>() {
                let handler = TrySuspendCompletedHandler::create(Box::new(
                    move |hr, is_successful| {
                        append_desktop_log(
                            &opensolen_root,
                            &format!(
                                "WebView2 TrySuspend completed: hr={hr:?}, suspended={is_successful}"
                            ),
                        );
                        Ok(())
                    },
                ));
                let _ = core3.TrySuspend(&handler);
            }
        }
    });
}

#[cfg(not(target_os = "windows"))]
fn try_suspend_webview(_window: &WebviewWindow, _opensolen_root: PathBuf) {}

#[cfg(target_os = "windows")]
fn resume_webview(window: &WebviewWindow) {
    use webview2_com::Microsoft::Web::WebView2::Win32::ICoreWebView2_3;
    use windows_core::Interface;

    let _ = window.with_webview(move |webview| unsafe {
        if let Ok(core) = webview.controller().CoreWebView2() {
            if let Ok(core3) = core.cast::<ICoreWebView2_3>() {
                let _ = core3.Resume();
            }
        }
    });
}

#[cfg(not(target_os = "windows"))]
fn resume_webview(_window: &WebviewWindow) {}

/// Trims the Rust host process working set using Win32 `K32EmptyWorkingSet`.
#[cfg(target_os = "windows")]
pub fn empty_current_process_working_set() -> bool {
    use windows_sys::Win32::System::ProcessStatus::K32EmptyWorkingSet;
    use windows_sys::Win32::System::Threading::GetCurrentProcess;

    unsafe { K32EmptyWorkingSet(GetCurrentProcess()) != 0 }
}

#[cfg(not(target_os = "windows"))]
pub fn empty_current_process_working_set() -> bool {
    false
}

/// Enables or disables Windows EcoQoS Efficiency Mode (`PROCESS_POWER_THROTTLING_EXECUTION_SPEED`)
/// on the current host process via `SetProcessInformation(ProcessPowerThrottling)`.
#[cfg(target_os = "windows")]
pub fn set_process_eco_qos(enable: bool) -> bool {
    use std::ffi::c_void;
    use std::mem::size_of;
    use windows_sys::Win32::System::Threading::{
        GetCurrentProcess, ProcessPowerThrottling, SetProcessInformation,
        PROCESS_POWER_THROTTLING_CURRENT_VERSION, PROCESS_POWER_THROTTLING_EXECUTION_SPEED,
        PROCESS_POWER_THROTTLING_STATE,
    };

    let state = PROCESS_POWER_THROTTLING_STATE {
        Version: PROCESS_POWER_THROTTLING_CURRENT_VERSION,
        ControlMask: PROCESS_POWER_THROTTLING_EXECUTION_SPEED,
        StateMask: if enable {
            PROCESS_POWER_THROTTLING_EXECUTION_SPEED
        } else {
            0
        },
    };

    unsafe {
        SetProcessInformation(
            GetCurrentProcess(),
            ProcessPowerThrottling,
            &state as *const PROCESS_POWER_THROTTLING_STATE as *const c_void,
            size_of::<PROCESS_POWER_THROTTLING_STATE>() as u32,
        ) != 0
    }
}

#[cfg(not(target_os = "windows"))]
pub fn set_process_eco_qos(_enable: bool) -> bool {
    false
}

/// RAII handle for Windows `PowerRegisterSuspendResumeNotification` (M6.1 / SPEC_05).
///
/// Listens for `PBT_APMRESUMEAUTOMATIC` after sleep/hibernate and dispatches an
/// authenticated `POST /internal/system-resume` off-thread so the FastAPI backend
/// recycles stale HTTP pools and wakes APScheduler immediately.
pub struct SuspendResumeHandle {
    #[cfg(target_os = "windows")]
    registration: windows_sys::Win32::System::Power::HPOWERNOTIFY,
    #[cfg(target_os = "windows")]
    context_ptr: *mut std::ffi::c_void,
}

#[cfg(target_os = "windows")]
unsafe impl Send for SuspendResumeHandle {}
#[cfg(target_os = "windows")]
unsafe impl Sync for SuspendResumeHandle {}

#[cfg(target_os = "windows")]
impl Drop for SuspendResumeHandle {
    fn drop(&mut self) {
        use crate::services::ServiceSupervisor;
        use windows_sys::Win32::System::Power::PowerUnregisterSuspendResumeNotification;

        unsafe {
            if self.registration != 0 {
                let _ = PowerUnregisterSuspendResumeNotification(self.registration);
                self.registration = 0;
            }
            if !self.context_ptr.is_null() {
                let _ = Box::from_raw(self.context_ptr as *mut Arc<ServiceSupervisor>);
                self.context_ptr = std::ptr::null_mut();
            }
        }
    }
}

#[cfg(target_os = "windows")]
unsafe extern "system" fn suspend_resume_callback(
    context: *const std::ffi::c_void,
    event_type: u32,
    _setting: *const std::ffi::c_void,
) -> u32 {
    use crate::services::{send_authenticated_system_resume, ServiceSupervisor};
    use windows_sys::Win32::UI::WindowsAndMessaging::PBT_APMRESUMEAUTOMATIC;

    if event_type == PBT_APMRESUMEAUTOMATIC && !context.is_null() {
        let supervisor_ref = &*(context as *const Arc<ServiceSupervisor>);
        let sup = Arc::clone(supervisor_ref);
        std::thread::spawn(move || {
            let port = sup.backend_port();
            let token = sup.ipc_token();
            let ok = send_authenticated_system_resume(port, &token);
            append_desktop_log(
                &sup.opensolen_root(),
                &format!(
                    "Windows PBT_APMRESUMEAUTOMATIC received; POST /internal/system-resume on :{port} -> ok={ok}"
                ),
            );
        });
    }
    0
}

/// Registers Windows `PowerRegisterSuspendResumeNotification` for sleep/hibernate wake events.
#[cfg(target_os = "windows")]
pub fn register_suspend_resume_notification(
    supervisor: Arc<crate::services::ServiceSupervisor>,
) -> Option<SuspendResumeHandle> {
    use std::ffi::c_void;
    use windows_sys::Win32::System::Power::{
        PowerRegisterSuspendResumeNotification, DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS, HPOWERNOTIFY,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::DEVICE_NOTIFY_CALLBACK;

    let root = supervisor.opensolen_root();
    let context_box = Box::new(supervisor);
    let context_ptr = Box::into_raw(context_box) as *mut c_void;

    let mut params = DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS {
        Callback: Some(suspend_resume_callback),
        Context: context_ptr,
    };

    let mut raw_registration: *mut c_void = std::ptr::null_mut();
    let status = unsafe {
        PowerRegisterSuspendResumeNotification(
            DEVICE_NOTIFY_CALLBACK,
            &mut params as *mut DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS as *mut c_void,
            &mut raw_registration,
        )
    };
    let registration: HPOWERNOTIFY = raw_registration as HPOWERNOTIFY;

    if status == 0 && registration != 0 {
        append_desktop_log(
            &root,
            "Registered Windows PowerRegisterSuspendResumeNotification (PBT_APMRESUMEAUTOMATIC).",
        );
        Some(SuspendResumeHandle {
            registration,
            context_ptr,
        })
    } else {
        unsafe {
            let _ = Box::from_raw(context_ptr as *mut Arc<crate::services::ServiceSupervisor>);
        }
        append_desktop_log(
            &root,
            &format!(
                "WARN: PowerRegisterSuspendResumeNotification failed with Win32 status {status}."
            ),
        );
        None
    }
}

#[cfg(not(target_os = "windows"))]
pub fn register_suspend_resume_notification(
    _supervisor: Arc<crate::services::ServiceSupervisor>,
) -> Option<SuspendResumeHandle> {
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn focused_visible_stays_active() {
        assert_eq!(
            decide_power_transition(true, true, 0, 0, false),
            PowerState::Active
        );
        assert_eq!(
            decide_power_transition(true, true, 120, 0, false),
            PowerState::Active
        );
        assert_eq!(
            decide_power_transition(true, true, 0, 1, true),
            PowerState::Active
        );
    }

    #[test]
    fn unfocused_under_60s_stays_active() {
        assert_eq!(
            decide_power_transition(true, false, 0, 0, false),
            PowerState::Active
        );
        assert_eq!(
            decide_power_transition(true, false, 59, 0, false),
            PowerState::Active
        );
        assert_eq!(
            decide_power_transition(true, false, 59, 1, false),
            PowerState::Active
        );
    }

    #[test]
    fn unfocused_60s_or_more_enters_unfocused_low_even_during_active_stream() {
        assert_eq!(
            decide_power_transition(true, false, 60, 0, false),
            PowerState::UnfocusedLow
        );
        assert_eq!(
            decide_power_transition(true, false, 95, 1, false),
            PowerState::UnfocusedLow
        );
        assert_eq!(
            decide_power_transition(true, false, 60, 0, true),
            PowerState::UnfocusedLow
        );
    }

    #[test]
    fn tray_hidden_never_suspends_when_sse_stream_or_tts_is_active() {
        // Active SSE stream while hidden in tray -> UnfocusedLow (NEVER TraySuspended)
        assert_eq!(
            decide_power_transition(false, false, 0, 1, false),
            PowerState::UnfocusedLow
        );
        assert_eq!(
            decide_power_transition(false, false, 300, 2, false),
            PowerState::UnfocusedLow
        );

        // Active TTS playback while hidden in tray -> UnfocusedLow (NEVER TraySuspended)
        assert_eq!(
            decide_power_transition(false, false, 0, 0, true),
            PowerState::UnfocusedLow
        );

        // Both active -> UnfocusedLow
        assert_eq!(
            decide_power_transition(false, false, 60, 1, true),
            PowerState::UnfocusedLow
        );
    }

    #[test]
    fn tray_hidden_with_zero_active_work_enters_tray_suspended() {
        assert_eq!(
            decide_power_transition(false, false, 0, 0, false),
            PowerState::TraySuspended
        );
        assert_eq!(
            decide_power_transition(false, false, 120, 0, false),
            PowerState::TraySuspended
        );
    }

    #[test]
    fn set_desktop_active_work_guard_rejects_non_main_windows() {
        assert!(validate_active_work_caller("main").is_ok());
        assert!(validate_active_work_caller("preview").is_err());
        assert!(validate_active_work_caller("opensolen-pdf-export-1").is_err());
        assert!(validate_active_work_caller("").is_err());
    }
}
