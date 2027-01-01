//! Rust desktop shell for the shared FX-Kit interface.
use anyhow::Result;
use clap::Parser;
use fx_kit_core::api::Session;
use gtk::{
    glib::{self, translate::*},
    prelude::*,
};
use std::{cell::Cell, ffi::CString, path::PathBuf, rc::Rc, time::Duration};
mod webkit;
use webkit::{api, ptr};
#[derive(Parser, Clone)]
#[command(version, about = "FX-Kit desktop")]
struct Args {
    #[arg(long)]
    session: Option<PathBuf>,
    #[arg(long)]
    read_only: bool,
    #[arg(long)]
    smoke_live: bool,
    #[arg(long)]
    smoke_popups: bool,
    #[arg(long, default_value_t = 1200)]
    width: i32,
    #[arg(long)]
    screenshot: Option<PathBuf>,
}
fn local(uri: &str, origin: &str) -> bool {
    uri == origin
        || uri
            .strip_prefix(origin)
            .is_some_and(|p| p.starts_with('/') || p.starts_with('#'))
}
fn disable_x11_frame_sync(surface: &gtk::gdk::Surface) {
    let Some(x11_surface) = glib::Type::from_name("GdkX11Surface") else {
        return;
    };
    if !surface.type_().is_a(x11_surface) {
        return;
    }
    // GTK exports this only on builds with the X11 backend.
    unsafe {
        let gtk = libloading::os::unix::Library::this();
        if let Ok(set_frame_sync) = gtk
            .get::<unsafe extern "C" fn(*mut gtk::gdk::ffi::GdkSurface, glib::ffi::gboolean)>(
                b"gdk_x11_surface_set_frame_sync_enabled\0",
            )
        {
            set_frame_sync(surface.as_ptr(), false.into_glib());
        }
    }
}
/// Moves an X11 window so that a size of `width` x `height` stays inside
/// `area` (its monitor), with a margin of 20 px. GTK 4 cannot place windows;
/// on X11 (also under XWayland) Xlib can. Elsewhere it does nothing.
fn keep_on_monitor(win: &gtk::ApplicationWindow, area: &gtk::gdk::Rectangle, width: i32, height: i32) {
    use std::ffi::{c_int, c_ulong, c_void};
    let Some(surface) = win.surface() else { return };
    let Some(x11_surface) = glib::Type::from_name("GdkX11Surface") else {
        return;
    };
    if !surface.type_().is_a(x11_surface) {
        return;
    }
    let display = gtk::prelude::WidgetExt::display(win);
    let scale = surface.scale_factor().max(1);
    unsafe {
        let gtk = libloading::os::unix::Library::this();
        let (Ok(get_xid), Ok(get_xdisplay)) = (
            gtk.get::<unsafe extern "C" fn(*mut gtk::gdk::ffi::GdkSurface) -> c_ulong>(
                b"gdk_x11_surface_get_xid\0",
            ),
            gtk.get::<unsafe extern "C" fn(*mut gtk::gdk::ffi::GdkDisplay) -> *mut c_void>(
                b"gdk_x11_display_get_xdisplay\0",
            ),
        ) else {
            return;
        };
        let Ok(xlib) = libloading::os::unix::Library::new("libX11.so.6") else {
            return;
        };
        type Translate = unsafe extern "C" fn(
            *mut c_void, c_ulong, c_ulong, c_int, c_int, *mut c_int, *mut c_int, *mut c_ulong,
        ) -> c_int;
        let (Ok(root_of), Ok(translate), Ok(move_window), Ok(flush)) = (
            xlib.get::<unsafe extern "C" fn(*mut c_void) -> c_ulong>(b"XDefaultRootWindow\0"),
            xlib.get::<Translate>(b"XTranslateCoordinates\0"),
            xlib.get::<unsafe extern "C" fn(*mut c_void, c_ulong, c_int, c_int) -> c_int>(
                b"XMoveWindow\0",
            ),
            xlib.get::<unsafe extern "C" fn(*mut c_void) -> c_int>(b"XFlush\0"),
        ) else {
            return;
        };
        let xdisplay = get_xdisplay(display.as_ptr() as *mut _);
        let xid = get_xid(surface.as_ptr());
        if xdisplay.is_null() || xid == 0 {
            return;
        }
        let (mut x, mut y, mut child) = (0, 0, 0);
        if translate(xdisplay, xid, root_of(xdisplay), 0, 0, &mut x, &mut y, &mut child) == 0 {
            return;
        }
        let (x, y) = (x / scale, y / scale);
        let margin = 20;
        let place = |pos: i32, size: i32, start: i32, span: i32| {
            pos.min(start + span - size - margin).max(start + margin.min((span - size).max(0) / 2))
        };
        let nx = place(x, width, area.x(), area.width());
        let ny = place(y, height, area.y(), area.height());
        if (nx, ny) != (x, y) {
            move_window(xdisplay, xid, nx * scale, ny * scale);
            flush(xdisplay);
        }
    }
}
/// Main window: grows once, after the first complete render, so that the
/// panels fit without scrolling (the input tabs added a row).
const MAIN_FIT: &str = r#"(() => {
    const area = document.querySelector('.workspace');
    if (!area || !document.styleSheets.length || !document.querySelector('#loops .loop') ||
        !document.querySelector('#chocolate-legend button')) return null;
    return String(Math.ceil(area.scrollHeight - area.clientHeight));
})()"#;
/// Routings window: takes the size of the view it shows, growing or
/// shrinking; app.js publishes each request as "id,width,height".
const ROUTING_FIT: &str = r#"(() => typeof window.fxKitFitRequest === 'string'
    ? window.fxKitFitRequest : null)()"#;
/// Applies every new size request of the page once, within the monitor,
/// for as long as the window lives.
fn fit_requests(win: &gtk::ApplicationWindow, view: &gtk::Widget, script: &'static str) {
    let window = win.downgrade();
    let source = view.downgrade();
    let last = Rc::new(Cell::new(0_i64));
    glib::timeout_add_local(Duration::from_millis(100), move || {
        let (Some(win), Some(view)) = (window.upgrade(), source.upgrade()) else {
            return glib::ControlFlow::Break;
        };
        let last = last.clone();
        let target = win.downgrade();
        webkit::evaluate(&view, script, move |result| {
            let Some(win) = target.upgrade() else { return };
            let Ok(text) = result else { return };
            let parts: Vec<i64> = text.split(',').filter_map(|p| p.trim().parse().ok()).collect();
            let [id, width, height] = parts[..] else { return };
            if id == last.get() {
                return;
            }
            last.set(id);
            if width == 0 && height == 0 || win.is_maximized() {
                return;
            }
            let monitor = win.surface().and_then(|surface| {
                gtk::prelude::WidgetExt::display(&win).monitor_at_surface(&surface)
            });
            let (max_width, max_height) = monitor
                .as_ref()
                .map(|monitor| (monitor.geometry().width() - 40, monitor.geometry().height() - 80))
                .unwrap_or((i32::MAX, i32::MAX));
            let grow = |delta: i64| delta as i32 + if delta > 0 { 2 } else { 0 };
            let new_width = (win.width() + grow(width)).min(max_width).max(320);
            let new_height = (win.height() + grow(height)).min(max_height).max(200);
            if (new_width, new_height) != (win.width(), win.height()) {
                // First into place, then the new size: the window never
                // spills onto the next monitor, not even for a frame.
                if let Some(monitor) = monitor {
                    keep_on_monitor(&win, &monitor.geometry(), new_width, new_height);
                }
                win.set_default_size(new_width, new_height);
            }
        });
        glib::ControlFlow::Continue
    });
}
/// Resizes a window once, by the height difference the page reports, within
/// the height of the monitor. The user's later resizing is left alone.
fn fit_height(
    win: &gtk::ApplicationWindow,
    view: &gtk::Widget,
    script: &'static str,
    shrink: bool,
) {
    let window = win.downgrade();
    let source = view.downgrade();
    let tries = Rc::new(Cell::new(0));
    glib::timeout_add_local(Duration::from_millis(300), move || {
        let (Some(win), Some(view)) = (window.upgrade(), source.upgrade()) else {
            return glib::ControlFlow::Break;
        };
        tries.set(tries.get() + 1);
        if tries.get() > 60 {
            return glib::ControlFlow::Break;
        }
        let done = tries.clone();
        let target = win.downgrade();
        webkit::evaluate(&view, script, move |result| {
            let Some(win) = target.upgrade() else { return };
            let Ok(extra) = result.and_then(|v| v.parse::<i32>().map_err(|e| e.to_string())) else {
                return;
            };
            // Stop polling: the page is ready, whether it needs more room or not.
            done.set(i32::MAX / 2);
            if extra == 0 || (extra < 0 && !shrink) {
                return;
            }
            let limit = win
                .surface()
                .and_then(|surface| {
                    gtk::prelude::WidgetExt::display(&win).monitor_at_surface(&surface)
                })
                .map(|monitor| monitor.geometry().height() - 80)
                .unwrap_or(i32::MAX);
            let height = (win.height() + extra + if extra > 0 { 2 } else { 0 })
                .min(limit)
                .max(200);
            if height != win.height() {
                win.set_default_size(win.width(), height);
            }
        });
        if tries.get() >= i32::MAX / 2 {
            glib::ControlFlow::Break
        } else {
            glib::ControlFlow::Continue
        }
    });
}
fn enable_window_drag(win: &gtk::ApplicationWindow, view: &gtk::Widget) {
    use gtk::gdk::prelude::*;

    let bounds = Rc::new(Cell::new(None::<[f64; 4]>));
    let measured = Rc::new(Cell::new((0, 0)));
    let hitbox = bounds.clone();
    let source = view.downgrade();
    glib::timeout_add_local(Duration::from_millis(150), move || {
        let Some(view) = source.upgrade() else {
            return glib::ControlFlow::Break;
        };
        let size = (view.width(), view.height());
        if size != measured.get() || hitbox.get().is_none() {
            let hitbox = hitbox.clone();
            let measured = measured.clone();
            webkit::evaluate(
                &view,
                r#"(() => {
                const heading = document.querySelector('#modal[open] > .dialog-heading');
                if (!heading) return null;
                heading.classList.add('window-drag-handle');
                const { left, top, right, bottom } = heading.getBoundingClientRect();
                const close = heading.querySelector('button').getBoundingClientRect();
                return JSON.stringify([left, top, Math.min(right, close.left), bottom]);
            })()"#,
                move |result| {
                    if let Ok(value) = result
                        && let Ok(rect) = serde_json::from_str::<[f64; 4]>(&value)
                    {
                        hitbox.set(Some(rect));
                        measured.set(size);
                    }
                },
            );
        }
        glib::ControlFlow::Continue
    });

    // Without a frame the window manager offers no resize border: the outer
    // pixels of the window start a resize, with the matching cursor.
    let motion = gtk::EventControllerMotion::new();
    motion.set_propagation_phase(gtk::PropagationPhase::Capture);
    let hovered = win.downgrade();
    motion.connect_motion(move |_, x, y| {
        if let Some(win) = hovered.upgrade() {
            let cursor = resize_edge(&win, x, y).map(|(_, name)| name);
            win.set_cursor_from_name(cursor);
        }
    });
    win.add_controller(motion);
    let controller = gtk::EventControllerLegacy::new();
    controller.set_propagation_phase(gtk::PropagationPhase::Capture);
    let weak = win.downgrade();
    controller.connect_event(move |_, event| {
        if event.event_type() == gtk::gdk::EventType::ButtonPress
            && event
                .downcast_ref::<gtk::gdk::ButtonEvent>()
                .is_some_and(|button| button.button() == 1)
            && let Some((x, y)) = event.position()
            && let Some(win) = weak.upgrade()
            && let Some((edge, _)) = resize_edge(&win, x, y)
            && let Some(device) = event.device()
            && let Some(surface) = win.surface()
            && let Ok(toplevel) = surface.downcast::<gtk::gdk::Toplevel>()
        {
            toplevel.begin_resize(edge, Some(&device), 1, x, y, event.time());
            return glib::Propagation::Stop;
        }
        if event.event_type() == gtk::gdk::EventType::ButtonPress
            && event
                .downcast_ref::<gtk::gdk::ButtonEvent>()
                .is_some_and(|button| button.button() == 1)
            && let Some([left, top, right, bottom]) = bounds.get()
            && let Some((x, y)) = event.position()
            && (left..right).contains(&x)
            && (top..bottom).contains(&y)
            && let Some(device) = event.device()
            && let Some(surface) = weak.upgrade().and_then(|win| win.surface())
            && let Ok(toplevel) = surface.downcast::<gtk::gdk::Toplevel>()
        {
            toplevel.begin_move(&device, 1, x, y, event.time());
            return glib::Propagation::Stop;
        }
        glib::Propagation::Proceed
    });
    win.add_controller(controller);
}
/// The window edge under the pointer, within the resize border, and its cursor.
fn resize_edge(
    win: &gtk::ApplicationWindow,
    x: f64,
    y: f64,
) -> Option<(gtk::gdk::SurfaceEdge, &'static str)> {
    use gtk::gdk::SurfaceEdge;
    const BORDER: f64 = 6.;
    let (width, height) = (f64::from(win.width()), f64::from(win.height()));
    let (left, right) = (x < BORDER, x > width - BORDER);
    let (top, bottom) = (y < BORDER, y > height - BORDER);
    Some(match (top, bottom, left, right) {
        (true, _, true, _) => (SurfaceEdge::NorthWest, "nw-resize"),
        (true, _, _, true) => (SurfaceEdge::NorthEast, "ne-resize"),
        (_, true, true, _) => (SurfaceEdge::SouthWest, "sw-resize"),
        (_, true, _, true) => (SurfaceEdge::SouthEast, "se-resize"),
        (true, ..) => (SurfaceEdge::North, "n-resize"),
        (_, true, ..) => (SurfaceEdge::South, "s-resize"),
        (_, _, true, _) => (SurfaceEdge::West, "w-resize"),
        (_, _, _, true) => (SurfaceEdge::East, "e-resize"),
        _ => return None,
    })
}
fn window(
    app: &gtk::Application,
    session: &glib::Object,
    origin: &str,
    uri: &str,
    args: &Args,
    parent: Option<(&gtk::Window, &gtk::Widget)>,
) -> gtk::Widget {
    let view = webkit::view(
        session,
        parent.map(|(_, v)| v),
        args.read_only || args.smoke_live || args.smoke_popups,
    );
    let win = gtk::ApplicationWindow::builder()
        .application(app)
        .title("FX-Kit")
        .default_width(args.width)
        // The compact panels on a wide window; fit_height adds what is missing.
        .default_height(730)
        .child(&view)
        .build();
    win.add_css_class("fx-kit-window");
    // A lost X11 compositor acknowledgement can stall paints after a resize.
    win.connect_realize(|win| {
        if let Some(surface) = win.surface() {
            disable_x11_frame_sync(&surface);
        }
    });
    if let Some((parent, _)) = parent {
        win.set_transient_for(Some(parent));
        win.set_destroy_with_parent(true);
        let panel = uri.split('#').next().and_then(|url| {
            url.split_once('?')?
                .1
                .split('&')
                .find_map(|param| param.strip_prefix("panel="))
        });
        if matches!(panel, Some("routing" | "tuner")) {
            win.set_decorated(false);
            enable_window_drag(&win, &view);
        }
        let (width, height) = if panel == Some("tuner") {
            (480, 340)
        } else {
            (1040, 760)
        };
        win.set_default_size(width, height);
        if panel == Some("routing") {
            fit_requests(&win, &view, ROUTING_FIT);
        }
    }
    view.connect_local("run-file-chooser", false, move |values| {
        choose_files(values[1].get::<glib::Object>().unwrap());
        Some(true.to_value())
    });
    let origin = origin.to_owned();
    let allowed = origin.clone();
    view.connect_local("decide-policy", false, move |values| {
        let kind = unsafe { glib::gobject_ffi::g_value_get_enum(values[2].to_glib_none().0) };
        if kind == 0 || kind == 1 {
            let decision = values[1].get::<glib::Object>().unwrap();
            let uri = unsafe {
                webkit::navigation((api()
                    .webkit_navigation_policy_decision_get_navigation_action)(
                    ptr(&decision)
                ))
            };
            if uri.starts_with(&format!("blob:{allowed}/")) {
                unsafe { (api().webkit_policy_decision_download)(ptr(&decision)) };
                return Some(true.to_value());
            }
            if !local(&uri, &allowed) {
                unsafe { (api().webkit_policy_decision_ignore)(ptr(&decision)) };
                return Some(true.to_value());
            }
        }
        Some(false.to_value())
    });
    let weak = win.downgrade();
    let child_args = args.clone();
    let child_session = session.clone();
    let child_app = app.clone();
    let is_child = parent.is_some();
    view.connect_local("create", false, move |values| {
        if is_child {
            return None;
        }
        let action = unsafe { glib::gobject_ffi::g_value_get_boxed(values[1].to_glib_none().0) };
        let uri = webkit::navigation(action);
        if !local(&uri, &origin) {
            return None;
        }
        let parent = weak.upgrade()?;
        let source = values[0].get::<gtk::Widget>().ok()?;
        let view = window(
            &child_app,
            &child_session,
            &origin,
            &uri,
            &child_args,
            Some((parent.upcast_ref(), &source)),
        );
        Some(view.to_value())
    });
    let weak = win.downgrade();
    view.connect_notify_local(Some("title"), move |view, _| {
        if let Some(win) = weak.upgrade() {
            let title = unsafe { webkit::text((api().webkit_web_view_get_title)(ptr(view))) };
            win.set_title(Some(if title.is_empty() { "FX-Kit" } else { &title }));
        }
    });
    let weak = win.downgrade();
    view.connect_local("close", false, move |_| {
        if let Some(win) = weak.upgrade() {
            win.close();
        }
        None
    });
    let retry = Rc::new(Cell::new(0u8));
    let retry_terminated = retry.clone();
    let fallback = uri.to_owned();
    view.connect_local("web-process-terminated", false, move |values| {
        let count = retry_terminated.get();
        if count < 3 {
            retry_terminated.set(count + 1);
            let view = values[0].get::<gtk::Widget>().unwrap();
            let uri = fallback.clone();
            glib::timeout_add_local_once(Duration::from_secs(1), move || webkit::load(&view, &uri));
        }
        None
    });
    let weak = view.downgrade();
    let stalled = Rc::new(Cell::new(0));
    glib::timeout_add_local(Duration::from_secs(2), move || {
        let Some(view) = weak.upgrade() else {
            return glib::ControlFlow::Break;
        };
        let responsive =
            unsafe { (api().webkit_web_view_get_is_web_process_responsive)(ptr(&view)) != 0 };
        stalled.set(if responsive { 0 } else { stalled.get() + 1 });
        if stalled.get() == 3 {
            unsafe { (api().webkit_web_view_terminate_web_process)(ptr(&view)) };
            stalled.set(0);
        }
        glib::ControlFlow::Continue
    });
    if parent.is_none() && (args.smoke_live || args.smoke_popups || args.screenshot.is_some()) {
        let app = app.clone();
        let capture = args.screenshot.clone();
        let finished = Rc::new(Cell::new(false));
        let weak = view.downgrade();
        let tries = Rc::new(Cell::new(0));
        let stage = Rc::new(Cell::new(if args.smoke_popups { 0 } else { 9 }));
        glib::timeout_add_local(Duration::from_millis(500), move || {
            if finished.get() {
                return glib::ControlFlow::Break;
            }
            tries.set(tries.get() + 1);
            if tries.get() > 40 {
                eprintln!("Desktop smoke: timeout");
                std::process::exit(1);
            }
            let Some(view) = weak.upgrade() else {
                return glib::ControlFlow::Break;
            };
            let done = finished.clone();
            let stage = stage.clone();
            let app = app.clone();
            let capture = capture.clone();
            let snapshot = view.clone();
            webkit::evaluate(
                &view,
                r#"(() => {
                    const status=document.querySelector('#status'), original=status?.textContent;
                    const geometry=()=>JSON.stringify(['.status-bar','#loops','#device','#patch'].map(selector=>{const r=document.querySelector(selector)?.getBoundingClientRect();return r&&[r.x,r.y,r.width,r.height]}));
                    const baseline=geometry(); let stable=true;
                    for(const text of ['', 'Pronto', 'Errore: '+ 'molti dettagli '.repeat(400)]) {if(status)status.textContent=text;stable=stable&&geometry()===baseline;}
                    if(status)status.textContent=original;
                    return JSON.stringify({ready:!!(document.styleSheets.length&&document.querySelector('#chocolate-legend button')),width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth+1,statusStable:stable,info:[...document.querySelectorAll('button.help')].every(e=>Math.abs(e.getBoundingClientRect().width-e.getBoundingClientRect().height)<1)});
                })()"#,
                move |result| {
                    let Ok(text) = result else {
                        return;
                    };
                    let Ok(value) = serde_json::from_str::<serde_json::Value>(&text) else {
                        return;
                    };
                    if value["ready"] != true || done.get() {
                        return;
                    }
                    let step = stage.get();
                    if step < 9 {
                        let children = app
                            .windows()
                            .into_iter()
                            .filter(|w| w.child().is_some_and(|v| v != snapshot))
                            .collect::<Vec<_>>();
                        let routing = step % 4 < 2;
                        if step % 2 == 0 && children.is_empty() {
                            stage.set(step + 1);
                            if step == 8 {
                                println!(
                                    "Desktop: frameless Routings and Tuner rendered, closed and reopened"
                                );
                                unsafe {
                                    (api().webkit_web_view_terminate_web_process)(ptr(&snapshot))
                                };
                            } else {
                                let id = if routing {
                                    "routing-open"
                                } else {
                                    "tuner-open"
                                };
                                webkit::evaluate(
                                    &snapshot,
                                    &format!("document.getElementById('{id}').click()"),
                                    |_| {},
                                );
                            }
                        } else if step % 2 == 1
                            && let [child] = children.as_slice()
                            && child.is_mapped()
                            && let Some(view) = child.child()
                        {
                            assert!(
                                !child.is_modal()
                                    && !child.is_decorated()
                                    && child.transient_for().is_some()
                            );
                            let panel = if routing {
                                ".routing-views"
                            } else {
                                "#tuner-reading"
                            };
                            let confirmation = format!(
                                "Boolean(document.querySelector('#modal[open] {panel}')?.getClientRects().length)"
                            );
                            let popup = view.clone();
                            webkit::evaluate(&view, &confirmation, move |result| {
                                if result.as_deref() == Ok("true") && stage.get() == step {
                                    stage.set(step + 1);
                                    webkit::evaluate(
                                        &popup,
                                        "document.getElementById('modal-close').click()",
                                        |_| {},
                                    );
                                }
                            });
                        }
                        return;
                    }
                    done.set(true);
                    if value["overflow"] == true
                        || value["info"] == false
                        || value["statusStable"] == false
                    {
                        eprintln!("Desktop layout: {value}");
                        std::process::exit(1);
                    }
                    println!("Desktop shared UI: {value}");
                    if let Some(path) = capture {
                        webkit::snapshot(&snapshot, path, move |result| {
                            if let Err(e) = result {
                                eprintln!("Screenshot: {e}");
                                std::process::exit(1);
                            }
                            app.quit();
                        });
                    } else {
                        app.quit();
                    }
                },
            );
            glib::ControlFlow::Continue
        });
    }
    if parent.is_none() {
        win.present();
        webkit::load(&view, uri);
        fit_height(&win, &view, MAIN_FIT, false);
    } else {
        // A mapped surface lets WebKit deliver the first frame while the popup loads.
        let weak = win.downgrade();
        view.connect_local("ready-to-show", false, move |_| {
            if let Some(win) = weak.upgrade() {
                win.present();
            }
            None
        });
    }
    view
}
/// File inputs (Carica progetto…, Importa…) open the system file dialog as a
/// window of its own: WebKit's default chooser is a modal dialog that GNOME
/// attaches to the FX-Kit window, where its list could not even be scrolled.
fn choose_files(request: glib::Object) {
    let dialog = gtk::FileDialog::builder().title("Apri file FX-Kit").build();
    if let Some(filter) = request.property::<Option<gtk::FileFilter>>("filter") {
        dialog.set_default_filter(Some(&filter));
    }
    let multiple = request.property::<bool>("select-multiple");
    let finish = move |paths: Vec<PathBuf>| {
        let names = paths
            .iter()
            .filter_map(|p| CString::new(p.to_string_lossy().as_bytes()).ok())
            .collect::<Vec<_>>();
        unsafe {
            if names.is_empty() {
                (api().webkit_file_chooser_request_cancel)(ptr(&request));
            } else {
                let mut list = names.iter().map(|n| n.as_ptr()).collect::<Vec<_>>();
                list.push(std::ptr::null());
                (api().webkit_file_chooser_request_select_files)(ptr(&request), list.as_ptr());
            }
        }
    };
    if multiple {
        dialog.open_multiple(
            None::<&gtk::Window>,
            None::<&gtk::gio::Cancellable>,
            move |result| {
                finish(
                    result
                        .map(|files| {
                            (0..files.n_items())
                                .filter_map(|i| {
                                    files.item(i)?.downcast::<gtk::gio::File>().ok()?.path()
                                })
                                .collect()
                        })
                        .unwrap_or_default(),
                )
            },
        );
    } else {
        dialog.open(
            None::<&gtk::Window>,
            None::<&gtk::gio::Cancellable>,
            move |result| {
                finish(
                    result
                        .ok()
                        .and_then(|file| file.path())
                        .into_iter()
                        .collect(),
                )
            },
        );
    }
}
fn downloads(session: &glib::Object) {
    session.connect_local("download-started", false, move |values| {
        let download = values[1].get::<glib::Object>().unwrap();
        download.connect_local("decide-destination", false, move |values| {
            let download = values[0].get::<glib::Object>().unwrap();
            let suggested = values[1]
                .get::<String>()
                .unwrap_or_else(|_| "FX-Kit.zip".into());
            let suggested = PathBuf::from(suggested)
                .file_name()
                .map(|s| s.to_string_lossy().into_owned())
                .unwrap_or_else(|| "FX-Kit.zip".into());
            let dialog = gtk::FileDialog::builder()
                .title("Salva file FX-Kit")
                .initial_name(suggested)
                .build();
            dialog.save(
                None::<&gtk::Window>,
                None::<&gtk::gio::Cancellable>,
                move |result| {
                    if let Ok(file) = result
                        && let Some(path) = file.path()
                        && let Ok(path) = CString::new(path.to_string_lossy().as_bytes())
                    {
                        unsafe {
                            (api().webkit_download_set_allow_overwrite)(ptr(&download), 1);
                            (api().webkit_download_set_destination)(ptr(&download), path.as_ptr())
                        };
                        return;
                    }
                    unsafe { (api().webkit_download_cancel)(ptr(&download)) };
                },
            );
            Some(true.to_value())
        });
        None
    });
}
fn main() -> Result<()> {
    let args = Args::parse();
    // GTK OpenGL renderer: with Cairo on X11 the previous context panel
    // flickered after every Chocolate D. An explicit choice is kept, and GTK
    // falls back to Cairo by itself when OpenGL is not available.
    if std::env::var_os("GSK_RENDERER").is_none() {
        // SAFETY: still single-threaded, before GTK and WebKit start.
        unsafe { std::env::set_var("GSK_RENDERER", "ngl") };
    }
    glib::set_prgname(Some("fx-kit-gui"));
    glib::set_application_name("FX-Kit");
    webkit::init()?;
    let session = Session::discover(args.session.as_deref())?;
    let uri = session.local_browser_url();
    let origin = session.origin.trim_end_matches('/').to_owned();
    let app = gtk::Application::builder()
        .application_id("it.fxkit.Desktop")
        .flags(gtk::gio::ApplicationFlags::NON_UNIQUE)
        .build();
    app.connect_activate(move |app| {
        gtk::Window::set_default_icon_name("fx-kit");
        let display = gtk::gdk::Display::default().expect("GTK display");
        let style = gtk::CssProvider::new();
        style.load_from_string(&format!(
            ".fx-kit-window {{ background-color: {}; }}",
            webkit::BACKGROUND
        ));
        gtk::style_context_add_provider_for_display(
            &display,
            &style,
            gtk::STYLE_PROVIDER_PRIORITY_APPLICATION,
        );
        let session = webkit::session();
        downloads(&session);
        window(app, &session, &origin, &uri, &args, None);
    });
    app.run_with_args::<&str>(&[]);
    Ok(())
}
