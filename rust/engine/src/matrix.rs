//! Transparent gain stages for explicitly selected external JACK connections.
use crate::jack_audio::{GainStage, Graph, Ports};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::collections::BTreeMap;
pub type Pair = (String, String);
#[derive(Default)]
pub struct Matrix {
    stages: BTreeMap<Pair, GainStage>,
    gains: BTreeMap<Pair, f64>,
}
impl Matrix {
    pub fn view(&mut self, raw: &Ports) -> Ports {
        self.stages.retain(|(source, target), stage| {
            stage.alive()
                && raw
                    .get(source)
                    .is_some_and(|p| p.connections.contains(&stage.inputs()[0]))
                && raw
                    .get(&stage.outputs()[0])
                    .is_some_and(|p| p.connections.contains(target))
        });
        let mut ports = raw.clone();
        for (source, target) in self.stages.keys() {
            if let Some(p) = ports.get_mut(source)
                && !p.connections.contains(target)
            {
                p.connections.push(target.clone());
            }
            if let Some(p) = ports.get_mut(target)
                && !p.connections.contains(source)
            {
                p.connections.push(source.clone());
            }
        }
        ports
    }
    pub fn change(
        &mut self,
        graph: &Graph,
        pairs: &[Pair],
        enabled: Option<bool>,
        db: Option<f64>,
    ) -> Result<()> {
        ensure!(
            !pairs.is_empty() && pairs.len() <= 2,
            "Coppie JACK non valide"
        );
        let raw = graph.read();
        let ports = self.view(&raw);
        for (source, target) in pairs {
            let source = ports.get(source).context("Sorgente JACK non disponibile")?;
            let target = ports
                .get(target)
                .context("Destinazione JACK non disponibile")?;
            ensure!(
                source.audio && source.output && target.audio && !target.output,
                "Direzione audio non valida"
            );
        }
        let active = pairs
            .iter()
            .filter(|(s, t)| ports[s].connections.contains(t))
            .cloned()
            .collect::<Vec<_>>();
        if let Some(db) = db {
            ensure!(
                db.is_finite() && (-60. ..=6.).contains(&db),
                "Volume matrice non valido"
            );
            ensure!(!active.is_empty(), "Attiva prima il collegamento");
            if db == 0. {
                for pair in &active {
                    graph.connect(&pair.0, &pair.1)?;
                }
                for pair in active {
                    self.stages.remove(&pair);
                    self.gains.insert(pair, 0.);
                }
                return Ok(());
            }
            let mut opened = BTreeMap::new();
            for pair in &active {
                if !self.stages.contains_key(pair) {
                    let stage = GainStage::new(&format!(
                        "FXKit_Rust_Matrix_{}",
                        uuid::Uuid::new_v4().simple()
                    ))?;
                    graph.connect(&pair.0, &stage.inputs()[0])?;
                    graph.connect(&stage.outputs()[0], &pair.1)?;
                    opened.insert(pair.clone(), stage);
                }
            }
            for pair in &active {
                graph.disconnect(&pair.0, &pair.1)?;
            }
            self.stages.extend(opened);
            for pair in active {
                self.stages[&pair].gain(if db <= -60. {
                    0.
                } else {
                    fx_kit_core::audio::db_gain(db)
                });
                self.gains.insert(pair, db);
            }
        } else if enabled == Some(true) {
            for pair in pairs {
                if active.contains(pair) {
                    continue;
                }
                let gain = self.gains.get(pair).copied().unwrap_or(0.);
                if gain == 0. {
                    graph.connect(&pair.0, &pair.1)?;
                } else {
                    let stage = GainStage::new(&format!(
                        "FXKit_Rust_Matrix_{}",
                        uuid::Uuid::new_v4().simple()
                    ))?;
                    graph.connect(&pair.0, &stage.inputs()[0])?;
                    graph.connect(&stage.outputs()[0], &pair.1)?;
                    stage.gain(if gain <= -60. {
                        0.
                    } else {
                        fx_kit_core::audio::db_gain(gain)
                    });
                    self.stages.insert(pair.clone(), stage);
                }
            }
        } else {
            for pair in active {
                graph.disconnect(&pair.0, &pair.1)?;
                self.stages.remove(&pair);
            }
        }
        Ok(())
    }
    pub fn volumes(&self) -> Vec<Value> {
        self.gains
            .iter()
            .filter(|(_, db)| **db != 0.)
            .map(|(pair, db)| json!({"pair":[pair.0,pair.1],"db":db}))
            .collect()
    }
    pub fn levels(&self) -> Value {
        json!({"sources":{},"routes":self.stages.iter().map(|(pair,stage)|json!({"pair":[pair.0,pair.1],"peak":stage.peaks()[0]})).collect::<Vec<_>>()})
    }
}
