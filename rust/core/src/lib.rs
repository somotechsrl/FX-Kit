//! Shared Linux engine primitives. No Python runtime is used by this crate.
#![forbid(unsafe_code)]
#[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
compile_error!("FX-Kit supports Linux, macOS and Windows");
pub mod api;
pub mod audio;
pub mod chocolate;
pub mod clock;
pub mod config;
pub mod context;
pub mod controls;
pub mod gfx;
pub mod midi;
pub mod osc;
pub mod parameters;
pub mod pedal_map;
pub mod pitch;
pub mod pocket;
pub mod progress;
pub mod scenes;
pub mod zoom;
