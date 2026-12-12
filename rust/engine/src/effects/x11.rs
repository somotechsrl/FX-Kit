//! Private X11 transport for vendor editor readback. The desktop clipboard is never accessed.
use crate::processes::OwnedProcess;
use anyhow::{Context, Result, bail, ensure};
use std::{
    collections::BTreeSet,
    fs,
    os::unix::net::UnixStream,
    path::{Path, PathBuf},
    process::Command,
    time::{Duration, Instant},
};
use x11rb::{
    COPY_FROM_PARENT, CURRENT_TIME, NONE,
    connection::Connection,
    protocol::{Event, xproto::*, xtest::ConnectionExt as _},
    rust_connection::{DefaultStream, RustConnection},
    wrapper::ConnectionExt as _,
};
fn atom(connection: &RustConnection, name: &str) -> Result<Atom> {
    Ok(connection
        .intern_atom(false, name.as_bytes())?
        .reply()?
        .atom)
}
fn property(
    connection: &RustConnection,
    window: Window,
    name: &str,
    kind: Atom,
) -> Result<Vec<u8>> {
    Ok(connection
        .get_property(false, window, atom(connection, name)?, kind, 0, 65536)?
        .reply()?
        .value)
}
fn windows(connection: &RustConnection, root: Window) -> Result<Vec<Window>> {
    let property = connection
        .get_property(
            false,
            root,
            atom(connection, "_NET_CLIENT_LIST")?,
            AtomEnum::WINDOW,
            0,
            4096,
        )?
        .reply()?;
    if let Some(values) = property.value32() {
        let values = values.collect::<Vec<_>>();
        if !values.is_empty() {
            return Ok(values);
        }
    }
    Ok(connection.query_tree(root)?.reply()?.children)
}
pub struct Display {
    server: OwnedProcess,
    wm: OwnedProcess,
    pub name: String,
    pub authority: PathBuf,
    pub connection: RustConnection,
    root: Window,
    receiver: Window,
    host: Option<(RustConnection, Window, Window)>,
    cookie: uuid::Uuid,
}
impl Display {
    pub fn start(root: &Path, log: &Path, title: &str) -> Result<Self> {
        fs::create_dir_all(root)?;
        let authority = root.join("display.auth");
        let cookie = uuid::Uuid::new_v4();
        use std::os::unix::fs::OpenOptionsExt;
        let _ = fs::OpenOptions::new()
            .create(true)
            .truncate(true)
            .write(true)
            .mode(0o600)
            .open(&authority)?;
        let host = if std::env::var_os("DISPLAY").is_some() {
            Some(x11rb::connect(None)?)
        } else {
            None
        };
        let before = if let Some((connection, screen)) = &host {
            windows(connection, connection.setup().roots[*screen].root)?
                .into_iter()
                .collect::<BTreeSet<_>>()
        } else {
            BTreeSet::new()
        };
        let number = (130..250)
            .find(|n| {
                !Path::new(&format!("/tmp/.X11-unix/X{n}")).exists()
                    && !Path::new(&format!("/tmp/.X{n}-lock")).exists()
            })
            .context("Nessun display X libero")?;
        let name = format!(":{number}");
        ensure!(
            Command::new("xauth")
                .args(["-f"])
                .arg(&authority)
                .args(["add", &name, ".", &cookie.simple().to_string()])
                .status()?
                .success(),
            "Preparazione autorizzazione X non riuscita"
        );
        let mut command = Command::new(if host.is_some() { "Xephyr" } else { "Xvfb" });
        command.arg(&name);
        if host.is_some() {
            command.args([
                "-screen",
                "1200x850",
                "-resizeable",
                "-no-host-grab",
                "-title",
                title,
            ]);
        } else {
            command.args(["-screen", "0", "1200x850x24"]);
        }
        command
            .args(["-nolisten", "tcp", "-auth"])
            .arg(&authority)
            .arg("-noreset");
        let mut server = OwnedProcess::spawn(&mut command, "ToneLib private X server", log)?;
        let deadline = Instant::now() + Duration::from_secs(5);
        let connection = loop {
            ensure!(server.alive(), "Server X privato non avviato");
            if let Ok(stream) = UnixStream::connect(format!("/tmp/.X11-unix/X{number}")) {
                let (stream, _) = DefaultStream::from_unix_stream(stream)?;
                if let Ok(connection) = RustConnection::connect_to_stream_with_auth_info(
                    stream,
                    0,
                    b"MIT-MAGIC-COOKIE-1".to_vec(),
                    cookie.as_bytes().to_vec(),
                ) {
                    break connection;
                }
            }
            ensure!(Instant::now() < deadline, "Avvio display X scaduto");
            std::thread::sleep(Duration::from_millis(30));
        };
        let xroot = connection.setup().roots[0].root;
        let receiver = connection.generate_id()?;
        connection
            .create_window(
                COPY_FROM_PARENT as u8,
                receiver,
                xroot,
                -10,
                -10,
                1,
                1,
                0,
                WindowClass::INPUT_OUTPUT,
                COPY_FROM_PARENT,
                &CreateWindowAux::new().event_mask(EventMask::PROPERTY_CHANGE),
            )?
            .check()?;
        let config = root.join("openbox.xml");
        fs::write(&config,b"<openbox_config xmlns=\"http://openbox.org/3.4/rc\"><focus><focusNew>yes</focusNew></focus><applications><application class=\"*\"><decor>no</decor></application></applications></openbox_config>")?;
        let mut command = Command::new("openbox");
        command
            .args(["--sm-disable", "--config-file"])
            .arg(&config)
            .env("DISPLAY", &name)
            .env("XAUTHORITY", &authority);
        let wm = OwnedProcess::spawn(&mut command, "ToneLib private window manager", log)?;
        let host = if let Some((connection, screen)) = host {
            let root = connection.setup().roots[screen].root;
            let deadline = Instant::now() + Duration::from_secs(3);
            let window = loop {
                let found = windows(&connection, root)?
                    .into_iter()
                    .filter(|w| !before.contains(w))
                    .find(|w| {
                        property(&connection, *w, "WM_NAME", AtomEnum::STRING.into())
                            .is_ok_and(|v| String::from_utf8_lossy(&v).contains(title))
                    });
                if let Some(window) = found {
                    break window;
                }
                ensure!(
                    Instant::now() < deadline,
                    "Finestra del display privato non trovata"
                );
                std::thread::sleep(Duration::from_millis(30));
            };
            connection
                .change_property32(
                    PropMode::REPLACE,
                    window,
                    atom(&connection, "_MOTIF_WM_HINTS")?,
                    atom(&connection, "_MOTIF_WM_HINTS")?,
                    &[1, 2 | 4 | 8 | 16, 0, 0, 0],
                )?
                .check()?;
            connection.flush()?;
            Some((connection, root, window))
        } else {
            None
        };
        Ok(Self {
            server,
            wm,
            name,
            authority,
            connection,
            root: xroot,
            receiver,
            host,
            cookie,
        })
    }
    pub fn alive(&mut self) -> bool {
        self.server.alive() && self.wm.alive()
    }
    pub fn main_window(&self, pid: u32) -> Result<Window> {
        for window in windows(&self.connection, self.root)? {
            let values = self
                .connection
                .get_property(
                    false,
                    window,
                    atom(&self.connection, "_NET_WM_PID")?,
                    AtomEnum::CARDINAL,
                    0,
                    1,
                )?
                .reply()?;
            if values.value32().and_then(|mut v| v.next()) == Some(pid) {
                return Ok(window);
            }
        }
        bail!("Finestra ToneLib GFX non ancora pronta")
    }
    fn keycode(&self, keysym: u32) -> Result<u8> {
        let setup = self.connection.setup();
        let first = setup.min_keycode;
        let count = setup.max_keycode - first + 1;
        let map = self
            .connection
            .get_keyboard_mapping(first, count)?
            .reply()?;
        for (i, keys) in map
            .keysyms
            .chunks(map.keysyms_per_keycode as usize)
            .enumerate()
        {
            if keys.contains(&keysym) {
                return Ok(first + i as u8);
            }
        }
        bail!("Tasto X11 non disponibile")
    }
    fn keys(&self, keys: &[u32]) -> Result<()> {
        let codes = keys
            .iter()
            .map(|k| self.keycode(*k))
            .collect::<Result<Vec<_>>>()?;
        for code in &codes {
            self.connection
                .xtest_fake_input(KEY_PRESS_EVENT, *code, CURRENT_TIME, self.root, 0, 0, 0)?
                .check()?;
        }
        for code in codes.iter().rev() {
            self.connection
                .xtest_fake_input(KEY_RELEASE_EVENT, *code, CURRENT_TIME, self.root, 0, 0, 0)?
                .check()?;
        }
        self.connection.flush()?;
        Ok(())
    }
    pub fn summary(&self, window: Window, commands: &[Vec<u32>]) -> Result<Option<String>> {
        let focus = self.connection.get_input_focus()?.reply()?.focus;
        if focus != window && focus != self.root && focus > 1 {
            return Ok(None);
        }
        let locks = [0xff7f, 0xffe5, 0xff14]
            .into_iter()
            .filter_map(|k| self.keycode(k).ok())
            .collect::<BTreeSet<_>>();
        let keys = self.connection.query_keymap()?.reply()?.keys;
        if keys.iter().enumerate().any(|(i, byte)| {
            (0..8).any(|bit| byte & (1 << bit) != 0 && !locks.contains(&((i * 8 + bit) as u8)))
        }) {
            return Ok(None);
        }
        self.connection
            .set_input_focus(InputFocus::PARENT, window, CURRENT_TIME)?
            .check()?;
        for combination in commands {
            self.keys(combination)?;
            std::thread::sleep(Duration::from_millis(40));
        }
        while self.connection.poll_for_event()?.is_some() {}
        let clipboard = atom(&self.connection, "CLIPBOARD")?;
        let utf8 = atom(&self.connection, "UTF8_STRING")?;
        let target = atom(&self.connection, "FX_KIT_SUMMARY")?;
        self.connection
            .set_selection_owner(NONE, clipboard, CURRENT_TIME)?
            .check()?;
        self.keys(&[0xffe3, b'c' as u32])?;
        let deadline = Instant::now() + Duration::from_millis(900);
        let mut requested = false;
        while Instant::now() < deadline {
            if !requested
                && self
                    .connection
                    .get_selection_owner(clipboard)?
                    .reply()?
                    .owner
                    != NONE
            {
                self.connection
                    .convert_selection(self.receiver, clipboard, utf8, target, CURRENT_TIME)?
                    .check()?;
                self.connection.flush()?;
                requested = true;
            }
            while let Some(event) = self.connection.poll_for_event()? {
                if let Event::SelectionNotify(event) = event
                    && event.requestor == self.receiver
                    && event.selection == clipboard
                {
                    if event.property == NONE {
                        return Ok(None);
                    }
                    let value = self
                        .connection
                        .get_property(true, self.receiver, target, utf8, 0, 1024 * 1024)?
                        .reply()?
                        .value;
                    let text = String::from_utf8(value)?;
                    return Ok((text.contains("Effects chain:")
                        && text.contains("Generated by ToneLib GFX"))
                    .then_some(text));
                }
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        Ok(None)
    }
    pub fn present(&self) -> Result<()> {
        let (connection, root, window) = self
            .host
            .as_ref()
            .context("Il display grafico non è disponibile in questa sessione headless")?;
        connection.map_window(*window)?.check()?;
        let event = ClientMessageEvent::new(
            32,
            *window,
            atom(connection, "_NET_ACTIVE_WINDOW")?,
            [1, CURRENT_TIME, 0, 0, 0],
        );
        connection
            .send_event(
                false,
                *root,
                EventMask::SUBSTRUCTURE_NOTIFY | EventMask::SUBSTRUCTURE_REDIRECT,
                event,
            )?
            .check()?;
        connection.flush()?;
        Ok(())
    }
    pub fn hide(&self) -> Result<()> {
        if let Some((connection, root, window)) = &self.host {
            let event = ClientMessageEvent::new(
                32,
                *window,
                atom(connection, "WM_CHANGE_STATE")?,
                [3, 0, 0, 0, 0],
            );
            connection
                .send_event(
                    false,
                    *root,
                    EventMask::SUBSTRUCTURE_NOTIFY | EventMask::SUBSTRUCTURE_REDIRECT,
                    event,
                )?
                .check()?;
            connection.flush()?;
        }
        Ok(())
    }
}
impl Drop for Display {
    fn drop(&mut self) {
        let _ = self.wm.terminate();
        let _ = self.server.terminate();
        let _ = fs::remove_file(&self.authority);
        let _ = &self.cookie;
    }
}
