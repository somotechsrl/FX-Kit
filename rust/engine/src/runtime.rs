//! Runtime entry modes and dependency checks.
use crate::{
    drums::Library,
    paths::Paths,
    processes::{OwnedProcess, program},
};
use anyhow::{Context, Result, ensure};
use std::{
    process::Command,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    time::Duration,
};
pub fn stop_flag() -> Result<Arc<AtomicBool>> {
    let stop = Arc::new(AtomicBool::new(false));
    #[cfg(unix)]
    for signal in [signal_hook::consts::SIGTERM, signal_hook::consts::SIGINT] {
        signal_hook::flag::register(signal, stop.clone())?;
    }
    #[cfg(windows)]
    {
        let flag = stop.clone();
        ctrlc::set_handler(move || flag.store(true, Ordering::Release))?;
    }
    Ok(stop)
}
/// Whether a JACK server answers. Safe to call while one is starting.
pub fn jack_probe() -> bool {
    #[cfg(windows)]
    if !server_listens() {
        return false;
    }
    jack::Client::new("FXKit_Probe", jack::ClientOptions::NO_START_SERVER).is_ok()
}
/// The Windows server creates one pipe instance and must be the first to connect
/// to it; a client arriving before makes it give up. It creates the second
/// instance once started, and one always listens beside its own connection.
/// Listing the pipes counts the instances (as file size) without connecting.
#[cfg(windows)]
fn server_listens() -> bool {
    let server = std::env::var("JACK_DEFAULT_SERVER")
        .ok()
        .filter(|name| !name.is_empty())
        .unwrap_or_else(|| "default".into());
    pipe_instances(&format!("server_jack_{server}_0")) >= 2
}
#[cfg(windows)]
fn pipe_instances(name: &str) -> u64 {
    std::fs::read_dir(r"\\.\pipe\")
        .into_iter()
        .flatten()
        .flatten()
        .find(|pipe| pipe.file_name() == name)
        .and_then(|pipe| pipe.metadata().ok())
        .map_or(0, |pipe| pipe.len())
}
/// Starts the shared desktop JACK server through jackdbus when it is not
/// running (e.g. after it was stopped while the engine was off), with the
/// standard settings the JACK tools keep there (QjackCtl in D-Bus mode saves
/// its preset to jackdbus); an open QjackCtl also runs its post-startup
/// scripts. Shared by the launcher (`jack-start`) and the engine power button.
/// Returns once JACK answers.
#[cfg(unix)]
pub fn start_shared_jack() -> Result<()> {
    if jack_probe() {
        return Ok(());
    }
    let output = Command::new("gdbus")
        .args([
            "call",
            "--session",
            "--dest",
            "org.jackaudio.service",
            "--object-path",
            "/org/jackaudio/Controller",
            "--method",
            "org.jackaudio.JackControl.StartServer",
            "--timeout",
            "10",
        ])
        .output()
        .context("gdbus non disponibile per avviare JACK")?;
    ensure!(
        output.status.success(),
        "Avvio di JACK tramite jackdbus non riuscito: {}",
        String::from_utf8_lossy(&output.stderr).trim()
    );
    for _ in 0..50 {
        if jack_probe() {
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(200));
    }
    anyhow::bail!("JACK avviato tramite jackdbus ma non risponde: controlla QjackCtl")
}
/// The Windows default devices JACK opens: the input with its channel count,
/// the output, and the output's own sample rate (a card such as the Zoom
/// G Series works only at 44.1 kHz and refuses any other rate).
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct WindowsDefaults {
    pub input: Option<(String, u32)>,
    pub output: Option<String>,
    pub rate: Option<u32>,
}
/// Reads the default devices from `jackd -d portaudio -l`: one block per
/// device ("-------- device #N ---"), marked "[ Default Windows WASAPI Input ]"
/// (preferred) or "[ Default Input ]", and the same for the output.
#[cfg_attr(not(windows), allow(dead_code))]
pub fn portaudio_defaults(list: &str) -> WindowsDefaults {
    let blocks = list
        .split("-------- device #")
        .skip(1)
        .map(|block| {
            let field = |name: &str| {
                block.lines().find_map(|line| {
                    let (key, value) = line.split_once('=')?;
                    (key.trim() == name).then(|| value.trim().to_owned())
                })
            };
            (
                block,
                field("Name"),
                field("Max inputs").and_then(|n| n.parse::<u32>().ok()),
                field("Default sample rate")
                    .and_then(|r| r.parse::<f64>().ok())
                    .filter(|r| *r >= 8000.)
                    .map(|r| r.round() as u32),
            )
        })
        .collect::<Vec<_>>();
    let find = |direction: &str| {
        [
            format!("[ Default Windows WASAPI {direction} ]"),
            format!("[ Default {direction} ]"),
        ]
        .iter()
        .find_map(|heading| {
            blocks.iter().find(|(block, name, ..)| {
                block.contains(heading.as_str()) && name.as_ref().is_some_and(|n| !n.is_empty())
            })
        })
        .cloned()
    };
    let output = find("Output");
    WindowsDefaults {
        input: find("Input").and_then(|(_, name, inputs, _)| {
            let inputs = inputs.filter(|n| *n > 0)?.min(8);
            Some((name?, inputs))
        }),
        rate: output.as_ref().and_then(|(.., rate)| *rate),
        output: output.and_then(|(_, name, ..)| name),
    }
}
#[cfg(windows)]
fn windows_defaults(jack_dir: &std::path::Path) -> Result<WindowsDefaults> {
    use std::os::windows::process::CommandExt;
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    // JACK's device-list mode prints the endpoints before exiting. Under its
    // own server name: with the default name it stops at "server already
    // active" while FX-Kit's JACK runs, and the watcher would see nothing.
    let devices = Command::new(jack_dir.join("jackd.exe"))
        .args(["-n", "fxkit-devices", "-d", "portaudio", "-l"])
        .current_dir(jack_dir)
        .creation_flags(CREATE_NO_WINDOW)
        .output()?;
    let mut list = String::from_utf8_lossy(&devices.stdout).into_owned();
    list += &String::from_utf8_lossy(&devices.stderr);
    Ok(portaudio_defaults(&list))
}
/// Starts JACK in duplex on the Windows default input and output; without a
/// default input, or when the duplex stream cannot open, on the output only.
/// The flag is true when a default input existed but could not be opened.
#[cfg(windows)]
pub fn windows_jack(paths: &Paths) -> Result<(Option<OwnedProcess>, WindowsDefaults, bool)> {
    if jack_probe() {
        return Ok((None, WindowsDefaults::default(), false));
    }
    let jack_dir = paths.resources.join("jack");
    let defaults = windows_defaults(&jack_dir)?;
    let playback = defaults
        .output
        .clone()
        .context("Uscita audio predefinita di Windows non disponibile")?;
    let mut attempts = vec![];
    if let Some((capture, channels)) = &defaults.input {
        attempts.push(Some((capture.clone(), *channels)));
    }
    attempts.push(None);
    // The output card's own rate: the input must accept it too, otherwise
    // the duplex attempt fails and JACK starts on the output only.
    let rate = defaults.rate.unwrap_or(48000);
    let mut last = None;
    for input in attempts {
        let missing_input = input.is_none() && defaults.input.is_some();
        match start_windows_jack(paths, &jack_dir, &playback, input, rate) {
            Ok(process) => return Ok((Some(process), defaults, missing_input)),
            Err(e) => last = Some(e),
        }
    }
    Err(last.unwrap_or_else(|| anyhow::anyhow!("JACK non avviato")))
}
#[cfg(windows)]
fn start_windows_jack(
    paths: &Paths,
    jack_dir: &std::path::Path,
    playback: &str,
    input: Option<(String, u32)>,
    rate: u32,
) -> Result<OwnedProcess> {
    let mut command = Command::new(paths.resources.join("bin/bash.exe"));
    command.current_dir(jack_dir).args([
        "--noprofile",
        "--norc",
        "./jack-start.sh",
        "-S",
        "-d",
        "portaudio",
        "-r",
        &rate.to_string(),
        "-p",
        "512",
    ]);
    match &input {
        Some((capture, channels)) => {
            command.args(["-i", &channels.to_string(), "-C", capture]);
        }
        None => {
            command.args(["-i", "0"]);
        }
    }
    command.args(["-o", "2", "-P", playback]);
    let mut process = OwnedProcess::spawn(&mut command, "JACK", &paths.root.join("log/jack.log"))?;
    let deadline = std::time::Instant::now() + Duration::from_secs(20);
    while std::time::Instant::now() < deadline {
        process
            .check()
            .context("Avvio JACK non riuscito: consulta il log audio")?;
        if jack_probe() {
            return Ok(process);
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    let _ = process.terminate();
    anyhow::bail!("JACK non risponde: consulta log/jack.log oppure configura l’audio con QjackCtl")
}
#[cfg(windows)]
pub const EXTERNAL_JACK_STALLED: &str = "Driver audio JACK fermo: riavvia il server JACK esterno";
/// The Windows JACK server, restarted by the engine when its audio driver stops.
#[cfg(windows)]
pub struct WindowsJack {
    paths: Paths,
    process: Option<OwnedProcess>,
    /// Defaults JACK was started with, and the latest read by the watcher.
    started: WindowsDefaults,
    latest: Arc<std::sync::Mutex<Option<WindowsDefaults>>>,
    /// The default input could not be opened: a card just plugged in is often
    /// not ready yet, so the duplex start is retried a few times.
    missing_input: bool,
    retries: u8,
}
/// Duplex attempts after the first one when the default input does not open.
#[cfg(windows)]
const INPUT_RETRIES: u8 = 3;
#[cfg(windows)]
impl WindowsJack {
    pub fn start(paths: &Paths) -> Result<Self> {
        let (process, started, missing_input) = windows_jack(paths)?;
        let latest = Arc::new(std::sync::Mutex::new(None));
        // Reads the defaults every 5 s off the engine thread: the device list
        // takes a moment. The thread ends with the engine.
        let watcher = Arc::downgrade(&latest);
        let jack_dir = paths.resources.join("jack");
        std::thread::spawn(move || {
            loop {
                std::thread::sleep(Duration::from_secs(5));
                let Ok(defaults) = windows_defaults(&jack_dir) else {
                    continue;
                };
                let Some(latest) = watcher.upgrade() else {
                    break;
                };
                if let Ok(mut latest) = latest.lock() {
                    *latest = Some(defaults);
                }
            }
        });
        Ok(Self {
            paths: paths.clone(),
            process,
            started,
            latest,
            missing_input,
            retries: 0,
        })
    }
    /// Stops the server started by FX-Kit; a server started by the user is left running.
    pub fn terminate(&mut self) -> Result<()> {
        let mut process = self.process.take().context(EXTERNAL_JACK_STALLED)?;
        process.terminate()
    }
    pub fn launch(&mut self) -> Result<()> {
        let (process, started, missing_input) = windows_jack(&self.paths)?;
        self.retries = if missing_input && self.missing_input && started == self.started {
            self.retries.saturating_add(1)
        } else {
            0
        };
        self.process = process;
        self.started = started;
        self.missing_input = missing_input;
        if let Ok(mut latest) = self.latest.lock() {
            *latest = None;
        }
        Ok(())
    }
    /// True when FX-Kit owns the server and the Windows default input or output
    /// changed since it started (a card plugged in or chosen in Windows), or
    /// the default input did not open and a retry is still due.
    pub fn defaults_changed(&self) -> bool {
        let retry = self.missing_input && self.retries < INPUT_RETRIES;
        self.process.is_some()
            && self
                .latest
                .lock()
                .ok()
                .and_then(|l| l.clone())
                .is_some_and(|latest| latest.output.is_some() && (latest != self.started || retry))
    }
}
pub fn jack_server() -> Result<()> {
    ensure!(!jack_probe(), "JACK è già attivo");
    let runtime = std::env::var_os("XDG_RUNTIME_DIR")
        .map(std::path::PathBuf::from)
        .context("Directory runtime mancante")?
        .join("fx-kit");
    std::fs::create_dir_all(&runtime)?;
    let mut command = Command::new("jackd");
    command.args(["--no-realtime", "-d", "dummy", "-r", "48000", "-p", "256"]);
    let mut process = OwnedProcess::spawn(&mut command, "JACK", &runtime.join("jack.log"))?;
    let marker = runtime.join("jack-dummy");
    std::fs::write(&marker, b"FX-Kit owned dummy server\n")?;
    let stop = stop_flag()?;
    while !stop.load(Ordering::Acquire) && process.alive() {
        std::thread::sleep(Duration::from_millis(100));
    }
    let _ = std::fs::remove_file(marker);
    process.terminate()
}
pub fn self_test(paths: &Paths) -> Result<()> {
    let config_file = paths.resources.join("apps/tlzoom-kit/config/kit.json");
    let config: crate::paths::FullConfig = serde_json::from_slice(&std::fs::read(config_file)?)?;
    config.loops.validate()?;
    let library = Library::read(&paths.drum_assets())?;
    ensure!(!library.patterns.is_empty(), "Libreria batteria assente");
    let programs = if cfg!(windows) {
        &["sooperlooper", "jackd"][..]
    } else {
        &["sooperlooper", "jackd", "zita-a2j", "zita-j2a"][..]
    };
    for name in programs {
        ensure!(program(name), "Dipendenza mancante: {name}");
    }
    let libraries = if cfg!(windows) {
        &["libjack64.dll"][..]
    } else {
        &["libjack.so.0", "libasound.so.2", "libgstreamer-1.0.so.0"][..]
    };
    for name in libraries {
        unsafe {
            libloading::Library::new(name)?;
        }
    }
    #[cfg(windows)]
    for (relative, argument) in [
        ("bin/bash.exe", "--version"),
        ("jack/jackd.exe", "--version"),
    ] {
        let output = Command::new(paths.resources.join(relative))
            .arg(argument)
            .output()?;
        ensure!(
            output.status.success(),
            "Impossibile avviare {relative}: {}",
            output.status
        );
    }
    #[cfg(unix)]
    {
        ensure!(
            paths.resources.join("runtime/loopback-bind.so").is_file(),
            "Binding loopback mancante"
        );
        crate::bridges::self_test()?;
    }
    println!(
        "FX-Kit Rust: configurazione, protocolli, libreria batteria e dipendenze audio verificati; nessun dispositivo audio o MIDI aperto."
    );
    Ok(())
}

pub struct HeadlessOptions {
    pub input: Option<String>,
    pub output: Option<String>,
    pub output_kind: String,
    pub channels: u32,
    pub input_rate: u32,
    pub buffer: u32,
    pub periods: u32,
    pub realtime: bool,
}
#[cfg(unix)]
pub fn headless(options: HeadlessOptions) -> Result<()> {
    ensure!(
        [1, 2].contains(&options.channels)
            && [64, 128, 256, 512, 1024].contains(&options.buffer)
            && [2, 3].contains(&options.periods),
        "Parametri audio non validi"
    );
    let root = std::env::var_os("FX_KIT_ASOUND_ROOT")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| "/proc/asound".into());
    let pcm = std::fs::read_to_string(root.join("pcm")).unwrap_or_default();
    let regex = regex::Regex::new(r"^\s*([0-9]+)-([0-9]+):\s*(.*)")?;
    let mut outputs = Vec::new();
    for line in pcm.lines() {
        let Some(row) = regex.captures(line) else {
            continue;
        };
        let card = row[1].parse::<u32>()?;
        let num = row[2].parse::<u32>()?;
        let Ok(id) = std::fs::read_to_string(root.join(format!("card{card}/id"))) else {
            continue;
        };
        let hardware = std::fs::canonicalize(format!("/sys/class/sound/card{card}/device")).ok();
        let usb = hardware.as_ref().is_some_and(|p| {
            p.ancestors().any(|a| {
                std::fs::canonicalize(a.join("subsystem"))
                    .is_ok_and(|s| s.file_name().is_some_and(|n| n == "usb"))
            })
        });
        let hdmi = format!("{id} {}", &row[3]).to_lowercase().contains("hdmi");
        if row[3].contains("playback ")
            && match options.output_kind.as_str() {
                "all" => true,
                "usb" => usb,
                "hdmi" => hdmi,
                _ => false,
            }
        {
            outputs.push(format!("hw:CARD={},DEV={num}", id.trim()));
        }
    }
    let output = options
        .output
        .or_else(|| (outputs.len() == 1).then(|| outputs[0].clone()))
        .with_context(|| {
            format!(
                "Specifica --output: uscite ALSA rilevate: {}",
                outputs.join(", ")
            )
        })?;
    let runtime = std::env::var_os("XDG_RUNTIME_DIR")
        .map(std::path::PathBuf::from)
        .context("Directory runtime mancante")?
        .join("fx-kit");
    std::fs::create_dir_all(&runtime)?;
    let lock = std::fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(runtime.join("headless.lock"))?;
    lock.try_lock()?;
    let server = "fx-kit-headless";
    let mut command = Command::new("jackd");
    if options.realtime {
        command.args(["-R", "--realtime-priority=70"]);
    } else {
        command.arg("--no-realtime");
    }
    command.args([
        "-n",
        server,
        "-d",
        "alsa",
        "-P",
        &output,
        "-r",
        "48000",
        "-p",
        &options.buffer.to_string(),
        "-n",
        &options.periods.to_string(),
        "-o",
        "2",
    ]);
    // Duplex capture on the same clock is explicit. Other USB devices use independent zita bridges.
    let duplex = options.input.as_deref() == Some(output.as_str()) && options.input_rate == 48000;
    if duplex {
        command.args(["-C", &output, "-i", &options.channels.to_string()]);
    }
    let mut jack = OwnedProcess::spawn(
        &mut command,
        "JACK ALSA",
        &runtime.join("headless-jack.log"),
    )?;
    let deadline = std::time::Instant::now() + Duration::from_secs(12);
    loop {
        ensure!(
            jack.alive(),
            "JACK ALSA non avviato: consulta headless-jack.log"
        );
        if Command::new("jack_lsp")
            .env("JACK_DEFAULT_SERVER", server)
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .status()
            .is_ok_and(|s| s.success())
        {
            break;
        }
        ensure!(
            std::time::Instant::now() < deadline,
            "JACK ALSA non disponibile"
        );
        std::thread::sleep(Duration::from_millis(100));
    }
    let mut command = Command::new(crate::processes::own_executable()?);
    command
        .args(std::env::args_os().skip(1))
        .arg("--audio-child")
        .env("JACK_DEFAULT_SERVER", server)
        .env("JACK_NO_START_SERVER", "1")
        .env("FX_KIT_HEADLESS", "1")
        .env("FX_KIT_NAMESPACE", "fx-kit")
        .env("FX_KIT_INPUT_CHANNELS", options.channels.to_string())
        .env("FX_KIT_INPUT_RATE", options.input_rate.to_string())
        .env("FX_KIT_AUDIO_OUTPUT", &output)
        .env("DISPLAY", "")
        .env("WAYLAND_DISPLAY", "");
    if let Some(input) = options.input {
        command.env("FX_KIT_AUDIO_INPUT", input);
    }
    if duplex {
        command.env("FX_KIT_DUPLEX_CAPTURE", "1");
    }
    let mut engine = OwnedProcess::spawn(
        &mut command,
        "FX-Kit headless",
        &runtime.join("headless-engine.log"),
    )?;
    let stop = stop_flag()?;
    while !stop.load(Ordering::Acquire) && engine.alive() && jack.alive() {
        std::thread::sleep(Duration::from_millis(100));
    }
    let failed = !stop.load(Ordering::Acquire)
        && (engine.exit_success() == Some(false) || jack.exit_success().is_some());
    engine.terminate()?;
    jack.terminate()?;
    ensure!(
        !failed,
        "Motore headless arrestato in modo inatteso: consulta i log audio"
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn portaudio_defaults_prefer_wasapi_and_read_channels() {
        let list = "\
******** Devices list, 3 detected ********
-------- device #0 ------------------------------------------------
[ Default Input ]
[ Default Output ]
Name                        = MME::Microsoft Sound Mapper
Max inputs                  = 2
Max outputs                 = 2
-------- device #1 ------------------------------------------------
[ Default Windows WASAPI Input ]
Name                        = Windows WASAPI::Microfono (UMC404HD 192k)
Max inputs                  = 4
Max outputs                 = 0
-------- device #2 ------------------------------------------------
[ Default Windows WASAPI Output ]
Name                        = Windows WASAPI::Altoparlanti (Realtek)
Max inputs                  = 0
Max outputs                 = 2
Default sample rate         = 44100.00
";
        let defaults = portaudio_defaults(list);
        assert_eq!(
            defaults.input,
            Some(("Windows WASAPI::Microfono (UMC404HD 192k)".into(), 4))
        );
        assert_eq!(
            defaults.output.as_deref(),
            Some("Windows WASAPI::Altoparlanti (Realtek)")
        );
        assert_eq!(defaults.rate, Some(44100));
        // Same device default in both directions, without WASAPI.
        let shared = "-------- device #0 ---\n[ Default Input ]\n[ Default Output ]\nName = MME::Mapper\nMax inputs = 0\n";
        let defaults = portaudio_defaults(shared);
        assert_eq!(defaults.input, None);
        assert_eq!(defaults.output.as_deref(), Some("MME::Mapper"));
        assert_eq!(defaults.rate, None);
    }
}
