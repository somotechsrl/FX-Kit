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
    /// Connections chosen in the matrix and what became of each. A choice
    /// waits for its ports as long as it takes: a monitor switched off or a
    /// program closed comes back connected.
    wanted: BTreeMap<Pair, Link>,
    /// When a connection lost outside FX-Kit was last made again.
    remade: BTreeMap<Pair, std::time::Instant>,
    checked: Option<std::time::Instant>,
    /// The user's choices, kept in the preferences: changed only by the
    /// matrix itself, never by a card that is missing for a while.
    saved: BTreeMap<Pair, f64>,
    /// `saved` changed since the preferences were written.
    dirty: bool,
}
/// How long the bridge of the card at one end stays open for an end that
/// vanished, and how long JACK may refuse a connection between present ports.
const PENDING_LIMIT: std::time::Duration = std::time::Duration::from_secs(20);
/// A connection lost again this soon after it was made again is being removed
/// on purpose by another program: left alone, but still among the saved ones.
const INSIST: std::time::Duration = std::time::Duration::from_secs(10);
#[derive(Clone, Copy, Debug, PartialEq)]
enum Link {
    Made,
    /// A port is missing since then: card unplugged, bridge closed, program shut.
    Lost(std::time::Instant),
    /// Both ports are there; being connected since then.
    Pending(std::time::Instant),
    /// Refused by JACK or removed by another program: left alone until one of
    /// its ports goes away.
    Left,
}
impl Link {
    fn waiting(self) -> bool {
        matches!(self, Self::Lost(_) | Self::Pending(_))
    }
}
/// The state of a chosen connection after a check.
fn step(
    link: Link,
    connected: bool,
    present: bool,
    remade: Option<std::time::Instant>,
    now: std::time::Instant,
) -> Link {
    match link {
        _ if connected => Link::Made,
        Link::Lost(_) if !present => link,
        _ if !present => Link::Lost(now),
        // Lost with its ports present: a bridge reopened between two checks.
        Link::Made if remade.is_some_and(|t| now.duration_since(t) < INSIST) => Link::Left,
        Link::Made | Link::Lost(_) => Link::Pending(now),
        Link::Pending(since) if now.duration_since(since) > PENDING_LIMIT => Link::Left,
        Link::Pending(_) | Link::Left => link,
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
            matrix.wanted.insert(pair, Link::Lost(now));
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
    /// Clients the matrix needs open: (sources, destinations). A card is not
    /// kept open for long for a connection whose other end is not `listed`.
    pub fn clients(&self, listed: &Ports) -> (BTreeSet<String>, BTreeSet<String>) {
        self.wanted
            .iter()
            .filter(|((source, target), link)| match link {
                Link::Made | Link::Pending(_) => true,
                Link::Lost(since) => {
                    since.elapsed() < PENDING_LIMIT
                        || listed.contains_key(source) && listed.contains_key(target)
                }
                Link::Left => false,
            })
            .map(|((source, target), _)| (client(source).to_owned(), client(target).to_owned()))
            .unzip()
    }
    /// The JACK connections made here that reach `inputs`, through their
    /// volume when they have one: the routing must not take them for strays.
    pub fn reaching(&self, inputs: &[String]) -> Vec<Pair> {
        self.wanted
            .iter()
            .filter(|(pair, link)| inputs.contains(&pair.1) && **link != Link::Left)
            .filter_map(|(pair, _)| match self.stages.get(pair) {
                Some(stage) => Some((stage.outputs()[0].clone(), pair.1.clone())),
                None => (self.gains.get(pair).copied().unwrap_or(0.) == 0.).then(|| pair.clone()),
            })
            .collect()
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
        for (pair, link) in std::mem::take(&mut self.wanted) {
            let present = raw.contains_key(&pair.0) && raw.contains_key(&pair.1);
            let connected = ports
                .get(&pair.0)
                .is_some_and(|p| p.connections.contains(&pair.1));
            let next = step(link, connected, present, self.remade.get(&pair).copied(), now);
            match (link, next) {
                (_, Link::Pending(_)) => {
                    if link == Link::Made {
                        self.remade.insert(pair.clone(), now);
                    }
                    // The ports of a bridge just opened may not accept a
                    // connection yet: tried again at the next check.
                    let _ = self.connect(graph, &pair);
                }
                (Link::Pending(_), Link::Left) => errors.push(anyhow::anyhow!(
                    "{} → {} non collegato: rifiutato da JACK",
                    pair.0,
                    pair.1
                )),
                _ => {}
            }
            self.wanted.insert(pair, next);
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
        // A connection waiting for its bridge already shows as chosen; with an
        // end that is not there at all it does not show.
        for ((source, target), _) in self.wanted.iter().filter(|(_, link)| link.waiting()) {
            if !ports.contains_key(source) || !ports.contains_key(target) {
                continue;
            }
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
                    .insert(pair.clone(), Link::Pending(std::time::Instant::now()));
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
    use super::{Link, Matrix, PENDING_LIMIT, step};
    use crate::{jack_audio::Ports, paths::MatrixRoute};

    fn route(source: &str, target: &str, db: f64) -> MatrixRoute {
        MatrixRoute {
            source: source.into(),
            target: target.into(),
            db,
        }
    }

    #[test]
    fn connections_to_the_master_are_known_to_the_routing() {
        let input = "FXKit_Rust_Output:input_1";
        let mut matrix = Matrix::restore(&[
            route("PC:capture_1", input, 0.),
            // Its volume is not open yet: never connected at full level.
            route("VLC:out_1", input, -12.),
            route("PC:capture_1", "TV_out:playback_1", 0.),
        ]);
        let pair = ("PC:capture_1".to_owned(), input.to_owned());
        assert_eq!(matrix.reaching(&[input.into()]), std::slice::from_ref(&pair));
        matrix.wanted.insert(pair, Link::Left);
        assert!(matrix.reaching(&[input.into()]).is_empty());
    }

    #[test]
    fn a_lost_connection_is_made_again_however_long_it_takes() {
        let now = std::time::Instant::now();
        let ago = |s| now.checked_sub(std::time::Duration::from_secs(s)).unwrap();
        // The bridge reopened between two checks: ports there, not connected.
        assert_eq!(step(Link::Made, false, true, None, now), Link::Pending(now));
        assert_eq!(step(Link::Made, false, true, Some(ago(60)), now), Link::Pending(now));
        // Removed again at once by another program: no fight, until its ports
        // go away.
        assert_eq!(step(Link::Made, false, true, Some(ago(2)), now), Link::Left);
        assert_eq!(step(Link::Left, false, true, None, now), Link::Left);
        assert_eq!(step(Link::Left, false, false, None, now), Link::Lost(now));
        // A monitor switched off all night.
        assert_eq!(step(Link::Made, false, false, None, now), Link::Lost(now));
        let night = Link::Lost(ago(600));
        assert_eq!(step(night, false, false, None, now), night);
        assert_eq!(step(night, false, true, None, now), Link::Pending(now));
        assert_eq!(step(Link::Pending(ago(5)), true, true, None, now), Link::Made);
        // Refused by JACK with both ports there.
        assert_eq!(step(Link::Pending(ago(30)), false, true, None, now), Link::Left);
    }

    #[test]
    fn a_missing_end_is_neither_shown_nor_keeps_the_other_card_open() {
        let port = |output| crate::jack_audio::PortInfo {
            audio: true,
            output,
            physical: true,
            connections: vec![],
            dummy: false,
            hidden: false,
        };
        let mut matrix = Matrix::restore(&[route("PC:capture_1", "TV_out:playback_1", 0.)]);
        let pair = ("PC:capture_1".to_owned(), "TV_out:playback_1".to_owned());
        let mut listed = Ports::from([(pair.0.clone(), port(true))]);
        let old = std::time::Instant::now().checked_sub(PENDING_LIMIT * 2).unwrap();
        matrix.wanted.insert(pair.clone(), Link::Lost(old));
        let view = matrix.view(&listed);
        assert_eq!(view.len(), 1);
        assert!(view[&pair.0].connections.is_empty());
        assert!(matrix.clients(&listed).0.is_empty());
        // The card is back, its bridge still closed.
        listed.insert(pair.1.clone(), port(false));
        assert!(matrix.view(&listed)[&pair.0].connections.contains(&pair.1));
        assert!(matrix.clients(&listed).1.contains("TV_out"));
    }

    #[test]
    fn saved_routes_come_back_waiting_with_their_volume() {
        let mut matrix = Matrix::restore(&[
            route("system:capture_1", "NVidia_3_out:playback_1", -6.),
            route("", "x:y", 0.),
            route("a:b", "c:d", f64::NAN),
            route("system:capture_2", "NVidia_3_out:playback_2", 12.),
        ]);
        let (sources, targets) = matrix.clients(&Ports::new());
        assert_eq!(sources.into_iter().collect::<Vec<_>>(), ["system"]);
        assert_eq!(targets.into_iter().collect::<Vec<_>>(), ["NVidia_3_out"]);
        assert!(matrix.wanted.values().all(|link| link.waiting()));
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
