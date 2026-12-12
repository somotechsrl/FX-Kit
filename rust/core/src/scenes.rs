//! Compatible scene files and archives; typed metadata, atomic writes and recovery.
//! This module writes only below an explicitly supplied scene store.
use crate::api::{DrumSettings, SceneEntry};
use anyhow::{Context as _, Result, bail, ensure};
use quick_xml::{Reader, Writer, events::Event};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{
    collections::{BTreeMap, BTreeSet},
    fs::{self, File},
    io::{Read, Write},
    path::{Path, PathBuf},
};
const MAX_ARCHIVE_BYTES: u64 = 2 * 1024 * 1024 * 1024;
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Settings {
    pub version: u32,
    pub instances: u16,
    pub drums: DrumSettings,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub effects: Option<Value>,
    #[serde(flatten)]
    pub additional: BTreeMap<String, Value>,
}
#[derive(Debug, Serialize, Deserialize)]
struct Index {
    version: u32,
    entries: Vec<SceneEntry>,
}
#[derive(Debug, Serialize, Deserialize)]
struct Manifest {
    format: String,
    version: u32,
    name: String,
}
pub fn atomic_json(path: &Path, value: &impl Serialize) -> Result<()> {
    let mut data = serde_json::to_vec_pretty(value)?;
    data.push(b'\n');
    atomic_write(path, &data)
}
pub fn atomic_write(path: &Path, data: &[u8]) -> Result<()> {
    let parent = path.parent().context("No parent directory")?;
    fs::create_dir_all(parent)?;
    let mut staged = tempfile::NamedTempFile::new_in(parent)?;
    staged.write_all(data)?;
    staged.as_file().sync_all()?;
    staged.persist(path)?;
    #[cfg(unix)]
    File::open(parent)?.sync_all()?;
    Ok(())
}
pub fn archive_filename(name: &str) -> String {
    let s: String = name
        .chars()
        .map(|c| {
            if c < ' ' || "<>:\"/\\|?*".contains(c) {
                '-'
            } else {
                c
            }
        })
        .collect();
    let name: String = s.trim_matches([' ', '.']).chars().take(120).collect();
    format!(
        "{}.fxloop",
        if name.is_empty() {
            "master-loop"
        } else {
            &name
        }
    )
}
fn validate_name(name: &str) -> Result<&str> {
    let s = name.trim();
    ensure!(
        !s.is_empty() && s.chars().count() <= 128,
        "Invalid scene name"
    );
    Ok(s)
}
fn session_paths(path: &Path, relocate: Option<&Path>) -> Result<(Vec<PathBuf>, Vec<u8>)> {
    let bytes = fs::read(path)?;
    ensure!(bytes.len() <= 16 * 1024 * 1024, "Session file too large");
    let mut reader = Reader::from_reader(bytes.as_slice());
    let mut writer = Writer::new(Vec::new());
    let mut loops = 0;
    let mut audio = Vec::new();
    let mut depth = 0usize;
    loop {
        let event = reader.read_event()?;
        match &event {
            Event::Start(_) => depth += 1,
            Event::End(_) => {
                depth = depth
                    .checked_sub(1)
                    .context("Unmatched session closing element")?;
            }
            Event::Eof => ensure!(depth == 0, "Truncated session XML"),
            _ => {}
        }
        match event {
            Event::Start(ref event) | Event::Empty(ref event)
                if event.name().as_ref() == b"Looper" =>
            {
                loops += 1;
                let mut element = event.to_owned();
                element.clear_attributes();
                for a in event.attributes() {
                    let a = a?;
                    if a.key.as_ref() == b"loop_audio" {
                        let text = a.decode_and_unescape_value(reader.decoder())?;
                        if text.is_empty() {
                            element.push_attribute(("loop_audio", ""));
                            continue;
                        }
                        let source = Path::new(text.as_ref());
                        let source = if source.is_absolute() {
                            source.to_owned()
                        } else {
                            path.parent().context("Session has no parent")?.join(source)
                        };
                        ensure!(
                            source.is_file() && source.metadata()?.len() > 0,
                            "Missing scene audio: {}",
                            source.display()
                        );
                        audio.push(source.clone());
                        let value = relocate
                            .map(|dir| dir.join(source.file_name().unwrap()))
                            .unwrap_or(source);
                        let value = value.to_str().context("Non-UTF8 audio path")?;
                        element.push_attribute(("loop_audio", value));
                    } else {
                        element.push_attribute(a);
                    }
                }
                // Reader position points immediately after the tag: retain Empty versus Start.
                let end = reader.buffer_position() as usize;
                let empty = bytes.get(end.saturating_sub(2)..end) == Some(b"/>");
                writer.write_event(if empty {
                    Event::Empty(element)
                } else {
                    Event::Start(element)
                })?;
            }
            Event::DocType(_) => bail!("DOCTYPE is not accepted in scene sessions"),
            Event::Eof => break,
            event => writer.write_event(event.into_owned())?,
        }
    }
    ensure!(loops > 0, "SooperLooper session contains no loop");
    Ok((audio, writer.into_inner()))
}
pub fn session_audio(path: &Path) -> Result<Vec<PathBuf>> {
    Ok(session_paths(path, None)?.0)
}
fn rewrite_session(path: &Path, destination: &Path) -> Result<()> {
    let (_, bytes) = session_paths(path, Some(destination))?;
    fs::write(path, bytes)?;
    Ok(())
}
fn copy_flat(source: &Path, target: &Path) -> Result<()> {
    fs::create_dir_all(target)?;
    for entry in fs::read_dir(source)? {
        let entry = entry?;
        let kind = entry.file_type()?;
        ensure!(kind.is_file(), "Scene contains a symlink or directory");
        fs::copy(entry.path(), target.join(entry.file_name()))?;
    }
    Ok(())
}
pub struct SceneStore {
    pub root: PathBuf,
}
impl SceneStore {
    pub fn new(kit_root: &Path) -> Result<Self> {
        let root = kit_root.join("state/performances");
        fs::create_dir_all(&root)?;
        Ok(Self { root })
    }
    fn lock(&self) -> Result<File> {
        let file = fs::OpenOptions::new()
            .create(true)
            .truncate(false)
            .read(true)
            .write(true)
            .open(self.root.join(".rust-scenes.lock"))?;
        file.lock()?;
        Ok(file)
    }
    pub fn folder(&self, ident: &str) -> Result<PathBuf> {
        ensure!(
            ident.len() == 32
                && ident
                    .bytes()
                    .all(|c| c.is_ascii_digit() || (b'a'..=b'f').contains(&c)),
            "Invalid scene identifier"
        );
        Ok(self.root.join(ident))
    }
    pub fn entries(&self) -> Result<Vec<SceneEntry>> {
        let p = self.root.join("scenes.json");
        if !p.exists() {
            return Ok(vec![]);
        }
        let i: Index = serde_json::from_slice(&fs::read(p)?)?;
        ensure!(i.version == 1, "Unsupported scene index");
        let mut ids = BTreeSet::new();
        for row in &i.entries {
            self.folder(&row.scene)?;
            validate_name(&row.name)?;
            ensure!(ids.insert(row.scene.clone()), "Duplicate scene identifier");
        }
        Ok(i.entries)
    }
    fn save_entries(&self, entries: Vec<SceneEntry>) -> Result<()> {
        atomic_json(
            &self.root.join("scenes.json"),
            &Index {
                version: 1,
                entries,
            },
        )
    }
    pub fn validate(&self, ident: &str, count: u16) -> Result<(PathBuf, Settings)> {
        ensure!(count > 0, "No available engines");
        let folder = self.folder(ident)?;
        let data: Settings = serde_json::from_slice(&fs::read(folder.join("scene.json"))?)?;
        ensure!(
            data.version == 1 && data.instances > 0,
            "Incompatible scene"
        );
        for n in 1..=data.instances {
            session_audio(&folder.join(format!("loop-{n}.slsess")))?;
        }
        Ok((folder, data))
    }
    /// Publish a complete captured scene. Existing names use an atomic directory swap.
    pub fn publish(&self, name: &str, capture: &Path) -> Result<String> {
        let _lock = self.lock()?;
        self.publish_locked(name, capture)
    }
    fn publish_locked(&self, name: &str, capture: &Path) -> Result<String> {
        let name = validate_name(name)?;
        let mut entries = self.entries()?;
        let matches: Vec<_> = entries.iter().filter(|r| r.name.trim() == name).collect();
        ensure!(matches.len() <= 1, "Duplicate scene name");
        let existing = matches.first().map(|r| r.scene.clone());
        let ident = existing
            .clone()
            .unwrap_or_else(|| uuid::Uuid::new_v4().simple().to_string());
        let folder = self.folder(&ident)?;
        let temporary = tempfile::tempdir_in(&self.root)?;
        let staged = temporary.path().join("scene");
        copy_flat(capture, &staged)?;
        let data: Settings = serde_json::from_slice(&fs::read(staged.join("scene.json"))?)?;
        ensure!(
            data.version == 1 && data.instances > 0,
            "Incompatible scene"
        );
        for n in 1..=data.instances {
            let session = staged.join(format!("loop-{n}.slsess"));
            for audio in session_audio(&session)? {
                let local = staged.join(audio.file_name().context("Invalid audio filename")?);
                if !local.exists() {
                    fs::copy(audio, &local)?;
                }
            }
            rewrite_session(&session, &folder)?;
        }
        let recovery = self
            .root
            .join(".recovery")
            .join(uuid::Uuid::new_v4().simple().to_string());
        fs::create_dir_all(recovery.parent().unwrap())?;
        if existing.is_some() {
            fs::rename(&folder, &recovery)?;
        }
        if let Err(e) = fs::rename(&staged, &folder) {
            if existing.is_some() {
                fs::rename(&recovery, &folder)?;
            }
            return Err(e.into());
        }
        let commit = (|| -> Result<()> {
            self.validate(&ident, data.instances)?;
            if existing.is_none() {
                entries.push(SceneEntry {
                    scene: ident.clone(),
                    name: name.into(),
                });
                self.save_entries(entries)?;
            }
            Ok(())
        })();
        if let Err(e) = commit {
            fs::remove_dir_all(&folder)?;
            if existing.is_some() {
                fs::rename(&recovery, &folder)?;
            }
            return Err(e);
        }
        if recovery.exists() {
            fs::remove_dir_all(recovery)?;
        }
        Ok(ident)
    }
    pub fn delete(&self, ident: &str) -> Result<()> {
        let _lock = self.lock()?;
        let mut entries = self.entries()?;
        ensure!(entries.iter().any(|e| e.scene == ident), "Scene not found");
        let folder = self.folder(ident)?;
        let trash = self
            .root
            .join(".trash")
            .join(uuid::Uuid::new_v4().simple().to_string());
        fs::create_dir_all(trash.parent().unwrap())?;
        fs::rename(&folder, &trash)?;
        entries.retain(|e| e.scene != ident);
        if let Err(e) = self.save_entries(entries) {
            fs::rename(trash, folder)?;
            return Err(e);
        }
        fs::remove_dir_all(trash)?;
        Ok(())
    }
    pub fn export(&self, ident: &str, destination: &Path, count: u16) -> Result<()> {
        let _lock = self.lock()?;
        let (folder, _) = self.validate(ident, count)?;
        let entry = self
            .entries()?
            .into_iter()
            .find(|e| e.scene == ident)
            .context("Scene not found")?;
        let parent = destination.parent().context("No archive destination")?;
        let temp = tempfile::NamedTempFile::new_in(parent)?;
        let mut zip = zip::ZipWriter::new(temp.reopen()?);
        let options = zip::write::SimpleFileOptions::default()
            .compression_method(zip::CompressionMethod::Deflated);
        let stage = tempfile::tempdir_in(&self.root)?;
        copy_flat(&folder, stage.path())?;
        for item in fs::read_dir(stage.path())? {
            let file = item?.path();
            if file.extension().is_some_and(|s| s == "slsess") {
                let original = folder.join(file.file_name().unwrap());
                for audio in session_audio(&original)? {
                    ensure!(
                        audio.canonicalize()?.parent() == Some(folder.canonicalize()?.as_path()),
                        "External scene audio is not exportable"
                    );
                }
                rewrite_session(&file, Path::new(""))?;
            }
        }
        atomic_json(
            &stage.path().join("manifest.json"),
            &Manifest {
                format: "fx-kit-master-loop".into(),
                version: 1,
                name: entry.name,
            },
        )?;
        for item in fs::read_dir(stage.path())? {
            let path = item?.path();
            zip.start_file(
                path.file_name()
                    .unwrap()
                    .to_str()
                    .context("Non-UTF8 filename")?,
                options,
            )?;
            std::io::copy(&mut File::open(path)?, &mut zip)?;
        }
        zip.finish()?.sync_all()?;
        temp.persist(destination)?;
        Ok(())
    }
    pub fn import(&self, archive: &Path, count: u16) -> Result<String> {
        ensure!(count > 0, "No engines configured");
        let mut source = zip::ZipArchive::new(File::open(archive)?)?;
        ensure!(source.len() <= 1024, "Too many files in archive");
        let total = (0..source.len()).try_fold(0u64, |sum, i| -> Result<u64> {
            sum.checked_add(source.by_index(i)?.size())
                .context("Archive size overflow")
        })?;
        ensure!(total <= MAX_ARCHIVE_BYTES, "Archive too large");
        let stage = tempfile::tempdir_in(&self.root)?;
        let mut names = BTreeSet::new();
        for i in 0..source.len() {
            let mut member = source.by_index(i)?;
            let name = member.name().to_owned();
            ensure!(
                !name.is_empty()
                    && !name.contains(['/', '\\'])
                    && name != "."
                    && name != ".."
                    && names.insert(name.clone()),
                "Unsafe or duplicate archive filename"
            );
            let mode = member.unix_mode().unwrap_or(0o100644) & 0o170000;
            ensure!(
                mode == 0 || mode == 0o100000,
                "Archive contains a nonregular file"
            );
            let declared = member.size();
            let mut file = File::create(stage.path().join(name))?;
            let copied = std::io::copy(&mut member.by_ref().take(declared + 1), &mut file)?;
            ensure!(copied == declared, "Archive size mismatch");
        }
        let manifest: Manifest =
            serde_json::from_slice(&fs::read(stage.path().join("manifest.json"))?)?;
        ensure!(
            manifest.format == "fx-kit-master-loop" && manifest.version == 1,
            "Invalid scene manifest"
        );
        let base = validate_name(&manifest.name)?;
        let settings: Settings =
            serde_json::from_slice(&fs::read(stage.path().join("scene.json"))?)?;
        ensure!(
            settings.version == 1 && settings.instances > 0,
            "Incompatible scene"
        );
        for n in 1..=settings.instances {
            let path = stage.path().join(format!("loop-{n}.slsess"));
            let mut reader = Reader::from_file(&path)?;
            let mut buffer = Vec::new();
            loop {
                match reader.read_event_into(&mut buffer)? {
                    Event::Start(ref e) | Event::Empty(ref e) if e.name().as_ref() == b"Looper" => {
                        for a in e.attributes() {
                            let a = a?;
                            if a.key.as_ref() == b"loop_audio" {
                                let name = a.decode_and_unescape_value(reader.decoder())?;
                                ensure!(
                                    !name.contains(['/', '\\']) && name != "." && name != "..",
                                    "External audio reference in archive"
                                );
                            }
                        }
                    }
                    Event::Eof => break,
                    _ => (),
                }
                buffer.clear();
            }
            session_audio(&path)?;
        }
        if settings
            .effects
            .as_ref()
            .and_then(|v| v.get("kind"))
            .and_then(Value::as_str)
            == Some("carla")
        {
            ensure!(
                stage.path().join("effects.carxp").is_file(),
                "Missing Carla project"
            );
        }
        fs::remove_file(stage.path().join("manifest.json"))?;
        let _lock = self.lock()?;
        let entries = self.entries()?;
        let mut name = base.to_owned();
        let mut suffix = 2;
        while entries.iter().any(|e| e.name.trim() == name) {
            let tail = format!(" ({suffix})");
            name = format!(
                "{}{}",
                base.chars().take(128 - tail.len()).collect::<String>(),
                tail
            );
            suffix += 1;
        }
        self.publish_locked(&name, stage.path())
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn archive_roundtrip_preserves_all_tracks_on_smaller_rig() {
        let root = tempfile::tempdir().unwrap();
        let source = SceneStore::new(&root.path().join("a")).unwrap();
        let capture = root.path().join("capture");
        fs::create_dir(&capture).unwrap();
        fs::write(capture.join("take.wav"), b"audio-data").unwrap();
        for n in 1..=6 {
            fs::write(
                capture.join(format!("loop-{n}.slsess")),
                r#"<SLSession><Looper loop_audio="take.wav"/></SLSession>"#,
            )
            .unwrap();
        }
        let data = Settings {
            version: 1,
            instances: 6,
            drums: DrumSettings::default(),
            effects: None,
            additional: BTreeMap::new(),
        };
        atomic_json(&capture.join("scene.json"), &data).unwrap();
        let id = source.publish("Test", &capture).unwrap();
        let archive = root.path().join("test.fxloop");
        source.export(&id, &archive, 4).unwrap();
        let target = SceneStore::new(&root.path().join("b")).unwrap();
        let imported = target.import(&archive, 4).unwrap();
        let (folder, settings) = target.validate(&imported, 4).unwrap();
        assert_eq!(settings.instances, 6);
        assert_eq!(
            session_audio(&folder.join("loop-6.slsess")).unwrap(),
            vec![folder.join("take.wav")]
        );
    }
    #[test]
    fn malformed_archive_does_not_publish() {
        let root = tempfile::tempdir().unwrap();
        let store = SceneStore::new(root.path()).unwrap();
        let archive = root.path().join("bad.fxloop");
        let mut zip = zip::ZipWriter::new(File::create(&archive).unwrap());
        zip.start_file("../escape", zip::write::SimpleFileOptions::default())
            .unwrap();
        zip.write_all(b"bad").unwrap();
        zip.finish().unwrap();
        assert!(store.import(&archive, 4).is_err());
        assert!(store.entries().unwrap().is_empty());
    }
}

#[cfg(test)]
mod transaction_tests {
    use super::*;
    fn capture(path: &Path) {
        fs::create_dir_all(path).unwrap();
        fs::write(path.join("take.wav"), b"preserved recording").unwrap();
        fs::write(
            path.join("loop-1.slsess"),
            r#"<SLSession><Looper loop_audio="take.wav"/></SLSession>"#,
        )
        .unwrap();
        atomic_json(
            &path.join("scene.json"),
            &Settings {
                version: 1,
                instances: 1,
                drums: DrumSettings::default(),
                effects: None,
                additional: BTreeMap::new(),
            },
        )
        .unwrap();
    }
    #[test]
    fn truncated_xml_is_rejected() {
        let root = tempfile::tempdir().unwrap();
        let path = root.path().join("bad.slsess");
        fs::write(&path, "<SLSession><Looper/>").unwrap();
        assert!(session_audio(&path).is_err());
    }
    #[test]
    fn failed_replacement_preserves_previous_scene() {
        let root = tempfile::tempdir().unwrap();
        let source = root.path().join("capture");
        capture(&source);
        let store = SceneStore::new(&root.path().join("kit")).unwrap();
        let ident = store.publish("Saved", &source).unwrap();
        let folder = store.folder(&ident).unwrap();
        let before = fs::read(folder.join("loop-1.slsess")).unwrap();
        fs::write(source.join("loop-1.slsess"), "<broken>").unwrap();
        assert!(store.publish("Saved", &source).is_err());
        assert_eq!(
            fs::read(folder.join("take.wav")).unwrap(),
            b"preserved recording"
        );
        assert_eq!(fs::read(folder.join("loop-1.slsess")).unwrap(), before);
        assert_eq!(store.entries().unwrap().len(), 1);
    }
    #[test]
    fn concurrent_publish_keeps_every_index_entry() {
        let root = tempfile::tempdir().unwrap();
        let source = root.path().join("capture");
        capture(&source);
        let kit = root.path().join("kit");
        let workers: Vec<_> = (0..8)
            .map(|i| {
                let source = source.clone();
                let kit = kit.clone();
                std::thread::spawn(move || {
                    SceneStore::new(&kit)
                        .unwrap()
                        .publish(&format!("Take {i}"), &source)
                        .unwrap()
                })
            })
            .collect();
        for worker in workers {
            worker.join().unwrap();
        }
        assert_eq!(SceneStore::new(&kit).unwrap().entries().unwrap().len(), 8);
    }
}
