//! Only processes started by this runtime are signalled or reaped.
use anyhow::{Context, Result};
use std::{
    path::Path,
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};
/// The running engine binary, for starting its own helper processes.
/// On Linux `/proc/self/exe` stays valid when a package upgrade replaces
/// the installed file, which would make `current_exe()` end in " (deleted)".
pub fn own_executable() -> std::io::Result<std::path::PathBuf> {
    #[cfg(target_os = "linux")]
    {
        let path = std::path::PathBuf::from("/proc/self/exe");
        if path.exists() {
            return Ok(path);
        }
    }
    std::env::current_exe()
}
#[cfg(windows)]
pub const CREATE_NO_WINDOW: u32 = 0x0800_0000;
pub struct OwnedProcess {
    child: Child,
    #[cfg(windows)]
    job: std::os::windows::io::OwnedHandle,
    pub title: String,
    /// Signal that asks the program to close: SIGTERM, or SIGINT for programs
    /// that close their JACK client only on SIGINT (zita bridges).
    #[cfg(unix)]
    stop_signal: i32,
    /// Asks the program to close, where there are no signals.
    #[cfg(windows)]
    ask_to_stop: Option<Box<dyn Fn() -> Result<()> + Send>>,
}
/// Time a program has to close after being asked. Carla's own shutdown takes
/// up to four seconds.
#[cfg(windows)]
const STOP_SECONDS: u64 = 6;
impl OwnedProcess {
    pub fn spawn(command: &mut Command, title: &str, log: &Path) -> Result<Self> {
        Self::spawn_with(command, title, log, None)
    }
    /// Like `spawn`, but every standard output line goes first to `lines`,
    /// on a reader thread; only the lines it returns true for reach the log.
    pub fn spawn_reading(
        command: &mut Command,
        title: &str,
        log: &Path,
        lines: impl FnMut(&str) -> bool + Send + 'static,
    ) -> Result<Self> {
        Self::spawn_with(command, title, log, Some(Box::new(lines)))
    }
    #[allow(clippy::type_complexity)]
    fn spawn_with(
        command: &mut Command,
        title: &str,
        log: &Path,
        lines: Option<Box<dyn FnMut(&str) -> bool + Send>>,
    ) -> Result<Self> {
        let output = std::fs::OpenOptions::new()
            .append(true)
            .create(true)
            .open(log)?;
        let stdout = if lines.is_some() {
            Stdio::piped()
        } else {
            output.try_clone()?.into()
        };
        let mut copy = output.try_clone()?;
        command.stdin(Stdio::null()).stdout(stdout).stderr(output);
        #[cfg(unix)]
        {
            use std::os::unix::process::CommandExt;
            command.process_group(0);
        }
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            command.creation_flags(CREATE_NO_WINDOW);
        }
        let mut child = command
            .spawn()
            .with_context(|| format!("Cannot start {title}"))?;
        if let (Some(mut lines), Some(stdout)) = (lines, child.stdout.take()) {
            std::thread::spawn(move || {
                use std::io::{BufRead, Write};
                for line in std::io::BufReader::new(stdout)
                    .lines()
                    .map_while(Result::ok)
                {
                    if lines(&line) {
                        let _ = writeln!(copy, "{line}");
                    }
                }
            });
        }
        #[cfg(windows)]
        let (child, job) = {
            let mut child = child;
            match process_job(&child) {
                Ok(job) => (child, job),
                Err(error) => {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(error).with_context(|| format!("Cannot supervise {title}"));
                }
            }
        };
        Ok(Self {
            child,
            #[cfg(windows)]
            job,
            title: title.into(),
            #[cfg(unix)]
            stop_signal: libc::SIGTERM,
            #[cfg(windows)]
            ask_to_stop: None,
        })
    }
    /// On Windows `ask` closes the program before it is ended by force: a JACK
    /// client killed inside the graph leaves the server waiting for it, and the
    /// next client that closes hangs. Elsewhere the stop signal does the same.
    #[cfg_attr(unix, allow(unused_mut, unused_variables))]
    pub fn asked_to_stop(mut self, ask: impl Fn() -> Result<()> + Send + 'static) -> Self {
        #[cfg(windows)]
        {
            self.ask_to_stop = Some(Box::new(ask));
        }
        self
    }
    /// Closes the process with SIGINT. zita-a2j/j2a leave JACK without closing
    /// their client on SIGTERM, and JACK stalls 213 ms (an audible pop).
    #[cfg_attr(windows, allow(unused_mut))]
    pub fn interrupt_to_stop(mut self) -> Self {
        #[cfg(unix)]
        {
            self.stop_signal = libc::SIGINT;
        }
        self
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
    #[cfg(unix)]
    pub fn terminate(&mut self) -> Result<()> {
        if !self.alive() {
            return Ok(());
        }
        let pid = self.child.id() as i32;
        unsafe {
            libc::kill(-pid, self.stop_signal);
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
    #[cfg(windows)]
    pub fn terminate(&mut self) -> Result<()> {
        use std::os::windows::io::AsRawHandle;
        use windows_sys::Win32::System::JobObjects::TerminateJobObject;
        if let Some(ask) = &self.ask_to_stop
            && matches!(self.child.try_wait(), Ok(None))
            && ask().is_ok()
        {
            let deadline = Instant::now() + Duration::from_secs(STOP_SECONDS);
            while self.alive() && Instant::now() < deadline {
                std::thread::sleep(Duration::from_millis(10));
            }
        }
        if self.child.try_wait()?.is_none() {
            if unsafe { TerminateJobObject(self.job.as_raw_handle(), 1) } == 0 {
                return Err(std::io::Error::last_os_error().into());
            }
            self.child.wait()?;
        }
        Ok(())
    }
}
#[cfg(windows)]
fn process_job(child: &Child) -> std::io::Result<std::os::windows::io::OwnedHandle> {
    use std::{
        os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
        ptr::null,
    };
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
        JOBOBJECT_EXTENDED_LIMIT_INFORMATION, JobObjectExtendedLimitInformation,
        SetInformationJobObject,
    };
    let handle = unsafe { CreateJobObjectW(null(), null()) };
    if handle.is_null() {
        return Err(std::io::Error::last_os_error());
    }
    let job = unsafe { OwnedHandle::from_raw_handle(handle) };
    let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
    limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
    if unsafe {
        SetInformationJobObject(
            handle,
            JobObjectExtendedLimitInformation,
            std::ptr::from_ref(&limits).cast(),
            std::mem::size_of_val(&limits) as u32,
        ) == 0
            || AssignProcessToJobObject(handle, child.as_raw_handle()) == 0
    } {
        return Err(std::io::Error::last_os_error());
    }
    Ok(job)
}
impl Drop for OwnedProcess {
    fn drop(&mut self) {
        let _ = self.terminate();
    }
}
pub fn program(name: &str) -> bool {
    let file = if cfg!(windows) && !name.ends_with(".exe") {
        format!("{name}.exe")
    } else {
        name.into()
    };
    std::env::var_os("PATH")
        .is_some_and(|p| std::env::split_paths(&p).any(|p| p.join(&file).is_file()))
}
