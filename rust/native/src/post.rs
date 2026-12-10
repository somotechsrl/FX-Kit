//! PRE and POST share the effect cards and parameter commands.
use super::*;
use serde_json::Value;
pub fn cards(
    list: &gtk::Box,
    parent: &gtk::ApplicationWindow,
    bus: &Bus,
    snapshot: &Rc<RefCell<Snapshot>>,
    effects: &api::Effects,
    target: Value,
    page: usize,
) {
    for effect in effects.state.effects.iter().skip(page * 12).take(12) {
        let card = vbox(4);
        card.set_width_request(112);
        let name = gtk::Label::new(Some(&effect.name));
        name.set_wrap(true);
        name.set_max_width_chars(16);
        name.set_lines(2);
        name.set_vexpand(true);
        card.append(&name);
        let context = json!({"slot":effect.slot,"effect_id":effect.id,"patch":effects.state.patch_number,"device":effects.device});
        let enabled = button(if effect.enabled { "On" } else { "Off" });
        enabled.set_sensitive(effect.extra.get("toggle_available") != Some(&json!(false)));
        let toggle_bus = bus.clone();
        let toggle_context = context.clone();
        let toggle_target = target.clone();
        enabled.connect_clicked(move |_| {
            let mut command = toggle_context.clone();
            command["op"] = json!("toggle");
            toggle_bus.command(Command::Effect {
                command,
                target: toggle_target.clone(),
            })
        });
        card.append(&enabled);
        let native = effects.parameter_mode == "native";
        let editor = button(if native { "Editor" } else { "Parametri" });
        let bus = bus.clone();
        let parent = parent.clone();
        let state = snapshot.clone();
        let target = target.clone();
        editor.connect_clicked(move |_| {
            if native {
                bus.command(Command::NativeEditor {
                    target: target.clone(),
                });
            } else {
                parameters::open(&parent, &bus, &state, target.clone(), context.clone());
            }
        });
        card.append(&editor);
        list.append(&card);
    }
}
pub fn open(
    parent: &gtk::ApplicationWindow,
    bus: &Bus,
    snapshot: &Rc<RefCell<Snapshot>>,
    target: Value,
) {
    let key = target
        .as_str()
        .map(str::to_owned)
        .unwrap_or_else(|| target.to_string());
    let title = if key == "drums" {
        "Batteria · POST FX".into()
    } else {
        format!("Loop {key} · POST FX")
    };
    let window = gtk::Window::builder()
        .title(&title)
        .transient_for(parent)
        .default_width(520)
        .default_height(380)
        .build();
    let root = vbox(8);
    {
        let margin = &root;
        margin.set_margin_start(10);
        margin.set_margin_end(10);
        margin.set_margin_top(10);
        margin.set_margin_bottom(10);
    }
    window.set_child(Some(&root));
    let enabled = gtk::CheckButton::with_label("POST FX attivo");
    root.append(&enabled);
    let devices = dropdown(&[]);
    root.append(&devices);
    let actions = hbox(6);
    for (text, op) in [
        ("Patch −", "patch-previous"),
        ("Patch +", "patch-next"),
        ("Editor", "native-editor"),
    ] {
        let b = button(text);
        let bus = bus.clone();
        let target = target.clone();
        b.connect_clicked(move |_| {
            if op == "native-editor" {
                bus.command(Command::NativeEditor {
                    target: target.clone(),
                })
            } else {
                bus.command(Command::Effect {
                    target: target.clone(),
                    command: json!({"op":op}),
                })
            }
        });
        actions.append(&b);
    }
    root.append(&actions);
    let pages = hbox(6);
    let back = button("Precedenti");
    let next = button("Successivi");
    let count = label("");
    pages.append(&back);
    pages.append(&count);
    pages.append(&next);
    root.append(&pages);
    let scroll = gtk::ScrolledWindow::builder()
        .hscrollbar_policy(gtk::PolicyType::Automatic)
        .vexpand(true)
        .build();
    let list = hbox(6);
    scroll.set_child(Some(&list));
    root.append(&scroll);
    let page = Rc::new(Cell::new(0usize));
    let revision = Rc::new(Cell::new(u64::MAX));
    for (b, forward) in [(back.clone(), false), (next.clone(), true)] {
        let page = page.clone();
        let revision = revision.clone();
        b.connect_clicked(move |_| {
            page.set(if forward {
                page.get() + 1
            } else {
                page.get().saturating_sub(1)
            });
            revision.set(u64::MAX);
        });
    }
    let updating = Rc::new(Cell::new(false));
    let ids = Rc::new(RefCell::new(Vec::<String>::new()));
    {
        let updating = updating.clone();
        let target = target.clone();
        let bus = bus.clone();
        enabled.connect_toggled(move |w| {
            if !updating.get() {
                bus.command(Command::PostFx {
                    target: target.clone(),
                    enabled: w.is_active(),
                })
            }
        });
    }
    {
        let updating = updating.clone();
        let ids = ids.clone();
        let target = target.clone();
        let bus = bus.clone();
        devices.connect_selected_notify(move |w| {
            if !updating.get()
                && let Some(device) = ids.borrow().get(w.selected() as usize)
            {
                bus.command(Command::Device {
                    target: target.clone(),
                    device: device.clone(),
                })
            }
        });
    }
    let closed = Rc::new(Cell::new(false));
    {
        let closed = closed.clone();
        window.connect_close_request(move |_| {
            closed.set(true);
            glib::Propagation::Proceed
        });
    }
    let parent = parent.clone();
    let bus = bus.clone();
    let snapshot = snapshot.clone();
    glib::timeout_add_local(Duration::from_millis(100), move || {
        if closed.get() {
            return glib::ControlFlow::Break;
        }
        let current = snapshot.borrow();
        let Some(rack) = current.post_fx.get(&key) else {
            return glib::ControlFlow::Continue;
        };
        updating.set(true);
        enabled.set_active(rack["enabled"] == true);
        let choices = rack["devices"].as_array().cloned().unwrap_or_default();
        let new_ids = choices
            .iter()
            .filter_map(|v| v["id"].as_str().map(str::to_owned))
            .collect::<Vec<_>>();
        if *ids.borrow() != new_ids {
            set_choices(
                &devices,
                &choices
                    .iter()
                    .map(|v| v["label"].as_str().unwrap_or("").to_owned())
                    .collect::<Vec<_>>(),
            );
            *ids.borrow_mut() = new_ids;
        }
        devices.set_selected(
            ids.borrow()
                .iter()
                .position(|id| rack["device"].as_str() == Some(id))
                .map(|i| i as u32)
                .unwrap_or(gtk::INVALID_LIST_POSITION),
        );
        devices.set_sensitive(enabled.is_active());
        updating.set(false);
        let rev = rack["revision"].as_u64().unwrap_or(0);
        if revision.get() != rev {
            revision.set(rev);
            while let Some(child) = list.first_child() {
                list.remove(&child);
            }
            let effects = api::Effects {
                device: rack["device"].as_str().unwrap_or("").into(),
                state: serde_json::from_value(rack["effects"].clone()).unwrap_or_default(),
                parameter_mode: rack["parameter_mode"].as_str().unwrap_or("api").into(),
                ..api::Effects::default()
            };
            let total = effects.state.effects.len().div_ceil(12).max(1);
            page.set(page.get().min(total - 1));
            back.set_sensitive(page.get() > 0);
            next.set_sensitive(page.get() + 1 < total);
            count.set_label(&format!("{} / {total}", page.get() + 1));
            cards(
                &list,
                &parent,
                &bus,
                &snapshot,
                &effects,
                target.clone(),
                page.get(),
            );
        }
        glib::ControlFlow::Continue
    });
    window.present();
}
