//! Authenticated HTTP entry point. All transports execute the same engine commands.
use crate::{
    effects::CarlaProject,
    engine::Engine,
    stage::{self, Access, Stage},
};
use anyhow::{Context, Result, bail, ensure};
use fx_kit_core::scenes::atomic_json;
use serde_json::{Value, json};
use std::{
    cell::RefCell,
    fs,
    io::{Read, Write},
    path::PathBuf,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
    },
    time::Duration,
};
use tiny_http::{Header, Request, Response, Server, StatusCode};

const CARLA_PROJECT_ROUTE: &str = "/api/carla/project/pre";
const LOOP_AUDIO_ROUTE: &str = "/api/loop/audio/";
const PLUGIN_FILE_ROUTE: &str = "/api/plugin-files/";
enum LoopAudio {
    /// Uploaded file, still in its original format.
    Import(PathBuf),
    /// Export format id.
    Export(String),
}
/// An import decoded off the engine thread, ready for SooperLooper.
struct LoopImport {
    request: Request,
    number: u16,
    result: Result<(PathBuf, String), String>,
}
enum CommandBody {
    Json(Value),
    LoopAudio {
        number: u16,
        transfer: LoopAudio,
    },
    CarlaProject {
        transfer: CarlaProject,
    },
    /// Name of a file just stored in the plug-in file library.
    PluginFile(String),
}
pub struct HttpServer {
    server: Server,
    /// The phone's listener, open only while the user keeps it on.
    stage: RefCell<Stage>,
    token: String,
    authority: String,
    public_authority: String,
    manifest: PathBuf,
    _lock: fs::File,
    transfer_busy: Arc<AtomicBool>,
    notices: crossbeam_channel::Receiver<String>,
    notify: crossbeam_channel::Sender<String>,
    command_uploads: crossbeam_channel::Sender<(Request, Access)>,
    commands: crossbeam_channel::Receiver<(Request, Result<CommandBody, String>)>,
    imports: (
        crossbeam_channel::Sender<LoopImport>,
        crossbeam_channel::Receiver<LoopImport>,
    ),
}
fn header<'a>(r: &'a Request, name: &'static str) -> Option<&'a str> {
    r.headers()
        .iter()
        .find(|h| h.field.equiv(name))
        .map(|h| h.value.as_str())
}
fn response(bytes: Vec<u8>, status: u16, kind: &str) -> Response<std::io::Cursor<Vec<u8>>> {
    let mut r = Response::from_data(bytes).with_status_code(StatusCode(status));
    for (name, value) in [
        ("Content-Type", kind),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        (
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        ),
    ] {
        r.add_header(Header::from_bytes(name, value).unwrap());
    }
    r
}
fn json_reply(r: Request, status: u16, value: Value) {
    let _ = r.respond(response(
        serde_json::to_vec(&value).unwrap_or_default(),
        status,
        "application/json; charset=utf-8",
    ));
}
fn attachment<R: Read>(response: Response<R>, filename: &str) -> Response<R> {
    response
        .with_header(Header::from_bytes("Content-Type", "application/octet-stream").unwrap())
        .with_header(
            Header::from_bytes(
                "Content-Disposition",
                format!("attachment; filename=\"{filename}\""),
            )
            .unwrap(),
        )
        .with_header(Header::from_bytes("Cache-Control", "no-store").unwrap())
}
fn body(r: &mut Request, limit: usize, kind: &str) -> Result<Vec<u8>> {
    ensure!(
        header(r, "Transfer-Encoding").is_none(),
        "Trasferimento non supportato"
    );
    ensure!(
        header(r, "Content-Type").unwrap_or("").split(';').next() == Some(kind),
        "Formato richiesta non valido"
    );
    let length = r.body_length().context("Lunghezza richiesta mancante")?;
    ensure!(
        length > 0 && length <= limit,
        "Dimensione richiesta non valida"
    );
    let mut bytes = Vec::with_capacity(length.min(65536));
    r.as_reader()
        .take(length as u64 + 1)
        .read_to_end(&mut bytes)?;
    ensure!(bytes.len() == length, "Richiesta incompleta");
    Ok(bytes)
}
/// Streams an upload to a scratch file without holding it in memory.
fn body_file(r: &mut Request, limit: usize, folder: &std::path::Path) -> Result<PathBuf> {
    ensure!(
        header(r, "Transfer-Encoding").is_none(),
        "Trasferimento non supportato"
    );
    ensure!(
        header(r, "Content-Type").unwrap_or("").split(';').next()
            == Some("application/octet-stream"),
        "Formato richiesta non valido"
    );
    let length = r.body_length().context("Lunghezza richiesta mancante")?;
    ensure!(length > 0 && length <= limit, "Dimensione file non valida");
    fs::create_dir_all(folder)?;
    let path = crate::loop_audio::scratch(folder, "upload");
    let copied = std::io::copy(
        &mut r.as_reader().take(length as u64),
        &mut fs::File::create(&path)?,
    );
    if !matches!(copied, Ok(n) if n == length as u64) {
        let _ = fs::remove_file(&path);
        bail!("Richiesta incompleta");
    }
    Ok(path)
}
fn query<'a>(url: &'a str, key: &str) -> Option<&'a str> {
    url.split_once('?')?
        .1
        .split('&')
        .find_map(|p| p.strip_prefix(key)?.strip_prefix('='))
}
fn command_body(
    request: &mut Request,
    audio_folder: &std::path::Path,
    kit: &std::path::Path,
) -> Result<CommandBody> {
    use crate::effects::plugin_files;
    let url = request.url().to_owned();
    let path = url.split('?').next().unwrap_or("");
    if let Some(name) = path.strip_prefix(PLUGIN_FILE_ROUTE) {
        ensure!(request.method().as_str() == "POST", "Metodo non supportato");
        let name = plugin_files::decode(name)?;
        plugin_files::valid_name(&name)?;
        let upload = body_file(
            request,
            plugin_files::UPLOAD_LIMIT,
            &plugin_files::incoming(kit),
        )?;
        return Ok(CommandBody::PluginFile(plugin_files::store(
            kit, &upload, &name,
        )?));
    }
    if let Some(number) = path.strip_prefix(LOOP_AUDIO_ROUTE) {
        let number = number.parse::<u16>().context("Loop non valido")?;
        let transfer = if request.method().as_str() == "GET" {
            let format = query(&url, "format").unwrap_or("wav");
            crate::loop_audio::format(format)?;
            LoopAudio::Export(format.to_owned())
        } else {
            LoopAudio::Import(body_file(
                request,
                crate::loop_audio::UPLOAD_LIMIT,
                audio_folder,
            )?)
        };
        Ok(CommandBody::LoopAudio { number, transfer })
    } else if path == CARLA_PROJECT_ROUTE {
        let transfer = if request.method().as_str() == "GET" {
            CarlaProject::Export
        } else {
            CarlaProject::Import(
                String::from_utf8(body(
                    request,
                    crate::effects::carla::PROJECT_LIMIT,
                    "application/octet-stream",
                )?)
                .context("Progetto Carla non valido")?,
            )
        };
        Ok(CommandBody::CarlaProject { transfer })
    } else {
        Ok(CommandBody::Json(serde_json::from_slice(&body(
            request,
            65536,
            "application/json",
        )?)?))
    }
}
fn language(url: &str) -> String {
    let requested = url
        .split_once('?')
        .and_then(|(_, q)| q.split('&').find_map(|p| p.strip_prefix("lang=")))
        .map(str::to_owned);
    let code = requested
        .or_else(|| std::env::var("FX_KIT_LANGUAGE").ok())
        .or_else(|| std::env::var("LANG").ok())
        .unwrap_or_default();
    if code.starts_with("en") {
        "en".into()
    } else {
        "it".into()
    }
}
fn equal_secret(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    a.iter()
        .zip(b)
        .fold(0u8, |difference, (a, b)| difference | (a ^ b))
        == 0
}
impl HttpServer {
    pub fn bind(engine: &Engine, host: &str, port: u16, manifest: Option<PathBuf>) -> Result<Self> {
        ensure!(
            ["127.0.0.1", "0.0.0.0"].contains(&host),
            "Host Web non valido"
        );
        let manifest = manifest.unwrap_or_else(|| engine.paths.runtime.join("web.json"));
        fs::create_dir_all(manifest.parent().context("Percorso manifest non valido")?)?;
        let lock = fs::OpenOptions::new()
            .create(true)
            .truncate(false)
            .write(true)
            .open(manifest.with_extension("lock"))?;
        lock.try_lock().context("Sessione FX-Kit già avviata")?;
        let server = Server::http((host, port)).map_err(|e| anyhow::anyhow!("{e}"))?;
        let port = server
            .server_addr()
            .to_ip()
            .context("Indirizzo HTTP non disponibile")?
            .port();
        let authority = format!("127.0.0.1:{port}");
        let public_authority = if host == "0.0.0.0" {
            #[cfg(target_os = "linux")]
            let hostname = fs::read_to_string("/proc/sys/kernel/hostname")?;
            #[cfg(target_os = "macos")]
            let hostname = {
                let output = std::process::Command::new("/usr/sbin/scutil")
                    .args(["--get", "LocalHostName"])
                    .output()?;
                String::from_utf8(output.stdout)?
            };
            #[cfg(windows)]
            let hostname = std::env::var("COMPUTERNAME")?;
            format!(
                "{}.local:{port}",
                hostname.trim().trim_end_matches(".local")
            )
        } else {
            authority.clone()
        };
        let token_file = engine.paths.config_home.join("fx-kit/web-token");
        let token = if host == "0.0.0.0" {
            stage::stored_token(&token_file)?
        } else {
            stage::new_token()?
        };
        ensure!(stage::valid_token(&token), "Token Web non valido");
        atomic_json(
            &manifest,
            &json!({"origin":format!("http://{authority}"),"public_origin":format!("http://{public_authority}"),"token":token,"pid":std::process::id(),"runtime":"rust"}),
        )?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(&manifest, fs::Permissions::from_mode(0o600))?;
        }
        let (notify, notices) = crossbeam_channel::unbounded();
        let (command_uploads, uploads) = crossbeam_channel::bounded::<(Request, Access)>(16);
        let (parsed, commands) = crossbeam_channel::bounded(16);
        let audio_folder = engine.paths.root.join("state/loop-audio");
        // Leftovers of an interrupted transfer are scratch files only.
        let _ = fs::remove_dir_all(&audio_folder);
        let kit = engine.paths.root.clone();
        let _ = fs::remove_dir_all(crate::effects::plugin_files::incoming(&kit));
        std::thread::Builder::new()
            .name("FX-Kit HTTP bodies".into())
            .spawn(move || {
                while let Ok((mut request, access)) = uploads.recv() {
                    let value = command_body(&mut request, &audio_folder, &kit)
                        .and_then(|body| {
                            if let CommandBody::Json(command) = &body {
                                ensure!(access.allows(command), "Comando non consentito dal palco");
                            }
                            Ok(body)
                        })
                        .map_err(|e| e.to_string());
                    if parsed.send((request, value)).is_err() {
                        break;
                    }
                }
            })?;
        Ok(Self {
            command_uploads,
            commands,
            transfer_busy: Arc::new(AtomicBool::new(false)),
            imports: crossbeam_channel::unbounded(),
            notices,
            notify,
            server,
            stage: RefCell::new(Stage::new(&engine.paths.config_home)),
            token,
            authority,
            public_authority,
            manifest,
            _lock: lock,
        })
    }
    fn permitted(&self, r: &Request, auth: bool, access: Access) -> bool {
        let Some(host) = header(r, "Host") else {
            return false;
        };
        let stage = self.stage.borrow();
        let local = r.remote_addr().is_some_and(|a| a.ip().is_loopback());
        let host_allowed = match access {
            Access::Stage => stage.host_allowed(host),
            Access::Full => {
                host == self.authority
                    || host == self.public_authority
                    || (!local
                        && host.parse::<std::net::SocketAddr>().is_ok_and(|a| {
                            a.port() == self.server.server_addr().to_ip().unwrap().port()
                        }))
            }
        };
        if !host_allowed {
            return false;
        }
        if let Some(origin) = header(r, "Origin")
            && origin != format!("http://{host}")
        {
            return false;
        }
        let token = match access {
            Access::Full => self.token.as_str(),
            Access::Stage => match stage.token() {
                Some(token) => token,
                None => return false,
            },
        };
        !auth
            || equal_secret(
                header(r, "Authorization").unwrap_or("").as_bytes(),
                format!("Bearer {token}").as_bytes(),
            )
    }
    /// Starts a loop audio transfer; the request is answered by its worker or the import step.
    fn loop_audio(
        &self,
        engine: &mut Engine,
        request: Request,
        number: u16,
        transfer: LoopAudio,
    ) -> std::result::Result<(), Box<(Request, String)>> {
        let plan = match engine.loop_audio_plan(number, matches!(transfer, LoopAudio::Import(_))) {
            Ok(plan) => plan,
            Err(e) => {
                if let LoopAudio::Import(upload) = &transfer {
                    let _ = fs::remove_file(upload);
                }
                return Err(Box::new((request, e.to_string())));
            }
        };
        match transfer {
            LoopAudio::Import(upload) => {
                let done = self.imports.0.clone();
                std::thread::spawn(move || {
                    let wav = crate::loop_audio::scratch(&plan.folder, "wav");
                    let result = crate::loop_audio::prepare_import(&upload, &plan, &wav)
                        .map(|summary| (wav.clone(), summary))
                        .map_err(|e| {
                            let _ = fs::remove_file(&wav);
                            e.to_string()
                        });
                    let _ = fs::remove_file(&upload);
                    let _ = done.send(LoopImport {
                        request,
                        number,
                        result,
                    });
                });
            }
            LoopAudio::Export(format) => {
                let wav = crate::loop_audio::scratch(&plan.folder, "wav");
                if let Err(e) = engine.export_loop_audio(number, &wav) {
                    let _ = fs::remove_file(&wav);
                    return Err(Box::new((request, e.to_string())));
                }
                std::thread::spawn(move || {
                    // The format id was validated when the request was parsed.
                    let extension = crate::loop_audio::format(&format).map_or("wav", |f| f.1);
                    let output = crate::loop_audio::scratch(&plan.folder, extension);
                    match crate::loop_audio::prepare_export(&wav, &format, &output) {
                        Ok(bytes) => {
                            let _ = request.respond(attachment(
                                Response::from_data(bytes),
                                &format!("loop-{number}.{extension}"),
                            ));
                        }
                        Err(e) => json_reply(request, 409, json!({"error":e.to_string()})),
                    }
                    let _ = fs::remove_file(&wav);
                    let _ = fs::remove_file(&output);
                });
            }
        }
        Ok(())
    }
    fn finish_import(&self, engine: &mut Engine, done: LoopImport) {
        let LoopImport {
            request,
            number,
            result,
        } = done;
        let result = result.and_then(|(wav, summary)| {
            let loaded = engine.import_loop_audio(number, &wav);
            let _ = fs::remove_file(&wav);
            loaded.map(|()| summary).map_err(|e| e.to_string())
        });
        match result {
            Ok(summary) => {
                engine.notify(format!("Loop {number} · importato · {summary}"));
                json_reply(request, 200, json!({"ok":true}));
            }
            Err(error) => {
                engine.notify(format!("Loop {number} · {error}"));
                json_reply(request, 409, json!({"error":error}));
            }
        }
    }
    pub fn run(&self, engine: &mut Engine, stop: Arc<AtomicBool>) -> Result<()> {
        while !stop.load(Ordering::Acquire) && !engine.shutdown {
            for _ in 0..8 {
                let Ok((request, value)) = self.commands.try_recv() else {
                    break;
                };
                let result = match value {
                    Ok(CommandBody::CarlaProject { transfer }) => {
                        match engine
                            .effect_controller()
                            .and_then(|effects| effects.carla_project(transfer))
                        {
                            Ok(result) => {
                                std::thread::spawn(move || {
                                    match result.recv_timeout(Duration::from_secs(35)) {
                                        Ok(Ok(Some(bytes))) => {
                                            let _ = request.respond(attachment(
                                                Response::from_data(bytes),
                                                "carla-pre.carxp",
                                            ));
                                        }
                                        Ok(Ok(None)) => {
                                            json_reply(request, 200, json!({"ok":true}))
                                        }
                                        Ok(Err(error)) => {
                                            json_reply(request, 409, json!({"error":error}))
                                        }
                                        Err(_) => json_reply(
                                            request,
                                            503,
                                            json!({"error":"Trasferimento progetto Carla non confermato"}),
                                        ),
                                    }
                                });
                                continue;
                            }
                            Err(error) => Err(error),
                        }
                    }
                    Ok(CommandBody::PluginFile(name)) => {
                        engine.notify(format!("File importato · {name}"));
                        json_reply(request, 200, json!({"ok":true,"name":name}));
                        continue;
                    }
                    Ok(CommandBody::LoopAudio { number, transfer }) => {
                        if let Err(failed) = self.loop_audio(engine, request, number, transfer) {
                            let (request, error) = *failed;
                            engine.notify(error.clone());
                            json_reply(request, 409, json!({"error":error}));
                        }
                        continue;
                    }
                    Ok(CommandBody::Json(value)) => engine.command(value),
                    Err(error) => Err(anyhow::Error::msg(error)),
                };
                match result {
                    Ok(()) => json_reply(request, 200, json!({"ok":true})),
                    Err(e) => {
                        engine.notify(e.to_string());
                        json_reply(request, 409, json!({"error":e.to_string()}));
                    }
                }
                if engine.shutdown {
                    break;
                }
            }
            while let Ok(done) = self.imports.1.try_recv() {
                self.finish_import(engine, done);
            }
            while let Ok(message) = self.notices.try_recv() {
                engine.notify(message);
            }
            if let Err(e) = engine.tick() {
                engine.notify(e.to_string());
            }
            if let Some(request) = self.server.recv_timeout(Duration::from_millis(5))? {
                self.handle(request, engine, Access::Full);
            }
            for _ in 0..4 {
                let request = self.stage.borrow().receive();
                let Some(request) = request else { break };
                self.handle(request, engine, Access::Stage);
            }
        }
        engine.stop()
    }
    fn handle(&self, request: Request, engine: &mut Engine, access: Access) {
        let path = request.url().split('?').next().unwrap_or("").to_owned();
        let method = request.method().as_str().to_owned();
        if !access.serves(&method, &path)
            || !self.permitted(&request, path.starts_with("/api/"), access)
        {
            json_reply(request, 403, json!({"error":"Accesso non consentito"}));
            return;
        }
        if (method == "POST" && path == "/api/command")
            || (matches!(method.as_str(), "GET" | "POST")
                && (path == CARLA_PROJECT_ROUTE || path.starts_with(LOOP_AUDIO_ROUTE)))
            || (method == "POST" && path.starts_with(PLUGIN_FILE_ROUTE))
        {
            if let Err(error) = self.command_uploads.try_send((request, access)) {
                json_reply(
                    error.into_inner().0,
                    409,
                    json!({"error":"Motore occupato: attendi"}),
                );
            }
            return;
        }
        if method == "POST" && ["/api/scene/import", "/api/scene/export"].contains(&path.as_str()) {
            if self
                .transfer_busy
                .compare_exchange(false, true, Ordering::AcqRel, Ordering::Acquire)
                .is_err()
            {
                json_reply(
                    request,
                    409,
                    json!({"error":"Attendi il completamento del trasferimento"}),
                );
                return;
            }
            let root = engine.paths.root.clone();
            let count = engine.config.loops.instances;
            let busy = self.transfer_busy.clone();
            let notify = self.notify.clone();
            // File transfer and archive work must not block JACK supervision or transport requests.
            std::thread::spawn(move || {
                let _guard = TransferGuard(busy);
                transfer(request, &path, &root, count, notify);
            });
            return;
        }
        if method == "GET" && path == "/api/plugins" {
            let paths = engine.paths.clone();
            let preferences = &engine.preferences;
            let marks = json!({"favourites":preferences.favourite_plugins,
                "recent":preferences.recent_plugins});
            // The search opens every new plug-in file: never on this thread.
            std::thread::spawn(move || match crate::effects::plugins::refresh(&paths) {
                Ok(plugins) => {
                    let mut reply = marks;
                    reply["plugins"] = plugins.iter().map(|p| p.view()).collect();
                    json_reply(request, 200, reply);
                }
                Err(error) => json_reply(request, 503, json!({"error":error.to_string()})),
            });
            return;
        }
        let result = (|| -> Result<Option<Value>> {
            if method == "GET" {
                match path.as_str() {
                    "/api/state" => return Ok(Some(serde_json::to_value(engine.snapshot()?)?)),
                    "/api/catalog" => return Ok(Some(serde_json::to_value(engine.catalog()?)?)),
                    "/api/routing" => return Ok(Some(serde_json::to_value(engine.routing()?)?)),
                    "/api/stage" => return Ok(Some(self.stage.borrow().describe()?)),
                    "/locale.js" => return Ok(None),
                    "/" | "/app.js" | "/app.css" | "/icon.png" | "/studiorizzi-logo.png" => {
                        return Ok(None);
                    }
                    _ => bail!("Risorsa non disponibile"),
                }
            }
            ensure!(method == "POST", "Metodo non consentito");
            if let Some(on) = match path.as_str() {
                "/api/stage/on" => Some(true),
                "/api/stage/off" => Some(false),
                _ => None,
            } {
                let mut stage = self.stage.borrow_mut();
                stage.enable(on)?;
                return Ok(Some(stage.describe()?));
            }
            bail!("Comando non disponibile")
        })();
        match result {
            Ok(Some(value)) => json_reply(request, 200, value),
            Ok(None) => {
                let (name, kind) = match path.as_str() {
                    "/" => ("web/index.html", "text/html; charset=utf-8"),
                    "/app.js" => ("web/app.js", "text/javascript; charset=utf-8"),
                    "/app.css" => ("web/app.css", "text/css; charset=utf-8"),
                    "/icon.png" => ("fx-kit.png", "image/png"),
                    "/studiorizzi-logo.png" => ("web/studiorizzi-logo.png", "image/png"),
                    _ => ("", "text/javascript; charset=utf-8"),
                };
                let data = if path == "/locale.js" {
                    let lang = language(request.url());
                    let messages = fs::read(
                        engine
                            .paths
                            .resources
                            .join("runtime/locales")
                            .join(format!("{lang}.json")),
                    )
                    .and_then(|b| {
                        serde_json::from_slice::<Value>(&b).map_err(std::io::Error::other)
                    });
                    let version = std::env::var("FX_KIT_RUNTIME_VERSION")
                        .ok()
                        .filter(|value| !value.trim().is_empty())
                        .or_else(|| {
                            fs::read_to_string(engine.paths.resources.join("VERSION")).ok()
                        });
                    messages.map(|messages| {
                        format!(
                            "window.fxKitLocale = {};",
                            json!({"language":lang,"messages":messages,"version":version.as_deref().map(str::trim),"stage":access == Access::Stage})
                        )
                        .into_bytes()
                    })
                } else {
                    fs::read(engine.paths.resources.join("runtime").join(name)).map(|bytes| {
                        if path == "/" {
                            let lang = language(request.url());
                            String::from_utf8_lossy(&bytes)
                                .replace("lang=\"it\"", &format!("lang=\"{lang}\""))
                                .replace("/locale.js\"", &format!("/locale.js?lang={lang}\""))
                                .into_bytes()
                        } else {
                            bytes
                        }
                    })
                };
                match data {
                    Ok(bytes) => {
                        let _ = request.respond(response(bytes, 200, kind));
                    }
                    Err(_) => json_reply(request, 404, json!({"error":"Risorsa non disponibile"})),
                }
            }
            Err(e) => {
                engine.notify(e.to_string());
                json_reply(request, 409, json!({"error":e.to_string()}));
            }
        }
    }
}
impl Drop for HttpServer {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.manifest);
    }
}
struct TransferGuard(Arc<AtomicBool>);
impl Drop for TransferGuard {
    fn drop(&mut self) {
        self.0.store(false, Ordering::Release);
    }
}
fn transfer(
    mut request: Request,
    path: &str,
    root: &std::path::Path,
    count: u16,
    notify: crossbeam_channel::Sender<String>,
) {
    let result = (|| -> Result<Option<tempfile::NamedTempFile>> {
        let store = fx_kit_core::scenes::SceneStore::new(root)?;
        if path.ends_with("/import") {
            ensure!(
                header(&request, "Transfer-Encoding").is_none(),
                "Trasferimento non supportato"
            );
            ensure!(
                header(&request, "Content-Type")
                    .unwrap_or("")
                    .split(';')
                    .next()
                    == Some("application/octet-stream"),
                "Formato archivio non valido"
            );
            let length = request
                .body_length()
                .context("Lunghezza archivio mancante")?;
            ensure!(
                length > 0 && length as u64 <= 2 * 1024 * 1024 * 1024,
                "Archivio troppo grande"
            );
            let mut upload = tempfile::NamedTempFile::new_in(&store.root)?;
            require_space(&upload, length as u64 + 64 * 1024 * 1024)?;
            let copied = std::io::copy(&mut request.as_reader().take(length as u64), &mut upload)?;
            ensure!(copied == length as u64, "Trasferimento incompleto");
            upload.flush()?;
            store.import(upload.path(), count)?;
            Ok(None)
        } else {
            let value: Value =
                serde_json::from_slice(&body(&mut request, 65536, "application/json")?)?;
            let name = value["name"]
                .as_str()
                .context("Nome salvataggio mancante")?;
            let entry = store
                .entries()?
                .into_iter()
                .find(|e| e.name == name || e.scene == name)
                .context("Salvataggio non disponibile")?;
            let archive = tempfile::NamedTempFile::new_in(&store.root)?;
            store.export(&entry.scene, archive.path(), count)?;
            Ok(Some(archive))
        }
    })();
    match result {
        Ok(Some(archive)) => {
            let response = Response::from_file(match fs::File::open(archive.path()) {
                Ok(file) => file,
                Err(error) => {
                    json_reply(request, 409, json!({"error":error.to_string()}));
                    return;
                }
            });
            let _ = request.respond(attachment(response, "master-loop.fxloop"));
            let _ = notify.send("Esportazione completata".into());
        }
        Ok(None) => {
            json_reply(request, 200, json!({"ok":true}));
            let _ = notify.send("Importazione completata".into());
        }
        Err(error) => {
            let message = error.to_string();
            json_reply(request, 409, json!({"error":message}));
            let _ = notify.send(message);
        }
    }
}

#[cfg(unix)]
fn require_space(file: &tempfile::NamedTempFile, required: u64) -> Result<()> {
    use std::os::fd::AsRawFd;
    let mut info = std::mem::MaybeUninit::<libc::statvfs>::uninit();
    ensure!(
        unsafe { libc::fstatvfs(file.as_file().as_raw_fd(), info.as_mut_ptr()) } == 0,
        "Impossibile verificare lo spazio disponibile"
    );
    let info = unsafe { info.assume_init() };
    let available = (info.f_bavail as u128) * (info.f_frsize as u128);
    ensure!(
        available >= required as u128,
        "Spazio insufficiente per il trasferimento"
    );
    Ok(())
}
#[cfg(windows)]
fn require_space(file: &tempfile::NamedTempFile, required: u64) -> Result<()> {
    use std::{os::windows::ffi::OsStrExt, ptr::null_mut};
    use windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW;
    let path: Vec<u16> = file
        .path()
        .parent()
        .context("Cartella temporanea mancante")?
        .as_os_str()
        .encode_wide()
        .chain([0])
        .collect();
    let mut available = 0;
    if unsafe { GetDiskFreeSpaceExW(path.as_ptr(), &mut available, null_mut(), null_mut()) } == 0 {
        return Err(std::io::Error::last_os_error())
            .context("Impossibile verificare lo spazio disponibile");
    }
    ensure!(
        available >= required,
        "Spazio insufficiente per il trasferimento"
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn token_comparison_checks_every_byte() {
        assert!(equal_secret(b"abc", b"abc"));
        assert!(!equal_secret(b"abc", b"abD"));
        assert!(!equal_secret(b"abc", b"ab"));
    }
}
