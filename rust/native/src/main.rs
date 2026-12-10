//! Native GTK desktop for the Rust migration. No browser, WebKit or Python in this binary.
use anyhow::Result;
use clap::Parser;
use fx_kit_core::{
    api::{self, Catalog, Command, EngineClient, Snapshot},
    context::Context,
};
use gtk::{glib, prelude::*};
use serde_json::json;
use std::{
    cell::{Cell, RefCell},
    path::PathBuf,
    rc::Rc,
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
        mpsc::{self, Receiver, SyncSender, TryRecvError},
    },
    thread,
    time::{Duration, Instant},
};
mod matrix;
mod parameters;
mod post;
mod widgets;
use widgets::*;
#[derive(Parser, Clone)]
#[command(version, about = "FX-Kit native desktop")]
struct Args {
    /// Connect to an existing local engine through its authenticated session manifest.
    #[arg(long)]
    session: Option<PathBuf>,
    /// Open an explicitly labelled offline preview. It never opens audio or MIDI.
    #[arg(long)]
    preview: bool,
    /// Exercise native layout and quit. Implies --preview.
    #[arg(long)]
    smoke: bool,
    #[arg(long)]
    smoke_popups: bool,
    /// Read live state without allowing any audio, MIDI or scene command.
    #[arg(long)]
    read_only: bool,
    /// Exercise the native UI against the existing engine without sending commands.
    #[arg(long)]
    smoke_live: bool,
    #[arg(long, default_value_t = 1180)]
    width: i32,
    #[arg(long)]
    screenshot: Option<PathBuf>,
}
#[derive(Clone)]
enum Request {
    Command(Command),
    Routing,
    RoutingRefresh(SyncSender<std::result::Result<api::Routing, String>>),
    SceneImport(PathBuf),
    SceneExport(String, PathBuf),
}
enum Update {
    Catalog(Catalog),
    Snapshot(Box<Snapshot>),
    Routing(api::Routing),
    Notice(String),
}
#[derive(Clone)]
struct Bus {
    send: SyncSender<Request>,
    read_only: bool,
    status: Rc<dyn Fn(&str)>,
}
impl Bus {
    fn send(&self, r: Request) {
        if self.send.try_send(r).is_err() {
            (self.status)("Motore occupato: ripeti il comando");
        }
    }
    fn confirmed(&self, message: &str, c: Command) {
        if self.read_only {
            self.command(c);
        } else {
            let bus = self.clone();
            confirm(message, move || bus.command(c.clone()));
        }
    }
    fn command(&self, c: Command) {
        if self.read_only {
            (self.status)("Modalità sola lettura");
            return;
        }
        self.send(Request::Command(c));
    }
}
fn network(
    args: &Args,
    events: SyncSender<Update>,
    receive: Receiver<Request>,
    stop: Arc<AtomicBool>,
) {
    let session = args.session.clone();
    thread::spawn(move || {
        let client = match EngineClient::discover(session.as_deref()) {
            Ok(c) => c,
            Err(e) => {
                let _ = events.send(Update::Notice(format!("Connessione non disponibile: {e}")));
                return;
            }
        };
        let mut catalog_at = Instant::now() - Duration::from_secs(2);
        let mut have_catalog = false;
        while !stop.load(Ordering::Relaxed) {
            if !have_catalog && catalog_at.elapsed() > Duration::from_secs(1) {
                catalog_at = Instant::now();
                match client.catalog() {
                    Ok(c) => {
                        have_catalog = true;
                        let _ = events.send(Update::Catalog(c));
                    }
                    Err(e) => {
                        let _ = events.try_send(Update::Notice(e.to_string()));
                    }
                }
            }
            for _ in 0..8 {
                let r = match receive.try_recv() {
                    Ok(v) => v,
                    Err(_) => break,
                };
                let result = match r {
                    Request::Command(c) => client
                        .command(&c)
                        .map(|_| Update::Notice("Comando inviato".into())),
                    Request::Routing => client.routing().map(Update::Routing),
                    Request::RoutingRefresh(reply) => {
                        let _ = reply.try_send(client.routing().map_err(|e| e.to_string()));
                        continue;
                    }
                    Request::SceneImport(path) => client
                        .scene_import(&path)
                        .map(|_| Update::Notice("Importazione completata".into())),
                    Request::SceneExport(name, path) => client
                        .scene_export(&name, &path)
                        .map(|_| Update::Notice("Esportazione completata".into())),
                };
                let _ = events.send(result.unwrap_or_else(|e| Update::Notice(e.to_string())));
            }
            if have_catalog {
                match client.snapshot() {
                    Ok(s) => {
                        let _ = events.try_send(Update::Snapshot(Box::new(s)));
                    }
                    Err(e) => {
                        let _ = events.try_send(Update::Notice(e.to_string()));
                    }
                }
            }
            thread::sleep(Duration::from_millis(120));
        }
    });
}
struct LoopWidgets {
    panel: gtk::Box,
    time: gtk::Label,
    cycle: gtk::DrawingArea,
    volume: gtk::Scale,
    pan: gtk::Scale,
    post: gtk::ToggleButton,
    number: u16,
    progress: Rc<RefCell<fx_kit_core::progress::LoopProgress>>,
    started: Instant,
}
struct Ui {
    window: gtk::ApplicationWindow,
    bus: Bus,
    updating: Rc<Cell<bool>>,
    snapshot: Rc<RefCell<Snapshot>>,
    catalog: Rc<RefCell<Catalog>>,
    status: StatusBar,
    content: gtk::Box,
    loop_grid: gtk::Grid,
    loops: Vec<LoopWidgets>,
    columns: Cell<i32>,
    top: gtk::Grid,
    timing: gtk::Grid,
    effect_controls: gtk::Box,
    drum_panel: gtk::Box,
    master_panel: gtk::Box,
    effect_list: gtk::Box,
    effect_page: Cell<usize>,
    effect_revision: Cell<u64>,
    effect_patch: gtk::Label,
    devices: gtk::DropDown,
    scene: gtk::Entry,
    tempo: gtk::SpinButton,
    bars: gtk::SpinButton,
    intro: gtk::DropDown,
    fills: gtk::DropDown,
    sync: gtk::ToggleButton,
    fade: gtk::SpinButton,
    drum_volume: gtk::SpinButton,
    drum_clock: TransportView,
    master_clock: TransportView,
    kits: gtk::DropDown,
    patterns: gtk::DropDown,
    engine: gtk::Label,
    chocolate_title: gtk::Label,
    gestures: Vec<gtk::Button>,
    chocolate_grid: gtk::Grid,
    last_snapshot: Cell<Instant>,
    preview: bool,
}
fn main() -> Result<()> {
    let args = Args::parse();
    glib::set_prgname(Some("fx-kit-gui"));
    glib::set_application_name("FX-Kit");
    let app = gtk::Application::builder()
        .application_id("net.somotech.FXKit")
        .flags(gtk::gio::ApplicationFlags::NON_UNIQUE)
        .build();
    app.connect_activate(move |app| build(app, args.clone()));
    let code = app.run_with_args::<&str>(&[]);
    if code != glib::ExitCode::SUCCESS {
        anyhow::bail!("Native application exited with {code:?}");
    }
    Ok(())
}
fn build(app: &gtk::Application, args: Args) {
    install_style();
    let window = gtk::ApplicationWindow::builder()
        .application(app)
        .title("FX-Kit")
        .default_width(args.width)
        .default_height(900)
        .build();
    window.set_widget_name("fx-kit-native");
    if args.read_only || args.smoke_live {
        window.set_title(Some("FX-Kit · sola lettura"));
    }
    let root = vbox(8);
    root.set_margin_top(10);
    root.set_margin_bottom(10);
    root.set_margin_start(10);
    root.set_margin_end(10);
    window.set_child(Some(&root));
    let status = StatusBar::new();
    let status_copy = status.clone();
    let last_notice = Rc::new(Cell::new(Instant::now() - Duration::from_secs(10)));
    let notice = last_notice.clone();
    let (send, receive) = mpsc::sync_channel(32);
    let bus = Bus {
        send,
        read_only: args.read_only || args.smoke || args.smoke_live || args.preview,
        status: Rc::new(move |text| {
            status_copy.set(text);
            notice.set(Instant::now());
        }),
    };
    let snapshot = Rc::new(RefCell::new(Snapshot::default()));
    let catalog = Rc::new(RefCell::new(Catalog::default()));
    let updating = Rc::new(Cell::new(false));
    let header = vbox(5);
    let headline = hbox(8);
    let tools = gtk::FlowBox::builder()
        .selection_mode(gtk::SelectionMode::None)
        .min_children_per_line(1)
        .max_children_per_line(5)
        .column_spacing(6)
        .row_spacing(4)
        .homogeneous(false)
        .build();
    header.add_css_class("panel");
    let title = gtk::Label::new(Some("FX-Kit · Rust"));
    title.add_css_class("brand");
    title.set_hexpand(true);
    title.set_halign(gtk::Align::Start);
    headline.append(&title);
    let engine = gtk::Label::new(Some("Motore · disconnesso"));
    headline.append(&engine);
    header.append(&headline);
    for (label, request) in [("Routings", Some(Request::Routing)), ("Tuner", None)] {
        let b = button(label);
        let bus = bus.clone();
        let snap = snapshot.clone();
        b.connect_clicked(move |_| {
            if let Some(r) = &request {
                bus.send(r.clone());
            } else {
                open_tuner(&bus, &snap);
            }
        });
        tools.append(&b);
    }
    for (text, command) in [
        ("Avvia motore", Command::EngineStart),
        ("Ferma motore", Command::EngineStop),
    ] {
        let b = button(text);
        let bus = bus.clone();
        b.connect_clicked(move |_| bus.command(command.clone()));
        tools.append(&b);
    }
    tools.append(&help("FX-Kit", "Chiudere la finestra lascia continuare l’audio. Conferme ed errori compaiono nella barra di stato."));
    header.append(&tools);
    root.append(&header);
    let scroll = gtk::ScrolledWindow::builder()
        .hscrollbar_policy(gtk::PolicyType::Never)
        .vscrollbar_policy(gtk::PolicyType::Automatic)
        .vexpand(true)
        .build();
    root.append(&scroll);
    let content = vbox(8);
    scroll.set_child(Some(&content));
    content.set_sensitive(false);
    let top = gtk::Grid::builder()
        .column_spacing(8)
        .row_spacing(8)
        .column_homogeneous(true)
        .build();
    content.append(&top);
    let drum_panel = panel("Batteria", &bus, Context::Name("drums".into()));
    let master_panel = panel("Master Loop Control", &bus, Context::Number(0));
    top.attach(&drum_panel, 0, 0, 1, 1);
    top.attach(&master_panel, 1, 0, 1, 1);
    let choices = gtk::Grid::builder()
        .column_spacing(8)
        .row_spacing(4)
        .column_homogeneous(false)
        .build();
    drum_panel.append(&choices);
    let kits = dropdown(&[]);
    let patterns = dropdown(&[]);
    field(&choices, "Kit", &kits, 0, 0, 1);
    field(&choices, "Groove", &patterns, 1, 0, 2);
    let timing = gtk::Grid::builder()
        .column_spacing(8)
        .row_spacing(4)
        .column_homogeneous(false)
        .build();
    drum_panel.append(&timing);
    let tempo = spin(30., 240., 1.);
    let bars = spin(1., 32., 1.);
    let intro = dropdown(&["No", "1 battuta", "2 battute"]);
    let fills = dropdown(&[
        "No", "2 batt.", "4 batt.", "8 batt.", "12 batt.", "16 batt.",
    ]);
    let sync = gtk::ToggleButton::with_label("Sync");
    sync.set_height_request(30);
    field(&timing, "BPM", &tempo, 0, 0, 1);
    field(&timing, "Battute", &bars, 1, 0, 1);
    field(&timing, "Intro", &intro, 2, 0, 1);
    field(&timing, "Fill", &fills, 3, 0, 1);
    field(&timing, "Sync", &sync, 4, 0, 1);
    let drum_actions = hbox(6);
    for (label, action) in [("Start", "start"), ("Pausa", "pause"), ("Stop", "stop")] {
        let b = button(label);
        let bus = bus.clone();
        b.connect_clicked(move |_| {
            bus.command(Command::Drums {
                action: action.into(),
            })
        });
        drum_actions.append(&b);
    }
    let fx = button("POST FX");
    {
        let parent = window.clone();
        let bus = bus.clone();
        let snapshot = snapshot.clone();
        fx.connect_clicked(move |_| post::open(&parent, &bus, &snapshot, json!("drums")));
    }
    drum_actions.append(&fx);
    drum_panel.append(&drum_actions);
    let drum_clock = TransportView::new();
    drum_panel.append(&drum_clock.widget);
    let drum_level = hbox(6);
    drum_level.append(&label("Volume (dB)"));
    let drum_volume = spin(-40., 6., 0.5);
    drum_volume.set_digits(1);
    drum_volume.set_width_chars(5);
    drum_volume.set_hexpand(false);
    drum_level.append(&drum_volume);
    drum_panel.append(&drum_level);
    {
        let bus = bus.clone();
        let updating = updating.clone();
        drum_volume.connect_value_changed(move |w| {
            if !updating.get() {
                bus.command(Command::DrumSettings {
                    settings: json!({"db":w.value()}),
                })
            }
        });
    }

    for (widget, key) in [(tempo.clone(), "tempo"), (bars.clone(), "bars")] {
        let bus = bus.clone();
        let updating = updating.clone();
        widget.connect_value_changed(move |w| {
            if !updating.get() {
                bus.command(Command::DrumSettings {
                    settings: json!({key:w.value_as_int()}),
                });
            }
        });
    }
    for (widget, key) in [(intro.clone(), "intro"), (fills.clone(), "fills")] {
        let bus = bus.clone();
        let updating = updating.clone();
        widget.connect_selected_notify(move |w| {
            if !updating.get() {
                let n = if key == "fills" {
                    [0, 2, 4, 8, 12, 16]
                        .get(w.selected() as usize)
                        .copied()
                        .unwrap_or(0)
                } else {
                    w.selected()
                };
                bus.command(Command::DrumSettings {
                    settings: json!({key:n}),
                });
            }
        });
    }
    {
        let bus = bus.clone();
        let updating = updating.clone();
        sync.connect_toggled(move |w| {
            if !updating.get() {
                bus.command(Command::DrumSettings {
                    settings: json!({"quantized":w.is_active()}),
                });
            }
        });
    }
    let scene = gtk::Entry::builder()
        .placeholder_text("Nome del loop")
        .max_length(128)
        .width_chars(24)
        .build();
    master_panel.append(&label("Loop salvato"));
    master_panel.append(&scene);
    let scene_actions = gtk::FlowBox::builder()
        .selection_mode(gtk::SelectionMode::None)
        .min_children_per_line(1)
        .max_children_per_line(6)
        .column_spacing(4)
        .row_spacing(4)
        .build();
    for (label, action) in [
        ("Nuovo", "new"),
        ("Carica", "load"),
        ("Salva", "save"),
        ("Elimina", "delete"),
    ] {
        let b = button(label);
        let bus = bus.clone();
        let entry = scene.clone();
        b.connect_clicked(move |_| {
            let command = Command::Scene {
                action: action.into(),
                name: entry.text().to_string(),
                confirmed: action == "delete",
            };
            if action == "delete" {
                confirm("Eliminare il loop salvato?", {
                    let bus = bus.clone();
                    move || bus.command(command.clone())
                });
            } else {
                if action == "new" {
                    entry.set_text("");
                }
                bus.command(command);
            }
        });
        scene_actions.append(&b);
    }
    for exporting in [false, true] {
        let b = button(if exporting { "Esporta" } else { "Importa" });
        let bus = bus.clone();
        let entry = scene.clone();
        let window = window.clone();
        b.connect_clicked(move |_| {
            if bus.read_only {
                (bus.status)("Modalità sola lettura");
                return;
            }
            let name = entry.text().to_string();
            let bus = bus.clone();
            let dialog = gtk::FileDialog::builder()
                .title(if exporting {
                    "Esporta loop"
                } else {
                    "Importa loop"
                })
                .build();
            if exporting {
                dialog.set_initial_name(Some(&fx_kit_core::scenes::archive_filename(&name)));
                dialog.save(
                    Some(&window),
                    None::<&gtk::gio::Cancellable>,
                    move |result| {
                        if let Ok(file) = result
                            && let Some(path) = file.path()
                        {
                            bus.send(Request::SceneExport(name, path));
                        }
                    },
                );
            } else {
                dialog.open(
                    Some(&window),
                    None::<&gtk::gio::Cancellable>,
                    move |result| {
                        if let Ok(file) = result
                            && let Some(path) = file.path()
                        {
                            bus.send(Request::SceneImport(path));
                        }
                    },
                );
            }
        });
        scene_actions.append(&b);
    }
    master_panel.append(&scene_actions);
    let saved = gtk::MenuButton::builder()
        .label("Scene disponibili")
        .build();
    let popover = gtk::Popover::new();
    let scene_list = vbox(3);
    popover.set_child(Some(&scene_list));
    saved.set_popover(Some(&popover));
    master_panel.append(&saved);
    let master_actions = hbox(6);
    for (label, action) in [("Play", "start"), ("Pausa", "pause"), ("Stop", "stop")] {
        let b = button(label);
        let bus = bus.clone();
        b.connect_clicked(move |_| {
            bus.command(Command::Master {
                action: action.into(),
            })
        });
        master_actions.append(&b);
    }
    let fade = spin(0., 10., 0.1);
    fade.set_digits(1);
    master_panel.append(&master_actions);
    let master_clock = TransportView::new();
    master_panel.append(&master_clock.widget);
    let fade_row = hbox(6);
    fade_row.append(&label("Fade (s)"));
    fade.set_hexpand(false);
    fade_row.append(&fade);
    master_panel.append(&fade_row);
    {
        let bus = bus.clone();
        let updating = updating.clone();
        fade.connect_value_changed(move |w| {
            if !updating.get() {
                bus.command(Command::DrumSettings {
                    settings: json!({"stop_fade_seconds":w.value()}),
                });
            }
        });
    }
    let effects = panel("Effetti PRE", &bus, Context::Name("editor".into()));
    content.append(&effects);
    let effect_head = hbox(6);
    let effect_patch = label("—");
    effect_patch.set_hexpand(true);
    effect_patch.set_halign(gtk::Align::End);
    effect_head.append(&effect_patch);
    effects.append(&effect_head);
    let pagination = hbox(6);
    let previous = button("Precedenti");
    let next = button("Successivi");
    pagination.append(&previous);
    pagination.append(&next);
    effects.append(&pagination);
    let effect_list = hbox(6);
    let effect_scroll = gtk::ScrolledWindow::builder()
        .hscrollbar_policy(gtk::PolicyType::Automatic)
        .vscrollbar_policy(gtk::PolicyType::Never)
        .min_content_height(80)
        .max_content_height(80)
        .propagate_natural_height(false)
        .build();
    effect_scroll.set_child(Some(&effect_list));
    effects.append(&effect_scroll);
    let effect_controls = hbox(6);
    let devices = dropdown(&[]);
    effect_controls.append(&devices);
    for (label, op) in [("Patch −", "patch-previous"), ("Patch +", "patch-next")] {
        let b = button(label);
        let bus = bus.clone();
        b.connect_clicked(move |_| {
            bus.command(Command::Effect {
                command: json!({"op":op}),
                target: json!("pre"),
            })
        });
        effect_controls.append(&b);
    }
    let open = button("Apri editor desktop");
    {
        let bus = bus.clone();
        open.connect_clicked(move |_| {
            bus.command(Command::NativeEditor {
                target: json!("pre"),
            })
        });
    }
    effect_controls.append(&open);
    effects.append(&effect_controls);
    let loop_grid = gtk::Grid::builder()
        .column_spacing(8)
        .row_spacing(8)
        .column_homogeneous(true)
        .build();
    content.append(&loop_grid);
    let chocolate = vbox(4);
    chocolate.add_css_class("panel");
    let chocolate_title = label("Chocolate · Loop 1");
    chocolate_title.add_css_class("heading");
    chocolate.append(&chocolate_title);
    let chocolate_grid = gtk::Grid::builder()
        .column_spacing(6)
        .row_spacing(6)
        .column_homogeneous(true)
        .build();
    chocolate.append(&chocolate_grid);
    let mut gestures = vec![];
    for (column, letter) in ["A", "B", "C", "D"].iter().enumerate() {
        let group = vbox(4);
        group.add_css_class(&format!("pedal-{}", letter.to_lowercase()));
        group.append(&label(letter));
        for held in [false, true] {
            let b = button("—");
            b.add_css_class("gesture");
            if let Some(text) = b.child().and_downcast::<gtk::Label>() {
                text.set_wrap(true);
                text.set_wrap_mode(gtk::pango::WrapMode::Word);
                text.set_max_width_chars(20);
            }
            let bus = bus.clone();
            let snapshot = snapshot.clone();
            let catalog = catalog.clone();
            let letter = letter.to_string();
            b.connect_clicked(move |_| {
                let context = snapshot.borrow().selected.clone();
                let clear = catalog
                    .borrow()
                    .chocolate
                    .iter()
                    .find(|l| l.context == context)
                    .and_then(|l| {
                        l.gestures
                            .iter()
                            .find(|g| g.letter == letter && g.held == held)
                    })
                    .is_some_and(|g| g.commands.iter().any(|c| c.action == "clear"));
                let command = Command::Chocolate {
                    letter: letter.clone(),
                    held,
                    context,
                };
                if clear {
                    bus.confirmed("Cancellare l’audio del loop selezionato?", command);
                } else {
                    bus.command(command);
                }
            });
            group.append(&b);
            gestures.push(b);
        }
        chocolate_grid.attach(&group, column as i32, 0, 1, 1);
    }
    chocolate.append(&status.widget);
    root.append(&chocolate);
    let preview = args.preview || args.smoke;
    let mut loops = vec![];
    for number in 1..=default_config().instances {
        loops.push(make_loop(number, &window, &bus, &snapshot, &updating));
    }
    let ui = Rc::new(Ui {
        window: window.clone(),
        bus: bus.clone(),
        updating: updating.clone(),
        snapshot: snapshot.clone(),
        catalog: catalog.clone(),
        status: status.clone(),
        content,
        loop_grid,
        loops,
        columns: Cell::new(0),
        top,
        timing,
        effect_controls,
        drum_panel,
        master_panel,
        effect_list,
        effect_page: Cell::new(0),
        effect_revision: Cell::new(u64::MAX),
        effect_patch,
        devices: devices.clone(),
        scene,
        tempo,
        bars,
        intro,
        fills,
        sync,
        fade,
        drum_volume,
        drum_clock,
        master_clock,
        kits: kits.clone(),
        patterns: patterns.clone(),
        engine,
        chocolate_title,
        gestures,
        chocolate_grid,
        last_snapshot: Cell::new(Instant::now()),
        preview,
    });
    for (widget, key) in [(kits.clone(), "kit"), (patterns.clone(), "pattern")] {
        let ui = ui.clone();
        widget.connect_selected_notify(move |w| {
            if !ui.updating.get() {
                let c = ui.catalog.borrow();
                let keys: Vec<_> = if key == "kit" {
                    c.kits.keys().collect()
                } else {
                    c.patterns.keys().collect()
                };
                if let Some(value) = keys.get(w.selected() as usize) {
                    ui.bus.command(Command::DrumSettings {
                        settings: json!({key:value}),
                    });
                }
            }
        });
    }
    {
        let ui = ui.clone();
        devices.connect_selected_notify(move |w| {
            if !ui.updating.get()
                && let Some(d) = ui.catalog.borrow().devices.get(w.selected() as usize)
            {
                ui.bus.command(Command::Device {
                    device: d.id.clone(),
                    target: json!("pre"),
                });
            }
        });
    }
    {
        let ui = ui.clone();
        previous.connect_clicked(move |_| {
            ui.effect_page.set(ui.effect_page.get().saturating_sub(1));
            ui.render_effects();
        });
    }
    {
        let ui = ui.clone();
        next.connect_clicked(move |_| {
            let pages = ui
                .snapshot
                .borrow()
                .effects
                .state
                .effects
                .len()
                .div_ceil(12);
            ui.effect_page
                .set((ui.effect_page.get() + 1).min(pages.saturating_sub(1)));
            ui.render_effects();
        });
    }
    let (events, updates) = mpsc::sync_channel(8);
    let stop = Arc::new(AtomicBool::new(false));
    let closing = stop.clone();
    window.connect_close_request(move |_| {
        closing.store(true, Ordering::Relaxed);
        glib::Propagation::Proceed
    });
    if preview {
        let (c, s) = preview_data();
        ui.catalog(c);
        ui.render(s);
        (bus.status)("Anteprima offline · nessun dispositivo audio o MIDI aperto");
        ui.content.set_sensitive(false);
    } else {
        network(&args, events, receive, stop.clone());
    }
    let timer_ui = ui.clone();
    glib::timeout_add_local(Duration::from_millis(50), move || {
        if stop.load(Ordering::Relaxed) {
            return glib::ControlFlow::Break;
        }
        loop {
            match updates.try_recv() {
                Ok(Update::Catalog(c)) => timer_ui.catalog(c),
                Ok(Update::Snapshot(s)) => {
                    timer_ui.last_snapshot.set(Instant::now());
                    let scenes_changed = timer_ui
                        .snapshot
                        .borrow()
                        .scenes
                        .iter()
                        .map(|e| (&e.scene, &e.name))
                        .collect::<Vec<_>>()
                        != s.scenes
                            .iter()
                            .map(|e| (&e.scene, &e.name))
                            .collect::<Vec<_>>();
                    if scenes_changed {
                        while let Some(child) = scene_list.first_child() {
                            scene_list.remove(&child);
                        }
                        for entry in &s.scenes {
                            let b = button(&entry.name);
                            let input = timer_ui.scene.clone();
                            let name = entry.name.clone();
                            let popover = popover.clone();
                            b.connect_clicked(move |_| {
                                input.set_text(&name);
                                popover.popdown();
                            });
                            scene_list.append(&b);
                        }
                    }
                    let text = s.effects.error.as_ref().unwrap_or(&s.status).clone();
                    timer_ui.render(*s);
                    if last_notice.get().elapsed() > Duration::from_secs(3) {
                        timer_ui.status.set(&text);
                    }
                }
                Ok(Update::Routing(r)) => open_routing(r, &timer_ui.bus),
                Ok(Update::Notice(s)) => (timer_ui.bus.status)(&s),
                Err(TryRecvError::Empty) => break,
                Err(TryRecvError::Disconnected) => break,
            }
        }
        timer_ui.layout();
        if !timer_ui.preview && timer_ui.last_snapshot.get().elapsed() > Duration::from_secs(3) {
            timer_ui.content.set_sensitive(false);
            timer_ui.engine.set_label("Motore · non raggiungibile");
        }
        glib::ControlFlow::Continue
    });
    ui.layout_for_width(args.width);
    window.present();
    if args.smoke_popups {
        smoke_popups(ui.clone(), args.width);
    }
    if args.smoke || args.smoke_live {
        let ui = ui.clone();
        glib::timeout_add_local_once(
            Duration::from_millis(if args.smoke_live { 5000 } else { 1200 }),
            move || {
                ui.layout();
                let widths = [1500, 1180, 981, 720, 390];
                let mut failures = vec![];
                if args.smoke_live
                    && (!ui.snapshot.borrow().ready || ui.catalog.borrow().instances == 0)
                {
                    failures.push("live engine did not provide a ready snapshot and catalog");
                }
                let width = ui.window.width();
                if width > args.width + 2 {
                    failures.push("window minimum exceeds requested width");
                }
                let cols = if width >= 981 {
                    4
                } else if width >= 600 {
                    2
                } else {
                    1
                };
                if ui.columns.get() != cols {
                    failures.push("incorrect loop columns");
                }
                if width >= 981 {
                    let ys: Vec<_> = ui
                        .loops
                        .iter()
                        .map(|l| {
                            l.panel
                                .compute_bounds(&ui.loop_grid)
                                .map(|r| r.y() as i32)
                                .unwrap_or(-1)
                        })
                        .collect();
                    if ys.iter().any(|y| *y != ys[0]) {
                        failures.push("loop panels are not aligned");
                    }
                }
                if let Some(path) = args.screenshot
                    && let Err(e) = save_screenshot(&ui.window, &path)
                {
                    eprintln!("Screenshot: {e}");
                    failures.push("screenshot failed");
                }
                check_help_geometry(ui.window.upcast_ref(), &mut failures);
                if !failures.is_empty() {
                    eprintln!(
                        "Native layout failure at {width}px: {failures:?}; profiles={widths:?}"
                    );
                    std::process::exit(1);
                }
                check_status_frames(ui, width, cols);
            },
        );
    }
}
fn make_loop(
    number: u16,
    parent: &gtk::ApplicationWindow,
    bus: &Bus,
    snapshot: &Rc<RefCell<Snapshot>>,
    updating: &Rc<Cell<bool>>,
) -> LoopWidgets {
    let panel = vbox(5);
    panel.add_css_class("panel");
    panel.add_css_class("loop-panel");
    let heading = hbox(4);
    let title = button(&format!("Loop {number}"));
    title.add_css_class("context-title");
    {
        let bus = bus.clone();
        title.connect_clicked(move |_| {
            bus.command(Command::Context {
                context: Context::Number(number),
            })
        });
    }
    heading.append(&title);
    heading.append(&help("Loop", "REC/PLAY registra o riparte dal primo punto del loop. Sync attende il riferimento della batteria. DUB aggiunge audio; Undo rimuove l’ultimo overdub."));
    let time = label("0.00 / 0.00 s");
    time.add_css_class("numeric");
    time.set_hexpand(true);
    time.set_halign(gtk::Align::End);
    heading.append(&time);
    panel.append(&heading);
    let row = hbox(5);
    let cycle = gtk::DrawingArea::builder()
        .width_request(36)
        .height_request(36)
        .build();
    let progress = Rc::new(RefCell::new(fx_kit_core::progress::LoopProgress::default()));
    let started = Instant::now();
    {
        let snapshot = snapshot.clone();
        let progress = progress.clone();
        cycle.set_draw_func(move |_, cr, w, h| {
            let snapshot = snapshot.borrow();
            let l = snapshot.loops.get((number - 1) as usize);
            let state = l.map(|s| s.state).unwrap_or(0);
            let now = started.elapsed().as_secs_f64();
            let fraction = progress.borrow_mut().advance(now);
            let (r, g, b) = match state {
                1..=3 => (0.8, 0.39, 0.41),
                5 => (0.78, 0.61, 0.22),
                _ => (0.09, 0.56, 0.51),
            };
            let radius = (w.min(h) as f64 / 2. - 3.).max(1.);
            cr.set_line_width(3.);
            cr.set_source_rgb(0.22, 0.29, 0.31);
            cr.arc(
                w as f64 / 2.,
                h as f64 / 2.,
                radius,
                0.,
                std::f64::consts::TAU,
            );
            let _ = cr.stroke();
            cr.set_source_rgb(r, g, b);
            if matches!(state, 2 | 3) {
                let begin = now * std::f64::consts::TAU / 1.2;
                cr.arc(
                    w as f64 / 2.,
                    h as f64 / 2.,
                    radius,
                    begin,
                    begin + std::f64::consts::PI,
                );
                let _ = cr.stroke();
            } else if fraction > 0. {
                cr.arc(
                    w as f64 / 2.,
                    h as f64 / 2.,
                    radius,
                    -std::f64::consts::FRAC_PI_2,
                    fraction * std::f64::consts::TAU - std::f64::consts::FRAC_PI_2,
                );
                let _ = cr.stroke();
            }
        });
    }
    {
        let progress = progress.clone();
        let snapshot = snapshot.clone();
        cycle.add_tick_callback(move |widget, _| {
            let now = started.elapsed().as_secs_f64();
            if progress.borrow().moving(now)
                || snapshot
                    .borrow()
                    .loops
                    .get((number - 1) as usize)
                    .is_some_and(|s| matches!(s.state, 2 | 3))
            {
                widget.queue_draw();
            }
            glib::ControlFlow::Continue
        });
    }
    row.append(&cycle);
    let post = gtk::ToggleButton::with_label("PFX");
    post.set_valign(gtk::Align::Center);
    post.set_height_request(30);
    {
        let bus = bus.clone();
        let updating = updating.clone();
        post.connect_toggled(move |w| {
            if !updating.get() {
                bus.command(Command::PostFx {
                    target: json!(number),
                    enabled: w.is_active(),
                });
            }
        });
    }
    row.append(&post);
    let edit = button("FX");
    {
        let parent = parent.clone();
        let bus = bus.clone();
        let snapshot = snapshot.clone();
        edit.connect_clicked(move |_| post::open(&parent, &bus, &snapshot, json!(number)));
    }
    row.append(&edit);
    let volume = scale(-60., 0., 1.);
    volume.set_tooltip_text(Some("Volume loop (dB)"));
    let pan = scale(-100., 100., 1.);
    pan.set_tooltip_text(Some("Pan stereo: sinistra −100, centro 0, destra +100"));
    let controls = gtk::Grid::builder()
        .column_spacing(5)
        .row_spacing(2)
        .hexpand(true)
        .build();
    controls.attach(&label("Pan"), 0, 0, 1, 1);
    controls.attach(&pan, 1, 0, 1, 1);
    controls.attach(&label("Vol"), 0, 1, 1, 1);
    controls.attach(&volume, 1, 1, 1, 1);
    row.append(&controls);
    panel.append(&row);
    for (widget, is_pan) in [(volume.clone(), false), (pan.clone(), true)] {
        let bus = bus.clone();
        let updating = updating.clone();
        widget.connect_value_changed(move |w| {
            if !updating.get() {
                bus.command(if is_pan {
                    Command::LoopPan {
                        r#loop: number,
                        pan: w.value(),
                    }
                } else {
                    Command::LoopVolume {
                        r#loop: number,
                        db: w.value(),
                    }
                });
            }
        });
    }
    LoopWidgets {
        panel,
        time,
        cycle,
        volume,
        pan,
        post,
        number,
        progress,
        started,
    }
}
impl Ui {
    fn catalog(&self, catalog: Catalog) {
        self.updating.set(true);
        let kits: Vec<_> = catalog
            .kits
            .iter()
            .map(|(key, value)| display_name(key, value))
            .collect();
        let patterns: Vec<_> = catalog
            .patterns
            .iter()
            .map(|(key, value)| display_name(key, value))
            .collect();
        set_choices(&self.kits, &kits);
        set_choices(&self.patterns, &patterns);
        set_choices(
            &self.devices,
            &catalog
                .devices
                .iter()
                .map(|d| d.label.clone())
                .collect::<Vec<_>>(),
        );
        *self.catalog.borrow_mut() = catalog;
        self.updating.set(false);
    }
    fn render(&self, s: Snapshot) {
        self.updating.set(true);
        self.content.set_sensitive(s.ready && !self.preview);
        self.engine.set_label(if self.preview {
            "Anteprima offline"
        } else if s.ready {
            "Motore · attivo"
        } else {
            "Motore · in attesa"
        });
        self.tempo.set_value(s.drums.settings.tempo as f64);
        self.bars.set_value(s.drums.settings.bars as f64);
        self.intro.set_selected(s.drums.settings.intro);
        self.fills.set_selected(
            [0, 2, 4, 8, 12, 16]
                .iter()
                .position(|v| *v == s.drums.settings.fills)
                .unwrap_or(0) as u32,
        );
        self.sync.set_active(s.drums.settings.quantized);
        self.fade.set_value(s.drums.settings.stop_fade_seconds);
        self.drum_volume.set_value(s.drums.settings.db);
        self.drum_clock.update(&s.drums.clock);
        let master = fx_kit_core::clock::beat_clock(
            s.master["loop_pos"].as_f64().unwrap_or(0.),
            s.master["loop_seconds"].as_f64().unwrap_or(0.),
            s.drums.settings.tempo,
            s.drums.clock["meter"].as_u64().unwrap_or(4) as u32,
            s.master["state"]
                .as_u64()
                .is_some_and(|n| matches!(n, 4 | 5)),
            None,
        );
        self.master_clock
            .update(&serde_json::to_value(master).unwrap_or_default());
        let c = self.catalog.borrow();
        for (dropdown, keys, value) in [
            (
                &self.kits,
                c.kits.keys().collect::<Vec<_>>(),
                &s.drums.settings.kit,
            ),
            (
                &self.patterns,
                c.patterns.keys().collect::<Vec<_>>(),
                &s.drums.settings.pattern,
            ),
        ] {
            dropdown.set_selected(
                keys.iter()
                    .position(|key| *key == value)
                    .map(|n| n as u32)
                    .unwrap_or(gtk::INVALID_LIST_POSITION),
            );
        }
        self.devices.set_selected(
            c.devices
                .iter()
                .position(|d| d.id == s.effects.device)
                .map(|n| n as u32)
                .unwrap_or(gtk::INVALID_LIST_POSITION),
        );
        for l in &self.loops {
            if let Some(state) = s.loops.get((l.number - 1) as usize) {
                l.time.set_label(&format!(
                    "{} {:.2}/{:.2} s",
                    if state.record_waiting {
                        "Sync"
                    } else {
                        match state.state {
                            2 | 3 => "REC",
                            4 => "Play",
                            5 => "DUB",
                            14 => "Stop",
                            _ => "—",
                        }
                    },
                    state.loop_pos,
                    state.loop_seconds
                ));
                l.volume.set_value(state.volume_db.unwrap_or(-60.));
                l.pan.set_value(state.pan);
                l.panel.set_sensitive(state.ready);
                l.post.set_active(
                    s.post_fx
                        .get(&l.number.to_string())
                        .and_then(|v| v["enabled"].as_bool())
                        .unwrap_or(false),
                );
                if s.selected == Context::Number(l.number) {
                    l.panel.add_css_class("selected");
                } else {
                    l.panel.remove_css_class("selected");
                }
                let fraction = if state.loop_seconds > 0. {
                    state.loop_pos / state.loop_seconds
                } else {
                    0.
                };
                l.progress.borrow_mut().update(
                    fraction,
                    state.loop_seconds,
                    state.ready && matches!(state.state, 4 | 5),
                    l.started.elapsed().as_secs_f64(),
                );
                l.cycle.queue_draw();
            }
        }
        self.chocolate_title
            .set_label(&format!("Chocolate · {}", s.selected.label()));
        if let Some(legend) = c.chocolate.iter().find(|l| l.context == s.selected) {
            for (button, gesture) in self.gestures.iter().zip(&legend.gestures) {
                button.set_label(&format!(
                    "{} · {}",
                    if gesture.held { "Lungo" } else { "Breve" },
                    gesture.label
                ));
                button.set_sensitive(gesture.available && s.ready && !self.preview);
            }
        }
        self.effect_patch.set_label(&s.effects.state.patch_name);
        let revision = s.effects.revision;
        let changed = self.snapshot.borrow().effects.device != s.effects.device
            || self.effect_revision.get() != revision;
        *self.snapshot.borrow_mut() = s;
        drop(c);
        self.updating.set(false);
        if changed {
            self.effect_revision.set(revision);
            self.render_effects();
        }
    }
    fn render_effects(&self) {
        while let Some(child) = self.effect_list.first_child() {
            self.effect_list.remove(&child);
        }
        let snapshot = self.snapshot.borrow();
        post::cards(
            &self.effect_list,
            &self.window,
            &self.bus,
            &self.snapshot,
            &snapshot.effects,
            json!("pre"),
            self.effect_page.get(),
        );
    }
    fn layout(&self) {
        self.layout_for_width(self.window.width());
    }
    fn layout_for_width(&self, width: i32) {
        reflow_fields(
            &self.timing,
            if width < 390 {
                2
            } else if width < 600 {
                3
            } else {
                5
            },
        );
        self.effect_controls.set_orientation(if width < 600 {
            gtk::Orientation::Vertical
        } else {
            gtk::Orientation::Horizontal
        });
        let columns = if width >= 981 {
            4
        } else if width >= 600 {
            2
        } else {
            1
        };
        if self.columns.get() == columns {
            return;
        }
        self.columns.set(columns);
        for l in &self.loops {
            if l.panel.parent().is_some() {
                self.loop_grid.remove(&l.panel);
            }
        }
        for (i, l) in self.loops.iter().enumerate() {
            self.loop_grid
                .attach(&l.panel, i as i32 % columns, i as i32 / columns, 1, 1);
        }
        self.top.remove(&self.drum_panel);
        self.top.remove(&self.master_panel);
        self.top.attach(&self.drum_panel, 0, 0, 1, 1);
        self.top.attach(
            &self.master_panel,
            if width >= 981 { 1 } else { 0 },
            if width >= 981 { 0 } else { 1 },
            1,
            1,
        );
        let mut groups = Vec::new();
        while let Some(child) = self.chocolate_grid.first_child() {
            self.chocolate_grid.remove(&child);
            groups.push(child);
        }
        let n = if width >= 600 { 4 } else { 2 };
        for (i, group) in groups.iter().enumerate() {
            self.chocolate_grid
                .attach(group, i as i32 % n, i as i32 / n, 1, 1);
        }
    }
}
fn display_name(key: &str, value: &api::Choice) -> String {
    [&value.name, &value.label, &value.title]
        .into_iter()
        .find(|s| !s.is_empty())
        .map(|s| s.to_owned())
        .unwrap_or_else(|| key.to_owned())
}
fn preview_data() -> (Catalog, Snapshot) {
    let mut c = Catalog {
        instances: default_config().instances,
        loop_columns: default_config().instances,
        ..Default::default()
    };
    c.kits.insert(
        "preview".into(),
        api::Choice {
            name: "Black Pearl".into(),
            ..Default::default()
        },
    );
    c.patterns.insert(
        "preview".into(),
        api::Choice {
            name: "Pocket".into(),
            ..Default::default()
        },
    );
    c.devices.push(api::Device {
        id: "preview".into(),
        label: "Anteprima offline".into(),
        native_editor: false,
    });
    let mut selection =
        fx_kit_core::context::Selection::new(default_config()).expect("valid bundled contexts");
    for context in selection.contexts.clone() {
        selection.selected = context.clone();
        c.chocolate.push(api::Legend {
            context,
            gestures: selection
                .gesture_bindings()
                .expect("valid bundled gestures"),
        });
    }
    let s = Snapshot {
        ready: true,
        loops: (0..default_config().instances)
            .map(|_| api::LoopState {
                ready: true,
                volume_db: Some(-12.),
                ..Default::default()
            })
            .collect(),
        drums: api::DrumState {
            settings: api::DrumSettings {
                kit: "preview".into(),
                pattern: "preview".into(),
                ..Default::default()
            },
            ..Default::default()
        },
        ..Default::default()
    };
    (c, s)
}

fn default_config() -> fx_kit_core::config::Config {
    serde_json::from_str(include_str!("../../../apps/tlzoom-kit/config/kit.json"))
        .expect("the bundled common profile must be valid")
}

fn check_help_geometry(widget: &gtk::Widget, failures: &mut Vec<&'static str>) {
    if widget.has_css_class("info") && (widget.width() != widget.height() || widget.width() < 20) {
        failures.push("information button is not a circle");
    }
    let mut child = widget.first_child();
    while let Some(w) = child {
        child = w.next_sibling();
        check_help_geometry(&w, failures);
    }
}

fn geometry(ui: &Ui) -> Vec<(f32, f32, f32, f32)> {
    let mut widgets: Vec<&gtk::Widget> = vec![
        ui.content.upcast_ref(),
        ui.status.widget.upcast_ref(),
        ui.loop_grid.upcast_ref(),
        ui.top.upcast_ref(),
    ];
    widgets.extend(ui.loops.iter().map(|l| l.panel.upcast_ref::<gtk::Widget>()));
    widgets
        .into_iter()
        .map(|w| {
            let r = w.compute_bounds(&ui.window).expect("allocated test widget");
            (r.x(), r.y(), r.width(), r.height())
        })
        .collect()
}
fn check_status_frames(ui: Rc<Ui>, width: i32, columns: i32) {
    let baseline = geometry(&ui);
    let step = Cell::new(0usize);
    let messages = [
        String::new(),
        "Comando inviato".to_owned(),
        format!("Errore: {}", "dettagli lunghi ".repeat(300)),
        String::new(),
    ];
    glib::timeout_add_local(Duration::from_millis(150), move || {
        if geometry(&ui) != baseline {
            eprintln!("Native status moved the layout at {width}px");
            std::process::exit(1);
        }
        if step.get() == messages.len() {
            println!(
                "PASS native GTK layout {width}px: {columns} loop columns, circular help, fixed status across empty/short/long/error frames"
            );
            ui.window.close();
            return glib::ControlFlow::Break;
        }
        (ui.bus.status)(&messages[step.get()]);
        step.set(step.get() + 1);
        glib::ControlFlow::Continue
    });
}

fn smoke_popups(ui: Rc<Ui>, width: i32) {
    let ports = json!({"Source:audio_output_1":{"audio":true,"output":true,"connections":["Destination:audio_input_1"]},"Destination:audio_input_1":{"audio":true,"output":false,"connections":["Source:audio_output_1"]}});
    let routing:api::Routing=serde_json::from_value(json!({"matrix":ports,"endpoints":[{"role":"input","label":"Ingresso con una descrizione estesa per la prova","ports":["USB:capture_1"],"selected":true,"input_pair":["USB:capture_1","USB:capture_2"]},{"role":"output","label":"Uscita con una descrizione estesa per la prova","ports":["USB:playback_1","USB:playback_2"],"selected":true,"db":-12.0}]})).unwrap();
    let state = json!({"connected":true,"patch_number":1,"patch_name":"Prova","effects":[{"slot":0,"id":"test","name":"Effetto di prova","enabled":true}]});
    ui.snapshot.borrow_mut().post_fx.insert("1".into(),json!({"enabled":true,"device":"carla","devices":[{"id":"carla","label":"Carla"}],"effects":state,"revision":1,"parameter_mode":"api"}));
    open_routing(routing.clone(), &ui.bus);
    matrix::open(routing, &ui.bus);
    post::open(&ui.window, &ui.bus, &ui.snapshot, json!(1));
    parameters::show(
        &ui.window,
        &ui.bus,
        json!("pre"),
        json!({"slot":0,"patch":1}),
        json!({"name":"Parametri di prova","parameters":[{"id":"gain","name":"Un parametro con descrizione lunga su più righe","min":-60.0,"max":6.0,"step":0.5,"value":-12.0},{"id":"mode","name":"Modalità","min":0,"max":1,"step":1,"value":0,"options":[{"label":"Prima modalità","value":0},{"label":"Seconda modalità","value":1}]}]}),
    );
    for w in gtk::Window::list_toplevels() {
        if let Ok(w) = w.downcast::<gtk::Window>()
            && w != ui.window
        {
            w.set_default_size(width, 440);
        }
    }
    let windows = gtk::Window::list_toplevels()
        .into_iter()
        .filter_map(|w| w.downcast::<gtk::Window>().ok())
        .filter(|w| w != &ui.window && w.is_visible())
        .collect::<Vec<_>>();
    assert_eq!(windows.len(), 4);
    inspect_popups(Rc::new(windows), 0, width);
}
fn inspect_popups(windows: Rc<Vec<gtk::Window>>, index: usize, width: i32) {
    if index == windows.len() {
        println!(
            "PASS native popups {width}px: routing, matrix, POST FX and parameters; circular help"
        );
        std::process::exit(0);
    }
    let window = windows[index].clone();
    window.present();
    window.queue_draw();
    glib::timeout_add_local_once(Duration::from_millis(350), move || {
        let mut failures = vec![];
        if window.width() > width + 2 {
            eprintln!(
                "Popup troppo largo: {:?}, {} > {width}",
                window.title(),
                window.width()
            );
            failures.push("popup width");
        }
        check_help_geometry(window.upcast_ref(), &mut failures);
        let path = PathBuf::from(format!(".cache-build/rust-popup-{width}-{}.png", index + 1));
        if let Err(e) = save_window(&window, &path) {
            eprintln!("Popup screenshot {:?}: {e}", window.title());
            failures.push("popup screenshot");
        }
        if !failures.is_empty() {
            eprintln!("Popup smoke: {failures:?}");
            std::process::exit(1);
        }
        inspect_popups(windows, index + 1, width);
    });
}
