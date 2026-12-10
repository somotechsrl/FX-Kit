//! Human device and channel labels, shared by the routing map and JACK matrix.
use crate::{
    jack_audio::Ports,
    paths::{FullConfig, Preferences},
    routing,
};
use regex::Regex;
use serde_json::{Value, json};
use std::{collections::BTreeMap, sync::OnceLock};
fn channel() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(||Regex::new(r"(?i)^(?:common_|audio[ _-])?(?:input|output|capture|playback|in|out|send|receive)(?:_jackaudio(?:sink|src)\d+)?[ _-]?(\d+|FL|FR|L|R|left|right)$").unwrap())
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
    static LABELS: OnceLock<BTreeMap<String, String>> = OnceLock::new();
    let labels = LABELS.get_or_init(|| {
        serde_json::from_str(include_str!("../../../runtime/audio_device_labels.json"))
            .expect("valid device labels")
    });
    if let Some(label) = labels.get(device) {
        return label.clone();
    }
    if client == "FXKit_PC_in" || client == "FXKit_PC_out" {
        return "Audio PC".into();
    }
    device.replace('_', " ")
}
pub fn endpoint_label(names: &[String], prefs: &Preferences) -> String {
    let Some((client, _)) = names.first().and_then(|n| n.split_once(':')) else {
        return String::new();
    };
    if client == "PipeWire" {
        return "PipeWire".into();
    }
    let labels = names
        .iter()
        .map(|name| {
            let (owner, label) = name.split_once(':').unwrap_or((name, ""));
            let (track, terminal) = label.rsplit_once('/').unwrap_or(("", label));
            let detail = channel()
                .captures(terminal)
                .map(|c| c[1].to_owned())
                .unwrap_or_else(|| terminal.replace('_', " "));
            (owner, track, detail)
        })
        .collect::<Vec<_>>();
    let title = client_label(client, prefs);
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
    for (name, mut p) in ports {
        if !p.audio || !external(&name, config) {
            continue;
        }
        p.connections.retain(|n| external(n, config));
        let (client, port) = name.split_once(':').unwrap_or((&name, ""));
        let (track, terminal) = port.rsplit_once('/').unwrap_or(("", port));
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
        row["label"] = json!({"client":client_label(client,prefs),"track":track,"detail":detail,"stereo":stereo});
        result.insert(name, row);
    }
    Value::Object(result)
}
#[cfg(test)]
mod tests {
    use super::*;
    use crate::jack_audio::PortInfo;
    #[test]
    fn endpoint_and_matrix_share_device_names_and_keep_port_identity() {
        let prefs = Preferences::default();
        let names = vec!["U192k_in:capture_1".into(), "U192k_in:capture_2".into()];
        assert_eq!(endpoint_label(&names, &prefs), "UMC202HD · 1 + 2");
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
                        connections: vec![],
                    },
                )
            })
            .collect();
        let view = matrix(ports, &config, &prefs);
        assert_eq!(view[&names[0]]["label"]["client"], "UMC202HD");
        assert_eq!(view[&names[0]]["label"]["detail"], json!(["Canale ", "1"]));
        assert_eq!(view[&names[1]]["label"]["stereo"][1], 1);
        let mut prefs = prefs;
        prefs
            .extra
            .insert("audio_device_names".into(), json!({"U192k":"Chitarra USB"}));
        assert_eq!(endpoint_label(&names, &prefs), "Chitarra USB · 1 + 2");
    }
}
