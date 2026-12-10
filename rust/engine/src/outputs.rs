//! Shared per-destination gain, channel order and meter path for all JACK modes.
use crate::{jack_audio::GainStage, paths::Preferences, routing::add_pairs};
use anyhow::Result;
use std::collections::{BTreeMap, BTreeSet};
pub fn plan(
    stages: &mut BTreeMap<Vec<String>, GainStage>,
    outputs: Vec<Vec<String>>,
    preferences: &Preferences,
    out: &[String],
    wanted: &mut BTreeSet<(String, String)>,
    owned_inputs: &mut BTreeSet<String>,
    owned_outputs: &mut BTreeSet<String>,
) -> Result<()> {
    stages.retain(|pair, _| outputs.contains(pair));
    for pair in outputs {
        if !stages.contains_key(&pair) {
            stages.insert(
                pair.clone(),
                GainStage::new(&format!(
                    "FXKit_Rust_Destination_{}",
                    uuid::Uuid::new_v4().simple()
                ))?,
            );
        }
        let stage = &stages[&pair];
        let db = db(preferences, &pair);
        stage.gain(if db <= -60. {
            0.
        } else {
            fx_kit_core::audio::db_gain(db)
        });
        let ins = stage.inputs();
        let outs = stage.outputs();
        let mut target = pair.clone();
        if preferences.output_channel_swaps.contains(&pair) {
            target.reverse();
        }
        add_pairs(wanted, out, &ins);
        add_pairs(wanted, &outs, &target);
        owned_inputs.extend(ins);
        owned_outputs.extend(outs);
    }
    Ok(())
}
pub fn db(preferences: &Preferences, ports: &[String]) -> f64 {
    preferences
        .output_levels
        .iter()
        .find(|p| p["ports"] == serde_json::json!(ports))
        .and_then(|p| p["db"].as_f64())
        .filter(|v| v.is_finite())
        .unwrap_or(0.)
        .clamp(-60., 6.)
}
