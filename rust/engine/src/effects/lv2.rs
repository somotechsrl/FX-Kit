//! LV2 metadata the Carla standalone API does not expose: the file
//! properties a plug-in declares (`patch:writable` with `rdfs:range
//! atom:Path`), such as the model of Neural Amp Modeler.
//!
//! The plug-in bundles' Turtle files are read directly, the same way on
//! Linux and Windows, from the LV2 folders Carla searches by default.
use anyhow::Result;
use oxrdf::{NamedOrBlankNode, Term, Triple};
use oxttl::TurtleParser;
use std::{
    collections::HashMap,
    fs,
    path::{Path, PathBuf},
};

const RDF_TYPE: &str = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type";
const LV2_PLUGIN: &str = "http://lv2plug.in/ns/lv2core#Plugin";
const LV2_CORE: &str = "http://lv2plug.in/ns/lv2core#";
const LV2_PORT: &str = "http://lv2plug.in/ns/lv2core#port";
const DOAP_NAME: &str = "http://usefulinc.com/ns/doap#name";
const DOAP_MAINTAINER: &str = "http://usefulinc.com/ns/doap#maintainer";
const DOAP_DEVELOPER: &str = "http://usefulinc.com/ns/doap#developer";
const FOAF_NAME: &str = "http://xmlns.com/foaf/0.1/name";
const RDFS_SEE_ALSO: &str = "http://www.w3.org/2000/01/rdf-schema#seeAlso";
const PATCH_WRITABLE: &str = "http://lv2plug.in/ns/ext/patch#writable";
const RDFS_RANGE: &str = "http://www.w3.org/2000/01/rdf-schema#range";
const RDFS_LABEL: &str = "http://www.w3.org/2000/01/rdf-schema#label";
const ATOM_PATH: &str = "http://lv2plug.in/ns/ext/atom#Path";
const MOD_FILE_TYPES: &str = "http://moddevices.com/ns/mod#fileTypes";
/// Relative IRIs in a bundle resolve against this base, so that file
/// references map back to paths inside the bundle folder.
const BUNDLE_BASE: &str = "file:///lv2-bundle/";

/// A plug-in property holding a file path.
#[derive(Clone, Debug, PartialEq)]
pub struct FileProperty {
    pub uri: String,
    pub label: String,
    /// Lower-case extensions without the dot; empty means any file.
    pub extensions: Vec<String>,
}

/// The Turtle files that describe one plug-in.
#[derive(Clone, Debug)]
struct Description {
    files: Vec<PathBuf>,
}

pub struct Catalog {
    roots: Vec<PathBuf>,
    /// Plug-in URI to description, built on first use.
    index: Option<HashMap<String, Description>>,
    cache: HashMap<String, Vec<FileProperty>>,
}

impl Catalog {
    pub fn open() -> Self {
        Self::with_roots(search_path())
    }

    pub fn with_roots(roots: Vec<PathBuf>) -> Self {
        Self {
            roots,
            index: None,
            cache: HashMap::new(),
        }
    }

    /// The file properties of the LV2 plug-in `uri`, cached per plug-in.
    pub fn file_properties(&mut self, uri: &str) -> Result<Vec<FileProperty>> {
        if let Some(found) = self.cache.get(uri) {
            return Ok(found.clone());
        }
        // A plug-in installed after the first lookup appears on a rescan.
        if self
            .index
            .as_ref()
            .is_none_or(|index| !index.contains_key(uri))
        {
            self.index = Some(index(&self.roots));
        }
        let found = match self.index.as_ref().and_then(|index| index.get(uri)) {
            Some(description) => file_properties(&triples(&description.files), uri),
            None => vec![],
        };
        self.cache.insert(uri.into(), found.clone());
        Ok(found)
    }
}

/// The folders Carla and lilv search when `LV2_PATH` is not set.
pub fn search_path() -> Vec<PathBuf> {
    if let Some(value) = std::env::var_os("LV2_PATH").filter(|v| !v.is_empty()) {
        return std::env::split_paths(&value).collect();
    }
    let mut roots = vec![];
    #[cfg(windows)]
    {
        for (variable, folder) in [("APPDATA", "LV2"), ("COMMONPROGRAMFILES", "LV2")] {
            if let Some(base) = std::env::var_os(variable) {
                roots.push(PathBuf::from(base).join(folder));
            }
        }
    }
    #[cfg(target_os = "macos")]
    {
        if let Some(home) = std::env::var_os("HOME") {
            roots.push(PathBuf::from(home).join("Library/Audio/Plug-Ins/LV2"));
        }
        roots.push("/Library/Audio/Plug-Ins/LV2".into());
    }
    #[cfg(target_os = "linux")]
    {
        if let Some(home) = std::env::var_os("HOME") {
            roots.push(PathBuf::from(home).join(".lv2"));
        }
        roots.push("/usr/local/lib/lv2".into());
        roots.push("/usr/lib/lv2".into());
        #[cfg(target_arch = "x86_64")]
        roots.push("/usr/lib/x86_64-linux-gnu/lv2".into());
    }
    roots
}

fn parse(file: &Path) -> Vec<Triple> {
    let Ok(data) = fs::read(file) else {
        return vec![];
    };
    // Every file of a bundle sits in the bundle folder: one base fits all.
    let Ok(parser) = TurtleParser::new()
        .lenient()
        .with_base_iri(format!("{BUNDLE_BASE}bundle.ttl"))
    else {
        return vec![];
    };
    // A malformed statement is skipped; the rest of the file stays usable.
    parser.for_slice(&data).filter_map(Result::ok).collect()
}

fn triples(files: &[PathBuf]) -> Vec<Triple> {
    files.iter().flat_map(|file| parse(file)).collect()
}

/// The bundle file an IRI such as `<plugin.ttl>` refers to.
fn bundle_file(bundle: &Path, iri: &str) -> Option<PathBuf> {
    let relative = iri.strip_prefix(BUNDLE_BASE)?;
    let relative = super::plugin_files::decode(relative).ok()?;
    let path = Path::new(&relative);
    path.components()
        .all(|part| matches!(part, std::path::Component::Normal(_)))
        .then(|| bundle.join(path))
}

/// Every plug-in of every bundle under `roots`, by URI. The first root
/// declaring a plug-in wins, like the search order of the hosts.
fn index(roots: &[PathBuf]) -> HashMap<String, Description> {
    let mut found: HashMap<String, Description> = HashMap::new();
    for root in roots {
        let Ok(entries) = fs::read_dir(root) else {
            continue;
        };
        let mut bundles: Vec<_> = entries.filter_map(|e| e.ok().map(|e| e.path())).collect();
        bundles.sort();
        for bundle in bundles {
            for (plugin, description) in index_bundle(&bundle) {
                found.entry(plugin).or_insert(description);
            }
        }
    }
    found
}

/// The plug-ins one bundle declares, with the files describing each.
fn index_bundle(bundle: &Path) -> HashMap<String, Description> {
    let mut found = HashMap::new();
    let manifest = bundle.join("manifest.ttl");
    if !manifest.is_file() {
        return found;
    }
    let statements = parse(&manifest);
    let plugins = statements
        .iter()
        .filter(|t| t.predicate.as_str() == RDF_TYPE && named(&t.object) == Some(LV2_PLUGIN))
        .filter_map(|t| subject(&t.subject).map(str::to_owned));
    for plugin in plugins {
        let mut files = vec![manifest.clone()];
        for statement in &statements {
            if subject(&statement.subject) == Some(plugin.as_str())
                && statement.predicate.as_str() == RDFS_SEE_ALSO
                && let Some(file) =
                    named(&statement.object).and_then(|iri| bundle_file(bundle, iri))
                && !files.contains(&file)
            {
                files.push(file);
            }
        }
        found.insert(plugin, Description { files });
    }
    found
}

/// The LV2 plug-ins of this computer, to check a URI or find it by name.
pub struct Installed {
    index: HashMap<String, Description>,
    /// Plug-in name to URIs, read only when a URI is missing.
    names: std::cell::OnceCell<HashMap<String, Vec<String>>>,
}
pub fn installed(roots: &[PathBuf]) -> Installed {
    Installed {
        index: index(roots),
        names: std::cell::OnceCell::new(),
    }
}
impl Installed {
    pub fn has(&self, uri: &str) -> bool {
        self.index.contains_key(uri)
    }
    /// The URI of the only plug-in called `name`.
    pub fn named(&self, name: &str) -> Option<String> {
        let names = self.names.get_or_init(|| {
            let mut names: HashMap<String, Vec<String>> = HashMap::new();
            for (uri, description) in &self.index {
                let statements = triples(&description.files);
                if let Some(name) = object(&statements, uri, DOAP_NAME).and_then(literal) {
                    names.entry(name.into()).or_default().push(uri.clone());
                }
            }
            names
        });
        match names.get(name)?.as_slice() {
            [uri] => Some(uri.clone()),
            _ => None,
        }
    }
}

/// A plug-in as its bundle describes it.
pub struct Listed {
    pub uri: String,
    pub name: String,
    pub maker: String,
    /// None when the bundle gives no class.
    pub category: Option<&'static str>,
    pub audio_ins: u32,
    pub audio_outs: u32,
}

fn class_category(class: &str) -> Option<&'static str> {
    Some(match class.strip_prefix(LV2_CORE)? {
        "AmplifierPlugin" | "SimulatorPlugin" => "amp",
        "DistortionPlugin" | "WaveshaperPlugin" => "distortion",
        "EQPlugin" | "ParaEQPlugin" | "MultiEQPlugin" => "eq",
        "DynamicsPlugin" | "CompressorPlugin" | "LimiterPlugin" | "GatePlugin"
        | "ExpanderPlugin" | "EnvelopePlugin" => "dynamics",
        "ReverbPlugin" => "reverb",
        "DelayPlugin" => "delay",
        "ModulatorPlugin" | "ChorusPlugin" | "FlangerPlugin" | "PhaserPlugin" => "modulation",
        "FilterPlugin" | "AllpassPlugin" | "BandpassPlugin" | "CombPlugin" | "HighpassPlugin"
        | "LowpassPlugin" => "filter",
        "PitchPlugin" | "SpectralPlugin" => "pitch",
        "InstrumentPlugin" | "GeneratorPlugin" | "OscillatorPlugin" | "ConstantPlugin" => {
            "instrument"
        }
        "UtilityPlugin" | "AnalyserPlugin" | "ConverterPlugin" | "FunctionPlugin"
        | "MixerPlugin" | "SpatialPlugin" | "MIDIPlugin" => "utility",
        _ => return None,
    })
}

/// Every plug-in declared by `bundle`.
pub fn bundle_plugins(bundle: &Path) -> Vec<Listed> {
    let mut plugins: Vec<_> = index_bundle(bundle).into_iter().collect();
    plugins.sort_by(|a, b| a.0.cmp(&b.0));
    let mut parsed: HashMap<PathBuf, Vec<Triple>> = HashMap::new();
    for file in plugins.iter().flat_map(|(_, d)| &d.files) {
        if !parsed.contains_key(file) {
            parsed.insert(file.clone(), parse(file));
        }
    }
    let mut nodes: HashMap<&NamedOrBlankNode, Vec<&Triple>> = HashMap::new();
    for triple in parsed.values().flatten() {
        nodes.entry(&triple.subject).or_default().push(triple);
    }
    let of = |node: &NamedOrBlankNode| nodes.get(node).map_or(&[][..], Vec::as_slice);
    let node = |term: &Term| match term {
        Term::NamedNode(n) => Some(NamedOrBlankNode::from(n.clone())),
        Term::BlankNode(n) => Some(NamedOrBlankNode::from(n.clone())),
        _ => None,
    };
    plugins
        .into_iter()
        .filter_map(|(uri, _)| {
            let own = of(&oxrdf::NamedNode::new(&uri).ok()?.into()).to_vec();
            let all = |predicate: &str| {
                own.iter()
                    .filter(|t| t.predicate.as_str() == predicate)
                    .map(|t| &t.object)
                    .collect::<Vec<_>>()
            };
            let name = all(DOAP_NAME)
                .into_iter()
                .find_map(literal)
                .unwrap_or(&uri)
                .to_owned();
            let maker = [DOAP_MAINTAINER, DOAP_DEVELOPER]
                .iter()
                .flat_map(|predicate| all(predicate))
                .filter_map(node)
                .find_map(|person| {
                    of(&person)
                        .iter()
                        .find(|t| t.predicate.as_str() == FOAF_NAME)
                        .and_then(|t| literal(&t.object))
                        .map(str::to_owned)
                })
                .unwrap_or_default();
            let (mut audio_ins, mut audio_outs) = (0, 0);
            let mut ports: Vec<_> = all(LV2_PORT).into_iter().filter_map(node).collect();
            ports.sort_by_cached_key(ToString::to_string);
            ports.dedup();
            for port in ports {
                let is = |class: &str| {
                    of(&port).iter().any(|t| {
                        t.predicate.as_str() == RDF_TYPE
                            && named(&t.object).and_then(|c| c.strip_prefix(LV2_CORE))
                                == Some(class)
                    })
                };
                if is("AudioPort") {
                    audio_ins += u32::from(is("InputPort"));
                    audio_outs += u32::from(is("OutputPort"));
                }
            }
            Some(Listed {
                category: all(RDF_TYPE)
                    .into_iter()
                    .filter_map(named)
                    .find_map(class_category),
                uri,
                name,
                maker,
                audio_ins,
                audio_outs,
            })
        })
        .collect()
}

fn subject(node: &NamedOrBlankNode) -> Option<&str> {
    match node {
        NamedOrBlankNode::NamedNode(node) => Some(node.as_str()),
        NamedOrBlankNode::BlankNode(_) => None,
    }
}

fn named(term: &Term) -> Option<&str> {
    match term {
        Term::NamedNode(node) => Some(node.as_str()),
        _ => None,
    }
}

fn literal(term: &Term) -> Option<&str> {
    match term {
        Term::Literal(literal) => Some(literal.value()),
        _ => None,
    }
}

fn object<'a>(statements: &'a [Triple], node: &str, predicate: &str) -> Option<&'a Term> {
    statements
        .iter()
        .find(|t| subject(&t.subject) == Some(node) && t.predicate.as_str() == predicate)
        .map(|t| &t.object)
}

/// The path properties `plugin` declares writable, in declaration order.
fn file_properties(statements: &[Triple], plugin: &str) -> Vec<FileProperty> {
    let mut result: Vec<FileProperty> = vec![];
    for statement in statements {
        if subject(&statement.subject) != Some(plugin)
            || statement.predicate.as_str() != PATCH_WRITABLE
        {
            continue;
        }
        let Some(property) = named(&statement.object) else {
            continue;
        };
        if result.iter().any(|p| p.uri == property)
            || object(statements, property, RDFS_RANGE).and_then(named) != Some(ATOM_PATH)
        {
            continue;
        }
        result.push(FileProperty {
            uri: property.into(),
            label: object(statements, property, RDFS_LABEL)
                .and_then(literal)
                .unwrap_or("File")
                .into(),
            extensions: object(statements, property, MOD_FILE_TYPES)
                .and_then(literal)
                .unwrap_or_default()
                .split(',')
                .map(|e| e.trim().trim_start_matches('.').to_ascii_lowercase())
                .filter(|e| !e.is_empty())
                .collect(),
        });
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    const PLUGIN: &str = "http://example.org/amp";

    fn bundle(root: &Path, name: &str, manifest: &str, data: &str) {
        let bundle = root.join(name);
        fs::create_dir_all(&bundle).unwrap();
        fs::write(bundle.join("manifest.ttl"), manifest).unwrap();
        fs::write(bundle.join("amp data.ttl"), data).unwrap();
    }

    #[test]
    fn reads_the_path_property_from_see_also_files() {
        let root = tempfile::tempdir().unwrap();
        bundle(
            root.path(),
            "amp.lv2",
            "@prefix lv2: <http://lv2plug.in/ns/lv2core#>. @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#>.
             <http://example.org/amp> a lv2:Plugin; lv2:binary <amp.so>; rdfs:seeAlso <amp%20data.ttl> .",
            r#"@prefix atom: <http://lv2plug.in/ns/ext/atom#>. @prefix lv2: <http://lv2plug.in/ns/lv2core#>.
               @prefix patch: <http://lv2plug.in/ns/ext/patch#>. @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#>.
               @prefix mod: <http://moddevices.com/ns/mod#>.
               <#gain> a lv2:Parameter; rdfs:label "Gain"; rdfs:range atom:Float.
               <http://example.org/amp#model> a lv2:Parameter; mod:fileTypes "nam, .JSON";
                 rdfs:label "Neural Model"; rdfs:range atom:Path.
               <http://example.org/amp> a lv2:Plugin;
                 patch:writable <#gain>, <http://example.org/amp#model>;
                 lv2:port [ a lv2:InputPort; lv2:index 0 ] ."#,
        );
        let mut catalog =
            Catalog::with_roots(vec![root.path().into(), root.path().join("missing")]);
        assert_eq!(
            catalog.file_properties(PLUGIN).unwrap(),
            vec![FileProperty {
                uri: "http://example.org/amp#model".into(),
                label: "Neural Model".into(),
                extensions: vec!["nam".into(), "json".into()],
            }]
        );
        assert!(
            catalog
                .file_properties("http://example.org/other")
                .unwrap()
                .is_empty()
        );
    }

    #[test]
    fn ignores_files_outside_the_bundle_and_broken_statements() {
        let root = tempfile::tempdir().unwrap();
        bundle(
            root.path(),
            "amp.lv2",
            "<http://example.org/amp> a <http://lv2plug.in/ns/lv2core#Plugin>;
               <http://www.w3.org/2000/01/rdf-schema#seeAlso> <../escape.ttl>, <amp%20data.ttl> .",
            "this is not turtle .
             <http://example.org/amp> <http://lv2plug.in/ns/ext/patch#writable> <http://example.org/amp#ir> .
             <http://example.org/amp#ir> <http://www.w3.org/2000/01/rdf-schema#range> <http://lv2plug.in/ns/ext/atom#Path> .",
        );
        fs::write(
            root.path().join("escape.ttl"),
            "<http://example.org/amp> <http://lv2plug.in/ns/ext/patch#writable> <http://example.org/amp#bad> .",
        )
        .unwrap();
        let mut catalog = Catalog::with_roots(vec![root.path().into()]);
        let found = catalog.file_properties(PLUGIN).unwrap();
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].uri, "http://example.org/amp#ir");
        assert_eq!(found[0].label, "File");
        assert!(found[0].extensions.is_empty());
    }
}
