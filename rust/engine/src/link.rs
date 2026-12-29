//! The link with IntervalsMaster. FX-Kit opens every connection, so no port is
//! exposed: one thread waits for what the account asks, another tells the
//! progress and delivers the takes. The engine only exchanges messages with them.
use anyhow::{Context, Result, bail, ensure};
use crossbeam_channel::{Receiver, Sender, unbounded};
use fx_kit_core::{
    api::{DawRequest, LinkState},
    scenes::atomic_json,
};
use reqwest::{Url, blocking::Client};
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};
use std::{
    fs,
    path::{Path, PathBuf},
    sync::{
        Arc, Mutex,
        atomic::{AtomicBool, Ordering},
    },
    time::{Duration, Instant},
};

const SITE: &str = "https://intervalsmaster.com";
/// Another address, for the trials on this computer.
const SITE_VARIABLE: &str = "FX_KIT_INTERVALSMASTER";
/// The site answers within 20 seconds even when there is nothing new.
const PATIENCE: Duration = Duration::from_secs(40);
const UPLOAD: Duration = Duration::from_secs(300);
const PACE: Duration = Duration::from_millis(400);
const HEARTBEAT: Duration = Duration::from_secs(15);

/// What the account asks. Nothing else of FX-Kit can be reached from there.
#[derive(Debug, Clone, PartialEq, Deserialize)]
#[serde(tag = "op", rename_all = "kebab-case")]
pub enum Order {
    Record { request: i64 },
    Stop { request: i64 },
    BaseVolume { request: i64, db: f64 },
}
#[derive(Debug)]
pub enum Event {
    Linked,
    /// The account or this program ended the link.
    Unlinked(Option<String>),
    Request(Option<(i64, DawRequest)>),
    Base(i64, PathBuf),
    Order(Order),
    Sent {
        request: i64,
        take: usize,
        number: i64,
    },
    Lost(String),
}
#[derive(Clone, Serialize, Deserialize)]
struct Account {
    site: String,
    token: String,
}
#[derive(Default)]
struct Shared {
    news: Value,
    online: bool,
}
struct Channel {
    account: Account,
    shared: Arc<Mutex<Shared>>,
    stop: Arc<AtomicBool>,
}
/// The account of an accepted code, or why it was refused.
type Paired = std::result::Result<Account, String>;
pub struct Link {
    file: PathBuf,
    folder: PathBuf,
    channel: Option<Channel>,
    /// Where the next code is sent.
    site: String,
    pairing: bool,
    error: Option<String>,
    events: (Sender<Event>, Receiver<Event>),
    paired: (Sender<Paired>, Receiver<Paired>),
}

fn address(site: &str) -> Result<Url> {
    let url = Url::parse(site)?;
    let local = matches!(url.host_str(), Some("127.0.0.1" | "localhost" | "[::1]"));
    ensure!(
        url.scheme() == "https" || url.scheme() == "http" && local,
        "Indirizzo del sito non valido: serve https://"
    );
    Ok(url)
}
/// The address as written by a person: the scheme may be missing, a page is dropped.
fn origin(site: &str) -> Result<String> {
    let full = if site.contains("://") {
        site.to_owned()
    } else {
        format!("https://{site}")
    };
    let url = address(&full)
        .map_err(|_| anyhow::anyhow!("Indirizzo del sito non valido: serve https://"))?;
    Ok(url.origin().ascii_serialization())
}
fn client() -> Result<Client> {
    // A redirect would carry the credential to another address.
    Ok(Client::builder()
        .redirect(reqwest::redirect::Policy::none())
        .connect_timeout(Duration::from_secs(8))
        .timeout(PATIENCE)
        .build()?)
}

/// Takes waiting to be delivered, oldest first; they survive a restart.
fn waiting(folder: &Path) -> Vec<PathBuf> {
    let mut files: Vec<_> = fs::read_dir(folder)
        .into_iter()
        .flatten()
        .flatten()
        .map(|entry| entry.path())
        .filter(|path| path.extension().is_some_and(|e| e == "wav") && parts(path).is_some())
        .collect();
    files.sort_by_key(|path| parts(path));
    files
}
/// Request and position of a waiting take, from its name.
fn parts(path: &Path) -> Option<(i64, usize)> {
    let mut parts = path.file_stem()?.to_str()?.split('-');
    Some((parts.next()?.parse().ok()?, parts.next()?.parse().ok()?))
}
pub fn outgoing(folder: &Path, request: i64, take: usize) -> PathBuf {
    let unique = uuid::Uuid::new_v4().simple();
    folder.join(format!("{request}-{take}-{unique}.wav"))
}

impl Link {
    pub fn new(config: &Path, state: &Path) -> Self {
        let mut link = Self {
            file: config.join("fx-kit/intervalsmaster.json"),
            folder: state.join("daw-outbox"),
            channel: None,
            site: std::env::var(SITE_VARIABLE).unwrap_or_else(|_| SITE.into()),
            pairing: false,
            error: None,
            events: unbounded(),
            paired: unbounded(),
        };
        let stored = fs::read(&link.file).ok();
        if let Some(account) = stored.and_then(|raw| serde_json::from_slice(&raw).ok()) {
            link.open(account);
        }
        link
    }
    pub fn folder(&self) -> &Path {
        &self.folder
    }
    pub fn view(&self) -> LinkState {
        LinkState {
            site: self
                .channel
                .as_ref()
                .map_or(&self.site, |c| &c.account.site)
                .clone(),
            linked: self.channel.is_some(),
            online: self
                .channel
                .as_ref()
                .is_some_and(|c| c.shared.lock().is_ok_and(|s| s.online)),
            pairing: self.pairing,
            error: self.error.clone(),
            waiting: if self.channel.is_some() {
                waiting(&self.folder).len()
            } else {
                0
            },
        }
    }
    /// The code is checked in the background: the engine never waits for a network.
    pub fn pair(&mut self, code: &str, site: Option<&str>) -> Result<()> {
        let code = code.trim().to_owned();
        ensure!(
            !code.is_empty() && code.len() <= 40,
            "Scrivi il codice mostrato da IntervalsMaster"
        );
        ensure!(!self.pairing, "Collegamento già in corso");
        let site = match site.map(str::trim).filter(|site| !site.is_empty()) {
            Some(site) => origin(site)?,
            None => self.site.clone(),
        };
        address(&site)?;
        self.site.clone_from(&site);
        (self.pairing, self.error) = (true, None);
        let done = self.paired.0.clone();
        std::thread::Builder::new()
            .name("FX-Kit pairing".into())
            .spawn(move || {
                let _ = done.send(exchange(site, &code).map_err(|e| e.to_string()));
            })?;
        Ok(())
    }
    pub fn unlink(&mut self) {
        let Some(channel) = self.close() else { return };
        let _ = std::thread::Builder::new()
            .name("FX-Kit unlink".into())
            .spawn(move || {
                if let (Ok(http), Ok(url)) = (client(), channel.account.url("unlink")) {
                    let _ = http.post(url).bearer_auth(channel.account.token).send();
                }
            });
    }
    fn close(&mut self) -> Option<Channel> {
        let _ = fs::remove_file(&self.file);
        let channel = self.channel.take()?;
        channel.stop.store(true, Ordering::Relaxed);
        // Nothing said on the old link concerns the next one.
        self.events = unbounded();
        Some(channel)
    }
    fn keep(&mut self, account: Account) -> Result<()> {
        self.close();
        for path in waiting(&self.folder) {
            let _ = fs::remove_file(path);
        }
        // The staged file is private to the user from its creation.
        atomic_json(&self.file, &account)?;
        self.open(account);
        Ok(())
    }
    fn open(&mut self, account: Account) {
        let shared = Arc::<Mutex<Shared>>::default();
        let stop = Arc::<AtomicBool>::default();
        let worker = Worker {
            account: account.clone(),
            shared: shared.clone(),
            stop: stop.clone(),
            events: self.events.0.clone(),
            folder: self.folder.clone(),
        };
        let teller = worker.clone();
        let started = std::thread::Builder::new()
            .name("FX-Kit link".into())
            .spawn(move || worker.hear())
            .and_then(|_| {
                std::thread::Builder::new()
                    .name("FX-Kit link takes".into())
                    .spawn(move || teller.tell())
            });
        match started {
            Ok(_) => {
                self.channel = Some(Channel {
                    account,
                    shared,
                    stop,
                })
            }
            Err(error) => {
                stop.store(true, Ordering::Relaxed);
                self.error = Some(error.to_string());
            }
        }
    }
    /// What happened since the last call.
    pub fn poll(&mut self) -> Vec<Event> {
        let mut events = vec![];
        if let Ok(result) = self.paired.1.try_recv() {
            self.pairing = false;
            match result.map(|account| self.keep(account)) {
                Ok(Ok(())) => events.push(Event::Linked),
                Ok(Err(error)) => self.error = Some(error.to_string()),
                Err(error) => self.error = Some(error),
            }
        }
        events.extend(self.events.1.try_iter());
        if let Some(Event::Unlinked(reason)) =
            events.iter().find(|e| matches!(e, Event::Unlinked(_)))
        {
            self.error = reason.clone();
            self.close();
        }
        events
    }
    /// The state shown in IntervalsMaster; the thread sends it when it changes.
    pub fn tell(&self, news: impl FnOnce() -> Value) {
        if let Some(channel) = &self.channel {
            // Before the lock: the news may read the state of this link.
            let news = news();
            if let Ok(mut shared) = channel.shared.lock() {
                shared.news = news;
            }
        }
    }
}
impl Drop for Link {
    fn drop(&mut self) {
        if let Some(channel) = &self.channel {
            channel.stop.store(true, Ordering::Relaxed);
        }
    }
}
impl Account {
    fn url(&self, action: &str) -> Result<Url> {
        Ok(address(&self.site)?.join(&format!("/fx-kit/device/{action}"))?)
    }
}
fn exchange(site: String, code: &str) -> Result<Account> {
    let account = Account {
        site,
        token: String::new(),
    };
    let name = std::env::var("HOSTNAME")
        .ok()
        .or_else(|| fs::read_to_string("/etc/hostname").ok())
        .or_else(|| std::env::var("COMPUTERNAME").ok());
    let name = name.unwrap_or_default().trim().to_owned();
    let reply = client()?
        .post(account.url("pair")?)
        .json(&json!({"code": code, "name": name}))
        .send()
        .map_err(|_| anyhow::anyhow!("IntervalsMaster non raggiungibile: controlla Internet"))?;
    match reply.status().as_u16() {
        200 => {}
        403 => bail!("Codice errato o scaduto: creane uno nuovo in IntervalsMaster"),
        429 => bail!("Troppi tentativi: riprova tra qualche minuto"),
        status => bail!("IntervalsMaster ha risposto con l’errore {status}"),
    }
    let token = reply.json::<Value>()?["token"].as_str().map(str::to_owned);
    Ok(Account {
        token: token.context("Risposta non valida")?,
        ..account
    })
}

#[derive(Clone)]
struct Worker {
    account: Account,
    shared: Arc<Mutex<Shared>>,
    stop: Arc<AtomicBool>,
    events: Sender<Event>,
    folder: PathBuf,
}
#[derive(Deserialize)]
struct Heard {
    after: u64,
    commands: Vec<Value>,
    request: Option<Asked>,
}
#[derive(Deserialize)]
struct Asked {
    id: i64,
    #[serde(flatten)]
    request: DawRequest,
    base: bool,
}
impl Worker {
    fn stopped(&self) -> bool {
        self.stop.load(Ordering::Relaxed)
    }
    fn online(&self, online: bool) {
        if let Ok(mut shared) = self.shared.lock() {
            shared.online = online;
        }
    }
    fn say(&self, event: Event) {
        if !self.stopped() {
            let _ = self.events.send(event);
        }
    }
    fn pause(&self, time: Duration) {
        let until = Instant::now() + time;
        while !self.stopped() && Instant::now() < until {
            std::thread::sleep(Duration::from_millis(50));
        }
    }
    fn ended(&self) {
        self.online(false);
        self.say(Event::Unlinked(Some(
            "Il collegamento è stato tolto da IntervalsMaster".into(),
        )));
        self.stop.store(true, Ordering::Relaxed);
    }
    fn hear(self) {
        let Ok(http) = client() else { return };
        let (mut after, mut known, mut base) = (0u64, None::<i64>, false);
        let mut wait = Duration::from_secs(1);
        while !self.stopped() {
            let reply = self.account.url("listen").and_then(|url| {
                Ok(http
                    .post(url)
                    .bearer_auth(&self.account.token)
                    .json(&json!({"after": after, "request": known, "base": base}))
                    .send()?)
            });
            if self.stopped() {
                return;
            }
            let heard = match reply {
                Ok(reply) if reply.status() == 401 => return self.ended(),
                Ok(reply) if reply.status().is_success() => reply.json::<Heard>().ok(),
                _ => None,
            };
            let Some(heard) = heard else {
                self.online(false);
                self.pause(wait);
                wait = (wait * 2).min(Duration::from_secs(30));
                continue;
            };
            self.online(true);
            wait = Duration::from_secs(1);
            after = heard.after;
            let now = heard.request.as_ref().map(|asked| asked.id);
            if now != known {
                (known, base) = (now, false);
                let request = heard.request.as_ref();
                self.say(Event::Request(request.map(|a| (a.id, a.request.clone()))));
            }
            // The backing comes before the order to record over it.
            if let Some(asked) = heard.request.filter(|asked| asked.base && !base) {
                match self.backing(&http, asked.id) {
                    Ok(Some(file)) => self.say(Event::Base(asked.id, file)),
                    Ok(None) => {}
                    Err(error) => self.say(Event::Lost(format!("Base non ricevuta: {error}"))),
                }
                base = true;
            }
            for order in heard.commands {
                if let Ok(order) = serde_json::from_value(order) {
                    self.say(Event::Order(order));
                }
            }
        }
    }
    fn backing(&self, http: &Client, request: i64) -> Result<Option<PathBuf>> {
        let url = self.account.url("base")?;
        for attempt in 0..3 {
            let reply = http
                .get(url.clone())
                .bearer_auth(&self.account.token)
                .timeout(UPLOAD)
                .send();
            match reply {
                Ok(mut reply) if reply.status().is_success() => {
                    fs::create_dir_all(&self.folder)?;
                    let path = self.folder.join(format!("base-{request}.part"));
                    let mut file = fs::File::create(&path)?;
                    if reply.copy_to(&mut file).is_ok() {
                        return Ok(Some(path));
                    }
                }
                Ok(reply) if matches!(reply.status().as_u16(), 404 | 410) => return Ok(None),
                _ => {}
            }
            self.pause(Duration::from_secs(1 << attempt));
        }
        bail!("connessione interrotta")
    }
    fn tell(self) {
        let Ok(http) = client() else { return };
        let (mut told, mut last) = (Value::Null, None::<Instant>);
        let mut retry = (Instant::now(), Duration::from_secs(1));
        while !self.stopped() {
            if Instant::now() >= retry.0 {
                match self.deliver(&http) {
                    Ok(()) => retry.1 = Duration::from_secs(1),
                    Err(_) => {
                        retry.0 = Instant::now() + retry.1;
                        retry.1 = (retry.1 * 2).min(Duration::from_secs(30));
                    }
                }
            }
            let news = self.shared.lock().map(|s| s.news.clone());
            let news = news.unwrap_or_default();
            let due = last.is_none_or(|last| last.elapsed() >= HEARTBEAT);
            if !news.is_null() && (news != told || due) {
                let sent = self.account.url("state").and_then(|url| {
                    Ok(http
                        .post(url)
                        .bearer_auth(&self.account.token)
                        .json(&news)
                        .send()?)
                });
                if sent.is_ok_and(|reply| reply.status().is_success()) {
                    (told, last) = (news, Some(Instant::now()));
                } else {
                    self.pause(Duration::from_secs(2));
                }
            }
            self.pause(PACE);
        }
    }
    /// A take leaves the folder only once the site has it, or refuses it for good.
    fn deliver(&self, http: &Client) -> Result<()> {
        for path in waiting(&self.folder) {
            if self.stopped() {
                return Ok(());
            }
            let Some((request, take)) = parts(&path) else {
                continue;
            };
            let mut url = self.account.url("take")?;
            url.set_query(Some(&format!("request={request}")));
            let reply = http
                .post(url)
                .bearer_auth(&self.account.token)
                .header("Content-Type", "audio/wav")
                .timeout(UPLOAD)
                .body(fs::read(&path)?)
                .send()?;
            match reply.status().as_u16() {
                200 => {
                    let number = reply.json::<Value>()?["number"].as_i64();
                    let number = number.context("Risposta non valida")?;
                    fs::remove_file(&path)?;
                    self.say(Event::Sent {
                        request,
                        take,
                        number,
                    });
                }
                410 => {
                    fs::remove_file(&path)?;
                    self.say(Event::Lost("La DAW non aspetta più questa ripresa".into()));
                }
                413 | 422 => {
                    fs::remove_file(&path)?;
                    let reason = reply.json::<Value>().unwrap_or_default();
                    let reason = reason["detail"].as_str().unwrap_or("").to_owned();
                    self.say(Event::Lost(format!("Ripresa rifiutata. {reason}")));
                }
                status => bail!("{status}"),
            }
        }
        Ok(())
    }
}
