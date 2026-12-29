//! Explicit resource, application and session paths. User recordings are never replaced.
use anyhow::{Context, Result, ensure};
use fx_kit_core::{api::DrumSettings, config::Config, scenes::atomic_json};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    collections::BTreeMap,
    fs,
    path::{Path, PathBuf},
};
#[derive(Debug, Clone)]
pub struct Paths {
    pub resources: PathBuf,
    pub root: PathBuf,
    /// Root of the whole kit, also where `root` belongs to one input: it holds
    /// what the inputs share, such as the plug-in files.
    pub kit: PathBuf,
    pub runtime: PathBuf,
    pub config_home: PathBuf,
    pub app: String,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct Profile {
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub backend: String,
    #[serde(default)]
    pub external_device: bool,
    #[serde(default)]
    pub native_engine: bool,
    #[serde(default)]
    pub audio_mode: String,
    #[serde(default)]
    pub midi_names: Vec<String>,
    #[serde(default)]
    pub audio_names: Vec<String>,
    #[serde(default)]
    pub exclusive_midi_clients: Vec<String>,
    #[serde(default)]
    pub device_id: u8,
    #[serde(default)]
    pub audio_editor: Value,
    #[serde(default)]
    pub native_editor: Value,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}
impl Profile {
    pub fn patch_selector(&self) -> bool {
        self.extra
            .get("patch_selector")
            .and_then(Value::as_bool)
            .unwrap_or(true)
    }
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct EffectConfig {
    #[serde(default)]
    pub default_device: String,
    #[serde(default)]
    pub available_only: bool,
    /// Devices of earlier versions now replaced by a chain of another device.
    #[serde(default)]
    pub replaced: BTreeMap<String, Replaced>,
    pub devices: BTreeMap<String, Profile>,
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct Replaced {
    pub device: String,
    /// JACK client of the old device on input 1: it also named its sessions.
    pub client: String,
}
impl EffectConfig {
    /// The present name of a device saved by any version.
    pub fn current<'a>(&'a self, device: &'a str) -> &'a str {
        self.replaced
            .get(device)
            .filter(|new| {
                !self.devices.contains_key(device) && self.devices.contains_key(&new.device)
            })
            .map_or(device, |new| &new.device)
    }
}
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct FullConfig {
    #[serde(flatten)]
    pub loops: Config,
    #[serde(default = "rate")]
    pub sample_rate: u32,
    #[serde(default = "buffer")]
    pub buffer_size: u32,
    #[serde(default = "channels")]
    pub channels: u32,
    #[serde(default = "seconds")]
    pub loop_seconds: u32,
    pub effect_control: EffectConfig,
    #[serde(default)]
    pub direct_pre_monitor: bool,
    #[serde(default)]
    pub desktop_editors: Option<bool>,
    #[serde(default)]
    pub clock_transport: String,
    #[serde(default = "pedal")]
    pub pedal_input: bool,
    /// Inputs with their own PRE settings, kept also while switched off:
    /// the number of inputs that can be on together (same on every platform).
    #[serde(default = "pre_channels")]
    pub pre_channels: usize,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}
pub fn namespace() -> String {
    if std::env::var("FX_KIT_NAMESPACE").as_deref() == Ok("fx-kit") {
        "fx-kit".into()
    } else {
        "fx-kit-rust".into()
    }
}
fn rate() -> u32 {
    48000
}
fn buffer() -> u32 {
    256
}
fn channels() -> u32 {
    2
}
fn seconds() -> u32 {
    300
}
fn pedal() -> bool {
    true
}
fn pre_channels() -> usize {
    16
}
/// One input with its own PRE processor. Every
/// active input is mixed into loops and monitor; the selected one receives
/// the controls. An input switched off keeps its settings here.
/// A connection chosen in the Matrice JACK, with its volume in dB.
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct MatrixRoute {
    pub source: String,
    pub target: String,
    pub db: f64,
}
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct Channel {
    /// Empty means the input label.
    pub name: String,
    pub input: Vec<String>,
    pub active: bool,
    pub device: String,
    /// PRE processor switched off: the input passes straight
    /// and the processor stops, remembering `device`. Hardware units and the
    /// bypass have no switch.
    pub pre_off: bool,
    /// Volume after the PRE effects, in dB (-60 silences).
    pub db: f64,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct Preferences {
    /// Channel 1 copies, kept for versions before the input channels.
    pub device: String,
    pub direct_input: Vec<String>,
    pub direct_output: Vec<String>,
    pub direct_outputs: Vec<Vec<String>>,
    pub input_groups: Vec<Vec<String>>,
    pub monitor_enabled: bool,
    /// Volume of the direct PRE monitor, in dB (-60 silences).
    pub monitor_db: f64,
    pub output_selection_set: bool,
    pub input_selection_set: bool,
    pub bypassed_sources: Vec<String>,
    pub output_levels: Vec<Value>,
    pub output_channel_swaps: Vec<Vec<String>>,
    pub channels: Vec<Channel>,
    pub selected_channel: usize,
    /// Connections chosen in the Matrice JACK, restored at every start.
    pub matrix_routes: Vec<MatrixRoute>,
    /// Plug-ins marked by the user, and those added last (newest first).
    pub favourite_plugins: Vec<String>,
    pub recent_plugins: Vec<String>,
    /// Delay of the card that JACK does not report, removed from the loops sent to the DAW.
    pub daw_delay_ms: f64,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}
impl Default for Preferences {
    fn default() -> Self {
        Self {
            device: String::new(),
            direct_input: vec![],
            direct_output: vec![],
            direct_outputs: vec![],
            input_groups: vec![],
            monitor_enabled: true,
            monitor_db: 0.,
            output_selection_set: false,
            input_selection_set: false,
            bypassed_sources: vec![],
            output_levels: vec![],
            output_channel_swaps: vec![],
            channels: vec![],
            selected_channel: 0,
            matrix_routes: vec![],
            favourite_plugins: vec![],
            recent_plugins: vec![],
            daw_delay_ms: 0.,
            extra: BTreeMap::new(),
        }
    }
}
impl Paths {
    pub fn discover(
        resources: Option<PathBuf>,
        root: Option<PathBuf>,
        runtime: Option<PathBuf>,
    ) -> Result<Self> {
        let home = std::env::var_os(if cfg!(windows) {
            "LOCALAPPDATA"
        } else {
            "HOME"
        })
        .map(PathBuf::from)
        .context("Directory utente non disponibile")?;
        // Settings and recordings of the desktop systems with one folder per application.
        let folder = if cfg!(target_os = "macos") {
            Some(home.join("Library/Application Support/FX-Kit"))
        } else if cfg!(windows) {
            Some(home.join("FX-Kit"))
        } else {
            None
        };
        let resources = resources
            .or_else(|| std::env::var_os("FX_KIT_RESOURCE_ROOT").map(PathBuf::from))
            .or_else(|| {
                let exe = std::env::current_exe().ok()?;
                exe.ancestors()
                    .find(|p| p.join("apps.json").is_file())
                    .map(Path::to_owned)
            })
            .unwrap_or_else(|| PathBuf::from("/opt/fx-kit"));
        ensure!(
            resources.join("apps.json").is_file(),
            "FX-Kit resources missing: {}",
            resources.display()
        );
        let config_home = std::env::var_os("XDG_CONFIG_HOME")
            .map(PathBuf::from)
            .unwrap_or_else(|| {
                folder
                    .as_ref()
                    .map_or_else(|| home.join(".config"), |f| f.join("config"))
            });
        let app = std::env::var("FX_KIT_APP").unwrap_or_else(|_| "tlzoom-kit".into());
        ensure!(app == "tlzoom-kit", "Unsupported application ID");
        let root = root
            .or_else(|| std::env::var_os("FX_KIT_ROOT").map(PathBuf::from))
            .unwrap_or_else(|| {
                std::env::var_os("XDG_DATA_HOME")
                    .map(PathBuf::from)
                    .unwrap_or_else(|| {
                        folder
                            .as_ref()
                            .map_or_else(|| home.join(".local/share"), |f| f.join("data"))
                    })
                    .join(namespace())
                    .join(&app)
                    .join("kit")
            });
        let runtime = runtime.unwrap_or_else(|| {
            std::env::var_os("XDG_RUNTIME_DIR")
                .map(PathBuf::from)
                .unwrap_or_else(|| {
                    #[cfg(target_os = "linux")]
                    {
                        PathBuf::from(format!("/run/user/{}", unsafe { libc::getuid() }))
                    }
                    #[cfg(target_os = "macos")]
                    {
                        home.join("Library/Application Support/FX-Kit/run")
                    }
                    #[cfg(windows)]
                    {
                        home.join("fx-kit/run")
                    }
                })
                .join(namespace())
        });
        for folder in [
            &root,
            &runtime,
            &root.join("config"),
            &root.join("state"),
            &root.join("log"),
        ] {
            fs::create_dir_all(folder)?;
        }
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&runtime, fs::Permissions::from_mode(0o700))?;
        }
        Ok(Self {
            resources,
            kit: root.clone(),
            root,
            runtime,
            config_home,
            app,
        })
    }
    pub fn prepare(&self) -> Result<FullConfig> {
        let defaults = self
            .resources
            .join("apps")
            .join(&self.app)
            .join("config/kit.json");
        let target = self.root.join("config/kit.json");
        let seed: Value = serde_json::from_slice(&fs::read(&defaults)?)?;
        let mut data = if target.exists() {
            serde_json::from_slice::<Value>(&fs::read(&target)?)?
        } else {
            seed.clone()
        };
        for key in [
            "instances",
            "looper_columns",
            "primary_client",
            "instance_prefix",
            "stop_drums",
            "ardour_return_only",
            "chocolate_contexts",
            "chocolate_bindings",
            "chocolate_hold_bindings",
            "effect_control",
            "direct_pre_monitor",
            "jack_probe",
            "clock_transport",
            "pedal_input",
            "midi_transport",
            "desktop_editors",
            "pre_channels",
        ] {
            if let Some(v) = seed.get(key) {
                data[key] = v.clone();
            }
        }
        let config: FullConfig = serde_json::from_value(data.clone())?;
        config.loops.validate()?;
        ensure!(config.channels == 2, "Stereo loops are required");
        ensure!(
            (1..=32).contains(&config.pre_channels),
            "Numero di canali d’ingresso non valido"
        );
        atomic_json(&target, &data)?;
        Ok(config)
    }
    #[cfg(target_os = "linux")]
    pub fn bind_locally(&self, command: &mut std::process::Command) -> Result<()> {
        let library = self.resources.join("runtime/loopback-bind.so");
        ensure!(
            library.is_file(),
            "Runtime locale incompleto: prepara le risorse con packaging/prepare.py"
        );
        let mut preload = library.into_os_string();
        if let Some(previous) = std::env::var_os("LD_PRELOAD").filter(|p| !p.is_empty()) {
            preload.push(" ");
            preload.push(previous);
        }
        command.env("LD_PRELOAD", preload);
        Ok(())
    }
    pub fn device_file(&self) -> PathBuf {
        std::env::var_os("FX_KIT_DEVICE_SETTINGS")
            .map(PathBuf::from)
            .unwrap_or_else(|| self.config_home.join(namespace()).join("device.json"))
    }
    pub fn preferences(&self) -> Result<Preferences> {
        Preferences::read(&self.device_file())
    }
    /// Moves the inputs that used a replaced device to the one that took its
    /// place, with their sounds. What was there before stays beside it, in
    /// files named `before-<device>`.
    pub fn convert_replaced(
        &self,
        config: &FullConfig,
        preferences: &mut Preferences,
    ) -> Result<()> {
        let effects = &config.effect_control;
        let mut original = None;
        for index in 0..preferences.channels.len() {
            let old = preferences.channels[index].device.clone();
            let new = effects.current(&old).to_owned();
            if new == old {
                continue;
            }
            if original.is_none() {
                original = Some(fs::read(self.device_file()).unwrap_or_default());
                let copy = self
                    .device_file()
                    .with_extension(format!("before-{old}.json"));
                if !copy.exists() {
                    fs::write(copy, original.as_deref().unwrap_or_default())?;
                }
            }
            let (root, client) = if index == 0 {
                (self.root.clone(), effects.replaced[&old].client.clone())
            } else {
                let number = index + 1;
                (
                    self.root.join("state/pre-fx").join(number.to_string()),
                    format!("FXKit_Rust_Pre_{number}_{old}"),
                )
            };
            let sessions = root.join("state/native-rust/carla");
            for name in ["session.carxp", "session.wet-mix.json"] {
                let (source, target) = (sessions.join(&client).join(name), sessions.join(name));
                if !source.is_file() {
                    continue;
                }
                let (stem, extension) = name.split_once('.').unwrap_or((name, ""));
                let copy = sessions.join(format!("{stem}.before-{old}.{extension}"));
                if target.is_file() && !copy.exists() {
                    fs::copy(&target, copy)?;
                }
                fs::copy(source, target)?;
            }
            preferences.channels[index].device = new;
        }
        if original.is_some() {
            self.save_preferences(preferences)?;
        }
        Ok(())
    }
    pub fn save_preferences(&self, p: &Preferences) -> Result<()> {
        let mut saved = p.clone();
        saved.sync_legacy();
        atomic_json(&self.device_file(), &saved)
    }
    pub fn drum_file(&self) -> PathBuf {
        let base = if namespace() == "fx-kit" {
            self.config_home.clone()
        } else {
            self.config_home.join(namespace())
        };
        base.join(&self.app).join("drums.json")
    }
    pub fn drum_settings(&self) -> Result<DrumSettings> {
        let file = self.drum_file();
        if file.exists() {
            return serde_json::from_slice(&fs::read(&file)?)
                .context("Preferenze batteria non valide: file conservato");
        }
        Ok(DrumSettings {
            tempo: 100,
            bars: 4,
            intro: 0,
            fills: 0,
            quantized: false,
            stop_fade_seconds: 2.,
            db: -18.,
            kit: "black_pearl".into(),
            pattern: "rock-pocket".into(),
            ..DrumSettings::default()
        })
    }
    pub fn drum_assets(&self) -> PathBuf {
        let shared = self.resources.join("data/drums");
        if shared.is_dir() {
            shared
        } else {
            self.resources
                .join("apps")
                .join(&self.app)
                .join("data/drums")
        }
    }
}

impl Preferences {
    /// Gives every configuration exactly `limit` input slots: the first
    /// inherits the single input and device of earlier versions. The
    /// selection always falls on an active input when there is one.
    pub fn normalize(&mut self, limit: usize) {
        if self.channels.is_empty() {
            self.channels.push(Channel {
                name: String::new(),
                input: self.direct_input.clone(),
                device: self.device.clone(),
                active: !(self.input_selection_set && self.direct_input.is_empty()),
                pre_off: false,
                db: 0.,
            });
        }
        self.channels.resize(limit.max(1), Channel::default());
        self.selected_channel = self.selected_channel.min(self.channels.len() - 1);
        if !self.channels[self.selected_channel].active {
            self.selected_channel = self.channels.iter().position(|c| c.active).unwrap_or(0);
        }
        self.sync_legacy();
    }
    fn sync_legacy(&mut self) {
        if let Some(first) = self.channels.first() {
            self.direct_input = first.input.clone();
            self.device = first.device.clone();
        }
    }
    pub fn read(file: &Path) -> Result<Self> {
        if !file.exists() {
            return Ok(Preferences::default());
        }
        let mut data: Value = serde_json::from_slice(&fs::read(file)?)
            .context("Preferenze dispositivo non valide")?;
        let object = data
            .as_object_mut()
            .context("Preferenze dispositivo non valide")?;
        // Older versions store either one pair or a list of pairs in direct_output.
        if let Some(output) = object.get("direct_output").cloned() {
            if output
                .as_array()
                .is_some_and(|a| a.iter().any(Value::is_array))
            {
                object.entry("direct_outputs").or_insert(output);
                object.insert("direct_output".into(), serde_json::json!([]));
            }
            object
                .entry("output_selection_set")
                .or_insert(Value::Bool(true));
        }
        if object.contains_key("direct_input") {
            object
                .entry("input_selection_set")
                .or_insert(Value::Bool(true));
        }
        serde_json::from_value(data)
            .context("Preferenze dispositivo incompatibili: file conservato")
    }
}
