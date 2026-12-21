//! Public/private JACK bridge supervision with bounded local control IPC.
use crate::{
    jack_audio::{GainStage, Graph, Ports},
    matrix::Matrix,
    outputs,
    paths::{FullConfig, Paths, Preferences},
    processes::OwnedProcess,
    routing,
};
use anyhow::{Context, Result, bail, ensure};
use fx_kit_core::{
    api::{Command as ApiCommand, Routing},
    scenes::atomic_json,
};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
#[cfg(unix)]
use std::os::unix::net::{UnixListener, UnixStream};
use std::{
    collections::{BTreeMap, BTreeSet},
    fs,
    io::{BufRead, BufReader, Read, Write},
    path::{Path, PathBuf},
    process::Command,
    sync::atomic::Ordering,
    time::{Duration, Instant},
};
#[cfg(windows)]
use uds_windows::{UnixListener, UnixStream};
#[derive(Default, Serialize, Deserialize)]
pub struct Snapshot {
    pub routing: Routing,
    pub levels: Value,
    pub matrix_levels: Value,
}
pub fn directory() -> Option<PathBuf> {
    std::env::var_os("FX_KIT_ISOLATED_JACK").map(PathBuf::from)
}
pub fn snapshot(dir: &Path) -> Result<Snapshot> {
    Ok(serde_json::from_slice(&fs::read(
        dir.join("desktop-ports.json"),
    )?)?)
}
pub fn relay(dir: &Path, command: &Value) -> Result<()> {
    let mut socket = UnixStream::connect(dir.join("routing-rust.sock"))?;
    socket.set_read_timeout(Some(Duration::from_secs(2)))?;
    socket.set_write_timeout(Some(Duration::from_secs(2)))?;
    socket.write_all(&serde_json::to_vec(command)?)?;
    socket.write_all(b"\n")?;
    let mut answer = String::new();
    BufReader::new(socket).take(65536).read_line(&mut answer)?;
    let result: Value = serde_json::from_str(&answer)?;
    if let Some(error) = result["error"].as_str() {
        bail!("{error}");
    }
    ensure!(result["ok"] == true, "Risposta ponte non valida");
    Ok(())
}
fn bridge(paths: &Paths, side: &str, dir: &Path) -> Result<OwnedProcess> {
    let mut command = Command::new(paths.resources.join("runtime/jack-isolated-bridge"));
    command.arg(side).arg(dir.join("audio"));
    OwnedProcess::spawn(
        &mut command,
        "JACK bridge",
        &dir.join(format!("{side}-bridge.log")),
    )
}
fn wait_ports(process: &mut OwnedProcess, prefix: &str, count: usize) -> Result<()> {
    let end = Instant::now() + Duration::from_secs(8);
    loop {
        ensure!(process.alive(), "Ponte JACK non avviato");
        if let Ok(graph) = Graph::new("FXKit_Rust_Bridge_Check")
            && graph
                .read()
                .keys()
                .filter(|n| n.starts_with(prefix))
                .count()
                >= count
        {
            return Ok(());
        }
        ensure!(Instant::now() < end, "Porte ponte JACK non disponibili");
        std::thread::sleep(Duration::from_millis(50));
    }
}
pub struct Private {
    bridge: OwnedProcess,
    jack: OwnedProcess,
}
impl Private {
    pub fn start(paths: &Paths, dir: &Path) -> Result<Self> {
        ensure!(
            dir.join("ready").is_file(),
            "Ponte JACK desktop non disponibile"
        );
        let server =
            std::env::var("JACK_DEFAULT_SERVER").context("Server JACK privato mancante")?;
        ensure!(server != "default", "Imposta un nome JACK privato");
        let mut command = Command::new("jackd");
        command.args([
            "--no-realtime",
            "-n",
            &server,
            "-d",
            "dummy",
            "-r",
            "48000",
            "-p",
            "256",
        ]);
        let mut jack = OwnedProcess::spawn(&mut command, "JACK privato", &dir.join("jack.log"))?;
        let end = Instant::now() + Duration::from_secs(8);
        while !crate::runtime::jack_probe() {
            ensure!(
                jack.alive() && Instant::now() < end,
                "JACK privato non disponibile"
            );
            std::thread::sleep(Duration::from_millis(50));
        }
        let mut bridge = bridge(paths, "private", dir)?;
        wait_ports(&mut bridge, "FXKit_Bridge:", 4)?;
        Ok(Self { bridge, jack })
    }
}
impl Drop for Private {
    fn drop(&mut self) {
        let _ = self.bridge.terminate();
        let _ = self.jack.terminate();
    }
}
fn outside(ports: &Ports, config: &FullConfig) -> Ports {
    ports
        .iter()
        .filter(|(n, _)| !n.starts_with("FX-Kit:") && !routing::internal(n, config))
        .map(|(n, p)| (n.clone(), p.clone()))
        .collect()
}
pub fn public(paths: Paths, dir: PathBuf) -> Result<()> {
    fs::create_dir_all(&dir)?;
    let lock = fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(dir.join("public-rust.lock"))?;
    lock.try_lock()?;
    let config = paths.prepare()?;
    let prefs_path = paths
        .config_home
        .join(crate::paths::namespace())
        .join("device-desktop-routing.json");
    let mut prefs: Preferences = if prefs_path.is_file() {
        Preferences::read(&prefs_path)?
    } else {
        paths.preferences()?
    };
    let mut process = bridge(&paths, "public", &dir)?;
    wait_ports(&mut process, "FX-Kit:", 4)?;
    let graph = Graph::new("FXKit_Rust_Public_Routes")?;
    let mut matrix = Matrix::default();
    let mut stages = BTreeMap::<Vec<String>, GainStage>::new();
    let socket_path = dir.join("routing-rust.sock");
    if socket_path.exists() {
        ensure!(
            UnixStream::connect(&socket_path).is_err(),
            "Ponte già attivo"
        );
        fs::remove_file(&socket_path)?;
    }
    let listener = UnixListener::bind(&socket_path)?;
    listener.set_nonblocking(true)?;
    let stop = crate::runtime::stop_flag()?;
    let result = (|| -> Result<()> {
        let mut last = Value::Null;
        while !stop.load(Ordering::Acquire) && process.alive() {
            let raw = graph.read();
            let ports = outside(&raw, &config);
            for _ in 0..8 {
                let Ok((mut socket, _)) = listener.accept() else {
                    break;
                };
                socket.set_read_timeout(Some(Duration::from_millis(100)))?;
                socket.set_write_timeout(Some(Duration::from_millis(100)))?;
                let answer = (|| -> Result<()> {
                    let mut line = String::new();
                    BufReader::new(&mut socket)
                        .take(65536)
                        .read_line(&mut line)?;
                    let command: ApiCommand = serde_json::from_str(&line)?;
                    match command {
                        ApiCommand::JackConnection { pairs, enabled } => {
                            let pairs = external_pairs(&pairs, &ports)?;
                            matrix.change(&graph, &graph.read(), &pairs, Some(enabled), None)?;
                        }
                        ApiCommand::MatrixVolume { pairs, db } => {
                            let pairs = external_pairs(&pairs, &ports)?;
                            matrix.change(&graph, &graph.read(), &pairs, None, Some(db))?;
                        }
                        command => {
                            routing::change(&mut prefs, &ports, &config, command)?;
                            atomic_json(&prefs_path, &prefs)?;
                        }
                    }
                    Ok(())
                })();
                let data = match answer {
                    Ok(()) => json!({"ok":true}),
                    Err(e) => json!({"error":e.to_string()}),
                };
                let _ = writeln!(socket, "{data}");
            }
            let input = routing::channel_input(&prefs, &ports, &config, 0);
            let selected = routing::selected_outputs(&prefs, &ports, &config);
            let ins = vec!["FX-Kit:input_1".into(), "FX-Kit:input_2".into()];
            let out = vec!["FX-Kit:output_1".into(), "FX-Kit:output_2".into()];
            let mut wanted = BTreeSet::new();
            let mut owned_inputs = ins.iter().cloned().collect();
            let mut owned_outputs = out.iter().cloned().collect();
            routing::add_pairs(&mut wanted, &input, &ins);
            outputs::plan(
                &mut stages,
                selected,
                &prefs,
                &out,
                &mut wanted,
                &mut owned_inputs,
                &mut owned_outputs,
            )?;
            graph.reconcile(&wanted, &owned_inputs, &owned_outputs)?;
            let matrix_ports = outside(&matrix.view(&graph.read()), &config);
            let routing = Routing {
                endpoints: routing::endpoints(&ports, &prefs, &config),
                ports: ports
                    .iter()
                    .map(|(n, p)| Ok((n.clone(), serde_json::to_value(p)?)))
                    .collect::<Result<_>>()?,
                matrix: crate::routing_labels::matrix(matrix_ports, &config, &prefs),
                matrix_volumes: matrix.volumes(),
                ..Routing::default()
            };
            let value = serde_json::to_value(Snapshot {
                routing,
                levels: json!({"ready":true,"outputs":stages.iter().map(|(p,s)|json!({"ports":p,"db":outputs::db(&prefs,p),"peaks":s.peaks()})).collect::<Vec<_>>(),"jack":{"sample_rate":graph.rate(),"buffer_size":graph.buffer()}}),
                matrix_levels: matrix.levels(),
            })?;
            if value != last {
                atomic_json(&dir.join("desktop-ports.json"), &value)?;
                last = value;
            }
            if !dir.join("ready").is_file() {
                fs::write(dir.join("ready"), b"Rust bridge ready\n")?;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
        Ok(())
    })();
    let _ = fs::remove_file(dir.join("ready"));
    let _ = fs::remove_file(socket_path);
    process.terminate()?;
    result
}
fn external_pairs(pairs: &[Vec<String>], ports: &Ports) -> Result<Vec<(String, String)>> {
    ensure!(
        !pairs.is_empty() && pairs.len() <= 2,
        "Coppie JACK non valide"
    );
    pairs
        .iter()
        .map(|p| {
            ensure!(
                p.len() == 2 && p.iter().all(|n| ports.contains_key(n)),
                "Porta JACK non disponibile"
            );
            Ok((p[0].clone(), p[1].clone()))
        })
        .collect()
}

pub fn project(raw: &Ports, external: &Routing) -> Ports {
    let mut ports = raw.clone();
    let outside: Ports = external
        .ports
        .iter()
        .filter_map(|(n, p)| {
            serde_json::from_value(p.clone())
                .ok()
                .map(|p| (n.clone(), p))
        })
        .collect();
    for (name, mut p) in outside {
        p.connections.clear();
        ports.insert(name, p);
    }
    let input = external
        .endpoints
        .iter()
        .find(|e| e.role == "input" && e.active)
        .map(|e| e.ports.clone())
        .unwrap_or_default();
    for (i, name) in input.iter().enumerate() {
        if let Some(source) = raw.get(&format!("FXKit_Bridge:capture_{}", i + 1))
            && let Some(p) = ports.get_mut(name)
        {
            p.connections = source.connections.clone();
        }
    }
    let outputs = external
        .endpoints
        .iter()
        .filter(|e| e.role == "output" && e.active)
        .map(|e| e.ports.clone())
        .collect::<Vec<_>>();
    for p in ports.values_mut() {
        let previous = std::mem::take(&mut p.connections);
        for target in previous {
            if let Some(channel) = target
                .strip_prefix("FXKit_Bridge:playback_")
                .and_then(|n| n.parse::<usize>().ok())
            {
                for names in &outputs {
                    if let Some(name) =
                        names.get(channel.saturating_sub(1).min(names.len().saturating_sub(1)))
                    {
                        p.connections.push(name.clone());
                    }
                }
            } else {
                p.connections.push(target);
            }
        }
    }
    ports.retain(|n, _| !n.starts_with("FXKit_Bridge:"));
    ports
}
