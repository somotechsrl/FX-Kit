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
    /// When a connection lost outside FX-Kit was last made again.
    remade: BTreeMap<Pair, std::time::Instant>,
    checked: Option<std::time::Instant>,
    /// The user's choices, kept in the preferences: changed only by the
    /// matrix itself, never by a card that is missing for a while.
    saved: BTreeMap<Pair, f64>,
    /// `saved` changed since the preferences were written.
    dirty: bool,
}
const PENDING_LIMIT: std::time::Duration = std::time::Duration::from_secs(20);
/// A connection lost again this soon after it was made again is being removed
/// on purpose by another program: left alone, but still among the saved ones.
const INSIST: std::time::Duration = std::time::Duration::from_secs(10);
/// What to do with a wanted connection at a check.
#[derive(Debug, PartialEq)]
enum Step {
    Made,
    /// Lost with its ports present: a bridge reopened between two checks.
    Remake,
    Leave,
    Wait(std::time::Instant),
    Expired,
}
/// `card`: a missing port belongs to a card still plugged in, whose bridge
/// reopens by itself and may need longer than PENDING_LIMIT.
fn step(
    since: Option<std::time::Instant>,
    connected: bool,
    present: bool,
    card: bool,
    remade: Option<std::time::Instant>,
    now: std::time::Instant,
) -> Step {
    match since {
        _ if connected => Step::Made,
        None if present && remade.is_some_and(|t| now.duration_since(t) < INSIST) => Step::Leave,
        None if present => Step::Remake,
        None => Step::Wait(now),
        Some(since) if now.duration_since(since) > PENDING_LIMIT && !card => Step::Expired,
        Some(since) => Step::Wait(since),
    }
}
fn client(port: &str) -> &str {
    port.split_once(':').map_or(port, |(client, _)| client)
}
impl Matrix {
    /// The matrix of the saved routes: each one waits for its ports.
    pub fn restore(routes: &[crate::paths::MatrixRoute]) -> Self {
        let mut matrix = Self::default();
        let now = std::time::Instant::now();
        for route in routes {
            if route.source.is_empty() || route.target.is_empty() || !route.db.is_finite() {
                continue;
            }
            let pair = (route.source.clone(), route.target.clone());
            let db = route.db.clamp(-60., 6.);
            matrix.saved.insert(pair.clone(), db);
            matrix.gains.insert(pair.clone(), db);
            matrix.wanted.insert(pair, Some(now));
        }
        matrix
    }
    /// The routes to write in the preferences, once after every change.
    pub fn take_routes(&mut self) -> Option<Vec<crate::paths::MatrixRoute>> {
        std::mem::take(&mut self.dirty).then(|| {
            self.saved
                .iter()
                .map(|((source, target), db)| crate::paths::MatrixRoute {
                    source: source.clone(),
                    target: target.clone(),
                    db: *db,
                })
                .collect()
        })
    }
    fn save(&mut self, pair: &Pair, db: Option<f64>) {
        let changed = match db {
            Some(db) => self.saved.insert(pair.clone(), db) != Some(db),
            None => self.saved.remove(pair).is_some(),
        };
        self.dirty |= changed;
    }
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
    /// Makes the wanted connections whose ports have appeared, and makes again
    /// those lost outside FX-Kit. Only the matrix itself removes a choice.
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
            let missing_card = [&pair.0, &pair.1].into_iter().any(|port| {
                !raw.contains_key(port) && crate::routing_labels::is_detected(client(port))
            });
            let remade = self.remade.get(&pair).copied();
            match step(since, connected, present, missing_card, remade, now) {
                Step::Made => {
                    self.wanted.insert(pair, None);
                }
                Step::Leave => {
                    self.remade.remove(&pair);
                }
                Step::Remake => {
                    self.remade.insert(pair.clone(), now);
                    let _ = self.connect(graph, &pair);
                    self.wanted.insert(pair, Some(now));
                }
                Step::Expired => {
                    errors.push(anyhow::anyhow!(
                        "{} → {} non collegato: porte non disponibili",
                        pair.0,
                        pair.1
                    ));
                }
                Step::Wait(since) => {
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
                self.save(&pair, Some(db));
                self.gains.insert(pair, db);
            }
            if db == 0. {
                for pair in &active {
                    graph.connect(&pair.0, &pair.1)?;
                }
                for pair in active {
                    self.stages.remove(&pair);
                    self.save(&pair, Some(0.));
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
                self.save(&pair, Some(db));
                self.gains.insert(pair, db);
            }
        } else if enabled == Some(true) {
            for pair in pairs {
                let db = self.gains.get(pair).copied().unwrap_or(0.);
                self.save(pair, Some(db));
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
                self.save(pair, None);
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

#[cfg(test)]
mod tests {
    use super::{Matrix, Step, step};
    use crate::paths::MatrixRoute;

    fn route(source: &str, target: &str, db: f64) -> MatrixRoute {
        MatrixRoute {
            source: source.into(),
            target: target.into(),
            db,
        }
    }

    #[test]
    fn a_connection_lost_with_its_bridge_is_made_again() {
        let now = std::time::Instant::now();
        let ago = |s| now.checked_sub(std::time::Duration::from_secs(s));
        // The bridge reopened between two checks: ports there, not connected.
        assert_eq!(step(None, false, true, false, None, now), Step::Remake);
        assert_eq!(step(None, false, true, false, ago(60), now), Step::Remake);
        // Removed again at once by another program: no fight.
        assert_eq!(step(None, false, true, false, ago(2), now), Step::Leave);
        assert_eq!(step(None, false, false, true, None, now), Step::Wait(now));
        assert_eq!(step(ago(5), true, true, false, None, now), Step::Made);
        // Only a card still plugged in is waited for beyond the limit.
        let since = ago(30).unwrap();
        assert_eq!(step(Some(since), false, false, true, None, now), Step::Wait(since));
        assert_eq!(step(Some(since), false, false, false, None, now), Step::Expired);
    }

    #[test]
    fn saved_routes_come_back_waiting_with_their_volume() {
        let mut matrix = Matrix::restore(&[
            route("system:capture_1", "NVidia_3_out:playback_1", -6.),
            route("", "x:y", 0.),
            route("a:b", "c:d", f64::NAN),
            route("system:capture_2", "NVidia_3_out:playback_2", 12.),
        ]);
        let (sources, targets) = matrix.clients();
        assert_eq!(sources.into_iter().collect::<Vec<_>>(), ["system"]);
        assert_eq!(targets.into_iter().collect::<Vec<_>>(), ["NVidia_3_out"]);
        assert!(matrix.wanted.values().all(Option::is_some));
        // Nothing to write until the user changes something.
        assert!(matrix.take_routes().is_none());
        let pair = ("system:capture_2".to_owned(), "NVidia_3_out:playback_2".to_owned());
        assert_eq!(matrix.gains[&pair], 6.);
        matrix.save(&pair, None);
        let routes = matrix.take_routes().unwrap();
        assert_eq!(routes, [route("system:capture_1", "NVidia_3_out:playback_1", -6.)]);
        assert!(matrix.take_routes().is_none());
        // The same volume again is no change.
        let first = ("system:capture_1".to_owned(), "NVidia_3_out:playback_1".to_owned());
        matrix.save(&first, Some(-6.));
        assert!(matrix.take_routes().is_none());
    }
}
