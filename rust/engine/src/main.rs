use anyhow::Result;
use clap::{Parser, ValueEnum};
use fx_kit_engine::{engine::Engine, paths::Paths, server::HttpServer};
use std::path::PathBuf;
#[derive(Clone, ValueEnum)]
enum Action {
    Web,
    JackProbe,
    JackStart,
    JackServer,
    /// Supervises an external zita bridge: `bridge-watch -- zita-a2j -v ...`.
    #[cfg(target_os = "linux")]
    BridgeWatch,
    SelfTest,
}
#[derive(Parser)]
#[command(version, about = "FX-Kit Rust audio engine")]
struct Args {
    #[arg(value_enum)]
    action: Option<Action>,
    #[arg(last = true, hide = true)]
    command: Vec<String>,
    #[arg(long)]
    headless: bool,
    #[arg(long, hide = true)]
    audio_child: bool,
    #[arg(long, env = "FX_KIT_PI_INPUT")]
    input: Option<String>,
    #[arg(long, env = "FX_KIT_PI_OUTPUT")]
    output: Option<String>,
    #[arg(long, env = "FX_KIT_PI_OUTPUT_KIND", default_value = "hdmi")]
    output_kind: String,
    #[arg(long, env = "FX_KIT_PI_INPUT_CHANNELS", default_value_t = 1)]
    input_channels: u32,
    #[arg(long, env = "FX_KIT_PI_BUFFER_SIZE", default_value_t = 512)]
    buffer_size: u32,
    #[arg(long, env = "FX_KIT_PI_PERIODS", default_value_t = 3)]
    periods: u32,
    #[arg(long)]
    no_realtime: bool,
    #[arg(long, conflicts_with = "no_realtime")]
    realtime: bool,
    #[arg(long, env = "FX_KIT_PI_INPUT_RATE", default_value_t = 48000)]
    input_rate: u32,
    #[arg(long)]
    url: bool,
    #[arg(long)]
    resources: Option<PathBuf>,
    #[arg(long)]
    root: Option<PathBuf>,
    #[arg(long)]
    runtime: Option<PathBuf>,
    #[arg(long, env = "FX_KIT_WEB_HOST", default_value = "127.0.0.1")]
    host: String,
    #[arg(long, env = "FX_KIT_WEB_PORT", default_value_t = 17890)]
    port: u16,
    #[arg(long)]
    manifest: Option<PathBuf>,
    #[arg(long)]
    no_start: bool,
    #[cfg(not(target_os = "linux"))]
    #[arg(long)]
    start_jack: bool,
    #[arg(long, hide = true)]
    carla_host: bool,
    #[arg(long, hide = true)]
    bridge_public: Option<PathBuf>,
    #[arg(long, hide = true)]
    carla_socket: Option<PathBuf>,
    #[arg(long, hide = true, default_value = "FXKit_Carla")]
    carla_name: String,
    /// Lists the plug-ins Carla can load into this file; `root` is the cache.
    #[arg(long, hide = true)]
    carla_plugins: Option<PathBuf>,
    #[arg(long, hide = true)]
    carla_runtime: Option<PathBuf>,
}
fn main() -> Result<()> {
    let args = Args::parse();
    if args.url {
        let session = fx_kit_core::api::Session::discover(args.manifest.as_deref())?;
        println!("{}", session.browser_url());
        return Ok(());
    }
    if args.headless && !args.audio_child {
        #[cfg(not(target_os = "linux"))]
        anyhow::bail!("Modalità ALSA headless disponibile su Linux");
        #[cfg(target_os = "linux")]
        return fx_kit_engine::runtime::headless(fx_kit_engine::runtime::HeadlessOptions {
            input: args.input.or_else(|| std::env::var("FX_KIT_PI_INPUT").ok()),
            output: args
                .output
                .or_else(|| std::env::var("FX_KIT_PI_OUTPUT").ok()),
            output_kind: std::env::var("FX_KIT_PI_OUTPUT_KIND").unwrap_or(args.output_kind),
            channels: args.input_channels,
            buffer: args.buffer_size,
            periods: args.periods,
            realtime: args.realtime
                || (!args.no_realtime && std::env::var("FX_KIT_PI_REALTIME").as_deref() != Ok("0")),
            input_rate: args.input_rate,
        });
    }
    match args.action {
        Some(Action::JackProbe) => {
            std::process::exit(if fx_kit_engine::runtime::jack_probe() {
                0
            } else {
                3
            });
        }
        #[cfg(target_os = "linux")]
        Some(Action::JackStart) => return fx_kit_engine::runtime::start_shared_jack(),
        #[cfg(not(target_os = "linux"))]
        Some(Action::JackStart) => anyhow::bail!("jack-start è disponibile solo su Linux"),
        Some(Action::JackServer) => return fx_kit_engine::runtime::jack_server(),
        #[cfg(target_os = "linux")]
        Some(Action::BridgeWatch) => return fx_kit_engine::bridges::watch(&args.command),
        _ => {}
    }
    if let Some(output) = args.carla_plugins {
        return fx_kit_engine::effects::plugins::search(
            &output,
            &args
                .root
                .ok_or_else(|| anyhow::anyhow!("Missing plug-in cache"))?,
            args.carla_runtime.as_deref(),
        );
    }
    if args.carla_host {
        return fx_kit_engine::effects::carla::serve(
            args.root
                .ok_or_else(|| anyhow::anyhow!("Missing Carla root"))?,
            args.carla_socket
                .ok_or_else(|| anyhow::anyhow!("Missing Carla socket"))?,
            args.carla_name,
            args.carla_runtime,
        );
    }
    let inspection = if matches!(args.action, Some(Action::SelfTest)) {
        Some(tempfile::tempdir()?)
    } else {
        None
    };
    let root = args
        .root
        .or_else(|| inspection.as_ref().map(|t| t.path().join("kit")));
    let runtime = args
        .runtime
        .or_else(|| inspection.as_ref().map(|t| t.path().join("run")));
    let paths = Paths::discover(args.resources, root, runtime)?;
    if let Some(dir) = args.bridge_public {
        return fx_kit_engine::isolated::public(paths, dir);
    }
    if matches!(args.action, Some(Action::SelfTest)) {
        return fx_kit_engine::runtime::self_test(&paths);
    }
    let _private = fx_kit_engine::isolated::directory()
        .map(|dir| fx_kit_engine::isolated::Private::start(&paths, &dir))
        .transpose()?;
    let lock = std::fs::OpenOptions::new()
        .create(true)
        .truncate(false)
        .write(true)
        .open(paths.root.join("state/rust-engine.lock"))?;
    lock.try_lock()?;
    let mut engine = Engine::new(paths)?;
    let server = HttpServer::bind(&engine, &args.host, args.port, args.manifest)?;
    let stop = fx_kit_engine::runtime::stop_flag()?;
    #[cfg(not(target_os = "linux"))]
    if args.start_jack && !args.no_start {
        engine.jack = Some(fx_kit_engine::runtime::ManagedJack::start(
            &engine.paths,
            engine.card_choice(),
        ));
    }
    if !args.no_start
        && let Err(e) = engine.start()
    {
        engine.notify(e.to_string());
    }
    server.run(&mut engine, stop)
}
