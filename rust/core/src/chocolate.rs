//! M-Vave Chocolate (standard USB, "SINCO") Custom CC settings over SysEx.
//!
//! Protocol facts: <https://github.com/cbix/mvave-chocolate-sysex>. The first
//! 1009-byte settings region is read back; only the documented Custom CC
//! fields 0..9 are ever written: mode, channel and four CC/latch pairs.
use anyhow::{Result, bail, ensure};

pub const DISCOVERY: [u8; 10] = [0xf0, 0x00, 0x32, 0x45, 0x00, 0x00, 0x00, 0x40, 0x7f, 0xf7];
pub const READ: [u8; 20] = [
    0xf0, 0x00, 0x32, 0x0d, 0x41, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x10, 0x7e, 0x00,
    0x00, 0x07, 0x00, 0xf7,
];
pub const DISCOVERY_REPLY: [u8; 5] = [0xf0, 0x00, 0x32, 0x45, 0x58];
pub const READ_REPLY: [u8; 5] = [0xf0, 0x00, 0x32, 0x0d, 0x49];
pub const WRITE_ACK: [u8; 5] = [0xf0, 0x00, 0x32, 0x01, 0x08];
/// Custom CC mode 7, channel 1, A..D = CC80..83 momentary (127 press, 0 release).
pub const FX_KIT_PROFILE: [(usize, u8); 10] = [
    (0, 7),
    (1, 0),
    (2, 80),
    (3, 0),
    (4, 81),
    (5, 0),
    (6, 82),
    (7, 0),
    (8, 83),
    (9, 0),
];

pub fn write_message(address: usize, value: u8) -> Result<Vec<u8>> {
    ensure!(address <= 9, "Solo i campi Custom CC 0..9 sono scrivibili");
    let limit = match address {
        0 => 11,
        1 => 15,
        a if a % 2 == 1 => 1,
        _ => 127,
    };
    ensure!(value <= limit, "Valore Custom CC non valido");
    let (a, v) = (address as u8, value);
    let data = [0, 50, 9, 73, 0, 0, 0, 2, a, 0, 0, 0, 16, 0, 0, 0, v];
    let sum: i32 = data.iter().map(|b| i32::from(*b)).sum();
    let checksum = (0x28a - sum - i32::from(a) - i32::from(v)) & 0x3fff;
    let mut message = vec![0xf0];
    message.extend(data);
    message.extend([(checksum & 127) as u8, (checksum >> 7) as u8, 0xf7]);
    Ok(message)
}

/// The settings region carried by a read reply, unpacked from 7-bit groups.
pub fn unpack_reply(frame: &[u8]) -> Result<Vec<u8>> {
    if frame.len() != 1173
        || !frame.starts_with(&READ_REPLY)
        || frame[8..13] != [2, 0, 0, 0, 0]
        || frame.last() != Some(&0xf7)
    {
        bail!("Risposta del Chocolate non supportata: nessuna impostazione scritta");
    }
    ensure!(
        frame[1..frame.len() - 1].iter().all(|v| *v <= 127),
        "Dati SysEx non validi"
    );
    let mut output = Vec::with_capacity(1009);
    let (mut acc, mut bits) = (0u32, 0);
    for value in &frame[17..frame.len() - 3] {
        acc |= u32::from(*value) << bits;
        bits += 7;
        while bits >= 8 {
            output.push((acc & 255) as u8);
            acc >>= 8;
            bits -= 8;
        }
    }
    if bits > 0 {
        output.push((acc & 255) as u8);
    }
    ensure!(
        output.len() == 1009,
        "Lunghezza impostazioni Chocolate inattesa"
    );
    Ok(output)
}

/// Mode, channel and switch CCs in a short readable form.
pub fn summary(blob: &[u8]) -> String {
    let switches: Vec<String> = (0..4)
        .map(|i| {
            format!(
                "{} CC{}{}",
                ["A", "B", "C", "D"][i],
                blob[2 + i * 2],
                if blob[3 + i * 2] == 1 { " latch" } else { "" }
            )
        })
        .collect();
    format!(
        "modo {} · canale {} · {}",
        blob[0],
        blob[1] + 1,
        switches.join(" · ")
    )
}

pub fn matches_profile(blob: &[u8]) -> bool {
    FX_KIT_PROFILE.iter().all(|(a, v)| blob.get(*a) == Some(v))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn write_messages_carry_the_documented_checksum() {
        // Same bytes as the verified TSMA Python implementation.
        assert_eq!(
            write_message(2, 80).unwrap(),
            vec![
                0xf0, 0, 50, 9, 73, 0, 0, 0, 2, 2, 0, 0, 0, 16, 0, 0, 0, 80, 80, 2, 0xf7
            ]
        );
        assert!(write_message(10, 0).is_err());
        assert!(write_message(3, 2).is_err());
        assert!(write_message(0, 12).is_err());
    }
    #[test]
    fn replies_unpack_into_the_settings_region() {
        let mut blob = vec![0u8; 1009];
        for (a, v) in FX_KIT_PROFILE {
            blob[a] = v;
        }
        let mut packed = vec![];
        let (mut acc, mut bits) = (0u32, 0);
        for byte in &blob {
            acc |= u32::from(*byte) << bits;
            bits += 8;
            while bits >= 7 {
                packed.push((acc & 127) as u8);
                acc >>= 7;
                bits -= 7;
            }
        }
        // The device sends 1153 groups: the last byte keeps only seven bits.
        packed.truncate(1153);
        let mut frame = READ_REPLY.to_vec();
        frame.extend([0, 0, 0, 2, 0, 0, 0, 0, 0, 0, 0, 0]);
        frame.extend(&packed);
        frame.extend([0, 0, 0xf7]);
        assert_eq!(frame.len(), 1173);
        let unpacked = unpack_reply(&frame).unwrap();
        assert_eq!(unpacked, blob);
        assert!(matches_profile(&unpacked));
        assert_eq!(
            summary(&unpacked),
            "modo 7 · canale 1 · A CC80 · B CC81 · C CC82 · D CC83"
        );
        frame[20] = 0x80;
        assert!(unpack_reply(&frame).is_err());
    }
}
