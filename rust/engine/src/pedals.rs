//! Physical MIDI controls feed the same shared gesture recognizer as the UI.
use crate::effects::midi::{Addr, Midi};
use anyhow::Result;
use fx_kit_core::context::{PedalGestures, Selection};
use std::time::{Duration, Instant};
pub struct Pedals {
    midi: Option<Midi>,
    gestures: PedalGestures,
    next_discovery: Instant,
    epoch: Instant,
    names: Vec<String>,
    sources: Vec<Addr>,
    allow_virtual: bool,
}
impl Pedals {
    pub fn new(names: Vec<String>, allow_virtual: bool) -> Self {
        Self {
            midi: None,
            gestures: PedalGestures::default(),
            next_discovery: Instant::now(),
            epoch: Instant::now(),
            names,
            sources: vec![],
            allow_virtual,
        }
    }
    pub fn poll(&mut self, selection: &Selection) -> Result<Vec<String>> {
        if Instant::now() >= self.next_discovery {
            self.next_discovery = Instant::now() + Duration::from_secs(1);
            if self.midi.is_none() {
                self.midi = Some(Midi::new("FX-Kit Rust pedals")?);
            }
            let midi = self.midi.as_mut().unwrap();
            let sources = midi.sources(&self.names, self.allow_virtual);
            if sources != self.sources {
                self.gestures.reset();
                #[cfg(windows)]
                midi.retain_sources(&sources);
            }
            // A replugged pedal can keep its address while losing the subscription.
            for source in &sources {
                midi.subscribe(*source)?;
            }
            self.sources = sources;
        }
        let now = self.epoch.elapsed().as_secs_f64();
        let holds = selection.long_actions();
        let mut actions = vec![];
        if let Some(midi) = &mut self.midi {
            for (source, raw) in midi.pending()? {
                if self.sources.contains(&source)
                    && let Some(action) = self.gestures.feed(&raw, now, &holds)
                {
                    actions.push(action);
                }
            }
        }
        if let Some(action) = self.gestures.poll(now) {
            actions.push(action);
        }
        Ok(actions)
    }
    pub fn connected(&self) -> bool {
        !self.sources.is_empty()
    }
}
