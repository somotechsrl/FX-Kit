//! ToneLib GFX remains an external editor on a private X display.
use super::{midi::Midi, native::copy_profile, x11::Display};
use crate::{
    paths::{Paths, Profile},
    processes::OwnedProcess,
};
use anyhow::{Context, Result, bail, ensure};
use fx_kit_core::{gfx, scenes::atomic_write};
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    fs,
    path::PathBuf,
    process::Command,
    time::{Duration, Instant},
};
pub struct Gfx {
    process: OwnedProcess,
    display: Display,
    midi: Midi,
    root: PathBuf,
    state: Value,
    selected: usize,
    number: Option<u32>,
    names: BTreeMap<u32, String>,
    port_name: String,
}
impl Gfx {
    pub fn start(paths: &Paths, profile: &Profile) -> Result<Self> {
        let root = paths.root.join("state/native-rust/gfx");
        super::native::migrate_profile(&paths.root.join("state/native/gfx"), &root)?;
        let config = root.join(".config/Gadwin");
        if !config.exists() {
            let candidates = [
                paths.resources.join("native/gfx-profile/Gadwin"),
                paths.resources.join("apps/tonelib-kit/config/Gadwin"),
            ];
            let source = candidates
                .iter()
                .find(|p| p.is_dir())
                .context("Profilo ToneLib GFX non disponibile")?;
            copy_profile(source, &config)?;
        }
        let port = profile
            .extra
            .get("midi_port")
            .and_then(Value::as_str)
            .unwrap_or("FXKit Controls");
        let midi = Midi::with_port("FXKit GFX", port)?;
        let address = midi.address()?;
        let file = config.join("ToneLib GFX/_app.cfg");
        atomic_write(
            &file,
            &gfx::configure_audio(
                &fs::read(&file)?,
                &format!("{}-{}", address.client, address.port),
                port,
            )?,
        )?;
        let log = root.join("engine.log");
        let display = Display::start(
            &root,
            &log,
            profile.native_editor["title"]
                .as_str()
                .unwrap_or("ToneLib GFX"),
        )?;
        let mut command = Command::new("ToneLib-GFX");
        let hook = paths.resources.join("runtime/jack-client-name.so");
        ensure!(
            hook.is_file(),
            "Runtime ToneLib GFX incompleto: manca jack-client-name.so"
        );
        let client = profile.audio_editor["outputs"]
            .as_array()
            .and_then(|p| p.first())
            .and_then(Value::as_str)
            .and_then(|p| p.split(':').next())
            .unwrap_or("JUCEJack");
        command
            .env("HOME", &root)
            .env("XDG_CONFIG_HOME", root.join(".config"))
            .env("DISPLAY", &display.name)
            .env("XAUTHORITY", &display.authority)
            .env("GDK_BACKEND", "x11")
            .env("LANG", "C.UTF-8")
            .env("LD_PRELOAD", hook)
            .env("FX_KIT_JACK_NAME", client);
        let process = OwnedProcess::spawn(&mut command, "ToneLib GFX", &log)?;
        let mut names = BTreeMap::new();
        for entry in fs::read_dir(config.join("Shared/presets_4.0"))? {
            let file = entry?.path();
            if file.extension().is_some_and(|v| v == "tlgfx")
                && let Ok(preset) = gfx::preset(&fs::read(file)?)
            {
                names.insert(preset.number, preset.name);
            }
        }
        let mut this = Self {
            process,
            display,
            midi,
            root,
            state: json!({}),
            selected: 0,
            number: None,
            names,
            port_name: port.into(),
        };
        let deadline = Instant::now() + Duration::from_secs(15);
        loop {
            ensure!(this.alive(), "ToneLib GFX non avviato");
            if this.snapshot(false, &[]).is_ok() {
                break;
            }
            ensure!(Instant::now() < deadline, "Avvio ToneLib GFX scaduto");
            std::thread::sleep(Duration::from_millis(100));
        }
        let _ = this.display.hide();
        Ok(this)
    }
    pub fn alive(&mut self) -> bool {
        self.process.alive() && self.display.alive()
    }
    fn snapshot(&mut self, required: bool, keys: &[Vec<u32>]) -> Result<Value> {
        ensure!(self.alive(), "ToneLib GFX si è arrestato");
        let window = self.display.main_window(self.process.id())?;
        let summary = self.display.summary(window, keys)?;
        let Some(summary) = summary else {
            if !required && self.state["connected"] == true {
                return Ok(self.state.clone());
            }
            bail!("Editor ToneLib GFX impegnato: ripeti il comando");
        };
        let cell = regex::Regex::new(r"Preset cell:\s*(\d+)([ABCD])")?
            .captures(&summary)
            .context("Posizione preset GFX mancante")?;
        let name = regex::Regex::new(r"Preset name:\s*([^\r\n]+)")?
            .captures(&summary)
            .context("Nome preset GFX mancante")?[1]
            .trim()
            .to_owned();
        let number = (cell[1]
            .parse::<u32>()?
            .checked_sub(1)
            .context("Preset GFX non valido")?)
            * 4
            + cell[2].as_bytes()[0] as u32
            - b'A' as u32
            + 1;
        ensure!((1..=128).contains(&number), "Preset GFX fuori intervallo");
        if self.number != Some(number) {
            self.selected = 0;
        }
        self.number = Some(number);
        self.names.insert(number, name.clone());
        let expression =
            regex::Regex::new(r#"Effect:\s*"([^"\r\n]+)"[^\r\n]*active\s*-\s*"(yes|no)""#)?;
        let entries = expression.captures_iter(&summary).collect::<Vec<_>>();
        let file = self.root.join(format!(
            ".config/Gadwin/Shared/presets_4.0/patch_{:03}.tlgfx",
            number - 1
        ));
        let native = fs::read(file)
            .ok()
            .and_then(|b| gfx::preset(&b).ok())
            .filter(|p| p.number == number && p.name == name && p.effects.len() == entries.len());
        let controls = gfx::midi_bindings(&fs::read(
            self.root.join(".config/Gadwin/ToneLib GFX/_app.cfg"),
        )?)?;
        let effects=entries.iter().enumerate().map(|(slot,entry)|{let controller=native.as_ref().and_then(|p|p.effects[slot].controller).filter(|c|controls.contains_key(c));json!({"slot":slot,"id":entry[1].to_owned(),"name":entry[1].to_owned(),"enabled":&entry[2]=="yes","controller":controller,"toggle_available":controller.is_some()})}).collect::<Vec<_>>();
        self.selected = self.selected.min(effects.len().saturating_sub(1));
        let selected = effects.get(self.selected).cloned().unwrap_or(Value::Null);
        self.state = json!({"connected":true,"patch_number":number,"patch_name":name,"patch_count":128,"patches":(1..=128).map(|i|json!({"number":i,"name":self.names.get(&i).cloned().unwrap_or_else(||format!("Preset {i}"))})).collect::<Vec<_>>(),"effect_number":if effects.is_empty(){0}else{self.selected+1},"effect_count":effects.len(),"effect_slot":selected["slot"],"effect_name":selected["name"],"enabled":selected["enabled"],"effects":effects});
        Ok(self.state.clone())
    }
    pub fn execute(&mut self, command: Option<Value>) -> Result<Value> {
        let mut state = self.snapshot(command.is_some(), &[])?;
        let Some(command) = command else {
            return Ok(state);
        };
        if let Some(patch) = command.get("patch") {
            ensure!(*patch == state["patch_number"], "Preset cambiato");
        }
        if let Some(slot) = command.get("slot") {
            self.selected = state["effects"]
                .as_array()
                .unwrap()
                .iter()
                .position(|e| {
                    e["slot"] == *slot && command.get("effect_id").is_none_or(|id| *id == e["id"])
                })
                .context("Effetto GFX cambiato")?;
            state = self.snapshot(true, &[])?;
        }
        match command["op"].as_str().context("Comando GFX non valido")? {
            "patch-next" | "patch-previous" | "patch-select" => {
                let current = self.number.unwrap() as i64;
                let op = command["op"].as_str().unwrap();
                let target = if op == "patch-select" {
                    command["number"].as_i64().context("Preset non valido")?
                } else {
                    current + if op == "patch-next" { 1 } else { -1 }
                };
                ensure!((1..=128).contains(&target), "Preset fuori intervallo");
                let key = if target > current { 0xff54 } else { 0xff52 };
                let keys = vec![vec![0xffe1, key]; (target - current).unsigned_abs() as usize];
                let read = self.snapshot(true, &keys)?;
                ensure!(read["patch_number"] == target, "Preset GFX non confermato");
                return Ok(read);
            }
            "effect-next" | "effect-previous" => {
                let count = state["effects"].as_array().unwrap().len();
                if count > 0 {
                    self.selected = (self.selected as i64
                        + if command["op"] == "effect-next" {
                            1
                        } else {
                            -1
                        })
                    .rem_euclid(count as i64) as usize;
                }
            }
            "select-effect" => {}
            "toggle" => {
                let controller=state["effects"][self.selected]["controller"].as_u64().context("Assegnazione On/Off non disponibile: verifica i controller nell’editor GFX")?;
                let controls = gfx::midi_bindings(&fs::read(
                    self.root.join(".config/Gadwin/ToneLib GFX/_app.cfg"),
                )?)?;
                let (cc, channel) = *controls
                    .get(&(controller as u32))
                    .context("Controller GFX non disponibile")?;
                let destination = self
                    .midi
                    .application_input(self.process.id(), &self.port_name)?;
                let expected = !state["enabled"]
                    .as_bool()
                    .context("Stato effetto mancante")?;
                for value in [127, 0] {
                    self.midi.send(destination, &[0xb0 | channel, cc, value])?;
                }
                let deadline = Instant::now() + Duration::from_secs(2);
                loop {
                    std::thread::sleep(Duration::from_millis(60));
                    let read = self.snapshot(true, &[])?;
                    if read["enabled"] == expected {
                        return Ok(read);
                    }
                    ensure!(Instant::now() < deadline, "GFX non ha confermato On/Off");
                }
            }
            "native-editor" => self.display.present()?,
            "parameters" | "set-parameters" => {
                bail!("Per i parametri ToneLib GFX apri l’editor nativo")
            }
            _ => bail!("Comando GFX non valido"),
        }
        self.snapshot(false, &[])
    }
}
