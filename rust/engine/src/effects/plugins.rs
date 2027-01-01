//! Every plug-in Carla can load from this computer, in all its formats.
//!
//! The search runs in a child process: plug-in binaries are opened only there,
//! by Carla's own discovery tool, never in the engine or in a playing rack.
//! Files already described are remembered until they change on disk.
use crate::paths::Paths;
use anyhow::{Context, Result, ensure};
use fx_kit_core::scenes::atomic_json;
use serde::{Deserialize, Serialize};
use std::{
    collections::{BTreeMap, HashSet},
    ffi::{CStr, c_char, c_void},
    fs,
    io::Read,
    path::{Path, PathBuf},
    process::{Command, Stdio},
    sync::{
        Mutex,
        atomic::{AtomicUsize, Ordering},
    },
    time::{Duration, Instant, UNIX_EPOCH},
};

/// A stuck plug-in must not hold the search.
const DISCOVERY_TIMEOUT: Duration = Duration::from_secs(20);
const SEARCH_TIMEOUT: Duration = Duration::from_secs(120);
const FOLDER_DEPTH: usize = 8;
/// Changes when the stored descriptions gain or change a field.
const CACHE_VERSION: u32 = 1;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Format {
    Internal,
    Ladspa,
    Dssi,
    Lv2,
    Vst2,
    Vst3,
    Sf2,
    Sfz,
    Jsfx,
}
impl Format {
    const FILES: [Self; 8] = [
        Self::Ladspa,
        Self::Dssi,
        Self::Lv2,
        Self::Vst2,
        Self::Vst3,
        Self::Sf2,
        Self::Sfz,
        Self::Jsfx,
    ];
    /// Carla's `PluginType`.
    pub fn code(self) -> i32 {
        match self {
            Self::Internal => 1,
            Self::Ladspa => 2,
            Self::Dssi => 3,
            Self::Lv2 => 4,
            Self::Vst2 => 5,
            Self::Vst3 => 6,
            Self::Sf2 => 10,
            Self::Sfz => 11,
            Self::Jsfx => 13,
        }
    }
    fn id(self) -> &'static str {
        match self {
            Self::Internal => "internal",
            Self::Ladspa => "ladspa",
            Self::Dssi => "dssi",
            Self::Lv2 => "lv2",
            Self::Vst2 => "vst2",
            Self::Vst3 => "vst3",
            Self::Sf2 => "sf2",
            Self::Sfz => "sfz",
            Self::Jsfx => "jsfx",
        }
    }
    /// The variable that replaces the folders, as in Carla.
    fn variable(self) -> Option<&'static str> {
        Some(match self {
            Self::Internal => return None,
            Self::Ladspa => "LADSPA_PATH",
            Self::Dssi => "DSSI_PATH",
            Self::Lv2 => "LV2_PATH",
            Self::Vst2 => "VST_PATH",
            Self::Vst3 => "VST3_PATH",
            Self::Sf2 => "SF2_PATH",
            Self::Sfz => "SFZ_PATH",
            Self::Jsfx => "JSFX_PATH",
        })
    }
    /// The folders Carla searches by default for this format.
    pub fn roots(self) -> Vec<PathBuf> {
        if self == Self::Lv2 {
            return super::lv2::search_path();
        }
        let Some(variable) = self.variable() else {
            return vec![];
        };
        if let Some(value) = std::env::var_os(variable).filter(|v| !v.is_empty()) {
            return std::env::split_paths(&value).collect();
        }
        self.default_roots()
    }
    #[cfg(windows)]
    fn default_roots(self) -> Vec<PathBuf> {
        let folders: &[(&str, &str)] = match self {
            Self::Ladspa => &[("APPDATA", "LADSPA"), ("PROGRAMFILES", "LADSPA")],
            Self::Dssi => &[("APPDATA", "DSSI"), ("PROGRAMFILES", "DSSI")],
            Self::Vst2 => &[
                ("PROGRAMFILES", "VstPlugins"),
                ("PROGRAMFILES", r"Steinberg\VstPlugins"),
                ("COMMONPROGRAMFILES", "VST2"),
                ("PROGRAMFILES(X86)", "VstPlugins"),
                ("PROGRAMFILES(X86)", r"Steinberg\VstPlugins"),
            ],
            Self::Vst3 => &[
                ("COMMONPROGRAMFILES", "VST3"),
                ("LOCALAPPDATA", r"Programs\Common\VST3"),
                ("COMMONPROGRAMFILES(X86)", "VST3"),
            ],
            Self::Sf2 => &[("APPDATA", "SF2")],
            Self::Sfz => &[("APPDATA", "SFZ")],
            Self::Jsfx => &[("APPDATA", r"REAPER\Effects")],
            Self::Internal | Self::Lv2 => &[],
        };
        folders
            .iter()
            .filter_map(|(base, folder)| Some(PathBuf::from(std::env::var_os(base)?).join(folder)))
            .collect()
    }
    #[cfg(target_os = "macos")]
    fn default_roots(self) -> Vec<PathBuf> {
        let folder = match self {
            Self::Ladspa => "Library/Audio/Plug-Ins/LADSPA",
            Self::Dssi => "Library/Audio/Plug-Ins/DSSI",
            Self::Vst2 => "Library/Audio/Plug-Ins/VST",
            Self::Vst3 => "Library/Audio/Plug-Ins/VST3",
            Self::Jsfx => "Library/Application Support/REAPER/Effects",
            Self::Sf2 | Self::Sfz | Self::Internal | Self::Lv2 => return vec![],
        };
        let home = std::env::var_os("HOME").map(PathBuf::from);
        home.into_iter()
            .chain([PathBuf::from("/")])
            .map(|base| base.join(folder))
            .collect()
    }
    #[cfg(target_os = "linux")]
    fn default_roots(self) -> Vec<PathBuf> {
        let (personal, system): (&[&str], &[&str]) = match self {
            Self::Ladspa => (&[".ladspa"], &["/usr/lib/ladspa", "/usr/local/lib/ladspa"]),
            Self::Dssi => (&[".dssi"], &["/usr/lib/dssi", "/usr/local/lib/dssi"]),
            Self::Vst2 => (
                &[".vst", ".lxvst"],
                &[
                    "/usr/lib/vst",
                    "/usr/local/lib/vst",
                    "/usr/lib/lxvst",
                    "/usr/local/lib/lxvst",
                ],
            ),
            Self::Vst3 => (&[".vst3"], &["/usr/lib/vst3", "/usr/local/lib/vst3"]),
            Self::Sf2 => (
                &[".sounds/sf2", ".sounds/sf3"],
                &[
                    "/usr/share/sounds/sf2",
                    "/usr/share/sounds/sf3",
                    "/usr/share/soundfonts",
                ],
            ),
            Self::Sfz => (&[".sounds/sfz"], &["/usr/share/sounds/sfz"]),
            Self::Jsfx => (&[".config/REAPER/Effects"], &[]),
            Self::Internal | Self::Lv2 => return vec![],
        };
        let home = std::env::var_os("HOME").map(PathBuf::from);
        home.iter()
            .flat_map(|home| personal.iter().map(move |folder| home.join(folder)))
            .chain(system.iter().map(PathBuf::from))
            .collect()
    }
    /// Whether `path` may hold plug-ins of this format, as Carla decides it.
    fn accepts(self, path: &Path) -> bool {
        let extension = path
            .extension()
            .and_then(|e| e.to_str())
            .map(str::to_ascii_lowercase);
        let library = if cfg!(windows) {
            &["dll"][..]
        } else if cfg!(target_os = "macos") {
            &["dylib", "so"]
        } else {
            &["so"][..]
        };
        let is = |names: &[&str]| extension.as_deref().is_some_and(|e| names.contains(&e));
        match self {
            Self::Internal => false,
            Self::Lv2 => path.join("manifest.ttl").is_file(),
            Self::Vst2 if cfg!(target_os = "macos") => path.is_dir() && is(&["vst"]),
            Self::Vst3 => is(&["vst3"]),
            Self::Ladspa | Self::Dssi | Self::Vst2 => path.is_file() && is(library),
            Self::Sf2 => path.is_file() && is(&["sf2", "sf3"]),
            Self::Sfz => path.is_file() && is(&["sfz"]),
            Self::Jsfx => path.is_file() && (extension.is_none() || is(&["jsfx"])),
        }
    }
}

/// A plug-in as offered to the user and as Carla loads it.
#[derive(Clone, Debug, PartialEq, Serialize, Deserialize)]
pub struct Plugin {
    pub format: Format,
    /// Carla's `BinaryType`.
    pub build: i32,
    pub filename: String,
    pub label: String,
    pub unique: i64,
    pub name: String,
    pub maker: String,
    pub category: String,
    pub audio_ins: u32,
    pub audio_outs: u32,
}
impl Plugin {
    pub fn id(&self) -> String {
        format!("{}|{}|{}", self.format.id(), self.filename, self.label)
    }
    /// What the interface needs: paths and binary details stay in the engine.
    pub fn view(&self) -> serde_json::Value {
        // Many authors add an e-mail address: only the name is of use here.
        let maker = self.maker.split('<').next().unwrap_or("").trim();
        serde_json::json!({"id":self.id(),"format":self.format.id(),"name":self.name,
            "maker":maker,"category":self.category,
            "audio_ins":self.audio_ins,"audio_outs":self.audio_outs})
    }
    fn file(format: Format, path: &Path, category: &str) -> Self {
        let name = path
            .file_stem()
            .map(|n| n.to_string_lossy().into_owned())
            .unwrap_or_default();
        Self {
            format,
            build: native_build(),
            filename: path.to_string_lossy().into_owned(),
            label: name.clone(),
            unique: 0,
            name,
            maker: String::new(),
            category: category.into(),
            audio_ins: 2,
            audio_outs: 2,
        }
    }
}
/// Carla's `BinaryType` of this program.
fn native_build() -> i32 {
    match (cfg!(windows), cfg!(target_pointer_width = "64")) {
        (true, true) => 4,
        (true, false) => 3,
        (false, true) => 2,
        (false, false) => 1,
    }
}

/// Carla groups reverbs with delays and amplifiers with dynamics or
/// distortions: the name tells them apart, and places the unclassified ones.
fn category(carla: &str, name: &str) -> &'static str {
    let name = name.to_lowercase();
    let has = |words: &[&str]| words.iter().any(|w| name.contains(w));
    let word = |words: &[&str]| {
        name.split(|c: char| !c.is_alphanumeric())
            .any(|part| words.contains(&part))
    };
    let amp = || word(&["amp", "amplifier", "cab", "cabinet"]) || has(&["preamp", "guitar amp"]);
    match carla {
        "synth" => "instrument",
        "delay" if has(&["verb", "hall", "room", "plate", "ambience"]) => "reverb",
        "delay" => "delay",
        "eq" => "eq",
        "filter" if has(&["equal", " eq", "eq "]) => "eq",
        "filter" => "filter",
        "distortion" if amp() => "amp",
        "distortion" => "distortion",
        "dynamics" if amp() => "amp",
        "dynamics" => "dynamics",
        "modulator" => "modulation",
        "utility" => "utility",
        _ if has(&["verb"]) => "reverb",
        _ if has(&["delay", "echo"]) => "delay",
        _ if amp() || has(&["neural amp", "tonelib", "aida-x"]) => "amp",
        _ if has(&["distort", "overdrive", "fuzz", "saturat"]) => "distortion",
        _ if has(&["compress", "limiter", "gate", "expander", "maximi"]) => "dynamics",
        _ if has(&["equal", "param eq"]) || word(&["eq"]) => "eq",
        _ if has(&["chorus", "flang", "phaser", "tremolo", "vibrato"]) => "modulation",
        _ if has(&["pitch", "octave", "harmoni"]) => "pitch",
        _ if has(&["filter", "wah"]) => "filter",
        _ => "other",
    }
}

/// The library inside a VST3 bundle for Windows, 64 bit first.
fn windows_module(bundle: &Path) -> Option<PathBuf> {
    ["x86_64-win", "x86-win"].iter().find_map(|system| {
        let mut files: Vec<_> = fs::read_dir(bundle.join("Contents").join(system))
            .ok()?
            .filter_map(|e| e.ok().map(|e| e.path()))
            .filter(|path| path.is_file() && Format::Vst3.accepts(path))
            .collect();
        files.sort();
        files.into_iter().next()
    })
}

/// Files or bundles of `format` under `folder`.
fn find(format: Format, folder: &Path, depth: usize, found: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(folder) else {
        return;
    };
    let mut entries: Vec<_> = entries.filter_map(|e| e.ok().map(|e| e.path())).collect();
    entries.sort();
    for path in entries {
        if format.accepts(&path) {
            // Carla for Windows takes a VST3 file but refuses the bundle around it.
            if cfg!(windows) && format == Format::Vst3 && path.is_dir() {
                found.extend(windows_module(&path));
            } else {
                found.push(path);
            }
        } else if depth > 0 && path.is_dir() {
            find(format, &path, depth - 1, found);
        }
    }
}

/// Where the file or bundle called `name` is now, in Carla's search order.
pub fn installed_file(format: Format, name: &str) -> Option<String> {
    format.roots().iter().find_map(|root| {
        let mut found = vec![];
        find(format, root, FOLDER_DEPTH, &mut found);
        found
            .iter()
            .find(|path| path.file_name().is_some_and(|n| n == name))
            .map(|path| path.to_string_lossy().into_owned())
    })
}

/// Newest change and total size of a file or bundle.
fn stamp(path: &Path) -> (u64, u64) {
    fn visit(path: &Path, depth: usize, newest: &mut u64, size: &mut u64) {
        let Ok(data) = fs::metadata(path) else {
            return;
        };
        let changed = data
            .modified()
            .ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map_or(0, |t| t.as_millis() as u64);
        *newest = (*newest).max(changed);
        if data.is_file() {
            *size += data.len();
        } else if depth > 0
            && let Ok(entries) = fs::read_dir(path)
        {
            for entry in entries.flatten() {
                visit(&entry.path(), depth - 1, newest, size);
            }
        }
    }
    let (mut newest, mut size) = (0, 0);
    visit(path, 4, &mut newest, &mut size);
    (newest, size)
}

/// Runs Carla's discovery tool on one file, away from every other plug-in.
fn discover(tool: &Path, format: Format, path: &Path) -> Vec<Plugin> {
    let run = || -> Result<String> {
        let mut child = Command::new(tool)
            .arg(format.id())
            .arg(path)
            .env("LANG", "C")
            .env_remove("LD_PRELOAD")
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()?;
        let mut pipe = child.stdout.take().context("Uscita non disponibile")?;
        let reader = std::thread::spawn(move || {
            let mut bytes = vec![];
            let _ = pipe.read_to_end(&mut bytes);
            bytes
        });
        let deadline = Instant::now() + DISCOVERY_TIMEOUT;
        while child.try_wait()?.is_none() {
            if Instant::now() > deadline {
                child.kill()?;
                child.wait()?;
                break;
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        let bytes = reader.join().unwrap_or_default();
        Ok(String::from_utf8_lossy(&bytes).into_owned())
    };
    run().map_or_else(|_| vec![], |text| described(&text, format, path))
}
/// The plug-ins in the output of Carla's discovery tool.
fn described(text: &str, format: Format, path: &Path) -> Vec<Plugin> {
    let mut found = vec![];
    let mut current: Option<(Plugin, String)> = None;
    for line in text.lines() {
        let Some((key, value)) = line
            .trim()
            .strip_prefix("carla-discovery::")
            .and_then(|l| l.split_once("::"))
        else {
            continue;
        };
        if key == "init" {
            current = Some((Plugin::file(format, path, ""), String::new()));
            continue;
        }
        if key == "end" {
            if let Some((mut plugin, carla)) = current.take() {
                plugin.category = category(&carla, &plugin.name).into();
                found.push(plugin);
            }
            continue;
        }
        let Some((plugin, carla)) = &mut current else {
            continue;
        };
        match key {
            "build" => plugin.build = value.parse().unwrap_or(plugin.build),
            "name" if !value.is_empty() => plugin.name = value.into(),
            "label" if !value.is_empty() => plugin.label = value.into(),
            "maker" => plugin.maker = value.into(),
            "category" => *carla = value.into(),
            "uniqueId" => plugin.unique = value.parse().unwrap_or(0),
            "audio.ins" => plugin.audio_ins = value.parse().unwrap_or(0),
            "audio.outs" => plugin.audio_outs = value.parse().unwrap_or(0),
            _ => {}
        }
    }
    found
}

/// A REAPER script: `desc:` names it, and it must process audio.
fn script(path: &Path, roots: &[PathBuf]) -> Vec<Plugin> {
    let mut bytes = vec![];
    if fs::File::open(path)
        .and_then(|f| f.take(4 * 1024 * 1024).read_to_end(&mut bytes))
        .is_err()
    {
        return vec![];
    }
    let text = String::from_utf8_lossy(&bytes);
    let field = |key: &str| {
        text.lines()
            .take_while(|l| !l.starts_with('@'))
            .find_map(|l| l.trim().strip_prefix(key))
            .map(|v| v.trim().to_owned())
    };
    let Some(name) = field("desc:").filter(|n| !n.is_empty()) else {
        return vec![];
    };
    if !text
        .lines()
        .any(|l| l.starts_with("@sample") || l.starts_with("@block"))
    {
        return vec![];
    }
    let tags = field("tags:").unwrap_or_default().to_lowercase();
    let carla = [
        ("synthesis", "synth"),
        ("delay", "delay"),
        ("equalizer", "eq"),
        ("filter", "filter"),
        ("distortion", "distortion"),
        ("dynamics", "dynamics"),
        ("modulation", "modulator"),
        ("utility", "utility"),
    ]
    .into_iter()
    .find(|(tag, _)| tags.split_whitespace().any(|t| t == *tag))
    .map_or("", |(_, category)| category);
    let mut plugin = Plugin::file(Format::Jsfx, path, category(carla, &name));
    plugin.label = roots
        .iter()
        .find_map(|root| path.strip_prefix(root).ok())
        .map(|p| p.to_string_lossy().replace('\\', "/"))
        .unwrap_or(plugin.label);
    plugin.name = name;
    plugin.maker = field("author:").unwrap_or_default();
    vec![plugin]
}

fn describe(format: Format, path: &Path, tools: &[PathBuf], roots: &[PathBuf]) -> Vec<Plugin> {
    match format {
        Format::Internal => vec![],
        Format::Lv2 => super::lv2::bundle_plugins(path)
            .into_iter()
            .map(|p| Plugin {
                format,
                build: native_build(),
                filename: String::new(),
                unique: 0,
                category: p.category.unwrap_or_else(|| category("", &p.name)).into(),
                label: p.uri,
                name: p.name,
                maker: p.maker,
                audio_ins: p.audio_ins,
                audio_outs: p.audio_outs,
            })
            .collect(),
        Format::Sf2 | Format::Sfz => {
            let mut plugin = Plugin::file(format, path, "instrument");
            plugin.audio_ins = 0;
            vec![plugin]
        }
        Format::Jsfx => script(path, roots),
        // Without the tool a VST is known by its file: Carla reads the rest.
        Format::Vst2 | Format::Vst3 if tools.is_empty() => {
            let mut plugin = Plugin::file(format, path, "");
            plugin.category = category("", &plugin.name).into();
            vec![plugin]
        }
        _ => tools
            .iter()
            .map(|tool| discover(tool, format, path))
            .find(|found| !found.is_empty())
            .unwrap_or_default(),
    }
}

#[repr(C)]
struct NativeDescriptor {
    category: i32,
    hints: i32,
    supports: i32,
    audio_ins: u32,
    audio_outs: u32,
    midi_ins: u32,
    midi_outs: u32,
    param_ins: u32,
    param_outs: u32,
    name: *const c_char,
    label: *const c_char,
    maker: *const c_char,
    copyright: *const c_char,
    functions: [*const c_void; 22],
    cv_ins: u32,
    cv_outs: u32,
    port_functions: [*const c_void; 2],
    ui_width: u16,
    ui_height: u16,
}
/// The plug-ins built into Carla itself.
fn internal(library: &Path) -> Result<Vec<Plugin>> {
    const CATEGORIES: [&str; 10] = [
        "",
        "synth",
        "delay",
        "eq",
        "filter",
        "distortion",
        "dynamics",
        "modulator",
        "utility",
        "",
    ];
    let text = |pointer: *const c_char| {
        if pointer.is_null() {
            String::new()
        } else {
            unsafe { CStr::from_ptr(pointer) }
                .to_string_lossy()
                .into_owned()
        }
    };
    // SAFETY: Carla returns a static table of descriptors, laid out as in
    // CarlaNative.h of the bundled 2.5.8.
    unsafe {
        let library = libloading::Library::new(library)?;
        let list = library.get::<unsafe extern "C" fn(*mut u32) -> *const NativeDescriptor>(
            b"carla_get_native_plugins_data\0",
        )?;
        let mut count = 0;
        let first = list(&mut count);
        ensure!(!first.is_null() && count < 1024, "Elenco Carla non valido");
        Ok(std::slice::from_raw_parts(first, count as usize)
            .iter()
            .map(|d| {
                let name = text(d.name);
                let carla = CATEGORIES.get(d.category as usize).copied().unwrap_or("");
                Plugin {
                    format: Format::Internal,
                    build: native_build(),
                    filename: String::new(),
                    label: text(d.label),
                    unique: 0,
                    maker: text(d.maker),
                    category: category(carla, &name).into(),
                    audio_ins: d.audio_ins,
                    audio_outs: d.audio_outs,
                    name,
                }
            })
            .collect())
    }
}

#[derive(Default, Serialize, Deserialize)]
struct Cache {
    version: u32,
    /// Files with their change stamp and the plug-ins found, even none.
    files: BTreeMap<String, ((u64, u64), Vec<Plugin>)>,
}

/// Body of the search process: writes the plug-ins as JSON to `output`.
pub fn search(output: &Path, cache: &Path, runtime: Option<&Path>) -> Result<()> {
    let files = super::carla::runtime_files(runtime);
    let name = |tool: &str| {
        let extension = if cfg!(windows) { ".exe" } else { "" };
        files
            .binaries
            .join(format!("carla-discovery-{tool}{extension}"))
    };
    let tools: Vec<_> = [name("native"), name("win32")]
        .into_iter()
        .filter(|tool| tool.is_file())
        .collect();
    let known: Cache = fs::read(cache)
        .ok()
        .and_then(|bytes| serde_json::from_slice(&bytes).ok())
        .filter(|c: &Cache| c.version == CACHE_VERSION)
        .unwrap_or_default();
    let mut work = vec![];
    let mut seen = HashSet::new();
    for format in Format::FILES {
        for root in format.roots() {
            let mut found = vec![];
            find(format, &root, FOLDER_DEPTH, &mut found);
            work.extend(
                found
                    .into_iter()
                    .map(|path| (format, path))
                    .filter(|unit| seen.insert(unit.clone())),
            );
        }
    }
    let next = AtomicUsize::new(0);
    let results = Mutex::new(BTreeMap::new());
    // Few at a time: a performance may be playing.
    std::thread::scope(|scope| {
        for _ in 0..3 {
            scope.spawn(|| {
                while let Some((format, path)) = work.get(next.fetch_add(1, Ordering::Relaxed)) {
                    let key = format!("{}|{}", format.id(), path.display());
                    let stamp = stamp(path);
                    let found = match known.files.get(&key) {
                        Some((old, found)) if *old == stamp => found.clone(),
                        _ => describe(*format, path, &tools, &format.roots()),
                    };
                    results.lock().unwrap().insert(key, (stamp, found));
                }
            });
        }
    });
    let mut files_found = results.into_inner().unwrap();
    let mut plugins = internal(&files.library).unwrap_or_default();
    for (format, path) in &work {
        let key = format!("{}|{}", format.id(), path.display());
        plugins.extend(files_found[&key].1.iter().cloned());
    }
    // The first folder wins, like the search order of the hosts.
    let mut ids = HashSet::new();
    plugins.retain(|p| ids.insert(p.id()));
    plugins.sort_by_cached_key(|p| (p.name.to_lowercase(), p.format.id()));
    atomic_json(
        cache,
        &Cache {
            version: CACHE_VERSION,
            files: std::mem::take(&mut files_found),
        },
    )?;
    atomic_json(output, &plugins)
}

/// The last search, shared by the racks of every input.
static CATALOG: Mutex<Vec<Plugin>> = Mutex::new(Vec::new());
/// One search at a time.
static SEARCH: Mutex<()> = Mutex::new(());

/// Searches the plug-ins installed now. Slow the first time: not for the
/// engine thread.
pub fn refresh(paths: &Paths) -> Result<Vec<Plugin>> {
    let _one = SEARCH.lock().unwrap_or_else(|e| e.into_inner());
    let folder = tempfile::tempdir_in(&paths.runtime)?;
    let output = folder.path().join("plugins.json");
    let mut command = Command::new(crate::processes::own_executable()?);
    command
        .arg("--carla-plugins")
        .arg(&output)
        .arg("--root")
        .arg(paths.kit.join("state/plugin-cache.json"));
    #[cfg(not(target_os = "linux"))]
    command
        .arg("--carla-runtime")
        .arg(paths.resources.join("carla"));
    let mut process = crate::processes::OwnedProcess::spawn(
        &mut command,
        "Ricerca plug-in",
        &paths.kit.join("log/plugins.log"),
    )?;
    let deadline = Instant::now() + SEARCH_TIMEOUT;
    while process.alive() {
        ensure!(Instant::now() < deadline, "Ricerca dei plugin scaduta");
        std::thread::sleep(Duration::from_millis(20));
    }
    let plugins: Vec<Plugin> = serde_json::from_slice(
        &fs::read(&output).context("Ricerca dei plugin non riuscita: consulta plugins.log")?,
    )?;
    *CATALOG.lock().unwrap_or_else(|e| e.into_inner()) = plugins.clone();
    Ok(plugins)
}

/// The plug-in a client chose from the list: clients never choose paths.
pub fn resolve(id: &str) -> Result<Plugin> {
    CATALOG
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .iter()
        .find(|p| p.id() == id)
        .cloned()
        .context("Plugin non presente nell’elenco: riapri la finestra")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_every_plugin_of_a_discovered_file() {
        let text = "DPF warning: noise\n\ncarla-discovery::init::-----------\n\
            carla-discovery::build::2\ncarla-discovery::category::delay\n\
            carla-discovery::name::Big Hall\ncarla-discovery::label::hall\n\
            carla-discovery::uniqueId::-8147003\ncarla-discovery::audio.ins::1\n\
            carla-discovery::audio.outs::2\ncarla-discovery::end::------------\n\
            carla-discovery::init::-----------\ncarla-discovery::name::\n\
            carla-discovery::end::------------\ncarla-discovery::init::---\n";
        let found = described(text, Format::Ladspa, Path::new("/lib/verbs.so"));
        assert_eq!(found.len(), 2, "an interrupted description is dropped");
        assert_eq!(
            (found[0].name.as_str(), found[0].unique, found[0].audio_ins),
            ("Big Hall", -8147003, 1)
        );
        assert_eq!(found[0].category, "reverb");
        assert_eq!(found[1].name, "verbs");
        assert_ne!(found[0].id(), found[1].id());
    }
    #[test]
    fn scripts_need_a_name_and_audio() {
        let root = tempfile::tempdir().unwrap();
        let folder = root.path().join("filters");
        fs::create_dir(&folder).unwrap();
        let path = folder.join("lowpass");
        let roots = [root.path().to_owned()];
        fs::write(
            &path,
            "desc: Low Pass\ntags: processing filter\n@sample\nspl0=0;\n",
        )
        .unwrap();
        let found = script(&path, &roots);
        assert_eq!(found[0].label, "filters/lowpass");
        assert_eq!((found[0].name.as_str()), "Low Pass");
        assert_eq!(found[0].category, "filter");
        fs::write(&path, "readme\n").unwrap();
        assert!(script(&path, &roots).is_empty());
    }
    #[test]
    fn bundles_are_found_once_and_not_entered() {
        let root = tempfile::tempdir().unwrap();
        let bundle = root.path().join("maker/amp.vst3");
        fs::create_dir_all(bundle.join("Contents/x86_64-linux/inner.vst3")).unwrap();
        let library = bundle.join("Contents/x86_64-win/amp.vst3");
        fs::create_dir_all(library.parent().unwrap()).unwrap();
        fs::write(&library, "").unwrap();
        let mut found = vec![];
        find(Format::Vst3, root.path(), FOLDER_DEPTH, &mut found);
        assert_eq!(found, [if cfg!(windows) { library } else { bundle }]);
    }
    #[test]
    fn windows_bundles_offer_their_library() {
        let root = tempfile::tempdir().unwrap();
        let bundle = root.path().join("amp.vst3");
        let library = |system: &str| bundle.join("Contents").join(system).join("other.vst3");
        assert_eq!(windows_module(&bundle), None);
        for system in ["x86-win", "x86_64-win"] {
            fs::create_dir_all(library(system).parent().unwrap()).unwrap();
            fs::write(library(system), "").unwrap();
            fs::write(library(system).with_extension("ico"), "").unwrap();
            assert_eq!(windows_module(&bundle), Some(library(system)));
        }
    }
}
