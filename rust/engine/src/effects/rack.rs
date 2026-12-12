//! Opt-in POST racks reuse exactly the same controllers and profiles as PRE.
use super::Controller;
use crate::paths::{FullConfig, Paths, Profile};
use anyhow::{Context, Result, ensure};
use fx_kit_core::scenes::atomic_json;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{collections::BTreeMap, fs, path::PathBuf};
#[derive(Default, Serialize, Deserialize)]
struct Saved {
    device: String,
    enabled: bool,
}
pub struct Rack {
    pub enabled: bool,
    pub device: String,
    pub profiles: BTreeMap<String, Profile>,
    pub controller: Option<Controller>,
    paths: Paths,
    saved: PathBuf,
}
impl Rack {
    pub fn new(paths: &Paths, config: &FullConfig, key: &str, ordinal: u16) -> Result<Self> {
        let mut scoped = paths.clone();
        scoped.root = paths.root.join("state/post-fx").join(key);
        fs::create_dir_all(scoped.root.join("log"))?;
        let mut profiles = BTreeMap::new();
        for (id, base) in &config.effect_control.devices {
            if !["carla", "tonelib-gfx", "guitarix"].contains(&base.backend.as_str()) {
                continue;
            }
            let mut profile = base.clone();
            let client = format!("FXKit_Rust_Rack_{key}_{id}");
            if let Some(io) = profile.audio_editor.as_object_mut() {
                for ports in io.values_mut() {
                    if let Some(ports) = ports.as_array_mut() {
                        for port in ports {
                            if let Some(old) = port.as_str() {
                                *port = json!(format!(
                                    "{client}:{}",
                                    old.split_once(':').map_or(old, |(_, name)| name)
                                ));
                            }
                        }
                    }
                }
            }
            profile.extra.insert("client_name".into(), json!(client));
            profile
                .extra
                .insert("midi_port".into(), json!(format!("FXKit Post FX {key}")));
            if profile.backend == "guitarix" {
                let port = config
                    .extra
                    .get("post_fx_rpc_base")
                    .and_then(Value::as_u64)
                    .unwrap_or(19940)
                    + ordinal as u64;
                ensure!(port < 65536, "Porte rack non valide");
                profile.extra.insert("rpc_port".into(), json!(port));
                profile.native_editor["command"] =
                    json!(["guitarix", "-G", "-H", "127.0.0.1", "-p", port.to_string()]);
            }
            let title = if key == "drums" {
                "Batteria".into()
            } else {
                format!("Loop {key}")
            };
            profile.native_editor["title"] =
                json!(format!("{title} · Post FX · {}", profile.label));
            profiles.insert(id.clone(), profile);
        }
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
        Ok(())
    }
    fn save(&self) -> Result<()> {
        atomic_json(
            &self.saved,
            &Saved {
                device: self.device.clone(),
                enabled: self.enabled,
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
        json!({"enabled":self.enabled,"device":self.device,"devices":self.profiles.iter().map(|(id,p)|json!({"id":id,"label":p.label})).collect::<Vec<_>>(),"busy":view.is_some_and(|v|v.busy),"effects":view.map(|v|&v.state),"error":view.and_then(|v|v.error.as_ref()),"revision":view.map(|v|v.revision).unwrap_or(0),"parameter_mode":view.map(|v|v.parameter_mode.as_str()).unwrap_or("api")})
    }
    pub fn control(&mut self) -> Result<&mut Controller> {
        ensure!(self.enabled, "Attiva prima POST FX");
        self.controller.as_mut().context("Rack non disponibile")
    }
}
