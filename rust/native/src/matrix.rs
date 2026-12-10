//! Compact, live JACK matrix controls use the same validated engine commands.
use super::*;
use std::collections::BTreeMap;
pub fn open(initial: api::Routing, bus: &Bus) {
    let window = gtk::Window::builder()
        .title("FX-Kit · Matrice JACK")
        .default_width(620)
        .default_height(440)
        .build();
    let root = vbox(8);
    root.set_margin_start(10);
    root.set_margin_end(10);
    root.set_margin_top(10);
    root.set_margin_bottom(10);
    window.set_child(Some(&root));
    let source = dropdown(&[]);
    let target = dropdown(&[]);
    root.append(&label("Sorgente"));
    root.append(&source);
    root.append(&label("Destinazione"));
    root.append(&target);
    let actions = hbox(6);
    let enabled = gtk::CheckButton::with_label("Collegato");
    let gain = spin(-60., 6., 0.5);
    gain.set_digits(1);
    gain.set_hexpand(false);
    gain.set_width_chars(5);
    actions.append(&enabled);
    actions.append(&label("dB"));
    actions.append(&gain);
    actions.append(&help("Matrice JACK","Collega porte audio esterne e regola il livello del collegamento. Il motore mantiene indipendenti i propri loop e processori. Gli esiti compaiono nella barra di stato principale."));
    root.append(&actions);
    let routing = Rc::new(RefCell::new(initial));
    let sources = Rc::new(RefCell::new(Vec::<String>::new()));
    let targets = Rc::new(RefCell::new(Vec::<String>::new()));
    let updating = Rc::new(Cell::new(false));
    let render: Rc<dyn Fn()> = Rc::new({
        let routing = routing.clone();
        let sources = sources.clone();
        let targets = targets.clone();
        let source = source.clone();
        let target = target.clone();
        let enabled = enabled.clone();
        let gain = gain.clone();
        let updating = updating.clone();
        move || {
            if updating.replace(true) {
                return;
            }
            let routing = routing.borrow();
            let ports = serde_json::from_value::<BTreeMap<String, serde_json::Value>>(
                routing.matrix.clone(),
            )
            .unwrap_or_default();
            for (direction, drop, items) in [(true, &source, &sources), (false, &target, &targets)]
            {
                let choices = ports
                    .iter()
                    .filter(|(_, p)| p["audio"] == true && p["output"] == direction)
                    .map(|(n, _)| n.clone())
                    .collect::<Vec<_>>();
                if choices != *items.borrow() {
                    let selected = items.borrow().get(drop.selected() as usize).cloned();
                    set_choices(drop, &choices);
                    drop.set_selected(
                        selected
                            .and_then(|n| choices.iter().position(|v| v == &n))
                            .unwrap_or(0) as u32,
                    );
                    *items.borrow_mut() = choices;
                }
            }
            let pair = sources
                .borrow()
                .get(source.selected() as usize)
                .cloned()
                .zip(targets.borrow().get(target.selected() as usize).cloned());
            let active = pair.as_ref().is_some_and(|(s, t)| {
                ports
                    .get(s)
                    .and_then(|v| v["connections"].as_array())
                    .is_some_and(|a| a.iter().any(|n| n == t))
            });
            enabled.set_sensitive(pair.is_some());
            enabled.set_active(active);
            gain.set_sensitive(active);
            gain.set_value(
                pair.as_ref()
                    .and_then(|(s, t)| {
                        routing
                            .matrix_volumes
                            .iter()
                            .find(|r| r["pair"] == json!([s, t]))
                    })
                    .and_then(|r| r["db"].as_f64())
                    .unwrap_or(0.),
            );
            updating.set(false);
        }
    });
    for drop in [&source, &target] {
        let render = render.clone();
        drop.connect_selected_notify(move |_| render());
    }
    for volume in [false, true] {
        let bus = bus.clone();
        let sources = sources.clone();
        let targets = targets.clone();
        let source = source.clone();
        let target = target.clone();
        let updating = updating.clone();
        let send = move |active: bool, db: f64| {
            if updating.get() {
                return;
            }
            if let Some((s, t)) = sources
                .borrow()
                .get(source.selected() as usize)
                .cloned()
                .zip(targets.borrow().get(target.selected() as usize).cloned())
            {
                let pairs = vec![vec![s, t]];
                bus.command(if volume {
                    Command::MatrixVolume { pairs, db }
                } else {
                    Command::JackConnection {
                        pairs,
                        enabled: active,
                    }
                });
            }
        };
        if volume {
            gain.connect_value_changed(move |w| send(true, w.value()));
        } else {
            enabled.connect_toggled(move |w| send(w.is_active(), 0.));
        }
    }
    watch_routing(&window, bus, routing, render.clone());
    render();
    window.present();
}
