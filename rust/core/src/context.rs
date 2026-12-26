//! One dispatcher for hardware pedals, desktop controls and headless services.
use crate::config::Config;
use anyhow::{Result, ensure};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
pub const ACTIONS: [&str; 4] = ["record_play", "overdub", "pause", "next"];
#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(untagged)]
pub enum Context {
    Number(u16),
    Name(String),
}
impl Context {
    pub fn key(&self) -> String {
        match self {
            Self::Number(n) => n.to_string(),
            Self::Name(n) => n.clone(),
        }
    }
    pub fn label(&self) -> String {
        match self {
            Self::Number(0) => "Master Loop Control".into(),
            Self::Number(n) => format!("Loop {n}"),
            Self::Name(n) => match n.as_str() {
                "drums" => "Batteria",
                "routing" => "Routings",
                "editor" => "Ingresso",
                _ => n,
            }
            .into(),
        }
    }
    pub fn is_loop(&self) -> bool {
        matches!(self,Self::Number(n) if *n>0)
    }
}
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Command {
    pub target: Context,
    pub action: String,
}
#[derive(Debug, Clone)]
pub struct Selection {
    pub selected: Context,
    pub config: Config,
    pub contexts: Vec<Context>,
    navigation: Vec<Context>,
}
impl Selection {
    pub fn new(config: Config) -> Result<Self> {
        config.validate()?;
        let mut contexts: Vec<_> = (0..=config.instances).map(Context::Number).collect();
        for c in &config.chocolate_contexts {
            ensure!(
                ["drums", "routing", "editor"].contains(&c.as_str()),
                "Invalid Chocolate context"
            );
            let context = Context::Name(c.clone());
            ensure!(!contexts.contains(&context), "Duplicate Chocolate context");
            contexts.push(context);
        }
        let navigation = [
            Context::Name("drums".into()),
            Context::Number(0),
            Context::Name("editor".into()),
        ]
        .into_iter()
        .chain((1..=config.instances).map(Context::Number))
        .filter(|c| contexts.contains(c))
        .collect();
        Ok(Self {
            selected: Context::Number(1),
            config,
            contexts,
            navigation,
        })
    }
    fn at(target: Context, action: &str) -> Vec<Command> {
        vec![Command {
            target,
            action: action.into(),
        }]
    }
    fn all(&self, action: &str) -> Vec<Command> {
        (1..=self.config.instances)
            .map(|n| Command {
                target: Context::Number(n),
                action: action.into(),
            })
            .collect()
    }
    pub fn dispatch(&mut self, text: &str) -> Result<Vec<Command>> {
        if text == "next" || text == "previous" {
            let len = self.navigation.len();
            let current = self.navigation.iter().position(|c| *c == self.selected);
            let at = match (current, text) {
                (Some(n), "next") => (n + 1) % len,
                (Some(n), _) => (n + len - 1) % len,
                (None, "next") => 0,
                _ => len - 1,
            };
            self.selected = self.navigation[at].clone();
            return Ok(vec![]);
        }
        if let Some(value) = text.strip_prefix("select:") {
            let c = value
                .parse()
                .map(Context::Number)
                .unwrap_or_else(|_| Context::Name(value.into()));
            if self.contexts.contains(&c) {
                self.selected = c;
            }
            return Ok(vec![]);
        }
        if text == "post-fx-toggle" {
            return Ok(
                if self.config.looper_post_fx
                    && (self.selected.is_loop() || self.selected == Context::Name("drums".into()))
                {
                    Self::at(
                        Context::Name(format!("post-fx-{}", self.selected.key())),
                        text,
                    )
                } else {
                    vec![]
                },
            );
        }
        if [
            "drums:toggle",
            "drums:start",
            "drums:stop",
            "drums:pause",
            "drums:fill",
            "drums:sync-toggle",
            "master:start",
            "master:stop",
            "master:stop-now",
            "master:sync-toggle",
            "master:pause",
            "master:toggle",
        ]
        .contains(&text)
        {
            return Ok(Self::at(Context::Number(0), text));
        }
        if ["master-hold", "master-pause", "master-resume"].contains(&text) {
            return Ok(self.all(text));
        }
        let defaults: BTreeMap<String, String> = [
            ("record_play", "master:start"),
            ("overdub", "master:sync-toggle"),
            ("pause", "master:pause"),
        ]
        .into_iter()
        .map(|(k, v)| (k.into(), v.into()))
        .collect();
        let binding = if self.selected == Context::Number(0) {
            Some(&defaults)
        } else {
            self.config.chocolate_bindings.get(&self.selected.key())
        };
        if let Some(binding) = binding.filter(|_| {
            [
                "record",
                "record_play",
                "overdub",
                "pause",
                "undo",
                "clear",
                "save",
                "patch_previous",
                "effect_previous",
                "patch_next",
            ]
            .contains(&text)
        }) {
            return Ok(binding
                .get(text)
                .map(|action| {
                    let target = Context::Name(action.split(':').next().unwrap_or("").into());
                    let target = if target != Context::Name("drums".into())
                        && self.contexts.contains(&target)
                    {
                        target
                    } else {
                        Context::Number(0)
                    };
                    Self::at(target, action)
                })
                .unwrap_or_default());
        }
        if text.starts_with('{') {
            let data: serde_json::Value = serde_json::from_str(text)?;
            let action = data["action"].as_str().unwrap_or("");
            if action == "editor-control" {
                return Ok(if self.selected == Context::Name("editor".into()) {
                    Self::at(self.selected.clone(), text)
                } else {
                    vec![]
                });
            }
            if action == "master-stop" || data.get("token").is_some_and(json_truthy) {
                return Ok(self.all(text));
            }
            if ["loop-volume", "loop-pan"].contains(&action)
                && self.selected.is_loop()
            {
                return Ok(Self::at(self.selected.clone(), text));
            }
        }
        Ok(
            if [
                "record",
                "record_play",
                "record_in_place",
                "overdub",
                "undo",
                "pause",
                "pause_toggle",
                "stop",
                "stop_fade",
                "clear",
                "save",
            ]
            .contains(&text)
                && self.selected.is_loop()
            {
                // On a loop, C short is Pause On/Off.
                Self::at(
                    self.selected.clone(),
                    if text == "pause" {
                        "pause_toggle"
                    } else {
                        text
                    },
                )
            } else {
                vec![]
            },
        )
    }
    pub fn long_actions(&self) -> BTreeMap<u8, String> {
        let mut result = BTreeMap::new();
        if let Some(bindings) = self
            .config
            .chocolate_hold_bindings
            .get(&self.selected.key())
        {
            for (k, v) in bindings {
                if let Some(n) = ACTIONS.iter().position(|a| *a == k) {
                    result.insert(80 + n as u8, v.clone());
                }
            }
        } else if self.selected.is_loop() {
            // A long Clear, B long Undo, C long stop with fade.
            result.insert(80, "clear".into());
            result.insert(81, "undo".into());
            result.insert(82, "stop_fade".into());
        } else if self.selected == Context::Number(0) {
            // C long stop with fade.
            result.insert(82, "master:stop".into());
        } else if self.selected == Context::Name("drums".into()) {
            // B long Fill, C long stop with fade.
            result.insert(81, "drums:fill".into());
            result.insert(82, "drums:stop".into());
        }
        if self.config.looper_post_fx && self.selected == Context::Name("drums".into()) {
            result.insert(80, "post-fx-toggle".into());
        }
        result
    }
}
#[derive(Debug, Clone)]
struct Press {
    at: f64,
    action: Option<String>,
    fired: bool,
}
/// Shortest time a switch stays lit, so that a quick tap is never missed by an
/// interface that polls the state.
const LIT_MINIMUM: f64 = 0.3;
/// A switch that never reports its release does not stay lit longer than this.
const LIT_MAXIMUM: f64 = 5.0;
/// The gesture an interface highlights while its switch is held down.
#[derive(Debug, Clone, Copy)]
struct Lit {
    held: bool,
    since: f64,
    until: f64,
}
#[derive(Debug, Default)]
pub struct PedalGestures {
    pressed: BTreeMap<u8, Press>,
    lit: BTreeMap<u8, Lit>,
    pub last_cc: Option<u8>,
}
impl PedalGestures {
    pub fn feed(&mut self, raw: &[u8], now: f64, holds: &BTreeMap<u8, String>) -> Option<String> {
        if raw.len() != 3 || raw[0] & 0xf0 != 0xb0 || !(80..=83).contains(&raw[1]) {
            return None;
        }
        let cc = raw[1];
        self.last_cc = Some(cc);
        let action = Self::long_action(cc, holds);
        let down = raw[2] > 0;
        if down && !self.pressed.contains_key(&cc) {
            self.light(cc, false, now, LIT_MAXIMUM);
        }
        let result = self.edge(cc, down, now, action);
        if !down && let Some(lit) = self.lit.get_mut(&cc) {
            // Released past the threshold before a poll: the gesture was long.
            if !lit.held
                && result
                    .as_deref()
                    .is_some_and(|a| a != ACTIONS[(cc - 80) as usize])
            {
                (lit.held, lit.since) = (true, now);
            }
            lit.until = now.max(lit.since + LIT_MINIMUM);
        }
        result
    }
    fn light(&mut self, cc: u8, held: bool, now: f64, seconds: f64) {
        self.lit.insert(
            cc,
            Lit {
                held,
                since: now,
                until: now + seconds,
            },
        );
    }
    /// The switches to highlight now: letter and whether the gesture is long.
    pub fn lit(&self, now: f64) -> Vec<(&'static str, bool)> {
        self.lit
            .iter()
            .filter(|(_, lit)| now < lit.until)
            .map(|(cc, lit)| (crate::pedal_map::LETTERS[(cc - 80) as usize], lit.held))
            .collect()
    }
    fn edge(&mut self, cc: u8, down: bool, now: f64, action: Option<String>) -> Option<String> {
        if ![81, 82].contains(&cc) && action.is_none() && !self.pressed.contains_key(&cc) {
            return down.then(|| ACTIONS[(cc - 80) as usize].into());
        }
        if down {
            self.pressed.entry(cc).or_insert(Press {
                at: now,
                action,
                fired: false,
            });
            None
        } else {
            let press = self.pressed.remove(&cc)?;
            if press.fired {
                None
            } else if now - press.at >= 0.8 && press.action.is_some() {
                press.action
            } else {
                Some(ACTIONS[(cc - 80) as usize].into())
            }
        }
    }
    /// The long gesture of CC80..83 in the current context: D goes back.
    fn long_action(cc: u8, holds: &BTreeMap<u8, String>) -> Option<String> {
        if cc == 83 {
            Some("previous".into())
        } else {
            holds.get(&cc).cloned()
        }
    }
    /// The long gesture from a dedicated switch, without timing the press.
    pub fn long(&mut self, cc: u8, now: f64, holds: &BTreeMap<u8, String>) -> Option<String> {
        if !(80..=83).contains(&cc) {
            return None;
        }
        self.last_cc = Some(cc);
        self.light(cc, true, now, LIT_MINIMUM);
        Self::long_action(cc, holds)
    }
    pub fn poll(&mut self, now: f64) -> Option<String> {
        for (cc, press) in &mut self.pressed {
            if !press.fired && press.action.is_some() && now - press.at >= 0.8 {
                press.fired = true;
                let (cc, action) = (*cc, press.action.clone());
                self.last_cc = Some(cc);
                self.light(cc, true, now, LIT_MAXIMUM);
                return action;
            }
        }
        None
    }
    pub fn reset(&mut self) {
        self.pressed.clear();
        self.lit.clear();
        self.last_cc = None;
    }
}

pub fn command_label(action: &str) -> &str {
    match action {
        "record" => "REC",
        "restart" => "Ripartenza loop",
        "record_play" => "REC/PLAY",
        "record_in_place" => "REC senza intro",
        "overdub" => "DUB",
        "pause" => "Stop/Restart",
        "pause_toggle" => "Pause On/Off",
        "stop" => "Stop istantaneo",
        "stop_fade" => "Stop con fade",
        "post-fx-toggle" => "Post FX On/Off",
        "undo" => "Undo",
        "clear" => "Clear",
        "save" => "Salva",
        "master:start" => "Play",
        "master:pause" => "Pause On/Off",
        "master:stop" => "Stop con fade",
        "master:stop-now" => "Stop istantaneo",
        "master:sync-toggle" => "Sync On/Off",
        "master:toggle" => "Play/Stop",
        "drums:start" => "Start",
        "drums:stop" => "Stop con fade",
        "drums:pause" => "Pause On/Off",
        "drums:fill" => "Fill",
        "drums:sync-toggle" => "Sync On/Off",
        "drums:toggle" => "Play/Stop",
        "routing:input-next" => "Ingresso successivo",
        "routing:input-previous" => "Ingresso precedente",
        "routing:input-toggle" => "PLAY On/Off",
        "editor:patch-next" => "Patch successiva",
        "editor:patch-previous" => "Patch precedente",
        "editor:effect-next" => "Effetto successivo",
        "editor:effect-previous" => "Effetto precedente",
        "editor:toggle" => "On/Off",
        "editor:channel-next" => "Ingresso successivo",
        _ => action,
    }
}
impl Selection {
    pub fn gesture_bindings(&self) -> Result<Vec<crate::api::Gesture>> {
        let holds = self.long_actions();
        let mut result = Vec::new();
        for (index, letter) in ["A", "B", "C", "D"].iter().enumerate() {
            for held in [false, true] {
                let action = if index == 3 {
                    Some(if held { "previous" } else { "next" }.to_owned())
                } else if held {
                    holds.get(&(80 + index as u8)).cloned()
                } else {
                    Some(ACTIONS[index].to_owned())
                };
                let mut selection = self.clone();
                let commands = if let Some(action) = &action {
                    selection.dispatch(action)?
                } else {
                    vec![]
                };
                let navigation = action
                    .as_deref()
                    .is_some_and(|s| s == "next" || s == "previous");
                let label = if navigation {
                    selection.selected.label()
                } else {
                    let mut labels = Vec::new();
                    for command in &commands {
                        let label = command_label(&command.action);
                        if !labels.contains(&label) {
                            labels.push(label);
                        }
                    }
                    if labels.is_empty() {
                        "—".to_owned()
                    } else {
                        labels.join(" / ")
                    }
                };
                result.push(crate::api::Gesture {
                    letter: letter.to_string(),
                    held,
                    action,
                    label,
                    available: navigation || !commands.is_empty(),
                    commands,
                });
            }
        }
        Ok(result)
    }
}

fn json_truthy(value: &serde_json::Value) -> bool {
    match value {
        serde_json::Value::Null => false,
        serde_json::Value::Bool(b) => *b,
        serde_json::Value::Number(n) => n.as_f64().is_some_and(|n| n != 0.),
        serde_json::Value::String(s) => !s.is_empty(),
        serde_json::Value::Array(a) => !a.is_empty(),
        serde_json::Value::Object(o) => !o.is_empty(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn pressed_switches_stay_lit_until_released() {
        let mut gestures = PedalGestures::default();
        let holds = BTreeMap::from([(81, "undo".to_owned())]);
        // A quick tap stays visible for the minimum time.
        gestures.feed(&[0xb0, 80, 127], 0.0, &holds);
        gestures.feed(&[0xb0, 80, 0], 0.05, &holds);
        assert_eq!(gestures.lit(0.2), vec![("A", false)]);
        assert!(gestures.lit(0.31).is_empty());
        // Holding turns the short gesture into the long one until the release.
        gestures.feed(&[0xb0, 81, 127], 1.0, &holds);
        assert_eq!(gestures.lit(1.7), vec![("B", false)]);
        assert_eq!(gestures.poll(1.8).as_deref(), Some("undo"));
        assert_eq!(gestures.lit(2.5), vec![("B", true)]);
        assert_eq!(gestures.feed(&[0xb0, 81, 0], 2.6, &holds), None);
        assert!(gestures.lit(2.61).is_empty());
        // Without a long gesture the short one stays lit; it never sticks.
        gestures.feed(&[0xb0, 82, 127], 3.0, &holds);
        assert_eq!(gestures.poll(4.5), None);
        assert_eq!(gestures.lit(4.5), vec![("C", false)]);
        assert!(gestures.lit(8.1).is_empty());
        // Dedicated long switch, and a reset.
        gestures.long(83, 9.0, &holds);
        assert_eq!(gestures.lit(9.1), vec![("D", true)]);
        gestures.reset();
        assert!(gestures.lit(9.1).is_empty());
    }
}
