pub mod guitarix;
pub mod hardware;
pub mod midi;
pub mod native;

use crate::paths::{Paths, Profile};
use anyhow::{Result, bail, ensure};
use crossbeam_channel::{Receiver, Sender};
use fx_kit_core::api::{EffectState, Effects};
use serde_json::Value;
use std::{
    collections::BTreeMap,
    time::{Duration, Instant},
};
enum Work {
    Select(String),
    Execute(Value),
    Open,
    Stop,
}
struct Update {
    device: String,
    state: Option<Value>,
    error: Option<String>,
    completed: bool,
}
enum Backend {
    Hardware(Box<hardware::Hardware>),
    Guitarix(Box<guitarix::Guitarix>),
}
impl Backend {
    fn new(paths: &Paths, profile: &Profile) -> Result<Self> {
        match profile.backend.as_str() {
            "zoom-g-series" | "pocket-master" => Ok(Self::Hardware(Box::new(
                hardware::Hardware::connect(profile.clone(), &paths.resources)?,
            ))),
            "guitarix" => Ok(Self::Guitarix(Box::new(guitarix::Guitarix::start(
                paths, profile,
            )?))),
            backend => bail!("Adapter Rust ancora da completare: {backend}"),
        }
    }
    fn execute(&mut self, command: Option<Value>) -> Result<Value> {
        match self {
            Self::Hardware(b) => b.execute(command),
            Self::Guitarix(b) => b.execute(command),
        }
    }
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
                        Ok(Work::Open)=>{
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
                    let result = (|| -> Result<Value> {
                        ensure!(!(worker_profiles[&device].external_device&&editors.get_mut(&device).is_some_and(|e|e.alive())),"Controllo affidato all’editor: chiudilo per riprendere i controlli diretti");
                        if backend.is_none() {
                            backend = Some(Backend::new(&paths, &worker_profiles[&device])?);
                        }
                        backend.as_mut().unwrap().execute(action)
                    })();
                    let (state, error) = match result {
                        Ok(state) => (Some(state), None),
                        Err(error) => {
                            backend = None;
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
        self.tx.try_send(Work::Execute(command))?;
        self.pending += 1;
        self.view.busy = true;
        Ok(())
    }
    pub fn poll(&mut self) -> Result<()> {
        while let Ok(update) = self.rx.try_recv() {
            if update.completed {
                self.pending = self.pending.saturating_sub(1);
            }
            self.view.device = update.device;
            self.view.error = update.error;
            self.view.state = if let Some(value) = update.state {
                serde_json::from_value::<EffectState>(value)?
            } else {
                EffectState::default()
            };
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
