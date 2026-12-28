//! Stage access: a second listener on the local network for a phone or tablet.
//! It exists only while the user keeps it on, has its own revocable token, and
//! serves the stage view with a closed list of commands: never files, routings,
//! settings or the engine's shutdown.
use anyhow::{Context, Result};
use serde_json::{Value, json};
use std::{
    fs,
    io::Write,
    net::{IpAddr, UdpSocket},
    path::{Path, PathBuf},
};
use tiny_http::Server;

/// Kept fixed so that a phone's bookmark stays valid; another one when busy.
const PORT: u16 = 17891;

/// Who sent a request: the whole interface, or the stage view.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Access {
    Full,
    Stage,
}
impl Access {
    pub fn allows(self, command: &Value) -> bool {
        self == Access::Full
            || matches!(
                command["kind"].as_str(),
                Some("context" | "chocolate" | "engine-start")
            )
    }
    pub fn serves(self, method: &str, path: &str) -> bool {
        self == Access::Full
            || matches!(
                (method, path),
                (
                    "GET",
                    "/" | "/app.js"
                        | "/app.css"
                        | "/locale.js"
                        | "/icon.png"
                        | "/api/state"
                        | "/api/catalog"
                ) | ("POST", "/api/command")
            )
    }
}

/// The token kept in a private file, created on first use.
pub fn stored_token(file: &Path) -> Result<String> {
    if file.exists() {
        return Ok(fs::read_to_string(file)?.trim().to_owned());
    }
    let token = new_token()?;
    fs::create_dir_all(file.parent().context("Percorso token non valido")?)?;
    let mut options = fs::OpenOptions::new();
    options.create_new(true).write(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut f = options.open(file)?;
    writeln!(f, "{token}")?;
    f.sync_all()?;
    Ok(token)
}
pub fn new_token() -> Result<String> {
    let mut bytes = [0u8; 32];
    getrandom::fill(&mut bytes).context("Generazione token Web non riuscita")?;
    Ok(bytes.iter().map(|b| format!("{b:02x}")).collect())
}
pub fn valid_token(token: &str) -> bool {
    (43..=64).contains(&token.len())
        && token
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
}

struct Listener {
    server: Server,
    token: String,
    port: u16,
}
pub struct Stage {
    /// Its presence is the user's choice: on again at the next start.
    file: PathBuf,
    listener: Option<Listener>,
}
impl Stage {
    pub fn new(config_home: &Path) -> Self {
        let mut stage = Self {
            file: config_home.join("fx-kit/stage-token"),
            listener: None,
        };
        if stage.file.exists()
            && let Err(e) = stage.open()
        {
            eprintln!("Accesso da palco non disponibile: {e:#}");
        }
        stage
    }
    fn open(&mut self) -> Result<()> {
        if self.listener.is_some() {
            return Ok(());
        }
        let mut token = stored_token(&self.file)?;
        if !valid_token(&token) {
            fs::remove_file(&self.file)?;
            token = stored_token(&self.file)?;
        }
        let server = Server::http(("0.0.0.0", PORT))
            .or_else(|_| Server::http(("0.0.0.0", 0)))
            .map_err(|e| anyhow::anyhow!("{e}"))?;
        let port = server
            .server_addr()
            .to_ip()
            .context("Indirizzo HTTP non disponibile")?
            .port();
        self.listener = Some(Listener {
            server,
            token,
            port,
        });
        Ok(())
    }
    /// Off closes the port and forgets the token: every phone must scan again.
    pub fn enable(&mut self, on: bool) -> Result<()> {
        if on {
            return self.open();
        }
        self.listener = None;
        if self.file.exists() {
            fs::remove_file(&self.file)?;
        }
        Ok(())
    }
    pub fn receive(&self) -> Option<tiny_http::Request> {
        self.listener.as_ref()?.server.try_recv().ok().flatten()
    }
    pub fn token(&self) -> Option<&str> {
        self.listener.as_ref().map(|l| l.token.as_str())
    }
    /// Numeric addresses only: a page of another site made to resolve to this
    /// machine would carry that site's name.
    pub fn host_allowed(&self, host: &str) -> bool {
        self.listener.as_ref().is_some_and(|l| {
            host.parse::<std::net::SocketAddrV4>()
                .is_ok_and(|a| a.port() == l.port)
        })
    }
    /// What the interface shows: the address and its QR code.
    pub fn describe(&self) -> Result<Value> {
        let Some(listener) = &self.listener else {
            return Ok(json!({"enabled":false}));
        };
        let Some(address) = lan_address() else {
            return Ok(json!({"enabled":true,"url":null}));
        };
        let origin = format!("http://{address}:{}", listener.port);
        let url = format!("{origin}/#{}", listener.token);
        let (size, path) = qr(&url)?;
        Ok(json!({"enabled":true,"origin":origin,"url":url,"qr":{"size":size,"path":path}}))
    }
}
/// This machine's address on the network of its default route. Connecting a
/// UDP socket only picks the route: nothing is sent. Without a default route
/// (a Raspberry that makes its own Wi-Fi network) the network it serves.
fn lan_address() -> Option<IpAddr> {
    let route = || {
        let socket = UdpSocket::bind("0.0.0.0:0").ok()?;
        socket.connect("192.0.2.1:9").ok()?;
        let address = socket.local_addr().ok()?.ip();
        (!address.is_loopback() && !address.is_unspecified()).then_some(address)
    };
    #[cfg(unix)]
    return route().or_else(|| interface_addresses().into_iter().next().map(IpAddr::V4));
    #[cfg(not(unix))]
    route()
}
/// Private IPv4 addresses of the active interfaces.
#[cfg(unix)]
fn interface_addresses() -> Vec<std::net::Ipv4Addr> {
    let mut first: *mut libc::ifaddrs = std::ptr::null_mut();
    let mut found = vec![];
    // SAFETY: getifaddrs fills a list that stays valid until freeifaddrs; an
    // AF_INET entry holds a sockaddr_in.
    unsafe {
        if libc::getifaddrs(&mut first) != 0 {
            return found;
        }
        let mut next = first;
        while let Some(entry) = next.as_ref() {
            next = entry.ifa_next;
            let up = entry.ifa_flags & libc::IFF_RUNNING as libc::c_uint != 0;
            if up
                && !entry.ifa_addr.is_null()
                && i32::from((*entry.ifa_addr).sa_family) == libc::AF_INET
            {
                let address = entry.ifa_addr.cast::<libc::sockaddr_in>().read_unaligned();
                found.push(std::net::Ipv4Addr::from(u32::from_be(
                    address.sin_addr.s_addr,
                )));
            }
        }
        libc::freeifaddrs(first);
    }
    found.retain(|a| a.is_private());
    found
}
/// Side in modules and the dark ones as an SVG path.
fn qr(text: &str) -> Result<(i32, String)> {
    let code = qrcodegen::QrCode::encode_text(text, qrcodegen::QrCodeEcc::Medium)
        .map_err(|e| anyhow::anyhow!("QR: {e}"))?;
    let size = code.size();
    let mut path = String::new();
    for y in 0..size {
        let mut x = 0;
        while x < size {
            let start = x;
            while x < size && code.get_module(x, y) {
                x += 1;
            }
            if x > start {
                let width = x - start;
                path += &format!("M{start} {y}h{width}v1h-{width}z");
            }
            x += 1;
        }
    }
    Ok((size, path))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[cfg(unix)]
    #[test]
    fn interface_addresses_are_private() {
        assert!(interface_addresses().iter().all(|a| !a.is_loopback()));
    }
    #[test]
    fn the_stage_runs_only_its_own_commands() {
        for kind in ["context", "chocolate", "engine-start"] {
            assert!(Access::Stage.allows(&json!({"kind":kind})), "{kind}");
        }
        for kind in [
            "shutdown",
            "loop-volume",
            "engine-stop",
            "effect",
            "scene",
            "routing",
            "device",
            "audio-cards",
            "",
        ] {
            assert!(!Access::Stage.allows(&json!({"kind":kind})), "{kind}");
            assert!(Access::Full.allows(&json!({"kind":kind})));
        }
        assert!(!Access::Stage.allows(&json!(null)));
        assert!(Access::Stage.serves("GET", "/api/state"));
        for path in [
            "/api/routing",
            "/api/plugins",
            "/api/stage",
            "/api/carla/project/pre",
            "/api/scene/export",
            "/api/loop/audio/1",
        ] {
            assert!(!Access::Stage.serves("GET", path), "{path}");
            assert!(!Access::Stage.serves("POST", path), "{path}");
        }
    }
    #[test]
    fn switching_off_forgets_the_token() {
        let folder = tempfile::tempdir().unwrap();
        let mut stage = Stage::new(folder.path());
        assert_eq!(stage.describe().unwrap(), json!({"enabled":false}));
        stage.enable(true).unwrap();
        let first = stage.token().unwrap().to_owned();
        assert!(valid_token(&first));
        let port = stage.listener.as_ref().unwrap().port;
        assert!(stage.host_allowed(&format!("192.168.1.6:{port}")));
        assert!(!stage.host_allowed(&format!("example.com:{port}")));
        assert!(!stage.host_allowed("192.168.1.6:1"));
        drop(stage);
        let mut stage = Stage::new(folder.path());
        assert_eq!(stage.token(), Some(first.as_str()));
        stage.enable(false).unwrap();
        assert!(stage.token().is_none() && !stage.file.exists());
        stage.enable(true).unwrap();
        assert_ne!(stage.token(), Some(first.as_str()));
    }
    #[test]
    fn the_code_draws_every_dark_module() {
        let text = "http://192.168.1.6:17891/#0123456789abcdef";
        let (size, path) = qr(text).unwrap();
        let code = qrcodegen::QrCode::encode_text(text, qrcodegen::QrCodeEcc::Medium).unwrap();
        let dark = (0..size)
            .flat_map(|y| (0..size).map(move |x| (x, y)))
            .filter(|(x, y)| code.get_module(*x, *y))
            .count();
        let drawn: usize = path
            .split('h')
            .skip(1)
            .step_by(2)
            .map(|p| p.split('v').next().unwrap().parse::<usize>().unwrap())
            .sum();
        assert_eq!(dark, drawn);
    }
}
