//! The whole JACK graph in tidy columns, sources on the left and
//! destinations on the right, for the read-only Graph view of Routings.
use crate::{
    jack_audio::Ports,
    paths::{FullConfig, Preferences},
    routing,
    routing_labels::{client_label, split_port},
};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

const WIDTH: f64 = 204.;
const HEAD: f64 = 24.;
const ROW: f64 = 17.;
const GAP_X: f64 = 72.;
const GAP_Y: f64 = 16.;
const MARGIN: f64 = 14.;
/// Distance between the wires of one bundle.
const LANE: f64 = 7.;

/// An input of FX-Kit: its short name (the user's, else the number on the
/// card), its effect and the full name.
#[derive(Clone, Default)]
pub struct Channel {
    pub id: String,
    pub effect: String,
    pub title: String,
}
impl Channel {
    fn effect_label(&self) -> String {
        format!("Effetto {} · {}", self.id, self.effect)
    }
}
struct Node {
    client: String,
    label: String,
    title: String,
    own: bool,
    inputs: Vec<String>,
    outputs: Vec<String>,
}
impl Node {
    fn height(&self) -> f64 {
        HEAD + ROW * self.inputs.len().max(self.outputs.len()) as f64 + 6.
    }
}
/// A box, or the passage of a bundle of wires through a column.
#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
enum Item {
    Node(usize),
    Pass(usize, usize, usize),
}
/// Source port, target port, audio (or MIDI).
type Wire<'a> = (&'a str, &'a str, bool);
/// The gain stages of the matrix: their connection is drawn as one wire.
fn hidden(client: &str) -> bool {
    client.starts_with("FXKit_Rust_Matrix_")
}
/// The ports with the volume of each output drawn as the wire that crosses it.
/// Without its program or card a volume leads nowhere, and disappears.
fn without_output_volumes(raw: &Ports) -> Ports {
    let stage = |name: &str| name.starts_with("FXKit_Rust_Destination_");
    let mut ports = raw.clone();
    ports.retain(|name, _| !stage(name));
    for port in ports.values_mut() {
        port.connections.retain(|name| !stage(name));
    }
    for (input, port) in raw.iter().filter(|(n, p)| stage(n) && !p.output) {
        let Some(output) = raw.get(&input.replace(":input_", ":output_")) else {
            continue;
        };
        for source in &port.connections {
            for target in &output.connections {
                if let Some(p) = ports.get_mut(source) {
                    p.connections.push(target.clone());
                }
                if let Some(p) = ports.get_mut(target) {
                    p.connections.push(source.clone());
                }
            }
        }
    }
    ports
}
/// The FX-Kit input a client belongs to, from the number in its name.
fn channel<'a>(client: &str, prefix: &str, channels: &'a [Channel]) -> Option<&'a Channel> {
    let number = client.strip_prefix(prefix)?.split('_').next()?;
    channels.get(number.parse::<usize>().ok()?.checked_sub(1)?)
}
/// Label and full name of the clients FX-Kit opens itself.
fn own_label(client: &str, config: &FullConfig, channels: &[Channel]) -> Option<(String, String)> {
    if let Some(c) = channel(client, "FXKit_Rust_Channel_", channels) {
        return Some((format!("Volume {}", c.id), c.title.clone()));
    }
    if let Some(c) = channel(client, "FXKit_Rust_Pre_", channels) {
        return Some((c.effect_label(), c.title.clone()));
    }
    Some((plain_label(client, config)?, String::new()))
}
fn plain_label(client: &str, config: &FullConfig) -> Option<String> {
    if client == "TLZoom_Drums" {
        return Some("Batteria".into());
    }
    if let Some(n) = (1..=config.loops.instances)
        .find(|n| config.loops.instance(*n).is_ok_and(|s| s.client == client))
    {
        return Some(format!("Loop {n}"));
    }
    let name = client.strip_prefix("FXKit_Rust_")?;
    for prefix in ["Rack_", "PostFx_"] {
        if let Some(rest) = name.strip_prefix(prefix) {
            let source = rest.split('_').next().unwrap_or(rest);
            let volume = if prefix == "PostFx_" { "Volume " } else { "" };
            return Some(match source {
                "drums" => format!("{volume}Post FX · Batteria"),
                source => format!("{volume}Post FX · Loop {source}"),
            });
        }
    }
    Some(match name {
        "Output" => "Mix".into(),
        n => n.replace('_', " "),
    })
}
/// The box of a port: client, direction when the client only faces outwards
/// (cards, MIDI devices: their inputs and outputs are not one flow), port.
fn place(name: &str, output: bool, physical: bool) -> (String, u8, String) {
    let (client, port) = split_port(name);
    let direction = if output { 1 } else { 2 };
    if client == "a2j"
        && let Some((device, port)) = port.split_once("): ")
        && let Some((device, _)) = device.rsplit_once(" (")
    {
        return (format!("a2j:{device}"), direction, port.to_owned());
    }
    let outwards = physical || ["system", "PipeWire"].contains(&client);
    (
        client.to_owned(),
        if outwards { direction } else { 0 },
        port.to_owned(),
    )
}
/// The volume stages drawn inside the box of their effect, by client: only
/// where the two are wired to each other alone, on every channel. Any other
/// wiring keeps the two boxes, so that the graph shows it.
fn merged_stages(ports: &Ports, config: &FullConfig) -> BTreeMap<String, String> {
    let mut inputs: BTreeMap<&str, Vec<&Vec<String>>> = BTreeMap::new();
    let mut outputs: BTreeMap<&str, Vec<&Vec<String>>> = BTreeMap::new();
    for (name, port) in ports.iter().filter(|(_, p)| p.audio) {
        let side = if port.output {
            &mut outputs
        } else {
            &mut inputs
        };
        side.entry(split_port(name).0)
            .or_default()
            .push(&port.connections);
    }
    let only = |side: &[&Vec<String>], client: &str| {
        side.iter()
            .all(|to| !to.is_empty() && to.iter().all(|n| split_port(n).0 == client))
    };
    let stages = inputs.iter().filter(|(client, _)| {
        client.starts_with("FXKit_Rust_Channel_") || client.starts_with("FXKit_Rust_PostFx_")
    });
    stages
        .filter_map(|(stage, from)| {
            let source = from.first()?.first()?;
            let effect = split_port(source).0;
            let alone = routing::internal(source, config)
                && only(from, effect)
                && only(outputs.get(effect)?, stage);
            alone.then(|| (stage.to_string(), effect.to_owned()))
        })
        .collect()
}
/// Centres as near as possible to the wanted ones, in order, without
/// overlaps: boxes that would touch move together, the others stay put.
fn spread(wanted: &[f64], heights: &[f64]) -> Vec<f64> {
    // Each centre minus the room taken by the boxes before it only has to
    // grow: groups breaking this take their mean.
    let mut offset = 0.;
    let mut offsets = Vec::with_capacity(wanted.len());
    let mut groups: Vec<(f64, usize)> = vec![];
    for (i, want) in wanted.iter().enumerate() {
        if i > 0 {
            offset += (heights[i - 1] + heights[i]) / 2. + GAP_Y;
        }
        offsets.push(offset);
        let mut group = (want - offset, 1);
        while let Some(&(sum, count)) = groups.last()
            && sum / count as f64 > group.0 / group.1 as f64
        {
            groups.pop();
            group = (group.0 + sum, group.1 + count);
        }
        groups.push(group);
    }
    groups
        .into_iter()
        .flat_map(|(sum, count)| std::iter::repeat_n(sum / count as f64, count))
        .zip(offsets)
        .map(|(center, offset)| center + offset)
        .collect()
}
fn mean(values: impl Iterator<Item = f64>) -> Option<f64> {
    let (sum, count) = values.fold((0., 0), |(s, n), v| (s + v, n + 1));
    (count > 0).then(|| sum / count as f64)
}
fn curve(from: (f64, f64), to: (f64, f64)) -> String {
    let middle = (from.0 + to.0) / 2.;
    format!(
        "C{middle:.1} {:.1} {middle:.1} {:.1} {:.1} {:.1}",
        from.1, to.1, to.0, to.1
    )
}
/// Marks the links closing a cycle, so that the columns can be numbered.
fn visit(
    node: usize,
    next: &[BTreeSet<usize>],
    state: &mut [u8],
    back: &mut BTreeSet<(usize, usize)>,
) {
    state[node] = 1;
    for &target in &next[node] {
        match state[target] {
            0 => visit(target, next, state, back),
            1 => {
                back.insert((node, target));
            }
            _ => {}
        }
    }
    state[node] = 2;
}
pub fn graph(
    ports: &Ports,
    volumes: &[Value],
    config: &FullConfig,
    prefs: &Preferences,
    channels: &[Channel],
) -> Value {
    let ports = &without_output_volumes(ports);
    let mut nodes: Vec<Node> = vec![];
    let mut index = BTreeMap::new();
    let mut owner = BTreeMap::new();
    let stages = merged_stages(ports, config);
    let effects = stages.values().map(String::as_str).collect::<BTreeSet<_>>();
    // The ports the matrix leaves out (the card JACK runs on): their box
    // appears only with a wire, so that no connection goes unseen.
    let wired = ports
        .iter()
        .filter(|(_, p)| p.hidden && !p.connections.is_empty())
        .map(|(name, p)| (split_port(name).0, p.output))
        .collect::<BTreeSet<_>>();
    for (name, port) in ports {
        let client = split_port(name).0;
        // MIDI ports only when used: the desktop lists dozens of idle ones.
        if hidden(client)
            || (port.hidden && !wired.contains(&(client, port.output)))
            || (!port.audio && port.connections.is_empty())
        {
            continue;
        }
        let (mut client, direction, _) = place(name, port.output, port.physical);
        // One box: the inputs of the effect and the outputs of its volume.
        if let Some(effect) = stages.get(&client) {
            if !port.output {
                continue;
            }
            client = effect.clone();
        } else if port.output && port.audio && effects.contains(client.as_str()) {
            continue;
        }
        let node = *index.entry((client.clone(), direction)).or_insert_with(|| {
            let own = routing::internal(name, config) || effects.contains(client.as_str());
            let (label, title) = own_label(&client, config, channels)
                .filter(|_| own)
                .or_else(|| {
                    // The first input's effect keeps its program's name: the
                    // volume it feeds tells the input.
                    let c = ports
                        .iter()
                        .filter(|(n, p)| own && p.output && split_port(n).0 == client)
                        .flat_map(|(_, p)| &p.connections)
                        .find_map(|to| {
                            channel(split_port(to).0, "FXKit_Rust_Channel_", channels)
                        })?;
                    Some((c.effect_label(), c.title.clone()))
                })
                .unwrap_or_else(|| {
                    let device = client.strip_prefix("a2j:").map(str::to_owned);
                    let shown = client.strip_prefix("FXKit_").unwrap_or(&client);
                    let label = device.unwrap_or_else(|| client_label(shown, prefs));
                    (label, String::new())
                });
            nodes.push(Node {
                client,
                label,
                title,
                own,
                inputs: vec![],
                outputs: vec![],
            });
            nodes.len() - 1
        });
        owner.insert(name.as_str(), node);
        if port.output {
            nodes[node].outputs.push(name.clone());
        } else {
            nodes[node].inputs.push(name.clone());
        }
    }
    // Wires grouped by the two boxes they join.
    let mut bundles: BTreeMap<(usize, usize), Vec<Wire>> = BTreeMap::new();
    for (source, port) in ports.iter().filter(|(_, p)| p.output) {
        for target in &port.connections {
            if let (Some(&a), Some(&b)) = (owner.get(source.as_str()), owner.get(target.as_str())) {
                bundles
                    .entry((a, b))
                    .or_default()
                    .push((source, target, port.audio));
            }
        }
    }
    let mut next = vec![BTreeSet::new(); nodes.len()];
    for &(a, b) in bundles.keys() {
        next[a].insert(b);
    }
    let mut back = BTreeSet::new();
    let mut state = vec![0; nodes.len()];
    let entered = bundles.keys().map(|(_, b)| *b).collect::<BTreeSet<_>>();
    let (inner, first): (Vec<_>, Vec<_>) = (0..nodes.len()).partition(|n| entered.contains(n));
    for node in first.into_iter().chain(inner) {
        if state[node] == 0 {
            visit(node, &next, &mut state, &mut back);
        }
    }
    let forward = bundles
        .keys()
        .copied()
        .filter(|link| !back.contains(link))
        .collect::<Vec<_>>();
    let mut column = vec![0usize; nodes.len()];
    // Longest path: without cycles it settles in at most one pass per box.
    for _ in 0..nodes.len() {
        let mut changed = false;
        for &(a, b) in &forward {
            if column[b] <= column[a] {
                column[b] = column[a] + 1;
                changed = true;
            }
        }
        if !changed {
            break;
        }
    }
    let last = column.iter().copied().max().unwrap_or(0).max(1);
    for (i, node) in nodes.iter().enumerate() {
        // What only receives is a destination, connected or not.
        if node.outputs.is_empty() && next[i].is_empty() {
            column[i] = last;
        }
    }
    let mut columns: Vec<Vec<Item>> = vec![vec![]; last + 1];
    for (i, c) in column.iter().enumerate() {
        columns[*c].push(Item::Node(i));
    }
    let mut left: BTreeMap<Item, Vec<Item>> = BTreeMap::new();
    let mut right: BTreeMap<Item, Vec<Item>> = BTreeMap::new();
    for &(a, b) in &forward {
        let mut previous = Item::Node(a);
        for (c, items) in columns
            .iter_mut()
            .enumerate()
            .take(column[b])
            .skip(column[a] + 1)
        {
            let pass = Item::Pass(a, b, c);
            items.push(pass);
            right.entry(previous).or_default().push(pass);
            left.entry(pass).or_default().push(previous);
            previous = pass;
        }
        right.entry(previous).or_default().push(Item::Node(b));
        left.entry(Item::Node(b)).or_default().push(previous);
    }
    let height = |item: &Item| match *item {
        Item::Node(i) => nodes[i].height(),
        Item::Pass(a, b, _) => LANE * (bundles[&(a, b)].len() - 1) as f64,
    };
    let mut center: BTreeMap<Item, f64> = BTreeMap::new();
    for items in &columns {
        let heights = items.iter().map(height).collect::<Vec<_>>();
        for (item, y) in items.iter().zip(spread(&vec![0.; items.len()], &heights)) {
            center.insert(*item, y);
        }
    }
    // Every box moves towards its neighbours, alternately from the left and
    // from the right; the last sweeps keep the order and only straighten.
    for sweep in 0..24 {
        let rightwards = sweep % 2 == 0;
        for step in 0..columns.len() {
            let c = if rightwards { step } else { last - step };
            let near = if rightwards { &left } else { &right };
            let mut wanted = columns[c]
                .iter()
                .map(|item| {
                    let side = near.get(item).into_iter().flatten();
                    let near = mean(side.map(|n| center[n])).unwrap_or(center[item]);
                    // A slight pull to the middle keeps the drawing compact.
                    (near * 0.94, *item)
                })
                .collect::<Vec<_>>();
            if sweep < 18 {
                wanted.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)));
            }
            let heights = wanted.iter().map(|(_, i)| height(i)).collect::<Vec<_>>();
            let targets = wanted.iter().map(|(y, _)| *y).collect::<Vec<_>>();
            for ((_, item), y) in wanted.iter().zip(spread(&targets, &heights)) {
                center.insert(*item, y);
            }
            columns[c] = wanted.into_iter().map(|(_, item)| item).collect();
        }
    }
    let top = center
        .iter()
        .map(|(item, y)| y - height(item) / 2.)
        .fold(f64::INFINITY, f64::min);
    let shift = if top.is_finite() { MARGIN - top } else { 0. };
    center.values_mut().for_each(|y| *y += shift);
    let mut bottom = center
        .iter()
        .map(|(item, y)| y + height(item) / 2.)
        .fold(MARGIN, f64::max);
    let x = |c: usize| MARGIN + c as f64 * (WIDTH + GAP_X);
    let port_y = |node: usize, name: &str, output: bool| {
        let list = if output {
            &nodes[node].outputs
        } else {
            &nodes[node].inputs
        };
        let row = list.iter().position(|n| n == name).unwrap_or(0) as f64;
        center[&Item::Node(node)] - nodes[node].height() / 2. + HEAD + ROW * (row + 0.5)
    };
    let gains = volumes
        .iter()
        .filter_map(|v| Some((v["pair"].to_string(), v["db"].as_f64()?)))
        .collect::<BTreeMap<_, _>>();
    // The volume of an output, on the wire that reaches it.
    let output_db = |target: &str| {
        let levels = prefs.output_levels.iter();
        let pairs = levels.filter_map(|l| serde_json::from_value(l["ports"].clone()).ok());
        pairs
            .filter(|pair: &Vec<String>| pair.iter().any(|n| n == target))
            .map(|pair| crate::outputs::db(prefs, &pair))
            .find(|db| *db != 0.)
    };
    let mut wires = vec![];
    for (&(a, b), list) in &bundles {
        for (lane, (source, target, audio)) in list.iter().enumerate() {
            let (sx, sy) = (x(column[a]) + WIDTH, port_y(a, source, true));
            let (tx, ty) = (x(column[b]), port_y(b, target, false));
            let mut d = format!("M{sx:.1} {sy:.1}");
            let mut at = (sx, sy);
            if back.contains(&(a, b)) {
                // A cycle returns to the left below every box.
                bottom += LANE;
                let y = bottom + GAP_Y;
                d += &format!(
                    "h12V{y:.1}H{:.1}V{ty:.1}H{tx:.1}",
                    tx - 12. - lane as f64 * 3.
                );
            } else {
                for c in column[a] + 1..column[b] {
                    let pass = Item::Pass(a, b, c);
                    let y = center[&pass] - height(&pass) / 2. + LANE * lane as f64;
                    d += &curve(at, (x(c), y));
                    at = (x(c) + WIDTH, y);
                    d += &format!("H{:.1}", at.0);
                }
                d += &curve(at, (tx, ty));
            }
            let direct = !nodes[a].own && !nodes[b].own;
            wires.push(json!({
                "from": a, "to": b, "source": source, "target": target, "d": d,
                "kind": if !audio { "midi" } else if direct { "direct" } else { "audio" },
                "db": if nodes[a].client == "FXKit_Rust_Output" { output_db(target) }
                    else { gains.get(&json!([source, target]).to_string()).copied() },
            }));
        }
    }
    let boxes = nodes
        .iter()
        .enumerate()
        .map(|(i, node)| {
            let rows = |list: &[String], output: bool| {
                list.iter()
                    .map(|name| {
                        let port = &ports[name];
                        json!({
                            "name": name,
                            "label": place(name, output, port.physical).2.trim_start_matches("common_"),
                            "midi": !port.audio,
                        })
                    })
                    .collect::<Vec<_>>()
            };
            json!({
                "id": i, "client": node.client, "label": node.label, "title": node.title, "own": node.own,
                "x": x(column[i]), "y": center[&Item::Node(i)] - node.height() / 2.,
                "width": WIDTH, "height": node.height(), "head": HEAD, "row": ROW,
                "inputs": rows(&node.inputs, false), "outputs": rows(&node.outputs, true),
            })
        })
        .collect::<Vec<_>>();
    json!({
        "width": x(last) + WIDTH + MARGIN,
        "height": bottom + if back.is_empty() { MARGIN } else { GAP_Y + MARGIN },
        "nodes": boxes,
        "wires": wires,
    })
}
#[cfg(test)]
mod tests {
    use super::*;
    use crate::jack_audio::PortInfo;
    fn ports(links: &[(&str, &str)], idle: &[(&str, bool)]) -> Ports {
        let mut ports = Ports::new();
        let mut port = |name: &str, output: bool, to: Option<&str>| {
            let port = ports.entry(name.to_owned()).or_insert(PortInfo {
                audio: !name.starts_with("a2j"),
                output,
                physical: name.starts_with("system"),
                dummy: false,
                hidden: name.starts_with("system"),
                connections: vec![],
            });
            port.connections.extend(to.map(str::to_owned));
        };
        for (source, target) in links {
            port(source, true, Some(target));
            port(target, false, Some(source));
        }
        for (name, output) in idle {
            port(name, *output, None);
        }
        ports
    }
    fn view(ports: &Ports, volumes: &[Value]) -> Value {
        let config: FullConfig =
            serde_json::from_str(include_str!("../../../apps/tlzoom-kit/config/kit.json")).unwrap();
        let channels = ["2", "3"].map(|id| Channel {
            id: id.into(),
            effect: "GFX".into(),
            title: format!("Card · {id}"),
        });
        graph(ports, volumes, &config, &Preferences::default(), &channels)
    }
    fn node<'a>(view: &'a Value, client: &str) -> &'a Value {
        view["nodes"]
            .as_array()
            .unwrap()
            .iter()
            .find(|n| n["client"] == client)
            .unwrap()
    }
    #[test]
    fn wires_run_rightwards_and_boxes_never_overlap() {
        let ports = ports(
            &[
                ("Card_in:capture_1", "FXKit_Rust_Pre_1_gfx:in_1"),
                ("FXKit_Rust_Pre_1_gfx:out_1", "FXKit_Rust_Channel_1:input_1"),
                ("FXKit_Rust_Channel_1:output_1", "TLZoom_Looper:common_in_1"),
                ("FXKit_Rust_Channel_1:output_1", "FXKit_Rust_Output:input_1"),
                ("TLZoom_Looper:common_out_1", "FXKit_Rust_Output:input_1"),
                ("FXKit_Rust_Output:output_1", "Hdmi_out:playback_1"),
                ("PC:capture_1", "Hdmi_out:playback_1"),
                ("system:capture_1", "PC_rec:playback_1"),
                ("PC:capture_1", "system:playback_1"),
            ],
            &[("VLC:out_1", true), ("a2j:Pad (capture): Pad MIDI 1", true)],
        );
        let volume = json!({"pair":["PC:capture_1","Hdmi_out:playback_1"],"db":-15.0});
        let view = view(&ports, &[volume]);
        let nodes = view["nodes"].as_array().unwrap();
        let number = |v: &Value| v.as_f64().unwrap();
        for wire in view["wires"].as_array().unwrap() {
            let from = &nodes[wire["from"].as_u64().unwrap() as usize];
            let to = &nodes[wire["to"].as_u64().unwrap() as usize];
            assert!(number(&from["x"]) < number(&to["x"]), "{wire}");
        }
        for (i, a) in nodes.iter().enumerate() {
            assert!(number(&a["y"]) >= 0.);
            assert!(number(&a["y"]) + number(&a["height"]) <= number(&view["height"]));
            for b in nodes[i + 1..].iter().filter(|b| b["x"] == a["x"]) {
                let (ay, by) = (number(&a["y"]), number(&b["y"]));
                assert!(ay + number(&a["height"]) <= by || by + number(&b["height"]) <= ay);
            }
        }
        assert_eq!(
            node(&view, "FXKit_Rust_Pre_1_gfx")["label"],
            "Effetto 2 · GFX"
        );
        assert_eq!(node(&view, "TLZoom_Looper")["label"], "Loop 1");
        // The card JACK runs on: its inputs and outputs are two boxes.
        assert_eq!(nodes.iter().filter(|n| n["client"] == "system").count(), 2);
        // Idle MIDI ports are left out, idle programs are not.
        assert!(nodes.iter().any(|n| n["client"] == "VLC"));
        assert!(!nodes.iter().any(|n| n["client"] == "a2j:Pad"));
        let wires = view["wires"].as_array().unwrap();
        let direct = wires.iter().find(|w| w["db"] == -15.0).unwrap();
        assert_eq!(direct["kind"], "direct");
    }
    #[test]
    fn the_card_of_jack_appears_only_with_a_wire() {
        let idle = [
            ("system:capture_1", true),
            ("system:playback_1", false),
            ("system:playback_2", false),
        ];
        let boxes = |links: &[(&str, &str)]| {
            let view = view(&ports(links, &idle), &[]);
            let nodes = view["nodes"].as_array().unwrap().clone();
            let card = nodes.into_iter().filter(|n| n["client"] == "system");
            card.collect::<Vec<_>>()
        };
        assert!(boxes(&[("PC:capture_1", "Hdmi_out:playback_1")]).is_empty());
        let used = boxes(&[("PC:capture_1", "system:playback_1")]);
        assert_eq!(used.len(), 1);
        assert_eq!(used[0]["inputs"].as_array().unwrap().len(), 2);
    }
    #[test]
    fn output_volumes_are_the_wire_to_their_output() {
        let links = [
            (
                "FXKit_Rust_Output:output_1",
                "FXKit_Rust_Destination_a:input_1",
            ),
            (
                "FXKit_Rust_Output:output_1",
                "FXKit_Rust_Destination_b:input_1",
            ),
            ("FXKit_Rust_Destination_a:output_1", "Hdmi_out:playback_1"),
        ];
        let config: FullConfig =
            serde_json::from_str(include_str!("../../../apps/tlzoom-kit/config/kit.json")).unwrap();
        let prefs = Preferences {
            output_levels: vec![json!({"ports": ["Hdmi_out:playback_1"], "db": -24.5})],
            ..Default::default()
        };
        // The second output has its program closed: nothing to draw.
        let view = graph(&ports(&links, &[]), &[], &config, &prefs, &[]);
        assert_eq!(view["nodes"].as_array().unwrap().len(), 2);
        let wires = view["wires"].as_array().unwrap();
        assert_eq!(wires.len(), 1);
        assert_eq!(wires[0]["source"], "FXKit_Rust_Output:output_1");
        assert_eq!(wires[0]["target"], "Hdmi_out:playback_1");
        assert_eq!(wires[0]["kind"], "audio");
        assert_eq!(wires[0]["db"], -24.5);
    }
    #[test]
    fn an_effect_and_its_own_volume_share_one_box() {
        let mut links = vec![
            ("FXKit_Carla_GFX:audio-out1", "FXKit_Rust_Channel_1:input_1"),
            ("FXKit_Rust_Channel_1:output_1", "TLZoom_Looper:common_in_1"),
            (
                "FXKit_Rust_Pre_2_gfx:audio-out1",
                "FXKit_Rust_Channel_2:input_1",
            ),
            ("FXKit_Rust_Channel_2:output_1", "TLZoom_Looper:common_in_1"),
            (
                "TLZoom_Looper:common_out_1",
                "FXKit_Rust_Rack_1_gfx:audio-in1",
            ),
            (
                "FXKit_Rust_Rack_1_gfx:audio-out1",
                "FXKit_Rust_PostFx_1:input_1",
            ),
            ("FXKit_Rust_PostFx_1:output_1", "FXKit_Rust_Output:input_1"),
        ];
        let shown = |view: &Value, client: &str| {
            let nodes = view["nodes"].as_array().unwrap();
            nodes.iter().any(|n| n["client"] == client)
        };
        let joined = view(&ports(&links, &[]), &[]);
        assert_eq!(node(&joined, "FXKit_Carla_GFX")["label"], "Effetto 2 · GFX");
        assert_eq!(node(&joined, "FXKit_Carla_GFX")["title"], "Card · 2");
        assert_eq!(
            node(&joined, "FXKit_Rust_Pre_2_gfx")["label"],
            "Effetto 3 · GFX"
        );
        let rack = node(&joined, "FXKit_Rust_Rack_1_gfx");
        assert_eq!(rack["label"], "Post FX · Loop 1");
        assert_eq!(rack["outputs"][0]["name"], "FXKit_Rust_PostFx_1:output_1");
        for stage in ["FXKit_Rust_Channel_1", "FXKit_Rust_PostFx_1"] {
            assert!(!shown(&joined, stage));
        }
        assert_eq!(joined["wires"].as_array().unwrap().len(), 4);
        // The effect also goes elsewhere: both boxes, with their own names.
        links.push(("FXKit_Rust_Rack_1_gfx:audio-out1", "Other:in_1"));
        let split = view(
            &ports(&links, &[("FXKit_Rust_Channel_2:input_2", false)]),
            &[],
        );
        assert_eq!(
            node(&split, "FXKit_Rust_PostFx_1")["label"],
            "Volume Post FX · Loop 1"
        );
        assert_eq!(node(&split, "FXKit_Rust_Channel_2")["label"], "Volume 3");
        assert!(!shown(&split, "FXKit_Rust_Channel_1"));
    }
    #[test]
    fn matrix_stages_are_hidden_and_cycles_still_laid_out() {
        let ports = ports(
            &[
                ("A:out_1", "B:in_1"),
                ("B:out_1", "A:in_1"),
                ("A:out_1", "FXKit_Rust_Matrix_x:input_1"),
                ("FXKit_Rust_Matrix_x:output_1", "C:in_1"),
            ],
            &[],
        );
        let view = view(&ports, &[]);
        assert_eq!(view["nodes"].as_array().unwrap().len(), 3);
        assert_eq!(view["wires"].as_array().unwrap().len(), 2);
        let empty = super::tests::view(&Ports::new(), &[]);
        assert_eq!(empty["nodes"], json!([]));
    }
}
