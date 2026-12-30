//! Physical MIDI controls feed the same shared gesture recognizer as the UI.
use crate::effects::midi::{Addr, Midi};
use anyhow::{Context, Result, bail, ensure};
use fx_kit_core::{
    chocolate::{self, DISCOVERY, DISCOVERY_REPLY, FX_KIT_PROFILE, READ, READ_REPLY, WRITE_ACK},
    context::{PedalGestures, Selection},
    pedal_map::{Binding, KEYS, PedalMap, Switch, switch_name},
    scenes::atomic_write,
};
use serde_json::{Value, json};
use std::{
    path::{Path, PathBuf},
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};
pub struct Pedals {
    midi: Option<Midi>,
    gestures: PedalGestures,
    next_discovery: Instant,
    epoch: Instant,
    names: Vec<String>,
    /// The device chosen in the selector; `None` uses the configured names.
    device: Option<String>,
    map: PedalMap,
    available: Vec<String>,
    learning: Option<(usize, Instant)>,
    learned: bool,
    sources: Vec<Addr>,
    allow_virtual: bool,
    programmer: Option<Programmer>,
    report: Option<Result<String, String>>,
    programmable: Option<&'static str>,
}
/// Pedals whose settings FX-Kit can write: ALSA/WinMM client name and label.
const PROGRAMMABLE: [(&str, &str); 1] = [("SINCO", "Chocolate")];
/// How long a learn waits for the switch.
const LEARN_WINDOW: Duration = Duration::from_secs(15);
impl Pedals {
    pub fn new(names: Vec<String>, allow_virtual: bool) -> Self {
        Self {
            midi: None,
            gestures: PedalGestures::default(),
            next_discovery: Instant::now(),
            epoch: Instant::now(),
            names,
            device: None,
            map: PedalMap::default(),
            available: vec![],
            learning: None,
            learned: false,
            sources: vec![],
            allow_virtual,
            programmer: None,
            report: None,
            programmable: None,
        }
    }
    pub fn poll(
        &mut self,
        selection: &Selection,
        scope: String,
        doubles: std::collections::BTreeMap<u8, String>,
    ) -> Result<Vec<String>> {
        if Instant::now() >= self.next_discovery {
            self.next_discovery = Instant::now() + Duration::from_secs(1);
            if self.midi.is_none() {
                self.midi = Some(Midi::new("FX-Kit Rust pedals")?);
            }
            let midi = self.midi.as_mut().unwrap();
            self.available = midi.input_names(self.allow_virtual);
            let names = self
                .device
                .clone()
                .map_or_else(|| self.names.clone(), |d| vec![d]);
            let sources = midi.sources(&names, self.allow_virtual);
            if sources != self.sources {
                self.gestures.reset();
                #[cfg(not(target_os = "linux"))]
                midi.retain_sources(&sources);
            }
            // A replugged pedal can keep its address while losing the subscription.
            for source in &sources {
                midi.subscribe(*source)?;
            }
            self.sources = sources;
            self.programmable = PROGRAMMABLE
                .iter()
                .find(|(client, _)| !midi.sources(&[(*client).into()], false).is_empty())
                .map(|(_, label)| *label);
        }
        let now = self.epoch.elapsed().as_secs_f64();
        self.gestures.configure_doubles(scope, doubles);
        let holds = selection.long_actions();
        let mut actions = vec![];
        let mut replies = vec![];
        if let Some(midi) = &mut self.midi {
            for (source, raw) in midi.pending()? {
                if let Some(programmer) = &self.programmer {
                    // Switches are ignored while the Chocolate is being programmed.
                    if source == programmer.target && raw.first() == Some(&0xf0) {
                        replies.push(raw);
                    }
                } else if self.sources.contains(&source)
                    && let Some((index, _)) = self.learning
                {
                    // The learned switch only teaches: it does not trigger an action.
                    if let Some(binding) = Binding::learn(&raw) {
                        self.learn(index, binding);
                    }
                } else if self.sources.contains(&source) {
                    for switch in self.map.translate(&raw) {
                        if let Switch::Edge(cc, true) | Switch::Long(cc) = switch {
                            actions.extend(self.gestures.flush_others(cc));
                        }
                        let action = match switch {
                            Switch::Edge(cc, pressed) => self.gestures.feed(
                                &[0xb0, cc, if pressed { 127 } else { 0 }],
                                now,
                                &holds,
                            ),
                            Switch::Long(cc) => self.gestures.long(cc, now, &holds),
                        };
                        actions.extend(action);
                    }
                }
            }
        }
        if self
            .learning
            .is_some_and(|(_, deadline)| Instant::now() >= deadline)
        {
            let (index, _) = self.learning.take().unwrap();
            self.report = Some(Err(format!(
                "Learn {} · nessun messaggio ricevuto",
                switch_name(index)
            )));
        }
        if let (Some(programmer), Some(midi)) = (&mut self.programmer, &mut self.midi) {
            let outcome = programmer.step(midi, &replies);
            if !matches!(outcome, Ok(None)) {
                self.programmer = None;
                self.gestures.reset();
                self.report = Some(match outcome {
                    Ok(message) => Ok(message.unwrap_or_default()),
                    Err(error) => Err(format!("Chocolate · {error}")),
                });
            }
            return Ok(vec![]);
        }
        if let Some(action) = self.gestures.poll(now) {
            actions.push(action);
        }
        Ok(actions)
    }
    /// Selects the pedal device and its map; `None` returns to the configured names.
    pub fn configure(&mut self, device: Option<String>, map: PedalMap) {
        if self.device != device {
            self.next_discovery = Instant::now();
            self.learning = None;
        }
        self.device = device;
        self.map = map;
        self.gestures.reset();
    }
    pub fn device(&self) -> Option<&str> {
        self.device.as_deref()
    }
    /// Waits for the next press of the switch `letter` on the selected device.
    pub fn start_learn(&mut self, letter: &str) -> Result<()> {
        ensure!(self.device.is_some(), "scegli prima la pedaliera");
        ensure!(!self.programming(), "Programmazione Chocolate in corso");
        let index = KEYS
            .iter()
            .position(|l| *l == letter)
            .context("Tasto non valido")?;
        self.gestures.reset();
        self.learning = Some((index, Instant::now() + LEARN_WINDOW));
        Ok(())
    }
    pub fn cancel_learn(&mut self) {
        self.learning = None;
    }
    fn learn(&mut self, index: usize, binding: Binding) {
        self.learning = None;
        let moved = self.map.assign(index, binding);
        self.learned = true;
        let mut message = format!("Learn {} · {}", switch_name(index), binding.label());
        if index < 4 && !binding.has_release() {
            message += " · solo pressione breve";
        }
        if let Some(letter) = moved {
            message += &format!(" · tolto da {letter}");
        }
        self.report = Some(Ok(message));
    }
    /// The map changed by a learn, to be saved once.
    pub fn take_learned(&mut self) -> Option<PedalMap> {
        std::mem::take(&mut self.learned).then(|| self.map.clone())
    }
    pub fn snapshot(&self) -> Value {
        json!({
            "device": self.device,
            "devices": self.available,
            "map": self.map.labels(),
            "default_map": self.map.default,
            "learning": self.learning.map(|(i, _)| KEYS[i]),
        })
    }
    /// The gestures being pressed on the device, for the interface to highlight.
    pub fn pressed(&self) -> Value {
        self.gestures
            .lit(self.epoch.elapsed().as_secs_f64())
            .into_iter()
            .map(|(letter, held)| {
                let mut value = json!({"letter":letter,"held":held});
                if self
                    .gestures
                    .is_double(letter, self.epoch.elapsed().as_secs_f64())
                {
                    value["double"] = json!(true);
                }
                value
            })
            .collect()
    }
    pub fn connected(&self) -> bool {
        !self.sources.is_empty()
    }
    /// The connected pedal that can be programmed, if any.
    pub fn programmable(&self) -> Option<&'static str> {
        self.programmable
    }
    pub fn programming(&self) -> bool {
        self.programmer.is_some()
    }
    pub fn take_report(&mut self) -> Option<Result<String, String>> {
        self.report.take()
    }
    /// Writes the FX-Kit profile, or restores the settings saved before the first programming.
    pub fn program(&mut self, folder: &Path, restore: bool) -> Result<()> {
        ensure!(
            self.programmer.is_none(),
            "Programmazione Chocolate già in corso"
        );
        ensure!(
            self.programmable.is_some(),
            "nessuna pedaliera programmabile collegata"
        );
        self.learning = None;
        let midi = self.midi.as_mut().context("MIDI non ancora disponibile")?;
        // Only the standard USB Chocolate speaks this protocol; Plus and Bluetooth do not.
        let targets = midi.sources(&[PROGRAMMABLE[0].0.into()], false);
        ensure!(
            targets.len() == 1,
            "collega un solo Chocolate USB standard (SINCO) in modalità U"
        );
        midi.subscribe(targets[0])?;
        let profile = if restore {
            original_values(&folder.join("original.json"))?
        } else {
            FX_KIT_PROFILE.to_vec()
        };
        self.programmer = Some(Programmer {
            target: targets[0],
            folder: folder.into(),
            restore,
            profile,
            phase: Phase::Discover,
            deadline: None,
            current: None,
            expected: None,
            plan: vec![],
        });
        Ok(())
    }
}
enum Phase {
    Discover,
    Read,
    Write(usize, u8),
}
struct Programmer {
    target: Addr,
    folder: PathBuf,
    restore: bool,
    profile: Vec<(usize, u8)>,
    phase: Phase,
    deadline: Option<Instant>,
    current: Option<Vec<u8>>,
    expected: Option<Vec<u8>>,
    plan: Vec<(usize, u8)>,
}
impl Programmer {
    /// One exchange at a time: send, then wait for its reply without blocking the engine.
    fn step(&mut self, midi: &mut Midi, replies: &[Vec<u8>]) -> Result<Option<String>> {
        let Some(deadline) = self.deadline else {
            let message = match self.phase {
                Phase::Discover => DISCOVERY.to_vec(),
                Phase::Read => READ.to_vec(),
                Phase::Write(address, value) => chocolate::write_message(address, value)?,
            };
            midi.send(self.target, &message)?;
            self.deadline = Some(Instant::now() + Duration::from_secs(3));
            return Ok(None);
        };
        let prefix: &[u8] = match self.phase {
            Phase::Discover => &DISCOVERY_REPLY,
            Phase::Read => &READ_REPLY,
            Phase::Write(..) => &WRITE_ACK,
        };
        let reply = replies
            .iter()
            .find(|r| r.starts_with(prefix) && r.last() == Some(&0xf7));
        if reply.is_none() && Instant::now() < deadline {
            return Ok(None);
        }
        self.deadline = None;
        match self.phase {
            Phase::Discover => {
                ensure!(
                    reply.is_some(),
                    "nessuna risposta: controlla la modalità USB U e il collegamento"
                );
                self.phase = Phase::Read;
            }
            // A missing ACK is tolerated: the readback decides.
            Phase::Write(..) => self.phase = Phase::Discover,
            Phase::Read => {
                let frame = reply.context("impostazioni non lette, nessun campo scritto")?;
                let blob = chocolate::unpack_reply(frame)?;
                if let Some(expected) = &self.expected {
                    if &blob != expected {
                        bail!(
                            "verifica non riuscita: programmazione interrotta, backup in state/chocolate"
                        );
                    }
                } else {
                    self.backup(&blob, frame)?;
                    let fields: Vec<_> = self
                        .profile
                        .iter()
                        .copied()
                        .filter(|(a, v)| blob[*a] != *v)
                        .collect();
                    // The mode is applied last.
                    self.plan = fields.iter().copied().filter(|(a, _)| *a == 0).collect();
                    self.plan
                        .extend(fields.iter().copied().filter(|(a, _)| *a != 0).rev());
                }
                self.current = Some(blob);
                let Some((address, value)) = self.plan.pop() else {
                    let blob = self.current.as_ref().unwrap();
                    let verb = if self.restore {
                        "ripristinato"
                    } else {
                        "programmato"
                    };
                    return Ok(Some(format!(
                        "Chocolate · {verb} · {}",
                        chocolate::summary(blob)
                    )));
                };
                let mut expected = self.current.clone().unwrap();
                expected[address] = value;
                self.expected = Some(expected);
                self.phase = Phase::Write(address, value);
            }
        }
        Ok(None)
    }
    /// Every programming keeps a dated copy; the first one is also kept as the original.
    fn backup(&self, blob: &[u8], frame: &[u8]) -> Result<()> {
        let hex = |bytes: &[u8]| bytes.iter().map(|b| format!("{b:02x}")).collect::<String>();
        let data = serde_json::to_vec_pretty(&json!({
            "format": "tsma-chocolate-custom-v1",
            "settings_region": hex(blob),
            "frame": hex(frame),
            "decoded": chocolate::summary(blob),
        }))?;
        let stamp = SystemTime::now().duration_since(UNIX_EPOCH)?.as_millis();
        atomic_write(&self.folder.join(format!("backup-{stamp}.json")), &data)?;
        let original = self.folder.join("original.json");
        if !original.exists() {
            atomic_write(&original, &data)?;
        }
        Ok(())
    }
}
fn original_values(path: &Path) -> Result<Vec<(usize, u8)>> {
    let data: Value = serde_json::from_slice(
        &std::fs::read(path).context("nessuna impostazione originale salvata")?,
    )?;
    ensure!(
        data["format"] == "tsma-chocolate-custom-v1",
        "backup Chocolate non valido"
    );
    let unhex = |text: &str| -> Result<Vec<u8>> {
        ensure!(text.len().is_multiple_of(2), "backup Chocolate non valido");
        (0..text.len())
            .step_by(2)
            .map(|i| Ok(u8::from_str_radix(&text[i..i + 2], 16)?))
            .collect()
    };
    let blob = chocolate::unpack_reply(&unhex(data["frame"].as_str().unwrap_or(""))?)?;
    ensure!(
        blob == unhex(data["settings_region"].as_str().unwrap_or(""))?,
        "backup Chocolate incoerente"
    );
    let values: Vec<_> = (0..10).map(|a| (a, blob[a])).collect();
    for (a, v) in &values {
        chocolate::write_message(*a, *v)?;
    }
    Ok(values)
}
