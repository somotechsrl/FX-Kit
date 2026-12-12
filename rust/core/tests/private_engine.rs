//! Real audio integration; only packaging/validate_audio_runtime.py --rust-client
//! may provide the explicitly marked private IPC fixture. No desktop data is used.
use anyhow::{Result, bail, ensure};
use fx_kit_core::{
    api::{Command, EngineClient, Snapshot},
    context::Context,
};
use serde_json::json;
use std::{
    path::PathBuf,
    thread,
    time::{Duration, Instant},
};
fn wait(client: &EngineClient, condition: impl Fn(&Snapshot) -> bool) -> Result<Snapshot> {
    let deadline = Instant::now() + Duration::from_secs(30);
    loop {
        let state = client.snapshot()?;
        if condition(&state) {
            return Ok(state);
        }
        if Instant::now() > deadline {
            bail!("Private engine did not converge: {}", state.status);
        }
        thread::sleep(Duration::from_millis(50));
    }
}
#[test]
#[ignore = "Requires the marked private JACK/IPC fixture; run packaging/validate_audio_runtime.py --rust-client"]
fn typed_rust_commands_control_private_audio_and_scenes() -> Result<()> {
    let path = PathBuf::from(
        std::env::var_os("FX_KIT_QA_SESSION")
            .ok_or_else(|| anyhow::anyhow!("Missing private QA session"))?,
    );
    let manifest: serde_json::Value = serde_json::from_slice(&std::fs::read(&path)?)?;
    ensure!(
        manifest["qa_private_ipc"] == true,
        "Refusing to send audio commands without a marked private IPC fixture"
    );
    let client = EngineClient::discover(Some(&path))?;
    let catalog = client.catalog()?;
    ensure!(
        catalog.instances == 4,
        "Fixture must expose four loop engines"
    );
    wait(&client, |s| s.ready && s.effects.state.connected)?;
    client.command(&Command::DrumSettings {
        settings: json!({"quantized":false,"intro":0,"stop_fade_seconds":0,"bars":1,"tempo":120}),
    })?;
    wait(&client, |s| {
        !s.drums.settings.quantized
            && s.drums.settings.intro == 0
            && s.drums.settings.stop_fade_seconds == 0.
    })?;
    client.command(&Command::Context {
        context: Context::Number(1),
    })?;
    wait(&client, |s| s.selected == Context::Number(1))?;
    client.command(&Command::Chocolate {
        letter: "D".into(),
        held: false,
        context: Context::Number(1),
    })?;
    wait(&client, |s| s.selected == Context::Number(2))?;
    client.command(&Command::Chocolate {
        letter: "D".into(),
        held: true,
        context: Context::Number(2),
    })?;
    wait(&client, |s| s.selected == Context::Number(1))?;
    client.command(&Command::Loop {
        r#loop: 1,
        action: "record_play".into(),
    })?;
    wait(&client, |s| s.loops[0].state == 2)?;
    thread::sleep(Duration::from_millis(350));
    client.command(&Command::Loop {
        r#loop: 1,
        action: "record_play".into(),
    })?;
    let recorded = wait(&client, |s| {
        s.loops[0].state == 4 && s.loops[0].loop_seconds > 0.1
    })?;
    let length = recorded.loops[0].loop_seconds;
    client.command(&Command::LoopVolume {
        r#loop: 1,
        db: -12.3456,
    })?;
    wait(&client, |s| {
        s.loops[0]
            .volume_db
            .is_some_and(|db| (db + 12.3456).abs() < 0.001)
    })?;
    client.command(&Command::LoopPan {
        r#loop: 1,
        pan: -50.,
    })?;
    wait(&client, |s| (s.loops[0].pan + 50.).abs() < 0.01)?;
    client.command(&Command::Loop {
        r#loop: 1,
        action: "overdub".into(),
    })?;
    wait(&client, |s| s.loops[0].state == 5)?;
    thread::sleep(Duration::from_millis(150));
    client.command(&Command::Loop {
        r#loop: 1,
        action: "overdub".into(),
    })?;
    wait(&client, |s| s.loops[0].state == 4)?;
    client.command(&Command::Loop {
        r#loop: 1,
        action: "undo".into(),
    })?;
    client.command(&Command::Master {
        action: "stop".into(),
    })?;
    wait(&client, |s| {
        s.loops
            .iter()
            .all(|l| matches!(l.state, 0 | 14) && !l.transport_busy)
    })?;
    client.command(&Command::Scene {
        action: "save".into(),
        name: "Rust private QA".into(),
        confirmed: false,
    })?;
    wait(&client, |s| {
        !s.scenes_busy && s.scenes.iter().any(|e| e.name == "Rust private QA")
    })?;
    client.command(&Command::Loop {
        r#loop: 1,
        action: "clear".into(),
    })?;
    wait(&client, |s| {
        s.loops[0].state == 0 && !s.loops[0].transport_busy
    })?;
    client.command(&Command::Scene {
        action: "load".into(),
        name: "Rust private QA".into(),
        confirmed: false,
    })?;
    wait(&client, |s| {
        !s.scenes_busy
            && (s.loops[0].loop_seconds - length).abs() < 0.03
            && (s.loops[0].pan + 50.).abs() < 0.01
    })?;
    client.command(&Command::Scene {
        action: "delete".into(),
        name: "Rust private QA".into(),
        confirmed: true,
    })?;
    wait(&client, |s| !s.scenes_busy && s.scenes.is_empty())?;
    ensure!(
        client
            .command(&Command::LoopVolume { r#loop: 1, db: 1. })
            .is_err(),
        "Invalid gain accepted"
    );
    ensure!(
        !client.routing()?.endpoints.is_empty(),
        "JACK routing endpoints missing"
    );
    println!(
        "PASS Rust client: private four-loop audio, Chocolate, REC/PLAY, DUB/Undo, gain precision, stereo pan, scene save/load/delete and JACK endpoint readback"
    );
    Ok(())
}
