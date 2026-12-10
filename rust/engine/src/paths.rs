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
#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct EffectConfig {
    #[serde(default)]
    pub default_device: String,
    #[serde(default)]
    pub available_only: bool,
    pub devices: BTreeMap<String, Profile>,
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
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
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
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct Preferences {
    pub device: String,
    pub direct_input: Vec<String>,
    pub direct_output: Vec<String>,
    pub direct_outputs: Vec<Vec<String>>,
    pub monitor_enabled: bool,
    pub bypassed_sources: Vec<String>,
    pub output_levels: Vec<Value>,
    pub output_channel_swaps: Vec<Vec<String>>,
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
            monitor_enabled: true,
            bypassed_sources: vec![],
            output_levels: vec![],
            output_channel_swaps: vec![],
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
        let home = std::env::var_os("HOME")
            .map(PathBuf::from)
            .context("HOME is not set")?;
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
            .unwrap_or_else(|| home.join(".config"));
        let app = std::env::var("FX_KIT_APP").unwrap_or_else(|_| "tlzoom-kit".into());
        ensure!(app == "tlzoom-kit", "Unsupported application ID");
        let root = root
            .or_else(|| std::env::var_os("FX_KIT_ROOT").map(PathBuf::from))
            .unwrap_or_else(|| {
                std::env::var_os("XDG_DATA_HOME")
                    .map(PathBuf::from)
                    .unwrap_or_else(|| home.join(".local/share"))
                    .join("fx-kit-rust")
                    .join(&app)
                    .join("kit")
            });
        let runtime = runtime.unwrap_or_else(|| {
            std::env::var_os("XDG_RUNTIME_DIR")
                .map(PathBuf::from)
                .unwrap_or_else(|| {
                    PathBuf::from(format!("/run/user/{}", unsafe { libc::getuid() }))
                })
                .join("fx-kit-rust")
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
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&runtime, fs::Permissions::from_mode(0o700))?;
        Ok(Self {
            resources,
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
            "looper_post_fx",
            "direct_pre_monitor",
            "jack_probe",
            "clock_transport",
            "pedal_input",
            "midi_transport",
            "desktop_editors",
        ] {
            if let Some(v) = seed.get(key) {
                data[key] = v.clone();
            }
        }
        let config: FullConfig = serde_json::from_value(data.clone())?;
        config.loops.validate()?;
        ensure!(config.channels == 2, "Stereo loops are required");
        atomic_json(&target, &data)?;
        Ok(config)
    }
    pub fn device_file(&self) -> PathBuf {
        std::env::var_os("FX_KIT_DEVICE_SETTINGS")
            .map(PathBuf::from)
            .unwrap_or_else(|| self.config_home.join("fx-kit-rust/device.json"))
    }
    pub fn preferences(&self) -> Preferences {
        fs::read(self.device_file())
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or_default()
    }
    pub fn save_preferences(&self, p: &Preferences) -> Result<()> {
        atomic_json(&self.device_file(), p)
    }
    pub fn drum_file(&self) -> PathBuf {
        self.config_home
            .join("fx-kit-rust")
            .join(&self.app)
            .join("drums.json")
    }
    pub fn drum_settings(&self) -> DrumSettings {
        fs::read(self.drum_file())
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or_else(|| DrumSettings {
                tempo: 100,
                bars: 4,
                intro: 0,
                fills: 0,
                quantized: false,
                stop_fade_seconds: 2.,
                db: -18.,
                kit: "black_pearl".into(),
                pattern: "rock-pocket".into(),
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
