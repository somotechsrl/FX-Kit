//! Carla runs in a separate Rust host process. The application talks over a private Unix socket.
//! Its C API stays inside that process; plugin failures cannot unwind into the coordinator.
use super::plugins::{Format, Plugin};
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
/// Carla's files: from FX-Kit's own folder, else from the system package.
pub(super) struct RuntimeFiles {
    pub binaries: PathBuf,
    pub resources: PathBuf,
    pub library: PathBuf,
}
pub(super) fn runtime_files(runtime: Option<&Path>) -> RuntimeFiles {
    if let Some(runtime) = runtime {
        RuntimeFiles {
            binaries: runtime.into(),
            resources: runtime.join("resources"),
            library: runtime.join(if cfg!(target_os = "macos") {
                "libcarla_standalone2.dylib"
            } else {
                "libcarla_standalone2.dll"
            }),
        }
    } else {
        RuntimeFiles {
            binaries: PathBuf::from("/usr/lib/carla"),
            resources: PathBuf::from("/usr/share/carla/resources"),
            library: bundled_standalone()
                .unwrap_or_else(|| PathBuf::from("/usr/lib/carla/libcarla_standalone2.so")),
        }
    }
}
/// The VST3 binaries a project loads.
#[cfg(any(all(target_os = "linux", target_env = "gnu"), test))]
fn vst3_binaries(project: &str) -> Vec<PathBuf> {
    use quick_xml::{Reader, events::Event};
    let mut reader = Reader::from_str(project);
    let (mut tag, mut kind, mut found) = (vec![], String::new(), vec![]);
    let mut value = String::new();
    while let Ok(event) = reader.read_event() {
        match event {
            Event::Start(start) => {
                tag = start.name().as_ref().to_vec();
                value.clear();
            }
            Event::Text(text) => value.push_str(&text.decode().unwrap_or_default()),
            Event::GeneralRef(name) => {
                let name = name.decode().unwrap_or_default();
                if let Ok(text) = quick_xml::escape::unescape(&format!("&{name};")) {
                    value.push_str(&text);
                }
            }
            Event::End(_) => {
                match tag.as_slice() {
                    b"Type" => kind = value.trim().to_owned(),
                    b"Binary" if kind == "VST3" => found.push(PathBuf::from(value.trim())),
                    _ => {}
                }
                tag.clear();
            }
            Event::Eof => break,
            _ => {}
        }
    }
    found
}
/// A new plug-in is trusted after this time: if Carla stops sooner, the next
/// start returns to the chain before it.
const TRIAL: Duration = Duration::from_secs(10);
/// Carla's `PLUGIN_OPTIONS_NULL`: the plug-in's own defaults.
const DEFAULT_OPTIONS: u32 = 0x10000;
/// Above this many parameters only the plug-in's own window is usable: it is
/// also the most Carla shows.
const PARAMETERS_IN_PANEL: u32 = 200;
struct Removed {
    name: String,
    position: usize,
}
struct Host {
    library: Library,
    handle: *mut c_void,
    root: PathBuf,
    selected: usize,
    wet: BTreeMap<String, f64>,
    editor: Option<OwnedProcess>,
    editor_executable: PathBuf,
    initialized: bool,
    /// The last plug-in removed; its settings are in `removed.carxp`.
    removed: Option<Removed>,
    /// End of the trial of the plug-in added last.
    trial: Option<Instant>,
    /// Plug-in left out at start because it had stopped Carla.
    recovered: Option<String>,
    /// VST3 modules opened ahead of Carla, by path; closed after its library.
    #[cfg(all(target_os = "linux", target_env = "gnu"))]
    modules: BTreeMap<PathBuf, libloading::os::unix::Library>,
    /// LV2 metadata, read on first use.
    lv2: Option<super::lv2::Catalog>,
}
impl Host {
    fn new(root: &Path, name: &str, runtime: Option<&Path>) -> Result<Self> {
        fs::create_dir_all(root)?;
        let RuntimeFiles {
            binaries,
            resources,
            library: library_name,
        } = runtime_files(runtime);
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
            initialized: false,
            removed: None,
            trial: None,
            recovered: None,
            #[cfg(all(target_os = "linux", target_env = "gnu"))]
            modules: BTreeMap::new(),
            lv2: None,
        };
        #[cfg(windows)]
        // Carla Control derives its TCP and UDP addresses from one URL.
        let osc_port = (20_000..30_000)
            .find(|&port| {
                if let Ok(_listener) = std::net::TcpListener::bind((Ipv4Addr::LOCALHOST, port)) {
                    UdpSocket::bind((Ipv4Addr::LOCALHOST, port)).is_ok()
                } else {
                    false
                }
            })
            .map(i32::from)
            .context("Nessuna porta disponibile per Carla Control")?;
        #[cfg(not(windows))]
        let osc_port = 0;
        // JSFX plug-ins find their shared files from these folders.
        let scripts = std::env::join_paths(Format::Jsfx.roots())?;
        for (option, value, contents) in [
            (
                19,
                Format::Jsfx.code(),
                scripts.to_str().context("Percorso JSFX non valido")?,
            ),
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
        this.recovered = this.undo_failed_trial()?;
        let project = root.join("session.carxp");
        if project.is_file() {
            this.load(&project)?;
        }
        this.wet = fs::read(root.join("session.wet-mix.json"))
            .ok()
            .and_then(|b| serde_json::from_slice(&b).ok())
            .unwrap_or_default();
        Ok(this)
    }
    /// Name of the plug-in on trial, present only while it is.
    fn trial_file(&self) -> PathBuf {
        self.root.join("session.trial")
    }
    fn before_trial(&self) -> PathBuf {
        self.root.join("session.before-add.carxp")
    }
    /// Remembers the present chain before a plug-in enters it.
    fn begin_trial(&mut self, name: &str) -> Result<()> {
        self.save(&self.before_trial())?;
        fs::write(self.trial_file(), name)?;
        self.trial = Some(Instant::now() + TRIAL);
        Ok(())
    }
    fn end_trial(&mut self) {
        self.trial = None;
        let _ = fs::remove_file(self.trial_file());
    }
    /// A trial file at start means that Carla stopped during the trial.
    fn undo_failed_trial(&self) -> Result<Option<String>> {
        let Ok(name) = fs::read_to_string(self.trial_file()) else {
            return Ok(None);
        };
        let (before, session) = (self.before_trial(), self.root.join("session.carxp"));
        fs::copy(&before, &session)?;
        fs::copy(
            before.with_extension("wet-mix.json"),
            session.with_extension("wet-mix.json"),
        )?;
        fs::remove_file(self.trial_file())?;
        Ok(Some(name))
    }
    /// Opens a VST3 module before Carla does. A plug-in with its own libstdc++
    /// must resolve its C++ locale symbols together (e.g. while reading a NAM
    /// model).
    #[cfg(all(target_os = "linux", target_env = "gnu"))]
    fn open_module(&mut self, path: &Path) -> Result<()> {
        if !self.modules.contains_key(path) {
            let module = load_vst3_module(path)?;
            self.modules.insert(path.into(), module);
        }
        Ok(())
    }
    fn add(&mut self, plugin: &Plugin) -> Result<()> {
        #[cfg(all(target_os = "linux", target_env = "gnu"))]
        if plugin.format == Format::Vst3 {
            self.open_module(Path::new(&plugin.filename))?;
        }
        let filename = CString::new(plugin.filename.as_str())?;
        let label = CString::new(plugin.label.as_str())?;
        let added = api!(
            self,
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
            plugin.build,
            plugin.format.code(),
            filename.as_ptr(),
            std::ptr::null(),
            label.as_ptr(),
            plugin.unique,
            std::ptr::null(),
            DEFAULT_OPTIONS
        );
        ensure!(added, "{} · {}", plugin.name, self.last_error()?);
        self.idle()
    }
    /// Moves a plug-in by swapping neighbours, the only order change of Carla.
    fn move_plugin(&mut self, mut from: usize, to: usize) -> Result<()> {
        ensure!(
            from.max(to) < self.count()? as usize,
            "Posizione non valida"
        );
        while from != to {
            let next = if to > from { from + 1 } else { from - 1 };
            let moved = api!(
                self,
                "carla_switch_plugins",
                unsafe extern "C" fn(*mut c_void, u32, u32) -> bool,
                from as u32,
                next as u32
            );
            ensure!(moved, "{}", self.last_error()?);
            self.idle()?;
            from = next;
        }
        Ok(())
    }
    fn remove(&mut self, slot: usize, name: &str) -> Result<()> {
        // The plug-in's state, as a project that adds only this one.
        let folder = tempfile::tempdir_in(&self.root)?;
        let state = folder.path().join("removed.carxs");
        let file = cpath(&state)?;
        ensure!(
            api!(
                self,
                "carla_save_plugin_state",
                unsafe extern "C" fn(*mut c_void, u32, *const c_char) -> bool,
                slot as u32,
                file.as_ptr()
            ),
            "{}",
            self.last_error()?
        );
        let project = single_plugin_project(&fs::read(state)?)?;
        fs::write(self.root.join("removed.carxp"), project)?;
        ensure!(
            api!(
                self,
                "carla_remove_plugin",
                unsafe extern "C" fn(*mut c_void, u32) -> bool,
                slot as u32
            ),
            "{}",
            self.last_error()?
        );
        self.removed = Some(Removed {
            name: name.into(),
            position: slot,
        });
        self.idle()
    }
    /// Loads a project after the plug-ins already present.
    fn append(&mut self, project: &Path) -> Result<()> {
        #[cfg(all(target_os = "linux", target_env = "gnu"))]
        for module in vst3_binaries(&String::from_utf8_lossy(&fs::read(project)?)) {
            // Carla reports a missing plug-in itself.
            let _ = self.open_module(&module);
        }
        let path = cpath(project)?;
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
        Ok(())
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
            let window_only = hints & PLUGIN_HAS_CUSTOM_UI != 0
                && api!(
                    self,
                    "carla_get_parameter_count",
                    unsafe extern "C" fn(*mut c_void, u32) -> u32,
                    slot
                ) >= PARAMETERS_IN_PANEL;
            let params = if window_only {
                vec![]
            } else {
                self.parameters(slot)?
            };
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
            effects.push(json!({"slot":slot,"id":format!("{label}|{name}"),"name":name,"enabled":enabled,"toggle_available":enable.is_some()||hints&0x10!=0,"enable_parameter":enable,"has_native_ui":hints&PLUGIN_HAS_CUSTOM_UI!=0,"window_only":window_only}));
        }
        self.selected = self.selected.min(effects.len().saturating_sub(1));
        let selected = effects.get(self.selected).cloned().unwrap_or(Value::Null);
        Ok(
            json!({"connected":true,"patch_number":1,"patch_count":1,"patch_name":"Sessione Carla","patches":[{"number":1,"name":"Sessione Carla"}],"effect_count":effects.len(),"effect_number":if effects.is_empty(){0}else{self.selected+1},"effect_slot":selected["slot"],"effect_name":selected["name"],"enabled":selected["enabled"],"effects":effects,"editable":true,"removed":self.removed.as_ref().map(|r|&r.name),"recovered":self.recovered}),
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
        ensure!(
            api!(
                self,
                "carla_remove_all_plugins",
                unsafe extern "C" fn(*mut c_void) -> bool
            ),
            "{}",
            self.last_error()?
        );
        self.append(staged.path())?;
        self.wet = if wet_path.is_file() {
            serde_json::from_slice(&fs::read(wet_path)?)?
        } else {
            BTreeMap::new()
        };
        self.selected = 0;
        self.removed = None;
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
            "add-plugin" => {
                let plugin: Plugin = serde_json::from_value(command["definition"].clone())
                    .context("Plugin non valido")?;
                self.begin_trial(&plugin.name)?;
                if let Err(error) = self.add(&plugin) {
                    self.end_trial();
                    return Err(error);
                }
                self.selected = self.count()?.saturating_sub(1) as usize;
                self.recovered = None;
                self.save(&self.root.join("session.carxp"))?;
            }
            "move-plugin" | "remove-plugin" => {
                ensure!(
                    command["effect_id"].is_string() && command["slot"].is_u64(),
                    "Plugin non disponibile"
                );
                if op == "move-plugin" {
                    let to = command["to"].as_u64().context("Posizione non valida")? as usize;
                    self.move_plugin(self.selected, to)?;
                    self.selected = to;
                } else {
                    let name = state["effects"][self.selected]["name"]
                        .as_str()
                        .unwrap_or_default()
                        .to_owned();
                    self.remove(self.selected, &name)?;
                }
                self.save(&self.root.join("session.carxp"))?;
            }
            "undo-remove" => {
                let removed = self
                    .removed
                    .take()
                    .context("Nessun effetto da ripristinare")?;
                let before = self.count()?;
                self.begin_trial(&removed.name)?;
                let restored = self
                    .append(&self.root.join("removed.carxp"))
                    .and_then(|()| self.idle())
                    .and_then(|()| {
                        ensure!(
                            self.count()? == before + 1,
                            "{} non è più disponibile",
                            removed.name
                        );
                        let position = removed.position.min(before as usize);
                        self.move_plugin(before as usize, position)?;
                        self.selected = position;
                        Ok(())
                    });
                if let Err(error) = restored {
                    self.end_trial();
                    self.removed = Some(removed);
                    return Err(error);
                }
                self.save(&self.root.join("session.carxp"))?;
            }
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
                if !self.editor.as_mut().is_some_and(|p| p.alive()) {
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
        self.end_trial();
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

pub fn serve(root: PathBuf, socket: PathBuf, name: String, runtime: Option<PathBuf>) -> Result<()> {
    let mut host = Host::new(&root, &name, runtime.as_deref())?;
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
            if host.trial.is_some_and(|end| Instant::now() > end) {
                host.end_trial();
            }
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
        let root = paths.root.join("state/native-rust/carla");
        super::native::migrate_profile(&paths.root.join("state/native/carla"), &root)?;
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
            kit: paths.kit.clone(),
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
    /// Whether the process is gone; a crash takes a moment to show.
    fn stopped(&mut self) -> bool {
        let deadline = Instant::now() + Duration::from_secs(2);
        while self.process.alive() {
            if Instant::now() > deadline {
                return false;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        true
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
        let mut added = None;
        if let Some(command) = command.as_mut() {
            match command["op"].as_str() {
                Some("add-plugin") => {
                    let id = command["plugin"].as_str().context("Plugin mancante")?;
                    let plugin = super::plugins::resolve(id)?;
                    command["definition"] = serde_json::to_value(&plugin)?;
                    added = Some(plugin.name);
                }
                Some("undo-remove") => added = Some(String::new()),
                _ => {}
            }
        }
        if added.is_some() {
            timeout = Duration::from_secs(30);
        }
        let mut state = match self.request(command, timeout) {
            // The next request starts Carla again with the chain before it.
            Err(_) if added.is_some() && self.stopped() => bail!(
                "Il plugin ha fermato Carla: catena precedente ripristinata{}",
                added
                    .filter(|name| !name.is_empty())
                    .map(|name| format!(" · {name}"))
                    .unwrap_or_default()
            ),
            reply => reply?,
        };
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
    unsafe {
        libloading::os::unix::Library::open(
            Some(&module),
            libc::RTLD_NOW | libc::RTLD_LOCAL | libc::RTLD_DEEPBIND,
        )
    }
    .with_context(|| format!("Impossibile caricare il modulo VST3 {}", module.display()))
}

/// Wraps a saved plug-in state (`CARLA-PRESET`) as a project with that plug-in.
/// Works on bytes: some plug-ins keep names that are not UTF-8.
fn single_plugin_project(preset: &[u8]) -> Result<Vec<u8>> {
    let find = |from: usize, tag: &[u8]| {
        preset[from..]
            .windows(tag.len())
            .position(|w| w == tag)
            .map(|at| from + at)
    };
    let body = find(0, b"<CARLA-PRESET")
        .and_then(|at| find(at, b">"))
        .and_then(|start| Some(&preset[start + 1..find(start, b"</CARLA-PRESET>")?]))
        .context("Stato del plugin non valido")?;
    Ok([
        b"<?xml version='1.0' encoding='UTF-8'?>\n<!DOCTYPE CARLA-PROJECT>\n\
          <CARLA-PROJECT VERSION='2.0'>\n<Plugin>"
            .as_slice(),
        body,
        b"</Plugin>\n</CARLA-PROJECT>\n",
    ]
    .concat())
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
    fn a_removed_plugin_returns_as_a_project() {
        let preset =
            b"<?xml version='1.0'?>\n<!DOCTYPE CARLA-PRESET>\n<CARLA-PRESET VERSION='2.0'>\n\
            <Info><Type>VST3</Type><Binary>/lib/A &amp; B.vst3</Binary></Info></CARLA-PRESET>\n";
        let project = super::single_plugin_project(preset).unwrap();
        let project = String::from_utf8(project).unwrap();
        assert_eq!(super::project_plugins(&project).unwrap(), 1);
        assert_eq!(
            super::vst3_binaries(&project),
            [Path::new("/lib/A & B.vst3")]
        );
        assert!(super::single_plugin_project(b"<CARLA-PROJECT/>").is_err());
    }
    #[test]
    fn scoped_hosts_get_short_distinct_sockets() {
        let deep = Path::new(
            "/home/localuser/.local/share/fx-kit/tlzoom-kit/kit/state/pre-fx/1/state/native-rust/carla/FXKit_Rust_Pre_1_carla",
        );
        let other = Path::new(
            "/home/localuser/.local/share/fx-kit/tlzoom-kit/kit/state/pre-fx/2/state/native-rust/carla/FXKit_Rust_Pre_2_carla",
        );
        let socket = Path::new("/run/user/1000/fx-kit").join(control_socket_name(deep));
        assert!(socket.as_os_str().len() < 108, "{socket:?}");
        assert_ne!(control_socket_name(deep), control_socket_name(other));
        assert_eq!(control_socket_name(deep), control_socket_name(deep));
    }
}
