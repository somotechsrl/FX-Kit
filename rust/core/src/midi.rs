//! Bounded MIDI frame assembly shared by effect adapters.
use anyhow::{Result, bail};
#[derive(Default, Debug)]
pub struct MidiFrames {
    buffer: Vec<u8>,
}
impl MidiFrames {
    pub fn feed(&mut self, raw: &[u8]) -> Result<Vec<Vec<u8>>> {
        if raw.first() == Some(&0xf0) {
            self.buffer.clear();
        }
        if self.buffer.is_empty() && raw.first() != Some(&0xf0) {
            return Ok(vec![raw.to_vec()]);
        }
        if raw
            .first()
            .is_some_and(|b| (0x80..0xf0).contains(b) || *b >= 0xf8)
        {
            return Ok(vec![raw.to_vec()]);
        }
        if self.buffer.len() + raw.len() > 65536 {
            self.buffer.clear();
            bail!("MIDI response too long");
        }
        self.buffer.extend(raw);
        if self.buffer.last() == Some(&0xf7) {
            Ok(vec![std::mem::take(&mut self.buffer)])
        } else {
            Ok(vec![])
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn realtime_does_not_break_sysex() {
        let mut f = MidiFrames::default();
        assert!(f.feed(&[0xf0, 0x52, 0]).unwrap().is_empty());
        assert_eq!(f.feed(&[0xf8]).unwrap(), vec![vec![0xf8]]);
        assert_eq!(
            f.feed(&[0x6e, 0xf7]).unwrap(),
            vec![vec![0xf0, 0x52, 0, 0x6e, 0xf7]]
        );
    }
    #[test]
    fn oversized_reply_is_reset() {
        let mut f = MidiFrames::default();
        f.feed(&[0xf0]).unwrap();
        assert!(f.feed(&vec![0; 65536]).is_err());
        assert!(f.feed(&[0xf0]).unwrap().is_empty());
    }
}
