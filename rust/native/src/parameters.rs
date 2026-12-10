//! Shared native parameter popup for PRE and POST processors.
use super::*;
use serde_json::Value;
fn state(snapshot: &Snapshot, target: &Value) -> Option<Value> {
    if target == "pre" {
        serde_json::to_value(&snapshot.effects.state).ok()
    } else {
        snapshot
            .post_fx
            .get(
                target
                    .as_str()
                    .map(str::to_owned)
                    .as_deref()
                    .unwrap_or(&target.to_string()),
            )
            .and_then(|v| v.get("effects"))
            .cloned()
    }
}
fn revision(snapshot: &Snapshot, target: &Value) -> u64 {
    if target == "pre" {
        snapshot.effects.revision
    } else {
        snapshot
            .post_fx
            .get(
                target
                    .as_str()
                    .map(str::to_owned)
                    .as_deref()
                    .unwrap_or(&target.to_string()),
            )
            .and_then(|v| v["revision"].as_u64())
            .unwrap_or(0)
    }
}
pub fn open(
    parent: &gtk::ApplicationWindow,
    bus: &Bus,
    snapshot: &Rc<RefCell<Snapshot>>,
    target: Value,
    context: Value,
) {
    if bus.read_only {
        (bus.status)("Modalità sola lettura");
        return;
    }
    let initial = revision(&snapshot.borrow(), &target);
    let mut request = context.clone();
    request["op"] = json!("parameters");
    bus.command(Command::Effect {
        command: request,
        target: target.clone(),
    });
    let parent = parent.clone();
    let bus = bus.clone();
    let snapshot = snapshot.clone();
    let deadline = Instant::now() + Duration::from_secs(10);
    glib::timeout_add_local(Duration::from_millis(100), move || {
        let current = snapshot.borrow();
        if let Some(value) = state(&current, &target)
            && let Some(editor) = value.get("parameter_editor")
            && editor["patch"] == context["patch"]
            && editor["slot"] == context["slot"]
            && revision(&current, &target) > initial
        {
            let editor = editor.clone();
            drop(current);
            show(&parent, &bus, target.clone(), context.clone(), editor);
            return glib::ControlFlow::Break;
        }
        if Instant::now() >= deadline {
            (bus.status)("Parametri non disponibili: verifica il messaggio del motore");
            return glib::ControlFlow::Break;
        }
        glib::ControlFlow::Continue
    });
}
pub(super) fn show(
    parent: &gtk::ApplicationWindow,
    bus: &Bus,
    target: Value,
    context: Value,
    editor: Value,
) {
    let title = editor["name"].as_str().unwrap_or("Parametri");
    let window = gtk::Window::builder()
        .title(title)
        .transient_for(parent)
        .default_width(480)
        .default_height(440)
        .build();
    let scroll = gtk::ScrolledWindow::builder()
        .hscrollbar_policy(gtk::PolicyType::Never)
        .vscrollbar_policy(gtk::PolicyType::Automatic)
        .build();
    let grid = gtk::Grid::builder()
        .column_spacing(8)
        .row_spacing(6)
        .margin_top(10)
        .margin_bottom(10)
        .margin_start(10)
        .margin_end(10)
        .build();
    scroll.set_child(Some(&grid));
    window.set_child(Some(&scroll));
    let Some(parameters) = editor["parameters"].as_array() else {
        (bus.status)("Schema parametri non disponibile");
        return;
    };
    for (row, p) in parameters.iter().enumerate() {
        let id = p["id"].as_str().unwrap_or("").to_owned();
        let heading = gtk::Label::builder()
            .label(p["name"].as_str().unwrap_or(&id))
            .wrap(true)
            .max_width_chars(20)
            .xalign(0.)
            .hexpand(true)
            .build();
        grid.attach(&heading, 0, row as i32, 1, 1);
        let readonly = p["readonly"] == true;
        let send = {
            let bus = bus.clone();
            let context = context.clone();
            let target = target.clone();
            let id = id.clone();
            move |value: f64| {
                let mut command = context.clone();
                command["op"] = json!("set-parameters");
                command["values"] = json!({id.clone():value});
                bus.command(Command::Effect {
                    command,
                    target: target.clone(),
                });
            }
        };
        if let Some(options) = p["options"].as_array().filter(|v| !v.is_empty()) {
            let names = options
                .iter()
                .map(|o| o["label"].as_str().unwrap_or(""))
                .collect::<Vec<_>>();
            let control = dropdown(&names);
            control.set_hexpand(false);
            control.set_selected(
                options
                    .iter()
                    .position(|o| o["value"] == p["value"])
                    .unwrap_or(0) as u32,
            );
            control.set_sensitive(!readonly);
            let options = options.clone();
            control.connect_selected_notify(move |w| {
                if let Some(value) = options
                    .get(w.selected() as usize)
                    .and_then(|p| p["value"].as_f64())
                {
                    send(value);
                }
            });
            grid.attach(&control, 1, row as i32, 1, 1);
        } else {
            let min = p["min"].as_f64().unwrap_or(0.);
            let max = p["max"].as_f64().unwrap_or(1.);
            let step = p["step"]
                .as_f64()
                .filter(|v| *v > 0.)
                .or_else(|| p["ui_step"].as_f64().filter(|v| *v > 0.))
                .unwrap_or_else(|| ((max - min) / 100.).max(0.001));
            let control = spin(min, max, step);
            control.set_hexpand(false);
            control.set_width_chars(9);
            control.set_digits(if step.fract() == 0. { 0 } else { 4 });
            control.set_value(p["value"].as_f64().unwrap_or(min));
            control.set_sensitive(!readonly);
            control.connect_value_changed(move |w| send(w.value()));
            grid.attach(&control, 1, row as i32, 1, 1);
        }
        let details = format!(
            "{}\nIntervallo: {} … {}\nPasso: {}{}",
            p["unit"].as_str().unwrap_or(""),
            p["min"],
            p["max"],
            p["step"],
            if readonly { "\nSola lettura" } else { "" }
        );
        grid.attach(
            &help(p["name"].as_str().unwrap_or(&id), &details),
            2,
            row as i32,
            1,
            1,
        );
    }
    window.present();
}
