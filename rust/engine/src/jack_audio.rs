//! JACK ownership, click-free gain stages and bounded realtime sample capture.
use anyhow::{Result, ensure};
use jack::{
    AudioIn, AudioOut, Client, ClientOptions, Control, PortFlags, ProcessHandler, ProcessScope,
};
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, BTreeSet},
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicU32, Ordering},
    },
    time::{Duration, Instant},
};
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PortInfo {
    pub audio: bool,
    pub output: bool,
    pub physical: bool,
    pub connections: Vec<String>,
    #[serde(skip_serializing_if = "std::ops::Not::not")]
    pub dummy: bool,
    /// Never offered or used by FX-Kit: the dummy driver's ports and, on the
    /// shared Linux desktop JACK, every `system:` port. Cards are attached by
    /// name through their bridges (`U192k_in`), whatever card the user made
    /// JACK's master in QjackCtl; `system:` would silently become another
    /// card when that choice changes. Windows and the headless boards run
    /// their own JACK on the chosen card, where `system:` is that card.
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub hidden: bool,
}
pub type Ports = BTreeMap<String, PortInfo>;
pub struct Graph {
    client: Client,
    dummy: bool,
    /// The shared desktop JACK, whose `system:` ports FX-Kit leaves alone.
    shared: bool,
}
impl Graph {
    pub fn new(name: &str) -> Result<Self> {
        let client = open_client(name, ClientOptions::NO_START_SERVER)?;
        let marker = std::env::var_os("XDG_RUNTIME_DIR")
            .map(std::path::PathBuf::from)
            .is_some_and(|p| p.join("fx-kit/jack-dummy").is_file());
        let dbus = cfg!(target_os = "linux")
            && std::process::Command::new("gdbus")
                .args([
                    "call",
                    "--session",
                    "--dest",
                    "org.jackaudio.service",
                    "--object-path",
                    "/org/jackaudio/Controller",
                    "--method",
                    "org.jackaudio.Configure.GetParameterValue",
                    "['engine', 'driver']",
                    "--timeout",
                    "1",
                ])
                .output()
                .ok()
                .is_some_and(|o| {
                    o.status.success() && String::from_utf8_lossy(&o.stdout).contains("'dummy'")
                });
        Ok(Self {
            client,
            dummy: marker || dbus || crate::isolated::directory().is_some(),
            shared: cfg!(target_os = "linux")
                && std::env::var_os("FX_KIT_HEADLESS").is_none()
                && crate::isolated::directory().is_none(),
        })
    }
    pub fn rate(&self) -> u32 {
        self.client.sample_rate()
    }
    /// True when the server has run no process cycle for over a second, as when its
    /// audio driver stops while jackd stays alive.
    pub fn stalled(&self) -> bool {
        self.client.frames_since_cycle_start() > self.client.sample_rate()
    }
    pub fn buffer(&self) -> u32 {
        self.client.buffer_size()
    }
    pub fn read(&self) -> Ports {
        self.client
            .ports(None, None, PortFlags::empty())
            .into_iter()
            .filter_map(|name| {
                let p = self.client.port_by_name(&name)?;
                let flags = p.flags();
                let system = name.starts_with("system:");
                let dummy = self.dummy && system;
                let info = PortInfo {
                    audio: p.port_type().ok().as_deref() == Some("32 bit float mono audio"),
                    output: flags.contains(PortFlags::IS_OUTPUT),
                    physical: flags.contains(PortFlags::IS_PHYSICAL),
                    connections: p.get_connections(),
                    dummy,
                    hidden: dummy || (self.shared && system),
                };
                Some((name, info))
            })
            .collect()
    }
    pub fn connect(&self, source: &str, target: &str) -> Result<()> {
        let p = self
            .client
            .port_by_name(source)
            .ok_or_else(|| anyhow::anyhow!("Porta JACK non disponibile: {source}"))?;
        ensure!(
            p.flags().contains(PortFlags::IS_OUTPUT),
            "Sorgente JACK non valida"
        );
        let dest = self
            .client
            .port_by_name(target)
            .ok_or_else(|| anyhow::anyhow!("Porta JACK non disponibile: {target}"))?;
        ensure!(
            dest.flags().contains(PortFlags::IS_INPUT),
            "Destinazione JACK non valida"
        );
        if !p.is_connected_to(target)? {
            self.client.connect_ports_by_name(source, target)?;
        }
        Ok(())
    }
    pub fn disconnect(&self, source: &str, target: &str) -> Result<()> {
        if let Some(p) = self.client.port_by_name(source)
            && p.is_connected_to(target)?
        {
            self.client.disconnect_ports_by_name(source, target)?;
        }
        Ok(())
    }
    fn reconcile_edge(
        &self,
        source: &str,
        target: &str,
        connected: bool,
        deadline: Instant,
    ) -> Result<()> {
        // A client that is closing (or just opening) keeps its ports listed for
        // a moment while JACK already refuses them: only a refusal that lasts
        // is an error.
        loop {
            let change = if connected {
                self.connect(source, target)
            } else {
                self.disconnect(source, target)
            };
            let Err(error) = change else { break };
            // A disappearing endpoint can be picked up again on the next pass.
            let (Some(port), Some(_)) = (
                self.client.port_by_name(source),
                self.client.port_by_name(target),
            ) else {
                break;
            };
            if port.is_connected_to(target) == Ok(connected) {
                break;
            }
            if Instant::now() >= deadline {
                return Err(error);
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        Ok(())
    }
    /// Only explicitly owned inputs and outputs may lose stale edges.
    pub fn reconcile(
        &self,
        wanted: &BTreeSet<(String, String)>,
        inputs: &BTreeSet<String>,
        outputs: &BTreeSet<String>,
    ) -> Result<()> {
        let graph = self.read();
        // Shared by all the edges: the engine never waits longer than this.
        let deadline = Instant::now() + Duration::from_millis(200);
        for (name, p) in &graph {
            if !p.output {
                continue;
            }
            for target in &p.connections {
                if (outputs.contains(name) || inputs.contains(target))
                    && !wanted.contains(&(name.clone(), target.clone()))
                {
                    self.reconcile_edge(name, target, false, deadline)?;
                }
            }
        }
        for (s, t) in wanted {
            if graph.contains_key(s) && graph.contains_key(t) {
                self.reconcile_edge(s, t, true, deadline)?;
            }
        }
        Ok(())
    }
}
pub fn client_ports(graph: &Ports, client: &str, output: bool) -> Vec<String> {
    graph
        .iter()
        .filter(|(name, p)| name.split(':').next() == Some(client) && p.audio && p.output == output)
        .map(|(name, _)| name.clone())
        .collect()
}
pub fn f32_load(a: &AtomicU32) -> f32 {
    f32::from_bits(a.load(Ordering::Relaxed))
}
pub fn f32_store(a: &AtomicU32, value: f32) {
    a.store(value.to_bits(), Ordering::Relaxed);
}
pub fn peak_max(a: &AtomicU32, value: f32) {
    let mut old = a.load(Ordering::Relaxed);
    while value > f32::from_bits(old) {
        match a.compare_exchange_weak(old, value.to_bits(), Ordering::Relaxed, Ordering::Relaxed) {
            Ok(_) => break,
            Err(v) => old = v,
        }
    }
}
/// JACK shut one of our clients down. From then on libjack considers its server
/// gone, and the next client opened in this process frees all the others, which
/// the engine still holds and would close again.
static CLIENTS_LOST: AtomicBool = AtomicBool::new(false);
/// True until the engine has closed its clients (`clients_closed`).
pub fn clients_lost() -> bool {
    CLIENTS_LOST.load(Ordering::Acquire)
}
/// Every client of the engine is closed: new ones can open.
pub fn clients_closed() {
    CLIENTS_LOST.store(false, Ordering::Release);
}
/// The only way the engine opens a JACK client.
pub fn open_client(name: &str, options: ClientOptions) -> Result<Client> {
    ensure!(!clients_lost(), "JACK non disponibile");
    Ok(Client::new(name, options)?.0)
}
pub struct Alive(pub Arc<AtomicBool>);
impl jack::NotificationHandler for Alive {
    unsafe fn shutdown(&mut self, _: jack::ClientStatus, _: &str) {
        CLIENTS_LOST.store(true, Ordering::Release);
        self.0.store(false, Ordering::Relaxed);
    }
}
pub struct GainState {
    pub target: AtomicU32,
    pub peaks: [AtomicU32; 2],
    pub alive: Arc<AtomicBool>,
}
struct GainProcessor {
    input: [jack::Port<AudioIn>; 2],
    output: [jack::Port<AudioOut>; 2],
    gain: f32,
    step: f32,
    state: Arc<GainState>,
}
impl ProcessHandler for GainProcessor {
    fn process(&mut self, _: &Client, scope: &ProcessScope) -> Control {
        let left = self.input[0].as_slice(scope);
        let right = self.input[1].as_slice(scope);
        let [a, b] = &mut self.output;
        let out_left = a.as_mut_slice(scope);
        let out_right = b.as_mut_slice(scope);
        let target = f32_load(&self.state.target);
        let mut peaks = [0f32; 2];
        for i in 0..left.len() {
            self.gain += (target - self.gain).clamp(-self.step, self.step);
            out_left[i] = left[i] * self.gain;
            out_right[i] = right[i] * self.gain;
            peaks[0] = peaks[0].max(out_left[i].abs());
            peaks[1] = peaks[1].max(out_right[i].abs());
        }
        for (a, value) in self.state.peaks.iter().zip(peaks) {
            peak_max(a, value);
        }
        Control::Continue
    }
}
pub struct GainStage {
    active: Option<jack::AsyncClient<Alive, GainProcessor>>,
    pub name: String,
    pub state: Arc<GainState>,
}
impl GainStage {
    pub fn new(name: &str) -> Result<Self> {
        let client = open_client(
            name,
            ClientOptions::NO_START_SERVER | ClientOptions::USE_EXACT_NAME,
        )?;
        let input = [
            client.register_port("input_1", AudioIn::default())?,
            client.register_port("input_2", AudioIn::default())?,
        ];
        let output = [
            client.register_port("output_1", AudioOut::default())?,
            client.register_port("output_2", AudioOut::default())?,
        ];
        let state = Arc::new(GainState {
            target: AtomicU32::new(0),
            peaks: std::array::from_fn(|_| AtomicU32::new(0)),
            alive: Arc::new(AtomicBool::new(true)),
        });
        let process = GainProcessor {
            input,
            output,
            gain: 0.,
            step: 1. / (client.sample_rate() as f32 * 0.02),
            state: state.clone(),
        };
        let active = client.activate_async(Alive(state.alive.clone()), process)?;
        Ok(Self {
            active: Some(active),
            name: name.into(),
            state,
        })
    }
    pub fn gain(&self, value: f64) {
        if value.is_finite() {
            f32_store(
                &self.state.target,
                value.clamp(0., 10f64.powf(6. / 20.)) as f32,
            );
        }
    }
    pub fn inputs(&self) -> [String; 2] {
        [
            format!("{}:input_1", self.name),
            format!("{}:input_2", self.name),
        ]
    }
    pub fn outputs(&self) -> [String; 2] {
        [
            format!("{}:output_1", self.name),
            format!("{}:output_2", self.name),
        ]
    }
    pub fn peaks(&self) -> [f64; 2] {
        self.state.peaks.each_ref().map(|p| {
            fx_kit_core::audio::gain_db(f32::from_bits(p.swap(0, Ordering::Relaxed)) as f64)
        })
    }
    pub fn alive(&self) -> bool {
        self.state.alive.load(Ordering::Relaxed)
    }
}
impl Drop for GainStage {
    fn drop(&mut self) {
        if let Some(active) = self.active.take() {
            let _ = active.deactivate();
        }
    }
}
struct CaptureProcessor {
    input: [jack::Port<AudioIn>; 2],
    producer: rtrb::Producer<f64>,
}
impl ProcessHandler for CaptureProcessor {
    fn process(&mut self, _: &Client, p: &ProcessScope) -> Control {
        let a = self.input[0].as_slice(p);
        let b = self.input[1].as_slice(p);
        for (x, y) in a.iter().zip(b) {
            let _ = self.producer.push((*x as f64 + *y as f64) * 0.5);
        }
        Control::Continue
    }
}
pub struct Capture {
    active: Option<jack::AsyncClient<Alive, CaptureProcessor>>,
    pub samples: rtrb::Consumer<f64>,
    pub rate: u32,
    pub alive: Arc<AtomicBool>,
}
impl Capture {
    pub fn new(name: &str) -> Result<Self> {
        let client = open_client(
            name,
            ClientOptions::NO_START_SERVER | ClientOptions::USE_EXACT_NAME,
        )?;
        let rate = client.sample_rate();
        let input = [
            client.register_port("input_1", AudioIn::default())?,
            client.register_port("input_2", AudioIn::default())?,
        ];
        let (producer, samples) = rtrb::RingBuffer::new(32768);
        let alive = Arc::new(AtomicBool::new(true));
        let active =
            client.activate_async(Alive(alive.clone()), CaptureProcessor { input, producer })?;
        Ok(Self {
            active: Some(active),
            samples,
            rate,
            alive,
        })
    }
}
impl Drop for Capture {
    fn drop(&mut self) {
        if let Some(active) = self.active.take() {
            let _ = active.deactivate();
        }
    }
}
