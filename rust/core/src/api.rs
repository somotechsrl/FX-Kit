//! Authenticated loopback transport shared by the native UI and command-line tools.
//! The compatibility transport is explicit: it talks to the existing engine during migration.
use crate::context::Context;
use anyhow::{Context as _, Result, bail, ensure};
use reqwest::blocking::Client;
use serde::{Deserialize, Serialize, de::DeserializeOwned};
use serde_json::Value;
use std::{
    collections::BTreeMap,
    io::Read,
    path::{Path, PathBuf},
    time::Duration,
};
#[derive(Clone, Deserialize)]
pub struct Session {
    pub origin: String,
    token: String,
    #[serde(default)]
    public_origin: Option<String>,
}
impl std::fmt::Debug for Session {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Session")
            .field("origin", &self.origin)
            .field("token", &"<redacted>")
            .finish()
    }
}
impl Session {
    pub fn local_browser_url(&self) -> String {
        format!("{}/#{}", self.origin.trim_end_matches('/'), self.token)
    }
    pub fn browser_url(&self) -> String {
        format!(
            "{}/#{}",
            self.public_origin
                .as_deref()
                .unwrap_or(&self.origin)
                .trim_end_matches('/'),
            self.token
        )
    }
    pub fn discover(path: Option<&Path>) -> Result<Self> {
        let path = path
            .map(Path::to_path_buf)
            .or_else(|| {
                std::env::var_os("XDG_RUNTIME_DIR")
                    .map(|v| PathBuf::from(v).join("fx-kit/web.json"))
            })
            .context("Set XDG_RUNTIME_DIR or supply a session manifest")?;
        let data = std::fs::read(path)?;
        ensure!(data.len() < 65536, "Session manifest too large");
        let s: Self = serde_json::from_slice(&data)?;
        s.validate()?;
        Ok(s)
    }
    pub fn validate(&self) -> Result<()> {
        let url = reqwest::Url::parse(&self.origin)?;
        ensure!(
            url.scheme() == "http"
                && url.host_str() == Some("127.0.0.1")
                && url.port().is_some()
                && url.username().is_empty()
                && url.password().is_none()
                && url.query().is_none()
                && url.fragment().is_none()
                && url.path() == "/",
            "Only a loopback engine origin is accepted"
        );
        if let Some(origin) = &self.public_origin {
            let public = reqwest::Url::parse(origin)?;
            ensure!(
                public.scheme() == "http"
                    && public.host_str().is_some()
                    && public.port() == url.port()
                    && public.username().is_empty()
                    && public.password().is_none()
                    && public.query().is_none()
                    && public.fragment().is_none()
                    && public.path() == "/",
                "Invalid public engine origin"
            );
        }
        ensure!(
            !self.token.is_empty()
                && self.token.len() <= 1024
                && !self.token.contains(['\r', '\n']),
            "Invalid session token"
        );
        Ok(())
    }
}
#[derive(Clone)]
pub struct EngineClient {
    session: Session,
    http: Client,
}
impl EngineClient {
    pub fn new(session: Session) -> Result<Self> {
        session.validate()?;
        Ok(Self {
            session,
            http: Client::builder()
                .no_proxy()
                .redirect(reqwest::redirect::Policy::none())
                .connect_timeout(Duration::from_secs(2))
                .timeout(Duration::from_secs(5))
                .build()?,
        })
    }
    pub fn discover(path: Option<&Path>) -> Result<Self> {
        Self::new(Session::discover(path)?)
    }
    fn request<T: DeserializeOwned>(
        &self,
        path: &str,
        payload: Option<&impl Serialize>,
    ) -> Result<T> {
        ensure!(
            ["state", "catalog", "routing", "command", "engine"].contains(&path),
            "Unknown API resource"
        );
        let url = format!("{}/api/{path}", self.session.origin.trim_end_matches('/'));
        let req = if let Some(value) = payload {
            self.http.post(url).json(value)
        } else {
            self.http.get(url)
        };
        let response = Self::checked_response(
            req.bearer_auth(&self.session.token)
                .send()
                .context("Il motore non risponde")?,
        )?;
        let limit = if path == "catalog" {
            128 * 1024 * 1024
        } else {
            16 * 1024 * 1024
        };
        ensure!(
            response.content_length().is_none_or(|n| n <= limit),
            "Engine response too large"
        );
        Ok(serde_json::from_reader(std::io::BufReader::new(
            response.take(limit),
        ))?)
    }
    fn checked_response(
        mut response: reqwest::blocking::Response,
    ) -> Result<reqwest::blocking::Response> {
        if response.status().is_success() {
            return Ok(response);
        }
        let mut bytes = Vec::new();
        response.by_ref().take(65536).read_to_end(&mut bytes)?;
        let error: Value = serde_json::from_slice(&bytes).unwrap_or_default();
        bail!(
            "{}",
            error["error"]
                .as_str()
                .unwrap_or("Richiesta rifiutata dal motore")
        )
    }
    pub fn scene_export(&self, name: &str, destination: &Path) -> Result<()> {
        let response = self
            .http
            .post(format!(
                "{}/api/scene/export",
                self.session.origin.trim_end_matches('/')
            ))
            .bearer_auth(&self.session.token)
            .json(&serde_json::json!({"name":name}))
            .timeout(Duration::from_secs(120))
            .send()?;
        let response = Self::checked_response(response)?;
        let limit = 2 * 1024 * 1024 * 1024u64;
        ensure!(
            response.content_length().is_none_or(|n| n <= limit),
            "Archivio troppo grande"
        );
        let mut file = tempfile::NamedTempFile::new_in(
            destination
                .parent()
                .context("Cartella destinazione non valida")?,
        )?;
        let count = std::io::copy(&mut response.take(limit + 1), &mut file)?;
        ensure!(count <= limit, "Archivio troppo grande");
        file.as_file().sync_all()?;
        file.persist(destination)?;
        Ok(())
    }
    pub fn scene_import(&self, source: &Path) -> Result<()> {
        let file = std::fs::File::open(source)?;
        let size = file.metadata()?.len();
        ensure!(
            size > 0 && size <= 2 * 1024 * 1024 * 1024,
            "Dimensione archivio non valida"
        );
        let response = self
            .http
            .post(format!(
                "{}/api/scene/import",
                self.session.origin.trim_end_matches('/')
            ))
            .bearer_auth(&self.session.token)
            .header("Content-Type", "application/octet-stream")
            .header("Content-Length", size)
            .body(file)
            .timeout(Duration::from_secs(120))
            .send()?;
        let response = Self::checked_response(response)?;
        let result: Value = serde_json::from_reader(response.take(65536))?;
        ensure!(result["ok"] == true, "Importazione non confermata");
        Ok(())
    }
    pub fn snapshot(&self) -> Result<Snapshot> {
        self.request("state", None::<&Value>)
    }
    pub fn catalog(&self) -> Result<Catalog> {
        self.request("catalog", None::<&Value>)
    }
    pub fn routing(&self) -> Result<Routing> {
        self.request("routing", None::<&Value>)
    }
    pub fn command(&self, command: &Command) -> Result<()> {
        let result: Value = self.request("command", Some(command))?;
        ensure!(result["ok"] == true, "Command was not acknowledged");
        Ok(())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "kebab-case")]
pub enum Command {
    EngineStart,
    EngineStop,
    Shutdown,
    Loop {
        r#loop: u16,
        action: String,
    },
    LoopVolume {
        r#loop: u16,
        db: f64,
    },
    LoopPan {
        r#loop: u16,
        pan: f64,
    },
    Master {
        action: String,
    },
    Drums {
        action: String,
    },
    /// Writes the FX-Kit Custom CC profile, or restores the original settings.
    ChocolateProgram {
        #[serde(default)]
        restore: bool,
    },
    /// Chooses the MIDI device used as pedal; empty returns to the Chocolate.
    PedalDevice {
        device: String,
    },
    /// Chooses the cards JACK opens on Windows; empty follows the Windows default.
    AudioCards {
        input: String,
        output: String,
    },
    /// Learns the next message of the selected pedal as switch `letter`; empty cancels.
    PedalLearn {
        letter: String,
    },
    /// Returns the selected pedal to the CC80..83 map.
    PedalReset,
    Context {
        context: Context,
    },
    Chocolate {
        letter: String,
        held: bool,
        context: Context,
    },
    DrumSettings {
        settings: Value,
    },
    /// Enables (`true`) or excludes a part of the Master Play: 0 is the drums,
    /// 1…6 the loops. While the Master plays it starts at the next bar or stops.
    MasterPart {
        part: u16,
        enabled: bool,
    },
    Device {
        device: String,
    },
    Effect {
        command: Value,
    },
    /// Marks a plug-in of `/api/plugins` as a favourite.
    PluginFavourite {
        plugin: String,
        enabled: bool,
    },
    NativeEditor,
    Scene {
        action: String,
        #[serde(default)]
        name: String,
        #[serde(default)]
        confirmed: bool,
    },
    InputPair {
        ports: Vec<String>,
        joined: bool,
    },
    Routing {
        ports: Vec<String>,
        role: String,
        #[serde(skip_serializing_if = "Option::is_none")]
        enabled: Option<bool>,
    },
    /// Inputs that are on: selection for the controls, then their PRE.
    ChannelSelect {
        channel: usize,
    },
    /// Volume after the PRE effects of an input, in dB.
    ChannelVolume {
        channel: usize,
        db: f64,
    },
    /// PRE processor On/Off.
    ChannelPre {
        channel: usize,
        enabled: bool,
    },
    ChannelRename {
        channel: usize,
        name: String,
    },
    OutputVolume {
        ports: Vec<String>,
        db: f64,
    },
    OutputOrder {
        ports: Vec<String>,
        reversed: bool,
    },
    JackConnection {
        pairs: Vec<Vec<String>>,
        enabled: bool,
    },
    MatrixVolume {
        pairs: Vec<Vec<String>>,
        db: f64,
    },
    Monitor {
        enabled: bool,
    },
    MonitorVolume {
        db: f64,
    },
    Bypass {
        client: String,
        enabled: bool,
    },
    Tuner {
        client: String,
        enabled: bool,
    },
    /// Request of a DAW and the takes recorded for it.
    Daw {
        command: DawCommand,
    },
    /// Link with an IntervalsMaster account.
    Link {
        command: LinkCommand,
    },
}
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "kebab-case")]
pub enum LinkCommand {
    /// The code shown by IntervalsMaster.
    Pair {
        code: String,
        /// Another address than the public site.
        #[serde(default)]
        site: Option<String>,
    },
    Unlink,
}
#[derive(Debug, Default, Clone, PartialEq, Serialize, Deserialize)]
#[serde(default)]
pub struct LinkState {
    /// The site of the link, or the one a new link would use.
    pub site: String,
    pub linked: bool,
    /// The site answered the last call.
    pub online: bool,
    pub pairing: bool,
    pub error: Option<String>,
    /// Takes not delivered yet.
    pub waiting: usize,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "op", rename_all = "kebab-case")]
pub enum DawCommand {
    Request {
        request: DawRequest,
    },
    Record,
    Listen,
    Stop,
    Select {
        take: usize,
    },
    BaseVolume {
        db: f64,
    },
    /// Delay of the card that JACK does not report; kept for every request.
    Adjust {
        ms: f64,
    },
    /// The selected take becomes the block of the DAW.
    Confirm {
        overwrite: bool,
    },
    Cancel,
}
/// Bars of a DAW track to be recorded; the tempo may have decimals.
#[derive(Debug, Default, Clone, PartialEq, Serialize, Deserialize)]
pub struct DawRequest {
    pub title: String,
    pub track: String,
    pub start_bar: u32,
    pub bars: u32,
    pub tempo: f64,
    pub meter: u32,
    pub count_in: u32,
    /// The DAW opened this request from a block which a take may replace.
    #[serde(default)]
    pub replaces: bool,
}
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct DawState {
    pub request: DawRequest,
    /// ready, arming, recording, saving or listening.
    pub phase: String,
    /// Beats from the first recorded one, negative during the count-in.
    pub beat: Option<f64>,
    pub peak_db: Option<f64>,
    pub base: bool,
    pub base_db: f64,
    pub takes: usize,
    pub selected: usize,
    /// Delay removed from the last take, as reported by JACK.
    pub latency_frames: u32,
    /// The request came from the linked account, which receives the takes.
    pub remote: bool,
    /// The selected take has arrived there.
    pub delivered: bool,
    /// Chosen, and waiting for the DAW to use it.
    pub confirmed: bool,
}
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct LoopState {
    pub ready: bool,
    pub state: i32,
    pub loop_seconds: f64,
    pub loop_pos: f64,
    pub pan: f64,
    pub volume_db: Option<f64>,
    pub output_db: Option<f64>,
    pub output_meter: f64,
    pub record_waiting: bool,
    pub transport_busy: bool,
    pub intro_pending: bool,
    pub record_pending: bool,
    /// Beats left before a waiting REC/PLAY starts (None when not scheduled yet).
    pub wait_beats: Option<u32>,
}
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct Effect {
    pub slot: Value,
    pub id: Value,
    pub name: String,
    pub enabled: bool,
    pub values: Vec<Value>,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct EffectState {
    pub connected: bool,
    pub effects: Vec<Effect>,
    pub patch_name: String,
    pub patch_number: Option<u32>,
    pub patches: Vec<Value>,
    pub parameters: Value,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct Effects {
    pub device: String,
    pub state: EffectState,
    pub revision: u64,
    pub busy: bool,
    pub error: Option<String>,
    pub available_devices: Vec<String>,
    pub parameter_mode: String,
}
/// One input channel as shown by the interface: the controls follow the
/// selected one, whose effect view is `Snapshot::effects`.
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct ChannelState {
    pub name: String,
    pub input: Vec<String>,
    pub input_label: String,
    /// Input switched on in the routings.
    pub active: bool,
    pub device: String,
    pub muted: bool,
    /// PRE processor switched off: the input passes straight.
    pub pre_off: bool,
    /// Volume after the PRE effects, in dB.
    pub db: f64,
    /// Peak level after the channel gain, in dB.
    pub peak_db: Option<f64>,
    pub connected: bool,
}
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct DrumState {
    pub settings: DrumSettings,
    pub clock: Value,
    pub activity: String,
    pub output_db: Option<f64>,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct DrumSettings {
    pub tempo: u32,
    pub bars: u32,
    pub intro: u32,
    pub fills: u32,
    pub quantized: bool,
    pub stop_fade_seconds: f64,
    pub db: f64,
    pub kit: String,
    pub pattern: String,
    /// Parts started by the Master Play: the drums (B) and every loop not listed
    /// in `master_loops_off` (L1…L6). Saved with each scene; all on by default.
    pub master_drums: bool,
    pub master_loops_off: Vec<u16>,
}
impl Default for DrumSettings {
    fn default() -> Self {
        Self {
            tempo: 120,
            bars: 4,
            intro: 0,
            fills: 0,
            quantized: true,
            stop_fade_seconds: 2.,
            db: -12.,
            kit: String::new(),
            pattern: String::new(),
            master_drums: true,
            master_loops_off: vec![],
        }
    }
}
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct Snapshot {
    pub ready: bool,
    pub selected: Context,
    pub loops: Vec<LoopState>,
    pub effects: Effects,
    pub channels: Vec<ChannelState>,
    pub selected_channel: usize,
    /// Inputs that can be assigned to a channel.
    pub inputs: Vec<Endpoint>,
    pub drums: DrumState,
    pub scenes: Vec<SceneEntry>,
    pub scenes_busy: bool,
    pub status: String,
    pub engine: Value,
    pub master: Value,
    pub tuner: Value,
    pub connections: Value,
    pub output_levels: Value,
    pub matrix_levels: Value,
    /// Request of the DAW, when there is one.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub daw: Option<DawState>,
    /// Delay of the card that JACK does not report, in milliseconds.
    pub daw_delay_ms: f64,
    pub link: LinkState,
}
impl Default for Context {
    fn default() -> Self {
        Self::Number(1)
    }
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct SceneEntry {
    pub scene: String,
    pub name: String,
}
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct Catalog {
    pub instances: u16,
    pub loop_columns: u16,
    pub kits: BTreeMap<String, Choice>,
    pub patterns: BTreeMap<String, Choice>,
    pub devices: Vec<Device>,
    pub fills: Vec<u32>,
    pub chocolate: Vec<Legend>,
    pub contexts: Vec<ContextItem>,
    pub desktop_editors: bool,
    pub max_channels: usize,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Device {
    pub id: String,
    pub label: String,
    #[serde(default)]
    pub native_editor: bool,
    #[serde(default = "device_patch_selector")]
    pub patch_selector: bool,
    /// Passes the input straight to the loops; listed first in the selector.
    #[serde(default)]
    pub bypass: bool,
    /// Processor that runs one instance per input and can be switched off;
    /// the others (the hardware pedalboards) serve one input at a time.
    #[serde(default)]
    pub switchable: bool,
    /// External pedal controlled by MIDI: any input can choose it, all
    /// sharing the one connection.
    #[serde(default)]
    pub shared: bool,
    /// The pedal stores the current patch in its memory (Salva patch).
    #[serde(default)]
    pub patch_save: bool,
    /// Shown in the effect chain when the device has no effects to list.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub empty_text: Option<String>,
}

fn device_patch_selector() -> bool {
    true
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ContextItem {
    pub id: Context,
    pub label: String,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Legend {
    pub context: Context,
    pub gestures: Vec<Gesture>,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Gesture {
    #[serde(default)]
    pub commands: Vec<crate::context::Command>,
    pub letter: String,
    pub held: bool,
    pub action: Option<String>,
    pub label: String,
    pub available: bool,
}
#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct Routing {
    pub ports: BTreeMap<String, Value>,
    pub endpoints: Vec<Endpoint>,
    pub monitor: bool,
    #[serde(default)]
    pub monitor_db: f64,
    pub candidate: Vec<String>,
    pub layout: Value,
    pub matrix: Value,
    pub matrix_volumes: Vec<Value>,
    /// The whole JACK graph in columns (read-only view).
    pub graph: Value,
    pub bypass_sources: Vec<Value>,
    pub bypassed: Vec<String>,
}
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Endpoint {
    pub role: String,
    pub label: String,
    pub ports: Vec<String>,
    #[serde(default, rename = "selected")]
    pub active: bool,
    #[serde(default)]
    pub db: Option<f64>,
    #[serde(default)]
    pub channels_reversed: bool,
    #[serde(default)]
    pub input_pair: Vec<String>,
    /// Input slot using these ports while they are on.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub channel: Option<usize>,
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn saved_drum_settings_without_master_parts_start_everything() {
        let old: DrumSettings =
            serde_json::from_value(serde_json::json!({"tempo":98,"kit":"black_pearl"})).unwrap();
        assert!(old.master_drums && old.master_loops_off.is_empty());
        let command: Command = serde_json::from_value(
            serde_json::json!({"kind":"master-part","part":3,"enabled":false}),
        )
        .unwrap();
        assert!(matches!(
            command,
            Command::MasterPart {
                part: 3,
                enabled: false
            }
        ));
    }
    #[test]
    fn web_scene_fields_are_optional_without_authorizing_deletion() {
        for action in ["new", "save", "load", "delete"] {
            let command: Command =
                serde_json::from_value(serde_json::json!({"kind":"scene","action":action}))
                    .unwrap();
            assert!(matches!(command,Command::Scene{name,confirmed:false,..} if name.is_empty()));
        }
    }
    #[test]
    fn credentials_are_redacted() {
        let s: Session =
            serde_json::from_str(r#"{"origin":"http://127.0.0.1:17890","token":"secret-test"}"#)
                .unwrap();
        assert!(s.validate().is_ok());
        assert!(!format!("{s:?}").contains("secret-test"));
    }
    #[test]
    fn rejects_remote_or_embedded_credentials() {
        for origin in [
            "http://example.org:17890",
            "http://127.0.0.1:17890/path",
            "http://evil@127.0.0.1:17890",
            "http://127.0.0.1:17890?token=x",
        ] {
            let s = Session {
                origin: origin.into(),
                token: "test".into(),
                public_origin: None,
            };
            assert!(s.validate().is_err());
        }
    }
}

#[derive(Debug, Default, Clone, Serialize, Deserialize)]
#[serde(default)]
pub struct Choice {
    pub name: String,
    pub label: String,
    pub title: String,
    pub genre: String,
    #[serde(rename = "genreLabel", skip_serializing_if = "String::is_empty")]
    pub genre_label: String,
    pub tempo: u32,
    pub meter: u32,
}
