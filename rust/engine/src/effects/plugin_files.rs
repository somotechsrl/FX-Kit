//! The library of plug-in files (e.g. Neural Amp Modeler models) shared by
//! every rack: imported from any client, then offered by name in the
//! parameter panel. Plug-ins receive absolute paths inside this folder.
use anyhow::{Context, Result, ensure};
use std::{
    fs,
    path::{Path, PathBuf},
};

/// Largest accepted file: generous for neural models and impulse responses.
pub const UPLOAD_LIMIT: usize = 64 * 1024 * 1024;

pub fn folder(root: &Path) -> PathBuf {
    root.join("state/plugin-files")
}

/// Uploads in progress, on the library's file system but outside its listing.
pub fn incoming(root: &Path) -> PathBuf {
    folder(root).join(".incoming")
}

/// Decodes the percent-encoded file name of an upload URL.
pub fn decode(raw: &str) -> Result<String> {
    let bytes = raw.as_bytes();
    let mut out = Vec::with_capacity(bytes.len());
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            let hex = raw.get(i + 1..i + 3).context("Nome file non valido")?;
            out.push(u8::from_str_radix(hex, 16).context("Nome file non valido")?);
            i += 3;
        } else {
            out.push(bytes[i]);
            i += 1;
        }
    }
    String::from_utf8(out).context("Nome file non valido")
}

/// A plain file name: no folders, no hidden or control characters.
pub fn valid_name(name: &str) -> Result<&str> {
    let name = name.trim();
    ensure!(
        !name.is_empty()
            && name.len() <= 200
            && !name.starts_with('.')
            && !name
                .chars()
                .any(|c| c.is_control() || matches!(c, '/' | '\\' | ':')),
        "Nome file non valido"
    );
    Ok(name)
}

/// Whether `name` has one of `extensions` (lower case, no dot); none means any.
pub fn accepts(extensions: &[String], name: &str) -> bool {
    extensions.is_empty()
        || name
            .rsplit_once('.')
            .is_some_and(|(_, ext)| extensions.iter().any(|e| e.eq_ignore_ascii_case(ext)))
}

/// Library files matching `extensions`, sorted by name.
pub fn list(root: &Path, extensions: &[String]) -> Vec<String> {
    let mut names: Vec<String> = fs::read_dir(folder(root))
        .into_iter()
        .flatten()
        .flatten()
        .filter(|e| e.file_type().is_ok_and(|t| t.is_file()))
        .filter_map(|e| e.file_name().into_string().ok())
        .filter(|n| valid_name(n).is_ok() && accepts(extensions, n))
        .collect();
    names.sort_by_key(|n| n.to_lowercase());
    names
}

/// The absolute path of library file `name`, which must exist.
pub fn resolve(root: &Path, name: &str) -> Result<PathBuf> {
    let path = folder(root).join(valid_name(name)?);
    ensure!(path.is_file(), "File non presente nella libreria");
    Ok(path)
}

/// Moves an uploaded scratch file into the library as `name`.
pub fn store(root: &Path, upload: &Path, name: &str) -> Result<String> {
    let name = valid_name(name)?.to_owned();
    let target = folder(root).join(&name);
    let result = (|| -> Result<()> {
        if target.exists() {
            ensure!(
                fs::read(&target)? == fs::read(upload)?,
                "Esiste già un file con questo nome"
            );
            return Ok(());
        }
        fs::rename(upload, &target).context("Importazione file non riuscita")
    })();
    let _ = fs::remove_file(upload);
    result.map(|()| name)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn names_and_extensions() {
        assert!(valid_name("Deluxe 65 clean.nam").is_ok());
        for bad in ["", ".hidden", "../x.nam", "a/b.nam", "c:\\x.nam"] {
            assert!(valid_name(bad).is_err(), "{bad}");
        }
        let nam = vec!["nam".to_owned(), "json".to_owned()];
        assert!(accepts(&nam, "Twin.NAM"));
        assert!(!accepts(&nam, "Twin.wav"));
        assert!(accepts(&[], "anything"));
        assert_eq!(
            decode("Deluxe%2065%20clean.nam").unwrap(),
            "Deluxe 65 clean.nam"
        );
        assert!(decode("bad%2").is_err());
    }
}
