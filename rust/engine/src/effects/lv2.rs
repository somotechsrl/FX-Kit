//! LV2 metadata the Carla standalone API does not expose: the file
//! properties a plug-in declares (`patch:writable` with `rdfs:range
//! atom:Path`), such as the model of Neural Amp Modeler.
//!
//! The system lilv library is loaded on first use; without it, plug-ins
//! simply show no file parameter.
use anyhow::{Context, Result};
use libloading::Library;
use std::{
    collections::HashMap,
    ffi::{CStr, CString, c_char, c_void},
};

const PATCH_WRITABLE: &str = "http://lv2plug.in/ns/ext/patch#writable";
const RDFS_RANGE: &str = "http://www.w3.org/2000/01/rdf-schema#range";
const RDFS_LABEL: &str = "http://www.w3.org/2000/01/rdf-schema#label";
const ATOM_PATH: &str = "http://lv2plug.in/ns/ext/atom#Path";
const MOD_FILE_TYPES: &str = "http://moddevices.com/ns/mod#fileTypes";

/// A plug-in property holding a file path.
#[derive(Clone, Debug)]
pub struct FileProperty {
    pub uri: String,
    pub label: String,
    /// Lower-case extensions without the dot; empty means any file.
    pub extensions: Vec<String>,
}

type Node = *mut c_void;
macro_rules! lilv {($this:expr,$name:literal,$signature:ty $(,$argument:expr)* $(,)?)=>{{let function=unsafe{$this.library.get::<$signature>(concat!($name,"\0").as_bytes())?};unsafe{function($($argument),*)}}};}

pub struct Catalog {
    library: Library,
    world: *mut c_void,
    cache: HashMap<String, Vec<FileProperty>>,
}

impl Catalog {
    pub fn open() -> Result<Self> {
        let library = unsafe { Library::new("liblilv-0.so.0") }
            .context("Libreria lilv non disponibile")?;
        let mut this = Self {
            library,
            world: std::ptr::null_mut(),
            cache: HashMap::new(),
        };
        this.world = lilv!(this, "lilv_world_new", unsafe extern "C" fn() -> *mut c_void);
        anyhow::ensure!(!this.world.is_null(), "Catalogo LV2 non disponibile");
        lilv!(this, "lilv_world_load_all", unsafe extern "C" fn(*mut c_void), this.world);
        Ok(this)
    }

    /// The file properties of the LV2 plug-in `uri`, cached per plug-in.
    pub fn file_properties(&mut self, uri: &str) -> Result<Vec<FileProperty>> {
        if let Some(found) = self.cache.get(uri) {
            return Ok(found.clone());
        }
        let found = self.read(uri)?;
        self.cache.insert(uri.into(), found.clone());
        Ok(found)
    }

    fn uri(&self, value: &str) -> Result<Node> {
        let value = CString::new(value)?;
        let node = lilv!(
            self,
            "lilv_new_uri",
            unsafe extern "C" fn(*mut c_void, *const c_char) -> Node,
            self.world,
            value.as_ptr()
        );
        anyhow::ensure!(!node.is_null(), "URI LV2 non valido");
        Ok(node)
    }

    fn free(&self, node: Node) -> Result<()> {
        if !node.is_null() {
            lilv!(self, "lilv_node_free", unsafe extern "C" fn(Node), node);
        }
        Ok(())
    }

    fn string(&self, node: Node) -> Result<Option<String>> {
        if node.is_null() {
            return Ok(None);
        }
        let text = lilv!(
            self,
            "lilv_node_as_string",
            unsafe extern "C" fn(Node) -> *const c_char,
            node
        );
        Ok((!text.is_null()).then(|| unsafe { CStr::from_ptr(text) }.to_string_lossy().into_owned()))
    }

    /// The first object of (subject, predicate), owned by the caller.
    fn get(&self, subject: Node, predicate: Node) -> Result<Node> {
        Ok(lilv!(
            self,
            "lilv_world_get",
            unsafe extern "C" fn(*mut c_void, Node, Node, Node) -> Node,
            self.world,
            subject,
            predicate,
            std::ptr::null_mut()
        ))
    }

    fn read(&self, uri: &str) -> Result<Vec<FileProperty>> {
        let plugins = lilv!(
            self,
            "lilv_world_get_all_plugins",
            unsafe extern "C" fn(*mut c_void) -> *mut c_void,
            self.world
        );
        let subject = self.uri(uri)?;
        let plugin = lilv!(
            self,
            "lilv_plugins_get_by_uri",
            unsafe extern "C" fn(*mut c_void, Node) -> *mut c_void,
            plugins,
            subject
        );
        self.free(subject)?;
        if plugin.is_null() {
            return Ok(vec![]);
        }
        let [writable, range, label, types] =
            [PATCH_WRITABLE, RDFS_RANGE, RDFS_LABEL, MOD_FILE_TYPES].map(|u| self.uri(u));
        let (writable, range, label, types) = (writable?, range?, label?, types?);
        let mut result = vec![];
        let nodes = lilv!(
            self,
            "lilv_plugin_get_value",
            unsafe extern "C" fn(*mut c_void, Node) -> *mut c_void,
            plugin,
            writable
        );
        if !nodes.is_null() {
            let mut iter = lilv!(
                self,
                "lilv_nodes_begin",
                unsafe extern "C" fn(*mut c_void) -> *mut c_void,
                nodes
            );
            while !lilv!(
                self,
                "lilv_nodes_is_end",
                unsafe extern "C" fn(*mut c_void, *mut c_void) -> bool,
                nodes,
                iter
            ) {
                let property = lilv!(
                    self,
                    "lilv_nodes_get",
                    unsafe extern "C" fn(*mut c_void, *mut c_void) -> Node,
                    nodes,
                    iter
                );
                let kind = self.get(property, range)?;
                let is_path = self.string(kind)?.as_deref() == Some(ATOM_PATH);
                self.free(kind)?;
                if is_path && let Some(id) = self.string(property)? {
                    let name = self.get(property, label)?;
                    let extensions = self.get(property, types)?;
                    result.push(FileProperty {
                        label: self.string(name)?.unwrap_or_else(|| "File".into()),
                        extensions: self
                            .string(extensions)?
                            .unwrap_or_default()
                            .split(',')
                            .map(|e| e.trim().trim_start_matches('.').to_ascii_lowercase())
                            .filter(|e| !e.is_empty())
                            .collect(),
                        uri: id,
                    });
                    self.free(name)?;
                    self.free(extensions)?;
                }
                iter = lilv!(
                    self,
                    "lilv_nodes_next",
                    unsafe extern "C" fn(*mut c_void, *mut c_void) -> *mut c_void,
                    nodes,
                    iter
                );
            }
            lilv!(self, "lilv_nodes_free", unsafe extern "C" fn(*mut c_void), nodes);
        }
        for node in [writable, range, label, types] {
            self.free(node)?;
        }
        Ok(result)
    }
}

impl Drop for Catalog {
    fn drop(&mut self) {
        if !self.world.is_null()
            && let Ok(free) = unsafe {
                self.library
                    .get::<unsafe extern "C" fn(*mut c_void)>(b"lilv_world_free\0")
            }
        {
            unsafe { free(self.world) };
        }
    }
}
