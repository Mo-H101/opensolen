//! Windows Job Object wrapper that guarantees all spawned child processes
//! (and their descendants) are terminated if OpenSolen.exe exits or crashes.

use std::process::Child;

#[cfg(windows)]
mod platform {
    use std::mem::{size_of, zeroed};
    use std::os::windows::io::AsRawHandle;
    use std::process::Child;
    use std::ptr::null_mut;

    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    pub struct JobObject {
        handle: HANDLE,
    }

    // HANDLE is a kernel object handle safe to send/share behind a Mutex.
    unsafe impl Send for JobObject {}
    unsafe impl Sync for JobObject {}

    impl JobObject {
        pub fn new() -> Result<Self, String> {
            unsafe {
                let handle = CreateJobObjectW(null_mut(), null_mut());
                if handle.is_null() {
                    return Err("CreateJobObjectW returned null handle".to_string());
                }

                let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
                info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;

                let ok = SetInformationJobObject(
                    handle,
                    JobObjectExtendedLimitInformation,
                    &info as *const _ as *const _,
                    size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                );
                if ok == 0 {
                    CloseHandle(handle);
                    return Err("SetInformationJobObject failed".to_string());
                }

                Ok(Self { handle })
            }
        }

        pub fn assign(&self, child: &Child) -> Result<(), String> {
            unsafe {
                let proc_handle = child.as_raw_handle() as HANDLE;
                let ok = AssignProcessToJobObject(self.handle, proc_handle);
                if ok == 0 {
                    return Err(format!(
                        "AssignProcessToJobObject failed for PID {}",
                        child.id()
                    ));
                }
                Ok(())
            }
        }
    }

    impl Drop for JobObject {
        fn drop(&mut self) {
            if !self.handle.is_null() {
                unsafe {
                    CloseHandle(self.handle);
                }
                self.handle = null_mut();
            }
        }
    }
}

#[cfg(not(windows))]
mod platform {
    use std::process::Child;

    pub struct JobObject;

    impl JobObject {
        pub fn new() -> Result<Self, String> {
            Ok(Self)
        }

        pub fn assign(&self, _child: &Child) -> Result<(), String> {
            Ok(())
        }
    }
}

pub use platform::JobObject;

/// Helper to assign an optional job object without failing service launch if
/// the host environment already placed OpenSolen in a restricted nested job.
pub fn try_assign(job: Option<&JobObject>, child: &Child) -> Result<(), String> {
    if let Some(j) = job {
        j.assign(child)
    } else {
        Ok(())
    }
}
