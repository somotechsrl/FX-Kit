//! FX-Kit audio runtime: owned processes, JACK DSP, hardware and authenticated API.
#![deny(unsafe_op_in_unsafe_fn)]
#[cfg(not(any(target_os = "linux", windows)))]
compile_error!("FX-Kit supports Linux and Windows");
#[cfg(unix)]
pub mod bridge_watch;
#[cfg(unix)]
pub mod bridges;
pub mod channels;
pub mod drums;
pub mod effects;
pub mod engine;
pub mod isolated;
pub mod jack_audio;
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
