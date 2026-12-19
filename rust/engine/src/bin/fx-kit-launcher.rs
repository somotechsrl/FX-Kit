#![cfg_attr(windows, windows_subsystem = "windows")]

#[cfg(windows)]
mod windows {
    use std::ffi::OsString;
    use std::io;
    use std::os::windows::{ffi::OsStringExt, process::CommandExt};
    use std::path::{Path, PathBuf};
    use std::process::Command;
    use std::time::{Duration, Instant};
    use windows_sys::Win32::{
        Foundation::{HWND, LPARAM, PROPERTYKEY},
        System::{
            Com::{COINIT_APARTMENTTHREADED, CoInitializeEx, CoTaskMemFree},
            SystemInformation::GetSystemDirectoryW,
            Threading::CREATE_NO_WINDOW,
        },
        UI::{
            Shell::PropertiesSystem::SHGetPropertyStoreForWindow,
            WindowsAndMessaging::{
                EnumWindows, GetClassNameW, GetWindowTextW, IsWindowVisible, MB_ICONERROR,
                MessageBoxW,
            },
        },
    };
    use windows_sys::core::{BOOL, GUID, HRESULT};

    fn powershell() -> io::Result<PathBuf> {
        let mut path = vec![0; 32768];
        let length = unsafe { GetSystemDirectoryW(path.as_mut_ptr(), path.len() as u32) } as usize;
        if length == 0 {
            return Err(io::Error::last_os_error());
        }
        if length >= path.len() {
            return Err(io::Error::other("Percorso di sistema troppo lungo"));
        }
        Ok(PathBuf::from(OsString::from_wide(&path[..length]))
            .join(r"WindowsPowerShell\v1.0\powershell.exe"))
    }

    pub fn run() -> io::Result<i32> {
        let args: Vec<_> = std::env::args_os().skip(1).collect();
        let (script, options, opens_app): (_, &[&str], _) = match args.as_slice() {
            [] => ("launch.ps1", &[], true),
            [arg] if arg == "--configure-audio" => ("launch.ps1", &["-ConfigureAudio"], false),
            [arg] if arg == "--install-tonelib" => ("install-tonelib.ps1", &[], false),
            _ => return Err(io::Error::other("Opzione di avvio non valida")),
        };
        let executable = std::env::current_exe()?;
        let root = executable
            .parent()
            .ok_or_else(|| io::Error::other("Cartella di installazione non disponibile"))?;
        let status = Command::new(powershell()?)
            .current_dir(root)
            .creation_flags(CREATE_NO_WINDOW)
            .args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"])
            .arg(root.join(script))
            .args(options)
            .status()?;
        let code = status.code().unwrap_or(1);
        if code == 0 && opens_app {
            taskbar::follow(&executable);
        }
        Ok(code)
    }

    /// FX-Kit opens in an Edge app window, which the taskbar would group
    /// under Edge. Giving its windows FX-Kit's own AppUserModelID, with
    /// this launcher as the relaunch command and icon, makes the taskbar
    /// show and pin them as FX-Kit.
    mod taskbar {
        use super::*;

        const APP_ID: &str = "Somotech.FXKit";
        /// The page title, and the title of detached panels.
        const TITLE: &str = "FX-Kit Web";
        const PANEL_SUFFIX: &str = " · FX-Kit";
        const IID_IPROPERTYSTORE: GUID = GUID::from_u128(0x886d8eeb_8cf2_4446_8d02_cdba1dbdcf99);
        const APP_USER_MODEL: GUID = GUID::from_u128(0x9f4c2855_9f79_4b39_a8d0_e1d42de1d5f3);
        const RELAUNCH_COMMAND: u32 = 2;
        const RELAUNCH_ICON: u32 = 3;
        const RELAUNCH_NAME: u32 = 4;
        const ID: u32 = 5;
        const VT_LPWSTR: u16 = 31;

        #[repr(C)]
        struct PropVariant {
            vt: u16,
            reserved: [u16; 3],
            value: *mut u16,
            padding: usize,
        }

        #[repr(C)]
        struct StoreVtbl {
            query_interface: usize,
            add_ref: usize,
            release: unsafe extern "system" fn(*mut Store) -> u32,
            get_count: usize,
            get_at: usize,
            get_value: unsafe extern "system" fn(
                *mut Store,
                *const PROPERTYKEY,
                *mut PropVariant,
            ) -> HRESULT,
            set_value: unsafe extern "system" fn(
                *mut Store,
                *const PROPERTYKEY,
                *const PropVariant,
            ) -> HRESULT,
            commit: unsafe extern "system" fn(*mut Store) -> HRESULT,
        }

        #[repr(C)]
        struct Store {
            vtbl: *const StoreVtbl,
        }

        fn key(pid: u32) -> PROPERTYKEY {
            PROPERTYKEY {
                fmtid: APP_USER_MODEL,
                pid,
            }
        }

        fn wide(text: &str) -> Vec<u16> {
            text.encode_utf16().chain([0]).collect()
        }

        fn is_fx_kit(window: HWND) -> bool {
            if unsafe { IsWindowVisible(window) } == 0 {
                return false;
            }
            let mut class = [0u16; 64];
            let length = unsafe { GetClassNameW(window, class.as_mut_ptr(), class.len() as i32) };
            if String::from_utf16_lossy(&class[..length.max(0) as usize]) != "Chrome_WidgetWin_1" {
                return false;
            }
            let mut title = [0u16; 512];
            let length = unsafe { GetWindowTextW(window, title.as_mut_ptr(), title.len() as i32) };
            let title = String::from_utf16_lossy(&title[..length.max(0) as usize]);
            title == TITLE || title.ends_with(PANEL_SUFFIX)
        }

        unsafe extern "system" fn collect(window: HWND, found: LPARAM) -> BOOL {
            if is_fx_kit(window) {
                unsafe { (*(found as *mut Vec<HWND>)).push(window) };
            }
            1
        }

        fn windows() -> Vec<HWND> {
            let mut found: Vec<HWND> = vec![];
            unsafe { EnumWindows(Some(collect), &mut found as *mut Vec<HWND> as LPARAM) };
            found
        }

        /// Sets the FX-Kit identity on `window` unless it already has it.
        fn tag(window: HWND, executable: &Path) {
            let mut store: *mut Store = std::ptr::null_mut();
            let result = unsafe {
                SHGetPropertyStoreForWindow(
                    window,
                    &IID_IPROPERTYSTORE,
                    &mut store as *mut *mut Store as *mut _,
                )
            };
            if result < 0 || store.is_null() {
                return;
            }
            let vtbl = unsafe { &*(*store).vtbl };
            let mut current = PropVariant {
                vt: 0,
                reserved: [0; 3],
                value: std::ptr::null_mut(),
                padding: 0,
            };
            let tagged = unsafe { (vtbl.get_value)(store, &key(ID), &mut current) } >= 0
                && current.vt == VT_LPWSTR
                && !current.value.is_null()
                && {
                    let length = (0..)
                        .take_while(|&i| unsafe { *current.value.add(i) } != 0)
                        .count();
                    String::from_utf16_lossy(unsafe {
                        std::slice::from_raw_parts(current.value, length)
                    }) == APP_ID
                };
            if current.vt == VT_LPWSTR && !current.value.is_null() {
                unsafe { CoTaskMemFree(current.value as *const _) };
            }
            if !tagged {
                let launcher = executable.display().to_string();
                // The relaunch properties count only with the ID, set last.
                for (pid, value) in [
                    (RELAUNCH_COMMAND, format!("\"{launcher}\"")),
                    (RELAUNCH_ICON, format!("{launcher},0")),
                    (RELAUNCH_NAME, "FX-Kit".to_string()),
                    (ID, APP_ID.to_string()),
                ] {
                    let mut text = wide(&value);
                    let variant = PropVariant {
                        vt: VT_LPWSTR,
                        reserved: [0; 3],
                        value: text.as_mut_ptr(),
                        padding: 0,
                    };
                    unsafe { (vtbl.set_value)(store, &key(pid), &variant) };
                }
                unsafe { (vtbl.commit)(store) };
            }
            unsafe { (vtbl.release)(store) };
        }

        /// Tags the FX-Kit windows as they appear, including detached
        /// panels, and returns once none has been open for a while (a page
        /// reload briefly changes the title).
        pub fn follow(executable: &Path) {
            unsafe { CoInitializeEx(std::ptr::null(), COINIT_APARTMENTTHREADED as u32) };
            let (mut last, mut seen) = (Instant::now(), false);
            loop {
                let open = windows();
                for &window in &open {
                    tag(window, executable);
                }
                if !open.is_empty() {
                    (last, seen) = (Instant::now(), true);
                }
                let wait = if seen { 10 } else { 30 };
                if last.elapsed() > Duration::from_secs(wait) {
                    return;
                }
                std::thread::sleep(Duration::from_millis(if seen { 1000 } else { 200 }));
            }
        }
    }

    pub fn show_error(error: &io::Error) {
        let title: Vec<_> = "FX-Kit".encode_utf16().chain([0]).collect();
        let message: Vec<_> = format!("Avvio non riuscito. {error}")
            .encode_utf16()
            .chain([0])
            .collect();
        unsafe {
            MessageBoxW(
                std::ptr::null_mut(),
                message.as_ptr(),
                title.as_ptr(),
                MB_ICONERROR,
            );
        }
    }
}

#[cfg(windows)]
fn main() {
    match windows::run() {
        Ok(code) => std::process::exit(code),
        Err(error) => {
            windows::show_error(&error);
            std::process::exit(1);
        }
    }
}

#[cfg(not(windows))]
fn main() {
    eprintln!("Il lanciatore richiede Windows.");
    std::process::exit(1);
}
