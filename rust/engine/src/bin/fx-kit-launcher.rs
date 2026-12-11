#![cfg_attr(windows, windows_subsystem = "windows")]

#[cfg(windows)]
mod windows {
    use std::ffi::OsString;
    use std::io;
    use std::os::windows::{ffi::OsStringExt, process::CommandExt};
    use std::path::PathBuf;
    use std::process::Command;
    use windows_sys::Win32::{
        System::{SystemInformation::GetSystemDirectoryW, Threading::CREATE_NO_WINDOW},
        UI::WindowsAndMessaging::{MB_ICONERROR, MessageBoxW},
    };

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
        let (script, options): (_, &[&str]) = match args.as_slice() {
            [] => ("launch.ps1", &[]),
            [arg] if arg == "--configure-audio" => ("launch.ps1", &["-ConfigureAudio"]),
            [arg] if arg == "--install-tonelib" => ("install-tonelib.ps1", &[]),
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
        Ok(status.code().unwrap_or(1))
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
