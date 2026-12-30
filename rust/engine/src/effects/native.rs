//! Vendor editors remain independent owned processes. They are never launched through a shell.
use crate::{
    paths::{Paths, Profile},
    processes::OwnedProcess,
};
use anyhow::{Context, Result, ensure};
use std::{path::Path, process::Command};
pub struct Editor {
    process: OwnedProcess,
}
impl Editor {
    pub fn start(paths: &Paths, device: &str, profile: &Profile) -> Result<Self> {
        ensure!(
            !device.is_empty()
                && device
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_'),
            "ID editor non valido"
        );
        let definition = &profile.native_editor;
        let arguments = definition["command"]
            .as_array()
            .context("Editor non disponibile")?;
        let arguments = arguments
            .iter()
            .map(|v| v.as_str().context("Comando editor non valido"))
            .collect::<Result<Vec<_>>>()?;
        let executable = *arguments.first().context("Comando editor vuoto")?;
        let mut command = if profile.backend == "carla" {
            Command::new("carla")
        } else {
            Command::new(executable)
        };
        if profile.backend != "carla" {
            command.args(&arguments[1..]);
        }
        let home = paths.root.join("state/native-rust").join(device);
        migrate_profile(&paths.root.join("state/native").join(device), &home)?;
        let config_home = home.join(".config");
        // Some editors create their own subdirectory but expect the XDG base to exist.
        std::fs::create_dir_all(&config_home)?;
        command
            .env("HOME", &home)
            .env("XDG_CONFIG_HOME", config_home)
            .env("XDG_DATA_HOME", home.join(".local/share"));
        if let Some(environment) = definition["env"].as_object() {
            for (key, value) in environment {
                command.env(key, value.as_str().context("Variabile editor non valida")?);
            }
        }
        let process = OwnedProcess::spawn(&mut command, &profile.label, &home.join("editor.log"))?;
        Ok(Self { process })
    }
    pub fn alive(&mut self) -> bool {
        self.process.alive()
    }
    pub fn present(&mut self) -> Result<()> {
        ensure!(self.alive(), "Editor non attivo");
        let child = self.process.id();
        activate_window(|pid, _| pid == child);
        Ok(())
    }
}
pub(super) fn copy_profile(source: &Path, destination: &Path) -> Result<()> {
    std::fs::create_dir_all(destination)?;
    for entry in std::fs::read_dir(source)? {
        let entry = entry?;
        let file_type = entry.file_type()?;
        if file_type.is_symlink() || entry.file_name() == "AuditionFiles" {
            continue;
        }
        let target = destination.join(entry.file_name());
        if file_type.is_dir() {
            copy_profile(&entry.path(), &target)?;
        } else if file_type.is_file() {
            std::fs::copy(entry.path(), target)?;
        }
    }
    Ok(())
}

/// Copy user-owned processor settings once, preserving the previous runtime's copy.
pub(super) fn migrate_profile(source: &Path, destination: &Path) -> Result<()> {
    if destination.exists() || !source.is_dir() {
        return Ok(());
    }
    let parent = destination
        .parent()
        .context("Percorso profilo non valido")?;
    std::fs::create_dir_all(parent)?;
    let staging = tempfile::tempdir_in(parent)?;
    copy_profile(source, staging.path())?;
    std::fs::rename(staging.path(), destination)?;
    Ok(())
}

fn activate_window(matches: impl Fn(u32, &str) -> bool) -> bool {
    let Ok(output) = Command::new("wmctrl").arg("-lp").output() else {
        return false;
    };
    for line in String::from_utf8_lossy(&output.stdout).lines() {
        let mut fields = line.split_whitespace();
        let Some(id) = fields.next() else { continue };
        let Some(pid) = fields.nth(1).and_then(|v| v.parse().ok()) else {
            continue;
        };
        let title = fields.skip(1).collect::<Vec<_>>().join(" ");
        if matches(pid, &title) {
            return Command::new("wmctrl")
                .args(["-ia", id])
                .status()
                .is_ok_and(|s| s.success());
        }
    }
    false
}

#[cfg(target_os = "linux")]
pub(super) fn present_plugin(name: &str) {
    if std::env::var_os("DISPLAY").is_none() {
        return;
    }
    let title = format!(
        "{} (GUI)",
        name.split_whitespace().collect::<Vec<_>>().join(" ")
    );
    let host = std::process::id();
    // Carla maps new bridge windows asynchronously. Never wait on the engine thread.
    let _ = std::thread::Builder::new()
        .name("plugin-focus".into())
        .spawn(move || {
            for delay in [100, 100, 200, 300, 400] {
                std::thread::sleep(std::time::Duration::from_millis(delay));
                if activate_window(|pid, candidate| {
                    candidate == title
                        && (pid == host
                            || std::fs::read_to_string(format!("/proc/{pid}/status")).is_ok_and(
                                |status| {
                                    status.lines().any(|line| {
                                        line.strip_prefix("PPid:")
                                            .and_then(|v| v.trim().parse().ok())
                                            == Some(host)
                                    })
                                },
                            ))
                }) {
                    break;
                }
            }
        });
}
