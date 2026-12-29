//! FX-Kit audio runtime: owned processes, JACK DSP, hardware and authenticated API.
#![deny(unsafe_op_in_unsafe_fn)]
#[cfg(not(any(target_os = "linux", target_os = "macos", windows)))]
compile_error!("FX-Kit supports Linux, macOS and Windows");
#[cfg(target_os = "linux")]
pub mod bridge_watch;
#[cfg(target_os = "linux")]
pub mod bridges;
pub mod channels;
#[cfg(target_os = "macos")]
mod coreaudio;
pub mod daw;
pub mod daw_take;
pub mod drums;
pub mod effects;
pub mod engine;
pub mod isolated;
pub mod jack_audio;
pub mod link;
pub mod loop_audio;
pub mod looper;
pub mod matrix;
pub mod outputs;
pub mod paths;
pub mod pedals;
pub mod processes;
pub mod routing;
pub mod routing_graph;
pub mod routing_labels;
pub mod runtime;
pub mod server;
pub mod stage;
