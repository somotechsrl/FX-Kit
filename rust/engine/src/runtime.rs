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
/// Whether a JACK server answers. Safe to call while one is starting, and with
/// lost clients still open: another process asks then.
pub fn jack_probe() -> bool {
    #[cfg(windows)]
    if !server_listens() {
        return false;
    }
    if crate::jack_audio::clients_lost() {
        return probe_apart();
    }
    crate::jack_audio::open_client("FXKit_Probe", jack::ClientOptions::NO_START_SERVER).is_ok()
}
fn probe_apart() -> bool {
    use std::process::Stdio;
    let Ok(program) = crate::processes::own_executable() else {
        return false;
    };
    let mut command = Command::new(program);
    command.arg("jack-probe").stdin(Stdio::null());
    command.stdout(Stdio::null()).stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(crate::processes::CREATE_NO_WINDOW);
    }
    command.status().is_ok_and(|status| status.success())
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
#[cfg(target_os = "linux")]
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
/// The devices JACK opens: the input with its channel count, the
/// output, and the output's own sample rate (a card such as the Zoom G Series
/// works only at 44.1 kHz and refuses any other rate).
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct JackDevices {
    pub input: Option<(String, u32)>,
    pub output: Option<String>,
    pub rate: Option<u32>,
}
/// The cards chosen in FX-Kit; `None` follows the system default.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct CardChoice {
    pub input: Option<String>,
    pub output: Option<String>,
}
/// A device of `jackd -d portaudio -l`, or of CoreAudio on macOS.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AudioDevice {
    pub name: String,
    pub(crate) inputs: u32,
    pub(crate) outputs: u32,
    pub rate: Option<u32>,
    /// "[ Default Windows WASAPI Input ]", "[ Default Output ]"…
    pub(crate) headings: Vec<String>,
}
const WASAPI: &str = "Windows WASAPI::";
pub(crate) const CORE_AUDIO: &str = "CoreAudio::";
impl AudioDevice {
    fn channels(&self, input: bool) -> u32 {
        if input { self.inputs } else { self.outputs }
    }
    /// The name without the number Windows puts before a card moved to
    /// another USB port: "Line (2- UMC404HD)" is still "Line (UMC404HD)".
    fn key(name: &str) -> String {
        let Some((endpoint, card)) = name.split_once(" (") else {
            return name.into();
        };
        let card = card
            .split_once("- ")
            .filter(|(n, _)| !n.is_empty() && n.bytes().all(|b| b.is_ascii_digit()))
            .map_or(card, |(_, card)| card);
        format!("{endpoint} ({card}")
    }
    /// Card and endpoint: "Windows WASAPI::Line (2- UMC404HD)" is "UMC404HD" and "Line".
    fn parts(name: &str) -> (String, Option<String>) {
        if let Some(card) = name.strip_prefix(CORE_AUDIO) {
            return (card.into(), None);
        }
        let key = Self::key(name);
        let short = key.split_once("::").map_or(key.as_str(), |(_, n)| n);
        match short.split_once(" (") {
            Some((endpoint, card)) => (
                card.strip_suffix(')').unwrap_or(card).into(),
                Some(endpoint.into()),
            ),
            None => (short.into(), None),
        }
    }
    pub fn card(name: &str) -> String {
        Self::parts(name).0
    }
    pub fn label(name: &str) -> String {
        match Self::parts(name) {
            (card, Some(endpoint)) => format!("{card} · {endpoint}"),
            (card, None) => card,
        }
    }
}
/// Reads the device list: one block per device ("-------- device #N ---").
#[cfg_attr(target_os = "linux", allow(dead_code))]
pub fn portaudio_devices(list: &str) -> Vec<AudioDevice> {
    list.split("-------- device #")
        .skip(1)
        .filter_map(|block| {
            let field = |name: &str| {
                block.lines().find_map(|line| {
                    let (key, value) = line.split_once('=')?;
                    (key.trim() == name).then(|| value.trim().to_owned())
                })
            };
            let count = |name| field(name).and_then(|n| n.parse().ok()).unwrap_or(0);
            Some(AudioDevice {
                name: field("Name").filter(|n| !n.is_empty())?,
                inputs: count("Max inputs"),
                outputs: count("Max outputs"),
                rate: field("Default sample rate")
                    .and_then(|r| r.parse::<f64>().ok())
                    .filter(|r| *r >= 8000.)
                    .map(|r| r.round() as u32),
                headings: block
                    .lines()
                    .map(str::trim)
                    .filter(|l| l.starts_with("[ Default "))
                    .map(str::to_owned)
                    .collect(),
            })
        })
        .collect()
}
/// The devices offered in FX-Kit: those of the interface JACK
/// uses (WASAPI or CoreAudio).
#[cfg_attr(target_os = "linux", allow(dead_code))]
pub fn offered(devices: &[AudioDevice], input: bool) -> Vec<&AudioDevice> {
    devices
        .iter()
        .filter(|d| {
            [WASAPI, CORE_AUDIO]
                .iter()
                .any(|api| d.name.starts_with(api))
                && d.channels(input) > 0
        })
        .collect()
}
/// The chosen card among the connected ones, even if Windows renumbered it.
fn connected<'a>(devices: &'a [AudioDevice], name: &str, input: bool) -> Option<&'a AudioDevice> {
    let offered = offered(devices, input);
    offered
        .iter()
        .find(|d| d.name == name)
        .or_else(|| {
            offered
                .iter()
                .find(|d| AudioDevice::key(&d.name) == AudioDevice::key(name))
        })
        .copied()
}
/// The device to open: the chosen one, or the Windows default (WASAPI
/// preferred) without a choice or while the chosen card is not connected.
fn pick<'a>(
    devices: &'a [AudioDevice],
    chosen: Option<&str>,
    input: bool,
) -> Option<&'a AudioDevice> {
    if let Some(chosen) = chosen {
        let same = connected(devices, chosen, input);
        if same.is_some() {
            return same;
        }
    }
    let direction = if input { "Input" } else { "Output" };
    [
        format!("[ Default Windows WASAPI {direction} ]"),
        format!("[ Default {direction} ]"),
    ]
    .iter()
    .find_map(|heading| devices.iter().find(|d| d.headings.contains(heading)))
}
#[cfg_attr(target_os = "linux", allow(dead_code))]
pub fn resolve(devices: &[AudioDevice], choice: &CardChoice) -> JackDevices {
    let output = pick(devices, choice.output.as_deref(), false);
    JackDevices {
        input: pick(devices, choice.input.as_deref(), true)
            .filter(|d| d.inputs > 0)
            .map(|d| (d.name.clone(), d.inputs.min(8))),
        output: output.map(|d| d.name.clone()),
        rate: output.and_then(|d| d.rate),
    }
}
/// JACK opens both cards at one rate, and WASAPI accepts only the one set in
/// Windows: refuses a choice whose input would stay closed.
#[cfg_attr(target_os = "linux", allow(dead_code))]
pub fn check_choice(devices: &[AudioDevice], choice: &CardChoice) -> Result<()> {
    if *choice == CardChoice::default() {
        return Ok(());
    }
    let rate = |chosen: &Option<String>, input| {
        pick(devices, chosen.as_deref(), input).and_then(|d| d.rate)
    };
    if let (Some(input), Some(output)) = (rate(&choice.input, true), rate(&choice.output, false)) {
        ensure!(
            input == output,
            "Le due schede hanno frequenze diverse · {input} Hz / {output} Hz · scegline altre o uniforma la frequenza nelle impostazioni audio di Windows"
        );
    }
    Ok(())
}
#[cfg(not(target_os = "linux"))]
fn list_devices(jack_dir: &std::path::Path) -> Result<Vec<AudioDevice>> {
    #[cfg(target_os = "macos")]
    {
        let _ = jack_dir;
        Ok(crate::coreaudio::devices()
            .into_iter()
            .map(|(_, device)| device)
            .collect())
    }
    #[cfg(windows)]
    portaudio_list(jack_dir)
}
/// The server on the CoreAudio devices, addressed by their stable identifier.
/// With two cards the driver joins them in an aggregate device.
#[cfg(target_os = "macos")]
fn jack_command(
    paths: &Paths,
    _: &std::path::Path,
    playback: &str,
    input: Option<(String, u32)>,
    rate: u32,
) -> Result<Command> {
    let devices = crate::coreaudio::devices();
    let uid = |name: &str| {
        devices
            .iter()
            .find(|(_, d)| d.name == name)
            .map(|(uid, _)| uid.clone())
            .with_context(|| format!("Scheda audio non collegata: {}", AudioDevice::card(name)))
    };
    // Synchronous: measured without overloads, unlike the asynchronous mode.
    let mut command = Command::new(paths.resources.join("bin/jackd"));
    command.args([
        "-S",
        "-d",
        "coreaudio",
        "-r",
        &rate.to_string(),
        "-p",
        "256",
    ]);
    match &input {
        Some((capture, channels)) => {
            command.args(["-i", &channels.to_string(), "-C", &uid(capture)?]);
        }
        None => {
            command.args(["-i", "0"]);
        }
    }
    command.args(["-o", "2", "-P", &uid(playback)?]);
    Ok(command)
}
#[cfg(windows)]
fn jack_command(
    paths: &Paths,
    jack_dir: &std::path::Path,
    playback: &str,
    input: Option<(String, u32)>,
    rate: u32,
) -> Result<Command> {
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
    Ok(command)
}
#[cfg(windows)]
fn portaudio_list(jack_dir: &std::path::Path) -> Result<Vec<AudioDevice>> {
    use std::os::windows::process::CommandExt;
    // JACK's device-list mode prints the endpoints before exiting. Under its
    // own server name: with the default name it stops at "server already
    // active" while FX-Kit's JACK runs, and the watcher would see nothing.
    let devices = Command::new(jack_dir.join("jackd.exe"))
        .args(["-n", "fxkit-devices", "-d", "portaudio", "-l"])
        .current_dir(jack_dir)
        .creation_flags(crate::processes::CREATE_NO_WINDOW)
        .output()?;
    let mut list = String::from_utf8_lossy(&devices.stdout).into_owned();
    list += &String::from_utf8_lossy(&devices.stderr);
    Ok(portaudio_devices(&list))
}
/// Starts JACK in duplex on the chosen or default input and output; without an
/// input, or when the duplex stream cannot open, on the output only.
/// The flag is true when an input existed but could not be opened.
#[cfg(not(target_os = "linux"))]
fn managed_jack(
    paths: &Paths,
    defaults: JackDevices,
) -> Result<(Option<OwnedProcess>, JackDevices, bool)> {
    if jack_probe() {
        return Ok((None, JackDevices::default(), false));
    }
    let jack_dir = paths.resources.join("jack");
    let playback = defaults
        .output
        .clone()
        .context("Uscita audio predefinita del sistema non disponibile")?;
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
        match start_jack(paths, &jack_dir, &playback, input, rate) {
            Ok(process) => return Ok((Some(process), defaults, missing_input)),
            Err(e) => last = Some(e),
        }
    }
    Err(last.unwrap_or_else(|| anyhow::anyhow!("JACK non avviato")))
}
#[cfg(not(target_os = "linux"))]
fn start_jack(
    paths: &Paths,
    jack_dir: &std::path::Path,
    playback: &str,
    input: Option<(String, u32)>,
    rate: u32,
) -> Result<OwnedProcess> {
    let mut command = jack_command(paths, jack_dir, playback, input, rate)?;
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
#[cfg(not(target_os = "linux"))]
pub const EXTERNAL_JACK_STALLED: &str = "Driver audio JACK fermo: riavvia il server JACK esterno";
/// The JACK server FX-Kit starts on Windows and macOS, restarted by the engine when its audio driver stops.
#[cfg(not(target_os = "linux"))]
pub struct ManagedJack {
    paths: Paths,
    process: Option<OwnedProcess>,
    choice: CardChoice,
    /// Devices JACK was started with.
    started: JackDevices,
    listing: Arc<std::sync::Mutex<Listing>>,
    /// The listing read by the last launch: only later ones can restart JACK.
    launch_read: u64,
    /// The input could not be opened: a card just plugged in is often not
    /// ready yet, so the duplex start is retried a few times.
    missing_input: bool,
    retries: u8,
}
/// The latest device list, with the number of times it was read.
#[cfg(not(target_os = "linux"))]
#[derive(Default)]
struct Listing {
    reads: u64,
    devices: Vec<AudioDevice>,
}
/// Duplex attempts after the first one when the input does not open.
#[cfg(not(target_os = "linux"))]
const INPUT_RETRIES: u8 = 3;
#[cfg(not(target_os = "linux"))]
impl ManagedJack {
    /// Starts JACK on the chosen cards. A failure is not fatal: the engine
    /// reports it at its own start, and other cards can be chosen in FX-Kit.
    pub fn start(paths: &Paths, choice: CardChoice) -> Self {
        let listing = Arc::new(std::sync::Mutex::new(Listing::default()));
        // Reads the devices every 5 s off the engine thread: the list takes a
        // moment. The thread ends with the engine.
        let watcher = Arc::downgrade(&listing);
        let jack_dir = paths.resources.join("jack");
        std::thread::spawn(move || {
            loop {
                std::thread::sleep(Duration::from_secs(5));
                let Ok(devices) = list_devices(&jack_dir) else {
                    continue;
                };
                let Some(listing) = watcher.upgrade() else {
                    break;
                };
                Self::store(&listing, devices);
            }
        });
        let mut jack = Self {
            paths: paths.clone(),
            process: None,
            choice,
            started: JackDevices::default(),
            listing,
            launch_read: 0,
            missing_input: false,
            retries: 0,
        };
        if let Err(e) = jack.launch() {
            eprintln!("Avvio di JACK non riuscito: {e:#}");
        }
        jack
    }
    fn store(listing: &std::sync::Mutex<Listing>, devices: Vec<AudioDevice>) -> u64 {
        let mut listing = listing.lock().unwrap_or_else(|e| e.into_inner());
        listing.reads += 1;
        listing.devices = devices;
        listing.reads
    }
    fn listing(&self) -> std::sync::MutexGuard<'_, Listing> {
        self.listing.lock().unwrap_or_else(|e| e.into_inner())
    }
    /// Stops the server started by FX-Kit; a server started by the user is left running.
    pub fn terminate(&mut self) -> Result<()> {
        match self.process.take() {
            Some(mut process) => process.terminate(),
            None => {
                ensure!(!jack_probe(), EXTERNAL_JACK_STALLED);
                Ok(())
            }
        }
    }
    pub fn launch(&mut self) -> Result<()> {
        let devices = list_devices(&self.paths.resources.join("jack"))?;
        let wanted = resolve(&devices, &self.choice);
        self.launch_read = Self::store(&self.listing, devices);
        let (process, started, missing_input) = managed_jack(&self.paths, wanted)?;
        self.retries = if missing_input && self.missing_input && started == self.started {
            self.retries.saturating_add(1)
        } else {
            0
        };
        self.process = process;
        self.started = started;
        self.missing_input = missing_input;
        let input = self.started.input.as_ref().filter(|_| !missing_input);
        crate::routing_labels::set_jack_cards(
            input.map(|(name, _)| AudioDevice::card(name)),
            self.started.output.as_deref().map(AudioDevice::card),
        );
        Ok(())
    }
    /// True when FX-Kit owns the server and the devices to open changed since
    /// it started (a card plugged in or chosen in Windows), or the input did
    /// not open and a retry is still due.
    pub fn devices_changed(&self) -> bool {
        let retry = self.missing_input && self.retries < INPUT_RETRIES;
        let listing = self.listing();
        if self.process.is_none() || listing.reads <= self.launch_read {
            return false;
        }
        let latest = resolve(&listing.devices, &self.choice);
        latest.output.is_some() && (latest != self.started || retry)
    }
    /// Checks the cards chosen in FX-Kit before they are used.
    pub fn check(&self, choice: &CardChoice) -> Result<()> {
        ensure!(
            self.process.is_some() || !jack_probe(),
            "JACK è stato avviato fuori da FX-Kit: scegli le schede da lì"
        );
        // CoreAudio changes the rate of the cards by itself.
        if cfg!(target_os = "macos") {
            return Ok(());
        }
        check_choice(&self.listing().devices, choice)
    }
    /// Keeps the choice; true when JACK must restart to use it.
    pub fn choose(&mut self, choice: CardChoice) -> bool {
        self.choice = choice;
        self.process.is_none() || resolve(&self.listing().devices, &self.choice) != self.started
    }
    /// The cards for the interface, with the choice and what JACK opened.
    pub fn snapshot(&self) -> serde_json::Value {
        let listing = self.listing();
        let list = |input| {
            offered(&listing.devices, input)
                .into_iter()
                .map(|d| serde_json::json!({"name": d.name, "label": AudioDevice::label(&d.name), "rate": d.rate}))
                .collect::<Vec<_>>()
        };
        // The offered name of the choice, which can differ in its number.
        let chosen = |choice: &Option<String>, input| {
            choice.as_ref().map(|name| {
                connected(&listing.devices, name, input)
                    .map_or_else(|| name.clone(), |d| d.name.clone())
            })
        };
        serde_json::json!({
            "inputs": list(true),
            "outputs": list(false),
            "input": chosen(&self.choice.input, true),
            "output": chosen(&self.choice.output, false),
        })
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
    let programs = if cfg!(target_os = "linux") {
        &["sooperlooper", "jackd", "zita-a2j", "zita-j2a"][..]
    } else {
        &["sooperlooper", "jackd"][..]
    };
    for name in programs {
        ensure!(program(name), "Dipendenza mancante: {name}");
    }
    let libraries = if cfg!(windows) {
        &["libjack64.dll"][..]
    } else if cfg!(target_os = "macos") {
        &[
            "libjack.0.dylib",
            "libsndfile.1.dylib",
            "libsamplerate.0.dylib",
            // Opened by Carla with this name.
            "libjack.dylib",
        ][..]
    } else {
        &["libjack.so.0", "libasound.so.2", "libgstreamer-1.0.so.0"][..]
    };
    for name in libraries {
        unsafe {
            libloading::Library::new(name)?;
        }
    }
    // A missing library of its own would show only when the effect is chosen.
    #[cfg(target_os = "macos")]
    unsafe {
        libloading::Library::new(paths.resources.join("carla/libcarla_standalone2.dylib"))?;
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
    #[cfg(target_os = "linux")]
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
#[cfg(target_os = "linux")]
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
        let defaults = resolve(&portaudio_devices(list), &CardChoice::default());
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
        let defaults = resolve(&portaudio_devices(shared), &CardChoice::default());
        assert_eq!(defaults.input, None);
        assert_eq!(defaults.output.as_deref(), Some("MME::Mapper"));
        assert_eq!(defaults.rate, None);
    }
    #[test]
    fn chosen_cards_replace_the_defaults_while_connected() {
        let device = |name: &str, inputs: u32, rate: u32, heading: &str| {
            format!(
                "-------- device #1 ---\n{heading}\nName = {name}\nMax inputs = {inputs}\nMax outputs = {}\nDefault sample rate = {rate}.00\n",
                if inputs > 0 { 0 } else { 2 }
            )
        };
        let zoom = device(
            "Windows WASAPI::Speakers (3- ZOOM G Series)",
            0,
            44100,
            "[ Default Windows WASAPI Output ]",
        ) + &device(
            "Windows WASAPI::Microphone (3- ZOOM G Series)",
            2,
            44100,
            "[ Default Windows WASAPI Input ]",
        ) + &device("MME::Line (UMC404HD)", 2, 44100, "");
        let umc = |n: &str| {
            device(
                &format!("Windows WASAPI::Speakers ({n}UMC404HD)"),
                0,
                48000,
                "",
            ) + &device(&format!("Windows WASAPI::Line ({n}UMC404HD)"), 2, 48000, "")
        };
        let choice = CardChoice {
            input: Some("Windows WASAPI::Line (2- UMC404HD)".into()),
            output: Some("Windows WASAPI::Speakers (2- UMC404HD)".into()),
        };
        // Plugged into another USB port, Windows renumbers the card.
        for number in ["2- ", "4- ", ""] {
            let devices = portaudio_devices(&(zoom.clone() + &umc(number)));
            assert_eq!(offered(&devices, true).len(), 2);
            let open = resolve(&devices, &choice);
            assert_eq!(
                open.output,
                Some(format!("Windows WASAPI::Speakers ({number}UMC404HD)"))
            );
            assert_eq!(
                open.input,
                Some((format!("Windows WASAPI::Line ({number}UMC404HD)"), 2))
            );
            assert_eq!(open.rate, Some(48000));
            assert!(check_choice(&devices, &choice).is_ok());
            // Input at 48 kHz with the default output at 44.1 kHz.
            let mixed = CardChoice {
                output: None,
                ..choice.clone()
            };
            assert!(check_choice(&devices, &mixed).is_err());
            assert!(check_choice(&devices, &CardChoice::default()).is_ok());
        }
        // Unplugged: the Windows default until it comes back.
        let devices = portaudio_devices(&zoom);
        assert_eq!(
            resolve(&devices, &choice),
            resolve(&devices, &CardChoice::default())
        );
        assert_eq!(
            AudioDevice::label("Windows WASAPI::Line (2- UMC404HD)"),
            "UMC404HD · Line"
        );
        assert_eq!(
            AudioDevice::card("Windows WASAPI::Headset (3- Jabra (BT))"),
            "Jabra (BT)"
        );
    }
}
