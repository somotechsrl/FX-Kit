//! Linux audio runtime: owned processes, JACK DSP, hardware and authenticated API.
#![deny(unsafe_op_in_unsafe_fn)]
#[cfg(not(target_os = "linux"))]
compile_error!("FX-Kit supports Linux only");
pub mod drums;
pub mod effects;
pub mod engine;
pub mod jack_audio;
pub mod looper;
pub mod paths;
pub mod pedals;
pub mod processes;
pub mod server;
