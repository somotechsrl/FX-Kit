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
pub fn jack_probe() -> bool {
    jack::Client::new("FXKit_Probe", jack::ClientOptions::NO_START_SERVER).is_ok()
}
#[cfg(windows)]
pub fn windows_jack(paths: &Paths) -> Result<Option<OwnedProcess>> {
    use std::os::windows::process::CommandExt;

    if jack_probe() {
        return Ok(None);
    }
    const CREATE_NO_WINDOW: u32 = 0x0800_0000;
    let jack_dir = paths.resources.join("jack");
    // JACK's device-list mode prints the endpoints before exiting.
    let devices = Command::new(jack_dir.join("jackd.exe"))
        .args(["-d", "portaudio", "-l"])
        .current_dir(&jack_dir)
        .creation_flags(CREATE_NO_WINDOW)
        .output()?;
    let devices = String::from_utf8_lossy(&devices.stdout);
    let playback = ["[ Default Windows WASAPI Output ]", "[ Default Output ]"]
        .into_iter()
        .find_map(|heading| {
            let (_, details) = devices.split_once(heading)?;
            let (key, device) = details.lines().nth(1)?.split_once('=')?;
            (key.trim() == "Name")
                .then(|| device.trim())
                .filter(|name| !name.is_empty())
        })
        .context("Uscita audio predefinita di Windows non disponibile")?;
    let mut command = Command::new(paths.resources.join("bin/bash.exe"));
    command.current_dir(jack_dir).args([
        "--noprofile",
        "--norc",
        "./jack-start.sh",
        "-S",
        "-d",
        "portaudio",
        "-r",
        "48000",
        "-p",
        "512",
        "-i",
        "0",
        "-o",
        "2",
        "-P",
        playback,
    ]);
    let mut process = OwnedProcess::spawn(&mut command, "JACK", &paths.root.join("log/jack.log"))?;
    let deadline = std::time::Instant::now() + Duration::from_secs(20);
    while std::time::Instant::now() < deadline {
        process
            .check()
            .context("Avvio JACK non riuscito: consulta il log audio")?;
        if jack_probe() {
            return Ok(Some(process));
        }
        std::thread::sleep(Duration::from_millis(100));
    }
    anyhow::bail!("JACK non risponde: consulta log/jack.log oppure configura l’audio con QjackCtl")
}
#[cfg(windows)]
pub const EXTERNAL_JACK_STALLED: &str = "Driver audio JACK fermo: riavvia il server JACK esterno";
/// The Windows JACK server, restarted by the engine when its audio driver stops.
#[cfg(windows)]
pub struct WindowsJack {
    paths: Paths,
    process: Option<OwnedProcess>,
}
#[cfg(windows)]
impl WindowsJack {
    pub fn start(paths: &Paths) -> Result<Self> {
        Ok(Self {
            paths: paths.clone(),
            process: windows_jack(paths)?,
        })
    }
    /// Stops the server started by FX-Kit; a server started by the user is left running.
    pub fn terminate(&mut self) -> Result<()> {
        let mut process = self.process.take().context(EXTERNAL_JACK_STALLED)?;
        process.terminate()
    }
    pub fn launch(&mut self) -> Result<()> {
        self.process = windows_jack(&self.paths)?;
        Ok(())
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
