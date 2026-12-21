//! Transparent gain stages for explicitly selected external JACK connections.
use crate::jack_audio::{GainStage, Graph, Ports};
use anyhow::{Context, Result, ensure};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
pub type Pair = (String, String);
#[derive(Default)]
pub struct Matrix {
    stages: BTreeMap<Pair, GainStage>,
    gains: BTreeMap<Pair, f64>,
    /// Connections chosen in the matrix. `Some(since)` while waiting: a card
    /// listed in Routings has its bridge still closed, or its ports are not
    /// active yet, or they vanished while the bridge restarted. Retried until
    /// JACK shows the connection (`None`), for at most PENDING_LIMIT.
    wanted: BTreeMap<Pair, Option<std::time::Instant>>,
    checked: Option<std::time::Instant>,
}
const PENDING_LIMIT: std::time::Duration = std::time::Duration::from_secs(20);
fn client(port: &str) -> &str {
    port.split_once(':').map_or(port, |(client, _)| client)
}
impl Matrix {
    /// Clients the matrix needs open: (sources, destinations).
    pub fn clients(&self) -> (BTreeSet<String>, BTreeSet<String>) {
        let sources = self
            .wanted
            .keys()
            .map(|(s, _)| client(s).to_owned())
            .collect();
        let targets = self
            .wanted
            .keys()
            .map(|(_, t)| client(t).to_owned())
            .collect();
        (sources, targets)
    }
    /// Makes the wanted connections whose ports have appeared. A connection
    /// made earlier and removed from outside FX-Kit, ports still present, is
    /// forgotten rather than forced back.
    pub fn tick(&mut self, graph: &Graph) -> Result<()> {
        let now = std::time::Instant::now();
        if self.wanted.is_empty()
            || self
                .checked
                .is_some_and(|t| now < t + std::time::Duration::from_millis(500))
        {
            return Ok(());
        }
        self.checked = Some(now);
        let raw = graph.read();
        let ports = self.live(&raw);
        let mut errors = vec![];
        for (pair, since) in std::mem::take(&mut self.wanted) {
            let present = raw.contains_key(&pair.0) && raw.contains_key(&pair.1);
            let connected = ports
                .get(&pair.0)
                .is_some_and(|p| p.connections.contains(&pair.1));
            match since {
                _ if connected => {
                    self.wanted.insert(pair, None);
                }
                // Made, then removed from outside FX-Kit: forgotten.
                None if present => {}
                // Made, then its bridge went away: wait for it again.
                None => {
                    self.wanted.insert(pair, Some(now));
                }
                Some(since) if now.duration_since(since) > PENDING_LIMIT => {
                    errors.push(anyhow::anyhow!(
                        "{} → {} non collegato: porte non disponibili",
                        pair.0,
                        pair.1
                    ));
                }
                Some(since) => {
                    // The ports of a bridge just opened may not accept a
                    // connection yet: tried again at the next check.
                    if present {
                        let _ = self.connect(graph, &pair);
                    }
                    self.wanted.insert(pair, Some(since));
                }
            }
        }
        errors.into_iter().next().map_or(Ok(()), Err)
    }
    fn connect(&mut self, graph: &Graph, pair: &Pair) -> Result<()> {
        let gain = self.gains.get(pair).copied().unwrap_or(0.);
        if gain == 0. {
            return graph.connect(&pair.0, &pair.1);
        }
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
        Ok(())
    }
    /// The JACK connections, those through a gain stage included, and the
    /// connections still waiting.
    pub fn view(&mut self, raw: &Ports) -> Ports {
        let mut ports = self.live(raw);
        // A connection waiting for its bridge already shows as chosen.
        for ((source, target), _) in self.wanted.iter().filter(|(_, since)| since.is_some()) {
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
    fn live(&mut self, raw: &Ports) -> Ports {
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
    /// `listed` holds the JACK ports plus the cards whose bridge opens on
    /// demand: a connection to one of these waits for its ports.
    pub fn change(
        &mut self,
        graph: &Graph,
        listed: &Ports,
        pairs: &[Pair],
        enabled: Option<bool>,
        db: Option<f64>,
    ) -> Result<()> {
        ensure!(
            !pairs.is_empty() && pairs.len() <= 2,
            "Coppie JACK non valide"
        );
        let raw = graph.read();
        let ports = self.view(listed);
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
            // Waiting connections keep the volume for when they are made.
            let (active, waiting): (Vec<_>, Vec<_>) = active
                .into_iter()
                .partition(|(s, t)| raw.get(s).is_some_and(|_| raw.contains_key(t)));
            for pair in waiting {
                self.gains.insert(pair, db);
            }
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
                if raw.contains_key(&pair.0) && raw.contains_key(&pair.1) {
                    self.connect(graph, pair)?;
                }
                self.wanted
                    .insert(pair.clone(), Some(std::time::Instant::now()));
            }
        } else {
            for pair in pairs {
                self.wanted.remove(pair);
            }
            for pair in active {
                if raw.contains_key(&pair.0) {
                    graph.disconnect(&pair.0, &pair.1)?;
                }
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
