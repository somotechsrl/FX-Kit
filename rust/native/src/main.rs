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
        .default_height(860)
        .child(&view)
        .build();
    if let Some((parent, _)) = parent {
        win.set_transient_for(Some(parent));
        win.set_destroy_with_parent(true);
        win.set_default_size(1040, 760);
    }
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
        let stage = Rc::new(Cell::new(if args.smoke_popups { 0u8 } else { 2u8 }));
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
                    return JSON.stringify({ready:!!document.querySelector('#chocolate-legend button'),width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth+1,statusStable:stable,info:[...document.querySelectorAll('button.help')].every(e=>Math.abs(e.getBoundingClientRect().width-e.getBoundingClientRect().height)<1)});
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
                    if stage.get() == 0 {
                        stage.set(1);
                        webkit::evaluate(
                            &snapshot,
                            "document.querySelector('#routing-open').click()",
                            |_| {},
                        );
                        return;
                    }
                    if stage.get() == 1 {
                        let children = app
                            .windows()
                            .into_iter()
                            .filter(|w| w.child().is_some_and(|v| v != snapshot))
                            .collect::<Vec<_>>();
                        if children.is_empty() {
                            return;
                        }
                        assert!(
                            children
                                .iter()
                                .all(|w| !w.is_modal() && w.transient_for().is_some())
                        );
                        for child in children {
                            child.close();
                        }
                        stage.set(2);
                        println!(
                            "Desktop: independent routing window passed; testing renderer recovery"
                        );
                        unsafe { (api().webkit_web_view_terminate_web_process)(ptr(&snapshot)) };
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
    win.present();
    // Related views receive their first navigation from WebKit itself.
    if parent.is_none() {
        webkit::load(&view, uri);
    }
    view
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
        let session = webkit::session();
        downloads(&session);
        window(app, &session, &origin, &uri, &args, None);
    });
    app.run_with_args::<&str>(&[]);
    Ok(())
}
