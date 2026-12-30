use anyhow::{Result, ensure};
use serde::{Deserialize, Serialize};
use std::{collections::BTreeMap, path::Path};
pub type Bindings = BTreeMap<String, BTreeMap<String, String>>;
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Config {
    pub instances: u16,
    pub jack_client: String,
    pub osc_port: u16,
    #[serde(default)]
    pub primary_client: bool,
    #[serde(default = "prefix")]
    pub instance_prefix: String,
    #[serde(default)]
    pub chocolate_contexts: Vec<String>,
    #[serde(default)]
    pub chocolate_bindings: Bindings,
    #[serde(default)]
    pub chocolate_hold_bindings: Bindings,
    #[serde(default)]
    pub chocolate_double_bindings: Bindings,
}
fn prefix() -> String {
    "triple-looper".into()
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Instance {
    pub number: u16,
    pub client: String,
    pub osc_port: u16,
    pub socket: String,
    pub status: String,
}
impl Config {
    pub fn read(path: &Path) -> Result<Self> {
        let result: Self = serde_json::from_slice(&std::fs::read(path)?)?;
        result.validate()?;
        Ok(result)
    }
    pub fn validate(&self) -> Result<()> {
        ensure!(self.instances > 0, "At least one loop is required");
        ensure!(
            self.osc_port.checked_add(self.instances - 1).is_some(),
            "OSC port range overflow"
        );
        ensure!(
            !self.instance_prefix.contains('/') && !self.instance_prefix.is_empty(),
            "Invalid instance prefix"
        );
        Ok(())
    }
    pub fn instance(&self, n: u16) -> Result<Instance> {
        self.validate()?;
        ensure!(n >= 1 && n <= self.instances, "Invalid loop instance");
        Ok(Instance {
            number: n,
            client: if n == 1 && self.primary_client {
                self.jack_client.clone()
            } else {
                format!("{}_{n}", self.jack_client)
            },
            osc_port: self.osc_port + n - 1,
            socket: format!("{}-{n}.sock", self.instance_prefix),
            status: format!("{}-{n}.status.json", self.instance_prefix),
        })
    }
    pub fn clock_targets(&self, names: &[String]) -> Result<Vec<u16>> {
        let mut result = Vec::new();
        for n in 1..=self.instances {
            let i = self.instance(n)?;
            if names.contains(&i.client) {
                result.push(i.osc_port);
            }
        }
        ensure!(
            result.len() == names.len(),
            "Clock target absent from configuration"
        );
        Ok(result)
    }
}
