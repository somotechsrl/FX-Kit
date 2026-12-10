//! Pocket Master SysEx protocol. All byte access is bounds checked.
use anyhow::{Result, bail, ensure};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
pub const SET: u8 = 0x11;
pub const GET: u8 = 0x12;
pub const ACK: u8 = 0x14;
pub const MODULES: [&str; 9] = ["NR", "FX1", "DRV", "AMP", "IR", "EQ", "FX2", "DLY", "RVB"];
pub fn crc8(bytes: &[u8]) -> u8 {
    bytes.iter().fold(0, |mut crc, b| {
        crc ^= b;
        for _ in 0..8 {
            crc = if crc & 0x80 != 0 {
                (crc << 1) ^ 7
            } else {
                crc << 1
            };
        }
        crc
    })
}
pub fn expand(bytes: &[u8]) -> Vec<u8> {
    bytes.iter().flat_map(|b| [b >> 4, b & 15]).collect()
}
pub fn collapse(bytes: &[u8]) -> Result<Vec<u8>> {
    ensure!(bytes.len().is_multiple_of(2), "Odd nibble count");
    ensure!(bytes.iter().all(|b| *b < 16), "Invalid nibble");
    Ok(bytes
        .as_chunks::<2>()
        .0
        .iter()
        .map(|p| p[0] << 4 | p[1])
        .collect())
}
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Frame {
    pub total: u8,
    pub index: u8,
    pub payload: Vec<u8>,
    pub crc_ok: bool,
}
pub fn build(payload: &[u8], total: u8, index: u8) -> Result<Vec<u8>> {
    ensure!(payload.len() <= 255, "Payload too long");
    let mut b = vec![total, index, payload.len() as u8];
    b.extend(payload);
    let mut out = vec![crc8(&b)];
    out.extend(b);
    Ok(expand(&out))
}
pub fn parse_frame(data: &[u8]) -> Result<Frame> {
    let b = collapse(data)?;
    ensure!(b.len() >= 4, "Short Pocket frame");
    Ok(Frame {
        total: b[1],
        index: b[2],
        payload: b[4..].to_vec(),
        crc_ok: crc8(&b[1..]) == b[0] && usize::from(b[3]) == b.len() - 4,
    })
}
fn command(id: u8, body: &[u8]) -> Result<Vec<u8>> {
    let mut p = vec![SET, id];
    p.extend(body);
    build(&p, 1, 0)
}
pub fn query(kind: u8) -> Result<Vec<u8>> {
    build(&[GET, kind], 1, 0)
}
pub fn select_preset(index: u32) -> Result<Vec<u8>> {
    ensure!(index < 100, "Preset index must be 0..99");
    command(0x43, &index.to_le_bytes())
}
pub fn module_state(module: u32, on: bool) -> Result<Vec<u8>> {
    command(
        0x49,
        &[module.to_le_bytes(), u32::from(on).to_le_bytes()].concat(),
    )
}
pub fn select_effect(module: u32, code: u32) -> Result<Vec<u8>> {
    command(
        0x47,
        &[
            module.to_le_bytes(),
            module.to_le_bytes(),
            code.to_le_bytes(),
        ]
        .concat(),
    )
}
pub fn set_param(module: u32, algorithm: u32, value: f32) -> Result<Vec<u8>> {
    ensure!(value.is_finite(), "Nonfinite effect parameter");
    command(
        0x48,
        &[
            module.to_le_bytes(),
            algorithm.to_le_bytes(),
            value.to_le_bytes(),
        ]
        .concat(),
    )
}
pub fn validate_chain(order: &[u8]) -> Result<()> {
    let mut sorted = order.to_vec();
    sorted.sort();
    ensure!(
        sorted == (0..9).collect::<Vec<_>>(),
        "Chain must contain each module once"
    );
    ensure!(
        order.windows(4).any(|p| p == [2, 3, 4, 5]),
        "DRV, AMP, IR and EQ form a fixed block"
    );
    Ok(())
}
pub fn set_chain(order: &[u8]) -> Result<Vec<u8>> {
    validate_chain(order)?;
    let mut body = order.to_vec();
    body.push(9);
    command(0x44, &body)
}
pub fn preset_volume(value: u32) -> Result<Vec<u8>> {
    ensure!(value <= 100, "Preset volume must be 0..100");
    command(0x42, &[1, 0x20, 1, 0, value as u8])
}
pub fn global_setting(group: u8, sub_id: u8, value: i32) -> Result<Vec<u8>> {
    let mut body = vec![group, sub_id, 0, 0];
    body.extend(value.to_le_bytes());
    command(0x11, &body)
}
pub fn encode_name(name: &str) -> Result<[u8; 10]> {
    let s = name;
    ensure!(
        !s.is_empty() && s.len() <= 10 && s.bytes().all(|b| (32..=126).contains(&b)),
        "Preset name must be 1..10 printable ASCII characters"
    );
    let mut out = [0; 10];
    out[..s.len()].copy_from_slice(s.as_bytes());
    Ok(out)
}
pub fn save_preset(index: u32, name: &str) -> Result<Vec<u8>> {
    ensure!(index < 50, "Only user presets can be written");
    let mut b = index.to_le_bytes().to_vec();
    b.extend(encode_name(name)?);
    b.extend([0, 0, 0]);
    command(0x4a, &b)
}
pub fn preset_index(label: &str) -> Result<u32> {
    let s = label.trim().to_ascii_uppercase();
    let (prefix, number) = if s.starts_with(['P', 'U', 'F']) {
        (&s[..1], &s[1..])
    } else {
        ("", s.as_str())
    };
    let n: u32 = number.parse()?;
    match prefix {
        "P" | "U" if (1..=50).contains(&n) => Ok(n - 1),
        "F" if (1..=50).contains(&n) => Ok(n + 49),
        "" if n < 100 => Ok(n),
        _ => bail!("Invalid preset label"),
    }
}
pub fn preset_label(index: u32) -> String {
    if index < 50 {
        format!("P{:02}", index + 1)
    } else {
        format!("F{:02}", index - 49)
    }
}
pub fn decode_name(bytes: &[u8]) -> String {
    bytes
        .iter()
        .take(10)
        .take_while(|b| **b != 0)
        .map(|b| {
            if (32..=126).contains(b) {
                char::from(*b)
            } else {
                '?'
            }
        })
        .collect::<String>()
        .trim_end()
        .to_owned()
}
pub fn preset_name_records(bytes: &[u8]) -> BTreeMap<u32, String> {
    let start = if bytes.starts_with(&[GET, 0x40]) {
        2
    } else {
        0
    };
    let mut out = BTreeMap::new();
    for record in bytes[start..].as_chunks::<20>().0 {
        let index = u32::from_le_bytes(record[..4].try_into().unwrap());
        if index >= 100 {
            break;
        }
        out.insert(index, decode_name(&record[4..]));
    }
    out
}
pub fn slot_names(bytes: &[u8], count: usize) -> Vec<String> {
    (0..count)
        .filter_map(|i| bytes.get(7 + 16 * i..17 + 16 * i).map(decode_name))
        .collect()
}
pub fn parse_records(buf: &[u8], start: usize, end: usize) -> Result<Vec<(usize, u16, Vec<u8>)>> {
    ensure!(
        start <= end && end <= buf.len(),
        "Record boundary outside packet"
    );
    let mut out = vec![];
    let mut at = start;
    while at + 4 <= end {
        let tag = u16::from_le_bytes(buf[at..at + 2].try_into()?);
        let len = usize::from(u16::from_le_bytes(buf[at + 2..at + 4].try_into()?));
        if at + 4 + len > end {
            break;
        }
        out.push((at, tag, buf[at + 4..at + 4 + len].to_vec()));
        at += 4 + len;
    }
    Ok(out)
}
pub fn parse_dump(payload: &[u8]) -> Result<BTreeMap<u16, Vec<u8>>> {
    ensure!(
        payload.starts_with(&[GET, 0x41]) && payload.len() >= 6,
        "Not an edit-buffer dump"
    );
    let header = usize::from(u16::from_le_bytes(payload[4..6].try_into()?));
    let mut tags = BTreeMap::new();
    for (_, tag, data) in parse_records(payload, 6, 6 + header)? {
        tags.insert(0xf000 | tag, data);
    }
    for (_, _, group) in parse_records(payload, 6 + header, payload.len())? {
        for (_, tag, data) in parse_records(&group, 0, group.len())? {
            tags.insert(tag, data);
        }
    }
    Ok(tags)
}
pub fn param_from_block(block: &[u8], module: usize, algorithm: usize) -> Option<f32> {
    let at = module
        .checked_mul(32)?
        .checked_add(algorithm.checked_mul(4)?)?;
    let bytes = block.get(at..at.checked_add(4)?)?;
    Some(f32::from_le_bytes(bytes.try_into().ok()?))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn packets_roundtrip() {
        for length in 0..=255 {
            let p: Vec<u8> = (0..length).map(|n| n as u8).collect();
            let f = parse_frame(&build(&p, 1, 0).unwrap()).unwrap();
            assert!(f.crc_ok);
            assert_eq!(f.payload, p);
        }
    }
    #[test]
    fn crc_corruption_is_detected() {
        let mut f = select_preset(6).unwrap();
        f[0] ^= 1;
        assert!(!parse_frame(&f).unwrap().crc_ok);
    }
    #[test]
    fn fixed_block_and_names() {
        assert!(set_chain(&[0, 1, 2, 3, 4, 5, 6, 7, 8]).is_ok());
        assert!(set_chain(&[0, 1, 3, 2, 4, 5, 6, 7, 8]).is_err());
        assert!(save_preset(50, "test").is_err());
        assert_eq!(preset_index("f03").unwrap(), 52);
    }
}
