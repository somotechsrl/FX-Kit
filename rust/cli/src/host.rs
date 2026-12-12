//! Local desktop integration and read-only plugin mounts.
use anyhow::{Result, bail};
use fx_kit_core::api::{EngineClient, Session};
use std::{
    collections::{BTreeMap, BTreeSet},
    io::Write,
    path::{Path, PathBuf},
    process::Command,
    time::{Duration, Instant},
};
pub fn wait(path: Option<&Path>) -> Result<Session> {
    let end = Instant::now() + Duration::from_secs(30);
    loop {
        if let Ok(session) = Session::discover(path)
            && EngineClient::new(session.clone())?.snapshot().is_ok()
        {
            return Ok(session);
        }
        if Instant::now() >= end {
            bail!("Il motore non risponde: controlla il servizio FX-Kit");
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}
pub fn open_web(path: Option<&Path>) -> Result<()> {
    let session = wait(path)?;
    let url = session.browser_url();
    let status = Command::new("xdg-open").arg(url).status()?;
    anyhow::ensure!(status.success(), "Browser non disponibile");
    Ok(())
}
fn output(args: &[&str]) -> String {
    Command::new("dpkg-query")
        .args(args)
        .output()
        .ok()
        .map(|o| String::from_utf8_lossy(&o.stdout).into_owned())
        .unwrap_or_default()
}
pub fn plugins() -> Result<()> {
    let formats = ["lv2", "ladspa", "vst", "vst3", "dssi", "clap"];
    let mut roots = vec![PathBuf::from("/usr/lib"), PathBuf::from("/usr/local/lib")];
    if let Ok(entries) = std::fs::read_dir("/usr/lib") {
        roots.extend(
            entries
                .flatten()
                .filter(|e| e.file_name().to_string_lossy().ends_with("-linux-gnu"))
                .map(|e| e.path()),
        );
    }
    let mut mounts = roots
        .iter()
        .flat_map(|p| formats.map(|f| p.join(f)))
        .filter(|p| p.is_dir())
        .collect::<BTreeSet<_>>();
    if let Some(home) = std::env::var_os("HOME") {
        mounts.extend(
            formats
                .map(|f| PathBuf::from(&home).join(format!(".{f}")))
                .into_iter()
                .filter(|p| p.is_dir()),
        );
    }
    let children = mounts
        .iter()
        .flat_map(|p| {
            std::fs::read_dir(p)
                .into_iter()
                .flatten()
                .flatten()
                .map(|e| e.path())
        })
        .collect::<Vec<_>>();
    if !children.is_empty() {
        let mut query = Command::new("dpkg-query");
        query.arg("-S").args(&children);
        let owned = query.output()?;
        let mut packages = String::from_utf8_lossy(&owned.stdout)
            .lines()
            .filter_map(|l| l.split_once(": /"))
            .flat_map(|(p, _)| p.split(',').map(str::trim).map(str::to_owned))
            .collect::<BTreeSet<_>>();
        let listing = output(&["-W", "-f=${Package}\t${Depends}\n"]);
        let deps = listing
            .lines()
            .map(|line| {
                let (name, requires) = line.split_once('\t').unwrap_or((line, ""));
                let deps = requires
                    .split([',', '|'])
                    .filter_map(|d| d.split_whitespace().next())
                    .map(str::to_owned)
                    .collect::<Vec<_>>();
                (name.to_owned(), deps)
            })
            .collect::<BTreeMap<_, _>>();
        let mut seen = packages.clone();
        let mut pending = seen.iter().cloned().collect::<Vec<_>>();
        while let Some(p) = pending.pop() {
            if let Some(deps) = deps.get(&p) {
                for d in deps {
                    if seen.insert(d.clone()) {
                        pending.push(d.clone());
                    }
                }
            }
        }
        packages.extend(
            seen.into_iter().filter(|n| {
                n.ends_with("-data") || n.ends_with("-common") || n.contains("soundfont")
            }),
        );
        let mut query = Command::new("dpkg-query");
        query.arg("-L").args(packages);
        let files = query.output()?;
        let excluded = [
            "doc",
            "doc-base",
            "man",
            "icons",
            "applications",
            "mime",
            "menu",
            "bash-completion",
            "lintian",
            "metainfo",
            "appdata",
            "pixmaps",
            "themes",
            "fonts",
            "carla",
            "X11",
            "alsa",
            "info",
            "libdrm",
            "libthai",
            "libwacom",
            "locale",
            "pkgconfig",
            "readline",
        ];
        for file in String::from_utf8_lossy(&files.stdout).lines() {
            if let Some(name) = file
                .strip_prefix("/usr/share/")
                .and_then(|p| p.split('/').next())
                && !excluded.contains(&name)
            {
                let asset = PathBuf::from("/usr/share").join(name);
                if asset.is_dir() {
                    mounts.insert(asset);
                }
            }
        }
    }
    for p in ["/usr/lib/lsp-plugins", "/usr/lib/csound"] {
        if Path::new(p).is_dir() {
            mounts.insert(p.into());
        }
    }
    let mut stdout = std::io::stdout().lock();
    for p in mounts {
        stdout.write_all(p.as_os_str().as_encoded_bytes())?;
        stdout.write_all(&[0])?;
    }
    Ok(())
}
