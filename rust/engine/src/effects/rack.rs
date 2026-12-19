//! Opt-in POST racks reuse exactly the same controllers and profiles as PRE.
use super::Controller;
use crate::{
    jack_audio::GainStage,
    paths::{FullConfig, Paths, Profile},
};
use anyhow::{Context, Result, ensure};
use fx_kit_core::scenes::atomic_json;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{collections::BTreeMap, fs, path::PathBuf};
#[derive(Default, Serialize, Deserialize)]
struct Saved {
    device: String,
    enabled: bool,
    /// Volume after the effects, in dB (-60 silences).
    #[serde(default)]
    db: f64,
}
pub struct Rack {
    pub enabled: bool,
    pub device: String,
    pub profiles: BTreeMap<String, Profile>,
    pub controller: Option<Controller>,
    /// Volume after the effects, in dB, applied by `stage` while the rack is on.
    pub db: f64,
    stage: Option<GainStage>,
    client: String,
    paths: Paths,
    saved: PathBuf,
}
impl Rack {
    pub fn new(paths: &Paths, config: &FullConfig, key: &str, ordinal: u16) -> Result<Self> {
        let title: String = if key == "drums" {
            "Batteria".into()
        } else {
            format!("Loop {key}")
        };
        let rpc_port = config
            .extra
            .get("post_fx_rpc_base")
            .and_then(Value::as_u64)
            .unwrap_or(19940)
            + ordinal as u64;
        let (scoped, mut profiles) = super::scoped(
            paths,
            &config.effect_control.devices,
            &super::Scope {
                client: format!("FXKit_Rust_Rack_{key}"),
                root: paths.root.join("state/post-fx").join(key),
                midi_port: format!("FXKit Post FX {key}"),
                rpc_port,
                title: format!("{title} · Post FX"),
            },
        )?;
        profiles.retain(|_, p| super::multi_instance(p));
        let default = if profiles.contains_key("carla") {
            Some("carla".into())
        } else {
            profiles.keys().next().cloned()
        }
        .context("Nessun processore POST FX disponibile")?;
        let saved = scoped.root.join("rack.json");
        let selection: Saved = if saved.exists() {
            serde_json::from_slice(&fs::read(&saved)?)?
        } else {
            Saved {
                device: default,
                enabled: false,
                db: 0.,
            }
        };
        ensure!(
            profiles.contains_key(&selection.device),
            "Processore rack non disponibile"
        );
        let mut rack = Self {
            enabled: selection.enabled,
            device: selection.device,
            profiles,
            controller: None,
            db: selection.db,
            stage: None,
            client: format!("FXKit_Rust_PostFx_{key}"),
            paths: scoped,
            saved,
        };
        if rack.enabled {
            rack.start()?;
        }
        Ok(rack)
    }
    fn start(&mut self) -> Result<()> {
        if self.controller.is_none() {
            self.controller = Some(Controller::new(
                self.paths.clone(),
                self.profiles.clone(),
                self.device.clone(),
            )?);
        }
        if self.stage.is_none() {
            let stage = GainStage::new(&self.client)?;
            stage.gain(gain(self.db));
            self.stage = Some(stage);
        }
        Ok(())
    }
    /// The gain stage after the effects, while the rack is on.
    pub fn stage(&self) -> Option<&GainStage> {
        self.stage.as_ref().filter(|_| self.enabled)
    }
    pub fn set_volume(&mut self, db: f64) -> Result<()> {
        ensure!(db.is_finite(), "Volume non valido");
        self.db = db.clamp(-60., 6.);
        if let Some(stage) = &self.stage {
            stage.gain(gain(self.db));
        }
        self.save()
    }
    fn save(&self) -> Result<()> {
        atomic_json(
            &self.saved,
            &Saved {
                device: self.device.clone(),
                enabled: self.enabled,
                db: self.db,
            },
        )
    }
    pub fn enable(&mut self, value: bool) -> Result<()> {
        if value {
            self.start()?;
        }
        self.enabled = value;
        self.save()
    }
    pub fn retire(&mut self) {
        if !self.enabled {
            self.controller = None;
            self.stage = None;
        }
    }
    pub fn select(&mut self, device: &str) -> Result<()> {
        ensure!(self.enabled, "Attiva prima POST FX");
        ensure!(
            self.profiles.contains_key(device),
            "Dispositivo rack non valido"
        );
        self.controller
            .as_mut()
            .context("Rack non disponibile")?
            .select(device)?;
        self.device = device.into();
        self.save()
    }
    pub fn io(&self) -> Option<(Vec<String>, Vec<String>)> {
        if !self.enabled {
            return None;
        }
        let controller = self.controller.as_ref()?;
        if !controller.view.state.connected {
            return None;
        }
        let profile = self.profiles.get(&controller.view.device)?;
        let strings = |key: &str| {
            profile.audio_editor[key].as_array().map(|a| {
                a.iter()
                    .filter_map(|v| v.as_str().map(str::to_owned))
                    .collect()
            })
        };
        Some((strings("input_channels")?, strings("outputs")?))
    }
    pub fn snapshot(&self) -> Value {
        let view = self.controller.as_ref().map(|c| &c.view);
        let peak = self
            .stage()
            .map(|s| s.peaks().into_iter().fold(-120., f64::max));
        json!({"enabled":self.enabled,"db":self.db,"peak_db":peak,"device":self.device,"devices":self.profiles.iter().map(|(id,p)|json!({"id":id,"label":p.label})).collect::<Vec<_>>(),"busy":view.is_some_and(|v|v.busy),"effects":view.map(|v|&v.state),"error":view.and_then(|v|v.error.as_ref()),"revision":view.map(|v|v.revision).unwrap_or(0),"parameter_mode":view.map(|v|v.parameter_mode.as_str()).unwrap_or("api")})
    }
    pub fn control(&mut self) -> Result<&mut Controller> {
        ensure!(self.enabled, "Attiva prima POST FX");
        self.controller.as_mut().context("Rack non disponibile")
    }
}

/// -60 dB silences, as the other volume controls.
fn gain(db: f64) -> f64 {
    if db <= -60. {
        0.
    } else {
        fx_kit_core::audio::db_gain(db)
    }
}
