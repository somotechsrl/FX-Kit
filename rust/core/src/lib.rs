//! Shared Linux engine primitives. No Python runtime is used by this crate.
#![forbid(unsafe_code)]
#[cfg(not(target_os = "linux"))]
compile_error!("FX-Kit supports Linux only");
pub mod api;
pub mod audio;
pub mod clock;
pub mod config;
pub mod context;
pub mod controls;
pub mod gfx;
pub mod midi;
pub mod osc;
pub mod parameters;
pub mod pitch;
pub mod pocket;
pub mod progress;
pub mod scenes;
pub mod zoom;
