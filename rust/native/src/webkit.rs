//! Small ABI bridge to the system WebKitGTK 6 library (the same GTK4/glib as the shell).
use anyhow::Result;
use gtk::{
    glib::{self, translate::*},
    prelude::*,
};
use libloading::Library;
use std::{
    ffi::{CStr, CString, c_char, c_void},
    sync::OnceLock,
};
pub type Ptr = *mut c_void;
pub const BACKGROUND: &str = "#14191c";
type Callback = unsafe extern "C" fn(Ptr, Ptr, Ptr);
macro_rules! api {
    ($($name:ident: $ty:ty),* $(,)?) => {
        pub struct Api { _library: Library, $(pub $name: $ty,)* }
        impl Api { unsafe fn load() -> Result<Self> { unsafe {
            let library = Library::new("libwebkitgtk-6.0.so.4")?;
            $(let $name = *library.get::<$ty>(concat!(stringify!($name),"\0").as_bytes())?;)*
            Ok(Self {_library:library,$($name,)*})
        } } }
    }
}
api! {
    webkit_web_view_get_type: unsafe extern "C" fn()->usize,
    webkit_network_session_new_ephemeral: unsafe extern "C" fn()->Ptr,
    webkit_web_view_load_uri: unsafe extern "C" fn(Ptr,*const c_char),
    webkit_web_view_set_background_color: unsafe extern "C" fn(Ptr,*const gtk::gdk::ffi::GdkRGBA),
    webkit_web_view_get_settings: unsafe extern "C" fn(Ptr)->Ptr,
    webkit_settings_set_hardware_acceleration_policy: unsafe extern "C" fn(Ptr,i32),
    webkit_web_view_get_title: unsafe extern "C" fn(Ptr)->*const c_char,
    webkit_navigation_policy_decision_get_navigation_action: unsafe extern "C" fn(Ptr)->Ptr,
    webkit_navigation_action_get_request: unsafe extern "C" fn(Ptr)->Ptr,
    webkit_uri_request_get_uri: unsafe extern "C" fn(Ptr)->*const c_char,
    webkit_policy_decision_ignore: unsafe extern "C" fn(Ptr),
    webkit_policy_decision_download: unsafe extern "C" fn(Ptr),
    webkit_web_view_get_user_content_manager: unsafe extern "C" fn(Ptr)->Ptr,
    webkit_user_script_new: unsafe extern "C" fn(*const c_char,i32,i32,Ptr,Ptr)->Ptr,
    webkit_user_content_manager_add_script: unsafe extern "C" fn(Ptr,Ptr),
    webkit_user_script_unref: unsafe extern "C" fn(Ptr),
    webkit_download_set_destination: unsafe extern "C" fn(Ptr,*const c_char),
    webkit_download_set_allow_overwrite: unsafe extern "C" fn(Ptr,i32),
    webkit_download_cancel: unsafe extern "C" fn(Ptr),
    webkit_file_chooser_request_select_files: unsafe extern "C" fn(Ptr,*const *const c_char),
    webkit_file_chooser_request_cancel: unsafe extern "C" fn(Ptr),
    webkit_web_view_evaluate_javascript: unsafe extern "C" fn(Ptr,*const c_char,isize,*const c_char,*const c_char,Ptr,Option<Callback>,Ptr),
    webkit_web_view_evaluate_javascript_finish: unsafe extern "C" fn(Ptr,Ptr,*mut *mut glib::ffi::GError)->Ptr,
    jsc_value_to_string: unsafe extern "C" fn(Ptr)->*mut c_char,
    webkit_web_view_get_snapshot: unsafe extern "C" fn(Ptr,i32,i32,Ptr,Option<Callback>,Ptr),
    webkit_web_view_get_snapshot_finish: unsafe extern "C" fn(Ptr,Ptr,*mut *mut glib::ffi::GError)->Ptr,
    webkit_web_view_terminate_web_process: unsafe extern "C" fn(Ptr),
    webkit_web_view_get_is_web_process_responsive: unsafe extern "C" fn(Ptr)->i32,
}
static API: OnceLock<Api> = OnceLock::new();
pub fn init() -> Result<()> {
    if API.get().is_none() {
        let _ = API.set(unsafe { Api::load()? });
    }
    Ok(())
}
pub fn api() -> &'static Api {
    API.get().expect("WebKit initialized")
}
pub fn ptr(object: &impl IsA<glib::Object>) -> Ptr {
    object.as_ref().as_ptr() as Ptr
}
pub unsafe fn text(value: *const c_char) -> String {
    if value.is_null() {
        String::new()
    } else {
        unsafe { CStr::from_ptr(value) }
            .to_string_lossy()
            .into_owned()
    }
}
pub fn session() -> glib::Object {
    unsafe {
        from_glib_full(
            (api().webkit_network_session_new_ephemeral)() as *mut glib::gobject_ffi::GObject
        )
    }
}
pub fn view(session: &glib::Object, parent: Option<&gtk::Widget>, read_only: bool) -> gtk::Widget {
    let kind = unsafe { glib::Type::from_glib((api().webkit_web_view_get_type)()) };
    let object = if let Some(parent) = parent {
        glib::Object::builder_with_type(kind)
            .property("related-view", parent)
            .build()
    } else {
        glib::Object::builder_with_type(kind)
            .property("network-session", session)
            .build()
    };
    let widget = object
        .downcast::<gtk::Widget>()
        .expect("WebKit is a GTK widget");
    unsafe {
        let background = gtk::gdk::RGBA::parse(BACKGROUND).expect("valid FX-Kit background");
        (api().webkit_web_view_set_background_color)(ptr(&widget), background.to_glib_none().0);
        let settings = (api().webkit_web_view_get_settings)(ptr(&widget));
        (api().webkit_settings_set_hardware_acceleration_policy)(settings, 1);
        // Popups open the shared routing surface in a related view.
        let settings: glib::Object = from_glib_none(settings as *mut glib::gobject_ffi::GObject);
        settings.set_property("javascript-can-open-windows-automatically", true);
        if read_only {
            let script=CString::new("const originalFetch=window.fetch;window.fetch=(url,options={})=> /^(GET|HEAD)$/i.test(options.method||'GET')?originalFetch(url,options):Promise.reject(new Error('Modalità sola lettura')); ").unwrap();
            let script = (api().webkit_user_script_new)(
                script.as_ptr(),
                0,
                0,
                std::ptr::null_mut(),
                std::ptr::null_mut(),
            );
            (api().webkit_user_content_manager_add_script)(
                (api().webkit_web_view_get_user_content_manager)(ptr(&widget)),
                script,
            );
            (api().webkit_user_script_unref)(script);
        }
    }
    widget
}
pub fn load(view: &gtk::Widget, url: &str) {
    let url = CString::new(url).expect("valid URL");
    unsafe { (api().webkit_web_view_load_uri)(ptr(view), url.as_ptr()) }
}
pub fn navigation(action: Ptr) -> String {
    unsafe {
        text((api().webkit_uri_request_get_uri)((api()
            .webkit_navigation_action_get_request)(
            action
        )))
    }
}
type Evaluation = Box<dyn FnOnce(Result<String, String>)>;
pub fn evaluate(
    view: &gtk::Widget,
    script: &str,
    done: impl FnOnce(Result<String, String>) + 'static,
) {
    unsafe extern "C" fn finish(view: Ptr, result: Ptr, data: Ptr) {
        unsafe {
            let done = Box::from_raw(data as *mut Evaluation);
            let mut error = std::ptr::null_mut();
            let value =
                (api().webkit_web_view_evaluate_javascript_finish)(view, result, &mut error);
            if !error.is_null() {
                let error: glib::Error = from_glib_full(error);
                done(Err(error.to_string()));
                return;
            }
            if value.is_null() {
                done(Err("JavaScript result missing".into()));
                return;
            }
            let raw = (api().jsc_value_to_string)(value);
            let output = text(raw);
            glib::ffi::g_free(raw as Ptr);
            glib::gobject_ffi::g_object_unref(value as *mut _);
            done(Ok(output));
        }
    }
    let script = CString::new(script).unwrap();
    let callback: Box<Evaluation> = Box::new(Box::new(done));
    unsafe {
        (api().webkit_web_view_evaluate_javascript)(
            ptr(view),
            script.as_ptr(),
            -1,
            std::ptr::null(),
            std::ptr::null(),
            std::ptr::null_mut(),
            Some(finish),
            Box::into_raw(callback) as Ptr,
        )
    }
}
pub fn snapshot(
    view: &gtk::Widget,
    path: std::path::PathBuf,
    done: impl FnOnce(Result<(), String>) + 'static,
) {
    type Capture = Box<dyn FnOnce(Result<gtk::gdk::Texture, String>)>;
    unsafe extern "C" fn finish(view: Ptr, result: Ptr, data: Ptr) {
        unsafe {
            let done = Box::from_raw(data as *mut Capture);
            let mut error = std::ptr::null_mut();
            let texture = (api().webkit_web_view_get_snapshot_finish)(view, result, &mut error);
            if !error.is_null() {
                let e: glib::Error = from_glib_full(error);
                done(Err(e.to_string()));
            } else if texture.is_null() {
                done(Err("Snapshot missing".into()));
            } else {
                done(Ok(from_glib_full(
                    texture as *mut gtk::gdk::ffi::GdkTexture,
                )));
            }
        }
    }
    let callback: Box<Capture> = Box::new(Box::new(move |result| {
        done(result.and_then(|texture| texture.save_to_png(path).map_err(|e| e.to_string())))
    }));
    unsafe {
        (api().webkit_web_view_get_snapshot)(
            ptr(view),
            0,
            0,
            std::ptr::null_mut(),
            Some(finish),
            Box::into_raw(callback) as Ptr,
        )
    }
}
