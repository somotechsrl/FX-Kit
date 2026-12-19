//! Maps any MIDI footswitch onto the four logical switches A..D.
//!
//! The shared gesture recognizer reads A..D as CC80..83 (the Chocolate
//! profile). Every other controller is learned: one CC, Program Change or note
//! per switch, translated into the same CC80..83 press/release frames. A
//! Program Change has no release, so it becomes an immediate press and release:
//! only the short gesture is available for it. Four more learnable switches
//! (`A-long`..`D-long`) give the long gesture of A..D directly, for pedals
//! with spare footswitches and no release message.
use serde_json::{Map, Value};

pub const LETTERS: [&str; 4] = ["A", "B", "C", "D"];
/// Persistent keys of the learnable switches: A..D, then their long gestures.
pub const KEYS: [&str; 8] = ["A", "B", "C", "D", "A-long", "B-long", "C-long", "D-long"];
/// Readable switch name: `A` or `A lungo`.
pub fn switch_name(index: usize) -> String {
    if index < 4 {
        LETTERS[index].into()
    } else {
        format!("{} lungo", LETTERS[index - 4])
    }
}

/// What a message means for the shared recognizer.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Switch {
    /// A CC80..83 press (`true`) or release frame.
    Edge(u8, bool),
    /// The long gesture of CC80..83, from a dedicated switch.
    Long(u8),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Cc,
    Program,
    Note,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Binding {
    pub kind: Kind,
    /// 0..15; `None` accepts any channel.
    pub channel: Option<u8>,
    pub number: u8,
}

impl Binding {
    /// Compact persistent form: `cc:1:80`, `pc:1:0`, `note:*:60`.
    pub fn encode(&self) -> String {
        let kind = match self.kind {
            Kind::Cc => "cc",
            Kind::Program => "pc",
            Kind::Note => "note",
        };
        let channel = self
            .channel
            .map_or_else(|| "*".to_owned(), |c| (c + 1).to_string());
        format!("{kind}:{channel}:{}", self.number)
    }
    pub fn decode(text: &str) -> Option<Self> {
        let mut parts = text.split(':');
        let kind = match parts.next()? {
            "cc" => Kind::Cc,
            "pc" => Kind::Program,
            "note" => Kind::Note,
            _ => return None,
        };
        let channel = match parts.next()? {
            "*" => None,
            c => Some(c.parse::<u8>().ok().filter(|c| (1..=16).contains(c))? - 1),
        };
        let number = parts.next()?.parse::<u8>().ok().filter(|n| *n <= 127)?;
        parts.next().is_none().then_some(Self {
            kind,
            channel,
            number,
        })
    }
    /// Short readable label, e.g. `PC 0 · can. 1`.
    pub fn label(&self) -> String {
        let kind = match self.kind {
            Kind::Cc => "CC",
            Kind::Program => "PC",
            Kind::Note => "Nota",
        };
        match self.channel {
            Some(c) => format!("{kind} {} · CH {}", self.number, c + 1),
            None => format!("{kind} {}", self.number),
        }
    }
    /// Whether the device also reports the release, enabling long presses.
    pub fn has_release(&self) -> bool {
        self.kind != Kind::Program
    }
    /// The binding a learnable message describes: CC with a non-zero value,
    /// Program Change, or Note On with velocity.
    pub fn learn(raw: &[u8]) -> Option<Self> {
        let status = *raw.first()?;
        let channel = Some(status & 0x0f);
        match (status & 0xf0, raw.len()) {
            (0xb0, 3) if raw[2] > 0 => Some(Self {
                kind: Kind::Cc,
                channel,
                number: raw[1],
            }),
            (0xc0, 2) => Some(Self {
                kind: Kind::Program,
                channel,
                number: raw[1],
            }),
            (0x90, 3) if raw[2] > 0 => Some(Self {
                kind: Kind::Note,
                channel,
                number: raw[1],
            }),
            _ => None,
        }
    }
    /// `Some(true)` press, `Some(false)` release, `None` not this binding.
    fn state(&self, raw: &[u8]) -> Option<Option<bool>> {
        let status = *raw.first()?;
        if self.channel.is_some_and(|c| c != status & 0x0f) || raw.get(1) != Some(&self.number) {
            return None;
        }
        match (self.kind, status & 0xf0, raw.len()) {
            (Kind::Cc, 0xb0, 3) => Some(Some(raw[2] > 0)),
            (Kind::Program, 0xc0, 2) => Some(None),
            (Kind::Note, 0x90, 3) => Some(Some(raw[2] > 0)),
            (Kind::Note, 0x80, 3) => Some(Some(false)),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PedalMap {
    pub switches: [Option<Binding>; 8],
    /// True while the map is the built-in Chocolate profile.
    pub default: bool,
}

impl Default for PedalMap {
    /// The Chocolate profile: A..D = CC80..83 on any channel.
    fn default() -> Self {
        Self {
            switches: std::array::from_fn(|i| {
                (i < 4).then_some(Binding {
                    kind: Kind::Cc,
                    channel: None,
                    number: 80 + i as u8,
                })
            }),
            default: true,
        }
    }
}

impl PedalMap {
    /// Reads `{"A": "pc:1:0", ...}`; anything missing or invalid gives the default.
    pub fn from_value(value: Option<&Value>) -> Self {
        let Some(object) = value.and_then(Value::as_object) else {
            return Self::default();
        };
        Self {
            switches: std::array::from_fn(|i| {
                object
                    .get(KEYS[i])
                    .and_then(Value::as_str)
                    .and_then(Binding::decode)
            }),
            default: false,
        }
    }
    pub fn to_value(&self) -> Value {
        Value::Object(
            KEYS.iter()
                .zip(&self.switches)
                .map(|(letter, binding)| {
                    (
                        (*letter).to_owned(),
                        binding.map_or(Value::Null, |b| Value::String(b.encode())),
                    )
                })
                .collect::<Map<_, _>>(),
        )
    }
    /// Assigns `binding` to `index`, removing it from any other switch; returns
    /// the switch that lost it.
    pub fn assign(&mut self, index: usize, binding: Binding) -> Option<String> {
        let mut cleared = None;
        for (other, current) in self.switches.iter_mut().enumerate() {
            if other != index
                && current.is_some_and(|c| {
                    c.kind == binding.kind
                        && c.number == binding.number
                        && (c.channel.is_none()
                            || binding.channel.is_none()
                            || c.channel == binding.channel)
                })
            {
                *current = None;
                cleared = Some(switch_name(other));
            }
        }
        self.switches[index] = Some(binding);
        self.default = false;
        cleared
    }
    /// The CC80..83 gestures the shared recognizer understands.
    pub fn translate(&self, raw: &[u8]) -> Vec<Switch> {
        for (index, binding) in self.switches.iter().enumerate() {
            let Some(state) = binding.and_then(|b| b.state(raw)) else {
                continue;
            };
            let cc = 80 + (index % 4) as u8;
            if index >= 4 {
                // A dedicated long switch acts on the press only.
                return if state != Some(false) {
                    vec![Switch::Long(cc)]
                } else {
                    vec![]
                };
            }
            return match state {
                Some(pressed) => vec![Switch::Edge(cc, pressed)],
                None => vec![Switch::Edge(cc, true), Switch::Edge(cc, false)],
            };
        }
        vec![]
    }
    pub fn labels(&self) -> Vec<Value> {
        self.switches
            .iter()
            .map(|b| {
                b.map_or(
                    Value::Null,
                    |b| serde_json::json!({"label": b.label(), "hold": b.has_release()}),
                )
            })
            .collect()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn default_map_passes_the_chocolate_profile_through() {
        let map = PedalMap::default();
        assert_eq!(
            map.translate(&[0xb3, 81, 127]),
            vec![Switch::Edge(81, true)]
        );
        assert_eq!(map.translate(&[0xb0, 83, 0]), vec![Switch::Edge(83, false)]);
        assert!(map.translate(&[0xb0, 84, 127]).is_empty());
        assert!(map.translate(&[0xc0, 1]).is_empty());
    }
    #[test]
    fn learned_program_changes_press_and_release_at_once() {
        let mut map = PedalMap::from_value(Some(&serde_json::json!({})));
        for (i, program) in [0u8, 1, 2, 3].iter().enumerate() {
            let binding = Binding::learn(&[0xc0, *program]).unwrap();
            assert_eq!(map.assign(i, binding), None);
        }
        assert_eq!(
            map.translate(&[0xc0, 2]),
            vec![Switch::Edge(82, true), Switch::Edge(82, false)]
        );
        assert!(map.translate(&[0xc1, 2]).is_empty());
        // Spare switches give the long gestures of A..D.
        let long = Binding::learn(&[0xc0, 5]).unwrap();
        assert_eq!(map.assign(5, long), None);
        assert_eq!(map.translate(&[0xc0, 5]), vec![Switch::Long(81)]);
        assert_eq!(switch_name(5), "B lungo");
        let saved = PedalMap::from_value(Some(&map.to_value()));
        assert_eq!(saved.switches, map.switches);
        assert_eq!(map.switches[0].unwrap().encode(), "pc:1:0");
        assert!(!map.switches[0].unwrap().has_release());
    }
    #[test]
    fn notes_keep_the_release_and_duplicates_move() {
        let mut map = PedalMap::default();
        let note = Binding::learn(&[0x92, 60, 100]).unwrap();
        assert_eq!(map.assign(0, note), None);
        assert_eq!(map.translate(&[0x82, 60, 0]), vec![Switch::Edge(80, false)]);
        assert_eq!(map.translate(&[0x92, 60, 0]), vec![Switch::Edge(80, false)]);
        assert_eq!(map.assign(1, note), Some("A".into()));
        assert_eq!(map.assign(7, note), Some("B".into()));
        assert_eq!(map.translate(&[0x92, 60, 90]), vec![Switch::Long(83)]);
        assert!(map.translate(&[0x82, 60, 0]).is_empty());
        assert_eq!(map.switches[0], None);
        assert!(Binding::learn(&[0xb0, 80, 0]).is_none());
        assert_eq!(Binding::decode("cc:*:81").unwrap().channel, None);
        assert!(Binding::decode("cc:17:81").is_none());
    }
}
