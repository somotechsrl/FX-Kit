//! Own one SooperLooper process and translate commands using the shared transitions.
//! OSC callbacks carry a per-activation nonce; fades restore gain only after acknowledgement.
use crate::{
    paths::{FullConfig, Paths},
    processes::OwnedProcess,
};
use anyhow::{Context, Result, bail, ensure};
use fx_kit_core::{
    api::LoopState,
    config::Instance,
    controls,
    osc::{Argument as A, Message},
};
use std::{
    fs,
    net::{SocketAddr, UdpSocket},
    path::{Path, PathBuf},
    process::Command,
    time::{Duration, Instant},
};
use uuid::Uuid;

#[cfg(windows)]
fn ignore_icmp_unreachable(socket: &UdpSocket) -> std::io::Result<()> {
    use std::{os::windows::io::AsRawSocket, ptr::null_mut};
    use windows_sys::Win32::Networking::WinSock::{SIO_UDP_CONNRESET, WSAGetLastError, WSAIoctl};

    // Pings may reach the local port before SooperLooper binds it.
    let enabled = 0i32;
    let mut returned = 0;
    let result = unsafe {
        WSAIoctl(
            socket.as_raw_socket() as usize,
            SIO_UDP_CONNRESET,
            std::ptr::from_ref(&enabled).cast(),
            size_of::<i32>() as u32,
            null_mut(),
            0,
            &mut returned,
            null_mut(),
            None,
        )
    };
    if result != 0 {
        return Err(std::io::Error::from_raw_os_error(unsafe {
            WSAGetLastError()
        }));
    }
    Ok(())
}

pub struct Looper {
    process: OwnedProcess,
    socket: UdpSocket,
    address: SocketAddr,
    url: String,
    callback: String,
    pub spec: Instance,
    pub state: LoopState,
    session: PathBuf,
    last_update: Instant,
    last_tick: Instant,
    last_ping: Instant,
    startup_deadline: Option<Instant>,
    save_at: Option<Instant>,
    fade: Option<(Instant, f64, String)>,
    confirmation: Option<(String, i32, Instant, Instant)>,
    after_fade: Option<String>,
    dub_active: bool,
    dub_undo: bool,
    undo_pending: bool,
    undo_pause: u8,
    was_playing: bool,
    late_hit_window: f64,
    record_arm: Option<(f64, Instant)>,
    record_arm_waiting: bool,
    pans: [f64; 2],
    sync_enabled: bool,
    operation_error: Option<String>,
    notices: Vec<String>,
    pub error: Option<String>,
}
fn s(v: impl Into<String>) -> A {
    A::String(v.into())
}
fn f(v: f64) -> A {
    A::Float(v as f32)
}
fn numeric(v: &A) -> Option<f64> {
    match v {
        A::Float(v) => Some(*v as f64),
        A::Int(v) => Some(*v as f64),
        A::Double(v) => Some(*v),
        _ => None,
    }
}
impl Looper {
    pub fn start(paths: &Paths, config: &FullConfig, number: u16) -> Result<Self> {
        let spec = config.loops.instance(number)?;
        let session = paths
            .root
            .join(if number == 1 && config.loops.primary_client {
                "state/looper.slsess".into()
            } else {
                format!("state/looper-{number}.slsess")
            });
        let socket = UdpSocket::bind("127.0.0.1:0")?;
        #[cfg(windows)]
        ignore_icmp_unreachable(&socket)?;
        socket.set_nonblocking(true)?;
        let url = format!("osc.udp://{}/", socket.local_addr()?);
        // Reserve the OSC port before spawning, rather than accidentally controlling an existing engine.
        let reservation =
            UdpSocket::bind(("127.0.0.1", spec.osc_port)).context("Porta OSC già in uso")?;
        let mut command = Command::new("sooperlooper");
        command.args([
            "-j",
            &spec.client,
            "-p",
            &spec.osc_port.to_string(),
            "-l",
            "1",
            "-c",
            "2",
            "-t",
            &config.loop_seconds.to_string(),
            "-D",
            "no",
        ]);
        let mut notices = vec![];
        if session.is_file() {
            if let Err(error) = fx_kit_core::scenes::session_audio(&session) {
                let kept = quarantine_session(&session)?;
                notices.push(format!(
                    "Loop {number} · sessione non leggibile ({error}): avviato vuoto, file conservato in {}",
                    kept.display()
                ));
            } else {
                command.arg("-L").arg(&session);
            }
        }
        drop(reservation);
        #[cfg(target_os = "linux")]
        paths.bind_locally(&mut command)?;
        let process = OwnedProcess::spawn(
            &mut command,
            &spec.client,
            &paths.root.join("log/looper-rust.log"),
        )?;
        let address = SocketAddr::from(([127, 0, 0, 1], spec.osc_port));
        let quit = socket.try_clone()?;
        let process = process.asked_to_stop(move || {
            quit.send_to(&Message::new("/quit", vec![]).encode()?, address)?;
            Ok(())
        });
        Ok(Self {
            process,
            socket,
            address,
            url,
            callback: format!("/update/{}", Uuid::new_v4().simple()),
            spec,
            state: LoopState {
                state: -1,
                ..LoopState::default()
            },
            session,
            last_update: Instant::now(),
            last_tick: Instant::now(),
            last_ping: Instant::now() - Duration::from_secs(2),
            startup_deadline: None,
            save_at: None,
            fade: None,
            confirmation: None,
            after_fade: None,
            dub_active: false,
            dub_undo: false,
            undo_pending: false,
            undo_pause: 0,
            was_playing: false,
            late_hit_window: 500.,
            record_arm: None,
            record_arm_waiting: false,
            pans: [0., 1.],
            sync_enabled: false,
            operation_error: None,
            notices,
            error: None,
        })
    }
    /// Starts this SooperLooper again, reloading its saved session.
    pub fn restart(&mut self, paths: &Paths, config: &FullConfig) -> Result<()> {
        let number = self.spec.number;
        self.process.terminate()?;
        *self = Self::start(paths, config, number)?;
        Ok(())
    }
    pub fn send(&self, path: &str, args: Vec<A>) -> Result<()> {
        self.socket
            .send_to(&Message::new(path, args).encode()?, self.address)?;
        Ok(())
    }
    pub fn global(&self, name: &str, value: f64) -> Result<()> {
        fx_kit_core::osc::set_global(&self.socket, self.address, name, value)
    }
    pub fn set(&self, name: &str, value: f64) -> Result<()> {
        self.send("/sl/0/set", vec![s(name), f(value)])
    }
    pub fn hit(&self, name: &str) -> Result<()> {
        self.send("/sl/0/hit", vec![s(name)])
    }
    fn query(&self, name: &str, path: &str) -> Result<()> {
        self.send("/sl/0/get", vec![s(name), s(&self.url), s(path)])
    }
    fn setup(&mut self) -> Result<()> {
        for (name, value) in [
            ("selected_loop_num", 0.),
            ("dry", 0.),
            ("wet", 1.),
            ("input_gain", 1.),
            ("auto_disable_latency", 1.),
            ("late_hit_window_ms", 500.),
        ] {
            self.global(name, value)?;
        }
        for (name, value) in [
            ("dry", 0.),
            ("input_gain", 1.),
            ("feedback", 1.),
            ("rec_thresh", 0.),
            ("quantize", 0.),
            ("round", 0.),
            ("sync", 0.),
            ("playback_sync", 0.),
            ("use_common_ins", 1.),
            ("use_common_outs", 1.),
            ("fade_samples", 64.),
        ] {
            self.set(name, value)?;
        }
        if !self.session.is_file() {
            self.set("wet", 1.)?;
        } else {
            self.hit("pause_on")?;
        }
        self.subscribe()?;
        self.state.ready = true;
        Ok(())
    }
    fn subscribe(&self) -> Result<()> {
        self.send(
            "/get",
            vec![s("late_hit_window_ms"), s(&self.url), s(&self.callback)],
        )?;
        for name in [
            "state",
            "loop_len",
            "loop_pos",
            "in_peak_meter",
            "out_peak_meter",
            "wet",
            "pan_1",
            "pan_2",
        ] {
            self.send(
                "/sl/0/register_auto_update",
                vec![s(name), A::Int(20), s(&self.url), s(&self.callback)],
            )?;
            self.query(name, &self.callback)?;
        }
        Ok(())
    }
    pub fn sync(&mut self, enabled: bool, tempo: u32, meter: u32, running: bool) -> Result<()> {
        self.sync_enabled = enabled;
        for name in [
            "quantize",
            "round",
            "sync",
            "playback_sync",
            "mute_quantized",
        ] {
            self.set(name, f64::from(enabled))?;
        }
        self.set("relative_sync", 0.)?;
        self.set("overdub_quantized", 0.)?;
        for (name, value) in [
            ("smart_eighths", 0.),
            ("eighth_per_cycle", 2. * meter as f64),
            ("use_midi_start", 0.),
            ("use_midi_stop", 0.),
            ("output_midi_clock", 0.),
            ("send_midi_start_on_trigger", 0.),
            (
                "sync_source",
                if enabled {
                    if running { -2. } else { -3. }
                } else {
                    0.
                },
            ),
            ("tempo", tempo as f64),
        ] {
            self.global(name, value)?;
        }
        Ok(())
    }
    pub fn set_volume(&mut self, db: f64) -> Result<()> {
        self.set("wet", controls::loop_gain(db)?)?;
        self.state.volume_db = Some(db);
        self.schedule_save();
        Ok(())
    }
    pub fn set_pan(&mut self, pan: f64) -> Result<()> {
        let (a, b) = controls::pan_positions(pan)?;
        self.set("pan_1", a)?;
        self.set("pan_2", b)?;
        self.state.pan = pan;
        self.schedule_save();
        Ok(())
    }
    fn schedule_save(&mut self) {
        self.save_at = Some(Instant::now() + Duration::from_millis(700));
    }
    /// Operation failures that cancel a single request without stopping the engine.
    pub fn take_notices(&mut self) -> Vec<String> {
        std::mem::take(&mut self.notices)
    }
    pub fn busy(&self) -> bool {
        self.record_arm.is_some()
            || self.fade.is_some()
            || self.confirmation.is_some()
            || self.undo_pause > 0
            || self.state.record_waiting
    }
    pub fn arm_record(&mut self) -> Result<()> {
        ensure!(self.record_arm.is_none(), "REC già in preparazione");
        self.record_arm = Some((self.late_hit_window, Instant::now()));
        self.record_arm_waiting = true;
        // Scheduled REC must await the next boundary, without the manual late-hit correction.
        self.global("late_hit_window_ms", 0.)?;
        self.send(
            "/get",
            vec![s("late_hit_window_ms"), s(&self.url), s(&self.callback)],
        )
    }
    fn cancel_record_arm(&mut self) -> Result<()> {
        self.record_arm_waiting = false;
        if let Some((value, _)) = self.record_arm.take() {
            self.global("late_hit_window_ms", value)?;
        }
        Ok(())
    }
    pub fn action(&mut self, action: &str, seconds: f64) -> Result<()> {
        ensure!(
            self.state.ready && self.state.state >= 0,
            "Looper non ancora pronto"
        );
        ensure!(
            [
                "record",
                "record_play",
                "record_in_place",
                "restart",
                "overdub",
                "pause",
                "pause_toggle",
                "stop",
                "stop_fade",
                "undo",
                "clear"
            ]
            .contains(&action),
            "Comando loop non valido"
        );
        // An instant stop or a Clear during a fade completes it at once.
        if matches!(action, "stop" | "clear")
            && let Some(fade) = &mut self.fade
        {
            fade.1 = 0.;
            fade.2 = if action == "clear" { "clear" } else { "pause" }.into();
            return Ok(());
        }
        if self.record_arm.is_some() {
            self.cancel_record_arm()?;
            if self.state.state == 1 {
                self.hit("record")?;
            }
            return Ok(());
        }
        if self.fade.is_some() || self.confirmation.is_some() {
            self.after_fade = Some(action.into());
            return Ok(());
        }
        if self.state.record_waiting {
            self.state.record_waiting = false;
            self.state.intro_pending = false;
            return Ok(());
        }
        if action == "undo" {
            return self.undo();
        }
        // Pause On/Off: an instant pause, resumed from the same point without
        // waiting for Sync; the engine restores Sync right after.
        if action == "pause_toggle" {
            if self.state.state == 14 && self.state.loop_seconds > 0. {
                self.set("quantize", 0.)?;
                self.set("mute_quantized", 0.)?;
                return self.hit("pause_off");
            }
            return self.begin_fade("pause", 0.);
        }
        // Stop only stops: instant, or faded with the Master fade time.
        if action == "stop" || action == "stop_fade" {
            return self.begin_fade("pause", if action == "stop" { 0. } else { seconds });
        }
        // Clear is instant: the loop is silenced and erased at once, never faded.
        if action == "clear" {
            return self.begin_fade(action, 0.);
        }
        if action == "pause" && self.state.state != 14 {
            return self.begin_fade(action, seconds);
        }
        self.apply(if action == "record_in_place" {
            "record"
        } else {
            action
        })
    }
    pub fn apply(&mut self, action: &str) -> Result<()> {
        let t = controls::transition(action, self.state.state, self.state.loop_seconds);
        for c in t.commands {
            self.hit(&c)?;
        }
        // Retain actual audio state until its next OSC acknowledgement.
        if action == "clear" {
            self.was_playing = false;
            self.dub_active = false;
            self.dub_undo = false;
            self.undo_pending = false;
        }
        if t.save {
            self.schedule_save();
        }
        Ok(())
    }
    fn undo(&mut self) -> Result<()> {
        if self.state.loop_seconds <= 0. || self.busy() {
            return Ok(());
        }
        if self.state.state == 5 {
            if !self.undo_pending {
                self.undo_pending = true;
                self.hit("overdub")?;
            }
        } else if matches!(self.state.state, 4 | 14) && self.dub_undo {
            if self.state.state == 14 {
                self.undo_pause = 1;
                self.global("wet", 0.)?;
            }
            self.hit("undo")?;
            self.dub_undo = false;
            self.schedule_save();
        }
        Ok(())
    }
    pub fn begin_fade(&mut self, action: &str, seconds: f64) -> Result<()> {
        self.cancel_record_arm()?;
        ensure!(
            seconds.is_finite() && (0. ..=10.).contains(&seconds),
            "Sfumatura non valida"
        );
        if matches!(self.state.state, 0 | 14) {
            if action == "clear" {
                self.apply("clear")?;
            }
            return Ok(());
        }
        if matches!(self.state.state, 2 | 3) {
            self.hit("record")?;
        } else if self.state.state == 5 {
            self.hit("overdub")?;
        }
        self.fade = Some((Instant::now(), seconds, action.into()));
        Ok(())
    }
    pub fn master_pause(&mut self) -> Result<()> {
        self.cancel_record_arm()?;
        self.was_playing = matches!(self.state.state, 1..=5);
        self.state.record_waiting = false;
        self.state.intro_pending = false;
        self.fade = None;
        self.confirmation = None;
        self.after_fade = None;
        self.global("wet", 1.)?;
        self.set("quantize", 0.)?;
        self.set("mute_quantized", 0.)?;
        if matches!(self.state.state, 2 | 3) {
            self.hit("record")?;
        } else if self.state.state == 5 {
            self.hit("overdub")?;
        }
        if self.was_playing {
            self.hit("pause_on")?;
        }
        Ok(())
    }
    pub fn master_resume(&mut self) -> Result<()> {
        if self.was_playing && self.state.state == 14 {
            self.set("quantize", 0.)?;
            self.set("mute_quantized", 0.)?;
            self.hit("pause_off")?;
        }
        self.was_playing = false;
        Ok(())
    }
    pub fn tick(&mut self) -> Result<()> {
        self.process.check()?;
        // While the engine was busy elsewhere, e.g. closing Carla, nobody was
        // asking: that time is not silence of the looper.
        if self.last_tick.elapsed() >= Duration::from_secs(1) {
            self.last_update = Instant::now();
        }
        self.last_tick = Instant::now();
        if !self.state.ready {
            self.startup_deadline.get_or_insert_with(|| {
                Instant::now() + Duration::from_secs(if cfg!(windows) { 40 } else { 20 })
            });
        }
        if self.record_arm_waiting
            && self
                .record_arm
                .as_ref()
                .is_some_and(|(_, at)| at.elapsed() >= Duration::from_secs(5))
        {
            // Only this REC is abandoned; the loop and the rest of the rig keep playing.
            self.cancel_record_arm()?;
            self.notices.push(format!(
                "Loop {} · REC Sync: armamento non confermato, REC annullato",
                self.spec.number
            ));
        }
        if self.last_ping.elapsed() >= Duration::from_secs(1) {
            self.send("/ping", vec![s(&self.url), s("/pong")])?;
            self.last_ping = Instant::now();
        }
        let mut buffer = [0; 65536];
        for _ in 0..256 {
            let (n, from) = match self.socket.recv_from(&mut buffer) {
                Ok(v) => v,
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => break,
                Err(e) => return Err(e.into()),
            };
            if from != self.address {
                continue;
            }
            let Ok(m) = Message::decode(&buffer[..n]) else {
                continue;
            };
            if m.path == "/pong" {
                if !self.state.ready {
                    self.setup()?;
                    self.startup_deadline = None;
                }
                self.last_update = Instant::now();
            } else if m.path == self.callback
                && m.args.len() >= 3
                && matches!(numeric(&m.args[0]), Some(0.) | Some(-2.))
            {
                let (A::String(name), Some(v)) = (&m.args[1], numeric(&m.args[2])) else {
                    continue;
                };
                if !v.is_finite() {
                    continue;
                }
                self.last_update = Instant::now();
                match name.as_str() {
                    "late_hit_window_ms" => {
                        if self.record_arm_waiting && v == 0. {
                            self.record_arm_waiting = false;
                            self.apply("record")?;
                        } else if self.record_arm.is_none() {
                            self.late_hit_window = v;
                        }
                    }
                    "state" => {
                        self.state.state = v as i32;
                        if matches!(self.state.state, 2 | 3) && !self.record_arm_waiting {
                            self.cancel_record_arm()?;
                        }
                        if self.state.state == 5 {
                            self.dub_active = true;
                        } else if matches!(self.state.state, 4 | 14) && self.dub_active {
                            self.dub_active = false;
                            self.dub_undo = true;
                        } else if matches!(self.state.state, 0..=3) {
                            self.dub_active = false;
                            self.dub_undo = false;
                        }
                        if self.undo_pending && matches!(self.state.state, 4 | 14) {
                            self.undo_pending = false;
                            self.undo()?;
                        }
                        if self.undo_pause == 1 && self.state.state == 4 {
                            self.undo_pause = 2;
                            self.set("mute_quantized", 0.)?;
                            self.hit("pause_on")?;
                        } else if self.undo_pause == 2 && self.state.state == 14 {
                            self.undo_pause = 0;
                            self.global("wet", 1.)?;
                        }
                    }
                    "loop_len" => self.state.loop_seconds = v.max(0.),
                    "loop_pos" => self.state.loop_pos = v.max(0.),
                    "wet" => self.state.volume_db = Some(controls::loop_db(v)),
                    "out_peak_meter" => {
                        self.state.output_meter = v;
                        self.state.output_db = Some(fx_kit_core::audio::gain_db(v));
                    }
                    "pan_1" | "pan_2" => {
                        self.pans[usize::from(name == "pan_2")] = v;
                        self.state.pan = controls::pan_value(self.pans[0], self.pans[1]);
                    }
                    _ => {}
                }
            } else if let Some((path, state, _, _)) = &self.confirmation
                && m.path == *path
                && m.args.get(1) == Some(&s("state"))
                && m.args.get(2).and_then(numeric) == Some(*state as f64)
            {
                self.confirmation = None;
                self.set("mute_quantized", f64::from(self.sync_enabled))?;
                self.global("wet", 1.)?;
                if let Some(action) = self.after_fade.take() {
                    self.action(&action, 0.)?;
                }
            } else if m.path == "/error" {
                self.operation_error = Some(format!("SooperLooper: {:?}", m.args));
            }
        }
        if let Some((started, seconds, action)) = self.fade.clone() {
            let gain = if seconds == 0. {
                0.
            } else {
                (1. - started.elapsed().as_secs_f64() / seconds).max(0.)
            };
            self.global("wet", gain)?;
            if gain == 0. {
                self.set("mute_quantized", 0.)?;
                self.hit("pause_on")?;
                let expected = if action == "clear" {
                    self.apply("clear")?;
                    0
                } else {
                    14
                };
                self.confirmation = Some((
                    format!("/fade/{}", Uuid::new_v4().simple()),
                    expected,
                    Instant::now(),
                    Instant::now(),
                ));
                self.fade = None;
                self.schedule_save();
            }
        }
        if self
            .confirmation
            .as_ref()
            .is_some_and(|(_, _, started, _)| started.elapsed() >= Duration::from_secs(5))
        {
            // The faded loop stays silent (wet 0) while the others keep playing.
            self.confirmation = None;
            self.after_fade = None;
            self.notices.push(format!(
                "Loop {} · pausa non confermata, loop mantenuto silenzioso",
                self.spec.number
            ));
        }
        if let Some((path, _, _, queried)) = &mut self.confirmation
            && queried.elapsed() >= Duration::from_millis(30)
        {
            *queried = Instant::now();
            let path = path.clone();
            self.query("state", &path)?;
        }
        ensure!(
            self.startup_deadline.map_or_else(
                || self.last_update.elapsed() < Duration::from_secs(5),
                |deadline| Instant::now() < deadline,
            ),
            "{} non risponde",
            self.spec.client
        );
        self.state.transport_busy = self.busy();
        if self.save_at.is_some_and(|t| Instant::now() >= t)
            && !self.busy()
            && !matches!(self.state.state, 1..=3 | 5)
        {
            self.save_session(&self.session.clone())?;
            self.save_at = None;
        }
        if let Some(error) = self.operation_error.take() {
            self.notices
                .push(format!("Loop {} · {error}", self.spec.number));
        }
        Ok(())
    }
    pub fn save_session(&self, path: &Path) -> Result<()> {
        self.send(
            "/save_session",
            vec![
                s(path.to_str().context("Percorso sessione non valido")?),
                s(&self.url),
                s("/error"),
                A::Int(1),
            ],
        )
    }
    /// A ping placed after a save is processed after the engine has written its files.
    pub fn capture(&mut self, path: &Path) -> Result<()> {
        ensure!(
            !self.busy() && !matches!(self.state.state, 1..=3 | 5),
            "Attendi la fine di REC, DUB o sfumatura"
        );
        ensure!(!path.exists(), "Sessione già presente");
        self.save_session(path)?;
        self.wait_ack()?;
        fx_kit_core::scenes::session_audio(path)?;
        Ok(())
    }
    fn wait_ack(&mut self) -> Result<()> {
        self.wait_ack_within(Duration::from_secs(4))
    }
    fn wait_ack_within(&mut self, limit: Duration) -> Result<()> {
        let marker = format!("/ack/{}", Uuid::new_v4().simple());
        self.send("/ping", vec![s(&self.url), s(&marker)])?;
        let deadline = Instant::now() + limit;
        let mut buffer = [0; 65536];
        while Instant::now() < deadline {
            match self.socket.recv_from(&mut buffer) {
                Ok((n, from)) if from == self.address => {
                    if let Ok(m) = Message::decode(&buffer[..n]) {
                        if m.path == marker {
                            return Ok(());
                        }
                        if m.path == "/error" {
                            bail!("Errore sessione: {:?}", m.args);
                        }
                    }
                }
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                    // Drain queued meter and transport updates before waiting for more packets.
                    std::thread::sleep(Duration::from_millis(5));
                }
                Err(e) => return Err(e.into()),
                _ => {}
            }
        }
        bail!("SooperLooper: conferma sessione scaduta")
    }
    /// Replaces the loop audio with a stereo WAV at the JACK rate; the loop stays paused.
    pub fn load_audio(&mut self, path: &Path) -> Result<()> {
        ensure!(
            !self.busy() && !self.state.record_waiting && matches!(self.state.state, 0 | 14),
            "Ferma il loop prima di importare"
        );
        self.send(
            "/sl/0/load_loop",
            vec![
                s(path.to_str().context("Percorso audio non valido")?),
                s(&self.url),
                s("/error"),
            ],
        )?;
        self.wait_ack_within(Duration::from_secs(30))?;
        self.schedule_save();
        Ok(())
    }
    /// Writes the loop audio as a float WAV at the JACK rate.
    pub fn save_audio(&mut self, path: &Path) -> Result<()> {
        ensure!(
            !self.busy() && !matches!(self.state.state, 1..=3 | 5),
            "Attendi la fine di REC, DUB o sfumatura"
        );
        ensure!(self.state.loop_seconds > 0., "Il loop è vuoto");
        self.send(
            "/sl/0/save_loop",
            vec![
                s(path.to_str().context("Percorso audio non valido")?),
                s("float"),
                s("little"),
                s(&self.url),
                s("/error"),
            ],
        )?;
        self.wait_ack_within(Duration::from_secs(30))?;
        ensure!(path.exists(), "SooperLooper non ha salvato il loop");
        Ok(())
    }
    pub fn load(&mut self, path: &Path) -> Result<()> {
        ensure!(
            !self.busy() && matches!(self.state.state, 0 | 14),
            "Ferma il Master prima di caricare"
        );
        fx_kit_core::scenes::session_audio(path)?;
        self.send(
            "/load_session",
            vec![
                s(path.to_str().context("Percorso sessione non valido")?),
                s(&self.url),
                s("/error"),
            ],
        )?;
        self.wait_ack()?;
        self.global("selected_loop_num", 0.)?;
        self.set("quantize", 0.)?;
        self.set("mute_quantized", 0.)?;
        self.hit("pause_on")?;
        self.callback = format!("/update/{}", Uuid::new_v4().simple());
        self.subscribe()?;
        let deadline = Instant::now() + Duration::from_secs(4);
        self.state.state = -1;
        while Instant::now() < deadline {
            self.tick()?;
            if matches!(self.state.state, 0 | 14) {
                self.dub_active = false;
                self.dub_undo = false;
                self.schedule_save();
                return Ok(());
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        bail!("Caricamento scena: pausa non confermata")
    }
    pub fn shutdown(&mut self) -> Result<()> {
        self.cancel_record_arm()?;
        if self.state.ready && !matches!(self.state.state, 1..=3 | 5) {
            self.global("wet", 1.)?;
            self.save_session(&self.session)?;
            self.wait_ack()?;
        }
        self.process.terminate()
    }
}
/// Moves an unreadable live session aside, so the loop starts empty and nothing is lost.
fn quarantine_session(session: &Path) -> Result<PathBuf> {
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |d| d.as_secs());
    let mut kept = session.as_os_str().to_owned();
    kept.push(format!(".invalid-{stamp}"));
    let kept = PathBuf::from(kept);
    fs::rename(session, &kept).context("Sessione non leggibile e non spostabile")?;
    Ok(kept)
}

#[cfg(test)]
mod tests {
    use super::quarantine_session;
    use std::fs;

    #[test]
    fn unreadable_session_is_kept_aside() {
        let dir = tempfile::tempdir().unwrap();
        let session = dir.path().join("looper-2.slsess");
        fs::write(&session, b"<SLS").unwrap();
        let kept = quarantine_session(&session).unwrap();
        assert!(!session.exists());
        assert_eq!(fs::read(&kept).unwrap(), b"<SLS");
        assert!(
            kept.file_name()
                .unwrap()
                .to_string_lossy()
                .starts_with("looper-2.slsess.invalid-")
        );
    }
}
