use anyhow::Result;
use clap::Parser;
use fx_kit_engine::{engine::Engine, paths::Paths, server::HttpServer};
use std::{
    path::PathBuf,
    sync::{Arc, atomic::AtomicBool},
};
#[derive(Parser)]
#[command(version, about = "FX-Kit Linux Rust audio engine")]
struct Args {
    #[arg(long)]
    resources: Option<PathBuf>,
    #[arg(long)]
    root: Option<PathBuf>,
    #[arg(long)]
    runtime: Option<PathBuf>,
    #[arg(long, default_value = "127.0.0.1")]
    host: String,
    #[arg(long, default_value_t = 17890)]
    port: u16,
    #[arg(long)]
    manifest: Option<PathBuf>,
    #[arg(long)]
    no_start: bool,
}
fn main() -> Result<()> {
    let args = Args::parse();
    let paths = Paths::discover(args.resources, args.root, args.runtime)?;
    let lock = std::fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(paths.root.join("state/rust-engine.lock"))?;
    lock.try_lock()?;
    let mut engine = Engine::new(paths)?;
    let server = HttpServer::bind(&engine, &args.host, args.port, args.manifest)?;
    let stop = Arc::new(AtomicBool::new(false));
    for signal in [signal_hook::consts::SIGTERM, signal_hook::consts::SIGINT] {
        signal_hook::flag::register(signal, stop.clone())?;
    }
    if !args.no_start
        && let Err(e) = engine.start()
    {
        engine.notify(e.to_string());
    }
    server.run(&mut engine, stop)
}
