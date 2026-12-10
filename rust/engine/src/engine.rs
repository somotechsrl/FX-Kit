//! Shared application owner for native desktop, browser, CLI and pedal commands.
use crate::{
    drums::{Library, Player},
    jack_audio::{Capture, GainStage, Graph, Ports, client_ports},
    looper::Looper,
    paths::{FullConfig, Paths, Preferences},
};
use anyhow::{Context as _, Result, bail, ensure};
use fx_kit_core::{
    api::*,
    context::{Context, Selection},
    scenes::{SceneStore, Settings, atomic_json},
};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    sync::atomic::Ordering,
    time::{Duration, Instant},
};

struct Pending {
    number: u16,
    frame: u64,
    action: String,
}
type RenderJob = (
    crossbeam_channel::Receiver<Result<crate::drums::Phrase>>,
    std::thread::JoinHandle<()>,
);
pub struct Engine {
    effects: Option<crate::effects::Controller>,
    pedals: Option<crate::pedals::Pedals>,
    pub paths: Paths,
    pub config: FullConfig,
    pub library: Library,
    pub selection: Selection,
    pub phase: String,
    pub error: Option<String>,
    pub status: String,
    pub shutdown: bool,
    loops: Vec<Looper>,
    graph: Option<Graph>,
    output: Option<GainStage>,
    player: Option<Player>,
    settings: DrumSettings,
    preferences: Preferences,
    pending: Vec<Pending>,
    fade: Option<(Instant, f64)>,
    render_job: Option<RenderJob>,
    after_render: Vec<(u16, String)>,
    audible: Option<DrumSettings>,
    master_active: bool,
    master_paused: bool,
    next_route: Instant,
    notice_until: Instant,
    tuner: Option<Capture>,
    tuner_leases: BTreeMap<String, Instant>,
    tuner_samples: Vec<f64>,
    pitch: Value,
}
impl Engine {
    pub fn new(paths: Paths) -> Result<Self> {
        let config = paths.prepare()?;
        let library = Library::read(&paths.drum_assets())?;
        let settings = paths.drum_settings();
        library.validate(&settings)?;
        let preferences = paths.preferences();
        let selection = Selection::new(config.loops.clone())?;
        Ok(Self {
            effects: None,
            pedals: None,
            paths,
            config,
            library,
            selection,
            phase: "stopped".into(),
            error: None,
            status: String::new(),
            shutdown: false,
            loops: vec![],
            graph: None,
            output: None,
            player: None,
            settings,
            preferences,
            pending: vec![],
            fade: None,
            render_job: None,
            after_render: vec![],
            audible: None,
            master_active: false,
            master_paused: false,
            next_route: Instant::now(),
            notice_until: Instant::now(),
            tuner: None,
            tuner_leases: BTreeMap::new(),
            tuner_samples: vec![],
            pitch: json!({}),
        })
    }
    pub fn start(&mut self) -> Result<()> {
        if self.phase != "stopped" {
            return Ok(());
        }
        self.phase = "starting".into();
        self.error = None;
        if self.config.pedal_input {
            let names = self
                .config
                .extra
                .get("pedal_midi_names")
                .and_then(Value::as_array)
                .map(|v| {
                    v.iter()
                        .filter_map(|v| v.as_str().map(str::to_owned))
                        .collect()
                })
                .unwrap_or_else(|| vec!["SINCO".into(), "Chocolate".into()]);
            self.pedals = Some(crate::pedals::Pedals::new(names));
        }
        let result = (|| -> Result<()> {
            self.graph = Some(Graph::new("FXKit_Rust_Graph")?);
            let device = if self
                .config
                .effect_control
                .devices
                .contains_key(&self.preferences.device)
            {
                self.preferences.device.clone()
            } else {
                self.config.effect_control.default_device.clone()
            };
            self.effects = Some(crate::effects::Controller::new(
                self.paths.clone(),
                self.config.effect_control.devices.clone(),
                device,
            )?);
            self.output = Some(GainStage::new("FXKit_Rust_Output")?);
            for n in 1..=self.config.loops.instances {
                self.loops
                    .push(Looper::start(&self.paths, &self.config, n)?);
            }
            Ok(())
        })();
        if let Err(e) = result {
            let _ = self.stop();
            self.error = Some(e.to_string());
            return Err(e);
        }
        Ok(())
    }
    pub fn stop(&mut self) -> Result<()> {
        self.phase = "stopping".into();
        self.effects = None;
        self.pedals = None;
        if let Some((_, thread)) = self.render_job.take() {
            let _ = thread.join();
        }
        self.after_render.clear();
        self.audible = None;
        self.player = None;
        self.pending.clear();
        self.fade = None;
        self.tuner = None;
        self.pitch = json!({});
        self.master_active = false;
        self.master_paused = false;
        let mut errors = vec![];
        if let Some(pedals) = &mut self.pedals {
            match pedals.poll(&self.selection) {
                Ok(actions) => {
                    for action in actions {
                        if let Err(e) = self.dispatch(&action) {
                            self.notify(e.to_string());
                        }
                    }
                }
                Err(e) => {
                    if self.selection.selected.is_loop() {
                        self.status = format!("MIDI: {e}");
                    }
                }
            }
        }
        if let Some(effects) = &mut self.effects {
            effects.poll()?;
        }
        for looper in &mut self.loops {
            if let Err(e) = looper.shutdown() {
                errors.push(e.to_string());
            }
        }
        self.loops.clear();
        self.output = None;
        self.graph = None;
        self.phase = "stopped".into();
        if !errors.is_empty() {
            bail!("{}", errors.join("; "));
        }
        Ok(())
    }
    pub fn notify(&mut self, message: impl Into<String>) {
        self.status = message.into();
        self.notice_until = Instant::now() + Duration::from_secs(4);
    }
    fn looper(&mut self, n: u16) -> Result<&mut Looper> {
        ensure!(n > 0, "Loop non valido");
        self.loops
            .get_mut(n as usize - 1)
            .context("Loop non disponibile")
    }
    pub fn tick(&mut self) -> Result<()> {
        if self.phase == "stopped" || self.phase == "error" {
            return Ok(());
        }
        if let Some(effects) = &mut self.effects {
            effects.poll()?;
        }
        for looper in &mut self.loops {
            if let Err(e) = looper.tick() {
                self.error = Some(e.to_string());
                self.phase = "error".into();
                if let Some(output) = &self.output {
                    output.gain(0.);
                }
                return Err(e);
            }
        }
        if self.phase == "starting"
            && self
                .loops
                .iter()
                .all(|l| l.state.ready && l.state.state >= 0)
        {
            self.phase = "running".into();
            self.configure_sync()?;
        }
        if Instant::now() >= self.next_route {
            self.route()?;
            self.next_route = Instant::now() + Duration::from_millis(100);
        }
        if self
            .render_job
            .as_ref()
            .is_some_and(|(rx, _)| !rx.is_empty())
        {
            let (rx, thread) = self.render_job.take().unwrap();
            let phrase = rx.recv()?;
            let _ = thread.join();
            match phrase {
                Ok(phrase) => {
                    let player = Player::new(
                        "TLZoom_Drums",
                        phrase,
                        self.loops.iter().map(|l| l.spec.osc_port).collect(),
                    )?;
                    player.gain(fx_kit_core::audio::db_gain(self.settings.db));
                    self.player = Some(player);
                    self.route()?;
                    self.configure_sync()?;
                    let frame = self.player.as_ref().unwrap().intro;
                    for (number, action) in std::mem::take(&mut self.after_render) {
                        self.pending.push(Pending {
                            number,
                            frame,
                            action,
                        });
                    }
                    self.player.as_ref().unwrap().start();
                }
                Err(e) => {
                    self.cancel_pending();
                    self.audible = None;
                    self.notify(e.to_string());
                }
            }
        }
        if let Some(player) = &self.player {
            ensure!(
                player.state.alive.load(Ordering::Acquire),
                "Client JACK batteria disconnesso"
            );
            let frame =
                player.position() + self.graph.as_ref().map_or(0, |g| g.buffer() as u64 * 2);
            let mut remaining = vec![];
            for job in std::mem::take(&mut self.pending) {
                if job.frame <= frame {
                    let looper = self.looper(job.number)?;
                    looper.state.record_waiting = false;
                    looper.state.intro_pending = false;
                    looper.apply(&job.action)?;
                } else {
                    remaining.push(job);
                }
            }
            self.pending = remaining;
        }
        if let Some((at, seconds)) = self.fade {
            let gain = if seconds == 0. {
                0.
            } else {
                (1. - at.elapsed().as_secs_f64() / seconds).max(0.)
            };
            if let Some(player) = &self.player {
                player.gain(fx_kit_core::audio::db_gain(self.settings.db) * gain);
            }
            if gain == 0. {
                self.player = None;
                self.fade = None;
                self.configure_sync()?;
            }
        }
        self.tuner_leases
            .retain(|_, expiry| *expiry > Instant::now());
        if self.tuner_leases.is_empty() {
            self.tuner = None;
            self.pitch = json!({});
        }
        if let Some(tuner) = &mut self.tuner {
            while let Ok(sample) = tuner.samples.pop() {
                self.tuner_samples.push(sample);
            }
            if self.tuner_samples.len() >= 8192 {
                let start = self.tuner_samples.len() - 8192;
                self.pitch = serde_json::to_value(fx_kit_core::pitch::detect(
                    &self.tuner_samples[start..],
                    tuner.rate as f64,
                    55.,
                    1400.,
                ))?;
                self.tuner_samples.clear();
            }
        }
        Ok(())
    }
    fn configure_sync(&mut self) -> Result<()> {
        let settings = self.audible.as_ref().unwrap_or(&self.settings);
        let meter = self.library.patterns[&settings.pattern].meter;
        let enabled = self.settings.quantized || self.master_active;
        for l in &mut self.loops {
            if l.state.ready {
                l.sync(enabled, settings.tempo, meter, self.player.is_some())?;
            }
        }
        if let Some(player) = &self.player {
            player.sync(enabled);
        }
        Ok(())
    }
    fn start_drums(&mut self) -> Result<()> {
        ensure!(
            self.render_job.is_none(),
            "Attendi la preparazione della batteria"
        );
        self.cancel_pending();
        self.player = None;
        self.fade = None;
        let rate = self.graph.as_ref().context("JACK non disponibile")?.rate();
        let library = self.library.clone();
        let settings = self.settings.clone();
        self.audible = Some(settings.clone());
        let (tx, rx) = crossbeam_channel::bounded(1);
        let thread = std::thread::Builder::new()
            .name("FX-Kit drum renderer".into())
            .spawn(move || {
                let _ = tx.send(library.render(&settings, rate));
            })?;
        self.render_job = Some((rx, thread));
        Ok(())
    }
    fn cancel_pending(&mut self) {
        self.after_render.clear();
        self.pending.clear();
        for l in &mut self.loops {
            l.state.record_waiting = false;
            l.state.intro_pending = false;
        }
    }
    fn transport(&mut self, master: bool, action: &str) -> Result<()> {
        ensure!(
            ["start", "pause", "stop", "toggle"].contains(&action),
            "Comando trasporto non valido"
        );
        let action = if action == "toggle" {
            if self.player.is_some() || self.loops.iter().any(|l| matches!(l.state.state, 2..=5)) {
                "stop"
            } else {
                "start"
            }
        } else {
            action
        };
        self.cancel_pending();
        match action {
            "start" => {
                if master && self.master_paused {
                    self.master_paused = false;
                    for l in &mut self.loops {
                        l.master_resume()?;
                    }
                    if let Some(p) = &self.player {
                        p.pause(false);
                    }
                    self.configure_sync()?;
                    return Ok(());
                }
                self.master_active = master;
                self.master_paused = false;
                if master {
                    for l in &mut self.loops {
                        l.master_pause()?;
                    }
                }
                self.start_drums()?;
                if master {
                    for l in &self.loops {
                        if l.state.loop_seconds > 0. {
                            self.after_render.push((l.spec.number, "restart".into()));
                        }
                    }
                }
            }
            "pause" => {
                if master {
                    self.master_paused = !self.master_paused;
                    for l in &mut self.loops {
                        if self.master_paused {
                            l.master_pause()?;
                        } else {
                            l.master_resume()?;
                        }
                    }
                    if let Some(p) = &self.player {
                        p.pause(self.master_paused);
                    }
                } else if let Some(p) = &self.player {
                    p.pause(!p.state.paused.load(Ordering::Acquire));
                }
            }
            "stop" => {
                if let Some((_, thread)) = self.render_job.take() {
                    let _ = thread.join();
                    self.audible = None;
                }
                if master {
                    self.master_active = false;
                    self.master_paused = false;
                    for l in &mut self.loops {
                        l.begin_fade("pause", self.settings.stop_fade_seconds)?;
                    }
                }
                if let Some(player) = &self.player {
                    player.pause(false);
                    self.fade = Some((Instant::now(), self.settings.stop_fade_seconds));
                }
                self.configure_sync()?;
            }
            _ => unreachable!(),
        }
        Ok(())
    }
    fn loop_action(&mut self, number: u16, action: &str) -> Result<()> {
        let seconds = self.settings.stop_fade_seconds;
        let l = self.looper(number)?;
        if l.state.record_waiting {
            l.state.record_waiting = false;
            l.state.intro_pending = false;
            self.pending.retain(|j| j.number != number);
            self.after_render.retain(|(n, _)| *n != number);
            return Ok(());
        }
        let empty = l.state.loop_seconds <= 0. || l.state.state == 0;
        let state = l.state.state;
        let wait = l.state.wait_loop;
        if self.settings.quantized && action == "record_play" && !matches!(state, 1..=3 | 5) {
            if empty && (self.player.is_none() || !wait) {
                self.start_drums()?;
                self.after_render.push((number, "record".into()));
                let l = self.looper(number)?;
                l.state.record_waiting = true;
                l.state.intro_pending = true;
                return Ok(());
            }
            if let Some(p) = &self.player {
                ensure!(
                    !p.state.paused.load(Ordering::Acquire) && self.fade.is_none(),
                    "Avvia la batteria prima del REC Sync"
                );
                let position = p.position();
                let lead = self.graph.as_ref().unwrap().buffer() as u64 * 3;
                let frame = if position < p.intro {
                    p.intro
                } else {
                    let reference = self
                        .loops
                        .iter()
                        .filter(|l| matches!(l.state.state, 4 | 5) && l.state.loop_seconds > 0.)
                        .map(|l| l.state.loop_seconds)
                        .fold(0., f64::max);
                    let cycle = if empty {
                        if reference > 0. {
                            (reference * p.rate as f64).round() as u64
                        } else {
                            p.frames
                        }
                    } else {
                        (p.rate as f64 * 60. / p.tempo as f64 * p.meter as f64).round() as u64
                    };
                    p.intro + (position + lead - p.intro).div_ceil(cycle) * cycle
                };
                self.pending.push(Pending {
                    number,
                    frame,
                    action: if empty {
                        "record".into()
                    } else {
                        "restart".into()
                    },
                });
                let l = self.looper(number)?;
                l.state.record_waiting = true;
                l.state.intro_pending = empty;
                return Ok(());
            }
        }
        self.looper(number)?.action(action, seconds)
    }
    fn route(&mut self) -> Result<()> {
        let Some(graph) = &self.graph else {
            return Ok(());
        };
        let ports = graph.read();
        let input = if self.preferences.direct_input.is_empty() {
            physical_pairs(&ports, true)
                .first()
                .cloned()
                .unwrap_or_default()
        } else {
            self.preferences.direct_input.clone()
        };
        let outputs = if !self.preferences.direct_outputs.is_empty() {
            self.preferences.direct_outputs.clone()
        } else if !self.preferences.direct_output.is_empty() {
            vec![self.preferences.direct_output.clone()]
        } else {
            physical_pairs(&ports, false)
                .first()
                .cloned()
                .into_iter()
                .collect()
        };
        let mut wanted = BTreeSet::new();
        let mut owned_inputs = BTreeSet::new();
        let mut owned_outputs = BTreeSet::new();
        let mut processed = input.clone();
        if let Some(effects) = &self.effects
            && let Some(profile) = self.config.effect_control.devices.get(&effects.view.device)
            && !profile.audio_editor.is_null()
        {
            let strings = |key: &str| {
                profile.audio_editor[key]
                    .as_array()
                    .map(|a| {
                        a.iter()
                            .filter_map(|v| v.as_str().map(str::to_owned))
                            .collect::<Vec<_>>()
                    })
                    .unwrap_or_default()
            };
            let ins = strings("input_channels");
            let outs = strings("outputs");
            add_pairs(&mut wanted, &input, &ins);
            owned_inputs.extend(ins);
            processed = outs;
        }
        let Some(output) = &self.output else {
            return Ok(());
        };
        let mix = output.inputs();
        for l in &self.loops {
            let ins = client_ports(&ports, &l.spec.client, false)
                .into_iter()
                .filter(|n| n.contains("common_in"))
                .collect::<Vec<_>>();
            let outs = client_ports(&ports, &l.spec.client, true)
                .into_iter()
                .filter(|n| n.contains("common_out"))
                .collect::<Vec<_>>();
            add_pairs(&mut wanted, &processed, &ins);
            add_pairs(&mut wanted, &outs, &mix);
            owned_inputs.extend(ins);
            owned_outputs.extend(outs);
        }
        if self.preferences.monitor_enabled {
            add_pairs(&mut wanted, &processed, &mix);
        }
        if let Some(p) = &self.player {
            let out = client_ports(&ports, &p.name, true);
            if !self.preferences.bypassed_sources.contains(&p.name) {
                add_pairs(&mut wanted, &out, &mix);
            }
            owned_outputs.extend(out);
        }
        if self.tuner.is_some() {
            let ins = client_ports(&ports, "FXKit_Rust_Tuner", false);
            add_pairs(&mut wanted, &processed, &ins);
            owned_inputs.extend(ins);
        }
        owned_inputs.extend(mix);
        let out = output.outputs();
        owned_outputs.extend(out.clone());
        for pair in outputs {
            let mut target = pair.clone();
            if self.preferences.output_channel_swaps.contains(&pair) {
                target.reverse();
            }
            add_pairs(&mut wanted, &out, &target);
        }
        graph.reconcile(&wanted, &owned_inputs, &owned_outputs)?;
        output.gain(if self.phase == "error" { 0. } else { 1. });
        Ok(())
    }
    pub fn snapshot(&self) -> Result<Snapshot> {
        let loops = self
            .loops
            .iter()
            .map(|l| l.state.clone())
            .collect::<Vec<_>>();
        let (position, duration) = self.player.as_ref().map_or((0., 0.), Player::progress);
        let p = self.player.as_ref();
        let playing = p.is_some_and(|p| !p.state.paused.load(Ordering::Acquire));
        let tempo = p.map_or(self.settings.tempo, |p| p.tempo);
        let meter = p.map_or(self.library.patterns[&self.settings.pattern].meter, |p| {
            p.meter
        });
        let reference = loops
            .iter()
            .filter(|l| l.loop_seconds > 0.)
            .max_by(|a, b| a.loop_seconds.total_cmp(&b.loop_seconds));
        let master=reference.map_or(json!({"loop_pos":position,"loop_seconds":duration,"state":if playing{4}else{14},"paused":self.master_paused}),|l|json!({"loop_pos":l.loop_pos,"loop_seconds":l.loop_seconds,"state":l.state,"paused":self.master_paused}));
        let settings = self.settings.clone();
        let clock = serde_json::to_value(fx_kit_core::clock::beat_clock(
            position,
            duration,
            tempo,
            meter,
            playing,
            p.map(|p| p.bars),
        ))?;
        Ok(Snapshot {
            ready: self.phase == "running",
            selected: self.selection.selected.clone(),
            loops,
            master,
            drums: DrumState {
                settings,
                clock,
                activity: if self.render_job.is_some() {
                    "starting"
                } else if p.is_none() {
                    "stopped"
                } else if playing {
                    "playing"
                } else {
                    "paused"
                }
                .into(),
                output_db: p.map(Player::output_db),
            },
            effects: self
                .effects
                .as_ref()
                .map(|e| e.view.clone())
                .unwrap_or_default(),
            scenes: SceneStore::new(&self.paths.root)?.entries()?,
            status: self.status.clone(),
            engine: json!({"phase":self.phase,"error":self.error,"runtime":"rust"}),
            tuner: self.pitch.clone(),
            connections: json!({"audio_ready":self.phase=="running","chocolate_connected":self.pedals.as_ref().is_some_and(|p|p.connected())}),
            ..Snapshot::default()
        })
    }
    pub fn catalog(&self) -> Result<Catalog> {
        let (kits, patterns) = self.library.choices();
        let mut chocolate = vec![];
        for context in &self.selection.contexts {
            let mut selected = self.selection.clone();
            selected.selected = context.clone();
            chocolate.push(Legend {
                context: context.clone(),
                gestures: selected.gesture_bindings()?,
            });
        }
        Ok(Catalog {
            instances: self.config.loops.instances,
            loop_columns: self.config.loops.instances,
            kits,
            patterns,
            devices: self
                .config
                .effect_control
                .devices
                .iter()
                .map(|(id, p)| Device {
                    id: id.clone(),
                    label: p.label.clone(),
                    native_editor: !p.native_editor.is_null(),
                })
                .collect(),
            fills: vec![0, 2, 4, 8, 12, 16],
            chocolate,
            contexts: self
                .selection
                .contexts
                .iter()
                .map(|c| ContextItem {
                    id: c.clone(),
                    label: c.label(),
                })
                .collect(),
            desktop_editors: true,
        })
    }
    pub fn routing(&self) -> Result<Routing> {
        let graph = self.graph.as_ref().context("JACK non disponibile")?;
        let ports = graph.read();
        let mut endpoints = vec![];
        for (role, output) in [("input", true), ("output", false)] {
            for names in physical_pairs(&ports, output) {
                let active = if output {
                    self.preferences.direct_input == names
                } else {
                    self.preferences.direct_outputs.contains(&names)
                        || self.preferences.direct_output == names
                };
                endpoints.push(Endpoint {
                    role: role.into(),
                    label: names.join(" / "),
                    active,
                    db: None,
                    channels_reversed: self.preferences.output_channel_swaps.contains(&names),
                    ports: names,
                });
            }
        }
        Ok(Routing {
            ports: ports
                .iter()
                .map(|(n, p)| Ok((n.clone(), serde_json::to_value(p)?)))
                .collect::<Result<_>>()?,
            matrix: serde_json::to_value(&ports)?,
            endpoints,
            monitor: self.preferences.monitor_enabled,
            bypass_sources: vec![json!({"client":"TLZoom_Drums","label":"Batteria"})],
            ..Routing::default()
        })
    }
    pub fn command(&mut self, value: Value) -> Result<()> {
        match value["kind"].as_str() {
            Some("engine-start") => return self.start(),
            Some("engine-stop") => return self.stop(),
            Some("shutdown") => {
                self.shutdown = true;
                return Ok(());
            }
            _ => {}
        }
        ensure!(self.phase == "running", "Il motore audio non è attivo");
        let command: Command = serde_json::from_value(value)?;
        match command {
            Command::Loop { r#loop, action } => {
                self.loop_action(r#loop, &action)?;
                self.selection.selected = Context::Number(r#loop);
            }
            Command::LoopVolume { r#loop, db } => self.looper(r#loop)?.set_volume(db)?,
            Command::LoopPan { r#loop, pan } => self.looper(r#loop)?.set_pan(pan)?,
            Command::LoopRecordMode { r#loop, enabled } => {
                self.looper(r#loop)?.record_mode(enabled)?
            }
            Command::Master { action } => self.transport(true, &action)?,
            Command::Drums { action } => self.transport(false, &action)?,
            Command::Context { context } => {
                ensure!(
                    self.selection.contexts.contains(&context),
                    "Contesto non valido"
                );
                self.selection.selected = context;
            }
            Command::Chocolate {
                letter,
                held,
                context,
            } => {
                ensure!(
                    context == self.selection.selected,
                    "Il contesto Chocolate è cambiato"
                );
                let binding = self
                    .selection
                    .gesture_bindings()?
                    .into_iter()
                    .find(|g| g.letter == letter && g.held == held && g.available)
                    .context("Comando Chocolate non assegnato")?;
                if let Some(action) = binding.action {
                    self.dispatch(&action)?;
                }
            }
            Command::DrumSettings { settings } => {
                let object = settings.as_object().context("Impostazioni non valide")?;
                ensure!(!object.is_empty(), "Impostazioni vuote");
                let mut merged = serde_json::to_value(&self.settings)?;
                for (k, v) in object {
                    ensure!(merged.get(k).is_some(), "Impostazione sconosciuta");
                    merged[k] = v.clone();
                }
                if object.contains_key("pattern") && !object.contains_key("tempo") {
                    let pattern = merged["pattern"].as_str().context("Pattern non valido")?;
                    merged["tempo"] = json!(
                        self.library
                            .patterns
                            .get(pattern)
                            .context("Pattern non disponibile")?
                            .tempo
                    );
                }
                let updated: DrumSettings = serde_json::from_value(merged)?;
                self.library.validate(&updated)?;
                atomic_json(&self.paths.drum_file(), &updated)?;
                self.settings = updated;
                if let Some(p) = &self.player {
                    p.gain(fx_kit_core::audio::db_gain(self.settings.db));
                }
                self.configure_sync()?;
            }
            Command::Scene {
                action,
                name,
                confirmed,
            } => match action.as_str() {
                "new" => {}
                "save" => {
                    self.capture_scene(&name)?;
                }
                "load" => self.load_scene(&name)?,
                "delete" => {
                    ensure!(confirmed, "Conferma l’eliminazione");
                    let id = self.scene_id(&name)?;
                    SceneStore::new(&self.paths.root)?.delete(&id)?;
                }
                _ => bail!("Comando salvataggio non valido"),
            },
            Command::Device { device, target } => {
                ensure!(target == "pre", "Attiva prima POST FX");
                self.effects
                    .as_mut()
                    .context("Effetti non disponibili")?
                    .select(&device)?;
                self.preferences.device = device;
                self.paths.save_preferences(&self.preferences)?;
            }
            Command::Effect { command, target } => {
                ensure!(target == "pre", "Attiva prima POST FX");
                self.effects
                    .as_mut()
                    .context("Effetti non disponibili")?
                    .enqueue(command)?;
            }
            Command::NativeEditor { target } => {
                ensure!(target == "pre", "Attiva prima POST FX");
                self.effects
                    .as_mut()
                    .context("Effetti non disponibili")?
                    .open_native()?;
            }
            Command::Monitor { enabled } => {
                self.preferences.monitor_enabled = enabled;
                self.save_routing()?;
            }
            Command::Routing {
                ports,
                role,
                enabled,
            } => {
                ensure!(ports.len() <= 2, "Porte non valide");
                let routing = self.routing()?;
                ensure!(
                    ports.is_empty()
                        || routing
                            .endpoints
                            .iter()
                            .any(|e| e.role == role && e.ports == ports),
                    "Endpoint non disponibile"
                );
                match role.as_str() {
                    "input" => self.preferences.direct_input = ports,
                    "output" => {
                        ensure!(!ports.is_empty(), "Scegli un’uscita");
                        if !enabled.unwrap_or(true) {
                            self.preferences.direct_outputs.retain(|p| *p != ports);
                        } else if !self.preferences.direct_outputs.contains(&ports) {
                            self.preferences.direct_outputs.push(ports);
                        }
                    }
                    _ => bail!("Ruolo audio non valido"),
                };
                self.save_routing()?;
            }
            Command::OutputOrder { ports, reversed } => {
                ensure!(
                    self.routing()?
                        .endpoints
                        .iter()
                        .any(|e| e.role == "output" && e.ports == ports),
                    "Uscita non disponibile"
                );
                self.preferences
                    .output_channel_swaps
                    .retain(|p| *p != ports);
                if reversed {
                    self.preferences.output_channel_swaps.push(ports);
                }
                self.save_routing()?;
            }
            Command::JackConnection { pairs, enabled } => {
                let graph = self.graph.as_ref().unwrap();
                let ports = graph.read();
                ensure!(
                    !pairs.is_empty() && pairs.len() <= 2,
                    "Coppie JACK non valide"
                );
                for pair in &pairs {
                    ensure!(pair.len() == 2, "Coppia JACK non valida");
                    let a = ports.get(&pair[0]).context("Sorgente non disponibile")?;
                    let b = ports
                        .get(&pair[1])
                        .context("Destinazione non disponibile")?;
                    ensure!(
                        a.audio && a.output && b.audio && !b.output,
                        "Direzione audio non valida"
                    );
                }
                for pair in pairs {
                    if enabled {
                        graph.connect(&pair[0], &pair[1])?;
                    } else {
                        graph.disconnect(&pair[0], &pair[1])?;
                    }
                }
            }
            Command::Bypass { client, enabled } => {
                ensure!(client == "TLZoom_Drums", "Modulo non disponibile");
                self.preferences.bypassed_sources.retain(|c| *c != client);
                if enabled {
                    self.preferences.bypassed_sources.push(client);
                }
                self.save_routing()?;
            }
            Command::Tuner { client, enabled } => {
                ensure!(
                    !client.is_empty() && client.len() <= 64,
                    "Client tuner non valido"
                );
                if enabled {
                    self.tuner_leases
                        .insert(client, Instant::now() + Duration::from_secs(10));
                    if self.tuner.is_none() {
                        self.tuner = Some(Capture::new("FXKit_Rust_Tuner")?);
                        self.route()?;
                    }
                } else {
                    self.tuner_leases.remove(&client);
                }
            }
            _ => bail!("Adapter Rust per questo comando ancora da completare"),
        }
        self.notify("Comando eseguito");
        Ok(())
    }
    fn save_routing(&mut self) -> Result<()> {
        self.paths.save_preferences(&self.preferences)?;
        self.route()
    }
    pub fn dispatch(&mut self, text: &str) -> Result<()> {
        let commands = self.selection.dispatch(text)?;
        for command in commands {
            match command.target {
                Context::Number(n) if n > 0 => {
                    if command.action == "loop-record-toggle" {
                        let enabled = !self.looper(n)?.state.wait_loop;
                        self.looper(n)?.record_mode(enabled)?;
                    } else {
                        self.loop_action(n, &command.action)?;
                    }
                }
                _ => {
                    if let Some(action) = command.action.strip_prefix("master:") {
                        self.transport(true, action)?;
                    } else if let Some(action) = command.action.strip_prefix("drums:") {
                        self.transport(false, action)?;
                    } else if let Some(action) = command.action.strip_prefix("editor:") {
                        self.effects
                            .as_mut()
                            .context("Effetti non disponibili")?
                            .enqueue(json!({"op":action}))?;
                    } else {
                        bail!("Adapter comando non disponibile: {}", command.action);
                    }
                }
            }
        }
        Ok(())
    }
    fn scene_id(&self, name: &str) -> Result<String> {
        SceneStore::new(&self.paths.root)?
            .entries()?
            .into_iter()
            .find(|e| e.name == name || e.scene == name)
            .map(|e| e.scene)
            .context("Salvataggio non disponibile")
    }
    fn capture_to(&mut self, folder: &std::path::Path) -> Result<()> {
        ensure!(
            self.pending.is_empty()
                && self.fade.is_none()
                && self
                    .loops
                    .iter()
                    .all(|l| !l.busy() && !matches!(l.state.state, 1..=3 | 5)),
            "Attendi la fine di REC, DUB o sfumature"
        );
        fs::create_dir_all(folder)?;
        for l in &mut self.loops {
            l.capture(&folder.join(format!("loop-{}.slsess", l.spec.number)))?;
        }
        let settings = Settings {
            version: 1,
            instances: self.config.loops.instances,
            drums: self.settings.clone(),
            effects: None,
            additional: BTreeMap::new(),
        };
        atomic_json(&folder.join("scene.json"), &settings)
    }
    fn capture_scene(&mut self, name: &str) -> Result<String> {
        let store = SceneStore::new(&self.paths.root)?;
        let staging = tempfile::tempdir_in(&store.root)?;
        self.capture_to(staging.path())?;
        store.publish(name, staging.path())
    }
    fn load_scene(&mut self, name: &str) -> Result<()> {
        ensure!(
            self.player.is_none()
                && self.render_job.is_none()
                && self.pending.is_empty()
                && self
                    .loops
                    .iter()
                    .all(|l| matches!(l.state.state, 0 | 14) && !l.busy()),
            "Ferma il Master prima di caricare"
        );
        let store = SceneStore::new(&self.paths.root)?;
        let id = self.scene_id(name)?;
        let (folder, settings) = store.validate(&id, self.config.loops.instances)?;
        self.library.validate(&settings.drums)?;
        let recovery = store
            .root
            .join(".recovery")
            .join(format!("pre-load-{}", uuid::Uuid::new_v4().simple()));
        self.capture_to(&recovery)?;
        let original = self.settings.clone();
        let result = (|| -> Result<()> {
            for l in &mut self.loops {
                if l.spec.number <= settings.instances {
                    l.load(&folder.join(format!("loop-{}.slsess", l.spec.number)))?;
                } else {
                    l.action("clear", 0.)?;
                }
            }
            self.settings = settings.drums;
            atomic_json(&self.paths.drum_file(), &self.settings)?;
            self.configure_sync()?;
            Ok(())
        })();
        if let Err(e) = result {
            let mut failures = vec![];
            for l in &mut self.loops {
                if let Err(error) = l.load(&recovery.join(format!("loop-{}.slsess", l.spec.number)))
                {
                    failures.push(error.to_string());
                }
            }
            self.settings = original;
            atomic_json(&self.paths.drum_file(), &self.settings)?;
            bail!(
                "Caricamento fallito: {e}; recupero: {}",
                if failures.is_empty() {
                    "ripristinato".into()
                } else {
                    failures.join("; ")
                }
            );
        }
        Ok(())
    }
    pub fn export(&self, name: &str, path: &std::path::Path) -> Result<()> {
        let id = self.scene_id(name)?;
        SceneStore::new(&self.paths.root)?.export(&id, path, self.config.loops.instances)
    }
    pub fn import(&self, path: &std::path::Path) -> Result<String> {
        SceneStore::new(&self.paths.root)?.import(path, self.config.loops.instances)
    }
}
impl Drop for Engine {
    fn drop(&mut self) {
        let _ = self.stop();
    }
}
pub fn physical_pairs(ports: &Ports, output: bool) -> Vec<Vec<String>> {
    let mut clients: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for (name, p) in ports {
        if p.audio && p.physical && p.output == output {
            clients
                .entry(name.split(':').next().unwrap_or("").into())
                .or_default()
                .push(name.clone());
        }
    }
    clients
        .into_values()
        .flat_map(|names| names.chunks(2).map(<[String]>::to_vec).collect::<Vec<_>>())
        .collect()
}
fn add_pairs(wanted: &mut BTreeSet<(String, String)>, sources: &[String], targets: &[String]) {
    if sources.is_empty() || targets.is_empty() {
        return;
    }
    for (i, target) in targets.iter().enumerate() {
        wanted.insert((sources[i.min(sources.len() - 1)].clone(), target.clone()));
    }
}
