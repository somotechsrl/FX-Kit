//! Human device and channel labels, shared by the routing map and JACK matrix.
use crate::{
    jack_audio::Ports,
    paths::{FullConfig, Preferences},
    routing,
};
use regex::Regex;
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    sync::{Mutex, OnceLock},
};
/// Physical names of the cards FX-Kit bridges itself, by JACK client.
fn detected() -> &'static Mutex<BTreeMap<String, String>> {
    static DETECTED: OnceLock<Mutex<BTreeMap<String, String>>> = OnceLock::new();
    DETECTED.get_or_init(Default::default)
}
/// Whether the client is a card bridged by FX-Kit itself.
pub fn is_detected(client: &str) -> bool {
    detected()
        .lock()
        .is_ok_and(|labels| labels.contains_key(client))
}
/// Updated by the bridges at every scan of the sound cards.
pub fn set_detected(labels: BTreeMap<String, String>) {
    if let Ok(mut current) = detected().lock() {
        *current = labels;
    }
}
fn channel() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(||Regex::new(r"(?i)^(?:common_|audio[ _-])?(?:input|output|capture|playback|in|out|send|receive)(?:_jackaudio(?:sink|src)\d+)?[ _-]?(\d+|FL|FR|L|R|left|right)$").unwrap())
}
/// The port name without the client name some programs repeat in front of it
/// (VLC: "VLC_out_1"), also when JACK numbered a second copy ("VLC-01").
fn own_port<'a>(client: &str, terminal: &'a str) -> &'a str {
    let numbered = client
        .rsplit_once('-')
        .filter(|(_, n)| n.len() == 2 && n.bytes().all(|b| b.is_ascii_digit()))
        .map(|(name, _)| name);
    [Some(client), numbered]
        .into_iter()
        .flatten()
        .filter(|name| !name.is_empty())
        .find_map(|name| terminal.strip_prefix(name)?.strip_prefix(['_', '-', ' ']))
        .filter(|port| channel().is_match(port))
        .unwrap_or(terminal)
}
/// Splits a JACK port name into client and port. Client names may contain
/// ':' (OBS: "OBS Studio: JACK Input Client:in_1"): when only the last split
/// leaves a channel-shaped port, that split is the right one.
pub fn split_port(name: &str) -> (&str, &str) {
    let first = name.split_once(':').unwrap_or((name, ""));
    let terminal = |port: &str| port.rsplit_once('/').map_or(port, |(_, t)| t).to_owned();
    match name.rsplit_once(':') {
        Some(last)
            if last != first
                && !channel().is_match(&terminal(first.1))
                && channel().is_match(&terminal(last.1)) =>
        {
            last
        }
        _ => first,
    }
}
pub fn client_label(client: &str, prefs: &Preferences) -> String {
    let device = client
        .strip_suffix("_in")
        .or_else(|| client.strip_suffix("_out"))
        .unwrap_or(client);
    if let Some(names) = prefs
        .extra
        .get("audio_device_names")
        .and_then(Value::as_object)
    {
        for key in [
            client.to_owned(),
            device.to_owned(),
            format!("hw:CARD={device},DEV=0"),
        ] {
            if let Some(label) = names
                .get(&key)
                .and_then(Value::as_str)
                .filter(|s| !s.trim().is_empty())
            {
                return label.trim().into();
            }
        }
    }
    if let Some(label) = detected()
        .lock()
        .ok()
        .and_then(|labels| labels.get(client).cloned())
    {
        return label;
    }
    if client == "system" {
        let cards = jack_cards();
        return match (cards.0, cards.1) {
            (Some(input), Some(output)) if input != output => format!("{input} / {output}"),
            (input, output) => input
                .or(output)
                .or_else(jack_card)
                .unwrap_or_else(|| "JACK".into()),
        };
    }
    if client == "FXKit_PC_in" || client == "FXKit_PC_out" {
        return "Audio PC".into();
    }
    device.replace('_', " ")
}
/// The input and output cards of the JACK server FX-Kit starts on Windows.
static JACK_CARDS: Mutex<(Option<String>, Option<String>)> = Mutex::new((None, None));
pub fn set_jack_cards(input: Option<String>, output: Option<String>) {
    if let Ok(mut cards) = JACK_CARDS.lock() {
        *cards = (input, output);
    }
}
fn jack_cards() -> (Option<String>, Option<String>) {
    JACK_CARDS.lock().map(|c| c.clone()).unwrap_or_default()
}
/// The name of the card a port belongs to: on Windows the input and the output
/// of `system` can be two cards.
fn port_client_label(client: &str, port: &str, prefs: &Preferences) -> String {
    if client == "system" {
        let (input, output) = jack_cards();
        let card = if port.starts_with("capture") {
            input
        } else {
            output
        };
        if let Some(card) = card {
            return card;
        }
    }
    client_label(client, prefs)
}
/// Short names of the cards by id, from `<root>/cards` (/proc/asound).
pub fn card_names(root: &std::path::Path) -> BTreeMap<String, String> {
    std::fs::read_to_string(root.join("cards"))
        .unwrap_or_default()
        .lines()
        .filter_map(|line| {
            let (_, rest) = line.split_once('[')?;
            let (id, rest) = rest.split_once(']')?;
            let (_, name) = rest.split_once(" - ")?;
            Some((id.trim().to_owned(), name.trim().to_owned()))
        })
        .filter(|(_, name)| !name.is_empty())
        .collect()
}
/// The ALSA card JACK runs on, by name, read from the jackdbus settings
/// and /proc/asound; none with other drivers (dummy, PortAudio).
fn jack_card() -> Option<String> {
    static CACHE: Mutex<Option<(std::time::Instant, Option<String>)>> = Mutex::new(None);
    let mut cache = CACHE.lock().ok()?;
    if let Some((at, name)) = cache.as_ref()
        && at.elapsed() < std::time::Duration::from_secs(2)
    {
        return name.clone();
    }
    let name = (|| {
        let home = std::env::var_os("HOME")?;
        let conf =
            std::fs::read_to_string(std::path::Path::new(&home).join(".config/jack/conf.xml"))
                .ok()?;
        let option = |section: &str, key: &str| {
            Regex::new(&format!(
                r#"(?s)(?:{section}).*?<option name="{key}">([^<]*)</option>"#
            ))
            .ok()?
            .captures(&conf)
            .map(|c| c[1].trim().to_owned())
        };
        if option("<engine>|<driver>|<drivers>", "driver").as_deref() != Some("alsa") {
            return None;
        }
        let device = option(r#"<driver name="alsa">"#, "device")?;
        let card = device.strip_prefix("hw:")?;
        let card = card.strip_prefix("CARD=").unwrap_or(card);
        let card = card.split(',').next()?.to_owned();
        let root = std::path::PathBuf::from(
            std::env::var_os("FX_KIT_ASOUND_ROOT").unwrap_or_else(|| "/proc/asound".into()),
        );
        let id = match card.parse::<u32>() {
            Ok(index) => std::fs::read_to_string(root.join(format!("card{index}/id")))
                .ok()?
                .trim()
                .to_owned(),
            Err(_) => card,
        };
        card_names(&root).remove(&id)
    })();
    *cache = Some((std::time::Instant::now(), name.clone()));
    name
}
pub fn endpoint_label(names: &[String], prefs: &Preferences) -> String {
    let Some((client, first)) = names.first().map(|n| split_port(n)) else {
        return String::new();
    };
    if client == "PipeWire" {
        return "PipeWire".into();
    }
    let labels = names
        .iter()
        .map(|name| {
            let (owner, label) = split_port(name);
            let (track, terminal) = label.rsplit_once('/').unwrap_or(("", label));
            let terminal = own_port(owner, terminal);
            let detail = channel()
                .captures(terminal)
                .map(|c| c[1].to_owned())
                .unwrap_or_else(|| terminal.replace('_', " "));
            (owner, track, detail)
        })
        .collect::<Vec<_>>();
    let title = port_client_label(client, first, prefs);
    if labels
        .iter()
        .all(|(c, track, _)| *c == client && *track == labels[0].1)
    {
        let channels = labels
            .iter()
            .map(|(_, _, d)| d.as_str())
            .collect::<Vec<_>>()
            .join(" + ");
        if labels[0].1.is_empty() {
            format!("{title} · {channels}")
        } else {
            format!("{title} · {} · {channels}", labels[0].1)
        }
    } else {
        labels
            .into_iter()
            .map(|(c, _, d)| format!("{} · {d}", client_label(c, prefs)))
            .collect::<Vec<_>>()
            .join(" + ")
    }
}
pub fn external(name: &str, config: &FullConfig) -> bool {
    let client = name.split(':').next().unwrap_or("");
    !routing::internal(name, config) && client != "FX-Kit" && !client.starts_with("FXKit_")
}
pub fn matrix(ports: Ports, config: &FullConfig, prefs: &Preferences) -> Value {
    let mut result = serde_json::Map::new();
    // Ports FX-Kit never uses (dummy driver, `system:` of the shared desktop
    // JACK): the matrix leaves them out, as the routing layout already does.
    let dummy = ports
        .iter()
        .filter(|(_, p)| p.hidden)
        .map(|(n, _)| n.clone())
        .collect::<std::collections::BTreeSet<_>>();
    // Of FX-Kit's own ports only the Master Out takes part, as a destination.
    let shown = |name: &str| external(name, config) || routing::master_input(name);
    for (name, mut p) in ports {
        if !p.audio || p.hidden || !shown(&name) {
            continue;
        }
        p.connections
            .retain(|n| shown(n) && !dummy.contains(n));
        let (client, port) = split_port(&name);
        let (track, terminal) = port.rsplit_once('/').unwrap_or(("", port));
        let terminal = own_port(client, terminal);
        let (detail, stereo) = if let Some(c) = channel().captures(terminal) {
            let raw = &c[1];
            let value = raw.to_lowercase();
            let numeric = value.parse::<u32>().is_ok();
            let side = if numeric {
                match value.as_str() {
                    "1" => Some(0),
                    "2" => Some(1),
                    _ => None,
                }
            } else {
                Some(if ["fl", "l", "left"].contains(&value.as_str()) {
                    0
                } else {
                    1
                })
            };
            let detail = if numeric {
                json!(["Canale ", value])
            } else {
                json!([
                    if side == Some(0) {
                        "Sinistra"
                    } else {
                        "Destra"
                    },
                    ""
                ])
            };
            let stereo = side
                .map(|side| {
                    json!([
                        [
                            client,
                            track,
                            terminal[..c.get(1).unwrap().start()].trim_end_matches([' ', '_', '-']),
                            numeric
                        ],
                        side
                    ])
                })
                .unwrap_or(Value::Null);
            (detail, stereo)
        } else {
            (json!([terminal.replace('_', " "), ""]), Value::Null)
        };
        let mut row = serde_json::to_value(p).expect("port metadata");
        let label = if client == routing::MASTER {
            routing::MASTER_LABEL.into()
        } else {
            port_client_label(client, port, prefs)
        };
        row["label"] = json!({"client":label,"track":track,"detail":detail,"stereo":stereo});
        result.insert(name, row);
    }
    Value::Object(result)
}
#[cfg(test)]
mod tests {
    use super::*;
    use crate::jack_audio::PortInfo;
    #[test]
    fn matrix_hides_ports_fx_kit_never_uses() {
        let prefs = Preferences::default();
        let config: FullConfig =
            serde_json::from_str(include_str!("../../../apps/tlzoom-kit/config/kit.json")).unwrap();
        let port = |output, hidden, connections: &[&str]| PortInfo {
            audio: true,
            output,
            physical: true,
            dummy: false,
            hidden,
            connections: connections.iter().map(|c| c.to_string()).collect(),
        };
        let ports: Ports = [
            (
                "system:capture_1".to_string(),
                port(true, true, &["PipeWire:capture_FL"]),
            ),
            (
                "PipeWire:capture_FL".to_string(),
                port(false, false, &["system:capture_1"]),
            ),
        ]
        .into_iter()
        .collect();
        let rows = matrix(ports, &config, &prefs);
        assert!(rows.get("system:capture_1").is_none());
        assert_eq!(rows["PipeWire:capture_FL"]["connections"], json!([]));
    }
    #[test]
    fn endpoint_and_matrix_share_device_names_and_keep_port_identity() {
        let prefs = Preferences::default();
        let names = vec!["U192k_in:capture_1".into(), "U192k_in:capture_2".into()];
        // Names come from the cards ALSA reports, registered by the bridges.
        set_detected(BTreeMap::from([(
            "U192k_in".into(),
            "UMC404HD 192k".into(),
        )]));
        assert_eq!(endpoint_label(&names, &prefs), "UMC404HD 192k · 1 + 2");
        let config: FullConfig =
            serde_json::from_str(include_str!("../../../apps/tlzoom-kit/config/kit.json")).unwrap();
        let ports = names
            .iter()
            .map(|n| {
                (
                    n.clone(),
                    PortInfo {
                        audio: true,
                        output: true,
                        physical: true,
                        dummy: false,
                        hidden: false,
                        connections: vec![],
                    },
                )
            })
            .collect();
        let view = matrix(ports, &config, &prefs);
        assert_eq!(view[&names[0]]["label"]["client"], "UMC404HD 192k");
        assert_eq!(view[&names[0]]["label"]["detail"], json!(["Canale ", "1"]));
        assert_eq!(view[&names[1]]["label"]["stereo"][1], 1);
        let mut prefs = prefs;
        prefs
            .extra
            .insert("audio_device_names".into(), json!({"U192k":"Chitarra USB"}));
        assert_eq!(endpoint_label(&names, &prefs), "Chitarra USB · 1 + 2");
    }
    #[test]
    fn ports_repeating_their_client_name_form_a_stereo_pair() {
        assert_eq!(own_port("VLC", "VLC_out_1"), "out_1");
        assert_eq!(own_port("VLC-01", "VLC_out_2"), "out_2");
        assert_eq!(own_port("VLC", "VLC_1"), "VLC_1");
        assert_eq!(own_port("Mix", "in 1"), "in 1");
        let prefs = Preferences::default();
        let config: FullConfig =
            serde_json::from_str(include_str!("../../../apps/tlzoom-kit/config/kit.json")).unwrap();
        let names: Vec<String> = vec!["VLC:VLC_out_1".into(), "VLC:VLC_out_2".into()];
        let ports = names
            .iter()
            .map(|n| {
                (
                    n.clone(),
                    PortInfo {
                        audio: true,
                        output: true,
                        physical: false,
                        dummy: false,
                        hidden: false,
                        connections: vec![],
                    },
                )
            })
            .collect();
        let view = matrix(ports, &config, &prefs);
        let label = |i: usize| &view[&names[i]]["label"];
        assert_eq!(label(0)["stereo"][0], label(1)["stereo"][0]);
        assert_eq!(label(0)["stereo"][1], 0);
        assert_eq!(label(1)["stereo"][1], 1);
        assert_eq!(label(0)["detail"], json!(["Canale ", "1"]));
        assert_eq!(endpoint_label(&names, &prefs), "VLC · 1 + 2");
    }
    #[test]
    fn client_names_with_colons_still_form_stereo_pairs() {
        let prefs = Preferences::default();
        let config: FullConfig =
            serde_json::from_str(include_str!("../../../apps/tlzoom-kit/config/kit.json")).unwrap();
        let names: Vec<String> = vec![
            "OBS Studio: JACK Input Client:in_1".into(),
            "OBS Studio: JACK Input Client:in_2".into(),
        ];
        assert_eq!(
            split_port(&names[0]),
            ("OBS Studio: JACK Input Client", "in_1")
        );
        assert_eq!(
            split_port("PipeWire:playback_FL"),
            ("PipeWire", "playback_FL")
        );
        assert_eq!(
            split_port("a2j:SINCO (capture): SINCO MIDI 1"),
            ("a2j", "SINCO (capture): SINCO MIDI 1")
        );
        let ports = names
            .iter()
            .map(|n| {
                (
                    n.clone(),
                    PortInfo {
                        audio: true,
                        output: false,
                        physical: false,
                        dummy: false,
                        hidden: false,
                        connections: vec![],
                    },
                )
            })
            .collect();
        let view = matrix(ports, &config, &prefs);
        assert_eq!(
            view[&names[0]]["label"]["client"],
            "OBS Studio: JACK Input Client"
        );
        assert_eq!(
            view[&names[0]]["label"]["stereo"][0],
            view[&names[1]]["label"]["stereo"][0]
        );
        assert_eq!(view[&names[0]]["label"]["stereo"][1], 0);
        assert_eq!(view[&names[1]]["label"]["stereo"][1], 1);
        assert_eq!(
            endpoint_label(&names, &prefs),
            "OBS Studio: JACK Input Client · 1 + 2"
        );
    }
}
