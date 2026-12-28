//! PRE input channels: each one has its own effect controller and gain stage.
//! Every channel is mixed into loops and monitor; the selected one receives
//! the panel and Chocolate controls.
use crate::{
    effects::{self, Controller},
    jack_audio::GainStage,
    paths::{Channel, FullConfig, Paths, Profile},
};
use anyhow::{Context as _, Result, bail};
use serde_json::Value;
use std::collections::BTreeMap;

pub struct Runtime {
    /// None while the PRE processor is switched off.
    pub controller: Option<Controller>,
    pub stage: GainStage,
    pub profiles: BTreeMap<String, Profile>,
    paths: Paths,
    /// Input level for the panel, held between JACK reads (dB).
    level_db: f64,
    measured: std::time::Instant,
}
/// Fall of the input level once the signal stops, in dB per second.
const LEVEL_FALL_DB: f64 = 20.;
impl Runtime {
    /// Reads the stage peaks once per engine cycle: every client then sees the
    /// same level, which falls slowly instead of dropping to silence between
    /// two reads.
    pub fn measure(&mut self) {
        let now = std::time::Instant::now();
        let fallen = self.level_db - LEVEL_FALL_DB * (now - self.measured).as_secs_f64();
        let peak = if self.stage.alive() {
            self.stage.peaks().into_iter().fold(-120., f64::max)
        } else {
            -120.
        };
        self.level_db = peak.max(fallen).max(-120.);
        self.measured = now;
    }
    pub fn level_db(&self) -> f64 {
        self.level_db
    }
    pub fn profile(&self) -> Option<&Profile> {
        self.profiles.get(&self.controller.as_ref()?.view.device)
    }
    /// Starts, switches or stops the processor to match the channel settings;
    /// `shared`: the pedal is already controlled by another input.
    pub fn sync(&mut self, channel: &Channel, shared: bool) -> Result<()> {
        if !channel.active || shared || switched_off(&self.profiles, channel) {
            self.controller = None;
        } else if let Some(controller) = &mut self.controller {
            if controller.view.device != channel.device {
                controller.select(&channel.device)?;
            }
        } else {
            self.controller = Some(Controller::new(
                self.paths.clone(),
                self.profiles.clone(),
                channel.device.clone(),
            )?);
        }
        Ok(())
    }
    /// Processor ports listed by the profile, in one key or all of them.
    pub fn ports(&self, key: Option<&str>) -> Vec<String> {
        let Some(io) = self.profile().and_then(|p| p.audio_editor.as_object()) else {
            return vec![];
        };
        io.iter()
            .filter(|(k, _)| key.is_none_or(|key| key == k.as_str()))
            .filter_map(|(_, v)| v.as_array())
            .flatten()
            .filter_map(Value::as_str)
            .map(str::to_owned)
            .collect()
    }
}

/// Only processors have an On/Off switch: a hardware unit always processes.
pub fn switchable(profile: &Profile) -> bool {
    effects::multi_instance(profile)
}
fn switched_off(profiles: &BTreeMap<String, Profile>, channel: &Channel) -> bool {
    channel.pre_off && profiles.get(&channel.device).is_some_and(switchable)
}
/// The name chosen by the user, else the input label, else "Ingresso N".
pub fn label(channel: &Channel, index: usize, input: Option<&str>) -> String {
    match (channel.name.trim(), input) {
        ("", Some(input)) if !input.is_empty() => input.to_owned(),
        ("", _) => format!("Ingresso {}", index + 1),
        (name, _) => name.to_owned(),
    }
}

/// Channel 1 keeps the clients and state of earlier versions; the others run
/// their own processor instances.
fn profiles(
    paths: &Paths,
    config: &FullConfig,
    index: usize,
) -> Result<(Paths, BTreeMap<String, Profile>)> {
    if index == 0 {
        return Ok((paths.clone(), config.effect_control.devices.clone()));
    }
    let number = index + 1;
    let base = config
        .extra
        .get("pre_fx_rpc_base")
        .and_then(Value::as_u64)
        .unwrap_or(19960);
    effects::scoped(
        paths,
        &config.effect_control.devices,
        &effects::Scope {
            client: format!("FXKit_Rust_Pre_{number}"),
            root: paths.root.join("state/pre-fx").join(number.to_string()),
            midi_port: format!("FXKit PRE {number}"),
            rpc_port: base + number as u64,
            title: format!("Canale {number} · Effetti PRE"),
        },
    )
}

/// The bypass device, preferred for new channels.
pub fn bypass(config: &FullConfig) -> String {
    config
        .effect_control
        .devices
        .iter()
        .find(|(_, p)| p.backend == "direct")
        .map(|(id, _)| id.clone())
        .unwrap_or_else(|| config.effect_control.default_device.clone())
}

/// A hardware unit can serve one channel only; bypass and the processors
/// that run more than once can serve all of them.
pub fn check_device(
    config: &FullConfig,
    channels: &[Channel],
    index: usize,
    device: &str,
) -> Result<()> {
    let profile = config
        .effect_control
        .devices
        .get(device)
        .context("Dispositivo non valido")?;
    if profile.backend != "direct"
        && !effects::multi_instance(profile)
        && !effects::shared(profile)
        && let Some((owner, channel)) = channels
            .iter()
            .enumerate()
            .find(|(i, c)| *i != index && c.active && c.device == device)
    {
        bail!(
            "{} è già usato da {}",
            profile.label,
            label(channel, owner, None)
        );
    }
    Ok(())
}

/// The slots that really run: switched on and with their input present.
/// A slot whose card is unplugged keeps its settings but holds no device.
pub fn running(channels: &[Channel], present: &[bool]) -> Vec<Channel> {
    channels
        .iter()
        .enumerate()
        .map(|(i, c)| Channel {
            active: c.active && present.get(i).copied().unwrap_or(false),
            ..c.clone()
        })
        .collect()
}
/// Starts input slot `index`, only while its input is on; a device that is
/// missing or already used by another running slot is replaced by the
/// default (first slot) or the bypass, and written back into `channels`.
pub fn start(
    paths: &Paths,
    config: &FullConfig,
    channels: &mut [Channel],
    present: &[bool],
    index: usize,
    shared: bool,
) -> Result<Runtime> {
    let (scoped, profiles) = profiles(paths, config, index)?;
    let wanted = channels[index].device.clone();
    if !profiles.contains_key(&wanted)
        || check_device(config, &running(channels, present), index, &wanted).is_err()
    {
        channels[index].device = if index == 0 {
            config.effect_control.default_device.clone()
        } else {
            bypass(config)
        };
    }
    let mut runtime = Runtime {
        controller: None,
        stage: GainStage::new(&format!("FXKit_Rust_Channel_{}", index + 1))?,
        profiles,
        paths: scoped,
        level_db: -120.,
        measured: std::time::Instant::now(),
    };
    runtime.sync(&channels[index], shared)?;
    Ok(runtime)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn config() -> FullConfig {
        serde_json::from_str(include_str!("../../../apps/tlzoom-kit/config/kit.json")).unwrap()
    }
    fn channel(device: &str) -> Channel {
        Channel {
            device: device.into(),
            active: true,
            ..Channel::default()
        }
    }
    #[test]
    fn pedals_are_shared_and_processors_run_per_channel() {
        let config = config();
        let channels = [channel("pocket"), channel("guitarix")];
        // External pedals are shared: any input can choose them.
        assert!(check_device(&config, &channels, 1, "pocket").is_ok());
        assert!(check_device(&config, &channels, 0, "pocket").is_ok());
        assert!(check_device(&config, &channels, 0, "guitarix").is_ok());
        assert!(check_device(&config, &channels, 1, "direct").is_ok());
        assert_eq!(bypass(&config), "direct");
    }
    #[test]
    fn second_channel_runs_its_own_processor_instances() {
        let root = tempfile::tempdir().unwrap();
        let paths = Paths {
            resources: root.path().into(),
            root: root.path().join("kit"),
            kit: root.path().join("kit"),
            runtime: root.path().join("run"),
            config_home: root.path().join("config"),
            app: "tlzoom-kit".into(),
        };
        let config = config();
        let (first, unchanged) = profiles(&paths, &config, 0).unwrap();
        assert_eq!(first.root, paths.root);
        assert_eq!(
            unchanged["guitarix"].audio_editor,
            config.effect_control.devices["guitarix"].audio_editor
        );
        let (second, scoped) = profiles(&paths, &config, 1).unwrap();
        assert_eq!(second.root, paths.root.join("state/pre-fx/2"));
        assert_eq!(second.kit, paths.root, "plug-in files are shared");
        assert_eq!(
            scoped["carla"].extra["client_name"],
            "FXKit_Rust_Pre_2_carla"
        );
        assert_eq!(scoped["guitarix"].extra["rpc_port"], 19962);
        assert_eq!(
            scoped["guitarix"].audio_editor["outputs"][0],
            "FXKit_Rust_Pre_2_guitarix:out_0"
        );
        // Hardware and bypass keep their profiles.
        assert_eq!(
            scoped["pocket"].extra,
            config.effect_control.devices["pocket"].extra
        );
    }
}
