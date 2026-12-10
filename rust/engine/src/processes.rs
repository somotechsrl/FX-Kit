//! Only processes started by this runtime are signalled or reaped.
use anyhow::{Context, Result};
use std::{
    path::Path,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};
pub struct OwnedProcess {
    child: Child,
    pub title: String,
}
impl OwnedProcess {
    pub fn spawn(command: &mut Command, title: &str, log: &Path) -> Result<Self> {
        let output = std::fs::OpenOptions::new()
            .append(true)
            .create(true)
            .open(log)?;
        command
            .stdin(Stdio::null())
            .stdout(output.try_clone()?)
            .stderr(output);
        use std::os::unix::process::CommandExt;
        command.process_group(0);
        let child = command
            .spawn()
            .with_context(|| format!("Cannot start {title}"))?;
        Ok(Self {
            child,
            title: title.into(),
        })
    }
    pub fn exit_success(&mut self) -> Option<bool> {
        self.child.try_wait().ok().flatten().map(|s| s.success())
    }
    pub fn id(&self) -> u32 {
        self.child.id()
    }
    pub fn check(&mut self) -> Result<()> {
        if let Some(status) = self.child.try_wait()? {
            anyhow::bail!("{} si è arrestato ({status})", self.title);
        }
        Ok(())
    }
    pub fn alive(&mut self) -> bool {
        matches!(self.child.try_wait(), Ok(None))
    }
    pub fn terminate(&mut self) -> Result<()> {
        if !self.alive() {
            return Ok(());
        }
        let pid = self.child.id() as i32;
        unsafe {
            libc::kill(-pid, libc::SIGTERM);
        }
        let deadline = Instant::now() + Duration::from_secs(3);
        while self.alive() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(10));
        }
        if self.alive() {
            unsafe {
                libc::kill(-pid, libc::SIGKILL);
            }
            self.child.wait()?;
        }
        Ok(())
    }
}
impl Drop for OwnedProcess {
    fn drop(&mut self) {
        let _ = self.terminate();
    }
}
pub fn program(name: &str) -> bool {
    std::env::var_os("PATH")
        .is_some_and(|p| std::env::split_paths(&p).any(|p| p.join(name).is_file()))
}
