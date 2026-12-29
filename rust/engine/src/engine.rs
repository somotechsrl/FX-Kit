//! Shared application owner for native desktop, browser, CLI and pedal commands.
use crate::outputs::db as output_db;
use crate::routing::{add_pairs, channel_inputs, selected_outputs};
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
    /// PRE of each input slot of `preferences.channels`, running only while
    /// its input is on.
    channels: Vec<Option<crate::channels::Runtime>>,
    /// Inputs a channel can receive and the input of each channel, refreshed by `route`.
    input_choices: Vec<Endpoint>,
    channel_inputs: Vec<Vec<String>>,
    #[cfg(target_os = "linux")]
    bridges: Option<crate::bridges::Bridges>,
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
    /// Gain stage of the direct PRE monitor, between the inputs and the mix.
    monitor: Option<GainStage>,
    output_stages: BTreeMap<Vec<String>, GainStage>,
    matrix: crate::matrix::Matrix,
    player: Option<Player>,
    settings: DrumSettings,
    pub(crate) preferences: Preferences,
    pending: Vec<Pending>,
    fade: Option<(Instant, f64)>,
    /// Fade of the direct PRE monitor, started by a stop with fade: the
    /// monitor follows the same curve and returns to its volume at the end.
    monitor_fade: Option<(Instant, f64)>,
    /// Drum frame at which drums enabled again with B become audible (next bar).
    drums_unmute_at: Option<u64>,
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
    /// Shared JACK server being started in the background by the power button.
    #[cfg(target_os = "linux")]
    jack_start: Option<std::thread::JoinHandle<Result<()>>>,
    /// Next check of the shared JACK server after one of our clients was shut down.
    #[cfg(target_os = "linux")]
    jack_check: Instant,
    tuner: Option<Capture>,
    tuner_leases: BTreeMap<String, Instant>,
    tuner_samples: Vec<f64>,
    pitch: Option<Pitch>,
    daw: Option<crate::daw::Session>,
    link: crate::link::Link,
    /// Asked by the account while a take was running.
    daw_next: Option<Option<(i64, DawRequest)>>,
    /// Why the last order of the account could not be carried out.
    link_message: String,
    link_told: Instant,
    /// The last routing pass connected every port of the DAW take.
    daw_wired: bool,
    routing_candidate: Vec<String>,
    #[cfg(not(target_os = "linux"))]
    pub jack: Option<crate::runtime::ManagedJack>,
    #[cfg(not(target_os = "linux"))]
    audio_stall: Option<Instant>,
}
impl Engine {
    pub fn new(paths: Paths) -> Result<Self> {
        let config = paths.prepare()?;
        let library = Library::read(&paths.drum_assets())?;
        let settings = paths.drum_settings()?;
        library.validate(&settings)?;
        let mut preferences = paths.preferences()?;
        preferences.normalize(config.pre_channels);
        paths.convert_replaced(&config, &mut preferences)?;
        let selection = Selection::new(config.loops.clone())?;
        let link = crate::link::Link::new(&paths.config_home, &paths.root.join("state"));
        Ok(Self {
            channels: vec![],
            input_choices: vec![],
            channel_inputs: vec![],
            pedals: None,
            #[cfg(target_os = "linux")]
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
            monitor: None,
            output_stages: BTreeMap::new(),
            matrix: crate::matrix::Matrix::default(),
            player: None,
            settings,
            preferences,
            pending: vec![],
            fade: None,
            monitor_fade: None,
            drums_unmute_at: None,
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
            #[cfg(target_os = "linux")]
            jack_start: None,
            #[cfg(target_os = "linux")]
            jack_check: Instant::now(),
            tuner: None,
            tuner_leases: BTreeMap::new(),
            tuner_samples: vec![],
            routing_candidate: vec![],
            pitch: None,
            daw: None,
            link,
            daw_next: None,
            link_message: String::new(),
            link_told: Instant::now(),
            daw_wired: false,
            #[cfg(not(target_os = "linux"))]
            jack: None,
            #[cfg(not(target_os = "linux"))]
            audio_stall: None,
        })
    }
    pub fn start(&mut self) -> Result<()> {
        // The shared JACK server was stopped (e.g. from QjackCtl while the
        // engine was off): start it again with the standard settings in the
        // background, so the interface shows the progress at once; `tick`
        // starts the engine when JACK answers.
        #[cfg(target_os = "linux")]
        if self.phase == "stopped"
            && self.jack_start.is_none()
            && crate::isolated::directory().is_none()
            && !crate::runtime::jack_probe()
        {
            self.phase = "starting".into();
            self.error = None;
            self.notice = Some((
                Instant::now() + Duration::from_secs(30),
                "JACK è fermo: avvio di JACK in corso…".into(),
            ));
            self.jack_start = Some(std::thread::spawn(crate::runtime::start_shared_jack));
            return Ok(());
        }
        let result = self.start_once();
        // A JACK server whose driver stopped refuses new clients: restart the
        // server started by FX-Kit once, then retry.
        #[cfg(not(target_os = "linux"))]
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
    /// Completes a power-on that waited for the shared JACK server.
    #[cfg(target_os = "linux")]
    fn finish_jack_start(&mut self) -> Result<()> {
        let Some(handle) = self.jack_start.take_if(|h| h.is_finished()) else {
            return Ok(());
        };
        let result = handle
            .join()
            .unwrap_or_else(|_| Err(anyhow::anyhow!("Avvio di JACK interrotto")));
        self.phase = "stopped".into();
        if let Err(e) = result.and_then(|()| {
            self.notify("JACK avviato: avvio del motore…");
            self.start_once()
        }) {
            self.error = Some(e.to_string());
            return Err(e);
        }
        Ok(())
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
            let mut pedals = crate::pedals::Pedals::new(
                names,
                self.config
                    .extra
                    .get("pedal_allow_virtual")
                    .and_then(Value::as_bool)
                    .unwrap_or(false),
            );
            let device = self.pedal_device();
            pedals.configure(device.clone(), self.pedal_map(device.as_deref()));
            self.pedals = Some(pedals);
        }
        let result = (|| -> Result<()> {
            self.graph = Some(Graph::new("FXKit_Rust_Graph")?);
            self.matrix = crate::matrix::Matrix::restore(&self.preferences.matrix_routes);
            self.channels.clear();
            self.sync_channels()?;
            #[cfg(target_os = "linux")]
            if crate::isolated::directory().is_none() {
                self.bridges = Some(crate::bridges::Bridges::new(
                    &self.config,
                    &self.preferences,
                ));
            }
            self.output = Some(GainStage::new("FXKit_Rust_Output")?);
            self.monitor = Some(GainStage::new("FXKit_Rust_Monitor")?);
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
        #[cfg(target_os = "linux")]
        {
            self.jack_start = None;
        }
        self.phase = "stopping".into();
        self.routing_error = None;
        #[cfg(target_os = "linux")]
        {
            self.bridges = None;
        }
        self.channels.clear();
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
        self.monitor_fade = None;
        self.drums_unmute_at = None;
        self.tuner = None;
        self.tuner_leases.clear();
        self.tuner_samples.clear();
        self.pitch = None;
        // The takes already recorded outlive the engine; a running one ends here.
        if let Some(daw) = &mut self.daw {
            daw.stop();
        }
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
        self.monitor = None;
        self.graph = None;
        self.phase = "stopped".into();
        if !errors.is_empty() {
            bail!("{}", errors.join("; "));
        }
        Ok(())
    }
    /// Drum volume: silent while B is off in the Master Loop Control, or until
    /// the bar at which B enabled again brings the drums back.
    fn drum_gain(&self) -> f64 {
        if self.settings.master_drums && self.drums_unmute_at.is_none() {
            fx_kit_core::audio::db_gain(self.settings.db)
        } else {
            0.
        }
    }
    /// Next drum bar at least three periods ahead (the intro end while it plays).
    fn next_bar(&self) -> Result<u64> {
        let p = self.player.as_ref().context("Batteria non attiva")?;
        let position = p.position();
        if position < p.intro {
            return Ok(p.intro);
        }
        let lead = self.graph.as_ref().map_or(0, |g| g.buffer() as u64 * 3);
        let bar = p.frames / u64::from(p.bars.max(1));
        Ok(next_round(
            position,
            position + lead,
            p.intro,
            bar,
            bar,
            p.rate,
            None,
        ))
    }
    /// A button B, L1…L6 of the Master Loop Control. It chooses the parts the
    /// Master Play starts and, while the Master plays, starts the part at the
    /// next bar or stops it at once. The loops never change these buttons.
    fn master_part(&mut self, part: u16, enabled: bool) -> Result<String> {
        ensure!(
            part == 0 || usize::from(part) <= self.loops.len(),
            "Parte del Master non valida"
        );
        if part == 0 {
            self.settings.master_drums = enabled;
        } else {
            self.settings.master_loops_off.retain(|n| *n != part);
            if !enabled {
                self.settings.master_loops_off.push(part);
                self.settings.master_loops_off.sort_unstable();
            }
        }
        atomic_json(&self.paths.drum_file(), &self.settings)?;
        let label = if part == 0 {
            "Batteria".to_owned()
        } else {
            format!("Loop {part}")
        };
        let playing = self.master_active
            && !self.master_paused
            && self.fade.is_none()
            && self.render_job.is_none()
            && self.player.is_some();
        if part == 0 {
            self.drums_unmute_at = if enabled && playing {
                Some(self.next_bar()?)
            } else {
                None
            };
            if let Some(p) = &self.player {
                p.gain(self.drum_gain());
            }
        } else if playing {
            if enabled {
                let boundary = self.next_bar()?;
                let p = self.player.as_ref().unwrap();
                let frame = p.record_arm_frame(boundary).max(p.position());
                let l = self.looper(part)?;
                if l.state.loop_seconds > 0.
                    && !matches!(l.state.state, 4 | 5)
                    && !l.state.record_waiting
                {
                    l.state.record_waiting = true;
                    self.pending.push(Pending {
                        number: part,
                        frame,
                        boundary,
                        action: "restart".into(),
                    });
                }
            } else {
                self.pending.retain(|j| j.number != part);
                let l = self.looper(part)?;
                l.state.record_waiting = false;
                l.state.intro_pending = false;
                if matches!(l.state.state, 4 | 5 | 10) {
                    l.action("stop", 0.)?;
                }
            }
        }
        Ok(format!(
            "Master · {label} {}",
            if enabled { "abilitato" } else { "escluso" }
        ))
    }
    /// Monitor volume, lowered by a running stop fade.
    fn monitor_gain(&self) -> f64 {
        level_gain(self.preferences.monitor_db)
            * self
                .monitor_fade
                .map_or(1., |(at, seconds)| fade_gain(at, seconds))
    }
    /// The shared JACK server went away (e.g. stopped from QjackCtl): JACK shut
    /// our clients down. The engine is switched off at once, instead of running
    /// on with dead clients and retrying bridges and loops at every cycle; the
    /// power button starts it again. A client kicked out while the server still
    /// answers is left to the usual checks; the server is probed every 2 s at most.
    #[cfg(target_os = "linux")]
    fn jack_lost(&mut self) -> bool {
        let shut_down = self.output.as_ref().is_some_and(|o| !o.alive())
            || self.channels.iter().flatten().any(|c| !c.stage.alive());
        if !shut_down || Instant::now() < self.jack_check {
            return false;
        }
        self.jack_check = Instant::now() + Duration::from_secs(2);
        if crate::runtime::jack_probe() {
            return false;
        }
        let _ = self.stop();
        let message = "JACK fermo: motore spento. Avvia JACK da QjackCtl, poi accendi il motore";
        self.error = Some(message.into());
        self.notify(message);
        true
    }
    /// Restarts JACK and the engine when the audio driver has stopped
    /// for three seconds (e.g. after the output device was reset).
    #[cfg(not(target_os = "linux"))]
    fn recover_jack(&mut self) -> bool {
        let now = Instant::now();
        // Default device changed in the system, or a chosen card plugged in or out:
        // JACK follows it at once.
        let changed = self
            .jack
            .as_ref()
            .is_some_and(crate::runtime::ManagedJack::devices_changed);
        if !changed {
            if !self.graph.as_ref().is_some_and(Graph::stalled) {
                self.audio_stall = None;
                return false;
            }
            let since = *self.audio_stall.get_or_insert(now);
            if now.duration_since(since) < Duration::from_secs(3) {
                return false;
            }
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
        match self.relaunch_jack(true) {
            Ok(()) => self.notify(if changed {
                "Scheda audio cambiata: JACK riavviato"
            } else {
                "Driver audio fermo: JACK riavviato"
            }),
            Err(e) => {
                self.error = Some(e.to_string());
                self.notify(format!("Riavvio audio non riuscito: {e}"));
            }
        }
        true
    }
    #[cfg(not(target_os = "linux"))]
    fn relaunch_jack(&mut self, start: bool) -> Result<()> {
        if let Some(jack) = self.jack.as_mut() {
            jack.launch()?;
        }
        if start { self.start() } else { Ok(()) }
    }
    /// The cards chosen for JACK, where FX-Kit starts it (Windows and macOS).
    #[cfg(not(target_os = "linux"))]
    pub fn card_choice(&self) -> crate::runtime::CardChoice {
        let card = |key: &str| {
            let name = self.preferences.extra.get(key)?.as_str()?;
            (!name.is_empty()).then(|| name.to_owned())
        };
        crate::runtime::CardChoice {
            input: card("audio_input"),
            output: card("audio_output"),
        }
    }
    /// Uses the cards chosen in FX-Kit, restarting JACK only when they differ
    /// from the open ones. An engine switched off by the user stays off.
    #[cfg(not(target_os = "linux"))]
    fn choose_cards(&mut self, input: String, output: String) -> Result<String> {
        let some = |name: &String| Some(name.clone()).filter(|n| !n.is_empty());
        let choice = crate::runtime::CardChoice {
            input: some(&input),
            output: some(&output),
        };
        self.jack
            .as_ref()
            .context("JACK non è gestito da FX-Kit")?
            .check(&choice)?;
        for (key, name) in [("audio_input", input), ("audio_output", output)] {
            if name.is_empty() {
                self.preferences.extra.remove(key);
            } else {
                self.preferences.extra.insert(key.into(), json!(name));
            }
        }
        self.paths.save_preferences(&self.preferences)?;
        let restart = self.jack.as_mut().is_some_and(|jack| jack.choose(choice));
        if restart {
            let start = self.phase != "stopped" || self.error.is_some();
            self.stop()?;
            if let Some(jack) = self.jack.as_mut() {
                jack.terminate()?;
            }
            self.relaunch_jack(start).inspect_err(|e| {
                self.error = Some(e.to_string());
            })?;
        }
        Ok("Schede audio aggiornate".into())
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
            p.gain(self.drum_gain());
        }
        self.configure_sync()?;
        Ok(())
    }
    /// A request of the account ends with its link; one made here stays.
    fn leave_daw(&mut self) {
        self.daw_next = None;
        if self.daw.as_ref().is_some_and(|d| d.remote().is_some()) {
            self.daw = None;
            self.next_route = Instant::now();
        }
    }
    fn open_request(&mut self, id: i64, request: DawRequest) -> Result<()> {
        self.daw_command(DawCommand::Request { request })?;
        let outbox = self.link.folder().to_owned();
        self.daw = self.daw.take().map(|daw| daw.deliver(id, outbox));
        Ok(())
    }
    fn link_order(&mut self, order: crate::link::Order) -> Result<()> {
        use crate::link::Order;
        let (request, command) = match order {
            Order::Record { request } => (request, DawCommand::Record),
            Order::Stop { request } => (request, DawCommand::Stop),
            Order::BaseVolume { request, db } => (request, DawCommand::BaseVolume { db }),
        };
        let open = self.daw.as_ref().and_then(crate::daw::Session::remote);
        ensure!(open == Some(request), "Richiesta della DAW non più aperta");
        self.daw_command(command)
    }
    fn link_tick(&mut self) {
        use crate::link::Event;
        for event in self.link.poll() {
            let outcome = match event {
                Event::Linked => {
                    self.notify("IntervalsMaster collegato");
                    Ok(())
                }
                Event::Unlinked(reason) => {
                    self.leave_daw();
                    if let Some(reason) = reason {
                        self.notify(reason);
                    }
                    Ok(())
                }
                Event::Request(request) => {
                    self.daw_next = Some(request);
                    self.link_message.clear();
                    self.next_request()
                }
                Event::Base(request, file) => {
                    let rate = self.graph.as_ref().map(|graph| graph.rate());
                    let loaded = match (&mut self.daw, rate) {
                        (Some(daw), Some(rate)) if daw.remote() == Some(request) => {
                            daw.load_base(&file, rate)
                        }
                        _ => Ok(()),
                    };
                    let _ = std::fs::remove_file(file);
                    loaded
                }
                Event::Order(order) => {
                    self.link_message.clear();
                    self.link_order(order)
                }
                Event::Sent {
                    request,
                    take,
                    number,
                } => {
                    if let Some(daw) = self.daw.as_mut().filter(|d| d.remote() == Some(request)) {
                        daw.delivered(take, number);
                    }
                    Ok(())
                }
                Event::Lost(reason) => Err(anyhow::anyhow!(reason)),
            };
            if let Err(error) = outcome {
                self.link_message = error.to_string();
                self.notify(self.link_message.clone());
            }
        }
        if self.daw_next.is_some()
            && let Err(error) = self.next_request()
        {
            self.link_message = error.to_string();
        }
        if self.link_told.elapsed() >= Duration::from_millis(100) {
            self.link_told = Instant::now();
            self.link.tell(|| self.link_news());
        }
    }
    /// The next request waits for the end of a running take and for the audio.
    fn next_request(&mut self) -> Result<()> {
        if self.daw.as_ref().is_some_and(|d| d.plays()) {
            return Ok(());
        }
        match self.daw_next.take() {
            Some(Some(next)) if self.graph.is_none() => self.daw_next = Some(Some(next)),
            Some(Some((id, request))) => {
                self.leave_daw();
                self.open_request(id, request)?;
            }
            Some(None) => self.leave_daw(),
            None => {}
        }
        Ok(())
    }
    fn link_news(&self) -> Value {
        let remote = self.daw.as_ref().filter(|d| d.remote().is_some());
        let view = remote.map(crate::daw::Session::view);
        let ready = if self.graph.is_some() {
            "ready"
        } else {
            "stopped"
        };
        json!({
            "version": env!("CARGO_PKG_VERSION"),
            "phase": view.as_ref().map_or(ready, |v| v.phase.as_str()),
            "request": remote.and_then(crate::daw::Session::remote),
            "beat": view.as_ref().and_then(|v| v.beat),
            "peak_db": view.as_ref().and_then(|v| v.peak_db).filter(|db| db.is_finite()),
            "base": view.as_ref().is_some_and(|v| v.base),
            "base_db": view.as_ref().map_or(0., |v| v.base_db),
            "waiting": self.link.view().waiting,
            "message": self.link_message,
            "confirm": remote.and_then(crate::daw::Session::choice)
                .map(|(take, overwrite)| json!({"take": take, "overwrite": overwrite})),
        })
    }
    fn daw_command(&mut self, command: DawCommand) -> Result<()> {
        let rate = self.graph.as_ref().context("JACK non disponibile")?.rate();
        let seconds = self.config.loop_seconds;
        if let DawCommand::Request { request } = command {
            ensure!(
                !self.daw.as_ref().is_some_and(|d| d.plays()),
                "Ferma la ripresa in corso"
            );
            let folder = self
                .paths
                .root
                .join("state/daw")
                .join(uuid::Uuid::new_v4().simple().to_string());
            let mut session = crate::daw::Session::new(request, folder, rate, seconds)?;
            // A value edited by hand outside the limits is not worth losing the request.
            let _ = session.adjust(self.preferences.daw_delay_ms);
            self.notify(format!("Richiesta dalla DAW · {}", session.request.title));
            self.daw = Some(session);
            return Ok(());
        }
        if let DawCommand::Adjust { ms } = command {
            crate::daw::check_delay(ms)?;
            if let Some(daw) = &mut self.daw {
                daw.adjust(ms)?;
            }
            self.preferences.daw_delay_ms = ms;
            return self.paths.save_preferences(&self.preferences);
        }
        // Loops and drums keep their own time: with them running the count would be lost.
        let playing = self.player.is_some()
            || self.render_job.is_some()
            || self.loops.iter().any(|l| matches!(l.state.state, 1..=5 | 10));
        let daw = self.daw.as_mut().context("Nessuna richiesta dalla DAW")?;
        match command {
            DawCommand::Record | DawCommand::Listen if playing => {
                bail!("Ferma batteria e loop prima di registrare per la DAW")
            }
            DawCommand::Record => {
                daw.record(rate, seconds)?;
                self.next_route = Instant::now();
            }
            DawCommand::Listen => {
                daw.listen(rate, seconds)?;
                self.next_route = Instant::now();
            }
            DawCommand::Stop => daw.stop(),
            DawCommand::Select { take } => daw.select(take)?,
            DawCommand::BaseVolume { db } => daw.base_volume(db)?,
            DawCommand::Confirm { overwrite } => daw.confirm(overwrite)?,
            DawCommand::Cancel => self.daw = None,
            DawCommand::Request { .. } | DawCommand::Adjust { .. } => unreachable!(),
        }
        self.daw_wired = false;
        Ok(())
    }
    fn looper(&mut self, n: u16) -> Result<&mut Looper> {
        ensure!(n > 0, "Loop non valido");
        self.loops
            .get_mut(n as usize - 1)
            .context("Loop non disponibile")
    }
    pub fn tick(&mut self) -> Result<()> {
        #[cfg(target_os = "linux")]
        if self.jack_start.is_some() {
            return self.finish_jack_start();
        }
        if self.phase == "stopped" || self.phase == "error" {
            return Ok(());
        }
        #[cfg(target_os = "linux")]
        if self.jack_lost() {
            return Ok(());
        }
        #[cfg(not(target_os = "linux"))]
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
            let learned = self.pedals.as_mut().and_then(|p| {
                let map = p.take_learned()?;
                Some((p.device()?.to_owned(), map))
            });
            if let Some((device, map)) = learned {
                let maps = self
                    .preferences
                    .extra
                    .entry("pedal_maps".into())
                    .or_insert_with(|| json!({}));
                if !maps.is_object() {
                    *maps = json!({});
                }
                maps[device.as_str()] = map.to_value();
                if let Err(e) = self.paths.save_preferences(&self.preferences) {
                    self.notify(format!("Pedaliera · salvataggio non riuscito: {e}"));
                }
            }
        }
        let mut errors = vec![];
        let several = self.channels.iter().flatten().count() > 1;
        let labels = (0..self.channels.len())
            .map(|i| self.channel_label(i))
            .collect::<Vec<_>>();
        for channel in self.channels.iter_mut().flatten() {
            channel.measure();
        }
        for (index, channel) in self.channels.iter_mut().enumerate() {
            let Some(controller) = channel.as_mut().and_then(|c| c.controller.as_mut()) else {
                continue;
            };
            let previous = controller.view.error.clone();
            controller.poll()?;
            if let Some(error) = controller
                .view
                .error
                .clone()
                .filter(|e| Some(e) != previous.as_ref())
            {
                errors.push(if several {
                    format!("{} · {error}", labels[index])
                } else {
                    error
                });
            }
        }
        for error in errors {
            self.notify(error);
        }
        if let Some(graph) = &self.graph
            && let Err(e) = self.matrix.tick(graph)
        {
            self.notify(format!("Matrice JACK · {e}"));
        }
        self.save_matrix();
        // Cards chosen in the Matrice JACK stay open as well.
        #[cfg(target_os = "linux")]
        let (matrix_sources, matrix_targets) = self
            .graph
            .as_ref()
            .map(|graph| self.matrix.clients(&self.listed_ports(graph.read())))
            .unwrap_or_default();
        #[cfg(target_os = "linux")]
        if let Some(bridges) = &mut self.bridges
            && let Some(graph) = &self.graph
        {
            let profiles = self
                .channels
                .iter()
                .flatten()
                .filter_map(|c| c.profile())
                .collect::<Vec<_>>();
            let ports = graph.read();
            // Output bridges open only for the destinations chosen in Routings.
            let wanted = selected_outputs(&self.preferences, &ports, &self.config)
                .into_iter()
                .flatten()
                .filter_map(|name| name.split_once(':').map(|(client, _)| client.to_owned()))
                .collect::<BTreeSet<_>>();
            // Input bridges too: only the cards an input slot is set to use.
            // Taken from the settings, not from the ports present: a bridge
            // that is down has no ports, and would never be asked back up.
            let mut wanted_inputs = crate::routing::input_clients(&self.preferences);
            wanted_inputs.extend(matrix_sources);
            let mut wanted = wanted;
            wanted.extend(matrix_targets);
            let result = bridges.tick(
                &self.paths,
                &self.config,
                &profiles,
                &ports,
                &wanted,
                &wanted_inputs,
            );
            let primary = bridges.primary.clone();
            let inputs = bridges.inputs.clone();
            let notices = std::mem::take(&mut bridges.notices);
            for notice in notices {
                self.notify(notice);
            }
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
                    self.preferences.channels[0].input = ports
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
                    player.gain(self.drum_gain());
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
            if self.drums_unmute_at.is_some_and(|at| at <= frame) {
                self.drums_unmute_at = None;
                if let Some(player) = &self.player {
                    player.gain(self.drum_gain());
                }
            }
        }
        if let Some((at, seconds)) = self.monitor_fade {
            let gain = fade_gain(at, seconds);
            if gain == 0. {
                self.monitor_fade = None;
            }
            if let Some(monitor) = &self.monitor {
                monitor.gain(self.monitor_gain());
            }
        }
        if let Some((at, seconds)) = self.fade {
            let gain = fade_gain(at, seconds);
            if let Some(player) = &self.player {
                player.gain(self.drum_gain() * gain);
            }
            if gain == 0. {
                self.player = None;
                self.drums_unmute_at = None;
                self.fade = None;
                self.configure_sync()?;
            }
        }
        self.link_tick();
        if let Some(daw) = &mut self.daw
            && let Some(message) = daw.tick(self.daw_wired)?
        {
            self.notify(message);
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
                // The Master Play starts only the loops enabled in its L1…L6
                // buttons; the excluded ones stop and wait for their button.
                let excluded =
                    self.master_active && self.settings.master_loops_off.contains(&l.spec.number);
                if excluded {
                    if matches!(l.state.state, 4 | 5 | 10) {
                        l.action("stop", 0.)?;
                    }
                } else if l.state.loop_seconds > 0.
                    && (self.master_active || matches!(l.state.state, 1..=5))
                {
                    self.realign.insert(l.spec.number);
                    l.master_pause()?;
                }
            }
            self.hold_deadline = Some(Instant::now() + Duration::from_secs(3));
        }
        self.drums_unmute_at = None;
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
                self.monitor_fade = None;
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
                // The live monitor fades with loops and drums, then comes back.
                if fade_seconds > 0. && (master || self.player.is_some()) {
                    self.monitor_fade = Some((Instant::now(), fade_seconds));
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
        if self.settings.quantized && action == "record_play" && !matches!(state, 1..=3 | 5) {
            // REC never restarts running drums: it waits for the next round of the
            // playing loops or of the drum phrase. Only stopped drums start here.
            if empty && self.player.is_none() {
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
                    // REC and PLAY both wait for the next round: the longest playing
                    // loop, or the drum phrase when no loop is playing.
                    let reference = self
                        .loops
                        .iter()
                        .filter(|l| matches!(l.state.state, 4 | 5) && l.state.loop_seconds > 0.)
                        .map(|l| (l.state.loop_seconds, l.state.loop_pos))
                        .max_by(|a, b| a.0.total_cmp(&b.0));
                    next_round(
                        position,
                        position + lead,
                        p.intro,
                        p.frames,
                        p.frames / u64::from(p.bars.max(1)),
                        p.rate,
                        reference,
                    )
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
        // Cards whose bridge is closed stay selectable as inputs.
        let ports = self.listed_ports(graph.read());
        let (inputs, outputs) = if crate::isolated::directory().is_some() {
            (
                vec![vec![
                    "FXKit_Bridge:capture_1".into(),
                    "FXKit_Bridge:capture_2".into(),
                ]],
                vec![vec![
                    "FXKit_Bridge:playback_1".into(),
                    "FXKit_Bridge:playback_2".into(),
                ]],
            )
        } else {
            self.input_choices = crate::routing::endpoints(&ports, &self.preferences, &self.config)
                .into_iter()
                .filter(|e| e.role == "input")
                .collect();
            (
                // An input whose card is gone keeps its settings but stays
                // out of the panel and the map until the card comes back.
                channel_inputs(&self.preferences, &ports, &self.config)
                    .into_iter()
                    .map(|input| {
                        if input.iter().any(|name| ports.contains_key(name)) {
                            input
                        } else {
                            vec![]
                        }
                    })
                    .collect(),
                selected_outputs(&self.preferences, &ports, &self.config),
            )
        };
        // A card plugged or unplugged starts or stops its input slot.
        let present =
            |inputs: &[Vec<String>]| inputs.iter().map(|i| !i.is_empty()).collect::<Vec<_>>();
        if present(&inputs) != present(&self.channel_inputs) {
            self.channel_inputs = inputs;
            // Wired at the next routing pass, with the slots now running.
            return self.sync_channels();
        }
        let mut wanted = BTreeSet::new();
        let mut owned_inputs = BTreeSet::new();
        let mut owned_outputs = BTreeSet::new();
        // Each channel: input, its PRE processor if it has ports, then its
        // gain stage (mute and meter), whose output feeds loops and monitor.
        let mut channels = vec![];
        for (index, channel) in self.channels.iter().enumerate() {
            let Some(channel) = channel else {
                continue;
            };
            let input = inputs.get(index).cloned().unwrap_or_default();
            let ins = channel.ports(Some("input_channels"));
            let outs = channel.ports(Some("outputs"));
            let source = if outs.is_empty() {
                input
            } else {
                add_pairs(&mut wanted, &input, &ins);
                owned_inputs.extend(ins);
                outs
            };
            if let Some(settings) = self.preferences.channels.get(index) {
                channel.stage.gain(channel_gain(
                    settings,
                    index == self.preferences.selected_channel,
                ));
            }
            let stage = channel.stage.inputs();
            add_pairs(&mut wanted, &source, &stage);
            owned_inputs.extend(stage);
            let out = channel.stage.outputs().to_vec();
            owned_outputs.extend(out.clone());
            channels.push(out);
        }
        self.channel_inputs = inputs;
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
            for channel in &channels {
                add_pairs(&mut wanted, channel, &ins);
            }
            add_pairs(&mut wanted, &outs, &mix);
            owned_inputs.extend(ins);
            owned_outputs.extend(outs);
        }
        if self.preferences.monitor_enabled
            && let Some(monitor) = &self.monitor
        {
            monitor.gain(self.monitor_gain());
            let ins = monitor.inputs();
            let outs = monitor.outputs();
            for channel in &channels {
                add_pairs(&mut wanted, channel, &ins);
            }
            add_pairs(&mut wanted, &outs, &mix);
            owned_inputs.extend(ins);
            owned_outputs.extend(outs);
        }
        if let Some(p) = &self.player {
            let out = client_ports(&ports, &p.name, true);
            if !self.preferences.bypassed_sources.contains(&p.name) {
                add_pairs(&mut wanted, &out, &mix);
            }
            owned_outputs.extend(out);
        }
        let mut daw = vec![];
        if let Some(session) = self.daw.as_ref().filter(|d| d.plays()) {
            let ins = client_ports(&ports, crate::daw::CLIENT, false);
            let outs = client_ports(&ports, crate::daw::CLIENT, true);
            daw.push(outs.clone());
            add_pairs(&mut wanted, &outs, &mix);
            if session.wants_input() {
                // The same signal the loops record: after the effects, without the backing.
                for channel in &channels {
                    add_pairs(&mut wanted, channel, &ins);
                }
                daw.push(ins.clone());
            }
            owned_inputs.extend(ins);
            owned_outputs.extend(outs);
        }
        if self.tuner.is_some() {
            let ins = client_ports(&ports, "FXKit_Rust_Tuner", false);
            let input = self
                .channel_inputs
                .get(self.preferences.selected_channel)
                .cloned()
                .unwrap_or_default();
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
        self.daw_wired = !daw.is_empty()
            && daw.iter().all(|ports| {
                !ports.is_empty()
                    && ports
                        .iter()
                        .all(|p| wanted.iter().any(|(a, b)| a == p || b == p))
            });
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
            effects: self.effects().map(|e| e.view.clone()).unwrap_or_else(|| Effects {
                device: self
                    .preferences
                    .channels
                    .get(self.preferences.selected_channel)
                    .map(|c| c.device.clone())
                    .unwrap_or_default(),
                available_devices: self.config.effect_control.devices.keys().cloned().collect(),
                parameter_mode: "api".into(),
                ..Effects::default()
            }),
            channels: self.channel_states(),
            selected_channel: self.preferences.selected_channel,
            inputs: self.input_choices.clone(),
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
            tuner: json!({"pitch": self.pitch}),
            daw: self.daw.as_ref().map(crate::daw::Session::view),
            daw_delay_ms: self.preferences.daw_delay_ms,
            link: self.link.view(),
            matrix_levels: external.as_ref().map(|s|s.matrix_levels.clone()).unwrap_or_else(||self.matrix.levels()),
            output_levels: external.as_ref().map(|s|s.levels.clone()).unwrap_or_else(||json!({"ready":self.phase=="running","outputs":self.output_stages.iter().map(|(ports,stage)|json!({"ports":ports,"peaks":stage.peaks(),"db":output_db(&self.preferences,ports)})).collect::<Vec<_>>(),"monitor":self.monitor.as_ref().filter(|_|self.preferences.monitor_enabled).map(|m|m.peaks().into_iter().fold(-120f64,f64::max)),"jack":self.graph.as_ref().map(|g|json!({"sample_rate":g.rate(),"buffer_size":g.buffer()}))})),
            connections: json!({"audio_ready":self.phase=="running","audio_cards":self.audio_cards(),"pedal":self.pedals.as_ref().map(|p|p.snapshot()),"pedal_pressed":self.pedals.as_ref().map(|p|p.pressed()),"chocolate_connected":self.pedals.as_ref().is_some_and(|p|p.connected()),"chocolate_programming":self.pedals.as_ref().is_some_and(|p|p.programming()),"pedal_programmable":self.pedals.as_ref().and_then(|p|p.programmable())}),
            ..Snapshot::default()
        })
    }
    /// JACK ports plus the detected cards whose bridge opens on demand.
    #[cfg_attr(not(target_os = "linux"), allow(unused_mut))]
    fn listed_ports(&self, mut ports: Ports) -> Ports {
        #[cfg(target_os = "linux")]
        if let Some(bridges) = &self.bridges {
            for (name, info) in bridges.placeholders() {
                ports.entry(name).or_insert(info);
            }
        }
        ports
    }
    /// The cards to choose from, only where FX-Kit starts JACK (Windows and macOS).
    fn audio_cards(&self) -> Value {
        #[cfg(not(target_os = "linux"))]
        if let Some(jack) = &self.jack {
            return jack.snapshot();
        }
        Value::Null
    }
    /// The pedal device chosen in the selector, if any.
    fn pedal_device(&self) -> Option<String> {
        self.preferences
            .extra
            .get("pedal_device")
            .and_then(Value::as_str)
            .filter(|d| !d.is_empty())
            .map(str::to_owned)
    }
    /// The learned A..D map of `device`, or the Chocolate CC80..83 profile.
    fn pedal_map(&self, device: Option<&str>) -> fx_kit_core::pedal_map::PedalMap {
        fx_kit_core::pedal_map::PedalMap::from_value(device.and_then(|d| {
            self.preferences
                .extra
                .get("pedal_maps")
                .and_then(|m| m.get(d))
        }))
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
                    switchable: crate::channels::switchable(p),
                    shared: crate::effects::shared(p),
                    patch_save: crate::effects::saves_patches(p),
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
            max_channels: self.config.pre_channels,
        })
    }
    pub fn routing(&mut self) -> Result<Routing> {
        let graph = self.graph.as_ref().context("JACK non disponibile")?;
        let ports = graph.read();
        let channels = self.graph_channels();
        if let Some(dir) = crate::isolated::directory() {
            let mut routing = crate::isolated::snapshot(&dir)?.routing;
            routing.graph = crate::routing_graph::graph(
                &crate::isolated::project(&ports, &routing),
                &routing.matrix_volumes,
                &self.config,
                &self.preferences,
                &channels,
            );
            routing.layout = crate::routing::layout(
                &crate::isolated::project(&ports, &routing),
                &routing.endpoints,
                &self.config,
                &self.channel_nodes(),
                self.preferences.monitor_enabled,
            );
            routing.monitor = self.preferences.monitor_enabled;
            routing.monitor_db = self.preferences.monitor_db;
            routing.bypassed = self.preferences.bypassed_sources.clone();
            routing.bypass_sources = vec![json!({"client":"TLZoom_Drums","label":"Batteria"})];
            routing.candidate = self.routing_candidate.clone();
            return Ok(routing);
        }
        let tidy = crate::routing_graph::graph(
            &self.matrix.view(&ports),
            &self.matrix.volumes(),
            &self.config,
            &self.preferences,
            &channels,
        );
        let ports = self.listed_ports(ports);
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
                &self.channel_nodes(),
                self.preferences.monitor_enabled,
            ),
            bypassed: self.preferences.bypassed_sources.clone(),
            candidate: self.routing_candidate.clone(),
            matrix_volumes: self.matrix.volumes(),
            graph: tidy,
            endpoints,
            monitor: self.preferences.monitor_enabled,
            monitor_db: self.preferences.monitor_db,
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
            #[cfg(not(target_os = "linux"))]
            Some("audio-cards") => {
                if let Command::AudioCards { input, output } = serde_json::from_value(value)? {
                    let message = self.choose_cards(input, output)?;
                    self.notify(message);
                }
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
            Command::PedalDevice { device } => {
                let device = Some(device).filter(|d| !d.is_empty());
                let map = self.pedal_map(device.as_deref());
                self.pedals
                    .as_mut()
                    .context("Pedaliera non configurata")?
                    .configure(device.clone(), map);
                match device {
                    Some(name) => self
                        .preferences
                        .extra
                        .insert("pedal_device".into(), json!(name)),
                    None => self.preferences.extra.remove("pedal_device"),
                };
                self.paths.save_preferences(&self.preferences)?;
                format!(
                    "Pedaliera · {}",
                    self.pedal_device()
                        .unwrap_or_else(|| "automatica (Chocolate)".into())
                )
            }
            // On Windows it is handled above, also with the engine off.
            Command::AudioCards { .. } => anyhow::bail!("Disponibile solo in Windows"),
            Command::PedalLearn { letter } => {
                let pedals = self.pedals.as_mut().context("Pedaliera non configurata")?;
                if letter.is_empty() {
                    pedals.cancel_learn();
                    "Learn annullato".into()
                } else {
                    pedals.start_learn(&letter)?;
                    format!(
                        "Learn {} · premi il tasto sulla pedaliera",
                        letter.replace("-long", " lungo")
                    )
                }
            }
            Command::PedalReset => {
                let device = self.pedal_device().context("scegli prima la pedaliera")?;
                if let Some(maps) = self
                    .preferences
                    .extra
                    .get_mut("pedal_maps")
                    .and_then(Value::as_object_mut)
                {
                    maps.remove(&device);
                }
                self.paths.save_preferences(&self.preferences)?;
                if let Some(pedals) = self.pedals.as_mut() {
                    pedals.configure(Some(device.clone()), Default::default());
                }
                format!("Pedaliera {device} · mappa predefinita CC80–83")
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
            Command::MasterPart { part, enabled } => self.master_part(part, enabled)?,
            Command::Scene {
                action,
                name,
                confirmed,
            } => match action.as_str() {
                "new" => {
                    ensure!(confirmed, "Conferma l’azzeramento dei loop");
                    self.clear_current_loops()?;
                    if !self.settings.master_drums || !self.settings.master_loops_off.is_empty() {
                        self.settings.master_drums = true;
                        self.settings.master_loops_off.clear();
                        atomic_json(&self.paths.drum_file(), &self.settings)?;
                        if let Some(p) = &self.player {
                            p.gain(self.drum_gain());
                        }
                    }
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
            Command::Device { device } => {
                let profile = self
                    .config
                    .effect_control
                    .devices
                    .get(&device)
                    .context("Dispositivo non valido")?
                    .label
                    .clone();
                let index = self.preferences.selected_channel;
                crate::channels::check_device(
                    &self.config,
                    &crate::channels::running(&self.preferences.channels, &self.present_inputs()),
                    index,
                    &device,
                )?;
                ensure!(
                    self.preferences.channels[index].active,
                    "Accendi prima l’ingresso nei Routings"
                );
                self.preferences.channels[index].device = device;
                self.save_routing()?;
                format!("Selezione dispositivo · {profile}")
            }
            Command::Effect { command } => {
                let message = effect_notice(&command);
                let added = (command["op"] == "add-plugin")
                    .then(|| command["plugin"].as_str().map(str::to_owned))
                    .flatten();
                self.effect_controller()?.enqueue(command)?;
                if let Some(plugin) = added {
                    let recent = &mut self.preferences.recent_plugins;
                    recent.retain(|p| *p != plugin);
                    recent.insert(0, plugin);
                    recent.truncate(RECENT_PLUGINS);
                    self.paths.save_preferences(&self.preferences)?;
                }
                message
            }
            Command::PluginFavourite { plugin, enabled } => {
                ensure!(
                    !plugin.is_empty() && plugin.len() <= 4096,
                    "Plugin non valido"
                );
                let favourites = &mut self.preferences.favourite_plugins;
                favourites.retain(|p| *p != plugin);
                if enabled {
                    favourites.push(plugin);
                }
                self.paths.save_preferences(&self.preferences)?;
                if enabled {
                    "Aggiunto ai preferiti"
                } else {
                    "Tolto dai preferiti"
                }
                .into()
            }
            Command::NativeEditor => {
                let effects = self.effect_controller()?;
                let device = effects.device_label().to_owned();
                effects.open_native()?;
                format!("Apertura editor desktop · {device}")
            }
            Command::ChannelSelect { channel } => {
                self.select_channel(channel)?;
                format!("Canale attivo · {}", self.channel_label(channel))
            }
            Command::ChannelPre { channel, enabled } => {
                ensure!(
                    channel < self.preferences.channels.len(),
                    "Canale non disponibile"
                );
                let device = self.preferences.channels[channel].device.clone();
                ensure!(
                    self.config
                        .effect_control
                        .devices
                        .get(&device)
                        .is_some_and(crate::channels::switchable),
                    "Gli effetti di questo dispositivo non si spengono da FX-Kit"
                );
                self.preferences.channels[channel].pre_off = !enabled;
                self.save_routing()?;
                format!(
                    "{} · Effetti PRE {}",
                    self.channel_label(channel),
                    if enabled { "On" } else { "Off" }
                )
            }
            Command::ChannelVolume { channel, db } => {
                ensure!(db.is_finite(), "Volume non valido");
                let settings = self
                    .preferences
                    .channels
                    .get_mut(channel)
                    .context("Canale non disponibile")?;
                settings.db = db.clamp(-60., 6.);
                let gain = channel_gain(settings, channel == self.preferences.selected_channel);
                if let Some(Some(runtime)) = self.channels.get(channel) {
                    runtime.stage.gain(gain);
                }
                self.paths.save_preferences(&self.preferences)?;
                format!("{} · Volume PRE regolato", self.channel_label(channel))
            }
            Command::ChannelRename { channel, name } => {
                ensure!(
                    channel < self.preferences.channels.len(),
                    "Canale non disponibile"
                );
                let name = name.trim();
                ensure!(
                    name.chars().count() <= 24 && !name.chars().any(char::is_control),
                    "Nome canale non valido"
                );
                self.preferences.channels[channel].name = name.into();
                self.paths.save_preferences(&self.preferences)?;
                format!("Canale rinominato · {}", self.channel_label(channel))
            }
            Command::MonitorVolume { db } => {
                ensure!(
                    db.is_finite() && (-60. ..=6.).contains(&db),
                    "Volume non valido"
                );
                self.preferences.monitor_db = db;
                self.save_routing()?;
                "Volume monitor regolato".into()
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
                // Outputs not yet open can be chosen: their bridge opens afterwards.
                let ports = self.listed_ports(ports);
                crate::routing::change(&mut self.preferences, &ports, &self.config, command)?;
                self.save_routing()?;
                routing_message.into()
            }
            Command::JackConnection { pairs, enabled } => {
                let pairs = self.matrix_pairs(pairs)?;
                let graph = self.graph.as_ref().unwrap();
                let listed = self.listed_ports(graph.read());
                let changed = self
                    .matrix
                    .change(graph, &listed, &pairs, Some(enabled), None);
                self.save_matrix();
                changed?;
                routing_message.into()
            }
            Command::MatrixVolume { pairs, db } => {
                let pairs = self.matrix_pairs(pairs)?;
                let graph = self.graph.as_ref().unwrap();
                let listed = self.listed_ports(graph.read());
                let changed = self.matrix.change(graph, &listed, &pairs, None, Some(db));
                self.save_matrix();
                changed?;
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
            Command::Daw { command } => return self.daw_command(command),
            Command::Link { command } => match command {
                LinkCommand::Pair { code, site } => return self.link.pair(&code, site.as_deref()),
                LinkCommand::Unlink => {
                    self.link.unlink();
                    self.leave_daw();
                    return Ok(());
                }
            },
            _ => bail!("Adapter Rust per questo comando ancora da completare"),
        };
        self.notify(message);
        Ok(())
    }
    pub(crate) fn effect_controller(&mut self) -> Result<&mut crate::effects::Controller> {
        self.effects_mut().context("Effetti non disponibili")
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
    /// Writes the Matrice JACK choices when they changed.
    fn save_matrix(&mut self) {
        if let Some(routes) = self.matrix.take_routes() {
            self.preferences.matrix_routes = routes;
            if let Err(e) = self.paths.save_preferences(&self.preferences) {
                self.notify(format!("Matrice JACK non salvata · {e}"));
            }
        }
    }
    fn save_routing(&mut self) -> Result<()> {
        self.preferences.normalize(self.config.pre_channels);
        let synced = self.sync_channels();
        self.paths.save_preferences(&self.preferences)?;
        synced?;
        self.route()
    }
    /// Starts the PRE of every input that is on and stops the others.
    /// Which slots have their input present (cards plugged in).
    fn present_inputs(&self) -> Vec<bool> {
        (0..self.preferences.channels.len())
            .map(|i| {
                self.channel_inputs
                    .get(i)
                    .is_some_and(|input| !input.is_empty())
            })
            .collect()
    }
    fn sync_channels(&mut self) -> Result<()> {
        let count = self.preferences.channels.len();
        self.channels.resize_with(count, || None);
        let present = self.present_inputs();
        // A shared pedal is controlled by the first running input that chose it.
        let mut owners = BTreeSet::new();
        let shared = (0..count)
            .map(|index| {
                let channel = &self.preferences.channels[index];
                channel.active
                    && present[index]
                    && self
                        .config
                        .effect_control
                        .devices
                        .get(&channel.device)
                        .is_some_and(crate::effects::shared)
                    && !owners.insert(channel.device.clone())
            })
            .collect::<Vec<_>>();
        for index in 0..count {
            if !self.preferences.channels[index].active || !present[index] {
                self.channels[index] = None;
            } else if let Some(runtime) = self.channels[index].as_mut() {
                runtime.sync(&self.preferences.channels[index], shared[index])?;
            } else {
                let runtime = crate::channels::start(
                    &self.paths,
                    &self.config,
                    &mut self.preferences.channels,
                    &present,
                    index,
                    shared[index],
                )?;
                self.channels[index] = Some(runtime);
            }
        }
        // The panel follows a running input: the selected one may have lost its card.
        let selected = self.preferences.selected_channel;
        if self.channels.get(selected).is_none_or(Option::is_none)
            && let Some(first) = self.channels.iter().position(Option::is_some)
        {
            self.preferences.selected_channel = first;
        }
        Ok(())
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
                    self.request_loop_action(n, &command.action)?;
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
                    } else if command.action == "editor:channel-next" {
                        let count = self.preferences.channels.len();
                        let next = (1..=count)
                            .map(|step| (self.preferences.selected_channel + step) % count)
                            // Only inputs in use: on and with their card present.
                            .find(|i| self.channels.get(*i).is_some_and(Option::is_some))
                            .context("Nessun ingresso acceso")?;
                        self.select_channel(next)?;
                        self.notify(format!("Canale attivo · {}", self.channel_label(next)));
                    } else if let Some(action) = command.action.strip_prefix("editor:") {
                        let effects = self.effects_mut().context("Effetti non disponibili")?;
                        // C is bypass and, held, On/Off where the processor has
                        // both (Carla); elsewhere either gesture is On/Off.
                        let both = effects.view.state.extra.get("editable") == Some(&json!(true));
                        let action = match (action, both) {
                            ("toggle", true) => "bypass",
                            ("active", false) => "toggle",
                            _ => action,
                        };
                        let effect = json!({"op":action});
                        let message = effect_notice(&effect);
                        effects.enqueue(effect)?;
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
        let channel = self.preferences.selected_channel;
        let selected = routing
            .endpoints
            .iter()
            .find(|e| e.role == "input" && e.channel == Some(channel))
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
            let on = routing
                .endpoints
                .iter()
                .any(|e| e.role == "input" && e.active && e.ports == self.routing_candidate);
            let ports = self.routing_candidate.clone();
            self.command(json!({"kind":"routing","role":"input","ports":ports,"enabled":!on}))?;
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
            !self
                .channels
                .iter()
                .flatten()
                .any(|c| c.controller.as_ref().is_some_and(|c| c.view.busy)),
            "Attendi il completamento del comando effetti"
        );
        fs::create_dir_all(folder)?;
        for l in &mut self.loops {
            l.capture(&folder.join(format!("loop-{}.slsess", l.spec.number)))?;
        }
        // Channel 1 keeps the format of earlier versions; the others follow
        // in "pre_channels", each Carla project as effects-pre-N.carxp.
        let mut others = vec![];
        for index in 1..self.channels.len() {
            let number = index + 1;
            let Some(controller) = self.channels[index]
                .as_mut()
                .and_then(|c| c.controller.as_mut())
            else {
                continue;
            };
            let effects = if controller.view.state.connected {
                let stage = tempfile::tempdir_in(folder)?;
                let data = controller.scene("scene-save", stage.path(), None)?;
                let project = stage.path().join("effects.carxp");
                if project.is_file() {
                    fs::rename(project, folder.join(format!("effects-pre-{number}.carxp")))?;
                }
                Some(data)
            } else {
                None
            };
            others
                .push(json!({"channel":number,"device":controller.view.device,"effects":effects}));
        }
        let first = self
            .channels
            .first_mut()
            .and_then(|c| c.as_mut())
            .and_then(|c| c.controller.as_mut());
        let device = first.as_ref().map(|c| c.view.device.clone());
        let settings = Settings {
            version: 1,
            instances: self.config.loops.instances,
            drums: self.settings.clone(),
            effects: first
                .filter(|c| c.view.state.connected)
                .map(|c| c.scene("scene-save", folder, None))
                .transpose()?,
            additional: BTreeMap::from([
                ("effect_device".into(), json!(device)),
                ("pre_channels".into(), json!(others)),
            ]),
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
        let mut compatible = true;
        // A chain saved under a replaced device loads as one of the new device;
        // the settings of older versions have no equivalent.
        let devices = self.config.effect_control.clone();
        let current = |device: Option<&str>, effects: &Value| {
            let device = device.unwrap_or_default();
            if effects["kind"] == "carla" {
                devices.current(device).to_owned()
            } else {
                device.to_owned()
            }
        };
        if let Some(controller) = self
            .channels
            .first_mut()
            .and_then(|c| c.as_mut())
            .and_then(|c| c.controller.as_mut())
            && let Some(data) = &settings.effects
            && current(
                settings
                    .additional
                    .get("effect_device")
                    .and_then(Value::as_str),
                data,
            ) == controller.view.device
        {
            compatible &= controller.restore_scene(folder, data)?;
        }
        let others = settings
            .additional
            .get("pre_channels")
            .and_then(Value::as_array)
            .cloned()
            .unwrap_or_default();
        for saved in others {
            let Some(number) = saved["channel"].as_u64().map(|n| n as usize) else {
                continue;
            };
            let Some(controller) = number
                .checked_sub(1)
                .filter(|i| *i > 0)
                .and_then(|i| self.channels.get_mut(i))
                .and_then(|c| c.as_mut())
                .and_then(|c| c.controller.as_mut())
            else {
                continue;
            };
            if current(saved["device"].as_str(), &saved["effects"]) != controller.view.device
                || saved["effects"].is_null()
            {
                continue;
            }
            let stage = tempfile::tempdir_in(folder)?;
            let project = folder.join(format!("effects-pre-{number}.carxp"));
            if project.is_file() {
                fs::copy(project, stage.path().join("effects.carxp"))?;
            }
            compatible &= controller.restore_scene(stage.path(), &saved["effects"])?;
        }
        Ok(compatible)
    }
    /// The input whose controller serves input `index`: itself, or for a
    /// shared pedal the running input that holds its MIDI connection.
    fn controller_slot(&self, index: usize) -> Option<usize> {
        let runtime = self.channels.get(index)?.as_ref()?;
        if runtime.controller.is_some() {
            return Some(index);
        }
        let device = &self.preferences.channels.get(index)?.device;
        // A processor runs one instance per input: switched off, the input
        // has no controller and must not borrow another input's instance.
        if !self
            .config
            .effect_control
            .devices
            .get(device)
            .is_some_and(crate::effects::shared)
        {
            return None;
        }
        self.channels.iter().position(|c| {
            c.as_ref()
                .and_then(|r| r.controller.as_ref())
                .is_some_and(|c| &c.view.device == device)
        })
    }
    fn effects(&self) -> Option<&crate::effects::Controller> {
        let slot = self.controller_slot(self.preferences.selected_channel)?;
        self.channels[slot].as_ref()?.controller.as_ref()
    }
    fn effects_mut(&mut self) -> Option<&mut crate::effects::Controller> {
        let slot = self.controller_slot(self.preferences.selected_channel)?;
        self.channels[slot].as_mut()?.controller.as_mut()
    }
    fn channel_label(&self, index: usize) -> String {
        self.preferences
            .channels
            .get(index)
            .map(|c| crate::channels::label(c, index, self.input_label(&c.input)))
            .unwrap_or_default()
    }
    /// The inputs as the JACK graph names them: the user's name, else the
    /// number on the card, else the full name when two cards share a number.
    fn graph_channels(&self) -> Vec<crate::routing_graph::Channel> {
        let numbers = self
            .preferences
            .channels
            .iter()
            .map(|c| {
                let ports = c.input.iter().filter_map(|p| p.rsplit_once('_'));
                let number = ports.map(|(_, n)| n).collect::<Vec<_>>().join("+");
                (c.active, number)
            })
            .collect::<Vec<_>>();
        let channels = self.preferences.channels.iter().enumerate();
        channels
            .map(|(index, c)| {
                let number = &numbers[index].1;
                let same = numbers.iter().filter(|(on, n)| *on && n == number);
                let title = self.channel_label(index);
                let unique = !number.is_empty() && same.count() <= 1;
                let id = if c.name.trim().is_empty() && unique {
                    number.clone()
                } else {
                    title.clone()
                };
                let device = self.config.effect_control.devices.get(&c.device);
                let effect = device.map(|p| p.label.clone()).unwrap_or_default();
                crate::routing_graph::Channel { id, effect, title }
            })
            .collect()
    }
    fn input_label(&self, ports: &[String]) -> Option<&str> {
        self.input_choices
            .iter()
            .find(|e| e.ports == ports)
            .map(|e| e.label.as_str())
    }
    fn select_channel(&mut self, index: usize) -> Result<()> {
        ensure!(
            self.preferences
                .channels
                .get(index)
                .is_some_and(|c| c.active),
            "Ingresso spento"
        );
        self.preferences.selected_channel = index;
        // The tuner listens to the selected channel.
        self.save_routing()
    }
    fn channel_states(&self) -> Vec<ChannelState> {
        self.preferences
            .channels
            .iter()
            .enumerate()
            .map(|(index, channel)| {
                let runtime = self.channels.get(index).and_then(Option::as_ref);
                let controller = self
                    .controller_slot(index)
                    .and_then(|slot| self.channels[slot].as_ref())
                    .and_then(|r| r.controller.as_ref());
                let input = self.channel_inputs.get(index).cloned().unwrap_or_default();
                ChannelState {
                    name: channel.name.clone(),
                    input_label: self.input_label(&channel.input).unwrap_or("").into(),
                    active: channel.active && !input.is_empty(),
                    input,
                    device: channel.device.clone(),
                    muted: index != self.preferences.selected_channel,
                    pre_off: runtime.is_some() && controller.is_none(),
                    db: channel.db,
                    peak_db: runtime
                        .filter(|r| r.stage.alive())
                        .map(crate::channels::Runtime::level_db),
                    connected: controller.is_some_and(|c| c.view.state.connected),
                }
            })
            .collect()
    }
    fn channel_nodes(&self) -> Vec<crate::routing::ChannelNode> {
        (0..self.preferences.channels.len())
            .filter_map(|index| {
                let channel = &self.preferences.channels[index];
                let input = self.channel_inputs.get(index).filter(|i| !i.is_empty())?;
                let runtime = self.channels.get(index).and_then(Option::as_ref);
                let device = self
                    .config
                    .effect_control
                    .devices
                    .get(&channel.device)
                    .map(|p| p.label.clone())
                    .unwrap_or_default();
                Some(crate::routing::ChannelNode {
                    index,
                    label: format!("{} · {device}", self.channel_label(index)),
                    ports: runtime.map(|r| r.ports(None)).unwrap_or_default(),
                    input: input.clone(),
                    muted: index != self.preferences.selected_channel,
                })
            })
            .collect()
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
/// Length of the list of plug-ins added last.
const RECENT_PLUGINS: usize = 12;
fn effect_notice(command: &Value) -> String {
    match command["op"].as_str() {
        Some("parameters") => "Lettura parametri effetto",
        Some("set-parameters") => "Aggiornamento parametri effetto",
        Some("plugin-editor") => "Apertura GUI del plugin",
        Some("set-file") => "Caricamento file del plugin",
        Some("patch-select") => "Selezione patch",
        Some("patch-save") => "Salvataggio patch",
        Some("select-effect") => "Selezione effetto",
        Some("add-plugin") => "Aggiunta effetto…",
        Some("move-plugin") => "Spostamento effetto",
        Some("remove-plugin") => "Rimozione effetto",
        Some("undo-remove") => "Ripristino effetto…",
        Some("toggle" | "active") => "Effetto · On/Off",
        Some("bypass") => "Effetto · Bypass",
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
/// First drum frame at or after `earliest` where the next round starts, seen
/// from the drum frame `now`.
/// With a playing reference loop (length, position in seconds) it is that loop's
/// own next wrap, which may not line up with the drum start when the loop was
/// recorded later; the estimate is snapped to the bar grid of the drums.
fn next_round(
    now: u64,
    earliest: u64,
    intro: u64,
    phrase: u64,
    bar: u64,
    rate: u32,
    reference: Option<(f64, f64)>,
) -> u64 {
    let bar = bar.max(1);
    let Some((length, position)) = reference else {
        let phrase = phrase.max(1);
        return intro + earliest.saturating_sub(intro).div_ceil(phrase) * phrase;
    };
    let rate = f64::from(rate);
    let bars = |frames: f64| (frames / bar as f64).round().max(0.) as u64 * bar;
    let cycle = bars(length * rate).max(bar);
    // Frames left before the reference loop wraps, counted from now.
    let left = (length - position).max(0.) * rate;
    let mut wrap = intro + bars(now.saturating_sub(intro) as f64 + left);
    while wrap < earliest {
        wrap += cycle;
    }
    wrap
}
/// Linear fade from full level to silence over `seconds`, as for drums and monitor.
fn fade_gain(at: Instant, seconds: f64) -> f64 {
    if seconds == 0. {
        0.
    } else {
        (1. - at.elapsed().as_secs_f64() / seconds).max(0.)
    }
}
/// Linear gain of a volume in dB; -60 dB silences.
fn level_gain(db: f64) -> f64 {
    if db <= -60. {
        0.
    } else {
        fx_kit_core::audio::db_gain(db)
    }
}
/// Gain of an input after its PRE effects: mute, else its volume (-60 dB silences).
/// Only the selected input sounds: the others are silent.
fn channel_gain(channel: &crate::paths::Channel, selected: bool) -> f64 {
    if !selected || channel.db <= -60. {
        0.
    } else {
        fx_kit_core::audio::db_gain(channel.db)
    }
}

#[cfg(test)]
mod tests {
    use super::{fade_gain, next_round};
    #[test]
    fn fade_gain_falls_linearly_to_silence() {
        let now = std::time::Instant::now();
        assert_eq!(fade_gain(now, 0.), 0.);
        let half = fade_gain(now - std::time::Duration::from_secs(1), 2.);
        assert!((half - 0.5).abs() < 0.05, "{half}");
        assert_eq!(fade_gain(now - std::time::Duration::from_secs(3), 2.), 0.);
    }
    #[test]
    fn next_round_follows_the_reference_loop() {
        // 48 kHz, 1 s bars, 4-bar drum phrase, intro of 2 bars.
        let (rate, bar, phrase, intro) = (48_000, 48_000, 192_000, 96_000);
        // 8-bar loop recorded from bar 4: at bar 6 + 0.25 it is 2.25 s in, the
        // next wrap is at bar 12 (4 + 8), not at bar 8.
        let now = intro + 6 * bar + bar / 4;
        assert_eq!(
            next_round(now, now + 512, intro, phrase, bar, rate, Some((8., 2.25))),
            intro + 12 * bar
        );
        // A stale position just before a wrap that already happened moves on
        // to the following round.
        let now = intro + 12 * bar + 100;
        assert_eq!(
            next_round(now, now + 512, intro, phrase, bar, rate, Some((8., 7.99))),
            intro + 20 * bar
        );
        // No playing loop: the next drum phrase.
        assert_eq!(
            next_round(now, now + 512, intro, phrase, bar, rate, None),
            intro + 16 * bar
        );
    }
}
