//! Carla runs in a separate Rust host process. The application talks over a private Unix socket.
//! Its C API stays inside that process; plugin failures cannot unwind into the coordinator.
use crate::{paths::Paths, processes::OwnedProcess};
use anyhow::{Context, Result, bail, ensure};
use fx_kit_core::{osc, parameters, scenes::atomic_json};
use libloading::Library;
use serde_json::{Value, json};
#[cfg(unix)]
use std::os::unix::net::{UnixListener, UnixStream};
use std::{
    collections::BTreeMap,
    ffi::{CStr, CString, c_char, c_void},
    fs,
    io::{Read, Write},
    net::{Ipv4Addr, SocketAddr, TcpStream, UdpSocket},
    path::{Path, PathBuf},
    process::Command,
    sync::atomic::Ordering,
    time::{Duration, Instant},
};
#[cfg(windows)]
use uds_windows::{UnixListener, UnixStream};
macro_rules! api {($this:expr,$name:literal,$signature:ty $(,$argument:expr)* $(,)?)=>{{let function=unsafe{$this.library.get::<$signature>(concat!($name,"\0").as_bytes())?};unsafe{function($this.handle $(,$argument)*)}}};}
pub const PROJECT_LIMIT: usize = 4 * 1024 * 1024;
const PLUGIN_HAS_CUSTOM_UI: u32 = 0x08;
const PLUGIN_LV2: i32 = 4;
/// Carla forwards a path in this custom data, key "file", to the first
/// LV2 path property of the plug-in.
const CUSTOM_DATA_TYPE_PATH: &CStr = c"http://kxstudio.sf.net/ns/carla/path";
/// The plug-in state stores its path properties with this type.
const LV2_ATOM_PATH: &CStr = c"http://lv2plug.in/ns/ext/atom#Path";

fn project_plugins(project: &str) -> Result<u32> {
    use quick_xml::{Reader, events::Event};
    let mut reader = Reader::from_str(project);
    reader.config_mut().trim_text(true);
    let (mut depth, mut count, mut root) = (0, 0, false);
    loop {
        let event = reader.read_event().context("Progetto Carla non valido")?;
        match event {
            Event::Start(ref tag) | Event::Empty(ref tag) => {
                if depth == 0 {
                    ensure!(
                        !root && tag.name().as_ref() == b"CARLA-PROJECT",
                        "Progetto Carla non valido"
                    );
                    root = true;
                } else if depth == 1 && tag.name().as_ref() == b"Plugin" {
                    count += 1;
                }
                if matches!(event, Event::Start(_)) {
                    depth += 1;
                }
            }
            Event::End(_) => {
                ensure!(depth > 0, "Progetto Carla non valido");
                depth -= 1;
            }
            Event::DocType(ref value) => ensure!(
                value.as_ref() == b"CARLA-PROJECT" && !root,
                "Progetto Carla non valido"
            ),
            Event::Text(_) | Event::CData(_) | Event::GeneralRef(_) if depth == 0 => {
                bail!("Progetto Carla non valido");
            }
            Event::Eof => {
                ensure!(root && depth == 0, "Progetto Carla non valido");
                return Ok(count);
            }
            _ => {}
        }
    }
}
#[repr(C)]
struct PluginInfo {
    kind: i32,
    category: i32,
    hints: u32,
    available: u32,
    enabled: u32,
    filename: *const c_char,
    name: *const c_char,
    label: *const c_char,
    maker: *const c_char,
    copyright: *const c_char,
    icon: *const c_char,
    unique: i64,
}
#[repr(C)]
struct ParameterInfo {
    name: *const c_char,
    symbol: *const c_char,
    unit: *const c_char,
    comment: *const c_char,
    group: *const c_char,
    scale_count: u32,
}
#[repr(C)]
struct ParameterData {
    kind: i32,
    hints: u32,
    index: i32,
    real: i32,
    channel: u8,
    mapped: i16,
    min: f32,
    max: f32,
    flags: u32,
}
#[repr(C)]
struct Ranges {
    default: f32,
    min: f32,
    max: f32,
    step: f32,
    small: f32,
    large: f32,
}
#[repr(C)]
struct ScalePoint {
    value: f32,
    label: *const c_char,
}
fn text(pointer: *const c_char) -> String {
    if pointer.is_null() {
        String::new()
    } else {
        unsafe { CStr::from_ptr(pointer) }
            .to_string_lossy()
            .into_owned()
    }
}
/// A project without its JACK connections. Carla stores those of the whole
/// desktop and makes them again on loading, so a connection removed meanwhile
/// would return: FX-Kit and the user decide the connections, not a session.
fn without_connections(mut project: Vec<u8>) -> Vec<u8> {
    let last = |text: &[u8], tag: &[u8]| text.windows(tag.len()).rposition(|w| w == tag);
    let close = b"</ExternalPatchbay>";
    if let Some(end) = last(&project, close)
        && let Some(start) = last(&project[..end], b"<ExternalPatchbay>")
    {
        project.drain(start..end + close.len());
    }
    project
}
fn cpath(path: &Path) -> Result<CString> {
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStrExt;
        Ok(CString::new(path.as_os_str().as_bytes())?)
    }
    #[cfg(windows)]
    Ok(CString::new(
        path.to_str().context("Percorso Carla non valido")?,
    )?)
}
struct Host {
    library: Library,
    handle: *mut c_void,
    root: PathBuf,
    selected: usize,
    wet: BTreeMap<String, f64>,
    editor: Option<OwnedProcess>,
    editor_executable: PathBuf,
    vst3: Option<PathBuf>,
    initialized: bool,
    /// LV2 metadata, read on first use.
    lv2: Option<super::lv2::Catalog>,
}
impl Host {
    fn new(root: &Path, name: &str, vst3: Option<PathBuf>, runtime: Option<&Path>) -> Result<Self> {
        fs::create_dir_all(root)?;
        let (binaries, resources, library_name) = if let Some(runtime) = runtime {
            (
                runtime.into(),
                runtime.join("resources"),
                runtime.join(if cfg!(target_os = "macos") {
                    "libcarla_standalone2.dylib"
                } else {
                    "libcarla_standalone2.dll"
                }),
            )
        } else {
            (
                PathBuf::from("/usr/lib/carla"),
                PathBuf::from("/usr/share/carla/resources"),
                bundled_standalone()
                    .unwrap_or_else(|| PathBuf::from("/usr/lib/carla/libcarla_standalone2.so")),
            )
        };
        // Before Carla: its plug-in windows need an application in this process.
        #[cfg(target_os = "macos")]
        super::cocoa::start()?;
        let library = unsafe { Library::new(library_name) }?;
        let handle = unsafe {
            library.get::<unsafe extern "C" fn() -> *mut c_void>(b"carla_standalone_host_init\0")?()
        };
        ensure!(!handle.is_null(), "Impossibile inizializzare Carla");
        let mut this = Self {
            library,
            handle,
            root: root.into(),
            selected: 0,
            wet: BTreeMap::new(),
            editor: None,
            editor_executable: runtime.map_or_else(
                || PathBuf::from("carla-control"),
                |path| path.join("control/Carla-Control.exe"),
            ),
            vst3,
            initialized: false,
            lv2: None,
        };
        #[cfg(windows)]
        let osc_port = if this.vst3.is_none() {
            // Carla Control derives its TCP and UDP addresses from one URL.
            (20_000..30_000)
                .find(|&port| {
                    if let Ok(_listener) = std::net::TcpListener::bind((Ipv4Addr::LOCALHOST, port))
                    {
                        UdpSocket::bind((Ipv4Addr::LOCALHOST, port)).is_ok()
                    } else {
                        false
                    }
                })
                .map(i32::from)
                .context("Nessuna porta disponibile per Carla Control")?
        } else {
            0
        };
        #[cfg(not(windows))]
        let osc_port = 0;
        for (option, value, contents) in [
            (1, 2, ""),
            (2, 0, ""),
            (15, 1, ""),
            (16, osc_port, ""),
            (17, osc_port, ""),
            (
                20,
                0,
                binaries.to_str().context("Percorso Carla non valido")?,
            ),
            (
                21,
                0,
                resources
                    .to_str()
                    .context("Percorso risorse Carla non valido")?,
            ),
        ] {
            let contents = CString::new(contents)?;
            api!(
                this,
                "carla_set_engine_option",
                unsafe extern "C" fn(*mut c_void, i32, i32, *const c_char),
                option,
                value,
                contents.as_ptr()
            );
        }
        let name = CString::new(name)?;
        let driver = CString::new("JACK")?;
        let ok = api!(
            this,
            "carla_engine_init",
            unsafe extern "C" fn(*mut c_void, *const c_char, *const c_char) -> bool,
            driver.as_ptr(),
            name.as_ptr()
        );
        ensure!(ok, "{}", this.last_error()?);
        this.initialized = true;
        let project = root.join("session.carxp");
        if project.is_file() {
            this.load(&project)?;
        }
        if this.count()? == 0
            && let Some(path) = this.vst3.as_deref()
        {
            const VST3: i32 = 6;
            let binary = if cfg!(windows) {
                4
            } else if cfg!(target_pointer_width = "64") {
                2
            } else {
                1
            };
            let filename = CString::new(path.to_str().context("Percorso VST3 non valido")?)?;
            let added = api!(
                this,
                "carla_add_plugin",
                unsafe extern "C" fn(
                    *mut c_void,
                    i32,
                    i32,
                    *const c_char,
                    *const c_char,
                    *const c_char,
                    i64,
                    *const c_void,
                    u32,
                ) -> bool,
                binary,
                VST3,
                filename.as_ptr(),
                std::ptr::null(),
                std::ptr::null(),
                0,
                std::ptr::null(),
                0
            );
            ensure!(
                added,
                "Carla non riesce a caricare il VST3: {}",
                this.last_error()?
            );
            this.save(&project)?;
        }
        this.wet = fs::read(root.join("session.wet-mix.json"))
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or_default();
        Ok(this)
    }
    fn last_error(&self) -> Result<String> {
        Ok(text(api!(
            self,
            "carla_get_last_error",
            unsafe extern "C" fn(*mut c_void) -> *const c_char
        )))
    }
    fn idle(&self) -> Result<()> {
        // Native plug-in windows belong to the Carla host thread. Service its
        // Win32 queue before calling Carla, with a bound to leave time for IPC.
        #[cfg(windows)]
        {
            use windows_sys::Win32::UI::WindowsAndMessaging::{
                DispatchMessageW, MSG, PM_REMOVE, PeekMessageW, TranslateMessage,
            };
            let mut message = MSG::default();
            for _ in 0..64 {
                // SAFETY: message is writable, and a null HWND selects the current thread's queue.
                unsafe {
                    if PeekMessageW(&mut message, std::ptr::null_mut(), 0, 0, PM_REMOVE) == 0 {
                        break;
                    }
                    TranslateMessage(&message);
                    DispatchMessageW(&message);
                }
            }
        }
        #[cfg(target_os = "macos")]
        super::cocoa::dispatch_events();
        api!(self, "carla_engine_idle", unsafe extern "C" fn(*mut c_void));
        Ok(())
    }
    fn count(&self) -> Result<u32> {
        Ok(api!(
            self,
            "carla_get_current_plugin_count",
            unsafe extern "C" fn(*mut c_void) -> u32
        ))
    }
    fn parameter_value(&self, slot: u32, index: u32) -> Result<f32> {
        Ok(api!(
            self,
            "carla_get_current_parameter_value",
            unsafe extern "C" fn(*mut c_void, u32, u32) -> f32,
            slot,
            index
        ))
    }
    fn internal(&self, slot: u32, index: i32) -> Result<f32> {
        Ok(api!(
            self,
            "carla_get_internal_parameter_value",
            unsafe extern "C" fn(*mut c_void, u32, i32) -> f32,
            slot,
            index
        ))
    }
    fn parameters(&self, slot: u32) -> Result<Vec<Value>> {
        ensure!(slot < self.count()?, "Plugin non disponibile");
        let count = api!(
            self,
            "carla_get_parameter_count",
            unsafe extern "C" fn(*mut c_void, u32) -> u32,
            slot
        );
        ensure!(count < 65536, "Troppi parametri plugin");
        let mut result = vec![];
        for index in 0..count {
            let data = api!(
                self,
                "carla_get_parameter_data",
                unsafe extern "C" fn(*mut c_void, u32, u32) -> *const ParameterData,
                slot,
                index
            );
            ensure!(!data.is_null(), "Dati parametro mancanti");
            let data = unsafe { &*data };
            let hints = data.hints;
            let kind = data.kind;
            if hints & 0x10 == 0 {
                continue;
            }
            let info = api!(
                self,
                "carla_get_parameter_info",
                unsafe extern "C" fn(*mut c_void, u32, u32) -> *const ParameterInfo,
                slot,
                index
            );
            ensure!(!info.is_null(), "Descrizione parametro mancante");
            let info = unsafe { &*info };
            let (name, symbol, unit, scale_count) = (
                text(info.name),
                text(info.symbol),
                text(info.unit),
                info.scale_count,
            );
            let ranges = api!(
                self,
                "carla_get_parameter_ranges",
                unsafe extern "C" fn(*mut c_void, u32, u32) -> *const Ranges,
                slot,
                index
            );
            ensure!(!ranges.is_null(), "Limiti parametro mancanti");
            let ranges = unsafe { &*ranges };
            let (min, max, step) = (ranges.min, ranges.max, ranges.step);
            let value = self.parameter_value(slot, index)?;
            if !min.is_finite() || !max.is_finite() || !value.is_finite() || min > max {
                continue;
            }
            let mut parameter = json!({"id":index.to_string(),"name":name,"symbol":symbol,"unit":unit,"min":min,"max":max,"step":if hints&2!=0{1}else{0},"ui_step":step,"value":value,"readonly":kind!=1||hints&0x40!=0||min==max});
            if hints & 1 != 0 {
                parameter["options"] =
                    json!([{"value":min,"label":"Off"},{"value":max,"label":"On"}]);
                parameter["step"] = json!(0);
            } else if hints & 0x200 != 0 && scale_count > 0 {
                let mut points = vec![];
                for point in 0..scale_count.min(65536) {
                    let point = api!(
                        self,
                        "carla_get_parameter_scalepoint_info",
                        unsafe extern "C" fn(*mut c_void, u32, u32, u32) -> *const ScalePoint,
                        slot,
                        index,
                        point
                    );
                    ensure!(!point.is_null(), "Opzione parametro mancante");
                    let point = unsafe { &*point };
                    points.push(json!({"value":point.value,"label":text(point.label)}));
                }
                parameter["options"] = json!(points);
                parameter["step"] = json!(0);
            }
            result.push(parameter);
        }
        Ok(result)
    }
    /// The file property of `slot` with its current file name, as read from
    /// the plug-in state: it follows choices made in the native GUI too.
    fn file_parameters(&mut self, slot: u32) -> Result<Vec<Value>> {
        let info = api!(
            self,
            "carla_get_plugin_info",
            unsafe extern "C" fn(*mut c_void, u32) -> *const PluginInfo,
            slot
        );
        ensure!(!info.is_null(), "Plugin non disponibile");
        let info = unsafe { &*info };
        if info.kind != PLUGIN_LV2 {
            return Ok(vec![]);
        }
        let uri = text(info.label);
        let catalog = self.lv2.get_or_insert_with(super::lv2::Catalog::open);
        // Carla forwards only the first path property ("file" key).
        let Some(property) = catalog.file_properties(&uri)?.into_iter().next() else {
            return Ok(vec![]);
        };
        api!(
            self,
            "carla_prepare_for_save",
            unsafe extern "C" fn(*mut c_void, u32),
            slot
        );
        let key = CString::new(property.uri.as_str())?;
        let value = text(api!(
            self,
            "carla_get_custom_data_value",
            unsafe extern "C" fn(*mut c_void, u32, *const c_char, *const c_char) -> *const c_char,
            slot,
            LV2_ATOM_PATH.as_ptr(),
            key.as_ptr()
        ));
        let current = Path::new(&value)
            .file_name()
            .map(|n| n.to_string_lossy().into_owned())
            .filter(|n| !n.is_empty());
        Ok(vec![
            json!({"id":property.uri,"name":property.label,"extensions":property.extensions,"value":current}),
        ])
    }
    fn set_file(&mut self, slot: u32, id: &str, path: &Path) -> Result<()> {
        let files = self.file_parameters(slot)?;
        let file = files.first().context("Il plugin non accetta file")?;
        ensure!(file["id"] == id, "Parametro file cambiato");
        let wanted = path
            .file_name()
            .context("File non valido")?
            .to_string_lossy()
            .into_owned();
        let value = cpath(path)?;
        api!(
            self,
            "carla_set_custom_data",
            unsafe extern "C" fn(*mut c_void, u32, *const c_char, *const c_char, *const c_char),
            slot,
            CUSTOM_DATA_TYPE_PATH.as_ptr(),
            c"file".as_ptr(),
            value.as_ptr()
        );
        // The plug-in loads the file on its worker thread: wait for its state.
        let deadline = Instant::now() + Duration::from_secs(10);
        loop {
            self.idle()?;
            if self
                .file_parameters(slot)?
                .first()
                .and_then(|f| f["value"].as_str())
                == Some(wanted.as_str())
            {
                return Ok(());
            }
            ensure!(
                Instant::now() < deadline,
                "Il plugin non ha confermato il file"
            );
            std::thread::sleep(Duration::from_millis(50));
        }
    }
    fn snapshot(&mut self) -> Result<Value> {
        self.idle()?;
        let mut effects = vec![];
        for slot in 0..self.count()? {
            let info = api!(
                self,
                "carla_get_plugin_info",
                unsafe extern "C" fn(*mut c_void, u32) -> *const PluginInfo,
                slot
            );
            ensure!(!info.is_null(), "Plugin non disponibile");
            let info = unsafe { &*info };
            let (name, label, hints) = (text(info.name), text(info.label), info.hints);
            let params = self.parameters(slot)?;
            let enable = params
                .iter()
                // LV2 bypass ports use either case (e.g. Ardour ACE: "enable").
                .find(|p| {
                    p["symbol"]
                        .as_str()
                        .is_some_and(|s| s.eq_ignore_ascii_case("enable"))
                })
                .map(|p| p["id"].clone());
            let active = self.internal(slot, -2)? > 0.5;
            let enabled = if let Some(id) = &enable {
                active && self.parameter_value(slot, id.as_str().unwrap().parse()?)? >= 0.5
            } else if hints & 0x10 != 0 {
                active && self.internal(slot, -3)? > 0.
            } else {
                active
            };
            effects.push(json!({"slot":slot,"id":format!("{label}|{name}"),"name":name,"enabled":enabled,"toggle_available":enable.is_some()||hints&0x10!=0,"enable_parameter":enable,"has_native_ui":hints&PLUGIN_HAS_CUSTOM_UI!=0}));
        }
        self.selected = self.selected.min(effects.len().saturating_sub(1));
        let selected = effects.get(self.selected).cloned().unwrap_or(Value::Null);
        Ok(
            json!({"connected":true,"patch_number":1,"patch_count":1,"patch_name":"Sessione Carla","patches":[{"number":1,"name":"Sessione Carla"}],"effect_count":effects.len(),"effect_number":if effects.is_empty(){0}else{self.selected+1},"effect_slot":selected["slot"],"effect_name":selected["name"],"enabled":selected["enabled"],"effects":effects}),
        )
    }
    fn save(&self, path: &Path) -> Result<()> {
        let parent = path.parent().context("Percorso progetto non valido")?;
        fs::create_dir_all(parent)?;
        let staged = tempfile::Builder::new()
            .suffix(".carxp")
            .tempfile_in(parent)?;
        let file = cpath(staged.path())?;
        let ok = api!(
            self,
            "carla_save_project",
            unsafe extern "C" fn(*mut c_void, *const c_char) -> bool,
            file.as_ptr()
        );
        ensure!(ok, "{}", self.last_error()?);
        let project = without_connections(fs::read(staged.path())?);
        fs::write(staged.path(), project)?;
        staged.persist(path)?;
        atomic_json(&path.with_extension("wet-mix.json"), &self.wet)?;
        Ok(())
    }
    fn load(&mut self, path: &Path) -> Result<()> {
        let wet_path = path.with_extension("wet-mix.json");
        let staged = tempfile::Builder::new()
            .suffix(".carxp")
            .tempfile_in(path.parent().context("Percorso progetto non valido")?)?;
        fs::write(staged.path(), without_connections(fs::read(path)?))?;
        let path = cpath(staged.path())?;
        ensure!(
            api!(
                self,
                "carla_remove_all_plugins",
                unsafe extern "C" fn(*mut c_void) -> bool
            ),
            "{}",
            self.last_error()?
        );
        ensure!(
            api!(
                self,
                "carla_load_project",
                unsafe extern "C" fn(*mut c_void, *const c_char) -> bool,
                path.as_ptr()
            ),
            "{}",
            self.last_error()?
        );
        self.wet = if wet_path.is_file() {
            serde_json::from_slice(&fs::read(wet_path)?)?
        } else {
            BTreeMap::new()
        };
        self.selected = 0;
        Ok(())
    }
    fn execute(&mut self, command: Option<Value>) -> Result<Value> {
        let mut state = self.snapshot()?;
        let Some(command) = command else {
            return Ok(state);
        };
        let op = command["op"].as_str().context("Comando Carla non valido")?;
        if let Some(patch) = command.get("patch") {
            ensure!(*patch == 1, "Sessione cambiata");
        }
        if let Some(slot) = command.get("slot") {
            let effects = state["effects"].as_array().unwrap();
            self.selected = effects
                .iter()
                .position(|e| {
                    e["slot"] == *slot && command.get("effect_id").is_none_or(|id| *id == e["id"])
                })
                .context("Plugin cambiato")?;
            state = self.snapshot()?;
        }
        match op {
            "effect-next" | "effect-previous" => {
                let count = state["effects"].as_array().unwrap().len();
                if count > 0 {
                    self.selected = (self.selected as i64
                        + if op == "effect-next" { 1 } else { -1 })
                    .rem_euclid(count as i64) as usize;
                }
            }
            "select-effect" => {}
            "toggle" => {
                let effect = &state["effects"][self.selected];
                let slot = effect["slot"]
                    .as_u64()
                    .context("Nessun plugin selezionato")? as u32;
                let enabled = !effect["enabled"]
                    .as_bool()
                    .context("Stato plugin mancante")?;
                ensure!(
                    effect["toggle_available"] == true,
                    "Il plugin non espone un bypass audio"
                );
                if let Some(id) = effect["enable_parameter"].as_str() {
                    let index = id.parse()?;
                    api!(
                        self,
                        "carla_set_parameter_value",
                        unsafe extern "C" fn(*mut c_void, u32, u32, f32),
                        slot,
                        index,
                        if enabled { 1. } else { 0. }
                    );
                } else {
                    let id = effect["id"].as_str().unwrap();
                    let wet = self.internal(slot, -3)?;
                    if !enabled && wet > 0. {
                        self.wet.insert(id.into(), wet as f64);
                    }
                    let wet = if enabled {
                        self.wet.get(id).copied().unwrap_or(1.) as f32
                    } else {
                        0.
                    };
                    api!(
                        self,
                        "carla_set_drywet",
                        unsafe extern "C" fn(*mut c_void, u32, f32),
                        slot,
                        wet
                    );
                }
                if enabled {
                    api!(
                        self,
                        "carla_set_active",
                        unsafe extern "C" fn(*mut c_void, u32, bool),
                        slot,
                        true
                    );
                }
                let deadline = Instant::now() + Duration::from_secs(1);
                loop {
                    let read = self.snapshot()?;
                    if read["enabled"] == enabled {
                        self.save(&self.root.join("session.carxp"))?;
                        return Ok(read);
                    }
                    ensure!(Instant::now() < deadline, "Carla non ha confermato On/Off");
                    std::thread::sleep(Duration::from_millis(20));
                }
            }
            "parameters" | "set-parameters" | "set-file" => {
                let slot = state["effect_slot"]
                    .as_u64()
                    .context("Nessun plugin selezionato")? as u32;
                if op == "set-file" {
                    let id = command["id"].as_str().context("Parametro file mancante")?;
                    let path = command["path"].as_str().context("Percorso mancante")?;
                    self.set_file(slot, id, Path::new(path))?;
                    self.save(&self.root.join("session.carxp"))?;
                }
                let mut params = self.parameters(slot)?;
                if op == "set-parameters" {
                    for (p, value) in parameters::validate(&params, &command["values"])? {
                        let index = p["id"].as_str().unwrap().parse()?;
                        api!(
                            self,
                            "carla_set_parameter_value",
                            unsafe extern "C" fn(*mut c_void, u32, u32, f32),
                            slot,
                            index,
                            value as f32
                        );
                    }
                    let deadline = Instant::now() + Duration::from_secs(1);
                    loop {
                        self.idle()?;
                        params = self.parameters(slot)?;
                        if parameters::verify(&params, &command["values"]).is_ok() {
                            break;
                        }
                        ensure!(Instant::now() < deadline, "Parametro Carla non confermato");
                        std::thread::sleep(Duration::from_millis(20));
                    }
                    self.save(&self.root.join("session.carxp"))?;
                }
                let effect = &state["effects"][self.selected];
                let files = self.file_parameters(slot)?;
                state["parameter_editor"] = json!({"patch":1,"slot":slot,"effect_id":effect["id"],"name":state["effect_name"],"parameters":params,"files":files,"has_native_ui":effect["has_native_ui"]});
                return Ok(state);
            }
            "plugin-editor" => {
                let slot = command["slot"].as_u64().context("Plugin non disponibile")?;
                let effect = &state["effects"][self.selected];
                ensure!(
                    command["effect_id"].is_string() && command["effect_id"] == effect["id"],
                    "Plugin cambiato"
                );
                ensure!(
                    effect["has_native_ui"] == true,
                    "Il plugin non ha una GUI nativa"
                );
                self.show_plugin_ui(slot as u32)?;
            }
            "native-editor" => {
                if self.vst3.is_some() {
                    ensure!(
                        self.count()? == 1,
                        "Il profilo richiede un solo plug-in VST3"
                    );
                    self.show_plugin_ui(0)?;
                } else if !self.editor.as_mut().is_some_and(|p| p.alive()) {
                    if self.editor.is_some() && self.has_legacy_osc_unregister() {
                        self.release_editor_registration()?;
                    }
                    let mut command = Command::new(&self.editor_executable);
                    #[cfg(windows)]
                    if let Some(directory) = self.editor_executable.parent() {
                        command.current_dir(directory);
                    }
                    command
                        .arg(self.osc_url()?)
                        .env("XDG_CONFIG_HOME", self.root.join(".config"));
                    // This editor talks to the rack over OSC. Prevent Qt from
                    // aborting on the sandboxed desktop's session bus.
                    #[cfg(target_os = "linux")]
                    command.env("DBUS_SESSION_BUS_ADDRESS", "disabled:");
                    self.editor = Some(OwnedProcess::spawn(
                        &mut command,
                        "Carla editor",
                        &self.root.join("editor.log"),
                    )?);
                }
            }
            "save-project" => {
                let path = command["path"].as_str().context("Percorso mancante")?;
                self.save(Path::new(path))?;
            }
            "load-project" => {
                let path = command["path"].as_str().context("Percorso mancante")?;
                self.load(Path::new(path))?;
            }
            "import-project" => {
                ensure!(
                    self.vst3.is_none(),
                    "Seleziona Carla per caricare un progetto"
                );
                let path = command["path"].as_str().context("Percorso mancante")?;
                let expected = command["plugins"]
                    .as_u64()
                    .context("Numero plugin mancante")?;
                let session = self.root.join("session.carxp");
                self.save(&session)?;
                let backup = tempfile::tempdir_in(&self.root)?;
                let previous = backup.path().join("previous.carxp");
                fs::copy(&session, &previous)?;
                fs::copy(
                    session.with_extension("wet-mix.json"),
                    previous.with_extension("wet-mix.json"),
                )?;
                let result = (|| -> Result<()> {
                    self.load(Path::new(path))?;
                    ensure!(
                        u64::from(self.count()?) == expected,
                        "Alcuni plugin del progetto Carla non sono disponibili"
                    );
                    self.save(&session)
                })();
                if let Err(error) = result {
                    self.load(&previous)
                        .and_then(|_| self.save(&session))
                        .with_context(|| {
                            format!("{error} · Ripristino del progetto precedente non riuscito")
                        })?;
                    return Err(error);
                }
            }
            "patch-next" | "patch-previous" | "patch-select" => {
                ensure!(
                    command.get("number").is_none_or(|v| *v == 1),
                    "Carla usa il progetto corrente"
                );
            }
            _ => bail!("Comando Carla non valido"),
        }
        self.snapshot()
    }

    fn show_plugin_ui(&self, slot: u32) -> Result<()> {
        #[cfg(target_os = "linux")]
        ensure!(
            ["DISPLAY", "WAYLAND_DISPLAY"]
                .iter()
                .any(|name| { std::env::var_os(name).is_some_and(|display| !display.is_empty()) }),
            "Sessione grafica non disponibile"
        );
        #[cfg(target_os = "macos")]
        super::cocoa::come_forward();
        api!(
            self,
            "carla_show_custom_ui",
            unsafe extern "C" fn(*mut c_void, u32, bool),
            slot,
            true
        );
        Ok(())
    }
    fn osc_url(&self) -> Result<String> {
        let raw = text(api!(
            self,
            "carla_get_host_osc_url_tcp",
            unsafe extern "C" fn(*mut c_void) -> *const c_char
        ));
        let (address, tail) = raw
            .strip_prefix("osc.tcp://")
            .and_then(|v| v.split_once('/'))
            .with_context(|| format!("Indirizzo OSC Carla non disponibile: {raw:?}"))?;
        let port = address
            .rsplit_once(':')
            .and_then(|(_, p)| p.parse::<u16>().ok())
            .filter(|p| *p > 0)
            .context("Porta OSC Carla non valida")?;
        Ok(format!("osc.tcp://127.0.0.1:{port}/{tail}"))
    }

    fn release_editor_registration(&self) -> Result<()> {
        // Carla 2.5.8 compares the unregister argument with the source hostname.
        // Once the editor has exited, release any stale localhost registration.
        let argument = osc::Argument::String(Ipv4Addr::LOCALHOST.to_string());
        let message = osc::Message::new("/unregister", vec![argument]).encode()?;
        let url = self.osc_url()?;
        let target: SocketAddr = url
            .trim_start_matches("osc.tcp://")
            .split('/')
            .next()
            .context("Indirizzo OSC Carla non valido")?
            .parse()?;
        let timeout = Duration::from_secs(1);
        let mut tcp = TcpStream::connect_timeout(&target, timeout)?;
        tcp.set_write_timeout(Some(timeout))?;
        tcp.write_all(&(message.len() as u32).to_be_bytes())?;
        tcp.write_all(&message)?;
        let raw_udp = text(api!(
            self,
            "carla_get_host_osc_url_udp",
            unsafe extern "C" fn(*mut c_void) -> *const c_char
        ));
        if let Some(port) = raw_udp
            .strip_prefix("osc.udp://")
            .and_then(|url| url.split('/').next())
            .and_then(|address| address.rsplit_once(':'))
            .and_then(|(_, port)| port.parse::<u16>().ok())
        {
            UdpSocket::bind((Ipv4Addr::LOCALHOST, 0))?
                .send_to(&message, (Ipv4Addr::LOCALHOST, port))?;
        }
        self.idle()
    }

    fn has_legacy_osc_unregister(&self) -> bool {
        Command::new("dpkg-query")
            .args(["-W", "-f=${Version}", "carla"])
            .output()
            .is_ok_and(|output| {
                output.status.success()
                    && (output.stdout == b"2.5.8" || output.stdout.starts_with(b"2.5.8-"))
            })
    }

    fn close(&mut self) -> Result<()> {
        if !self.initialized {
            return Ok(());
        }
        let _ = self.save(&self.root.join("session.carxp"));
        self.editor = None;
        let deadline = Instant::now() + Duration::from_secs(4);
        while !api!(
            self,
            "carla_set_engine_about_to_close",
            unsafe extern "C" fn(*mut c_void) -> bool
        ) && Instant::now() < deadline
        {
            self.idle()?;
            std::thread::sleep(Duration::from_millis(20));
        }
        ensure!(
            api!(
                self,
                "carla_engine_close",
                unsafe extern "C" fn(*mut c_void) -> bool
            ),
            "{}",
            self.last_error()?
        );
        Ok(())
    }
}
impl Drop for Host {
    fn drop(&mut self) {
        let _ = self.close();
    }
}

/// The native Linux bundle ships Carla's standalone library with FX-Kit's LV2
/// dry/wet correction in `<resources>/lib/carla`; the system package keeps
/// providing the matching 2.5.8 bridges and resources.
fn bundled_standalone() -> Option<PathBuf> {
    let exe = std::env::current_exe().ok()?;
    exe.ancestors()
        .find(|p| p.join("apps.json").is_file())
        .map(|root| root.join("lib/carla/libcarla_standalone2.so"))
        .filter(|path| path.is_file())
}

pub fn serve(
    root: PathBuf,
    socket: PathBuf,
    name: String,
    vst3: Option<PathBuf>,
    runtime: Option<PathBuf>,
) -> Result<()> {
    #[cfg(all(target_os = "linux", target_env = "gnu"))]
    let _vst3_module = vst3.as_deref().map(load_vst3_module).transpose()?;
    let mut host = Host::new(&root, &name, vst3, runtime.as_deref())?;
    ensure!(!socket.exists(), "Socket Carla già presente");
    let listener = UnixListener::bind(&socket)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        fs::set_permissions(&socket, fs::Permissions::from_mode(0o600))?;
    }
    listener.set_nonblocking(true)?;
    let stop = crate::runtime::stop_flag()?;
    let result = (|| -> Result<()> {
        while !stop.load(Ordering::Acquire) {
            host.idle()?;
            match listener.accept() {
                Ok((mut stream, _)) => {
                    stream.set_read_timeout(Some(Duration::from_secs(2)))?;
                    stream.set_write_timeout(Some(Duration::from_secs(2)))?;
                    let mut bytes = Vec::new();
                    let reply = (|| -> Result<Value> {
                        for _ in 0..2 * 1024 * 1024 {
                            let mut byte = [0u8];
                            ensure!(stream.read(&mut byte)? == 1, "Richiesta Carla incompleta");
                            if byte[0] == b'\n' {
                                let value: Option<Value> = serde_json::from_slice(&bytes)?;
                                if value.as_ref().is_some_and(|v| v["op"] == "quit") {
                                    stop.store(true, Ordering::Release);
                                    return Ok(Value::Null);
                                }
                                return host.execute(value);
                            }
                            bytes.push(byte[0]);
                        }
                        bail!("Richiesta Carla eccessiva")
                    })();
                    let value = match reply {
                        Ok(state) => json!({"state":state}),
                        Err(e) => json!({"error":e.to_string()}),
                    };
                    let mut bytes = serde_json::to_vec(&value)?;
                    bytes.push(b'\n');
                    let _ = stream.write_all(&bytes);
                }
                Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {}
                Err(e) => return Err(e.into()),
            };
            std::thread::sleep(Duration::from_millis(20));
        }
        Ok(())
    })();
    let _ = fs::remove_file(socket);
    result
}
pub struct Carla {
    process: OwnedProcess,
    socket: PathBuf,
    root: PathBuf,
    /// Kit root, holding the shared plug-in file library.
    kit: PathBuf,
}
impl Carla {
    pub fn start(paths: &Paths, profile: &crate::paths::Profile) -> Result<Self> {
        let client_name = profile
            .extra
            .get("client_name")
            .and_then(Value::as_str)
            .unwrap_or("FXKit_Carla");
        let vst3 = profile
            .extra
            .get("vst3")
            .and_then(Value::as_str)
            .map(find_vst3)
            .transpose()?;
        let root = paths.root.join("state/native-rust/carla");
        let root = if vst3.is_some() {
            ensure!(
                client_name
                    .bytes()
                    .all(|c| c.is_ascii_alphanumeric() || c == b'_'),
                "Nome client Carla non valido"
            );
            root.join(client_name)
        } else {
            super::native::migrate_profile(&paths.root.join("state/native/carla"), &root)?;
            root
        };
        fs::create_dir_all(&root)?;
        // Unix socket paths are limited to 108 bytes: the state folder of a
        // scoped instance (PRE of an input, POST rack) is too deep, so the
        // socket lives in the short runtime folder, named after the state root.
        #[cfg(unix)]
        let socket = paths.runtime.join(control_socket_name(&root));
        #[cfg(windows)]
        let socket = paths.runtime.join(format!("carla-{client_name}.sock"));
        if socket.exists() {
            ensure!(UnixStream::connect(&socket).is_err(), "Carla già attivo");
            fs::remove_file(&socket)?;
        }
        let mut command = Command::new(crate::processes::own_executable()?);
        command
            .args(["--carla-host", "--root"])
            .arg(&root)
            .arg("--carla-socket")
            .arg(&socket)
            .arg("--carla-name")
            .arg(client_name);
        if let Some(vst3) = vst3 {
            command.arg("--carla-vst3").arg(vst3);
        }
        #[cfg(not(target_os = "linux"))]
        command
            .arg("--carla-runtime")
            .arg(paths.resources.join("carla"));
        #[cfg(target_os = "linux")]
        paths.bind_locally(&mut command)?;
        let log = root.join("engine.log");
        let control = socket.clone();
        let process = OwnedProcess::spawn(&mut command, "Carla", &log)?.asked_to_stop(move || {
            let mut socket = UnixStream::connect(&control)?;
            socket.set_write_timeout(Some(Duration::from_secs(2)))?;
            socket.write_all(b"{\"op\":\"quit\"}\n")?;
            Ok(())
        });
        let mut this = Self {
            process,
            socket,
            root,
            kit: paths.root.clone(),
        };
        let deadline = Instant::now() + Duration::from_secs(10);
        while !this.socket.exists() {
            ensure!(
                this.process.alive(),
                "Carla non avviato: consulta {}",
                log.display()
            );
            ensure!(Instant::now() < deadline, "Avvio Carla scaduto");
            std::thread::sleep(Duration::from_millis(30));
        }
        Ok(this)
    }
    pub fn alive(&mut self) -> bool {
        self.process.alive()
    }
    pub fn execute(&mut self, mut command: Option<Value>) -> Result<Value> {
        let mut timeout = Duration::from_secs(5);
        if let Some(command) = command.as_mut().filter(|c| c["op"] == "set-file") {
            // Clients name a library file; only the engine chooses paths.
            let name = command["name"].as_str().context("File mancante")?;
            let path = super::plugin_files::resolve(&self.kit, name)?;
            command["path"] = json!(path);
            timeout = Duration::from_secs(15);
        }
        let mut state = self.request(command, timeout)?;
        if let Some(files) = state["parameter_editor"]["files"].as_array_mut() {
            for file in files {
                let extensions: Vec<String> =
                    serde_json::from_value(file["extensions"].clone()).unwrap_or_default();
                file["choices"] = json!(super::plugin_files::list(&self.kit, &extensions));
            }
        }
        Ok(state)
    }

    pub fn import_project(&mut self, project: &str) -> Result<Value> {
        let plugins = project_plugins(project)?;
        let mut staged = tempfile::Builder::new()
            .suffix(".carxp")
            .tempfile_in(&self.root)?;
        staged.write_all(project.as_bytes())?;
        staged.flush()?;
        self.request(
            Some(json!({"op":"import-project","path":staged.path(),"plugins":plugins})),
            Duration::from_secs(30),
        )
    }

    pub fn export_project(&mut self) -> Result<Vec<u8>> {
        let staged = tempfile::tempdir_in(&self.root)?;
        let project = staged.path().join("export.carxp");
        self.request(
            Some(json!({"op":"save-project","path":project})),
            Duration::from_secs(30),
        )?;
        let mut bytes = Vec::new();
        fs::File::open(project)?
            .take(PROJECT_LIMIT as u64 + 1)
            .read_to_end(&mut bytes)?;
        ensure!(bytes.len() <= PROJECT_LIMIT, "Progetto Carla troppo grande");
        Ok(bytes)
    }

    fn request(&mut self, command: Option<Value>, timeout: Duration) -> Result<Value> {
        ensure!(self.process.alive(), "Carla si è arrestato");
        let mut socket = UnixStream::connect(&self.socket)?;
        socket.set_read_timeout(Some(timeout))?;
        socket.set_write_timeout(Some(Duration::from_secs(2)))?;
        let mut bytes = serde_json::to_vec(&command)?;
        bytes.push(b'\n');
        socket.write_all(&bytes)?;
        let mut data = Vec::new();
        socket.take(2 * 1024 * 1024).read_to_end(&mut data)?;
        let reply: Value = serde_json::from_slice(&data)?;
        if let Some(error) = reply["error"].as_str() {
            bail!("{error}");
        }
        Ok(reply["state"].clone())
    }
}

#[cfg(all(target_os = "linux", target_env = "gnu"))]
fn load_vst3_module(path: &Path) -> Result<libloading::os::unix::Library> {
    let module = if path.is_dir() {
        let arch = match std::env::consts::ARCH {
            "x86" => "i386",
            "arm" => "armv7l",
            arch => arch,
        };
        let mut filename = path.file_stem().context("Nome VST3 non valido")?.to_owned();
        filename.push(".so");
        path.join("Contents")
            .join(format!("{arch}-linux"))
            .join(filename)
    } else {
        path.to_owned()
    };
    // Load the module before Carla opens it. A plug-in with its own libstdc++
    // must resolve its C++ locale symbols together (e.g. while reading a NAM model).
    unsafe {
        libloading::os::unix::Library::open(
            Some(&module),
            libc::RTLD_NOW | libc::RTLD_LOCAL | libc::RTLD_DEEPBIND,
        )
    }
    .with_context(|| format!("Impossibile caricare il modulo VST3 {}", module.display()))
}

fn find_vst3(name: &str) -> Result<PathBuf> {
    ensure!(
        Path::new(name).file_name().and_then(|part| part.to_str()) == Some(name),
        "Nome VST3 non valido"
    );
    #[cfg(windows)]
    let roots = [PathBuf::from(r"C:\Program Files\Common Files\VST3")];
    #[cfg(unix)]
    let roots = [
        PathBuf::from("/usr/lib/vst3"),
        PathBuf::from("/usr/local/lib/vst3"),
    ];
    roots
        .into_iter()
        .map(|root| root.join(name))
        .find(|path| path.exists())
        .with_context(|| {
            format!("Installa il plug-in VST3 {name} con l’installer ufficiale e riavvia FX-Kit.")
        })
}

/// Short, stable control socket name for the Carla host of `root`.
#[cfg(unix)]
fn control_socket_name(root: &Path) -> String {
    // FNV-1a: stable across builds, unlike the standard library hasher.
    let hash = root
        .as_os_str()
        .as_encoded_bytes()
        .iter()
        .fold(0xcbf2_9ce4_8422_2325_u64, |h, b| {
            (h ^ u64::from(*b)).wrapping_mul(0x0100_0000_01b3)
        });
    format!("carla-{hash:016x}.sock")
}

#[cfg(all(test, unix))]
mod socket_tests {
    use super::control_socket_name;
    use std::path::Path;

    #[test]
    fn projects_lose_their_jack_connections_only() {
        let kept = "<CARLA-PROJECT>\n <Plugin>state</Plugin>\n\n ";
        let links = "<ExternalPatchbay>\n  <Connection>\n   <Source>PC:capture_1</Source>\n   \
            <Target>system:playback_1</Target>\n  </Connection>\n </ExternalPatchbay>";
        let end = "\n</CARLA-PROJECT>\n";
        let clean = format!("{kept}{end}").into_bytes();
        let project = format!("{kept}{links}{end}").into_bytes();
        assert_eq!(super::without_connections(project), clean);
        assert_eq!(super::without_connections(clean.clone()), clean);
    }
    #[test]
    fn scoped_hosts_get_short_distinct_sockets() {
        let deep = Path::new(
            "/home/localuser/.local/share/fx-kit/tlzoom-kit/kit/state/pre-fx/1/state/native-rust/carla/FXKit_Rust_Pre_1_gfx",
        );
        let other = Path::new(
            "/home/localuser/.local/share/fx-kit/tlzoom-kit/kit/state/pre-fx/2/state/native-rust/carla/FXKit_Rust_Pre_2_gfx",
        );
        let socket = Path::new("/run/user/1000/fx-kit").join(control_socket_name(deep));
        assert!(socket.as_os_str().len() < 108, "{socket:?}");
        assert_ne!(control_socket_name(deep), control_socket_name(other));
        assert_eq!(control_socket_name(deep), control_socket_name(deep));
    }
}
