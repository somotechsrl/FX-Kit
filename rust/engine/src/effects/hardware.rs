//! Live Zoom/Pocket edits and saving the current patch in its memory slot.
//! No firmware or flash writes are exposed.
use super::midi::{Addr, Midi};
use crate::paths::Profile;
use anyhow::{Context, Result, bail, ensure};
use fx_kit_core::{parameters, pocket, zoom};
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    fs,
    path::Path,
    time::{Duration, Instant},
};

pub struct Hardware {
    midi: Midi,
    target: Addr,
    profile: Profile,
    prefix: Vec<u8>,
    selected: usize,
    number: Option<u32>,
    count: u32,
    bank_size: u32,
    names: BTreeMap<u32, String>,
    state: Value,
    catalog: Value,
    models: BTreeMap<(u32, u32), Value>,
    tags: BTreeMap<u16, Vec<u8>>,
}
impl Hardware {
    pub fn connect(profile: Profile, resources: &Path) -> Result<Self> {
        let mut midi = Midi::new("FX-Kit Rust effects")?;
        ensure!(
            !midi.clients_present(&profile.exclusive_midi_clients),
            "Chiudi l’editor desktop per usare i controlli diretti"
        );
        let targets = midi.devices(&profile.midi_names);
        ensure!(targets.len() == 1, "Collega una sola pedaliera compatibile");
        let target = targets[0];
        midi.subscribe(target)?;
        let zoom = profile.backend == "zoom-g-series";
        let prefix = if zoom {
            vec![0xf0, 0x52, 0, profile.device_id]
        } else {
            vec![0xf0]
        };
        let catalog = if zoom {
            serde_json::from_slice(&fs::read(resources.join("runtime/zoom_parameters.json"))?)?
        } else {
            serde_json::from_slice(&fs::read(
                resources.join("runtime/pocket/effect_library.json"),
            )?)?
        };
        let mut this = Self {
            midi,
            target,
            profile,
            prefix,
            selected: 0,
            number: None,
            count: 100,
            bank_size: 1,
            names: BTreeMap::new(),
            state: json!({}),
            catalog,
            models: BTreeMap::new(),
            tags: BTreeMap::new(),
        };
        if zoom {
            this.send(&[0x50])?;
            let prefix = this.prefix.clone();
            let raw = this.request(&[0x44], |r| {
                r.starts_with(&[prefix.as_slice(), &[0x43]].concat())
            })?;
            ensure!(raw.len() >= 13, "Informazioni Zoom incomplete");
            this.count = raw[5] as u32 + 128 * raw[6] as u32;
            this.bank_size = raw[11] as u32 + 128 * raw[12] as u32;
            ensure!(
                (1..=128).contains(&this.bank_size)
                    && this.count > 0
                    && this.count <= 128 * this.bank_size,
                "Organizzazione patch non valida"
            );
        } else {
            let commands: Value = serde_json::from_slice(&fs::read(
                resources.join("runtime/pocket/command_library.json"),
            )?)?;
            this.models.insert((0, 0x1b), this.catalog["1"].clone());
            for (module, models) in commands["effectTypes"]
                .as_object()
                .context("Catalogo Pocket incompleto")?
            {
                let module: u32 = module.parse()?;
                for (id, wire) in models.as_object().context("Modelli Pocket incompleti")? {
                    let hex = wire
                        .as_str()
                        .context("Comando Pocket non valido")?
                        .replace(' ', "");
                    ensure!(hex.len().is_multiple_of(2), "Comando Pocket non valido");
                    let bytes = (0..hex.len())
                        .step_by(2)
                        .map(|i| u8::from_str_radix(&hex[i..i + 2], 16))
                        .collect::<std::result::Result<Vec<_>, _>>()?;
                    let begin = bytes
                        .iter()
                        .position(|v| *v == 0xf0)
                        .context("SysEx mancante")?
                        + 1;
                    let end = bytes
                        .iter()
                        .rposition(|v| *v == 0xf7)
                        .context("SysEx incompleto")?;
                    let frame = pocket::parse_frame(&bytes[begin..end])?;
                    ensure!(
                        frame.crc_ok && frame.payload.len() >= 4,
                        "Checksum catalogo Pocket non valido"
                    );
                    let code =
                        u32::from_le_bytes(frame.payload[frame.payload.len() - 4..].try_into()?);
                    this.models.insert((module, code), this.catalog[id].clone());
                }
            }
            let names = this.pocket_request(0x40)?;
            this.names = pocket::preset_name_records(&names);
        }
        Ok(this)
    }
    pub fn alive(&self) -> bool {
        self.midi.devices(&self.profile.midi_names) == vec![self.target]
            && self.midi.subscribed(self.target)
            && !self
                .midi
                .clients_present(&self.profile.exclusive_midi_clients)
    }
    fn zoom(&self) -> bool {
        self.profile.backend == "zoom-g-series"
    }
    fn send(&mut self, body: &[u8]) -> Result<()> {
        let mut wire = self.prefix.clone();
        wire.extend(body);
        wire.push(0xf7);
        self.midi.send(self.target, &wire)
    }
    fn request(&mut self, body: &[u8], matches: impl Fn(&[u8]) -> bool) -> Result<Vec<u8>> {
        self.midi.discard()?;
        self.send(body)?;
        let timeout = self
            .profile
            .extra
            .get("timeout_seconds")
            .and_then(Value::as_f64)
            .unwrap_or(1.)
            .clamp(0.05, 8.);
        let deadline = Instant::now() + Duration::from_secs_f64(timeout);
        while Instant::now() < deadline {
            for (source, raw) in self.midi.pending()? {
                if source == self.target && matches(&raw) {
                    return Ok(raw);
                }
            }
            std::thread::sleep(Duration::from_millis(4));
        }
        bail!("Pedaliera non risponde: controlla USB")
    }
    fn pocket_request(&mut self, kind: u8) -> Result<Vec<u8>> {
        self.midi.discard()?;
        self.send(&pocket::query(kind)?)?;
        let deadline = Instant::now() + Duration::from_secs(8);
        let mut parts = BTreeMap::new();
        let mut total = 0;
        while Instant::now() < deadline {
            for (source, raw) in self.midi.pending()? {
                if source != self.target
                    || raw.len() < 3
                    || raw.first() != Some(&0xf0)
                    || raw.last() != Some(&0xf7)
                {
                    continue;
                }
                let Ok(frame) = pocket::parse_frame(&raw[1..raw.len() - 1]) else {
                    continue;
                };
                if !frame.crc_ok || frame.total == 0 || frame.index >= frame.total {
                    continue;
                }
                if frame.total == 1 {
                    if frame.payload.starts_with(&[pocket::GET, kind]) {
                        return Ok(frame.payload);
                    }
                    continue;
                }
                if frame.index == 0 {
                    parts.clear();
                    total = frame.total;
                }
                if frame.total != total {
                    continue;
                }
                parts.insert(frame.index, frame.payload);
                if parts.len() == total as usize {
                    let data = (0..total)
                        .flat_map(|i| parts[&i].clone())
                        .collect::<Vec<_>>();
                    if data.starts_with(&[pocket::GET, kind]) {
                        return Ok(data);
                    }
                    parts.clear();
                }
            }
            std::thread::sleep(Duration::from_millis(4));
        }
        bail!("Pocket Master non risponde")
    }
    /// Reads the names of the next page of Zoom patches not yet known
    /// (command 0x46, patch from memory); true if any name was added.
    fn zoom_names(&mut self) -> Result<bool> {
        let page = self
            .profile
            .extra
            .get("page_size")
            .and_then(Value::as_u64)
            .unwrap_or(12)
            .max(1) as usize;
        let missing = (0..self.count)
            .filter(|n| !self.names.contains_key(n))
            .take(page)
            .collect::<Vec<_>>();
        let slots = self
            .profile
            .extra
            .get("max_effect_slots")
            .and_then(Value::as_u64)
            .unwrap_or(9) as usize;
        for number in &missing {
            let (bank, index) = (number / self.bank_size, number % self.bank_size);
            let body = [
                0x46,
                0,
                0,
                (bank & 127) as u8,
                (bank >> 7) as u8,
                (index & 127) as u8,
                (index >> 7) as u8,
            ];
            let prefix = self.prefix.clone();
            let raw = self.request(&body, |r| {
                r.len() > 13
                    && r[..4] == prefix[..]
                    && matches!(r[4], 0x45 | 0x47)
                    && r[5..11] == body[1..]
            })?;
            let mut frame = self.prefix.clone();
            frame.extend([0x64, 0x12, 1]);
            frame.extend(&raw[11..]);
            let name = zoom::decode_patch(&frame, slots)
                .map(|p| p.name)
                .unwrap_or_default();
            self.names.insert(*number, name);
        }
        Ok(!missing.is_empty())
    }
    fn patch_list(&self) -> Value {
        (0..self.count)
            .map(|n| json!({"number":n+1,"name":self.names.get(&n).cloned().unwrap_or_default()}))
            .collect()
    }
    /// Stores the patch being edited in its own memory slot and reads it back.
    /// Zoom: the edit buffer written with 0x45, the format 0x46 reads; Pocket
    /// Master: command 0x4a, user presets only (P01–P50).
    fn save_patch(&mut self, number: u32) -> Result<()> {
        if self.zoom() {
            let prefix = self.prefix.clone();
            let edit = self.request(&[0x64, 0x13], |r| {
                r.starts_with(&[prefix.as_slice(), &[0x64, 0x12, 1]].concat())
            })?;
            let (bank, index) = (number / self.bank_size, number % self.bank_size);
            let header = [
                0x45,
                0,
                0,
                (bank & 127) as u8,
                (bank >> 7) as u8,
                (index & 127) as u8,
                (index >> 7) as u8,
            ];
            let mut body = header.to_vec();
            body.extend(&edit[7..edit.len() - 1]);
            self.send(&body)?;
            let deadline = Instant::now() + Duration::from_secs(3);
            loop {
                std::thread::sleep(Duration::from_millis(300));
                let mut read = [0x46; 7];
                read[1..].copy_from_slice(&header[1..]);
                let stored = self.request(&read, |r| {
                    r.len() > 13
                        && r[..4] == prefix[..]
                        && matches!(r[4], 0x45 | 0x47)
                        && r[5..11] == read[1..]
                });
                if stored.as_ref().is_ok_and(|s| s[11..] == edit[7..]) {
                    break;
                }
                ensure!(Instant::now() < deadline, "Salvataggio Zoom non confermato");
            }
            let slots = self
                .profile
                .extra
                .get("max_effect_slots")
                .and_then(Value::as_u64)
                .unwrap_or(9) as usize;
            if let Ok(patch) = zoom::decode_patch(&edit, slots) {
                self.names.insert(number, patch.name);
            }
        } else {
            ensure!(
                number < 50,
                "Le patch di fabbrica non si sovrascrivono: scegli una patch user (P01–P50)"
            );
            let name = self.names.get(&number).cloned().unwrap_or_default();
            self.send(&pocket::save_preset(number, &name)?)?;
            std::thread::sleep(Duration::from_millis(800));
            let names = self.pocket_request(0x40)?;
            self.names = pocket::preset_name_records(&names);
        }
        Ok(())
    }
    fn current_zoom(&mut self) -> Result<u32> {
        self.midi.discard()?;
        self.send(&[0x33])?;
        let deadline = Instant::now() + Duration::from_secs(1);
        let mut bank = 0u32;
        while Instant::now() < deadline {
            for (source, raw) in self.midi.pending()? {
                if source != self.target {
                    continue;
                }
                if raw.len() == 3 && raw[..2] == [0xb0, 0x20] {
                    bank = raw[2] as u32;
                }
                if raw.len() == 2 && raw[0] == 0xc0 {
                    let number = bank * self.bank_size + raw[1] as u32;
                    ensure!(number < self.count, "Patch Zoom fuori intervallo");
                    return Ok(number);
                }
            }
            std::thread::sleep(Duration::from_millis(4));
        }
        bail!("Zoom non risponde")
    }
    pub fn snapshot(&mut self) -> Result<Value> {
        ensure!(
            !self
                .midi
                .clients_present(&self.profile.exclusive_midi_clients),
            "Chiudi l’editor desktop per usare i controlli diretti"
        );
        let (number, name, effects) = if self.zoom() {
            let number = self.current_zoom()?;
            let prefix = self.prefix.clone();
            let raw = self.request(&[0x64, 0x13], |r| {
                r.starts_with(&[prefix.as_slice(), &[0x64, 0x12, 1]].concat())
            })?;
            let patch = zoom::decode_patch(
                &raw,
                self.profile
                    .extra
                    .get("max_effect_slots")
                    .and_then(Value::as_u64)
                    .unwrap_or(9) as usize,
            )?;
            let effects=patch.effects.into_iter().map(|e|json!({"slot":e.slot,"id":e.id,"enabled":e.enabled,"name":self.catalog[e.id.to_string()]["name"].as_str().map(str::to_owned).unwrap_or_else(||format!("Effetto {}",e.slot+1)),"values":e.values})).collect::<Vec<_>>();
            (number, patch.name, effects)
        } else {
            let current = self.pocket_request(0x43)?;
            let number = *current.get(2).context("Indice Pocket mancante")? as u32;
            ensure!(number < 100, "Indice Pocket non valido");
            self.tags = pocket::parse_dump(&self.pocket_request(0x41)?)?;
            let codes = self.tags.get(&0x3003).context("Modelli Pocket mancanti")?;
            let mask = self.tags.get(&0x3001).context("Stati Pocket mancanti")?;
            let mask = u32::from_le_bytes(mask.get(..4).context("Stati incompleti")?.try_into()?);
            let chain = self.tags.get(&0x3002).context("Catena Pocket mancante")?;
            pocket::validate_chain(chain.get(..9).context("Catena incompleta")?)?;
            let mut effects = vec![];
            for slot in &chain[..9] {
                let at = *slot as usize * 4;
                let code = u32::from_le_bytes(
                    codes
                        .get(at..at + 4)
                        .context("Modelli Pocket incompleti")?
                        .try_into()?,
                );
                let name = self
                    .models
                    .get(&(*slot as u32, code))
                    .and_then(|p| p["name"].as_str())
                    .unwrap_or(pocket::MODULES[*slot as usize]);
                effects
                    .push(json!({"slot":slot,"id":code,"name":name,"enabled":mask&(1<<slot)!=0}));
            }
            (
                number,
                self.names.get(&number).cloned().unwrap_or_default(),
                effects,
            )
        };
        if self.number != Some(number) {
            self.selected = 0;
        }
        self.number = Some(number);
        self.names.insert(number, name.clone());
        self.selected = self.selected.min(effects.len().saturating_sub(1));
        let selected = effects.get(self.selected).cloned().unwrap_or(Value::Null);
        self.state = json!({"connected":true,"patch_number":number+1,"patch_count":self.count,"patch_name":name,"effects":effects,"effect_count":effects.len(),"effect_number":if effects.is_empty(){0}else{self.selected+1},"effect_slot":selected["slot"],"effect_name":selected["name"],"enabled":selected["enabled"],"patches":self.patch_list()});
        Ok(self.state.clone())
    }
    fn parameters(&self) -> Result<Vec<Value>> {
        let effect = self.state["effects"]
            .get(self.selected)
            .context("Nessun effetto selezionato")?;
        let id = effect["id"].as_u64().context("ID effetto mancante")?;
        let slot = effect["slot"].as_u64().context("Slot mancante")?;
        let mut result = vec![];
        if self.zoom() {
            let definition = &self.catalog[id.to_string()];
            let params = definition["params"]
                .as_array()
                .context("Modello non descritto: usa l’editor nativo")?;
            let values = effect["values"]
                .as_array()
                .context("Valori Zoom mancanti")?;
            for (i, desc) in params.iter().enumerate().take(values.len()) {
                let display = &desc["display"];
                let offset = display["offset"].as_f64().unwrap_or(0.);
                let mut p = json!({"id":i.to_string(),"name":desc["name"],"min":offset,"max":desc["max"].as_f64().context("Limite mancante")?+offset,"step":1,"value":values[i].as_f64().context("Valore mancante")?+offset,"offset":offset});
                if let Some(options) = display["options"].as_array() {
                    p["options"] = json!(
                        options
                            .iter()
                            .enumerate()
                            .map(|(i, name)| json!({"value":i,"label":name}))
                            .collect::<Vec<_>>()
                    );
                }
                result.push(p);
            }
        } else {
            let definition = self
                .models
                .get(&(slot as u32, id as u32))
                .context("Modello Pocket non descritto")?;
            let params = definition["alg"]
                .as_array()
                .context("Parametri Pocket mancanti")?;
            let block = self.tags.get(&0x3004).context("Valori Pocket mancanti")?;
            for desc in params {
                let algorithm = desc["algId"]
                    .as_u64()
                    .context("Parametro Pocket non valido")?;
                let Some(value) =
                    pocket::param_from_block(block, slot as usize, algorithm as usize)
                else {
                    continue;
                };
                let mut p = json!({"id":algorithm.to_string(),"name":desc["name"],"min":desc.get("min").unwrap_or(&json!(0)),"max":desc.get("max").unwrap_or(&json!(1)),"step":desc.get("step").unwrap_or(&json!(1)),"value":value});
                if let Some(options) = desc["options"].as_array() {
                    p["options"] = json!(
                        options
                            .iter()
                            .enumerate()
                            .map(|(i, name)| json!({"value":i,"label":name}))
                            .collect::<Vec<_>>()
                    );
                } else if desc["widgetType"] == 1 {
                    p["options"] = json!([{"value":0,"label":"Off"},{"value":1,"label":"On"}]);
                }
                result.push(p);
            }
        }
        Ok(result)
    }
    pub fn execute(&mut self, command: Option<Value>) -> Result<Value> {
        let mut state = self.snapshot()?;
        let Some(command) = command else {
            // While idle, the Zoom patch list fills one page per poll.
            if self.zoom() && self.zoom_names()? {
                state["patches"] = self.patch_list();
                self.state["patches"] = state["patches"].clone();
            }
            return Ok(state);
        };
        let op = command["op"]
            .as_str()
            .context("Comando effetto non valido")?;
        if let Some(patch) = command.get("patch") {
            ensure!(
                *patch == state["patch_number"],
                "Patch cambiata: ripeti il comando"
            );
        }
        if let Some(slot) = command.get("slot") {
            let effects = state["effects"].as_array().unwrap();
            let index = effects
                .iter()
                .position(|e| e["slot"] == *slot)
                .context("Modulo non disponibile")?;
            if let Some(id) = command.get("effect_id") {
                ensure!(effects[index]["id"] == *id, "Modello effetto cambiato");
            }
            self.selected = index;
            state = self.snapshot()?;
        }
        match op {
            "patch-save" => {
                let number = self.number.context("Patch non letta")?;
                self.save_patch(number)?;
                return self.snapshot();
            }
            "patch-next" | "patch-previous" | "patch-select" => {
                let current = self.number.unwrap() as i64;
                let target = if op == "patch-select" {
                    command["number"]
                        .as_i64()
                        .context("Numero patch non valido")?
                        - 1
                } else {
                    super::step_patch(current, self.count as i64, op)
                };
                ensure!(
                    target >= 0 && target < self.count as i64,
                    "Patch fuori intervallo"
                );
                if self.zoom() {
                    let bank = target as u32 / self.bank_size;
                    let program = target as u32 % self.bank_size;
                    for raw in [
                        vec![0xb0, 0, 0],
                        vec![0xb0, 32, bank as u8],
                        vec![0xc0, program as u8],
                    ] {
                        self.midi.send(self.target, &raw)?;
                    }
                } else {
                    self.send(&pocket::select_preset(target as u32)?)?;
                }
                std::thread::sleep(Duration::from_millis(80));
                let read = self.snapshot()?;
                ensure!(
                    read["patch_number"] == target + 1,
                    "Cambio patch non confermato"
                );
                return Ok(read);
            }
            "effect-next" | "effect-previous" => {
                let count = state["effects"].as_array().unwrap().len();
                if count > 0 {
                    self.selected = (self.selected as i64
                        + if op == "effect-next" { 1 } else { -1 })
                    .rem_euclid(count as i64) as usize;
                }
            }
            "select-effect" => {}
            "toggle" => {
                let slot = state["effect_slot"]
                    .as_u64()
                    .context("Nessun modulo selezionato")?;
                let enabled = !state["enabled"]
                    .as_bool()
                    .context("Stato effetto mancante")?;
                if self.zoom() {
                    self.send(&[0x50])?;
                    self.send(&[0x64, 3, 0, slot as u8, 0, u8::from(enabled), 0, 0, 0, 0])?;
                } else {
                    self.send(&pocket::module_state(slot as u32, enabled)?)?;
                }
                std::thread::sleep(Duration::from_millis(60));
                let read = self.snapshot()?;
                ensure!(read["enabled"] == enabled, "On/Off non confermato");
                return Ok(read);
            }
            "parameters" | "set-parameters" => {
                let mut params = self.parameters()?;
                if op == "set-parameters" {
                    let changes = parameters::validate(&params, &command["values"])?;
                    let slot = state["effect_slot"].as_u64().context("Slot mancante")?;
                    for (p, value) in changes {
                        let id: u32 = p["id"].as_str().unwrap().parse()?;
                        if self.zoom() {
                            let raw = (value - p["offset"].as_f64().unwrap_or(0.)) as u32;
                            let mut body = vec![0x64, 3, 0, slot as u8, (id + 2) as u8];
                            body.extend(
                                [0, 7, 14, 21, 28].map(|shift| ((raw >> shift) & 127) as u8),
                            );
                            self.send(&body)?;
                        } else {
                            self.send(&pocket::set_param(slot as u32, id, value as f32)?)?;
                        }
                    }
                    std::thread::sleep(Duration::from_millis(60));
                    state = self.snapshot()?;
                    params = self.parameters()?;
                    parameters::verify(&params, &command["values"])?;
                }
                let selected = &state["effects"][self.selected];
                state["parameter_editor"] = json!({"patch":state["patch_number"],"slot":selected["slot"],"effect_id":selected["id"],"name":selected["name"],"parameters":params});
                return Ok(state);
            }
            _ => bail!("Comando effetto non disponibile"),
        }
        self.snapshot()
    }
}
