//! Shared application owner for native desktop, browser, CLI and pedal commands.
use crate::outputs::db as output_db;
use crate::routing::{add_pairs, selected_input, selected_outputs};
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
    pitch::Pitch,
    scenes::{SceneStore, Settings, atomic_json},
};
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    sync::atomic::Ordering,
    time::{Duration, Instant},
};

/// Automatic restarts of a SooperLooper that fails before becoming ready.
const LOOP_START_RETRIES: u8 = 3;

struct Pending {
    number: u16,
    /// Drum frame at which the command is sent (may lead the musical boundary).
    frame: u64,
    /// Musical boundary the loop restarts on, for the countdown.
    boundary: u64,
    action: String,
}
type RenderJob = (
    crossbeam_channel::Receiver<Result<crate::drums::Phrase>>,
    std::thread::JoinHandle<()>,
);
pub struct Engine {
    effects: Option<crate::effects::Controller>,
    #[cfg(unix)]
    bridges: Option<crate::bridges::Bridges>,
    pedals: Option<crate::pedals::Pedals>,
    racks: BTreeMap<String, crate::effects::rack::Rack>,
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
    output_stages: BTreeMap<Vec<String>, GainStage>,
    matrix: crate::matrix::Matrix,
    player: Option<Player>,
    settings: DrumSettings,
    preferences: Preferences,
    pending: Vec<Pending>,
    fade: Option<(Instant, f64)>,
    render_job: Option<RenderJob>,
    after_render: Vec<(u16, String)>,
    realign: BTreeSet<u16>,
    /// Restarts of each SooperLooper that failed before becoming ready.
    loop_restarts: BTreeMap<u16, u8>,
    hold_deadline: Option<Instant>,
    audible: Option<DrumSettings>,
    master_active: bool,
    master_paused: bool,
    next_route: Instant,
    routing_error: Option<String>,
    notice: Option<(Instant, String)>,
    tuner: Option<Capture>,
    tuner_leases: BTreeMap<String, Instant>,
    tuner_samples: Vec<f64>,
    pitch: Option<Pitch>,
    routing_candidate: Vec<String>,
    #[cfg(windows)]
    pub jack: Option<crate::runtime::WindowsJack>,
    #[cfg(windows)]
    audio_stall: Option<Instant>,
}
impl Engine {
    pub fn new(paths: Paths) -> Result<Self> {
        let config = paths.prepare()?;
        let library = Library::read(&paths.drum_assets())?;
        let settings = paths.drum_settings()?;
        library.validate(&settings)?;
        let preferences = paths.preferences()?;
        let selection = Selection::new(config.loops.clone())?;
        Ok(Self {
            effects: None,
            pedals: None,
            racks: BTreeMap::new(),
            #[cfg(unix)]
            bridges: None,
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
            output_stages: BTreeMap::new(),
            matrix: crate::matrix::Matrix::default(),
            player: None,
            settings,
            preferences,
            pending: vec![],
            fade: None,
            render_job: None,
            after_render: vec![],
            realign: BTreeSet::new(),
            loop_restarts: BTreeMap::new(),
            hold_deadline: None,
            audible: None,
            master_active: false,
            master_paused: false,
            next_route: Instant::now(),
            routing_error: None,
            notice: None,
            tuner: None,
            tuner_leases: BTreeMap::new(),
            tuner_samples: vec![],
            routing_candidate: vec![],
            pitch: None,
            #[cfg(windows)]
            jack: None,
            #[cfg(windows)]
            audio_stall: None,
        })
    }
    pub fn start(&mut self) -> Result<()> {
        let result = self.start_once();
        // A JACK server whose driver stopped refuses new clients: restart the
        // server started by FX-Kit once, then retry.
        #[cfg(windows)]
        if result.is_err()
            && !crate::runtime::jack_probe()
            && let Some(jack) = self.jack.as_mut()
        {
            jack.terminate()?;
            jack.launch()?;
            return self.start_once();
        }
        result
    }
    fn start_once(&mut self) -> Result<()> {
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
            self.pedals = Some(crate::pedals::Pedals::new(
                names,
                self.config
                    .extra
                    .get("pedal_allow_virtual")
                    .and_then(Value::as_bool)
                    .unwrap_or(false),
            ));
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
            #[cfg(unix)]
            if crate::isolated::directory().is_none() {
                self.bridges = Some(crate::bridges::Bridges::new(
                    &self.config,
                    &self.preferences,
                ));
            }
            self.output = Some(GainStage::new("FXKit_Rust_Output")?);
            if self.config.loops.looper_post_fx {
                for n in 1..=self.config.loops.instances {
                    self.racks.insert(
                        n.to_string(),
                        crate::effects::rack::Rack::new(
                            &self.paths,
                            &self.config,
                            &n.to_string(),
                            n,
                        )?,
                    );
                }
                self.racks.insert(
                    "drums".into(),
                    crate::effects::rack::Rack::new(
                        &self.paths,
                        &self.config,
                        "drums",
                        self.config.loops.instances + 1,
                    )?,
                );
            }

            // Windows JACK registers the looper clients one at a time during startup.
            let initial = if cfg!(windows) {
                1
            } else {
                self.config.loops.instances
            };
            self.loop_restarts.clear();
            for n in 1..=initial {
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
        self.routing_error = None;
        self.racks.clear();
        #[cfg(unix)]
        {
            self.bridges = None;
        }
        self.effects = None;
        self.pedals = None;
        if let Some((_, thread)) = self.render_job.take() {
            let _ = thread.join();
        }
        self.after_render.clear();
        self.realign.clear();
        self.hold_deadline = None;
        self.audible = None;
        self.player = None;
        self.pending.clear();
        self.fade = None;
        self.tuner = None;
        self.tuner_leases.clear();
        self.tuner_samples.clear();
        self.pitch = None;
        self.master_active = false;
        self.master_paused = false;
        let mut errors = vec![];
        for looper in &mut self.loops {
            if let Err(e) = looper.shutdown() {
                errors.push(e.to_string());
            }
        }
        self.loops.clear();
        self.matrix = crate::matrix::Matrix::default();
        self.output_stages.clear();
        self.output = None;
        self.graph = None;
        self.phase = "stopped".into();
        if !errors.is_empty() {
            bail!("{}", errors.join("; "));
        }
        Ok(())
    }
    /// Restarts JACK and the engine when the Windows audio driver has stopped
    /// for three seconds (e.g. after the output device was reset).
    #[cfg(windows)]
    fn recover_jack(&mut self) -> bool {
        let now = Instant::now();
        if !self.graph.as_ref().is_some_and(Graph::stalled) {
            self.audio_stall = None;
            return false;
        }
        let since = *self.audio_stall.get_or_insert(now);
        if now.duration_since(since) < Duration::from_secs(3) {
            return false;
        }
        self.audio_stall = None;
        let result = match self.jack.as_mut() {
            Some(jack) => jack.terminate(),
            None => Err(anyhow::anyhow!(crate::runtime::EXTERNAL_JACK_STALLED)),
        };
        if let Err(e) = result {
            let _ = self.stop();
            self.error = Some(e.to_string());
            self.notify(e.to_string());
            return true;
        }
        let _ = self.stop();
        let result = self
            .jack
            .as_mut()
            .map_or(Ok(()), crate::runtime::WindowsJack::launch)
            .and_then(|()| self.start());
        match result {
            Ok(()) => self.notify("Driver audio fermo: JACK riavviato"),
            Err(e) => {
                self.error = Some(e.to_string());
                self.notify(format!("Riavvio audio non riuscito: {e}"));
            }
        }
        true
    }
    pub fn notify(&mut self, message: impl Into<String>) {
        self.notice = Some((Instant::now() + Duration::from_secs(4), message.into()));
    }
    /// Rate, Sync bar and loop memory used to fit an imported loop.
    pub fn loop_audio_plan(
        &mut self,
        number: u16,
        import: bool,
    ) -> Result<crate::loop_audio::Plan> {
        ensure!(self.phase == "running", "Avvia il motore");
        let rate = self.graph.as_ref().context("JACK non disponibile")?.rate();
        let l = self.looper(number)?;
        ensure!(
            !import || (!l.busy() && !l.state.record_waiting && matches!(l.state.state, 0 | 14)),
            "Ferma il loop prima di importare"
        );
        let settings = self.audible.as_ref().unwrap_or(&self.settings);
        let meter = self.library.patterns[&settings.pattern].meter;
        let tempo = self.player.as_ref().map_or(settings.tempo, |p| p.tempo);
        let sync = self.settings.quantized || self.master_active;
        let folder = self.paths.root.join("state/loop-audio");
        std::fs::create_dir_all(&folder)?;
        Ok(crate::loop_audio::Plan {
            rate,
            bar: (sync && tempo > 0).then(|| {
                (f64::from(rate) * 60. / f64::from(tempo) * f64::from(meter)).round() as usize
            }),
            // A little headroom below SooperLooper's loop memory.
            max_frames: (self.config.loop_seconds as usize * rate as usize)
                .saturating_sub(rate as usize / 10),
            folder,
        })
    }
    pub fn import_loop_audio(&mut self, number: u16, wav: &std::path::Path) -> Result<()> {
        self.looper(number)?.load_audio(wav)
    }
    pub fn export_loop_audio(&mut self, number: u16, wav: &std::path::Path) -> Result<()> {
        self.looper(number)?.save_audio(wav)
    }
    /// Merges and validates drum settings, shared by the Sync button and Chocolate.
    fn update_drum_settings(&mut self, settings: &Value) -> Result<()> {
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
        Ok(())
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
        #[cfg(windows)]
        if self.recover_jack() {
            return Ok(());
        }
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
            if let Some(report) = self.pedals.as_mut().and_then(|p| p.take_report()) {
                self.notify(report.unwrap_or_else(|e| e));
            }
        }
        let notice = if let Some(effects) = &mut self.effects {
            let previous = effects.view.error.clone();
            effects.poll()?;
            effects
                .view
                .error
                .clone()
                .filter(|e| Some(e) != previous.as_ref())
        } else {
            None
        };
        if let Some(notice) = notice {
            self.notify(notice);
        }
        #[cfg(unix)]
        if let Some(bridges) = &mut self.bridges
            && let Some(graph) = &self.graph
        {
            let profile = self
                .effects
                .as_ref()
                .and_then(|e| self.config.effect_control.devices.get(&e.view.device));
            let result = bridges.tick(&self.paths, &self.config, profile, &graph.read());
            let primary = bridges.primary.clone();
            let inputs = bridges.inputs.clone();
            if let Err(e) = result {
                self.notify(e.to_string());
            }
            if std::env::var_os("FX_KIT_HEADLESS").is_some() {
                let mut changed = false;
                if let Some(primary) = primary
                    && self
                        .preferences
                        .extra
                        .get("capture_device")
                        .and_then(Value::as_str)
                        != Some(&primary)
                {
                    self.preferences
                        .extra
                        .insert("capture_device".into(), json!(primary));
                    changed = true;
                }
                if !self.preferences.input_selection_set
                    && inputs.len() == 1
                    && let Some(ports) = inputs[0]["ports"].as_array()
                {
                    self.preferences.direct_input = ports
                        .iter()
                        .filter_map(Value::as_str)
                        .map(str::to_owned)
                        .collect();
                    self.preferences.input_selection_set = true;
                    changed = true;
                }
                if changed {
                    self.paths.save_preferences(&self.preferences)?;
                }
            }
        }
        for rack in self.racks.values_mut() {
            if let Some(controller) = &mut rack.controller {
                controller.poll()?;
            }
        }
        let mut notices = vec![];
        for looper in &mut self.loops {
            // Only a lost or unresponsive SooperLooper silences the output.
            if let Err(mut e) = looper.tick() {
                // A SooperLooper that never became ready, e.g. refused by JACK
                // during a startup xrun, is started again with its session.
                let number = looper.spec.number;
                let restarts = self.loop_restarts.entry(number).or_insert(0);
                if !looper.state.ready && *restarts < LOOP_START_RETRIES {
                    *restarts += 1;
                    notices.push(format!(
                        "Loop {number} · avvio non riuscito ({e}): nuovo tentativo {restarts}/{LOOP_START_RETRIES}"
                    ));
                    match looper.restart(&self.paths, &self.config) {
                        Ok(()) => continue,
                        Err(error) => e = error,
                    }
                }
                self.error = Some(e.to_string());
                self.phase = "error".into();
                if let Some(output) = &self.output {
                    output.gain(0.);
                }
                return Err(e);
            }
            notices.extend(looper.take_notices());
        }
        for notice in notices {
            self.notify(notice);
        }
        if self.phase == "starting"
            && self
                .loops
                .iter()
                .all(|l| l.state.ready && l.state.state >= 0)
        {
            if self.loops.len() == usize::from(self.config.loops.instances) {
                self.phase = "running".into();
                self.configure_sync()?;
            } else {
                #[cfg(windows)]
                {
                    let number = self.loops.len() as u16 + 1;
                    match Looper::start(&self.paths, &self.config, number) {
                        Ok(looper) => self.loops.push(looper),
                        Err(error) => {
                            let _ = self.stop();
                            self.phase = "error".into();
                            self.error = Some(error.to_string());
                            return Err(error);
                        }
                    }
                }
            }
        }
        if self.phase == "running" && Instant::now() >= self.next_route {
            self.next_route = Instant::now() + Duration::from_millis(100);
            self.routing_error = self.route().err().map(|error| error.to_string());
        }
        let held = self
            .loops
            .iter()
            .all(|l| !self.realign.contains(&l.spec.number) || matches!(l.state.state, 0 | 14));
        if !held && self.hold_deadline.is_some_and(|at| Instant::now() >= at) {
            self.cancel_pending();
            if let Some((_, thread)) = self.render_job.take() {
                let _ = thread.join();
            }
            self.audible = None;
            self.notify("Sincronizzazione interrotta: un loop non ha confermato la pausa");
        }
        if held
            && self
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
                        self.loops
                            .iter()
                            .filter(|l| self.realign.contains(&l.spec.number))
                            .map(|l| l.spec.osc_port)
                            .collect(),
                    )?;
                    player.gain(fx_kit_core::audio::db_gain(self.settings.db));
                    self.player = Some(player);
                    self.route()?;
                    self.configure_sync()?;
                    self.realign.clear();
                    self.hold_deadline = None;
                    let frame = self.player.as_ref().unwrap().intro;
                    for (number, action) in std::mem::take(&mut self.after_render) {
                        let at = if action == "record" {
                            self.player.as_ref().unwrap().record_arm_frame(frame)
                        } else {
                            frame
                        };
                        self.pending.push(Pending {
                            number,
                            frame: at,
                            boundary: frame,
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
                    if job.action == "record" {
                        looper.arm_record()?;
                    } else {
                        looper.apply(&job.action)?;
                    }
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
            self.tuner_samples.clear();
            self.pitch = None;
        }
        if let Some(tuner) = &mut self.tuner {
            while let Ok(sample) = tuner.samples.pop() {
                self.tuner_samples.push(sample);
            }
            if self.tuner_samples.len() >= 8192 {
                let start = self.tuner_samples.len() - 8192;
                self.pitch = fx_kit_core::pitch::detect(
                    &self.tuner_samples[start..],
                    tuner.rate as f64,
                    55.,
                    1400.,
                );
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
        let realign = self.master_active || (self.settings.quantized && self.loops.len() > 1);
        if realign {
            for l in &mut self.loops {
                if l.state.loop_seconds > 0.
                    && (self.master_active || matches!(l.state.state, 1..=5))
                {
                    self.realign.insert(l.spec.number);
                    l.master_pause()?;
                }
            }
            self.hold_deadline = Some(Instant::now() + Duration::from_secs(3));
        }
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
        self.realign.clear();
        self.hold_deadline = None;
        self.after_render.clear();
        self.pending.clear();
        for l in &mut self.loops {
            l.state.record_waiting = false;
            l.state.intro_pending = false;
        }
    }
    fn transport(&mut self, master: bool, action: &str) -> Result<()> {
        // The fill joins the running groove: no pending REC or PLAY is cancelled.
        if action == "fill" {
            let seconds = self
                .player
                .as_ref()
                .filter(|_| self.render_job.is_none())
                .context("Avvia la batteria per il Fill")?
                .fill()?;
            self.notify(format!("Batteria · Fill tra {seconds:.1} s"));
            return Ok(());
        }
        ensure!(
            ["start", "pause", "stop", "stop-now", "toggle"].contains(&action),
            "Comando trasporto non valido"
        );
        // stop-now is the stop without the fade.
        let fade_seconds = if action == "stop-now" {
            0.
        } else {
            self.settings.stop_fade_seconds
        };
        let action = if action == "stop-now" { "stop" } else { action };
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
                // Play always restarts from the bar, also while paused: Pause On/Off resumes.
                self.master_active = master;
                self.master_paused = false;
                self.start_drums()?;
            }
            "pause" => {
                if let Some((_, thread)) = self.render_job.take() {
                    let _ = thread.join();
                    self.audible = None;
                }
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
                        l.begin_fade("pause", fade_seconds)?;
                    }
                }
                if let Some(player) = &self.player {
                    player.pause(false);
                    self.fade = Some((Instant::now(), fade_seconds));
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
                    // REC and PLAY both wait for the next round: the longest playing
                    // loop, or the drum phrase when no loop is playing.
                    let cycle = if reference > 0. {
                        (reference * p.rate as f64).round() as u64
                    } else {
                        p.frames
                    };
                    p.intro + (position + lead - p.intro).div_ceil(cycle) * cycle
                };
                // REC and PLAY restart are sent half a beat ahead: SooperLooper waits for the
                // Sync pulse instead of triggering at once inside its one-eighth slack window.
                let boundary = frame;
                let frame = p.record_arm_frame(frame).max(position);
                self.pending.push(Pending {
                    number,
                    frame,
                    boundary,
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
        self.looper(number)?.action(action, seconds)?;
        if action == "pause_toggle" && state == 14 {
            self.configure_sync()?;
        }
        Ok(())
    }
    fn route(&mut self) -> Result<()> {
        let Some(graph) = &self.graph else {
            return Ok(());
        };
        let ports = graph.read();
        let (input, outputs) = if crate::isolated::directory().is_some() {
            (
                vec![
                    "FXKit_Bridge:capture_1".into(),
                    "FXKit_Bridge:capture_2".into(),
                ],
                vec![vec![
                    "FXKit_Bridge:playback_1".into(),
                    "FXKit_Bridge:playback_2".into(),
                ]],
            )
        } else {
            (
                selected_input(&self.preferences, &ports, &self.config),
                selected_outputs(&self.preferences, &ports, &self.config),
            )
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
            if let Some((ins, rack_out)) = self
                .racks
                .get(&l.spec.number.to_string())
                .and_then(|r| r.io())
                .filter(|(ins, outs)| ins.iter().chain(outs).all(|p| ports.contains_key(p)))
            {
                add_pairs(&mut wanted, &outs, &ins);
                add_pairs(&mut wanted, &rack_out, &mix);
                owned_inputs.extend(ins);
                owned_outputs.extend(rack_out);
            } else {
                add_pairs(&mut wanted, &outs, &mix);
            }
            owned_inputs.extend(ins);
            owned_outputs.extend(outs);
        }
        if self.preferences.monitor_enabled {
            add_pairs(&mut wanted, &processed, &mix);
        }
        if let Some(p) = &self.player {
            let out = client_ports(&ports, &p.name, true);
            if !self.preferences.bypassed_sources.contains(&p.name) {
                if let Some((ins, rack_out)) = self
                    .racks
                    .get("drums")
                    .and_then(|r| r.io())
                    .filter(|(ins, outs)| ins.iter().chain(outs).all(|p| ports.contains_key(p)))
                {
                    add_pairs(&mut wanted, &out, &ins);
                    add_pairs(&mut wanted, &rack_out, &mix);
                    owned_inputs.extend(ins);
                    owned_outputs.extend(rack_out);
                } else {
                    add_pairs(&mut wanted, &out, &mix);
                }
            }
            owned_outputs.extend(out);
        }
        if self.tuner.is_some() {
            let ins = client_ports(&ports, "FXKit_Rust_Tuner", false);
            add_pairs(&mut wanted, &input, &ins);
            owned_inputs.extend(ins);
        }
        owned_inputs.extend(mix);
        let out = output.outputs();
        owned_outputs.extend(out.clone());
        crate::outputs::plan(
            &mut self.output_stages,
            outputs,
            &self.preferences,
            &out,
            &mut wanted,
            &mut owned_inputs,
            &mut owned_outputs,
        )?;
        graph.reconcile(&wanted, &owned_inputs, &owned_outputs)?;
        output.gain(if self.phase == "error" { 0. } else { 1. });
        Ok(())
    }
    pub fn snapshot(&self) -> Result<Snapshot> {
        let external =
            crate::isolated::directory().and_then(|d| crate::isolated::snapshot(&d).ok());
        let mut loops = self
            .loops
            .iter()
            .map(|l| l.state.clone())
            .collect::<Vec<_>>();
        // Beats left before a waiting REC/PLAY starts on its Sync boundary.
        if let Some(p) = &self.player {
            let position = p.position();
            let beat = p.rate as f64 * 60. / p.tempo as f64;
            for job in &self.pending {
                if let Some(index) = self.loops.iter().position(|l| l.spec.number == job.number) {
                    let left = job.boundary.saturating_sub(position) as f64 / beat;
                    loops[index].wait_beats = Some(left.ceil().max(1.) as u32);
                }
            }
        }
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
            status: self
                .notice
                .as_ref()
                .filter(|(until, _)| Instant::now() < *until)
                .map(|(_, message)| message)
                .or(self.routing_error.as_ref())
                .unwrap_or(&self.status)
                .clone(),
            engine: json!({"phase":self.phase,"error":self.error,"runtime":"rust"}),
            post_fx: self
                .racks
                .iter()
                .map(|(k, r)| (k.clone(), r.snapshot()))
                .collect(),
            tuner: json!({"pitch": self.pitch}),
            matrix_levels: external.as_ref().map(|s|s.matrix_levels.clone()).unwrap_or_else(||self.matrix.levels()),
            output_levels: external.as_ref().map(|s|s.levels.clone()).unwrap_or_else(||json!({"ready":self.phase=="running","outputs":self.output_stages.iter().map(|(ports,stage)|json!({"ports":ports,"peaks":stage.peaks(),"db":output_db(&self.preferences,ports)})).collect::<Vec<_>>(),"jack":self.graph.as_ref().map(|g|json!({"sample_rate":g.rate(),"buffer_size":g.buffer()}))})),
            connections: json!({"audio_ready":self.phase=="running","chocolate_connected":self.pedals.as_ref().is_some_and(|p|p.connected()),"chocolate_programming":self.pedals.as_ref().is_some_and(|p|p.programming()),"pedal_programmable":self.pedals.as_ref().and_then(|p|p.programmable())}),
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
                    patch_selector: p.patch_selector(),
                    bypass: p.backend == "direct",
                    empty_text: p
                        .extra
                        .get("empty_text")
                        .and_then(Value::as_str)
                        .map(str::to_owned),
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
            desktop_editors: self.config.desktop_editors.unwrap_or(true),
        })
    }
    pub fn routing(&mut self) -> Result<Routing> {
        let graph = self.graph.as_ref().context("JACK non disponibile")?;
        let ports = graph.read();
        if let Some(dir) = crate::isolated::directory() {
            let mut routing = crate::isolated::snapshot(&dir)?.routing;
            routing.layout = crate::routing::layout(
                &crate::isolated::project(&ports, &routing),
                &routing.endpoints,
                &self.config,
                self.effects
                    .as_ref()
                    .map(|c| c.view.device.as_str())
                    .unwrap_or(""),
                self.preferences.monitor_enabled,
                &self
                    .racks
                    .iter()
                    .map(|(k, r)| (k.clone(), r.snapshot()))
                    .collect(),
            );
            routing.monitor = self.preferences.monitor_enabled;
            routing.bypassed = self.preferences.bypassed_sources.clone();
            routing.bypass_sources = vec![json!({"client":"TLZoom_Drums","label":"Batteria"})];
            routing.candidate = self.routing_candidate.clone();
            return Ok(routing);
        }
        let endpoints = crate::routing::endpoints(&ports, &self.preferences, &self.config);
        Ok(Routing {
            ports: ports
                .iter()
                .map(|(n, p)| Ok((n.clone(), serde_json::to_value(p)?)))
                .collect::<Result<_>>()?,
            matrix: crate::routing_labels::matrix(
                self.matrix.view(&ports),
                &self.config,
                &self.preferences,
            ),
            layout: crate::routing::layout(
                &ports,
                &endpoints,
                &self.config,
                self.effects
                    .as_ref()
                    .map(|c| c.view.device.as_str())
                    .unwrap_or(""),
                self.preferences.monitor_enabled,
                &self
                    .racks
                    .iter()
                    .map(|(k, r)| (k.clone(), r.snapshot()))
                    .collect(),
            ),
            bypassed: self.preferences.bypassed_sources.clone(),
            candidate: self.routing_candidate.clone(),
            matrix_volumes: self.matrix.volumes(),
            endpoints,
            monitor: self.preferences.monitor_enabled,
            bypass_sources: vec![json!({"client":"TLZoom_Drums","label":"Batteria"})],
        })
    }
    pub fn command(&mut self, value: Value) -> Result<()> {
        if let Some(dir) = crate::isolated::directory()
            && [
                "routing",
                "input-pair",
                "output-volume",
                "output-order",
                "jack-connection",
                "matrix-volume",
            ]
            .contains(&value["kind"].as_str().unwrap_or(""))
        {
            let command: Command = serde_json::from_value(value.clone())?;
            crate::isolated::relay(&dir, &value)?;
            self.notify(routing_notice(&command));
            return Ok(());
        }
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
        let routing_message = routing_notice(&command);
        let message = match command {
            Command::Loop { r#loop, action } => {
                self.request_loop_action(r#loop, &action)?;
                self.selection.selected = Context::Number(r#loop);
                return Ok(());
            }
            Command::LoopVolume { r#loop, db } => {
                self.looper(r#loop)?.set_volume(db)?;
                format!("Loop {loop} · Volume regolato", loop = r#loop)
            }
            Command::LoopPan { r#loop, pan } => {
                self.looper(r#loop)?.set_pan(pan)?;
                format!("Loop {loop} · Pan regolato", loop = r#loop)
            }
            Command::LoopRecordMode { r#loop, enabled } => {
                self.looper(r#loop)?.record_mode(enabled)?;
                loop_record_notice(r#loop, enabled)
            }
            Command::Master { action } => {
                self.transport(true, &action)?;
                action_notice("Master", &format!("master:{action}"))
            }
            Command::Drums { action } => {
                self.transport(false, &action)?;
                action_notice("Batteria", &format!("drums:{action}"))
            }
            Command::ChocolateProgram { restore } => {
                let folder = self.paths.root.join("state/chocolate");
                self.pedals
                    .as_mut()
                    .context("Chocolate non configurato")?
                    .program(&folder, restore)?;
                if restore {
                    "Chocolate · ripristino impostazioni originali…".into()
                } else {
                    "Chocolate · programmazione in corso…".into()
                }
            }
            Command::Context { context } => {
                ensure!(
                    self.selection.contexts.contains(&context),
                    "Contesto non valido"
                );
                let message = format!("Contesto Chocolate · {}", context.label());
                self.selection.selected = context;
                message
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
                return Ok(());
            }
            Command::DrumSettings { settings } => {
                self.update_drum_settings(&settings)?;
                "Impostazioni batteria aggiornate".into()
            }
            Command::Scene {
                action,
                name,
                confirmed,
            } => match action.as_str() {
                "new" => {
                    ensure!(confirmed, "Conferma l’azzeramento dei loop");
                    self.clear_current_loops()?;
                    self.notify("Loop correnti azzerati");
                    return Ok(());
                }
                "save" => {
                    self.capture_scene(&name)?;
                    format!("Scena salvata · {name}")
                }
                "load" => {
                    let effects_compatible = self.load_scene(&name)?;
                    if effects_compatible {
                        format!("Scena caricata · {name}")
                    } else {
                        "Scena caricata. Effetti incompatibili, mantenuti quelli correnti.".into()
                    }
                }
                "delete" => {
                    ensure!(confirmed, "Conferma l’eliminazione");
                    let id = self.scene_id(&name)?;
                    SceneStore::new(&self.paths.root)?.delete(&id)?;
                    format!("Scena eliminata · {name}")
                }
                _ => bail!("Comando salvataggio non valido"),
            },
            Command::Device { device, target } => {
                let profile = self
                    .config
                    .effect_control
                    .devices
                    .get(&device)
                    .context("Dispositivo non valido")?
                    .label
                    .clone();
                if target == "pre" {
                    self.effects
                        .as_mut()
                        .context("Effetti non disponibili")?
                        .select(&device)?;
                    self.preferences.device = device;
                    self.paths.save_preferences(&self.preferences)?;
                } else {
                    let key = target_key(&target)?;
                    self.racks
                        .get_mut(&key)
                        .context("Rack non disponibile")?
                        .select(&device)?;
                }
                format!("Selezione dispositivo · {profile}")
            }
            Command::Effect { command, target } => {
                let message = effect_notice(&command);
                self.effect_controller(&target)?.enqueue(command)?;
                message
            }
            Command::NativeEditor { target } => {
                let rack = self.effect_controller(&target)?;
                let device = rack.device_label().to_owned();
                rack.open_native()?;
                format!("Apertura editor desktop · {device}")
            }
            Command::PostFx { target, enabled } => {
                let key = target_key(&target)?;
                self.racks
                    .get_mut(&key)
                    .context("POST FX non disponibile")?
                    .enable(enabled)?;
                self.route()?;
                self.racks.get_mut(&key).unwrap().retire();
                post_fx_notice(enabled).into()
            }
            Command::Monitor { enabled } => {
                self.preferences.monitor_enabled = enabled;
                self.save_routing()?;
                if enabled {
                    "Monitor attivo"
                } else {
                    "Monitor disattivato"
                }
                .into()
            }
            command @ (Command::Routing { .. }
            | Command::InputPair { .. }
            | Command::OutputVolume { .. }
            | Command::OutputOrder { .. }) => {
                let ports = self.graph.as_ref().context("JACK non disponibile")?.read();
                crate::routing::change(&mut self.preferences, &ports, &self.config, command)?;
                self.save_routing()?;
                routing_message.into()
            }
            Command::JackConnection { pairs, enabled } => {
                let pairs = self.matrix_pairs(pairs)?;
                let graph = self.graph.as_ref().unwrap();
                self.matrix.change(graph, &pairs, Some(enabled), None)?;
                routing_message.into()
            }
            Command::MatrixVolume { pairs, db } => {
                let pairs = self.matrix_pairs(pairs)?;
                let graph = self.graph.as_ref().unwrap();
                self.matrix.change(graph, &pairs, None, Some(db))?;
                routing_message.into()
            }
            Command::Bypass { client, enabled } => {
                ensure!(client == "TLZoom_Drums", "Modulo non disponibile");
                self.preferences.bypassed_sources.retain(|c| *c != client);
                if enabled {
                    self.preferences.bypassed_sources.push(client);
                }
                self.save_routing()?;
                if enabled {
                    "Batteria esclusa dal mix"
                } else {
                    "Batteria reinserita nel mix"
                }
                .into()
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
                return Ok(());
            }
            _ => bail!("Adapter Rust per questo comando ancora da completare"),
        };
        self.notify(message);
        Ok(())
    }
    pub(crate) fn effect_controller(
        &mut self,
        target: &Value,
    ) -> Result<&mut crate::effects::Controller> {
        if target == "pre" {
            self.effects.as_mut().context("Effetti non disponibili")
        } else {
            let key = target_key(target)?;
            self.racks
                .get_mut(&key)
                .context("POST FX non disponibile")?
                .control()
        }
    }
    fn matrix_pairs(&self, pairs: Vec<Vec<String>>) -> Result<Vec<crate::matrix::Pair>> {
        ensure!(
            !pairs.is_empty() && pairs.len() <= 2,
            "Coppie JACK non valide"
        );
        pairs
            .into_iter()
            .map(|pair| {
                ensure!(pair.len() == 2, "Coppia JACK non valida");
                for name in &pair {
                    let client = name.split(':').next().unwrap_or("");
                    ensure!(
                        !client.starts_with("FXKit_Rust_")
                            && !self.loops.iter().any(|l| l.spec.client == client)
                            && client != "TLZoom_Drums"
                            && !self.config.effect_control.devices.values().any(|p| p
                                .audio_editor
                                .as_object()
                                .is_some_and(|o| o.values().any(|v| v
                                    .as_array()
                                    .is_some_and(|a| a.iter().any(|n| n.as_str() == Some(name)))))),
                        "Scegli porte JACK esterne"
                    );
                }
                Ok((pair[0].clone(), pair[1].clone()))
            })
            .collect()
    }
    fn save_routing(&mut self) -> Result<()> {
        self.paths.save_preferences(&self.preferences)?;
        self.route()
    }
    fn request_loop_action(&mut self, number: u16, action: &str) -> Result<()> {
        let waiting = self.looper(number)?.state.record_waiting;
        self.loop_action(number, action)?;
        let context = Context::Number(number).label();
        let message = if self.looper(number)?.state.record_waiting {
            format!("{context} · attesa Sync")
        } else if waiting {
            format!("{context} · Attesa Sync annullata")
        } else {
            action_notice(&context, action)
        };
        self.notify(message);
        Ok(())
    }
    pub fn dispatch(&mut self, text: &str) -> Result<()> {
        let previous = self.selection.selected.clone();
        let commands = self.selection.dispatch(text)?;
        if self.selection.selected != previous {
            self.notify(format!(
                "Contesto Chocolate · {}",
                self.selection.selected.label()
            ));
        }
        for command in commands {
            match command.target {
                Context::Number(n) if n > 0 => {
                    if command.action == "loop-record-toggle" {
                        let enabled = !self.looper(n)?.state.wait_loop;
                        self.looper(n)?.record_mode(enabled)?;
                        self.notify(loop_record_notice(n, enabled));
                    } else {
                        self.request_loop_action(n, &command.action)?;
                    }
                }
                Context::Name(ref name) if name.starts_with("post-fx-") => {
                    let key = name.trim_start_matches("post-fx-");
                    let rack = self.racks.get_mut(key).context("POST FX non disponibile")?;
                    let enabled = !rack.enabled;
                    rack.enable(enabled)?;
                    self.route()?;
                    self.racks.get_mut(key).unwrap().retire();
                    self.notify(post_fx_notice(enabled));
                }
                _ => {
                    if let Some(scope) = command.action.strip_suffix(":sync-toggle") {
                        let enabled = !self.settings.quantized;
                        self.update_drum_settings(&json!({ "quantized": enabled }))?;
                        let scope = if scope == "drums" {
                            "Batteria"
                        } else {
                            "Master"
                        };
                        self.notify(format!(
                            "{scope} · Sync {}",
                            if enabled { "On" } else { "Off" }
                        ));
                    } else if command.action == "drums:fill" {
                        self.transport(false, "fill")?;
                    } else if let Some(action) = command.action.strip_prefix("master:") {
                        self.transport(true, action)?;
                        self.notify(action_notice("Master", &command.action));
                    } else if let Some(action) = command.action.strip_prefix("drums:") {
                        self.transport(false, action)?;
                        self.notify(action_notice("Batteria", &command.action));
                    } else if let Some(action) = command.action.strip_prefix("routing:") {
                        self.routing_action(action)?;
                        self.notify(action_notice("Routings", &command.action));
                    } else if let Some(action) = command.action.strip_prefix("editor:") {
                        let effect = json!({"op":action});
                        let message = effect_notice(&effect);
                        self.effects
                            .as_mut()
                            .context("Effetti non disponibili")?
                            .enqueue(effect)?;
                        self.notify(message);
                    } else {
                        bail!("Adapter comando non disponibile: {}", command.action);
                    }
                }
            }
        }
        Ok(())
    }
    fn routing_action(&mut self, action: &str) -> Result<()> {
        let routing = self.routing()?;
        let selected = routing
            .endpoints
            .iter()
            .find(|e| e.role == "input" && e.active)
            .map(|e| e.ports.clone())
            .unwrap_or_default();
        let choices = routing
            .endpoints
            .iter()
            .filter(|e| e.role == "input")
            .map(|e| e.ports.clone())
            .collect::<Vec<_>>();
        if choices.is_empty() {
            return Ok(());
        }
        let current = if self.routing_candidate.is_empty() {
            &selected
        } else {
            &self.routing_candidate
        };
        let at = choices.iter().position(|p| p == current);
        let index = match action {
            "input-next" => at.map_or(0, |i| (i + 1) % choices.len()),
            "input-previous" => at.map_or(choices.len() - 1, |i| {
                (i + choices.len() - 1) % choices.len()
            }),
            "input-toggle" => at.unwrap_or(0),
            _ => bail!("Azione routing non valida"),
        };
        self.routing_candidate = choices[index].clone();
        if action == "input-toggle" {
            let ports = if selected == self.routing_candidate {
                vec![]
            } else {
                self.routing_candidate.clone()
            };
            self.command(json!({"kind":"routing","role":"input","ports":ports}))?;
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
    fn clear_current_loops(&mut self) -> Result<()> {
        ensure!(
            self.loops
                .iter()
                .all(|l| l.state.ready && l.state.state >= 0),
            "Looper non ancora pronto"
        );
        ensure!(
            self.loops.iter().all(|l| !l.busy()),
            "Attendi il completamento del trasporto"
        );
        self.cancel_pending();
        for l in &mut self.loops {
            if l.state.state != 0 || l.state.loop_seconds > 0. {
                l.begin_fade("clear", 0.)?;
            }
        }
        let deadline = Instant::now() + Duration::from_secs(5);
        while self
            .loops
            .iter()
            .any(|l| l.state.state != 0 || l.state.loop_seconds > 0. || l.busy())
        {
            ensure!(
                Instant::now() < deadline,
                "Azzeramento dei loop non confermato"
            );
            for l in &mut self.loops {
                l.tick()?;
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        Ok(())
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
        ensure!(
            !self.effects.as_ref().is_some_and(|c| c.view.busy),
            "Attendi il completamento del comando effetti"
        );
        fs::create_dir_all(folder)?;
        for l in &mut self.loops {
            l.capture(&folder.join(format!("loop-{}.slsess", l.spec.number)))?;
        }
        let settings = Settings {
            version: 1,
            instances: self.config.loops.instances,
            drums: self.settings.clone(),
            effects: self
                .effects
                .as_mut()
                .filter(|c| c.view.state.connected)
                .map(|c| c.scene("scene-save", folder, None))
                .transpose()?,
            additional: BTreeMap::from([(
                "effect_device".into(),
                json!(self.effects.as_ref().map(|c| &c.view.device)),
            )]),
        };
        atomic_json(&folder.join("scene.json"), &settings)
    }
    fn capture_scene(&mut self, name: &str) -> Result<String> {
        let store = SceneStore::new(&self.paths.root)?;
        let staging = tempfile::tempdir_in(&store.root)?;
        self.capture_to(staging.path())?;
        store.publish(name, staging.path())
    }
    fn load_scene(&mut self, name: &str) -> Result<bool> {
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
        let result = (|| -> Result<bool> {
            for l in &mut self.loops {
                if l.spec.number <= settings.instances {
                    l.load(&folder.join(format!("loop-{}.slsess", l.spec.number)))?;
                } else {
                    l.action("clear", 0.)?;
                }
            }
            let effects_compatible = self.restore_scene_effects(&folder, &settings)?;
            self.settings = settings.drums;
            atomic_json(&self.paths.drum_file(), &self.settings)?;
            self.configure_sync()?;
            Ok(effects_compatible)
        })();
        let Err(e) = result else {
            // The previous loops are no longer needed once the scene is live.
            discard_recovery(&recovery);
            return result;
        };
        {
            let mut failures = vec![];
            for l in &mut self.loops {
                if let Err(error) = l.load(&recovery.join(format!("loop-{}.slsess", l.spec.number)))
                {
                    failures.push(error.to_string());
                }
            }
            if let Ok(saved) =
                serde_json::from_slice::<Settings>(&fs::read(recovery.join("scene.json"))?)
                && let Err(error) = self.restore_scene_effects(&recovery, &saved)
            {
                failures.push(error.to_string());
            }
            self.settings = original;
            atomic_json(&self.paths.drum_file(), &self.settings)?;
            // Keep the copy only while it is the sole source of the previous loops.
            let recovered = if failures.is_empty() {
                discard_recovery(&recovery);
                "ripristinato".into()
            } else {
                format!(
                    "{}; copia conservata in {}",
                    failures.join("; "),
                    recovery.display()
                )
            };
            bail!("Caricamento fallito: {e}; recupero: {recovered}");
        }
    }
    fn restore_scene_effects(
        &mut self,
        folder: &std::path::Path,
        settings: &Settings,
    ) -> Result<bool> {
        if let Some(controller) = self.effects.as_mut()
            && settings
                .additional
                .get("effect_device")
                .and_then(Value::as_str)
                == Some(controller.view.device.as_str())
            && let Some(data) = &settings.effects
        {
            return controller.restore_scene(folder, data);
        }
        Ok(true)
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
fn discard_recovery(recovery: &std::path::Path) {
    if let Err(error) = fs::remove_dir_all(recovery) {
        eprintln!(
            "FX-Kit: copia di recupero non rimossa {}: {error}",
            recovery.display()
        );
    }
}
fn action_notice(context: &str, action: &str) -> String {
    format!(
        "{context} · {}",
        fx_kit_core::context::command_label(action)
    )
}
fn loop_record_notice(number: u16, enabled: bool) -> String {
    let mode = if enabled {
        "Attesa prossimo giro attiva"
    } else {
        "Attesa prossimo giro disattivata"
    };
    format!("Loop {number} · {mode}")
}
fn post_fx_notice(enabled: bool) -> &'static str {
    if enabled {
        "POST FX attivo"
    } else {
        "POST FX disattivato"
    }
}
fn effect_notice(command: &Value) -> String {
    match command["op"].as_str() {
        Some("parameters") => "Lettura parametri effetto",
        Some("set-parameters") => "Aggiornamento parametri effetto",
        Some("plugin-editor") => "Apertura GUI del plugin",
        Some("set-file") => "Caricamento file del plugin",
        Some("patch-select") => "Selezione patch",
        Some("select-effect") => "Selezione effetto",
        Some("toggle") => "Effetto · On/Off",
        Some("patch-next" | "patch-previous" | "effect-next" | "effect-previous") => {
            return action_notice(
                "Effetto",
                &format!("editor:{}", command["op"].as_str().unwrap()),
            );
        }
        _ => "Richiesta effetto inviata",
    }
    .into()
}
fn routing_notice(command: &Command) -> &'static str {
    match command {
        Command::Routing { role, .. } if role == "input" => "Ingresso audio aggiornato",
        Command::Routing { .. } => "Uscita audio aggiornata",
        Command::InputPair { .. } => "Coppia ingressi aggiornata",
        Command::OutputVolume { .. } => "Volume uscita regolato",
        Command::OutputOrder { .. } => "Ordine canali aggiornato",
        Command::JackConnection { enabled: true, .. } => "Collegamento JACK attivato",
        Command::JackConnection { enabled: false, .. } => "Collegamento JACK rimosso",
        Command::MatrixVolume { .. } => "Volume collegamento JACK regolato",
        _ => "Routings aggiornati",
    }
}
fn target_key(target: &Value) -> Result<String> {
    if let Some(name) = target.as_str() {
        ensure!(name == "drums", "Rack non valido");
        Ok(name.into())
    } else {
        let n = target.as_u64().context("Rack non valido")?;
        ensure!(n > 0 && n <= u16::MAX as u64, "Rack non valido");
        Ok(n.to_string())
    }
}
