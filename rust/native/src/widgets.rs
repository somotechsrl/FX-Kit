//! Shared native geometry, help popovers, status and compact paginated views.
use super::*;
use anyhow::Context as _;
use std::path::Path;
pub fn vbox(spacing: i32) -> gtk::Box {
    gtk::Box::new(gtk::Orientation::Vertical, spacing)
}
pub fn hbox(spacing: i32) -> gtk::Box {
    gtk::Box::new(gtk::Orientation::Horizontal, spacing)
}
pub fn label(text: &str) -> gtk::Label {
    gtk::Label::builder().label(text).xalign(0.).build()
}
pub fn legend(text: &str) -> gtk::Label {
    let w = label(text);
    w.set_wrap(true);
    w.set_max_width_chars(40);
    w.set_hexpand(true);
    w
}
pub fn button(text: &str) -> gtk::Button {
    gtk::Button::builder()
        .valign(gtk::Align::Center)
        .label(text)
        .height_request(30)
        .build()
}
pub fn dropdown(items: &[&str]) -> gtk::DropDown {
    let w = gtk::DropDown::from_strings(items);
    for (closed, factory) in [
        (true, gtk::SignalListItemFactory::new()),
        (false, gtk::SignalListItemFactory::new()),
    ] {
        factory.connect_setup(move |_, object| {
            if let Some(item) = object.downcast_ref::<gtk::ListItem>() {
                let text = gtk::Label::new(None);
                text.set_xalign(0.);
                if closed {
                    text.set_ellipsize(gtk::pango::EllipsizeMode::End);
                    text.set_max_width_chars(18);
                    text.set_width_chars(3);
                } else {
                    text.set_wrap(true);
                    text.set_max_width_chars(32);
                }
                item.set_child(Some(&text));
            }
        });
        factory.connect_bind(|_, object| {
            if let Some(item) = object.downcast_ref::<gtk::ListItem>()
                && let Some(value) = item.item().and_downcast::<gtk::StringObject>()
                && let Some(text) = item.child().and_downcast::<gtk::Label>()
            {
                text.set_label(&value.string());
                text.set_tooltip_text(Some(&value.string()));
            }
        });
        if closed {
            w.set_factory(Some(&factory));
        } else {
            w.set_list_factory(Some(&factory));
        }
    }

    w.set_height_request(30);
    w.set_valign(gtk::Align::Center);
    w.set_enable_search(true);
    w.set_hexpand(true);
    w
}
pub fn set_choices(w: &gtk::DropDown, items: &[String]) {
    let values: Vec<_> = items.iter().map(String::as_str).collect();
    w.set_model(Some(&gtk::StringList::new(&values)));
}
pub fn spin(min: f64, max: f64, step: f64) -> gtk::SpinButton {
    let w = gtk::SpinButton::with_range(min, max, step);
    w.set_hexpand(true);
    w.set_width_chars(3);
    w.set_valign(gtk::Align::Center);
    w.set_height_request(30);
    w
}
pub fn scale(min: f64, max: f64, step: f64) -> gtk::Scale {
    let w = gtk::Scale::with_range(gtk::Orientation::Horizontal, min, max, step);
    w.set_draw_value(false);
    w.set_hexpand(true);
    w.set_width_request(64);
    w.set_height_request(20);
    w
}
pub fn field(
    grid: &gtk::Grid,
    title: &str,
    widget: &impl IsA<gtk::Widget>,
    x: i32,
    y: i32,
    width: i32,
) {
    widget.set_widget_name(&format!("field-{x}-control"));
    let text = label(title);
    text.set_widget_name(&format!("field-{x}-label"));
    text.add_css_class("field-label");
    grid.attach(&text, x, y, width, 1);
    grid.attach(widget, x, y + 1, width, 1);
}
pub fn help(title: &str, text: &str) -> gtk::MenuButton {
    let b = gtk::MenuButton::builder()
        .child(&gtk::Label::new(Some("i")))
        .always_show_arrow(false)
        .width_request(22)
        .height_request(22)
        .halign(gtk::Align::Center)
        .valign(gtk::Align::Center)
        .tooltip_text(title)
        .build();
    b.add_css_class("info");
    let popover = gtk::Popover::new();
    let content = vbox(6);
    content.set_margin_top(10);
    content.set_margin_bottom(10);
    content.set_margin_start(10);
    content.set_margin_end(10);
    let heading = label(title);
    heading.add_css_class("heading");
    let body = gtk::Label::builder()
        .label(text)
        .wrap(true)
        .max_width_chars(48)
        .xalign(0.)
        .selectable(true)
        .build();
    content.append(&heading);
    content.append(&body);
    popover.set_child(Some(&content));
    b.set_popover(Some(&popover));
    b
}
pub fn panel(title: &str, bus: &Bus, context: Context) -> gtk::Box {
    let content = vbox(6);
    content.add_css_class("panel");
    let heading = hbox(6);
    let title_button = button(title);
    title_button.add_css_class("context-title");
    let bus = bus.clone();
    title_button.connect_clicked(move |_| {
        bus.command(Command::Context {
            context: context.clone(),
        })
    });
    heading.append(&title_button);
    content.append(&heading);
    content
}
#[derive(Clone)]
pub struct StatusBar {
    pub widget: gtk::ScrolledWindow,
    text: gtk::Label,
}
impl StatusBar {
    pub fn new() -> Self {
        let text = gtk::Label::builder()
            .label("")
            .wrap(true)
            .wrap_mode(gtk::pango::WrapMode::WordChar)
            .xalign(0.)
            .yalign(0.)
            .selectable(true)
            .hexpand(true)
            .build();
        text.add_css_class("status-text");
        let widget = gtk::ScrolledWindow::builder()
            .child(&text)
            .hscrollbar_policy(gtk::PolicyType::Never)
            .vscrollbar_policy(gtk::PolicyType::Automatic)
            .min_content_height(44)
            .max_content_height(44)
            .height_request(44)
            .propagate_natural_height(false)
            .build();
        widget.add_css_class("status-bar");
        Self { widget, text }
    }
    pub fn set(&self, text: &str) {
        self.text.set_label(text);
    }
}
pub fn confirm(message: &str, action: impl Fn() + 'static) {
    let dialog = gtk::AlertDialog::builder()
        .message(message)
        .buttons(["Annulla", "Elimina"])
        .cancel_button(0)
        .default_button(0)
        .build();
    dialog.choose(
        None::<&gtk::Window>,
        None::<&gtk::gio::Cancellable>,
        move |answer| {
            if answer == Ok(1) {
                action();
            }
        },
    );
}
pub fn install_style() {
    let provider = gtk::CssProvider::new();
    provider.load_from_string(include_str!("style.css"));
    if let Some(display) = gtk::gdk::Display::default() {
        gtk::style_context_add_provider_for_display(
            &display,
            &provider,
            gtk::STYLE_PROVIDER_PRIORITY_APPLICATION,
        );
    }
}
pub fn save_screenshot(window: &gtk::ApplicationWindow, path: &Path) -> Result<()> {
    save_window(window.upcast_ref(), path)
}
pub fn save_window(window: &gtk::Window, path: &Path) -> Result<()> {
    let child = window.child().context("No window content")?;
    let snapshot = gtk::Snapshot::new();
    window.snapshot_child(&child, &snapshot);
    let node = snapshot.to_node().context("No native render node")?;
    let renderer = window.renderer().context("No native renderer")?;
    let texture = renderer.render_texture(&node, None);
    texture.save_to_png(path)?;
    Ok(())
}
pub fn open_routing(routing: api::Routing, bus: &Bus) {
    let window = gtk::Window::builder()
        .title("FX-Kit · Routings")
        .default_width(680)
        .default_height(530)
        .build();
    let root = vbox(8);
    {
        let set = root.upcast_ref::<gtk::Widget>();
        set.set_margin_start(10);
        set.set_margin_end(10);
        set.set_margin_top(10);
        set.set_margin_bottom(10);
    }
    window.set_child(Some(&root));
    let header = hbox(6);
    header.append(&label("Ingressi e uscite"));
    header.append(&help("Porte JACK", "PLAY abilita l’ingresso o l’uscita. Il livello riguarda soltanto l’uscita selezionata. L↔R inverte l’ordine dei canali stereo. I comandi e gli eventuali errori compaiono nella barra di stato della finestra principale."));
    root.append(&header);
    let pages = hbox(6);
    let back = button("Precedenti");
    let forward = button("Successivi");
    let caption = label("");
    pages.append(&back);
    pages.append(&caption);
    pages.append(&forward);
    root.append(&pages);
    let scroll = gtk::ScrolledWindow::builder()
        .vexpand(true)
        .hscrollbar_policy(gtk::PolicyType::Never)
        .build();
    let rows = vbox(3);
    scroll.set_child(Some(&rows));
    root.append(&scroll);
    root.append(&legend(
        "● PLAY attivo    ○ PLAY disattivato · I = ingresso, U = uscita",
    ));
    let routing = Rc::new(RefCell::new(routing));
    let page = Rc::new(Cell::new(0usize));
    let render: Rc<dyn Fn()> = Rc::new({
        let routing = routing.clone();
        let page = page.clone();
        let rows = rows.clone();
        let caption = caption.clone();
        let bus = bus.clone();
        move || {
            let routing = routing.borrow();
            while let Some(child) = rows.first_child() {
                rows.remove(&child);
            }
            let total = routing.endpoints.len().div_ceil(12).max(1);
            caption.set_label(&format!("{} / {total}", page.get() + 1));
            let grid = gtk::Grid::builder()
                .column_spacing(8)
                .row_spacing(3)
                .build();
            for (col, title) in ["PLAY", "Porta", "dB", "Ordine"].iter().enumerate() {
                grid.attach(&label(title), col as i32, 0, 1, 1);
            }
            for (n, e) in routing
                .endpoints
                .iter()
                .skip(page.get() * 12)
                .take(12)
                .enumerate()
            {
                let row = n as i32 + 1;
                let enabled = gtk::CheckButton::new();
                enabled.set_active(e.active);
                let ports = e.ports.clone();
                let role = e.role.clone();
                let action_bus = bus.clone();
                enabled.connect_toggled(move |w| {
                    action_bus.command(Command::Routing {
                        ports: if role == "input" && !w.is_active() {
                            vec![]
                        } else {
                            ports.clone()
                        },
                        role: role.clone(),
                        enabled: if role == "output" {
                            Some(w.is_active())
                        } else {
                            None
                        },
                    })
                });
                grid.attach(&enabled, 0, row, 1, 1);
                let name = hbox(5);
                let text = label(&format!(
                    "{} · {}",
                    if e.role == "input" { "I" } else { "U" },
                    e.label
                ));
                text.set_hexpand(true);
                text.set_ellipsize(gtk::pango::EllipsizeMode::End);
                text.set_width_chars(6);
                text.set_max_width_chars(14);
                name.append(&text);
                name.append(&help("Porte JACK", &e.ports.join("\n")));
                grid.attach(&name, 1, row, 1, 1);
                if e.role == "output" {
                    let volume = spin(-60., 6., 0.5);
                    volume.set_digits(1);
                    volume.set_value(e.db.unwrap_or(0.));
                    let ports = e.ports.clone();
                    let volume_bus = bus.clone();
                    volume.connect_value_changed(move |w| {
                        volume_bus.command(Command::OutputVolume {
                            ports: ports.clone(),
                            db: w.value(),
                        })
                    });
                    grid.attach(&volume, 2, row, 1, 1);
                    let swap = gtk::ToggleButton::with_label("L↔R");
                    swap.set_active(e.channels_reversed);
                    let ports = e.ports.clone();
                    let swap_bus = bus.clone();
                    swap.connect_toggled(move |w| {
                        swap_bus.command(Command::OutputOrder {
                            ports: ports.clone(),
                            reversed: w.is_active(),
                        })
                    });
                    grid.attach(&swap, 3, row, 1, 1);
                } else {
                    grid.attach(&label("—"), 2, row, 1, 1);
                    if e.input_pair.len() == 2 {
                        let joined = e.ports.len() == 2;
                        let pair = button(if joined { "Mono" } else { "Stereo" });
                        let bus = bus.clone();
                        let ports = e.input_pair.clone();
                        pair.connect_clicked(move |_| {
                            bus.command(Command::InputPair {
                                ports: ports.clone(),
                                joined: !joined,
                            })
                        });
                        grid.attach(&pair, 3, row, 1, 1);
                    }
                }
            }
            rows.append(&grid);
        }
    });
    {
        let page = page.clone();
        let render = render.clone();
        back.connect_clicked(move |_| {
            page.set(page.get().saturating_sub(1));
            render();
        });
    }
    {
        let page = page.clone();
        let render = render.clone();
        let routing = routing.clone();
        forward.connect_clicked(move |_| {
            page.set(
                (page.get() + 1).min(
                    routing
                        .borrow()
                        .endpoints
                        .len()
                        .div_ceil(12)
                        .saturating_sub(1),
                ),
            );
            render();
        });
    }
    let matrix = button("Matrice JACK");
    {
        let routing = routing.clone();
        let bus = bus.clone();
        matrix.connect_clicked(move |_| super::matrix::open(routing.borrow().clone(), &bus));
    }
    root.append(&matrix);
    watch_routing(&window, bus, routing, render.clone());
    render();
    window.present();
}
pub fn watch_routing(
    window: &gtk::Window,
    bus: &Bus,
    routing: Rc<RefCell<api::Routing>>,
    render: Rc<dyn Fn()>,
) {
    let (tx, rx) = mpsc::sync_channel::<std::result::Result<api::Routing, String>>(1);
    let bus = bus.clone();
    let closed = Rc::new(Cell::new(false));
    {
        let closed = closed.clone();
        window.connect_close_request(move |_| {
            closed.set(true);
            glib::Propagation::Proceed
        });
    }
    let next = Cell::new(Instant::now());
    glib::timeout_add_local(Duration::from_millis(100), move || {
        if closed.get() {
            return glib::ControlFlow::Break;
        }
        if let Ok(result) = rx.try_recv() {
            match result {
                Ok(value) => {
                    if serde_json::to_value(&value).ok()
                        != serde_json::to_value(&*routing.borrow()).ok()
                    {
                        *routing.borrow_mut() = value;
                        render();
                    }
                }
                Err(e) => (bus.status)(&e),
            }
        }
        if Instant::now() >= next.get() {
            bus.send(Request::RoutingRefresh(tx.clone()));
            next.set(Instant::now() + Duration::from_secs(1));
        }
        glib::ControlFlow::Continue
    });
}
pub fn open_tuner(bus: &Bus, snapshot: &Rc<RefCell<Snapshot>>) {
    static NEXT: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
    let client = format!(
        "rust-{}-{}",
        std::process::id(),
        NEXT.fetch_add(1, Ordering::Relaxed)
    );
    let window = gtk::Window::builder()
        .title("FX-Kit · Tuner")
        .default_width(360)
        .default_height(220)
        .build();
    let content = vbox(8);
    content.set_margin_top(20);
    content.set_margin_bottom(20);
    content.set_margin_start(20);
    content.set_margin_end(20);
    window.set_child(Some(&content));
    let note = label("—");
    note.add_css_class("tuner-note");
    let frequency = label("— Hz");
    let cents = label("— cent");
    content.append(&note);
    content.append(&frequency);
    content.append(&cents);
    content.append(&label("Riferimento A4 · 440 Hz"));
    bus.command(Command::Tuner {
        client: client.clone(),
        enabled: true,
    });
    let closed = Rc::new(Cell::new(false));
    {
        let closed = closed.clone();
        let bus = bus.clone();
        let client = client.clone();
        window.connect_close_request(move |_| {
            closed.set(true);
            bus.command(Command::Tuner {
                client: client.clone(),
                enabled: false,
            });
            glib::Propagation::Proceed
        });
    }
    let snapshot = snapshot.clone();
    let bus = bus.clone();
    let renewed = Cell::new(Instant::now());
    glib::timeout_add_local(Duration::from_millis(100), move || {
        if closed.get() {
            return glib::ControlFlow::Break;
        }
        let s = snapshot.borrow();
        let p = &s.tuner;
        if let Some(name) = p["note"].as_str() {
            note.set_label(&format!("{name}{}", p["octave"].as_i64().unwrap_or(0)));
            frequency.set_label(&format!("{:.2} Hz", p["frequency"].as_f64().unwrap_or(0.)));
            cents.set_label(&format!("{:+.1} cent", p["cents"].as_f64().unwrap_or(0.)));
        } else {
            note.set_label("—");
            frequency.set_label("— Hz");
            cents.set_label("— cent");
        }
        if renewed.get().elapsed() > Duration::from_secs(5) {
            bus.command(Command::Tuner {
                client: client.clone(),
                enabled: true,
            });
            renewed.set(Instant::now());
        }
        glib::ControlFlow::Continue
    });
    window.present();
}

pub fn reflow_fields(grid: &gtk::Grid, columns: i32) {
    let mut fields = Vec::new();
    let mut child = grid.first_child();
    while let Some(w) = child {
        child = w.next_sibling();
        let name = w.widget_name();
        let parts: Vec<_> = name.split('-').collect();
        if parts.len() == 3
            && let Ok(index) = parts[1].parse::<i32>()
        {
            let row = if parts[2] == "label" { 0 } else { 1 };
            fields.push((index, row, w));
        }
    }
    let needs = fields.iter().any(|(index, row, w)| {
        let (x, y, _, _) = grid.query_child(w);
        x != index % columns || y != index / columns * 2 + row
    });
    if needs {
        for (_, _, w) in &fields {
            grid.remove(w);
        }
        for (index, row, w) in fields {
            grid.attach(&w, index % columns, index / columns * 2 + row, 1, 1);
        }
    }
}

pub struct TransportView {
    pub widget: gtk::Box,
    clock: gtk::Label,
    progress: gtk::ProgressBar,
}
impl TransportView {
    pub fn new() -> Self {
        let widget = hbox(6);
        let clock = label("—/— · —/—");
        clock.add_css_class("numeric");
        clock.set_width_chars(13);
        let progress = gtk::ProgressBar::new();
        progress.set_hexpand(true);
        progress.set_width_request(48);
        widget.append(&clock);
        widget.append(&progress);
        widget.append(&help("Clock","Battuta corrente / totale e movimento corrente / metrica. La barra indica il punto della frase o del loop."));
        Self {
            widget,
            clock,
            progress,
        }
    }
    pub fn update(&self, value: &serde_json::Value) {
        let number = |key: &str| {
            value[key]
                .as_u64()
                .map(|n| n.to_string())
                .unwrap_or_else(|| "—".into())
        };
        self.clock.set_label(&format!(
            "{}/{} · {}/{}",
            number("bar"),
            number("bars"),
            number("beat"),
            number("meter")
        ));
        self.progress.set_fraction(
            value["fraction"]
                .as_f64()
                .filter(|v| v.is_finite())
                .unwrap_or(0.)
                .clamp(0., 1.),
        );
    }
}
