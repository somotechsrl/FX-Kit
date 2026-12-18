//! Owned desktop and USB transports; no changes to the desktop audio server.
use crate::{
    jack_audio::Ports,
    paths::{FullConfig, Paths, Profile},
    processes::OwnedProcess,
};
use anyhow::{Context, Result, ensure};
use libloading::Library;
use std::{
    collections::BTreeMap,
    ffi::{CString, c_char, c_void},
    fs,
    path::PathBuf,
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
}
fn discover(profile: Option<&Profile>) -> Vec<Capture> {
    let root = std::env::var_os("FX_KIT_ASOUND_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| "/proc/asound".into());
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
            });
        }
    }
    found
}
pub struct Bridges {
    desktop: BTreeMap<String, Pipeline>,
    driver: String,
    retry: Instant,
    capture: BTreeMap<String, (Capture, String, OwnedProcess)>,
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
    ) -> Result<()> {
        if Instant::now() < self.next {
            return Ok(());
        }
        self.next = Instant::now() + Duration::from_secs(1);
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
            if self.primary.is_none() && candidates.len() == 1 {
                self.primary = Some(candidates[0].device.clone());
            }
            for card in candidates {
                if self.capture.contains_key(&card.device) {
                    continue;
                }
                let taken = self.capture.values().any(|(_, c, _)| c == "FXKit_Device_in");
                let client = if (!headless && !taken) || self.primary.as_ref() == Some(&card.device) {
                    "FXKit_Device_in".into()
                } else {
                    format!(
                        "FXKit_Device_in_{}",
                        card.device
                            .replace(|c: char| !c.is_ascii_alphanumeric(), "_")
                    )
                };
                let mut command = Command::new("zita-a2j");
                command.args([
                    "-d",
                    &card.device,
                    "-r",
                    &card.rate.to_string(),
                    "-p",
                    "256",
                    "-n",
                    "3",
                    "-c",
                    &card.channels.to_string(),
                    "-j",
                    &client,
                ]);
                let process = OwnedProcess::spawn(
                    &mut command,
                    "USB audio",
                    &paths.root.join("log/usb-audio-rust.log"),
                )?;
                self.capture
                    .insert(card.device.clone(), (card, client, process));
            }
            self.inputs=self.capture.values().map(|(card,client,_)|serde_json::json!({"device":card.device,"label":card.device,"client":client,"rate":card.rate,"channels":card.channels,"ports":(1..=card.channels).map(|n|format!("{client}:capture_{n}")).collect::<Vec<_>>()})).collect();
        }
        Ok(())
    }
}

pub fn self_test() -> Result<()> {
    let pipe =
        Pipeline::new("audiotestsrc num-buffers=2 ! audioconvert ! audioresample ! fakesink")?;
    std::thread::sleep(Duration::from_millis(30));
    drop(pipe);
    Ok(())
}
