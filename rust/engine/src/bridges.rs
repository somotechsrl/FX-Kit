//! Owned desktop and USB transports; no changes to the desktop audio server.
use crate::{
    jack_audio::Ports,
    paths::{FullConfig, Paths, Profile},
    processes::OwnedProcess,
};
use anyhow::{Context, Result, ensure};
use libloading::Library;
use std::{
    collections::{BTreeMap, BTreeSet},
    ffi::{CString, c_char, c_void},
    fs,
    path::{Path, PathBuf},
    process::Command,
    time::{Duration, Instant},
};
type Ptr = *mut c_void;
struct Pipeline {
    gst: Library,
    object: Ptr,
    bus: Ptr,
}
impl Pipeline {
    fn new(description: &str) -> Result<Self> {
        // Libraries remain alive until both ref-counted GStreamer objects are released.
        let gst = unsafe { Library::new("libgstreamer-1.0.so.0")? };
        unsafe {
            let init = gst
                .get::<unsafe extern "C" fn(*mut i32, *mut *mut *mut c_char, *mut Ptr) -> i32>(
                    b"gst_init_check\0",
                )?;
            ensure!(
                init(
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                    std::ptr::null_mut()
                ) != 0,
                "GStreamer non disponibile"
            );
            let description = CString::new(description)?;
            let parse = gst.get::<unsafe extern "C" fn(*const c_char, *mut Ptr) -> Ptr>(
                b"gst_parse_launch\0",
            )?;
            let object = parse(description.as_ptr(), std::ptr::null_mut());
            ensure!(!object.is_null(), "Pipeline audio non disponibile");
            let bus =
                gst.get::<unsafe extern "C" fn(Ptr) -> Ptr>(b"gst_element_get_bus\0")?(object);
            let this = Self { gst, object, bus };
            let result = this
                .gst
                .get::<unsafe extern "C" fn(Ptr, i32) -> i32>(b"gst_element_set_state\0")?(
                this.object,
                4,
            );
            ensure!(result != 0, "Ponte audio non avviato");
            Ok(this)
        }
    }
    fn failed(&self) -> bool {
        unsafe {
            let Ok(pop) = self
                .gst
                .get::<unsafe extern "C" fn(Ptr, u32) -> Ptr>(b"gst_bus_pop_filtered\0")
            else {
                return true;
            };
            let message = pop(self.bus, 3); // EOS | ERROR
            if message.is_null() {
                return false;
            }
            if let Ok(unref) = self
                .gst
                .get::<unsafe extern "C" fn(Ptr)>(b"gst_mini_object_unref\0")
            {
                unref(message);
            }
            true
        }
    }
}
impl Drop for Pipeline {
    fn drop(&mut self) {
        unsafe {
            if let Ok(state) = self
                .gst
                .get::<unsafe extern "C" fn(Ptr, i32) -> i32>(b"gst_element_set_state\0")
            {
                state(self.object, 1);
            }
            if let Ok(unref) = self
                .gst
                .get::<unsafe extern "C" fn(Ptr)>(b"gst_object_unref\0")
            {
                if !self.bus.is_null() {
                    unref(self.bus);
                }
                unref(self.object);
            }
        }
    }
}
#[derive(Clone, PartialEq, Eq)]
struct Capture {
    device: String,
    rate: u32,
    channels: u32,
    /// Fixed JACK client name of an automatically detected card.
    client: Option<String>,
}
fn asound_root() -> PathBuf {
    std::env::var_os("FX_KIT_ASOUND_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| "/proc/asound".into())
}
/// One direction of a USB card, or a connected HDMI/DP output, as ALSA describes it.
struct CardStream {
    id: String,
    /// The PCM device number: 0 for USB cards.
    dev: u32,
    /// Physical name shown in Routings: USB product or HDMI monitor.
    label: String,
    capture: bool,
    rates: Vec<u32>,
    channels: u32,
    /// Nobody (JACK, another bridge, an application) has the PCM open.
    free: bool,
}
impl CardStream {
    fn device(&self) -> String {
        format!("hw:CARD={},DEV={}", self.id, self.dev)
    }
    /// Stable JACK client name, from the card and device.
    fn client(&self) -> String {
        // The usual "<card>_in" / "<card>_out" names (as with alsa_in, zita
        // and QjackCtl bridges), so saved selections keep working.
        let mut name = self.id.replace(|c: char| !c.is_ascii_alphanumeric(), "_");
        if self.dev > 0 {
            name += &format!("_{}", self.dev);
        }
        name + if self.capture { "_in" } else { "_out" }
    }
    /// The JACK rate when the card supports it, otherwise its first rate.
    fn rate(&self, preferred: u32) -> u32 {
        if self.rates.contains(&preferred) {
            preferred
        } else {
            self.rates.first().copied().unwrap_or(preferred)
        }
    }
}
/// The monitor name in the ELD of an HDMI/DP output (CEA-861 ELD, version 2).
fn monitor_name(ctl: &alsa::hctl::HCtl, dev: u32) -> Option<String> {
    let elem = ctl.elem_iter().find(|elem| {
        elem.get_id()
            .is_ok_and(|id| id.get_device() == dev && id.get_name().is_ok_and(|name| name == "ELD"))
    })?;
    let value = elem.read().ok()?;
    let eld = value.get_bytes()?;
    let length = usize::from(*eld.get(4)? & 0x1f);
    let name = String::from_utf8_lossy(eld.get(20..20 + length)?)
        .trim()
        .to_owned();
    (!name.is_empty()).then_some(name)
}
/// Labels by client; same names in the same direction (two outputs to the
/// same monitor model) get a number.
fn short_labels(streams: &[CardStream]) -> BTreeMap<String, String> {
    let mut labels = BTreeMap::new();
    for stream in streams {
        let twins = streams
            .iter()
            .filter(|s| s.capture == stream.capture && s.label == stream.label)
            .collect::<Vec<_>>();
        let label = match twins.iter().position(|s| std::ptr::eq(*s, stream)) {
            Some(index) if twins.len() > 1 => format!("{} {}", stream.label, index + 1),
            _ => stream.label.clone(),
        };
        labels.insert(stream.client(), label);
    }
    labels
}
/// HDMI/DP outputs of a card whose jack reports a connected monitor.
fn hdmi_streams(card: &str, id: &str, path: &Path) -> Vec<CardStream> {
    let Ok(ctl) = alsa::hctl::HCtl::new(&format!("hw:{card}"), false) else {
        return vec![];
    };
    if ctl.load().is_err() {
        return vec![];
    }
    let pattern = regex::Regex::new(r"^HDMI/DP,pcm=([0-9]+) Jack$").unwrap();
    ctl.elem_iter()
        .filter_map(|elem| {
            let id_info = elem.get_id().ok()?;
            let dev = pattern
                .captures(id_info.get_name().ok()?)?
                .get(1)?
                .as_str()
                .parse::<u32>()
                .ok()?;
            elem.read().ok()?.get_boolean(0).filter(|on| *on)?;
            let output = fs::read_to_string(path.join(format!("pcm{dev}p/info")))
                .ok()
                .and_then(|info| {
                    info.lines()
                        .find_map(|l| l.strip_prefix("name: ").map(|n| n.trim().to_owned()))
                })
                .unwrap_or_else(|| format!("HDMI {dev}"));
            let label = monitor_name(&ctl, dev).unwrap_or(output);
            let free = fs::read_to_string(path.join(format!("pcm{dev}p/sub0/status")))
                .is_ok_and(|status| status.trim() == "closed");
            Some(CardStream {
                id: id.into(),
                dev,
                label,
                capture: false,
                rates: vec![48000, 44100],
                channels: 2,
                free,
            })
        })
        .collect()
}
/// Every USB audio card in both directions, and the connected HDMI/DP outputs.
fn card_streams(root: &Path) -> Vec<CardStream> {
    let numbers = regex::Regex::new(r"[0-9]+").unwrap();
    let mut found = Vec::new();
    for entry in fs::read_dir(root).into_iter().flatten().flatten() {
        if !entry.file_name().to_string_lossy().starts_with("card") {
            continue;
        }
        let Ok(id) = fs::read_to_string(entry.path().join("id")) else {
            continue;
        };
        let Ok(stream) = fs::read_to_string(entry.path().join("stream0")) else {
            // Not USB: only HDMI/DP outputs with a monitor; the built-in card stays
            // with the desktop audio server.
            let name = entry.file_name().to_string_lossy().into_owned();
            if let Some(card) = name.strip_prefix("card") {
                found.extend(hdmi_streams(card, id.trim(), &entry.path()));
            }
            continue;
        };
        // Short card name from /proc/asound/cards ("8 [TSMEGA ]: USB-Audio - TSMEGA"),
        // else the product in stream0 ("MeloAudio TSMEGA at usb-…").
        let first = stream.lines().next().unwrap_or("");
        let product = crate::routing_labels::card_names(root)
            .remove(id.trim())
            .unwrap_or_else(|| {
                first
                    .split(" at usb-")
                    .next()
                    .unwrap_or(first)
                    .trim()
                    .to_owned()
            });
        for (heading, capture, pcm) in [("Capture:", true, "pcm0c"), ("Playback:", false, "pcm0p")]
        {
            let Some((_, section)) = stream.split_once(heading) else {
                continue;
            };
            let other = if capture { "\nPlayback:" } else { "\nCapture:" };
            let section = section.split(other).next().unwrap_or(section);
            let field = |name: &str| {
                section
                    .lines()
                    .find_map(|l| l.trim().strip_prefix(name).map(str::to_owned))
            };
            let rates = field("Rates:")
                .map(|r| {
                    numbers
                        .find_iter(&r)
                        .filter_map(|n| n.as_str().parse().ok())
                        .collect::<Vec<u32>>()
                })
                .unwrap_or_default();
            let Some(channels) = field("Channels:").and_then(|c| c.trim().parse().ok()) else {
                continue;
            };
            if rates.is_empty() {
                continue;
            }
            let free = fs::read_to_string(entry.path().join(pcm).join("sub0/status"))
                .is_ok_and(|status| status.trim() == "closed");
            found.push(CardStream {
                id: id.trim().into(),
                dev: 0,
                label: product.clone(),
                capture,
                rates,
                channels,
                free,
            });
        }
    }
    found
}
/// A card must stay free this long before FX-Kit opens it, so the desktop JACK
/// setup (QjackCtl scripts, other bridges) keeps priority after a reconnection.
const FREE_DELAY: Duration = Duration::from_secs(5);
/// Extra wait after a bridge stopped by itself, before opening the card again.
const RETRY_DELAY: Duration = Duration::from_secs(25);
fn discover(profile: Option<&Profile>) -> Vec<Capture> {
    let root = asound_root();
    let rates = regex::Regex::new(r"Rates:\s*([0-9]+)").unwrap();
    let counts = regex::Regex::new(r"Channels:\s*([0-9]+)").unwrap();
    let mut found = Vec::new();
    for entry in fs::read_dir(root).into_iter().flatten().flatten() {
        if !entry.file_name().to_string_lossy().starts_with("card") {
            continue;
        }
        let Ok(stream) = fs::read_to_string(entry.path().join("stream0")) else {
            continue;
        };
        if profile.is_some_and(|profile| {
            !profile.audio_names.iter().any(|name| {
                stream
                    .lines()
                    .next()
                    .unwrap_or("")
                    .to_lowercase()
                    .contains(&name.to_lowercase())
            })
        }) {
            continue;
        }
        let Some((_, capture)) = stream.split_once("Capture:") else {
            continue;
        };
        let Some(rate) = rates.captures(capture).and_then(|c| c[1].parse().ok()) else {
            continue;
        };
        let Some(channels) = counts
            .captures(capture)
            .and_then(|c| c[1].parse::<u32>().ok())
        else {
            continue;
        };
        if let Ok(id) = fs::read_to_string(entry.path().join("id")) {
            found.push(Capture {
                device: format!("hw:CARD={},DEV=0", id.trim()),
                rate,
                channels: channels.min(
                    std::env::var("FX_KIT_INPUT_CHANNELS")
                        .ok()
                        .and_then(|v| v.parse().ok())
                        .unwrap_or(2),
                ),
                client: None,
            });
        }
    }
    found
}
pub struct Bridges {
    desktop: BTreeMap<String, Pipeline>,
    driver: String,
    retry: Instant,
    capture: BTreeMap<String, (Capture, String, Bridge)>,
    /// Automatically detected USB outputs, by device.
    playback: BTreeMap<String, (Capture, Bridge)>,
    /// Automatic restarts of each bridge, by device, for their limit.
    restarts: BTreeMap<String, std::collections::VecDeque<Instant>>,
    /// Devices whose automatic restarts are suspended, already reported.
    suspended: BTreeSet<String>,
    /// Messages for the status bar, taken by the engine.
    pub notices: Vec<String>,
    /// a2jmidid started by FX-Kit when nobody else runs it: ALSA MIDI
    /// devices in JACK, and the editors (ToneLib) reaching their pedals.
    a2j: Option<OwnedProcess>,
    a2j_retry: Instant,
    /// Since when each free USB stream has been free, by `device:c|p`.
    free_since: BTreeMap<String, Instant>,
    /// USB and HDMI outputs found free (or already ours), opened on demand.
    detected_outputs: Vec<Capture>,
    /// USB inputs found free (or already ours), opened only while an input uses them.
    detected_inputs: Vec<Capture>,
    pub inputs: Vec<serde_json::Value>,
    pub primary: Option<String>,
    next: Instant,
    enabled: bool,
    usb_enabled: bool,
}
impl Bridges {
    pub fn new(config: &FullConfig, prefs: &crate::paths::Preferences) -> Self {
        Self {
            desktop: BTreeMap::new(),
            driver: String::new(),
            retry: Instant::now(),
            capture: BTreeMap::new(),
            playback: BTreeMap::new(),
            free_since: BTreeMap::new(),
            restarts: BTreeMap::new(),
            suspended: BTreeSet::new(),
            notices: vec![],
            a2j: None,
            a2j_retry: Instant::now(),
            detected_outputs: vec![],
            detected_inputs: vec![],
            inputs: vec![],
            primary: std::env::var("FX_KIT_AUDIO_INPUT")
                .ok()
                .filter(|v| !v.is_empty())
                .or_else(|| {
                    prefs
                        .extra
                        .get("capture_device")
                        .and_then(serde_json::Value::as_str)
                        .map(str::to_owned)
                }),
            next: Instant::now(),
            enabled: config
                .extra
                .get("desktop_audio")
                .and_then(serde_json::Value::as_bool)
                .unwrap_or(true),
            usb_enabled: config
                .extra
                .get("usb_audio")
                .and_then(serde_json::Value::as_bool)
                .unwrap_or(true),
        }
    }
    pub fn tick(
        &mut self,
        paths: &Paths,
        config: &FullConfig,
        profiles: &[&Profile],
        ports: &Ports,
        wanted_outputs: &BTreeSet<String>,
        wanted_inputs: &BTreeSet<String>,
    ) -> Result<()> {
        if Instant::now() < self.next {
            return Ok(());
        }
        self.next = Instant::now() + Duration::from_secs(1);
        self.keep_a2j(paths);
        if self.enabled {
            let runtime = std::env::var_os("XDG_RUNTIME_DIR")
                .map(PathBuf::from)
                .context("Directory runtime mancante")?;
            let driver = if runtime.join("pulse/native").exists() {
                "pulse"
            } else if runtime.join("pipewire-0").exists() {
                "pipewire"
            } else {
                "alsa"
            };
            if self.driver != driver {
                self.desktop.clear();
                self.driver = driver.into();
                self.retry = Instant::now();
            }
            let native = driver == "alsa"
                && ports
                    .iter()
                    .any(|(n, p)| n.starts_with("system:playback_") && p.physical && !p.dummy);
            if !native && Instant::now() >= self.retry {
                for (direction, source, sink) in [
                    (
                        "input",
                        match driver {
                            "pulse" => "pulsesrc",
                            "pipewire" => "pipewiresrc",
                            _ => "alsasrc device=default",
                        },
                        "jackaudiosink connect=none client-name=FXKit_PC_in",
                    ),
                    (
                        "output",
                        "jackaudiosrc connect=none client-name=FXKit_PC_out",
                        match driver {
                            "pulse" => "pulsesink",
                            "pipewire" => "pipewiresink",
                            _ => "alsasink device=default",
                        },
                    ),
                ] {
                    if self.desktop.get(direction).is_some_and(Pipeline::failed) {
                        self.desktop.remove(direction);
                        self.retry = Instant::now() + Duration::from_secs(3);
                        continue;
                    }
                    if !self.desktop.contains_key(direction) {
                        let description = format!(
                            "{source} ! queue ! audioconvert ! audioresample ! audio/x-raw,rate={},channels=2 ! {sink}",
                            config.sample_rate
                        );
                        match Pipeline::new(&description) {
                            Ok(pipe) => {
                                self.desktop.insert(direction.into(), pipe);
                            }
                            Err(e) => {
                                self.retry = Instant::now() + Duration::from_secs(3);
                                return Err(e);
                            }
                        }
                    }
                }
            }
        }
        if self.usb_enabled {
            let headless = std::env::var_os("FX_KIT_HEADLESS").is_some();
            let mut candidates = if headless {
                discover(None)
            } else {
                // One USB device per channel using a USB-audio PRE unit.
                let mut found = profiles
                    .iter()
                    .filter(|p| p.audio_mode == "usb")
                    .map(|p| discover(Some(p)))
                    .filter(|c| c.len() == 1)
                    .flatten()
                    .collect::<Vec<_>>();
                found.dedup_by(|a, b| a.device == b.device);
                found
            };
            // Every other free USB card, in both directions, with a stable name.
            let mut outputs = vec![];
            let mut detected = vec![];
            let mut detected_inputs = vec![];
            if !headless {
                let now = Instant::now();
                // A bridge whose sync wavers restarts at once, within its limits.
                let mut unstable = vec![];
                for (device, (_, client, bridge)) in &self.capture {
                    if let Some(why) = bridge.verdict() {
                        unstable.push((format!("{device}:c"), client.clone(), why));
                    }
                }
                for (device, (card, bridge)) in &self.playback {
                    if let Some(why) = bridge.verdict() {
                        let client = card.client.clone().unwrap_or_default();
                        unstable.push((format!("{device}:p"), client, why));
                    }
                }
                for (key, client, why) in unstable {
                    let (device, direction) = key.rsplit_once(':').unwrap_or((&key, "c"));
                    let history = self.restarts.entry(key.clone()).or_default();
                    if crate::bridge_watch::may_restart(history, now) {
                        history.push_back(now);
                        if direction == "c" {
                            self.capture.remove(device);
                        } else {
                            self.playback.remove(device);
                        }
                        // Reopened as soon as the card is free again.
                        self.free_since.insert(key.clone(), now - FREE_DELAY);
                        self.suspended.remove(&key);
                        eprintln!("Ponte {client}: {why}, riavviato");
                        self.notices
                            .push(format!("Ponte {client}: {why}, riavviato"));
                    } else if self.suspended.insert(key.clone()) {
                        self.notices.push(format!(
                            "Ponte {client}: {why}; riavvii automatici sospesi (già {} in 10 minuti)",
                            crate::bridge_watch::MAX_RESTARTS
                        ));
                    }
                }
                // A bridge that failed (busy USB bus, unsupported format) retries later.
                let mut failed = vec![];
                for (device, (card, _, process)) in &mut self.capture {
                    if card.client.is_some() && !process.alive() {
                        failed.push(format!("{device}:c"));
                    }
                }
                for (device, (_, process)) in &mut self.playback {
                    if !process.alive() {
                        failed.push(format!("{device}:p"));
                    }
                }
                for key in failed {
                    eprintln!("Ponte {key}: chiuso da solo, nuovo tentativo tra poco");
                    self.free_since.insert(key, now + RETRY_DELAY);
                }
                // Forgotten at once, so the retry waits instead of respawning next tick.
                self.capture
                    .retain(|_, (card, _, process)| card.client.is_none() || process.alive());
                self.playback.retain(|_, (_, process)| process.alive());
                let streams = card_streams(&asound_root());
                crate::routing_labels::set_detected(short_labels(&streams));
                self.free_since.retain(|key, _| {
                    streams.iter().any(|s| {
                        s.free
                            && *key
                                == format!("{}:{}", s.device(), if s.capture { "c" } else { "p" })
                    })
                });
                for stream in &streams {
                    let device = stream.device();
                    let key = format!("{device}:{}", if stream.capture { "c" } else { "p" });
                    if stream.free {
                        self.free_since.entry(key.clone()).or_insert(now);
                    }
                    let owned = if stream.capture {
                        self.capture.contains_key(&device)
                    } else {
                        self.playback.contains_key(&device)
                    };
                    let ready = self
                        .free_since
                        .get(&key)
                        .is_some_and(|since| now.duration_since(*since) >= FREE_DELAY);
                    // Every card present is listed in Routings in both
                    // directions, whatever its bridge is doing: the list
                    // changes only when a card is plugged or unplugged.
                    let card = Capture {
                        device,
                        rate: stream.rate(config.sample_rate),
                        channels: stream.channels,
                        client: Some(stream.client()),
                    };
                    let client = card.client.clone().unwrap_or_default();
                    // A bridge opens only while an input or a destination
                    // uses the card, and once the card is free.
                    let open = owned || ready;
                    if !stream.capture {
                        detected.push(card.clone());
                        if open && wanted_outputs.contains(&client) {
                            outputs.push(card);
                        }
                    } else if !found_device(&candidates, &card.device) {
                        detected_inputs.push(card.clone());
                        if open && wanted_inputs.contains(&client) {
                            candidates.push(card);
                        }
                    }
                }
            }
            if let Some(explicit) = std::env::var("FX_KIT_AUDIO_INPUT")
                .ok()
                .filter(|v| !v.is_empty())
            {
                candidates.retain(|c| c.device == explicit);
                if candidates.is_empty() && std::env::var_os("FX_KIT_DUPLEX_CAPTURE").is_none() {
                    candidates.push(Capture {
                        device: explicit,
                        rate: std::env::var("FX_KIT_INPUT_RATE")
                            .ok()
                            .and_then(|v| v.parse().ok())
                            .unwrap_or(48000),
                        channels: std::env::var("FX_KIT_INPUT_CHANNELS")
                            .ok()
                            .and_then(|v| v.parse().ok())
                            .unwrap_or(1),
                        client: None,
                    });
                }
            }
            if std::env::var_os("FX_KIT_DUPLEX_CAPTURE").is_some()
                && let Ok(output) = std::env::var("FX_KIT_AUDIO_OUTPUT")
            {
                candidates.retain(|c| c.device != output);
            }
            self.capture.retain(|device, (card, _, process)| {
                candidates.iter().any(|c| &c.device == device && c == card) && process.alive()
            });
            let profiled = candidates
                .iter()
                .filter(|c| c.client.is_none())
                .collect::<Vec<_>>();
            if self.primary.is_none() && profiled.len() == 1 {
                self.primary = Some(profiled[0].device.clone());
            }
            let mut opened_input = false;
            for card in candidates {
                if self.capture.contains_key(&card.device) {
                    continue;
                }
                // Always the canonical "<card>_in" name, whoever asked for the card.
                let client = card
                    .client
                    .clone()
                    .unwrap_or_else(|| canonical_client(&card.device, true));
                let process = Bridge::spawn("zita-a2j", &card, &client, paths)?;
                self.capture
                    .insert(card.device.clone(), (card, client, process));
                opened_input = true;
            }
            // Inputs first: they share the USB bus bandwidth with the outputs.
            self.detected_outputs = detected;
            self.detected_inputs = detected_inputs;
            self.playback.retain(|device, (card, process)| {
                outputs.iter().any(|c| &c.device == device && c == card) && process.alive()
            });
            for card in outputs.into_iter().filter(|_| !opened_input) {
                if self.playback.contains_key(&card.device) {
                    continue;
                }
                let client = card.client.clone().unwrap_or_default();
                let process = Bridge::spawn("zita-j2a", &card, &client, paths)?;
                self.playback.insert(card.device.clone(), (card, process));
            }
            self.inputs=self.capture.values().map(|(card,client,_)|serde_json::json!({"device":card.device,"label":card.device,"client":client,"rate":card.rate,"channels":card.channels,"ports":(1..=card.channels).map(|n|format!("{client}:capture_{n}")).collect::<Vec<_>>()})).collect();
        }
        Ok(())
    }
}

impl Bridges {
    /// Ports of every detected card, open or not, that Routings and the
    /// inputs can list and select: a bridge opens once its card is chosen,
    /// and its real JACK ports take the place of these (listed_ports keeps
    /// those first).
    pub fn placeholders(&self) -> Ports {
        let mut ports = Ports::new();
        for card in &self.detected_inputs {
            let client = card.client.as_deref().unwrap_or_default();
            for n in 1..=card.channels {
                ports.insert(
                    format!("{client}:capture_{n}"),
                    crate::jack_audio::PortInfo {
                        audio: true,
                        output: true,
                        physical: true,
                        connections: vec![],
                        dummy: false,
                        hidden: false,
                    },
                );
            }
        }
        for card in &self.detected_outputs {
            let client = card.client.as_deref().unwrap_or_default();
            for n in 1..=card.channels {
                ports.insert(
                    format!("{client}:playback_{n}"),
                    crate::jack_audio::PortInfo {
                        audio: true,
                        output: false,
                        physical: true,
                        connections: vec![],
                        dummy: false,
                        hidden: false,
                    },
                );
            }
        }
        ports
    }
}
impl Bridges {
    /// Starts a2jmidid (`-e -u`, hardware ports exported, no unique ids)
    /// unless it already runs, ours or anyone else's; retried every 10 s.
    fn keep_a2j(&mut self, paths: &Paths) {
        if self.a2j.as_mut().is_some_and(OwnedProcess::alive) || Instant::now() < self.a2j_retry {
            return;
        }
        self.a2j = None;
        self.a2j_retry = Instant::now() + Duration::from_secs(10);
        if running("a2jmidid") {
            return;
        }
        match OwnedProcess::spawn(
            Command::new("a2jmidid").args(["-e", "-u"]),
            "a2jmidid",
            &paths.root.join("log/a2jmidid.log"),
        ) {
            Ok(process) => self.a2j = Some(process.interrupt_to_stop()),
            Err(error) => self
                .notices
                .push(format!("a2jmidid non avviato: {error:#}")),
        }
    }
}
/// The canonical JACK client of an ALSA device: "<card>_in"/"<card>_out",
/// with "_<dev>" for devices after 0, as `CardStream::client`.
fn canonical_client(device: &str, capture: bool) -> String {
    let (card, dev) = device
        .strip_prefix("hw:CARD=")
        .or_else(|| device.strip_prefix("hw:"))
        .map(
            |rest| match rest.split_once(",DEV=").or_else(|| rest.split_once(',')) {
                Some((card, dev)) => (card, dev.parse::<u32>().unwrap_or(0)),
                None => (rest, 0),
            },
        )
        .unwrap_or((device, 0));
    let mut name = card.replace(|c: char| !c.is_ascii_alphanumeric(), "_");
    if dev > 0 {
        name += &format!("_{dev}");
    }
    name + if capture { "_in" } else { "_out" }
}
/// Whether a process with this command name runs for any user.
fn running(name: &str) -> bool {
    fs::read_dir("/proc").is_ok_and(|entries| {
        entries.flatten().any(|entry| {
            fs::read_to_string(entry.path().join("comm")).is_ok_and(|comm| comm.trim() == name)
        })
    })
}
/// A running zita bridge and the verdict of its supervision.
struct Bridge {
    process: OwnedProcess,
    verdict: std::sync::Arc<std::sync::Mutex<Option<&'static str>>>,
}
impl Bridge {
    /// Starts `program` (zita-a2j or zita-j2a) on `card` with its `-v` trace
    /// read by a detector: the trace stays out of the log.
    fn spawn(program: &str, card: &Capture, client: &str, paths: &Paths) -> Result<Self> {
        let mut command = bridge_command(program, card, client, line_buffer());
        let verdict = std::sync::Arc::new(std::sync::Mutex::new(None));
        let found = verdict.clone();
        let mut faults = fault_reader(client.to_owned());
        let process = OwnedProcess::spawn_reading(
            &mut command,
            "USB audio",
            &paths.root.join("log/usb-audio-rust.log"),
            move |line| {
                if let Some(why) = faults(line)
                    && let Ok(mut slot) = found.lock()
                {
                    slot.replace(why);
                }
                crate::bridge_watch::telemetry(line).is_none()
            },
        )?
        .interrupt_to_stop();
        Ok(Self { process, verdict })
    }
    fn alive(&mut self) -> bool {
        self.process.alive()
    }
    fn verdict(&self) -> Option<&'static str> {
        self.verdict.lock().ok().and_then(|mut v| v.take())
    }
}
/// Feeds the trace of a bridge to its detector, reporting in the log; returns
/// why the bridge must restart.
fn fault_reader(name: String) -> impl FnMut(&str) -> Option<&'static str> + Send {
    let mut detector = crate::bridge_watch::Detector::new(Instant::now());
    let mut reported = false;
    move |line| {
        let verdict = detector.feed(line, Instant::now());
        if let Some(report) = detector.take_report() {
            eprintln!("Ponte {name}: {report}");
        }
        if let Some(why) = verdict
            && !std::mem::replace(&mut reported, true)
        {
            let (error, peak) = detector.error();
            eprintln!("Ponte {name}: {why}; errore {error:.0} campioni, massimo {peak:.0}");
        }
        verdict
    }
}
/// Runs a bridge started by someone else (a systemd service), given as
/// `zita-a2j -v ...`, with the supervision of FX-Kit's own bridges. Ends with
/// an error when the bridge ends or must restart: the service starts it again.
pub fn watch(command: &[String]) -> Result<()> {
    let (program, options) = command.split_first().context("Comando del ponte mancante")?;
    ensure!(
        options.iter().any(|o| o == "-v"),
        "Il ponte va avviato con -v: senza la traccia non si vedono i difetti"
    );
    let name = options
        .iter()
        .position(|o| o == "-j")
        .and_then(|i| options.get(i + 1))
        .unwrap_or(program);
    let mut child = traced(program, line_buffer())
        .args(options)
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::piped())
        .spawn()
        .with_context(|| format!("Ponte {name} non avviato"))?;
    let mut faults = fault_reader(name.clone());
    let trace = child.stdout.take().context("Traccia del ponte mancante")?;
    let lines = std::io::BufRead::lines(std::io::BufReader::new(trace));
    for line in lines.map_while(Result::ok) {
        if let Some(why) = faults(&line) {
            // The service manager also closes the bridge, with its signal.
            anyhow::bail!("Ponte {name}: {why}, da riavviare");
        }
        if crate::bridge_watch::telemetry(&line).is_none() && !line.trim().is_empty() {
            println!("{line}");
        }
    }
    anyhow::bail!("Ponte {name} chiuso: {}", child.wait()?)
}
/// `stdbuf`, when present: zita prints its trace with stdio, which a pipe
/// buffers by 4 KiB (about two minutes of lines). The detector would get them
/// in bursts, all at the same instant, and never see a fault last 10 seconds.
fn line_buffer() -> Option<PathBuf> {
    ["/usr/bin/stdbuf", "/bin/stdbuf"]
        .into_iter()
        .map(PathBuf::from)
        .find(|p| p.is_file())
}
/// `program` with its output line by line.
fn traced(program: &str, stdbuf: Option<PathBuf>) -> Command {
    // stdbuf execs the program: same pid, so SIGINT still reaches zita.
    match stdbuf {
        Some(stdbuf) => {
            let mut c = Command::new(stdbuf);
            c.args(["-oL", program]);
            c
        }
        None => Command::new(program),
    }
}
fn bridge_command(
    program: &str,
    card: &Capture,
    client: &str,
    stdbuf: Option<PathBuf>,
) -> Command {
    // HDMI/DP outputs (devices after 0) need more room than USB cards.
    let periods = if card.device.ends_with(",DEV=0") {
        "2"
    } else {
        "4"
    };
    let mut command = traced(program, stdbuf);
    command.args(["-v", "-d", &card.device, "-r", &card.rate.to_string()]);
    command.args(["-p", "256", "-n", periods, "-c", &card.channels.to_string()]);
    command.args(["-j", client]);
    command
}
fn found_device(cards: &[Capture], device: &str) -> bool {
    cards.iter().any(|c| c.device == device)
}

pub fn self_test() -> Result<()> {
    let pipe =
        Pipeline::new("audiotestsrc num-buffers=2 ! audioconvert ! audioresample ! fakesink")?;
    std::thread::sleep(Duration::from_millis(30));
    drop(pipe);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::card_streams;
    use std::fs;

    const TSMEGA: &str = "MeloAudio TSMEGA at usb-0000:00:14.0-4, high speed : USB Audio\n\n\
Playback:\n  Status: Stop\n  Interface 1\n    Altset 1\n    Format: S32_LE\n    Channels: 2\n\
    Rates: 44100, 48000, 88200, 96000\n    Implicit Feedback Mode: Yes\n\nCapture:\n  Status: Stop\n  Interface 2\n\
    Altset 1\n    Format: S32_LE\n    Channels: 4\n    Rates: 44100\n";

    #[test]
    fn zita_trace_is_line_buffered_so_the_detector_sees_each_second() {
        let card = super::Capture {
            device: "hw:CARD=U192k,DEV=0".into(),
            rate: 48000,
            channels: 4,
            client: None,
        };
        let command = super::bridge_command(
            "zita-a2j",
            &card,
            "U192k_in",
            Some("/usr/bin/stdbuf".into()),
        );
        assert_eq!(command.get_program(), "/usr/bin/stdbuf");
        let args = command
            .get_args()
            .map(|a| a.to_string_lossy().into_owned())
            .collect::<Vec<_>>();
        assert_eq!(args[..3], ["-oL", "zita-a2j", "-v"]);
        assert!(args.ends_with(&["-j".to_string(), "U192k_in".to_string()]));
        let plain = super::bridge_command("zita-j2a", &card, "x", None);
        assert_eq!(plain.get_program(), "zita-j2a");
    }

    #[test]
    fn usb_cards_are_found_in_both_directions_with_their_state() {
        let root = tempfile::tempdir().unwrap();
        let card = root.path().join("card8");
        fs::create_dir_all(card.join("pcm0c/sub0")).unwrap();
        fs::create_dir_all(card.join("pcm0p/sub0")).unwrap();
        fs::write(card.join("id"), "TSMEGA\n").unwrap();
        fs::write(card.join("stream0"), TSMEGA).unwrap();
        fs::write(card.join("pcm0c/sub0/status"), "closed\n").unwrap();
        fs::write(card.join("pcm0p/sub0/status"), "state: RUNNING\n").unwrap();
        let streams = card_streams(root.path());
        assert_eq!(streams.len(), 2);
        let capture = streams.iter().find(|s| s.capture).unwrap();
        assert!(capture.free);
        assert_eq!(capture.channels, 4);
        assert_eq!(capture.rate(48000), 44100);
        assert_eq!(capture.device(), "hw:CARD=TSMEGA,DEV=0");
        assert_eq!(capture.client(), "TSMEGA_in");
        let playback = streams.iter().find(|s| !s.capture).unwrap();
        assert!(!playback.free);
        assert_eq!(playback.rate(48000), 48000);
        assert_eq!(playback.client(), "TSMEGA_out");
    }
}
