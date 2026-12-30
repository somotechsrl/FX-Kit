//! Endpoint discovery and channel grouping shared by API and pedal navigation.
use crate::{
    jack_audio::Ports,
    paths::{FullConfig, Preferences},
};
use std::collections::{BTreeMap, BTreeSet};

/// The mix of loops, drums and monitor, and of what the JACK matrix sends to
/// it: every output chosen in Routings plays this.
pub const MASTER: &str = "FXKit_Rust_Output";
pub const MASTER_LABEL: &str = "Master Out";
/// Whether the port is an input of the Master Out.
pub fn master_input(name: &str) -> bool {
    name.strip_prefix(MASTER)
        .is_some_and(|port| port.starts_with(":input_"))
}
/// Cards and the desktop audio: what they play is not what they capture.
pub fn outwards(client: &str, physical: bool) -> bool {
    physical || ["system", "PipeWire"].contains(&client)
}
/// A program receiving the Master Out cannot feed it as well: its sound would
/// go round and round. Fails for any of `sources` that is one of `outputs`.
pub fn no_return<'a>(
    ports: &Ports,
    sources: impl IntoIterator<Item = &'a String>,
    outputs: &[Vec<String>],
) -> anyhow::Result<()> {
    let client = |name: &'a str| crate::routing_labels::split_port(name).0;
    for source in sources {
        let name = client(source);
        anyhow::ensure!(
            outwards(name, ports.get(source).is_some_and(|p| p.physical))
                || !outputs
                    .iter()
                    .flatten()
                    .any(|n| crate::routing_labels::split_port(n).0 == name),
            "Il programma riceve già il Master Out: collegarlo creerebbe un ritorno"
        );
    }
    Ok(())
}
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
                .is_some_and(|p| p.audio && !p.hidden && p.output == output)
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
                && !p.hidden
                && !internal(n, config)
                && !ardour(client)
                && ((client == "PipeWire"
                    && ["playback_fl", "playback_fr"].contains(&label.as_str()))
                    || (p.physical
                        || client == "FXKit_PC_in"
                        || crate::routing_labels::is_detected(client))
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
    for (input, _) in stored_inputs(prefs) {
        if input.len() == 2 && !groups.iter().any(|g| g.iter().any(|p| input.contains(p))) {
            groups.push(input);
        }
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
        (s[..i].to_lowercase(), s[i..].parse::<u64>().unwrap_or(0))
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
            || p.hidden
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

fn choices_have(endpoints: &[fx_kit_core::api::Endpoint], name: &str) -> bool {
    endpoints.iter().any(|e| e.ports.iter().any(|n| n == name))
}
/// An input channel in the routing layout: its processor ports, when it has
/// any, and the input it receives.
pub struct ChannelNode {
    /// Input slot, as in the preferences.
    pub index: usize,
    pub label: String,
    pub ports: Vec<String>,
    pub input: Vec<String>,
    pub muted: bool,
}
pub fn layout(
    ports: &Ports,
    endpoints: &[fx_kit_core::api::Endpoint],
    config: &FullConfig,
    prefs: &Preferences,
    channels: &[ChannelNode],
    monitor: bool,
) -> serde_json::Value {
    use serde_json::{Value, json};
    let mut nodes = Vec::<Value>::new();
    let mut membership = BTreeMap::<String, String>::new();
    let mut rows = [0usize; 5];
    let mut add = |id: String, label: String, column: usize, names: Vec<String>, extra: Value| {
        let y = rows[column];
        rows[column] += 1;
        let mut node = json!({"id":id,"client":names.first().and_then(|n|n.split_once(':')).map(|(c,_)|c).unwrap_or(""),"label":label,"column":column,"order":y,"x":20+column*COLUMN,"y":y,"width":154,"height":NODE_HEIGHT,"connected":names.iter().any(|n|ports.get(n).is_some_and(|p|!p.connections.is_empty()))});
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
    let mut choices = endpoints.iter().collect::<Vec<_>>();
    choices.sort_by(|a, b| {
        a.role.cmp(&b.role).then_with(|| {
            natural(
                a.ports.first().map_or("", String::as_str),
                b.ports.first().map_or("", String::as_str),
            )
        })
    });
    for (i, e) in choices.into_iter().enumerate() {
        add(
            format!("endpoint-{i}"),
            e.label.clone(),
            if e.role == "input" { 0 } else { 4 },
            e.ports.clone(),
            serde_json::to_value(e).unwrap_or_default(),
        );
    }
    for channel in channels {
        add(
            format!("pre-{}", channel.index),
            channel.label.clone(),
            1,
            channel.ports.clone(),
            json!({"channel":channel.index,"muted":channel.muted,"role":"channel"}),
        );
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
    }

    let master = ports
        .keys()
        .filter(|n| n.split(':').next() == Some(MASTER))
        .cloned()
        .collect::<Vec<_>>();
    // Programs the matrix sends to the Master Out: not inputs to choose, but
    // part of what is heard.
    let mut feeds = BTreeMap::<String, Vec<String>>::new();
    for (name, p) in ports {
        let client = crate::routing_labels::split_port(name).0;
        if !p.audio || !p.output || internal(name, config) || choices_have(endpoints, name) {
            continue;
        }
        if p.connections.iter().any(|to| {
            master_input(to)
                || to.starts_with("FXKit_Rust_Matrix_")
                    && ports
                        .get(&to.replace(":input_", ":output_"))
                        .is_some_and(|p| p.connections.iter().any(|n| master_input(n)))
        }) {
            feeds.entry(client.into()).or_default().push(name.clone());
        }
    }
    for (client, names) in feeds {
        let label = crate::routing_labels::client_label(&client, prefs);
        add(format!("feed-{client}"), label, 0, names, json!({"role":"feed"}));
    }
    add(
        "master".into(),
        MASTER_LABEL.into(),
        3,
        master,
        json!({"client":MASTER,"role":"master"}),
    );

    let mut edges = BTreeSet::<(String, String)>::new();
    // Edges made only of JACK matrix links (plain or through a matrix gain
    // stage): they bypass the FX-Kit mix and are drawn apart.
    let mut direct = BTreeSet::<(String, String)>::new();
    let mut mixed = BTreeSet::<(String, String)>::new();
    for (source, id) in &membership {
        if !ports.get(source).is_some_and(|p| p.output) {
            continue;
        }
        let mut pending: Vec<(String, bool)> = ports[source]
            .connections
            .iter()
            .map(|t| (t.clone(), true))
            .collect();
        let mut seen = BTreeSet::new();
        while let Some((target, only_matrix)) = pending.pop() {
            if !seen.insert((target.clone(), only_matrix)) {
                continue;
            }
            if let Some(other) = membership.get(&target) {
                if other != id {
                    let edge = (id.clone(), other.clone());
                    // The matrix links device endpoints to each other and
                    // devices or programs to the Master Out.
                    let outside = id.starts_with("endpoint-") || id.starts_with("feed-");
                    if only_matrix
                        && outside
                        && (other.starts_with("endpoint-") || other == "master")
                    {
                        direct.insert(edge.clone());
                    } else {
                        mixed.insert(edge.clone());
                    }
                    edges.insert(edge);
                }
                continue;
            }
            // Only our transparent summing/destination clients may be traversed.
            let client = target.split(':').next().unwrap_or("");
            if !client.starts_with("FXKit_Rust_") {
                continue;
            }
            let only_matrix = only_matrix && client.starts_with("FXKit_Rust_Matrix_");
            for (name, p) in ports {
                if p.output && name.split(':').next() == Some(client) {
                    pending.extend(p.connections.iter().map(|t| (t.clone(), only_matrix)));
                }
            }
        }
    }
    // An edge reached both ways belongs to the mix.
    direct.retain(|edge| !mixed.contains(edge));
    // Bypass and hardware channels have no ports of their own: their input
    // reaches the loops directly, drawn through the channel node.
    let column = |id: &str| {
        nodes
            .iter()
            .find(|n| n["id"] == id)
            .and_then(|n| n["column"].as_u64())
            .unwrap_or(0)
    };
    for channel in channels {
        if !channel.ports.is_empty() {
            continue;
        }
        let id = format!("pre-{}", channel.index);
        let sources = channel
            .input
            .iter()
            .filter_map(|p| membership.get(p))
            .collect::<BTreeSet<_>>();
        let through = edges
            .iter()
            .filter(|edge| {
                sources.contains(&edge.0) && !direct.contains(*edge) && column(&edge.1) >= 2
            })
            .cloned()
            .collect::<Vec<_>>();
        for (a, b) in through {
            edges.remove(&(a.clone(), b.clone()));
            edges.insert((a, id.clone()));
            edges.insert((id.clone(), b));
        }
    }
    // The monitor occupies the same stage as loops, including when switched off.
    if config.direct_pre_monitor {
        nodes.push(json!({"id":"monitor","client":"FXKit_Monitor","label":"Monitor","column":2,"order":0,"width":154,"height":NODE_HEIGHT,"connected":false}));
    }
    for node in &mut nodes {
        if node["column"] == 2 {
            node["order"] = json!(node["order"].as_u64().unwrap_or(0) + 1);
        }
        if node["id"] == "monitor" {
            node["order"] = json!(0);
        }
        // One size for every box: name, a row of buttons, the knob on the right.
        node["height"] = json!(NODE_HEIGHT);
    }
    if monitor {
        // Split PRE-to-master monitoring from the loop path in the display graph.
        let live_sources = nodes
            .iter()
            .filter(|n| n["column"].as_u64().unwrap_or(3) < 2)
            .filter_map(|n| n["id"].as_str())
            .collect::<BTreeSet<_>>();
        let monitor_edges = edges
            .iter()
            .filter(|(a, b)| live_sources.contains(a.as_str()) && b == "master")
            .filter(|edge| !direct.contains(*edge))
            .cloned()
            .collect::<Vec<_>>();
        for (a, b) in monitor_edges {
            edges.remove(&(a.clone(), b.clone()));
            edges.insert((a, "monitor".into()));
            edges.insert(("monitor".into(), b));
        }
    }
    let mut stacks = [0u64; 5];
    for (column, stack) in stacks.iter_mut().enumerate() {
        let mut group = nodes.iter_mut().filter(|n| n["column"] == column);
        for n in &mut group {
            *stack += n["height"].as_u64().unwrap() + 7;
        }
        *stack = stack.saturating_sub(7);
    }
    let content = stacks.into_iter().max().unwrap_or(144).max(144);
    let mut position = stacks.map(|height| 29 + (content - height) / 2);
    nodes.sort_by_key(|n| (n["column"].as_u64().unwrap(), n["order"].as_u64().unwrap()));
    for node in &mut nodes {
        let col = node["column"].as_u64().unwrap() as usize;
        node["x"] = json!(20 + col * COLUMN);
        node["y"] = json!(position[col]);
        position[col] += node["height"].as_u64().unwrap() + 7;
        let id = node["id"].as_str().unwrap();
        node["connected"] = json!(edges.iter().any(|(a, b)| a == id || b == id));
    }
    // Each PRE sits beside its input.
    let input_rows = nodes
        .iter()
        .filter(|n| n["role"] == "input")
        .map(|n| (n["ports"].clone(), n["y"].clone()))
        .collect::<Vec<_>>();
    for channel in channels {
        let id = format!("pre-{}", channel.index);
        if let Some((_, y)) = input_rows.iter().find(|(p, _)| *p == json!(channel.input))
            && let Some(node) = nodes.iter_mut().find(|n| n["id"] == id)
        {
            node["y"] = y.clone();
        }
    }
    let bypass_y = nodes
        .iter()
        .filter(|n| matches!(n["column"].as_u64(), Some(1..=3)))
        .map(|n| n["y"].as_u64().unwrap() + n["height"].as_u64().unwrap())
        .max()
        .unwrap_or(29)
        + 18;
    let index = nodes
        .iter()
        .map(|n| (n["id"].as_str().unwrap(), n))
        .collect::<BTreeMap<_, _>>();
    let lines = edges
        .iter()
        .map(|(a, b)| {
            let from = index[a.as_str()];
            let to = index[b.as_str()];
            let lane = if to["column"].as_u64().unwrap() > from["column"].as_u64().unwrap() + 1 {
                // Its own height for each start, and past the Master Out.
                let past = u64::from(to["column"] == 4) * 5;
                json!(bypass_y + from["column"].as_u64().unwrap() * 10 + past)
            } else {
                Value::Null
            };
            json!([a, b, true, lane, direct.contains(&(a.clone(), b.clone()))])
        })
        .collect::<Vec<_>>();
    // The diagram ends just below its lowest box or bypass lane: no empty
    // band at the bottom of the Routings window.
    let bottom = nodes
        .iter()
        .map(|n| n["y"].as_u64().unwrap() + n["height"].as_u64().unwrap())
        .chain(
            lines
                .iter()
                .filter_map(|line| line[3].as_u64().map(|lane| lane + 2)),
        )
        .max()
        .unwrap_or(content + 29)
        .max(29 + 144);
    let x = |column: usize| 20 + column * COLUMN;
    json!({"width":x(4)+154+20,"height":bottom+14,"nodes":nodes,"edges":lines,"headings":{"0":"ENTRATE","1":"EFFETTI PRE","2":"LOOP / BATTERIA","3":"MIX","4":"USCITE"},"column_x":{"0":x(0),"1":x(1),"2":x(2),"3":x(3),"4":x(4)}})
}

/// Inputs stored for each slot, with whether they are on; preferences of
/// earlier versions are the first slot.
fn stored_inputs(prefs: &Preferences) -> Vec<(Vec<String>, bool)> {
    if prefs.channels.is_empty() {
        vec![(
            prefs.direct_input.clone(),
            !(prefs.input_selection_set && prefs.direct_input.is_empty()),
        )]
    } else {
        prefs
            .channels
            .iter()
            .map(|c| (c.input.clone(), c.active))
            .collect()
    }
}
/// JACK clients the active input slots are set to read, whether their ports
/// exist or not: their bridges must open for the ports to appear at all.
pub fn input_clients(prefs: &Preferences) -> std::collections::BTreeSet<String> {
    stored_inputs(prefs)
        .into_iter()
        .filter(|(_, active)| *active)
        .flat_map(|(input, _)| input)
        .filter_map(|name| name.split_once(':').map(|(client, _)| client.to_owned()))
        .collect()
}
/// Ports feeding input slot `index`, empty when it is off. Until an input
/// is chosen, the first slot uses the desktop audio, then the first input.
pub fn channel_input(
    prefs: &Preferences,
    ports: &Ports,
    config: &FullConfig,
    index: usize,
) -> Vec<String> {
    let stored = stored_inputs(prefs);
    let Some((input, active)) = stored.get(index) else {
        return vec![];
    };
    if !active {
        return vec![];
    }
    if index > 0 || prefs.input_selection_set || !input.is_empty() {
        return input.clone();
    }
    let free = inputs(ports, prefs, config)
        .into_iter()
        .filter(|p| {
            !stored
                .iter()
                .any(|(s, on)| *on && s.iter().any(|n| p.contains(n)))
        })
        .collect::<Vec<_>>();
    free.iter()
        .find(|p| {
            p.iter()
                .all(|n| n.starts_with("PipeWire:") || n.starts_with("FXKit_PC_in:"))
        })
        .or_else(|| free.first())
        .cloned()
        .unwrap_or_default()
}
/// The ports of every input slot, empty for those switched off.
pub fn channel_inputs(prefs: &Preferences, ports: &Ports, config: &FullConfig) -> Vec<Vec<String>> {
    (0..stored_inputs(prefs).len())
        .map(|i| channel_input(prefs, ports, config, i))
        .collect()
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
    use anyhow::{Context, bail, ensure};
    use fx_kit_core::api::Command;
    match command {
        Command::Routing {
            ports: names,
            role,
            enabled,
        } => match role.as_str() {
            "input" => {
                ensure!(
                    (1..=2).contains(&names.len())
                        && names.iter().collect::<BTreeSet<_>>().len() == names.len()
                        && names.iter().all(|p| sources(ports, config).contains(p)),
                    "Ingresso non disponibile"
                );
                let current = channel_inputs(prefs, ports, config);
                prefs.normalize(config.pre_channels);
                // The automatic first input becomes an explicit choice.
                if !prefs.input_selection_set && prefs.channels[0].input.is_empty() {
                    prefs.channels[0].input = current[0].clone();
                }
                prefs.input_selection_set = true;
                let on = current.iter().position(|p| p == &names);
                match (on, enabled.unwrap_or(true)) {
                    (Some(index), false) => prefs.channels[index].active = false,
                    (None, true) => {
                        // A port feeds one input only.
                        for other in prefs.channels.iter_mut() {
                            if other.active && other.input.iter().any(|p| names.contains(p)) {
                                other.active = false;
                            }
                        }
                        // The settings kept for this input, else a free slot.
                        let free = |c: &crate::paths::Channel| !c.active;
                        let slot = prefs
                            .channels
                            .iter()
                            .position(|c| free(c) && c.input == names)
                            .or_else(|| {
                                prefs
                                    .channels
                                    .iter()
                                    .position(|c| free(c) && c.input.is_empty())
                            })
                            .or_else(|| prefs.channels.iter().position(free))
                            .with_context(|| {
                                format!(
                                    "Al massimo {} ingressi accesi insieme",
                                    config.pre_channels
                                )
                            })?;
                        let channel = &mut prefs.channels[slot];
                        if channel.input != names {
                            *channel = crate::paths::Channel {
                                input: names,
                                ..Default::default()
                            };
                        }
                        channel.active = true;
                        prefs.selected_channel = slot;
                    }
                    _ => {}
                }
                prefs.normalize(config.pre_channels);
            }
            "output" => {
                ensure!(
                    !names.is_empty() && outputs(ports, config).contains(&names),
                    "Uscita non disponibile"
                );
                if enabled.unwrap_or(true) {
                    let feeding = prefs.matrix_routes.iter();
                    no_return(
                        ports,
                        feeding
                            .filter(|r| master_input(&r.target))
                            .map(|r| &r.source),
                        std::slice::from_ref(&names),
                    )?;
                }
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
            let effective = channel_inputs(prefs, ports, config);
            prefs.normalize(config.pre_channels);
            // Inputs switched off keep their ports for the next time.
            let current = prefs
                .channels
                .iter()
                .zip(&effective)
                .map(|(c, e)| if c.active { e.clone() } else { c.input.clone() })
                .collect::<Vec<_>>();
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
                ensure!(
                    effective
                        .iter()
                        .filter(|input| input.iter().any(|p| names.contains(p)))
                        .count()
                        <= 1,
                    "Spegni prima uno dei due ingressi"
                );
                prefs.input_groups.push(names.clone());
                for (channel, input) in prefs.channels.iter_mut().zip(&current) {
                    if input.len() == 1 && names.contains(&input[0]) {
                        channel.input = names.clone();
                    }
                }
            } else {
                ensure!(
                    prefs.input_groups.contains(&names) || current.contains(&names),
                    "Coppia non disponibile"
                );
                prefs.input_groups.retain(|p| p != &names);
                for (channel, input) in prefs.channels.iter_mut().zip(&current) {
                    if input == &names {
                        channel.input = vec![names[0].clone()];
                    }
                }
            }
            prefs.input_selection_set = true;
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

/// Height of every box in the routing map: name, buttons and a standard knob.
const NODE_HEIGHT: u64 = 50;
/// Distance between the columns of the map.
const COLUMN: usize = 190;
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
        let assigned = channel_inputs(preferences, ports, config);
        for names in choices {
            let channel = output
                .then(|| assigned.iter().position(|p| p == &names))
                .flatten();
            let active = if output {
                channel.is_some()
            } else {
                selected_outputs(preferences, ports, config).contains(&names)
            };
            endpoints.push(Endpoint {
                role: role.into(),
                label: crate::routing_labels::endpoint_label(&names, preferences),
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
                channel,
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
            ("FXKit_Rust_Pre_1_carla:audio-out1", true, false),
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
                    hidden: false,
                },
            )
        })
        .collect()
    }
    fn config() -> FullConfig {
        serde_json::from_str(include_str!("../../../apps/tlzoom-kit/config/kit.json")).unwrap()
    }
    #[test]
    fn hidden_system_ports_are_never_offered() {
        let mut ports = graph();
        for (name, output) in [
            ("system:capture_1", true),
            ("system:capture_2", true),
            ("system:playback_1", false),
            ("system:playback_2", false),
        ] {
            ports.insert(
                name.into(),
                PortInfo {
                    audio: true,
                    output,
                    physical: true,
                    connections: vec![],
                    dummy: false,
                    hidden: true,
                },
            );
        }
        let config = config();
        assert!(sources(&ports, &config).iter().all(|p| !p.starts_with("system:")));
        assert!(!sources(&ports, &config).is_empty());
        assert!(
            outputs(&ports, &config)
                .iter()
                .flatten()
                .all(|p| !p.starts_with("system:"))
        );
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
    #[test]
    fn compact_layout_keeps_geometry_when_monitor_changes() {
        let config = config();
        let mut ports = graph();
        let prefs = Preferences::default();
        let endpoints = endpoints(&ports, &prefs, &config);
        let client = config.loops.instance(1).unwrap().client;
        ports.insert(
            format!("{client}:common_out_1"),
            PortInfo {
                audio: true,
                output: true,
                physical: false,
                dummy: false,
                hidden: false,
                connections: vec!["USB:playback_1".into()],
            },
        );
        let channels = [ChannelNode {
            index: 0,
            label: "Ingresso 1 · Carla".into(),
            ports: vec!["FXKit_Carla:audio-in1".into()],
            input: vec![],
            muted: false,
        }];
        let before = layout(&ports, &endpoints, &config, &prefs, &channels, false);
        let after = layout(&ports, &endpoints, &config, &prefs, &channels, true);
        assert_eq!(before["width"], 954);
        let geometry = |view: &serde_json::Value| {
            view["nodes"]
                .as_array()
                .unwrap()
                .iter()
                .map(|n| {
                    (
                        n["id"].clone(),
                        n["x"].clone(),
                        n["y"].clone(),
                        n["height"].clone(),
                    )
                })
                .collect::<Vec<_>>()
        };
        assert_eq!(geometry(&before), geometry(&after));
        let nodes = before["nodes"].as_array().unwrap();
        assert!(before["edges"].as_array().unwrap().iter().any(|e| {
            e[0] == "source-1" && e[1].as_str().unwrap().starts_with("endpoint-")
        }));
        for column in 0..5 {
            let group = nodes
                .iter()
                .filter(|n| n["column"] == column)
                .collect::<Vec<_>>();
            for pair in group.windows(2) {
                assert!(
                    pair[0]["y"].as_u64().unwrap() + pair[0]["height"].as_u64().unwrap() + 7
                        <= pair[1]["y"].as_u64().unwrap()
                );
            }
        }
    }
    #[test]
    fn the_master_out_stands_between_the_sources_and_the_outputs() {
        let config = config();
        let mut ports = graph();
        let mut link = |name: &str, output: bool, connections: &[&str]| {
            let entry = ports.entry(name.into()).or_insert(PortInfo {
                audio: true,
                output,
                physical: false,
                dummy: false,
                hidden: false,
                connections: vec![],
            });
            entry.connections = connections.iter().map(|n| n.to_string()).collect();
        };
        link("FXKit_Rust_Output:input_1", false, &[]);
        link(
            "FXKit_Rust_Output:output_1",
            true,
            &["FXKit_Rust_Destination_a:input_1"],
        );
        link("FXKit_Rust_Destination_a:input_1", false, &[]);
        link("FXKit_Rust_Destination_a:output_1", true, &["USB:playback_1"]);
        link(
            "TLZoom_Drums:out_1",
            true,
            &["FXKit_Rust_Output:input_1"],
        );
        // A card straight, a program through the volume of the matrix.
        link("USB:capture_1", true, &["FXKit_Rust_Output:input_1"]);
        link("Player:out_1", true, &["FXKit_Rust_Matrix_x:input_1"]);
        link("FXKit_Rust_Matrix_x:input_1", false, &[]);
        link(
            "FXKit_Rust_Matrix_x:output_1",
            true,
            &["FXKit_Rust_Output:input_1"],
        );
        let prefs = Preferences::default();
        let endpoints = endpoints(&ports, &prefs, &config);
        let view = layout(&ports, &endpoints, &config, &prefs, &[], false);
        let id = |label: &str, column: u64| {
            let mut nodes = view["nodes"].as_array().unwrap().iter();
            nodes
                .find(|n| {
                    n["column"] == column
                        && (n["label"] == label || n["ports"][0].as_str() == Some(label))
                })
                .unwrap()["id"]
                .clone()
        };
        let direct = |a: serde_json::Value, b: &str| {
            let mut edges = view["edges"].as_array().unwrap().iter();
            edges
                .find(|e| e[0] == a && e[1] == b)
                .map(|e| e[4].as_bool().unwrap())
        };
        let out = id("USB:playback_1", 4);
        assert_eq!(id(MASTER_LABEL, 3), "master");
        assert_eq!(direct("source-drums".into(), "master"), Some(false));
        assert_eq!(direct("master".into(), out.as_str().unwrap()), Some(false));
        assert_eq!(direct(id("USB:capture_1", 0), "master"), Some(true));
        assert_eq!(direct(id("Player", 0), "master"), Some(true));
        // Nothing skips the Master Out here.
        assert_eq!(direct("source-drums".into(), out.as_str().unwrap()), None);
    }
    #[test]
    fn a_program_that_hears_the_master_cannot_feed_it() {
        let config = config();
        let mut ports = graph();
        let mut port = |name: &str, output: bool| {
            ports.insert(
                name.into(),
                PortInfo {
                    audio: true,
                    output,
                    physical: false,
                    dummy: false,
                    hidden: false,
                    connections: vec![],
                },
            );
        };
        port("Mix:out 1", true);
        let mix = vec!["Mix:in 1".to_owned(), "Mix:in 2".to_owned()];
        let (program, card) = ("Mix:out 1".to_owned(), "USB:capture_1".to_owned());
        assert!(no_return(&ports, [&program], std::slice::from_ref(&mix)).is_err());
        // What a card records is not what it plays.
        let usb = vec!["USB:playback_1".to_owned()];
        assert!(no_return(&ports, [&card], &[usb, mix.clone()]).is_ok());
        let mut prefs = Preferences {
            matrix_routes: vec![crate::paths::MatrixRoute {
                source: program,
                target: format!("{MASTER}:input_1"),
                db: 0.,
            }],
            ..Default::default()
        };
        let select = |on| fx_kit_core::api::Command::Routing {
            ports: mix.clone(),
            role: "output".into(),
            enabled: Some(on),
        };
        assert!(change(&mut prefs, &ports, &config, select(true)).is_err());
        assert!(change(&mut prefs, &ports, &config, select(false)).is_ok());
    }
    #[test]
    fn pipewire_pair_is_selectable_with_canonical_channel_case() {
        let config = config();
        let mut ports = graph();
        let mut prefs = Preferences::default();
        let pair = vec![
            "PipeWire:playback_FL".to_owned(),
            "PipeWire:playback_FR".to_owned(),
        ];
        for name in &pair {
            ports.insert(
                name.clone(),
                PortInfo {
                    audio: true,
                    output: true,
                    physical: false,
                    dummy: false,
                    hidden: false,
                    connections: vec![],
                },
            );
        }
        assert!(inputs(&ports, &prefs, &config).contains(&pair));
        change(
            &mut prefs,
            &ports,
            &config,
            fx_kit_core::api::Command::Routing {
                ports: pair.clone(),
                role: "input".into(),
                enabled: None,
            },
        )
        .unwrap();
        assert_eq!(channel_input(&prefs, &ports, &config, 0), pair);
    }
    fn switch(
        prefs: &mut Preferences,
        ports: &Ports,
        names: &[&str],
        on: bool,
    ) -> anyhow::Result<()> {
        change(
            prefs,
            ports,
            &config(),
            fx_kit_core::api::Command::Routing {
                ports: names.iter().map(|n| n.to_string()).collect(),
                role: "input".into(),
                enabled: Some(on),
            },
        )
    }
    #[test]
    fn every_input_switched_on_has_its_own_pre_and_keeps_it() {
        let config = config();
        let ports = graph();
        let mut prefs = Preferences::default();
        prefs.normalize(config.pre_channels);
        prefs.input_selection_set = true;
        prefs.channels[0].active = false;
        switch(&mut prefs, &ports, &["USB:capture_1"], true).unwrap();
        switch(&mut prefs, &ports, &["USB:capture_2"], true).unwrap();
        assert_eq!(
            channel_inputs(&prefs, &ports, &config)[..2],
            [vec!["USB:capture_1"], vec!["USB:capture_2"]]
        );
        assert_eq!(prefs.selected_channel, 1);
        prefs.channels[0].device = "guitarix".into();
        // Off: the slot keeps its settings and comes back with the input.
        switch(&mut prefs, &ports, &["USB:capture_1"], false).unwrap();
        assert!(channel_inputs(&prefs, &ports, &config)[0].is_empty());
        switch(&mut prefs, &ports, &["USB:capture_1"], true).unwrap();
        assert_eq!(prefs.channels[0].device, "guitarix");
        let endpoints = endpoints(&ports, &prefs, &config);
        let owner = |name: &str| {
            endpoints
                .iter()
                .find(|e| e.role == "input" && e.ports == [name])
                .and_then(|e| e.channel)
        };
        assert_eq!(
            (owner("USB:capture_1"), owner("USB:capture_2")),
            (Some(0), Some(1))
        );
        // A pair cannot be joined while its ports feed two inputs that are on.
        assert!(
            change(
                &mut prefs,
                &ports,
                &config,
                fx_kit_core::api::Command::InputPair {
                    ports: vec!["USB:capture_1".into(), "USB:capture_2".into()],
                    joined: true,
                },
            )
            .is_err()
        );
        // Every slot in use: the limit is reported.
        let mut full = prefs.clone();
        for (i, channel) in full.channels.iter_mut().enumerate() {
            channel.active = true;
            channel.input = vec![format!("Other:capture_{i}")];
        }
        assert!(switch(&mut full, &ports, &["USB:capture_1"], true).is_err());
    }
    #[test]
    fn earlier_single_input_settings_become_channel_one() {
        let mut prefs: Preferences = serde_json::from_value(serde_json::json!({
            "device": "guitarix",
            "direct_input": ["USB:capture_1"],
            "input_selection_set": true
        }))
        .unwrap();
        prefs.normalize(4);
        assert_eq!(prefs.channels.len(), 4);
        assert_eq!(prefs.channels[0].device, "guitarix");
        assert_eq!(prefs.channels[0].input, ["USB:capture_1"]);
        assert!(prefs.channels[0].active);
        assert_eq!(prefs.channels[1], Default::default());
        // The selection moves to an input that is on.
        prefs.selected_channel = 3;
        prefs.normalize(4);
        assert_eq!(prefs.selected_channel, 0);
    }
}
