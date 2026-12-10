//! Zoom 7-bit patch decoding, CRC verification and effect parameter bit fields.
use anyhow::{Context as _, Result, ensure};
use serde::Serialize;
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Effect {
    pub slot: usize,
    pub id: u32,
    pub enabled: bool,
    pub values: Vec<u32>,
}
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Patch {
    pub name: String,
    pub effects: Vec<Effect>,
}
pub fn decode_patch(frame: &[u8], max_slots: usize) -> Result<Patch> {
    ensure!(
        frame.len() >= 15 && frame[4..7] == [0x64, 0x12, 1],
        "Invalid Zoom patch response"
    );
    let size = usize::from(frame[7]) + 128 * usize::from(frame[8]);
    ensure!((36..=16383).contains(&size), "Invalid Zoom patch size");
    let packed = &frame[9..frame.len() - 6];
    ensure!(
        packed.iter().all(|v| *v <= 127),
        "Invalid Zoom 7-bit encoding"
    );
    let mut data = Vec::with_capacity(size);
    for block in packed.chunks(8) {
        for (bit, value) in block[1..].iter().enumerate() {
            data.push(value | ((block[0] >> (6 - bit) & 1) << 7));
        }
    }
    data.truncate(size);
    ensure!(
        frame[frame.len() - 6..frame.len() - 1]
            .iter()
            .all(|v| *v <= 127)
            && frame[frame.len() - 2] <= 15,
        "Invalid Zoom checksum encoding"
    );
    let crc = frame[frame.len() - 6..frame.len() - 1]
        .iter()
        .enumerate()
        .fold(0u32, |acc, (i, b)| acc | (u32::from(*b) << (7 * i)));
    ensure!(
        data.len() == size && crc32fast::hash(&data) == crc ^ 0xffff_ffff,
        "Invalid Zoom patch checksum"
    );
    fn u32_at(data: &[u8], at: usize) -> Result<u32> {
        Ok(u32::from_le_bytes(
            data.get(at..at + 4)
                .context("Truncated patch field")?
                .try_into()?,
        ))
    }
    ensure!(
        data.starts_with(b"PTCF") && u32_at(&data, 8)? == 1,
        "Unsupported Zoom patch format"
    );
    let length = u32_at(&data, 4)? as usize;
    let count = u32_at(&data, 12)? as usize;
    ensure!(
        (36..=data.len()).contains(&length) && count <= max_slots,
        "Invalid Zoom effect chain"
    );
    let mut offset = 36 + count * 4;
    let mut records = None;
    while offset + 8 <= length {
        let tag = &data[offset..offset + 4];
        let len = u32_at(&data, offset + 4)? as usize;
        offset += 8;
        ensure!(len <= length - offset, "Incomplete Zoom patch block");
        if tag == b"EDTB" {
            records = Some(&data[offset..offset + len]);
        }
        offset += len;
    }
    let records = records.context("Missing Zoom effect records")?;
    ensure!(records.len() == 24 * count, "Incomplete Zoom effects");
    let mut effects = vec![];
    for (slot, record) in records.chunks(24).enumerate() {
        let value = u32_at(record, 0)?;
        let id = (value >> 1) & 0x1fff_ffff;
        if id == 0 || id == 1 {
            continue;
        }
        let mut shift = 30;
        let mut values = vec![];
        for width in [12, 12, 12, 12, 12, 8, 8, 8, 12, 12, 12, 12] {
            let mut value = 0;
            for bit in 0..width {
                let at = shift + bit;
                value |= u32::from((record[at / 8] >> (at % 8)) & 1) << bit;
            }
            values.push(value);
            shift += width;
        }
        effects.push(Effect {
            slot,
            id,
            enabled: value & 1 != 0,
            values,
        });
    }
    let name = data[26..36]
        .iter()
        .map(|b| {
            if b.is_ascii() {
                char::from(*b)
            } else {
                '\u{fffd}'
            }
        })
        .collect::<String>()
        .trim()
        .to_owned();
    Ok(Patch { name, effects })
}
