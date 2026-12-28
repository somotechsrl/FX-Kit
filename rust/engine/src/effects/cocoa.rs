//! The Cocoa application of the Carla host process. Carla leaves the events of
//! the plug-in windows to its own Qt program, absent here: the host serves them.
use anyhow::{Result, ensure};
use objc2::{class, msg_send, rc::autoreleasepool, runtime::AnyObject};

#[link(name = "AppKit", kind = "framework")]
unsafe extern "C" {
    static NSDefaultRunLoopMode: *const AnyObject;
}
unsafe extern "C" {
    fn pthread_main_np() -> i32;
}

fn application() -> *mut AnyObject {
    // SAFETY: called on the main thread only, as checked by `start`.
    unsafe { msg_send![class!(NSApplication), sharedApplication] }
}

/// Windows without a Dock icon or a menu bar of their own.
pub fn start() -> Result<()> {
    const ACCESSORY: isize = 1;
    // SAFETY: no arguments; AppKit requires the main thread.
    ensure!(
        unsafe { pthread_main_np() } == 1,
        "Carla richiede il thread principale"
    );
    autoreleasepool(|_| {
        let app = application();
        // SAFETY: both selectors exist since macOS 10.6, with these types.
        unsafe {
            let _: bool = msg_send![app, setActivationPolicy: ACCESSORY];
            let _: () = msg_send![app, finishLaunching];
        }
    });
    Ok(())
}

/// Serves the pending events, with a bound to leave time for the requests.
pub fn dispatch_events() {
    autoreleasepool(|_| {
        let app = application();
        for _ in 0..64 {
            // SAFETY: a null date returns at once; the event lives until the pool ends.
            unsafe {
                let event: *mut AnyObject = msg_send![
                    app,
                    nextEventMatchingMask: u64::MAX,
                    untilDate: std::ptr::null::<AnyObject>(),
                    inMode: NSDefaultRunLoopMode,
                    dequeue: true
                ];
                if event.is_null() {
                    break;
                }
                let _: () = msg_send![app, sendEvent: event];
            }
        }
    });
}

/// The browser is in front when a plug-in window is asked for.
pub fn come_forward() {
    // SAFETY: the application exists since `start`.
    unsafe {
        let _: () = msg_send![application(), activateIgnoringOtherApps: true];
    }
}
