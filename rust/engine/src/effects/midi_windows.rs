//! WinMM supplies the transport for the shared pedal and hardware protocols.
use anyhow::{Context, Result, ensure};
use crossbeam_channel::{Receiver, Sender};
use fx_kit_core::midi::MidiFrames;
use midir::{Ignore, MidiInput, MidiInputConnection, MidiOutput, MidiOutputConnection};
use std::collections::BTreeMap;

#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub struct Addr {
    input: usize,
    output: Option<usize>,
}

pub struct Midi {
    name: String,
    inputs: BTreeMap<Addr, MidiInputConnection<()>>,
    outputs: BTreeMap<Addr, MidiOutputConnection>,
    send: Sender<(Addr, Vec<u8>)>,
    receive: Receiver<(Addr, Vec<u8>)>,
    frames: BTreeMap<Addr, MidiFrames>,
}

impl Midi {
    pub fn new(name: &str) -> Result<Self> {
        MidiInput::new(name)?;
        let (send, receive) = crossbeam_channel::bounded(256);
        Ok(Self {
            name: name.into(),
            inputs: BTreeMap::new(),
            outputs: BTreeMap::new(),
            send,
            receive,
            frames: BTreeMap::new(),
        })
    }

    pub fn devices(&self, names: &[String]) -> Vec<Addr> {
        self.sources(names, false)
            .into_iter()
            .filter(|address| address.output.is_some())
            .collect()
    }

    pub fn sources(&self, names: &[String], _: bool) -> Vec<Addr> {
        let Ok(input) = MidiInput::new(&self.name) else {
            return vec![];
        };
        let output = MidiOutput::new(&self.name).ok();
        let outputs = output.as_ref().map_or_else(Vec::new, |midi| midi.ports());
        input
            .ports()
            .iter()
            .enumerate()
            .filter_map(|(index, port)| {
                let name = input.port_name(port).ok()?;
                if !names.iter().any(|label| name.eq_ignore_ascii_case(label)) {
                    return None;
                }
                let output = output.as_ref().and_then(|midi| {
                    outputs.iter().position(|port| {
                        midi.port_name(port)
                            .is_ok_and(|candidate| name.eq_ignore_ascii_case(&candidate))
                    })
                });
                Some(Addr {
                    input: index,
                    output,
                })
            })
            .collect()
    }

    /// Names of the MIDI devices that can be read, for the pedal selector.
    pub fn input_names(&self, _: bool) -> Vec<String> {
        let Ok(input) = MidiInput::new(&self.name) else {
            return vec![];
        };
        let mut names: Vec<String> = input
            .ports()
            .iter()
            .filter_map(|port| input.port_name(port).ok())
            .collect();
        names.sort();
        names.dedup();
        names
    }

    pub fn clients_present(&self, names: &[String]) -> bool {
        !names.is_empty() && !self.sources(names, true).is_empty()
    }

    pub fn subscribed(&self, source: Addr) -> bool {
        self.inputs.contains_key(&source)
    }

    pub fn subscribe(&mut self, source: Addr) -> Result<()> {
        if self.inputs.contains_key(&source) {
            return Ok(());
        }
        let mut midi = MidiInput::new(&self.name)?;
        midi.ignore(Ignore::None);
        let port = midi
            .ports()
            .into_iter()
            .nth(source.input)
            .context("Ingresso MIDI non disponibile")?;
        let send = self.send.clone();
        let connection = midi
            .connect(
                &port,
                &self.name,
                move |_, data, ()| {
                    let _ = send.try_send((source, data.to_vec()));
                },
                (),
            )
            .map_err(|error| anyhow::anyhow!("{error}"))?;
        self.inputs.insert(source, connection);
        Ok(())
    }

    pub fn retain_sources(&mut self, sources: &[Addr]) {
        self.inputs.retain(|source, _| sources.contains(source));
        self.outputs.retain(|source, _| sources.contains(source));
        self.frames.retain(|source, _| sources.contains(source));
    }

    pub fn send(&mut self, target: Addr, bytes: &[u8]) -> Result<()> {
        ensure!(
            !bytes.is_empty() && bytes.len() <= 65536,
            "Messaggio MIDI non valido"
        );
        let output = match self.outputs.entry(target) {
            std::collections::btree_map::Entry::Occupied(entry) => entry.into_mut(),
            std::collections::btree_map::Entry::Vacant(entry) => {
                let midi = MidiOutput::new(&self.name)?;
                let index = target.output.context("Uscita MIDI non disponibile")?;
                let port = midi
                    .ports()
                    .into_iter()
                    .nth(index)
                    .context("Uscita MIDI non disponibile")?;
                entry.insert(
                    midi.connect(&port, &self.name)
                        .map_err(|error| anyhow::anyhow!("{error}"))?,
                )
            }
        };
        output.send(bytes)?;
        Ok(())
    }

    pub fn discard(&mut self) -> Result<()> {
        for _ in self.receive.try_iter() {}
        self.frames.clear();
        Ok(())
    }

    pub fn pending(&mut self) -> Result<Vec<(Addr, Vec<u8>)>> {
        let mut events = Vec::new();
        for (source, bytes) in self.receive.try_iter().take(256) {
            if self.inputs.contains_key(&source) {
                events.extend(
                    self.frames
                        .entry(source)
                        .or_default()
                        .feed(&bytes)?
                        .into_iter()
                        .map(|message| (source, message)),
                );
            }
        }
        Ok(events)
    }
}
