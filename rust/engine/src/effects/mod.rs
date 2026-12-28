pub mod carla;
#[cfg(target_os = "macos")]
mod cocoa;
#[cfg(target_os = "linux")]
pub mod gfx;
pub mod guitarix;
pub mod hardware;
mod lv2;
#[cfg(not(target_os = "linux"))]
#[path = "midi_ports.rs"]
pub mod midi;
#[cfg(target_os = "linux")]
pub mod midi;
pub mod native;
pub mod plugin_files;
#[cfg(target_os = "linux")]
mod x11;

use crate::paths::{Paths, Profile};
use anyhow::{Result, bail, ensure};
use crossbeam_channel::{Receiver, Sender};
use fx_kit_core::api::{EffectState, Effects};
use serde_json::Value;
use std::{
    collections::BTreeMap,
    time::{Duration, Instant},
};
pub(crate) enum CarlaProject {
    Import(String),
    Export,
}
pub(crate) type CarlaProjectResult = Result<Option<Vec<u8>>, String>;

enum Work {
    Select(String),
    Execute(Value),
    Open,
    CarlaProject(CarlaProject, Sender<CarlaProjectResult>),
    Call(Value, Sender<std::result::Result<Value, String>>),
    Stop,
}
struct Update {
    device: String,
    state: Option<Value>,
    error: Option<String>,
    completed: bool,
}
enum Backend {
    Direct,
    Hardware(Box<hardware::Hardware>),
    Guitarix(Box<guitarix::Guitarix>),
    Carla(carla::Carla),
    #[cfg(target_os = "linux")]
    Gfx(Box<gfx::Gfx>),
}
impl Backend {
    fn new(paths: &Paths, profile: &Profile) -> Result<Self> {
        match profile.backend.as_str() {
            "direct" => Ok(Self::Direct),
            "zoom-g-series" | "pocket-master" => Ok(Self::Hardware(Box::new(
                hardware::Hardware::connect(profile.clone(), &paths.resources)?,
            ))),
            "guitarix" => Ok(Self::Guitarix(Box::new(guitarix::Guitarix::start(
                paths, profile,
            )?))),
            "carla" => Ok(Self::Carla(carla::Carla::start(paths, profile)?)),
            #[cfg(target_os = "linux")]
            "tonelib-gfx" => Ok(Self::Gfx(Box::new(gfx::Gfx::start(paths, profile)?))),
            backend => bail!("Adapter Rust ancora da completare: {backend}"),
        }
    }
    fn alive(&mut self) -> bool {
        match self {
            Self::Direct => true,
            Self::Hardware(b) => b.alive(),
            Self::Guitarix(b) => b.alive(),
            Self::Carla(b) => b.alive(),
            #[cfg(target_os = "linux")]
            Self::Gfx(b) => b.alive(),
        }
    }
    fn scene(&mut self, command: &Value) -> Result<Value> {
        if matches!(self, Self::Direct) {
            return Ok(Value::Null);
        }
        let folder = std::path::Path::new(
            command["folder"]
                .as_str()
                .ok_or_else(|| anyhow::anyhow!("Cartella scena mancante"))?,
        );
        if command["op"] == "scene-save" {
            let state = self.execute(None)?;
            if matches!(self, Self::Carla(_)) {
                self.execute(Some(
                    serde_json::json!({"op":"save-project","path":folder.join("effects.carxp")}),
                ))?;
                return Ok(serde_json::json!({"kind":"carla"}));
            }
            let mut rows = Vec::new();
            for mut effect in state["effects"].as_array().cloned().unwrap_or_default() {
                let mut values = serde_json::Map::new();
                if self.has_parameter_api() {
                    let result = self.execute(Some(serde_json::json!({"op":"parameters","slot":effect["slot"],"effect_id":effect["id"]})))?;
                    for p in result["parameter_editor"]["parameters"]
                        .as_array()
                        .ok_or_else(|| anyhow::anyhow!("Schema parametri mancante"))?
                    {
                        if p["readonly"] != true {
                            values.insert(
                                p["id"]
                                    .as_str()
                                    .ok_or_else(|| anyhow::anyhow!("ID parametro mancante"))?
                                    .into(),
                                p["value"].clone(),
                            );
                        }
                    }
                }
                effect["parameters"] = if self.has_parameter_api() {
                    Value::Object(values)
                } else {
                    Value::Null
                };
                rows.push(effect);
            }
            if !state["effect_slot"].is_null() {
                self.execute(Some(
                    serde_json::json!({"op":"select-effect","slot":state["effect_slot"]}),
                ))?;
            }
            Ok(
                serde_json::json!({"kind":"parameters","patch":state["patch_number"],"name":state["patch_name"],"effects":rows}),
            )
        } else {
            let data = &command["data"];
            if data["kind"] == "carla" {
                ensure!(matches!(self, Self::Carla(_)), "La scena richiede Carla");
                self.execute(Some(
                    serde_json::json!({"op":"load-project","path":folder.join("effects.carxp")}),
                ))?;
            } else {
                ensure!(data["kind"] == "parameters", "Formato effetti non valido");
                let state = self.execute(Some(
                    serde_json::json!({"op":"patch-select","number":data["patch"]}),
                ))?;
                for effect in data["effects"]
                    .as_array()
                    .ok_or_else(|| anyhow::anyhow!("Effetti scena mancanti"))?
                {
                    if !state["effects"].as_array().is_some_and(|rows| {
                        rows.iter()
                            .any(|e| e["slot"] == effect["slot"] && e["id"] == effect["id"])
                    }) {
                        continue;
                    }
                    let args = serde_json::json!({"slot":effect["slot"],"effect_id":effect["id"]});
                    let mut select = args.clone();
                    select["op"] = serde_json::json!("select-effect");
                    let selected = self.execute(Some(select))?;
                    if effect["parameters"]
                        .as_object()
                        .is_some_and(|v| !v.is_empty())
                    {
                        let mut set = args.clone();
                        set["op"] = serde_json::json!("set-parameters");
                        set["values"] = effect["parameters"].clone();
                        self.execute(Some(set))?;
                    }
                    if selected["enabled"] != effect["enabled"]
                        && effect["toggle_available"] != false
                    {
                        let mut toggle = args;
                        toggle["op"] = serde_json::json!("toggle");
                        self.execute(Some(toggle))?;
                    }
                }
            }
            self.execute(None)
        }
    }
    fn execute(&mut self, command: Option<Value>) -> Result<Value> {
        match self {
            Self::Direct => {
                ensure!(command.is_none(), "Nessun processore PRE selezionato");
                Ok(serde_json::json!({"connected":true,"effects":[]}))
            }
            Self::Hardware(b) => b.execute(command),
            Self::Guitarix(b) => b.execute(command),
            Self::Carla(b) => b.execute(command),
            #[cfg(target_os = "linux")]
            Self::Gfx(b) => b.execute(command),
        }
    }
    fn has_parameter_api(&self) -> bool {
        #[cfg(target_os = "linux")]
        {
            !matches!(self, Self::Gfx(_))
        }
        #[cfg(not(target_os = "linux"))]
        {
            true
        }
    }
}
/// One more instance of the processors, for a PRE channel.
pub struct Scope {
    /// JACK client prefix; the device id is appended.
    pub client: String,
    pub root: std::path::PathBuf,
    pub midi_port: String,
    pub rpc_port: u64,
    /// Editor window title, before the device label.
    pub title: String,
}
/// Processors that can run more than once: the others are devices or bypass.
pub fn multi_instance(profile: &Profile) -> bool {
    ["carla", "tonelib-gfx", "guitarix"].contains(&profile.backend.as_str())
}
/// The patch reached by patch-next/patch-previous from `current` (0-based)
/// among `count`: past the last it starts again from the first, and back.
pub fn step_patch(current: i64, count: i64, op: &str) -> i64 {
    let step = if op == "patch-next" { 1 } else { -1 };
    (current + step).rem_euclid(count.max(1))
}
/// Pedals whose current patch FX-Kit can store in their memory.
pub fn saves_patches(profile: &Profile) -> bool {
    matches!(profile.backend.as_str(), "zoom-g-series" | "pocket-master")
}
/// An external pedal (Zoom, Pocket Master) controlled by MIDI: any input can
/// choose it, whatever its audio source, and all share one MIDI connection.
pub fn shared(profile: &Profile) -> bool {
    profile.external_device && profile.backend != "direct" && !multi_instance(profile)
}
/// Each processor that can run more
/// than once gets its own JACK client, MIDI and RPC ports and state folder;
/// bypass and hardware devices are returned unchanged.
pub fn scoped(
    paths: &Paths,
    devices: &BTreeMap<String, Profile>,
    scope: &Scope,
) -> Result<(Paths, BTreeMap<String, Profile>)> {
    use serde_json::json;
    ensure!(scope.rpc_port < 65536, "Porte processori non valide");
    let mut scoped = paths.clone();
    scoped.root = scope.root.clone();
    std::fs::create_dir_all(scoped.root.join("log"))?;
    let mut profiles = BTreeMap::new();
    for (id, base) in devices {
        let mut profile = base.clone();
        if multi_instance(base) {
            let client = format!("{}_{id}", scope.client);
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
                .insert("midi_port".into(), json!(scope.midi_port));
            if profile.backend == "guitarix" {
                profile
                    .extra
                    .insert("rpc_port".into(), json!(scope.rpc_port));
                profile.native_editor["command"] = json!([
                    "guitarix",
                    "-G",
                    "-H",
                    "127.0.0.1",
                    "-p",
                    scope.rpc_port.to_string()
                ]);
            }
            profile.native_editor["title"] = json!(format!("{} · {}", scope.title, profile.label));
        }
        profiles.insert(id.clone(), profile);
    }
    Ok((scoped, profiles))
}
/// A bounded queue prevents slow USB devices from starving audio and HTTP refreshes.
pub struct Controller {
    tx: Sender<Work>,
    rx: Receiver<Update>,
    thread: Option<std::thread::JoinHandle<()>>,
    pub view: Effects,
    pending: usize,
    profiles: BTreeMap<String, Profile>,
}
impl Controller {
    pub fn device_label(&self) -> &str {
        &self.profiles[&self.view.device].label
    }

    pub fn new(paths: Paths, profiles: BTreeMap<String, Profile>, device: String) -> Result<Self> {
        ensure!(profiles.contains_key(&device), "Dispositivo non valido");
        let (tx, commands) = crossbeam_channel::bounded(16);
        let (updates, rx) = crossbeam_channel::unbounded();
        let worker_profiles = profiles.clone();
        let selected = device.clone();
        let thread = std::thread::Builder::new()
            .name("FX-Kit effects".into())
            .spawn(move || {
                let mut device = selected;
                let mut backend = None;
                let mut next = Instant::now();
                let mut editors:BTreeMap<String,native::Editor>=BTreeMap::new();
                loop {
                    let command = commands.recv_timeout(
                        next.saturating_duration_since(Instant::now())
                            .min(Duration::from_secs(1)),
                    );
                    let action = match command {
                        Ok(Work::Stop) | Err(crossbeam_channel::RecvTimeoutError::Disconnected) => {
                            break;
                        }
                        Ok(Work::Select(id)) => {
                            backend = None;
                            device = id;
                            next = Instant::now();
                            let _ = updates.send(Update {
                                device: device.clone(),
                                state: None,
                                error: None,
                                completed: true,
                            });
                            continue;
                        }
                        Ok(Work::Call(value,reply))=>{
                            let result=(||->Result<Value>{
                                ensure!(!(worker_profiles[&device].external_device&&editors.get_mut(&device).is_some_and(|e|e.alive())),"Chiudi l’editor per salvare o caricare gli effetti");
                                if backend.is_none(){backend=Some(Backend::new(&paths,&worker_profiles[&device])?);}
                                backend.as_mut().unwrap().scene(&value)
                            })();
                            let _=reply.send(result.map_err(|e|e.to_string()));
                            next=Instant::now();continue;
                        }
                        Ok(Work::CarlaProject(transfer, reply)) => {
                            let result = match &mut backend {
                                Some(Backend::Carla(carla)) if device == "carla" => match transfer {
                                    CarlaProject::Import(project) => carla.import_project(&project).map(|state| (Some(state), None)),
                                    CarlaProject::Export => carla.export_project().map(|bytes| (None, Some(bytes))),
                                },
                                _ => Err(anyhow::anyhow!("Carla non è pronto")),
                            };
                            let (state, result) = match result {
                                Ok((state, bytes)) => (state, Ok(bytes)),
                                Err(error) => (None, Err(error.to_string())),
                            };
                            let error = result.as_ref().err().cloned();
                            let _ = updates.send(Update { device: device.clone(), state, error, completed: true });
                            let _ = reply.send(result);
                            next = Instant::now() + Duration::from_secs(1);
                            continue;
                        }
                        Ok(Work::Open)=>{
                            if backend.is_none()&&worker_profiles[&device].native_engine {
                                match Backend::new(&paths,&worker_profiles[&device]){Ok(b)=>backend=Some(b),Err(e)=>{let _=updates.send(Update{device:device.clone(),state:None,error:Some(e.to_string()),completed:true});continue;}}
                            }
                            #[cfg(target_os = "linux")]
                            if let Some(Backend::Gfx(gfx))=&mut backend{let result=gfx.execute(Some(serde_json::json!({"op":"native-editor"})));let _=updates.send(Update{device:device.clone(),state:result.as_ref().ok().cloned(),error:result.err().map(|e|e.to_string()),completed:true});continue;}
                            if let Some(Backend::Carla(carla))=&mut backend{let result=carla.execute(Some(serde_json::json!({"op":"native-editor"})));let _=updates.send(Update{device:device.clone(),state:result.as_ref().ok().cloned(),error:result.err().map(|e|e.to_string()),completed:true});continue;}
                            let profile=&worker_profiles[&device];
                            if profile.external_device {backend=None;}
                            let result=(||->Result<()>{if !editors.get_mut(&device).is_some_and(|e|e.alive()){editors.insert(device.clone(),native::Editor::start(&paths,&device,profile)?);}editors.get_mut(&device).unwrap().present()})();
                            let _=updates.send(Update{device:device.clone(),state:None,error:result.err().map(|e|e.to_string()),completed:true});continue;
                        },
                        Ok(Work::Execute(value)) => Some(value),
                        Err(_) => None,
                    };
                    if action.is_none() && Instant::now() < next {
                        continue;
                    }
                    let completed = action.is_some();
                    if let Some(expected)=action.as_ref().and_then(|a|a.get("device")).and_then(Value::as_str)&&expected!=device{let _=updates.send(Update{device:device.clone(),state:None,error:Some("Dispositivo cambiato: ripeti il comando".into()),completed:true});continue;}

                    let result = (|| -> Result<Value> {
                        if let Some("patch-next" | "patch-previous" | "patch-select") =
                            action.as_ref().and_then(|command| command["op"].as_str())
                        {
                            ensure!(worker_profiles[&device].patch_selector(), "Selezione patch non disponibile");
                        }
                        ensure!(!(worker_profiles[&device].external_device&&editors.get_mut(&device).is_some_and(|e|e.alive())),"Controllo affidato all’editor: chiudilo per riprendere i controlli diretti");
                        if backend.is_none() {
                            backend = Some(Backend::new(&paths, &worker_profiles[&device])?);
                        }
                        backend.as_mut().unwrap().execute(action)
                    })();
                    let (state, error) = match result {
                        Ok(state) => (Some(state), None),
                        Err(error) => {
                            if backend.as_mut().is_some_and(|b|!b.alive()){backend=None;}
                            (None, Some(error.to_string()))
                        }
                    };
                    if updates
                        .send(Update {
                            device: device.clone(),
                            state,
                            error,
                            completed,
                        })
                        .is_err()
                    {
                        break;
                    }
                    next = Instant::now() + Duration::from_secs(1);
                }
            })?;
        let available_devices = profiles.keys().cloned().collect();
        let parameter_mode = profiles[&device]
            .extra
            .get("parameter_mode")
            .and_then(Value::as_str)
            .unwrap_or("api")
            .into();
        Ok(Self {
            tx,
            rx,
            thread: Some(thread),
            view: Effects {
                device,
                available_devices,
                parameter_mode,
                ..Effects::default()
            },
            pending: 0,
            profiles,
        })
    }
    pub fn scene(
        &mut self,
        op: &str,
        folder: &std::path::Path,
        data: Option<&Value>,
    ) -> Result<Value> {
        let (reply, rx) = crossbeam_channel::bounded(1);
        self.tx.try_send(Work::Call(
            serde_json::json!({"op":op,"folder":folder,"data":data}),
            reply,
        ))?;
        rx.recv_timeout(Duration::from_secs(60))?
            .map_err(anyhow::Error::msg)
    }
    pub fn restore_scene(&mut self, folder: &std::path::Path, data: &Value) -> Result<bool> {
        let project_backend = self.profiles[&self.view.device].backend == "carla";
        if matches!(
            (data["kind"].as_str(), project_backend),
            (Some("parameters"), true) | (Some("carla"), false)
        ) {
            return Ok(false);
        }
        self.scene("scene-load", folder, Some(data))?;
        Ok(true)
    }
    pub fn select(&mut self, id: &str) -> Result<()> {
        ensure!(self.profiles.contains_key(id), "Dispositivo non valido");
        self.tx.try_send(Work::Select(id.into()))?;
        self.pending += 1;
        self.view.busy = true;
        Ok(())
    }
    pub fn open_native(&mut self) -> Result<()> {
        self.tx.try_send(Work::Open)?;
        self.pending += 1;
        self.view.busy = true;
        Ok(())
    }
    pub fn enqueue(&mut self, command: Value) -> Result<()> {
        ensure!(command.is_object(), "Comando effetto non valido");
        ensure!(
            !matches!(
                command["op"].as_str(),
                Some("save-project" | "load-project" | "import-project")
            ),
            "Comando riservato al motore"
        );
        self.tx.try_send(Work::Execute(command))?;
        self.pending += 1;
        self.view.busy = true;
        Ok(())
    }
    pub(crate) fn carla_project(
        &mut self,
        transfer: CarlaProject,
    ) -> Result<Receiver<CarlaProjectResult>> {
        ensure!(
            self.view.device == "carla" && self.view.state.connected && !self.view.busy,
            "Carla non è pronto"
        );
        let (reply, result) = crossbeam_channel::bounded(1);
        self.tx.try_send(Work::CarlaProject(transfer, reply))?;
        self.pending += 1;
        self.view.busy = true;
        Ok(result)
    }
    pub fn poll(&mut self) -> Result<()> {
        while let Ok(update) = self.rx.try_recv() {
            if update.completed {
                self.pending = self.pending.saturating_sub(1);
            }
            let changed_device = self.view.device != update.device;
            self.view.parameter_mode = self.profiles[&update.device]
                .extra
                .get("parameter_mode")
                .and_then(Value::as_str)
                .unwrap_or("api")
                .into();
            self.view.device = update.device;
            self.view.error = update.error;
            if let Some(value) = update.state {
                self.view.state = serde_json::from_value::<EffectState>(value)?;
            } else if changed_device {
                self.view.state = EffectState::default();
            } else if !update.completed {
                self.view.state.connected = false;
            }
            self.view.revision += 1;
            self.view.busy = self.pending > 0;
        }
        Ok(())
    }
}
impl Drop for Controller {
    fn drop(&mut self) {
        let _ = self.tx.send(Work::Stop);
        if let Some(thread) = self.thread.take() {
            let _ = thread.join();
        }
    }
}
