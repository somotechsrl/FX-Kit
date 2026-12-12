//! Bounds-checked OSC subset used by SooperLooper and the shared drum clock.
use anyhow::{Result, bail, ensure};
use serde::{Deserialize, Serialize};
use std::net::{SocketAddr, UdpSocket};
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(untagged)]
pub enum Argument {
    String(String),
    Int(i32),
    Float(f32),
    Long(i64),
    Double(f64),
}
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct Message {
    pub path: String,
    pub args: Vec<Argument>,
}
fn string(out: &mut Vec<u8>, value: &str) -> Result<()> {
    ensure!(!value.contains('\0'), "OSC string contains NUL");
    out.extend_from_slice(value.as_bytes());
    out.push(0);
    while !out.len().is_multiple_of(4) {
        out.push(0);
    }
    Ok(())
}
impl Message {
    pub fn new(path: impl Into<String>, args: Vec<Argument>) -> Self {
        Self {
            path: path.into(),
            args,
        }
    }
    pub fn encode(&self) -> Result<Vec<u8>> {
        ensure!(self.path.starts_with('/'), "OSC address must start with /");
        let mut data = Vec::new();
        string(&mut data, &self.path)?;
        let tags: String = std::iter::once(',')
            .chain(self.args.iter().map(|a| match a {
                Argument::String(_) => 's',
                Argument::Int(_) => 'i',
                Argument::Float(_) => 'f',
                Argument::Long(_) => 'h',
                Argument::Double(_) => 'd',
            }))
            .collect();
        string(&mut data, &tags)?;
        for arg in &self.args {
            match arg {
                Argument::String(s) => string(&mut data, s)?,
                Argument::Int(v) => data.extend(v.to_be_bytes()),
                Argument::Float(v) => data.extend(v.to_be_bytes()),
                Argument::Long(v) => data.extend(v.to_be_bytes()),
                Argument::Double(v) => data.extend(v.to_be_bytes()),
            }
        }
        Ok(data)
    }
    pub fn decode(data: &[u8]) -> Result<Self> {
        fn read<const N: usize>(data: &[u8], pos: &mut usize) -> Result<[u8; N]> {
            let end = pos
                .checked_add(N)
                .ok_or_else(|| anyhow::anyhow!("OSC overflow"))?;
            let result = data
                .get(*pos..end)
                .ok_or_else(|| anyhow::anyhow!("Truncated OSC argument"))?
                .try_into()?;
            *pos = end;
            Ok(result)
        }
        fn text(data: &[u8], pos: &mut usize) -> Result<String> {
            let tail = data
                .get(*pos..)
                .ok_or_else(|| anyhow::anyhow!("Truncated OSC string"))?;
            let len = tail
                .iter()
                .position(|v| *v == 0)
                .ok_or_else(|| anyhow::anyhow!("Unterminated OSC string"))?;
            let value = std::str::from_utf8(&tail[..len])?.to_owned();
            let end = (*pos + len + 4) & !3;
            ensure!(end <= data.len(), "Truncated OSC padding");
            ensure!(
                data[*pos + len..end].iter().all(|v| *v == 0),
                "Nonzero OSC padding"
            );
            *pos = end;
            Ok(value)
        }
        ensure!(data.len() <= 65507, "OSC datagram too large");
        let mut pos = 0;
        let path = text(data, &mut pos)?;
        ensure!(path.starts_with('/'), "Invalid OSC address");
        let tags = text(data, &mut pos)?;
        ensure!(tags.starts_with(','), "Invalid OSC type tags");
        let mut args = Vec::new();
        for tag in tags[1..].chars() {
            args.push(match tag {
                's' => Argument::String(text(data, &mut pos)?),
                'i' => Argument::Int(i32::from_be_bytes(read(data, &mut pos)?)),
                'f' => Argument::Float(f32::from_be_bytes(read(data, &mut pos)?)),
                'h' => Argument::Long(i64::from_be_bytes(read(data, &mut pos)?)),
                'd' => Argument::Double(f64::from_be_bytes(read(data, &mut pos)?)),
                _ => bail!("Unsupported OSC type {tag}"),
            });
        }
        ensure!(pos == data.len(), "Trailing OSC data");
        Ok(Self { path, args })
    }
}
pub fn set_global(socket: &UdpSocket, target: SocketAddr, name: &str, value: f64) -> Result<()> {
    socket.send_to(
        &Message::new(
            "/set",
            vec![Argument::String(name.into()), Argument::Float(value as f32)],
        )
        .encode()?,
        target,
    )?;
    Ok(())
}
pub fn send_clock(socket: &UdpSocket, target: SocketAddr, message: u8) -> Result<()> {
    let path = match message {
        0xfa => "/sl/midi_start",
        0xf8 => "/sl/midi_tick",
        0xfc => "/sl/midi_stop",
        _ => bail!("Only MIDI clock/start/stop is accepted"),
    };
    socket.send_to(&Message::new(path, vec![]).encode()?, target)?;
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn roundtrip() {
        let m = Message::new(
            "/sl/0/set",
            vec![
                Argument::String("wet".into()),
                Argument::Float(0.5),
                Argument::Int(4),
                Argument::Long(i64::MAX),
                Argument::Double(1.25),
            ],
        );
        assert_eq!(Message::decode(&m.encode().unwrap()).unwrap(), m);
    }
    #[test]
    fn rejects_truncated_packets() {
        let b = Message::new(
            "/sl/0/set",
            vec![Argument::String("wet".into()), Argument::Float(1.)],
        )
        .encode()
        .unwrap();
        for n in 0..b.len() {
            assert!(Message::decode(&b[..n]).is_err());
        }
    }
}
