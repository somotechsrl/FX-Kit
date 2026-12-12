//! Bounded readers for GFX1 preset controller assignments and native MIDI mappings.
use anyhow::{Context, Result, ensure};
use serde::Serialize;
use std::collections::BTreeMap;
#[derive(Debug, Clone, Serialize)]
pub struct Binding {
    pub enabled: bool,
    pub controller: Option<u32>,
}
#[derive(Debug, Clone, Serialize)]
pub struct Preset {
    pub number: u32,
    pub name: String,
    pub effects: Vec<Binding>,
}
#[derive(Debug, Clone)]
struct Record {
    kind: u8,
    controller: u32,
    parameter: u32,
    low: f64,
    high: f64,
}
fn u32_at(data: &[u8], at: usize) -> Result<u32> {
    Ok(u32::from_le_bytes(
        data.get(at..at + 4)
            .context("Preset GFX incompleto")?
            .try_into()?,
    ))
}
fn records(data: &[u8]) -> Result<Vec<Record>> {
    ensure!(
        data.len() >= 9 && data[0] == 2,
        "Parametri GFX non supportati"
    );
    let mut best = None;
    for count in 0..=128.min((data.len() - 9) / 25) {
        let at = data.len() - 4 - count * 25;
        if at < 5 || u32_at(data, at)? as usize != count {
            continue;
        }
        let mut records = vec![];
        let mut valid = true;
        for i in 0..count {
            let at = at + 4 + i * 25;
            let kind = data[at];
            let controller = u32_at(data, at + 1)?;
            let parameter = u32_at(data, at + 5)?;
            let low = f64::from_le_bytes(data[at + 9..at + 17].try_into()?);
            let high = f64::from_le_bytes(data[at + 17..at + 25].try_into()?);
            if kind > 1
                || controller >= 8
                || parameter > 4096
                || !low.is_finite()
                || !high.is_finite()
                || !(0. ..=1.).contains(&low)
                || !(0. ..=1.).contains(&high)
            {
                valid = false;
                break;
            }
            records.push(Record {
                kind,
                controller,
                parameter,
                low,
                high,
            });
        }
        if valid {
            best = Some(records);
        }
    }
    best.context("Assegnazioni GFX non leggibili")
}
fn chain(
    data: &[u8],
    position: &mut usize,
    count: u32,
    depth: u32,
    effects: &mut Vec<(bool, Vec<Record>)>,
) -> Result<()> {
    ensure!(
        count <= 128 && depth <= 16 && effects.len() + count as usize <= 256,
        "Catena GFX non supportata"
    );
    for _ in 0..count {
        let enabled = u32_at(data, *position + 12)?;
        let size = u32_at(data, *position + 32)? as usize;
        ensure!(enabled <= 1, "Stato effetto GFX non valido");
        *position = position.checked_add(36).context("Overflow GFX")?;
        let end = position.checked_add(size).context("Overflow GFX")?;
        let block = data
            .get(*position..end)
            .context("Parametri GFX incompleti")?;
        effects.push((enabled == 1, records(block)?));
        *position = end;
        let branches = u32_at(data, *position)?;
        *position += 4;
        ensure!(branches <= 16, "Troppi rami GFX");
        for _ in 0..branches {
            let count = u32_at(data, *position)?;
            *position += 4;
            chain(data, position, count, depth + 1, effects)?;
        }
    }
    Ok(())
}
pub fn preset(data: &[u8]) -> Result<Preset> {
    ensure!(
        data.len() >= 80
            && data.starts_with(b"GFX1")
            && data[24..28] == *b"4.0\0"
            && u32_at(data, 32)? as usize == data.len() - 40,
        "Preset GFX incompleto o non supportato"
    );
    let name_end = data[44..]
        .iter()
        .position(|v| *v == 0)
        .context("Nome preset GFX incompleto")?
        + 44;
    let description_end = data
        .get(name_end + 1..)
        .context("Descrizione GFX mancante")?
        .iter()
        .position(|v| *v == 0)
        .context("Descrizione GFX incompleta")?
        + name_end
        + 1;
    let name = std::str::from_utf8(&data[44..name_end])?.to_owned();
    let mut position = description_end + 30;
    let count = u32_at(data, position)?;
    position += 4;
    let mut raw = vec![];
    chain(data, &mut position, count, 0, &mut raw)?;
    ensure!(position + 12 == data.len(), "Struttura GFX non supportata");
    let mut uses = BTreeMap::new();
    for (_, records) in &raw {
        for record in records {
            *uses.entry(record.controller).or_insert(0u32) += 1;
        }
    }
    let effects = raw
        .into_iter()
        .map(|(enabled, records)| {
            let available = records
                .into_iter()
                .filter(|r| {
                    r.kind == 1
                        && r.parameter == 0
                        && r.low == 0.
                        && r.high == 1.
                        && uses[&r.controller] == 1
                })
                .map(|r| r.controller)
                .collect::<Vec<_>>();
            Binding {
                enabled,
                controller: if available.len() == 1 {
                    Some(available[0])
                } else {
                    None
                },
            }
        })
        .collect();
    Ok(Preset {
        number: u32_at(data, 28)?
            .checked_add(1)
            .context("Indice GFX non valido")?,
        name,
        effects,
    })
}
pub fn midi_bindings(data: &[u8]) -> Result<BTreeMap<u32, (u8, u8)>> {
    use quick_xml::{Reader, events::Event};
    let mut reader = Reader::from_reader(data);
    let mut controls = BTreeMap::new();
    loop {
        match reader.read_event()? {
            Event::Empty(e) | Event::Start(e) if e.name().as_ref() == b"mapping" => {
                let attributes = e
                    .attributes()
                    .map(|a| {
                        let a = a?;
                        Ok((
                            String::from_utf8(a.key.as_ref().to_vec())?,
                            a.unescape_value()?.into_owned(),
                        ))
                    })
                    .collect::<Result<BTreeMap<_, _>>>()?;
                let hex = |key: &str| {
                    attributes
                        .get(key)
                        .and_then(|v| u32::from_str_radix(v.trim_start_matches("0x"), 16).ok())
                };
                if let (Some(id), Some(value)) = (
                    hex("cmdId")
                        .and_then(|v| v.checked_sub(0x1f))
                        .filter(|v| *v < 8),
                    hex("ctrl"),
                ) {
                    let channel = (value >> 16) & 255;
                    if value >> 24 == 0x21 && (1..=16).contains(&channel) {
                        controls.insert(id, (((value >> 8) & 127) as u8, (channel - 1) as u8));
                    }
                }
            }
            Event::Eof => break,
            _ => {}
        }
    }
    let mut counts = BTreeMap::new();
    for address in controls.values() {
        *counts.entry(*address).or_insert(0u32) += 1;
    }
    controls.retain(|_, address| counts[address] == 1);
    Ok(controls)
}

/// Configure only the private vendor profile, retaining preset and unrelated settings.
pub fn configure_audio(xml: &[u8], identifier: &str, name: &str) -> Result<Vec<u8>> {
    use quick_xml::{
        Reader, Writer,
        events::{BytesEnd, BytesStart, Event},
    };
    let mut reader = Reader::from_reader(xml);
    let mut writer = Writer::new(Vec::new());
    let mut skip = 0usize;
    loop {
        let event = reader.read_event()?;
        if matches!(event, Event::Eof) {
            break;
        }
        if skip > 0 {
            match event {
                Event::Start(_) => skip += 1,
                Event::End(_) => {
                    skip -= 1;
                    if skip == 0 {
                        writer.write_event(Event::End(BytesEnd::new("DEVICESETUP")))?;
                    }
                }
                _ => {}
            }
            continue;
        }
        match event {
            Event::Start(ref e) | Event::Empty(ref e) if e.name().as_ref() == b"DEVICESETUP" => {
                let mut node = BytesStart::new("DEVICESETUP");
                for attribute in e.attributes() {
                    let attribute = attribute?;
                    if ![
                        b"deviceType".as_slice(),
                        b"audioInputDeviceName",
                        b"audioOutputDeviceName",
                    ]
                    .contains(&attribute.key.as_ref())
                    {
                        node.push_attribute(attribute);
                    }
                }
                for (k, v) in [
                    ("deviceType", "JACK"),
                    ("audioInputDeviceName", "system"),
                    ("audioOutputDeviceName", "system"),
                ] {
                    node.push_attribute((k, v));
                }
                writer.write_event(Event::Start(node))?;
                let mut midi = BytesStart::new("MIDIINPUT");
                midi.push_attribute(("name", name));
                midi.push_attribute(("identifier", identifier));
                writer.write_event(Event::Empty(midi))?;
                if matches!(event, Event::Start(_)) {
                    skip = 1;
                } else {
                    writer.write_event(Event::End(BytesEnd::new("DEVICESETUP")))?;
                }
            }
            Event::Start(ref e) | Event::Empty(ref e) if e.name().as_ref() == b"VALUE" => {
                let attributes = e.attributes().collect::<std::result::Result<Vec<_>, _>>()?;
                let key = attributes
                    .iter()
                    .find(|a| a.key.as_ref() == b"name")
                    .map(|a| a.unescape_value())
                    .transpose()?
                    .map(|v| v.into_owned());
                let value = match key.as_deref() {
                    Some("gfx.check.updates.on.startup" | "release.audio.in.background") => {
                        Some("0")
                    }
                    Some(
                        "gfx.midi.assign.effects_chain" | "gfx.midi.assign.presets_navigation",
                    ) => Some("1"),
                    _ => None,
                };
                if let Some(value) = value {
                    let mut node = BytesStart::new("VALUE");
                    for attribute in attributes {
                        if attribute.key.as_ref() != b"val" {
                            node.push_attribute(attribute);
                        }
                    }
                    node.push_attribute(("val", value));
                    writer.write_event(if matches!(event, Event::Start(_)) {
                        Event::Start(node)
                    } else {
                        Event::Empty(node)
                    })?;
                } else {
                    writer.write_event(event)?;
                }
            }
            _ => writer.write_event(event)?,
        }
    }
    ensure!(skip == 0, "Configurazione GFX incompleta");
    Ok(writer.into_inner())
}
