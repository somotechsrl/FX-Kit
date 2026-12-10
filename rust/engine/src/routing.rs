//! Endpoint discovery and channel grouping shared by API and pedal navigation.
use crate::{
    jack_audio::Ports,
    paths::{FullConfig, Preferences},
};
use std::collections::{BTreeMap, BTreeSet};

pub fn internal(name: &str, config: &FullConfig) -> bool {
    let client = name.split(':').next().unwrap_or("");
    client.starts_with("FXKit_Rust_")
        || client == "TLZoom_Drums"
        || (1..=config.loops.instances)
            .any(|n| config.loops.instance(n).is_ok_and(|s| s.client == client))
        || config.effect_control.devices.values().any(|p| {
            p.audio_editor.as_object().is_some_and(|o| {
                o.values().any(|v| {
                    v.as_array()
                        .is_some_and(|a| a.iter().any(|n| n.as_str() == Some(name)))
                })
            })
        })
}
fn ardour(client: &str) -> bool {
    regex::Regex::new(r"(?i)^ardour(-?[0-9][a-z0-9.~+\-]*)?$")
        .unwrap()
        .is_match(client)
}
fn pipewire(ports: &Ports, output: bool) -> Option<Vec<String>> {
    let kind = if output { "playback" } else { "capture" };
    let pair = vec![format!("PipeWire:{kind}_FL"), format!("PipeWire:{kind}_FR")];
    pair.iter()
        .all(|n| {
            ports
                .get(n)
                .is_some_and(|p| p.audio && !p.dummy && p.output == output)
        })
        .then_some(pair)
}
pub fn sources(ports: &Ports, config: &FullConfig) -> Vec<String> {
    ports
        .iter()
        .filter(|(n, p)| {
            let (client, label) = n.split_once(':').unwrap_or((n, ""));
            let label = label.to_lowercase();
            p.audio
                && p.output
                && !p.dummy
                && !internal(n, config)
                && !ardour(client)
                && ((client == "PipeWire"
                    && ["playback_FL", "playback_FR"].contains(&label.as_str()))
                    || (p.physical
                        || client == "FXKit_PC_in"
                        || client.starts_with("FXKit_Device_in"))
                        && !["playback", "monitor", "midi", "common_out"]
                            .iter()
                            .any(|s| label.contains(s)))
        })
        .map(|(n, _)| n.clone())
        .collect()
}
pub fn inputs(ports: &Ports, prefs: &Preferences, config: &FullConfig) -> Vec<Vec<String>> {
    let sources = sources(ports, config);
    let mut groups = prefs.input_groups.clone();
    if prefs.direct_input.len() == 2
        && !groups
            .iter()
            .any(|g| g.iter().any(|p| prefs.direct_input.contains(p)))
    {
        groups.push(prefs.direct_input.clone());
    }
    groups.retain(|g| g.len() == 2 && g[0] != g[1] && g.iter().all(|n| sources.contains(n)));
    if let Some(pair) = pipewire(ports, true) {
        groups.retain(|g| !g.iter().any(|n| pair.contains(n)));
        groups.push(pair);
    }
    let members = groups.iter().flatten().collect::<BTreeSet<_>>();
    let singles = sources
        .iter()
        .filter(|n| !members.contains(n))
        .map(|n| vec![n.clone()])
        .collect::<Vec<_>>();
    groups.extend(singles);
    groups
}
fn natural(a: &str, b: &str) -> std::cmp::Ordering {
    let split = |s: &str| {
        let i = s.trim_end_matches(|c: char| c.is_ascii_digit()).len();
        (s[..i].to_owned(), s[i..].parse::<u64>().unwrap_or(0))
    };
    split(a).cmp(&split(b))
}
pub fn outputs(ports: &Ports, config: &FullConfig) -> Vec<Vec<String>> {
    let mut groups: BTreeMap<(String, String), Vec<String>> = BTreeMap::new();
    let pipewire = pipewire(ports, false);
    let track = config
        .extra
        .get("ardour_track")
        .and_then(serde_json::Value::as_str)
        .unwrap_or("FX-Kit");
    for (name, p) in ports {
        if !p.audio
            || p.output
            || p.dummy
            || internal(name, config)
            || pipewire.as_ref().is_some_and(|v| v.contains(name))
        {
            continue;
        }
        let (client, label) = name.split_once(':').unwrap_or((name, ""));
        if pipewire.is_some() && client == "FXKit_PC_out" {
            continue;
        }
        if ardour(client)
            && !label
                .strip_prefix(&format!("{track}/audio_in "))
                .is_some_and(|n| n.parse::<u32>().is_ok_and(|n| n > 0))
        {
            continue;
        }
        groups
            .entry((
                client.into(),
                label.rsplit_once('/').map_or("", |(p, _)| p).into(),
            ))
            .or_default()
            .push(name.clone());
    }
    let mut result = Vec::new();
    for mut names in groups.into_values() {
        names.sort_by(|a, b| natural(a, b));
        let mut pairs: BTreeMap<u64, Vec<String>> = BTreeMap::new();
        for (i, name) in names.into_iter().enumerate() {
            let index = name[name.trim_end_matches(|c: char| c.is_ascii_digit()).len()..]
                .parse::<u64>()
                .ok()
                .filter(|n| *n > 0)
                .map(|n| (n - 1) / 2)
                .unwrap_or(i as u64 / 2);
            pairs.entry(index).or_default().push(name);
        }
        result.extend(pairs.into_values());
    }
    if let Some(pair) = pipewire {
        result.push(pair);
    }
    result
}
pub fn pair_candidate(port: &str, sources: &[String]) -> Vec<String> {
    let Some(prefix) = port.strip_suffix('1').or_else(|| port.strip_suffix('2')) else {
        return vec![];
    };
    if prefix.ends_with(|c: char| c.is_ascii_digit()) {
        return vec![];
    }
    let pair = vec![format!("{prefix}1"), format!("{prefix}2")];
    if pair.iter().all(|p| sources.contains(p)) {
        pair
    } else {
        vec![]
    }
}

pub fn layout(
    ports: &Ports,
    endpoints: &[fx_kit_core::api::Endpoint],
    config: &FullConfig,
    device: &str,
    monitor: bool,
    racks: &BTreeMap<String, serde_json::Value>,
) -> serde_json::Value {
    use serde_json::{Value, json};
    let mut nodes = Vec::<Value>::new();
    let mut membership = BTreeMap::<String, String>::new();
    let mut rows = [0usize; 5];
    let mut add = |id: String, label: String, column: usize, names: Vec<String>, extra: Value| {
        let y = 40 + rows[column] * 94;
        rows[column] += 1;
        let mut node = json!({"id":id,"client":names.first().and_then(|n|n.split_once(':')).map(|(c,_)|c).unwrap_or(""),"label":label,"x":20+column*230,"y":y,"width":200,"height":76,"connected":names.iter().any(|n|ports.get(n).is_some_and(|p|!p.connections.is_empty()))});
        if let Some(extra) = extra.as_object() {
            for (k, v) in extra {
                node[k] = v.clone();
            }
        }
        for name in names {
            membership.insert(name, id.clone());
        }
        nodes.push(node);
        id
    };
    for (i, e) in endpoints.iter().enumerate() {
        add(
            format!("endpoint-{i}"),
            e.label.clone(),
            if e.role == "input" { 0 } else { 4 },
            e.ports.clone(),
            serde_json::to_value(e).unwrap_or_default(),
        );
    }
    if let Some(profile) = config.effect_control.devices.get(device)
        && !profile.audio_editor.is_null()
    {
        let names = profile
            .audio_editor
            .as_object()
            .into_iter()
            .flat_map(|o| o.values())
            .filter_map(Value::as_array)
            .flatten()
            .filter_map(Value::as_str)
            .map(str::to_owned)
            .collect();
        add("pre".into(), profile.label.clone(), 1, names, json!({}));
    }
    for (key, title, client) in (1..=config.loops.instances)
        .filter_map(|n| {
            config
                .loops
                .instance(n)
                .ok()
                .map(|s| (n.to_string(), format!("Loop {n}"), s.client))
        })
        .chain(std::iter::once((
            "drums".into(),
            "Batteria".into(),
            "TLZoom_Drums".into(),
        )))
    {
        let names = ports
            .keys()
            .filter(|n| n.split(':').next() == Some(&client))
            .cloned()
            .collect();
        add(
            format!("source-{key}"),
            title.clone(),
            2,
            names,
            json!({"client":client}),
        );
        if let Some(rack) = racks.get(&key) {
            // Rack ports are transparent to the route tracing; the UI inserts this node before the output bus.
            add(
                format!("post-{key}"),
                format!("{title} POST"),
                3,
                vec![],
                json!({"post_fx":{"target":if key=="drums"{json!(key)}else{json!(key.parse::<u16>().unwrap_or(0))},"source":client,"enabled":rack["enabled"]}}),
            );
        }
    }
    let height = rows.into_iter().max().unwrap_or(1) * 94 + 60;
    let mut edges = BTreeSet::<(String, String)>::new();
    for (source, id) in &membership {
        if !ports.get(source).is_some_and(|p| p.output) {
            continue;
        }
        let mut pending = ports[source].connections.clone();
        let mut seen = BTreeSet::new();
        while let Some(target) = pending.pop() {
            if !seen.insert(target.clone()) {
                continue;
            }
            if let Some(other) = membership.get(&target) {
                if other != id {
                    edges.insert((id.clone(), other.clone()));
                }
                continue;
            }
            // Only our transparent summing/destination/rack clients may be traversed.
            let client = target.split(':').next().unwrap_or("");
            if !client.starts_with("FXKit_Rust_") {
                continue;
            }
            for (name, p) in ports {
                if p.output && name.split(':').next() == Some(client) {
                    pending.extend(p.connections.clone());
                }
            }
        }
    }
    if monitor {
        nodes.push(json!({"id":"monitor","client":"FXKit_Monitor","label":"Monitor PRE","x":250,"y":40+rows[1]*94,"width":200,"height":76,"connected":true}));
    }
    json!({"width":1170,"height":height.max(40+(rows[1]+1)*94),"nodes":nodes,"edges":edges.into_iter().map(|(a,b)|json!([a,b,true,null])).collect::<Vec<_>>(),"headings":{"0":"INGRESSI","1":"EFFETTI PRE","2":"LOOP / BATTERIA","3":"POST FX","4":"USCITE"},"column_x":{"0":20,"1":250,"2":480,"3":710,"4":940}})
}

pub fn selected_input(prefs: &Preferences, ports: &Ports, config: &FullConfig) -> Vec<String> {
    if prefs.input_selection_set || !prefs.direct_input.is_empty() {
        prefs.direct_input.clone()
    } else {
        inputs(ports, prefs, config)
            .into_iter()
            .find(|p| {
                p.iter()
                    .all(|n| n.starts_with("PipeWire:") || n.starts_with("FXKit_PC_in:"))
            })
            .or_else(|| inputs(ports, prefs, config).into_iter().next())
            .unwrap_or_default()
    }
}
pub fn selected_outputs(
    prefs: &Preferences,
    ports: &Ports,
    config: &FullConfig,
) -> Vec<Vec<String>> {
    if prefs.output_selection_set || !prefs.direct_outputs.is_empty() {
        return prefs.direct_outputs.clone();
    }
    if !prefs.direct_output.is_empty() {
        return vec![prefs.direct_output.clone()];
    }
    let choices = outputs(ports, config);
    let track = config
        .extra
        .get("ardour_track")
        .and_then(serde_json::Value::as_str)
        .unwrap_or("FX-Kit");
    let selected = choices
        .iter()
        .find(|p| {
            p.first().is_some_and(|n| {
                n.split_once(':')
                    .is_some_and(|(c, l)| ardour(c) && l == format!("{track}/audio_in 1"))
            })
        })
        .or_else(|| {
            choices
                .iter()
                .find(|p| p.iter().all(|n| n.starts_with("PipeWire:")))
        })
        .or_else(|| {
            choices
                .iter()
                .find(|p| p.iter().all(|n| n.starts_with("FXKit_PC_out:")))
        })
        .or_else(|| {
            choices
                .iter()
                .find(|p| p.iter().all(|n| ports.get(n).is_some_and(|p| p.physical)))
        });
    selected.cloned().into_iter().collect()
}
pub fn change(
    prefs: &mut Preferences,
    ports: &Ports,
    config: &FullConfig,
    command: fx_kit_core::api::Command,
) -> anyhow::Result<()> {
    use anyhow::{bail, ensure};
    use fx_kit_core::api::Command;
    match command {
        Command::Routing {
            ports: names,
            role,
            enabled,
        } => match role.as_str() {
            "input" => {
                ensure!(
                    names.len() <= 2
                        && names.iter().collect::<BTreeSet<_>>().len() == names.len()
                        && names.iter().all(|p| sources(ports, config).contains(p)),
                    "Ingresso non disponibile"
                );
                prefs.direct_input = names;
                prefs.input_selection_set = true;
            }
            "output" => {
                ensure!(
                    !names.is_empty() && outputs(ports, config).contains(&names),
                    "Uscita non disponibile"
                );
                if !prefs.output_selection_set {
                    prefs.direct_outputs = selected_outputs(prefs, ports, config);
                    prefs.output_selection_set = true;
                }
                prefs.direct_outputs.retain(|p| p != &names);
                if enabled.unwrap_or(true) {
                    prefs.direct_outputs.push(names);
                }
            }
            _ => bail!("Direzione non valida"),
        },
        Command::InputPair {
            ports: names,
            joined,
        } => {
            ensure!(
                names.len() == 2 && names[0] != names[1],
                "Coppia non valida"
            );
            let selected = selected_input(prefs, ports, config);
            if joined {
                ensure!(
                    pair_candidate(&names[0], &sources(ports, config)) == names,
                    "Canali 1 e 2 non disponibili"
                );
                ensure!(
                    !prefs
                        .input_groups
                        .iter()
                        .any(|g| g.iter().any(|p| names.contains(p))),
                    "Separa prima la coppia esistente"
                );
                prefs.input_groups.push(names.clone());
                if selected.len() == 1 && names.contains(&selected[0]) {
                    prefs.direct_input = names;
                    prefs.input_selection_set = true;
                }
            } else {
                ensure!(
                    prefs.input_groups.contains(&names) || selected == names,
                    "Coppia non disponibile"
                );
                prefs.input_groups.retain(|p| p != &names);
                if selected == names {
                    prefs.direct_input = vec![names[0].clone()];
                    prefs.input_selection_set = true;
                }
            }
        }
        Command::OutputVolume { ports: names, db } => {
            ensure!(
                db.is_finite()
                    && (-60. ..=6.).contains(&db)
                    && outputs(ports, config).contains(&names),
                "Livello uscita non valido"
            );
            prefs
                .output_levels
                .retain(|v| v["ports"] != serde_json::json!(names));
            prefs
                .output_levels
                .push(serde_json::json!({"ports":names,"db":db}));
        }
        Command::OutputOrder {
            ports: names,
            reversed,
        } => {
            ensure!(
                outputs(ports, config).contains(&names),
                "Uscita non disponibile"
            );
            prefs.output_channel_swaps.retain(|p| p != &names);
            if reversed {
                prefs.output_channel_swaps.push(names);
            }
        }
        _ => bail!("Comando routing non valido"),
    }
    Ok(())
}

pub fn add_pairs(wanted: &mut BTreeSet<(String, String)>, sources: &[String], targets: &[String]) {
    if sources.is_empty() || targets.is_empty() {
        return;
    }
    for (i, target) in targets.iter().enumerate() {
        wanted.insert((sources[i.min(sources.len() - 1)].clone(), target.clone()));
    }
}

pub fn endpoints(
    ports: &Ports,
    preferences: &Preferences,
    config: &FullConfig,
) -> Vec<fx_kit_core::api::Endpoint> {
    use fx_kit_core::api::Endpoint;
    let mut endpoints = vec![];
    for (role, output) in [("input", true), ("output", false)] {
        let choices = if output {
            crate::routing::inputs(ports, preferences, config)
        } else {
            crate::routing::outputs(ports, config)
        };
        for names in choices {
            let active = if output {
                selected_input(preferences, ports, config) == names
            } else {
                selected_outputs(preferences, ports, config).contains(&names)
            };
            endpoints.push(Endpoint {
                role: role.into(),
                label: names.join(" / "),
                active,
                db: if role == "output" {
                    Some(crate::outputs::db(preferences, &names))
                } else {
                    None
                },
                channels_reversed: preferences.output_channel_swaps.contains(&names),
                input_pair: if output && !names.iter().all(|n| n.starts_with("PipeWire:")) {
                    if names.len() == 2 {
                        names.clone()
                    } else {
                        crate::routing::pair_candidate(
                            &names[0],
                            &crate::routing::sources(ports, config),
                        )
                    }
                } else {
                    vec![]
                },
                ports: names,
            });
        }
    }
    endpoints
}
#[cfg(test)]
mod tests {
    use super::*;
    use crate::jack_audio::PortInfo;
    fn graph() -> Ports {
        [
            ("USB:capture_1", true, true),
            ("USB:capture_2", true, true),
            ("USB:playback_1", false, true),
            ("USB:playback_2", false, true),
            ("Mix:in 1", false, false),
            ("Mix:in 2", false, false),
            ("ardour:FX-Kit/audio_in 1", false, false),
            ("ardour:FX-Kit/audio_in 2", false, false),
            ("ardour:Other/audio_in 1", false, false),
            ("FXKit_Carla:audio-in1", false, false),
            ("FXKit_Rust_Rack_1_carla:audio-out1", true, false),
        ]
        .into_iter()
        .map(|(n, output, physical)| {
            (
                n.into(),
                PortInfo {
                    audio: true,
                    output,
                    physical,
                    connections: vec![],
                    dummy: false,
                },
            )
        })
        .collect()
    }
    fn config() -> FullConfig {
        serde_json::from_str(include_str!("../../../apps/tlzoom-kit/config/kit.json")).unwrap()
    }
    #[test]
    fn grouping_keeps_user_track_and_software_destinations() {
        let ports = graph();
        let config = config();
        let mut prefs = Preferences::default();
        assert_eq!(
            inputs(&ports, &prefs, &config),
            vec![vec!["USB:capture_1"], vec!["USB:capture_2"]]
        );
        prefs.input_groups = vec![vec!["USB:capture_1".into(), "USB:capture_2".into()]];
        assert_eq!(inputs(&ports, &prefs, &config).len(), 1);
        assert_eq!(
            pair_candidate("USB:capture_1", &sources(&ports, &config)),
            prefs.input_groups[0]
        );
        let groups = outputs(&ports, &config);
        assert!(groups.contains(&vec!["Mix:in 1".into(), "Mix:in 2".into()]));
        assert!(groups.contains(&vec![
            "ardour:FX-Kit/audio_in 1".into(),
            "ardour:FX-Kit/audio_in 2".into()
        ]));
        assert!(
            !groups
                .iter()
                .flatten()
                .any(|n| n.contains("Other") || n.contains("FXKit_Carla"))
        );
    }
}
