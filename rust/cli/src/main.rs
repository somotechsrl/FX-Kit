//! Explicit tools for validating the Rust migration without replacing the stable runtime.
mod host;
use anyhow::{Result, bail};
use clap::{Parser, Subcommand};
use fx_kit_core::{
    api::EngineClient, config::Config, context::Selection, osc::Message, pocket, scenes::SceneStore,
};
use std::{
    io::{self, BufRead},
    path::PathBuf,
};
#[derive(Parser)]
#[command(version, about = "FX-Kit Rust migration tools (Linux)")]
struct Args {
    #[command(subcommand)]
    command: Action,
}
#[derive(Subcommand)]
enum Action {
    Status {
        #[arg(long)]
        session: Option<PathBuf>,
    },
    Catalog {
        #[arg(long)]
        session: Option<PathBuf>,
    },
    InspectScene {
        root: PathBuf,
        ident: String,
        #[arg(long, default_value_t = 4)]
        instances: u16,
    },
    SelfTest,
    Wait {
        #[arg(long)]
        session: Option<PathBuf>,
    },
    OpenWeb {
        #[arg(long)]
        session: Option<PathBuf>,
    },
    HostPlugins,
    /// Process newline-delimited protocol requests on stdin; no device is opened.
    Conformance,
}
fn main() -> Result<()> {
    match Args::parse().command {
        Action::Status { session } => {
            let s = EngineClient::discover(session.as_deref())?.snapshot()?;
            println!("{}", serde_json::to_string_pretty(&s)?);
        }
        Action::Catalog { session } => println!(
            "{}",
            serde_json::to_string_pretty(&EngineClient::discover(session.as_deref())?.catalog()?)?
        ),
        Action::InspectScene {
            root,
            ident,
            instances,
        } => {
            let store = SceneStore::new(&root)?;
            let (_, settings) = store.validate(&ident, instances)?;
            println!("{}", serde_json::to_string_pretty(&settings)?);
        }
        Action::Wait { session } => {
            host::wait(session.as_deref())?;
        }
        Action::OpenWeb { session } => host::open_web(session.as_deref())?,
        Action::HostPlugins => host::plugins()?,
        Action::SelfTest => {
            let data = pocket::select_preset(6)?;
            assert!(pocket::parse_frame(&data)?.crc_ok);
            let m = Message::new("/ping", vec![]);
            assert_eq!(Message::decode(&m.encode()?)?, m);
            println!(
                "Rust core: OSC, Pocket framing and CRC verified; no audio or MIDI device opened."
            );
        }
        Action::Conformance => {
            for line in io::stdin().lock().lines() {
                let answer = (|| -> Result<serde_json::Value> {
                    let value: serde_json::Value = serde_json::from_str(&line?)?;
                    let op = value["op"].as_str().unwrap_or("");
                    let result = match op {
                        "pocket-build" => serde_json::to_value(pocket::build(
                            &serde_json::from_value::<Vec<u8>>(value["payload"].clone())?,
                            1,
                            0,
                        )?)?,
                        "pocket-parse" => {
                            serde_json::to_value(pocket::parse_frame(&serde_json::from_value::<
                                Vec<u8>,
                            >(
                                value["data"].clone()
                            )?)?)?
                        }
                        "pocket-select" => serde_json::to_value(pocket::select_preset(
                            value["index"].as_u64().unwrap_or(100) as u32,
                        )?)?,
                        "pocket-volume" => serde_json::to_value(pocket::preset_volume(
                            value["value"].as_u64().unwrap_or(101) as u32,
                        )?)?,
                        "pocket-param" => serde_json::to_value(pocket::set_param(
                            value["module"].as_u64().unwrap_or(0) as u32,
                            value["algorithm"].as_u64().unwrap_or(0) as u32,
                            value["value"].as_f64().unwrap_or(f64::NAN) as f32,
                        )?)?,
                        "osc-decode" => {
                            serde_json::to_value(Message::decode(&serde_json::from_value::<
                                Vec<u8>,
                            >(
                                value["data"].clone()
                            )?)?)?
                        }
                        "zoom-decode" => serde_json::to_value(fx_kit_core::zoom::decode_patch(
                            &serde_json::from_value::<Vec<u8>>(value["data"].clone())?,
                            9,
                        )?)?,
                        "transition" => serde_json::to_value(fx_kit_core::controls::transition(
                            value["action"].as_str().unwrap_or(""),
                            value["state"].as_i64().unwrap_or(-1) as i32,
                            value["length"].as_f64().unwrap_or(0.),
                        ))?,
                        "gfx-preset" => serde_json::to_value(fx_kit_core::gfx::preset(
                            &serde_json::from_value::<Vec<u8>>(value["data"].clone())?,
                        )?)?,
                        "gfx-midi" => serde_json::to_value(fx_kit_core::gfx::midi_bindings(
                            value["xml"].as_str().unwrap_or("").as_bytes(),
                        )?)?,
                        "gestures" => {
                            let mut selection =
                                Selection::new(serde_json::from_value(value["config"].clone())?)?;
                            selection.selected = serde_json::from_value(value["selected"].clone())?;
                            serde_json::to_value(selection.gesture_bindings()?)?
                        }
                        "dispatch" => {
                            let c: Config = serde_json::from_value(value["config"].clone())?;
                            let mut s = Selection::new(c)?;
                            if let Some(selected) = value.get("selected") {
                                s.selected = serde_json::from_value(selected.clone())?;
                            }
                            let commands = s.dispatch(value["action"].as_str().unwrap_or(""))?;
                            serde_json::json!({"selected":s.selected,"commands":commands,"holds":s.long_actions()})
                        }
                        _ => bail!("Unknown conformance operation"),
                    };
                    Ok(result)
                })();
                match answer {
                    Ok(value) => println!("{value}"),
                    Err(e) => println!("{}", serde_json::json!({"error":e.to_string()})),
                }
            }
        }
    }
    Ok(())
}
