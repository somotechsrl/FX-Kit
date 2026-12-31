//! Owned headless Guitarix with bounded, loopback-only JSON-RPC requests.
use crate::{
    paths::{Paths, Profile},
    processes::OwnedProcess,
};
use anyhow::{Context, Result, bail, ensure};
use fx_kit_core::parameters;
use serde_json::{Value, json};
use std::{
    collections::BTreeMap,
    io::{Read, Write},
    net::{TcpListener, TcpStream},
    path::PathBuf,
    process::Command,
    time::{Duration, Instant},
};
pub struct Guitarix {
    process: OwnedProcess,
    socket: TcpStream,
    buffer: Vec<u8>,
    counter: u64,
    selected: usize,
    state: Value,
    presets: Vec<(String, String)>,
    schemas: BTreeMap<String, (String, Value, Value, Value)>,
    plugins: BTreeMap<String, Value>,
    root: PathBuf,
}
impl Guitarix {
    pub fn start(paths: &Paths, profile: &Profile) -> Result<Self> {
        let root = paths.root.join("state/guitarix-rust");
        super::native::migrate_profile(&paths.root.join("state/guitarix"), &root)?;
        std::fs::create_dir_all(&root)?;
        let port = profile
            .extra
            .get("rpc_port")
            .and_then(Value::as_u64)
            .context("Porta Guitarix mancante")?;
        ensure!(port > 1024 && port < 65536, "Porta Guitarix non valida");
        let reservation = TcpListener::bind(("127.0.0.1", port as u16))?;
        let name = profile
            .extra
            .get("client_name")
            .and_then(Value::as_str)
            .unwrap_or("FXKit_Guitarix");
        let mut command = Command::new("guitarix");
        command
            .args(["-N", "-J", "-D", "-n", name, "-p", &port.to_string()])
            .env("XDG_CONFIG_HOME", &root)
            .env("LANG", "C.UTF-8");
        #[cfg(target_os = "linux")]
        paths.bind_locally(&mut command)?;
        drop(reservation);
        let mut process = OwnedProcess::spawn(&mut command, "Guitarix", &root.join("engine.log"))?;
        let deadline = Instant::now() + Duration::from_secs(8);
        let socket = loop {
            ensure!(process.alive(), "Guitarix non avviato: consulta engine.log");
            match TcpStream::connect_timeout(
                &([127, 0, 0, 1], port as u16).into(),
                Duration::from_millis(100),
            ) {
                Ok(s) => break s,
                Err(e) => {
                    if Instant::now() >= deadline {
                        return Err(e.into());
                    }
                    std::thread::sleep(Duration::from_millis(40));
                }
            }
        };
        socket.set_read_timeout(Some(Duration::from_secs(2)))?;
        socket.set_write_timeout(Some(Duration::from_secs(2)))?;
        let mut this = Self {
            process,
            socket,
            buffer: vec![],
            counter: 0,
            selected: 0,
            state: json!({}),
            presets: vec![],
            schemas: BTreeMap::new(),
            plugins: BTreeMap::new(),
            root,
        };
        let definitions = this.rpc("parameterlist", json!([]))?;
        for pair in definitions
            .as_array()
            .context("Schema Guitarix non valido")?
            .as_chunks::<2>()
            .0
        {
            let tag = pair[0]
                .as_str()
                .context("Tipo parametro non valido")?
                .to_owned();
            let outer = pair[1].clone();
            let mut node = &outer;
            for _ in 0..8 {
                if node.get("Parameter").is_some() {
                    break;
                }
                let child = node
                    .as_object()
                    .and_then(|o| o.iter().find(|(k, _)| k.ends_with("Parameter")))
                    .map(|(_, v)| v);
                if let Some(child) = child {
                    node = child;
                } else {
                    break;
                }
            }
            if let Some(definition) = node.get("Parameter")
                && let Some(id) = definition["id"].as_str()
            {
                this.schemas.insert(
                    id.to_owned(),
                    (tag, definition.clone(), node.clone(), outer.clone()),
                );
            }
        }
        for plugin in this
            .rpc("pluginlist", json!([]))?
            .as_array()
            .context("Moduli Guitarix mancanti")?
        {
            if let Some(id) = plugin["id"].as_str() {
                this.plugins.insert(id.into(), plugin.clone());
            }
        }
        for bank in this
            .rpc("banks", json!([]))?
            .as_array()
            .context("Banchi Guitarix mancanti")?
        {
            if let (Some(name), Some(presets)) = (bank["name"].as_str(), bank["presets"].as_array())
            {
                for preset in presets {
                    if let Some(preset) = preset.as_str() {
                        this.presets.push((name.into(), preset.into()));
                    }
                }
            }
        }
        Ok(this)
    }
    fn send(&mut self, method: &str, params: Value, id: Option<String>) -> Result<()> {
        let mut request = json!({"jsonrpc":"2.0","method":method,"params":params});
        if let Some(id) = id {
            request["id"] = json!(id);
        }
        let mut bytes = serde_json::to_vec(&request)?;
        bytes.push(b'\n');
        self.socket.write_all(&bytes)?;
        Ok(())
    }
    fn rpc(&mut self, method: &str, params: Value) -> Result<Value> {
        ensure!(self.process.alive(), "Guitarix si è arrestato");
        self.counter += 1;
        let id = self.counter.to_string();
        self.send(method, params, Some(id.clone()))?;
        let deadline = Instant::now() + Duration::from_secs(3);
        loop {
            ensure!(Instant::now() < deadline, "Risposta Guitarix scaduta");
            if let Some(end) = self.buffer.iter().position(|v| *v == b'\n') {
                let line: Vec<_> = self.buffer.drain(..=end).collect();
                let reply: Value = serde_json::from_slice(&line)?;
                if reply["id"] != id {
                    continue;
                }
                if let Some(error) = reply.get("error") {
                    bail!("Guitarix: {error}");
                }
                return Ok(reply["result"].clone());
            }
            let mut bytes = [0u8; 65536];
            let n = self.socket.read(&mut bytes)?;
            ensure!(n > 0, "Guitarix ha chiuso il collegamento");
            self.buffer.extend(&bytes[..n]);
            ensure!(
                self.buffer.len() <= 4 * 1024 * 1024,
                "Risposta Guitarix eccessiva"
            );
        }
    }
    fn snapshot(&mut self) -> Result<Value> {
        let data = self.rpc(
            "get",
            json!([
                "system.current_bank",
                "system.current_preset",
                "sys.visible_mono_plugins",
                "sys.visible_stereo_plugins"
            ]),
        )?;
        let identity = (
            data["system.current_bank"]
                .as_str()
                .unwrap_or("")
                .to_owned(),
            data["system.current_preset"]
                .as_str()
                .unwrap_or("")
                .to_owned(),
        );
        let number = self
            .presets
            .iter()
            .position(|p| *p == identity)
            .unwrap_or_else(|| {
                self.presets.insert(0, identity.clone());
                0
            })
            + 1;
        if self.state["patch_number"] != number {
            self.selected = 0;
        }
        // Despite their names these lists hold every module Guitarix has. Its own
        // window shows those with a box in the rack, and the amplifier, which
        // has no box to remove.
        let flag = |v: &Value| v.as_bool().unwrap_or_else(|| v.as_i64().is_some_and(|v| v != 0));
        let mut effects = vec![];
        for key in ["sys.visible_mono_plugins", "sys.visible_stereo_plugins"] {
            for unit in data[key].as_array().context("Catena Guitarix incompleta")? {
                let id = unit["id"].as_str().context("Modulo Guitarix senza ID")?;
                let shown =
                    flag(&unit["box_visible"]) || !self.schemas.contains_key(&format!("ui.{id}"));
                if shown
                    && self.plugins.contains_key(id)
                    && self.schemas.contains_key(&format!("{id}.on_off"))
                {
                    effects.push(json!({"slot":id,"id":id,"name":unit.get("name").unwrap_or(&self.plugins[id]["name"]),"enabled":flag(&unit["on_off"])}));
                }
            }
        }
        self.selected = self.selected.min(effects.len().saturating_sub(1));
        let selected = effects.get(self.selected).cloned().unwrap_or(Value::Null);
        self.state = json!({"connected":true,"patch_number":number,"patch_name":identity.1,"patch_count":self.presets.len(),"patches":self.presets.iter().enumerate().map(|(i,(bank,preset))|json!({"number":i+1,"name":format!("{bank} · {preset}")})).collect::<Vec<_>>(),"effect_count":effects.len(),"effect_number":if effects.is_empty(){0}else{self.selected+1},"effect_slot":selected["slot"],"effect_name":selected["name"],"enabled":selected["enabled"],"effects":effects});
        Ok(self.state.clone())
    }
    fn parameters(&mut self) -> Result<Vec<Value>> {
        let slot = self.state["effect_slot"]
            .as_str()
            .context("Nessun modulo selezionato")?
            .to_owned();
        let prefix = format!("{slot}.");
        let mut definitions = vec![];
        for (id, (tag, info, bounds, outer)) in &self.schemas {
            if !id.starts_with(&prefix)
                || id.ends_with(".position")
                || id.ends_with(".pp")
                || info["name"].as_str().unwrap_or("").is_empty()
                || info["do_not_save"] == true
                || info["non_controllable"] == true
                || !["Bool", "Int", "Float", "Enum"].contains(&tag.as_str())
            {
                continue;
            }
            let mut p = json!({"id":id,"name":info["name"],"min":bounds.get("lower").unwrap_or(&json!(0)),"max":bounds.get("upper").unwrap_or(&json!(1)),"step":bounds.get("step").cloned().unwrap_or_else(||if tag=="Float"{json!(0.01)}else{json!(1)}),"rpc_integer":tag!="Float"});
            if tag == "Bool" || info["c_type"] == 2 {
                p["options"] = json!([{"value":0,"label":"Off"},{"value":1,"label":"On"}]);
            }
            if tag == "Enum"
                && let Some(names) = outer["value_names"].as_array()
            {
                p["options"] = json!(
                    names
                        .as_chunks::<2>()
                        .0
                        .iter()
                        .enumerate()
                        .map(|(i, v)| json!({"value":i,"label":v[1]}))
                        .collect::<Vec<_>>()
                );
                p["wire_names"] = json!(names.iter().step_by(2).collect::<Vec<_>>());
            }
            definitions.push(p);
        }
        let values = self.rpc(
            "get",
            json!(
                definitions
                    .iter()
                    .map(|p| p["id"].clone())
                    .collect::<Vec<_>>()
            ),
        )?;
        for p in &mut definitions {
            let id = p["id"].as_str().unwrap();
            let value = &values[id];
            p["value"] =
                if let Some(names) = p["wire_names"].as_array().filter(|_| value.is_string()) {
                    json!(
                        names
                            .iter()
                            .position(|n| n == value)
                            .context("Valeur enum inconnue")?
                    )
                } else if let Some(value) = value.as_bool() {
                    json!(u8::from(value))
                } else {
                    value.clone()
                };
        }
        Ok(definitions)
    }
    pub fn execute(&mut self, command: Option<Value>) -> Result<Value> {
        let mut state = self.snapshot()?;
        let Some(command) = command else {
            return Ok(state);
        };
        if let Some(patch) = command.get("patch") {
            ensure!(*patch == state["patch_number"], "Preset cambiato");
        }
        if let Some(slot) = command.get("slot") {
            let effects = state["effects"].as_array().unwrap();
            self.selected = effects
                .iter()
                .position(|e| {
                    e["slot"] == *slot && command.get("effect_id").is_none_or(|id| *id == e["id"])
                })
                .context("Modulo Guitarix cambiato")?;
            state = self.snapshot()?;
        }
        match command["op"].as_str().context("Comando mancante")? {
            "patch-next" | "patch-previous" | "patch-select" => {
                let current = state["patch_number"].as_i64().unwrap() - 1;
                let op = command["op"].as_str().unwrap();
                let number = if op == "patch-select" {
                    command["number"].as_i64().context("Preset non valido")? - 1
                } else {
                    super::step_patch(current, self.presets.len() as i64, op)
                };
                ensure!(
                    number >= 0 && number < self.presets.len() as i64,
                    "Preset fuori intervallo"
                );
                let (bank, preset) = self.presets[number as usize].clone();
                ensure!(
                    bank.is_ascii() && preset.is_ascii(),
                    "Guitarix richiede nomi preset ASCII"
                );
                self.send("setpreset", json!([bank, preset]), None)?;
                std::thread::sleep(Duration::from_millis(80));
                let read = self.snapshot()?;
                ensure!(read["patch_number"] == number + 1, "Preset non confermato");
                return Ok(read);
            }
            "effect-next" | "effect-previous" => {
                let count = state["effects"].as_array().unwrap().len();
                if count > 0 {
                    self.selected = (self.selected as i64
                        + if command["op"] == "effect-next" {
                            1
                        } else {
                            -1
                        })
                    .rem_euclid(count as i64) as usize;
                }
            }
            "select-effect" => {}
            "toggle" => {
                let slot = state["effect_slot"]
                    .as_str()
                    .context("Nessun modulo selezionato")?;
                let enabled = !state["enabled"]
                    .as_bool()
                    .context("Stato modulo mancante")?;
                self.send(
                    "set",
                    json!([format!("{slot}.on_off"), u8::from(enabled)]),
                    None,
                )?;
                let read = self.snapshot()?;
                ensure!(
                    read["enabled"] == enabled,
                    "Guitarix non ha confermato On/Off"
                );
                return Ok(read);
            }
            "parameters" | "set-parameters" => {
                let mut params = self.parameters()?;
                if command["op"] == "set-parameters" {
                    for (p, value) in parameters::validate(&params, &command["values"])? {
                        self.send(
                            "set",
                            json!([
                                p["id"],
                                if p["rpc_integer"] == true {
                                    json!(value as i64)
                                } else {
                                    json!(value as f32)
                                }
                            ]),
                            None,
                        )?;
                    }
                    let deadline = Instant::now() + Duration::from_millis(500);
                    loop {
                        params = self.parameters()?;
                        if parameters::verify(&params, &command["values"]).is_ok() {
                            break;
                        }
                        ensure!(
                            Instant::now() < deadline,
                            "Parametro Guitarix non confermato"
                        );
                        std::thread::sleep(Duration::from_millis(20));
                    }
                }
                state["parameter_editor"] = json!({"patch":state["patch_number"],"slot":state["effect_slot"],"effect_id":state["effect_slot"],"name":state["effect_name"],"parameters":params});
                return Ok(state);
            }
            _ => bail!("Comando Guitarix non valido"),
        }
        self.snapshot()
    }
    pub fn alive(&mut self) -> bool {
        self.process.alive()
    }
    pub fn root(&self) -> &std::path::Path {
        &self.root
    }
}
