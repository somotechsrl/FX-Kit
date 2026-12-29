//! The loops which IntervalsMaster imports in its DAW: one file for each, or a
//! single one which sounds as they do here.
use crate::loop_audio::{self, Audio};
use anyhow::{Result, ensure};
use std::path::{Path, PathBuf};

pub const MAX_DELAY_MS: f64 = 100.;
/// What IntervalsMaster accepts for one file.
const LONGEST: f64 = 120.;
const RATE: u32 = 48_000;
/// The number under which a single file with every loop is delivered.
const MERGED: u16 = 0;

/// The audio of a loop with its volume and position in FX-Kit.
#[derive(Debug, Clone)]
pub struct Part {
    pub number: u16,
    pub wav: PathBuf,
    pub db: f64,
    /// From -100, left, to 100, right.
    pub pan: f64,
}
/// An import being prepared: the engine saves one loop at a time.
#[derive(Debug)]
pub struct Parcel {
    pub import: i64,
    pub missing: Vec<u16>,
    pub parts: Vec<Part>,
    pub merged: bool,
    pub delay_ms: f64,
}
impl Drop for Parcel {
    fn drop(&mut self) {
        for part in &self.parts {
            let _ = std::fs::remove_file(&part.wav);
        }
    }
}

pub fn check_delay(ms: f64) -> Result<()> {
    ensure!(
        (-MAX_DELAY_MS..=MAX_DELAY_MS).contains(&ms),
        "Correzione non valida"
    );
    Ok(())
}

impl Parcel {
    /// Writes the files to be delivered; slow, so never on the engine thread.
    pub fn pack(self, outbox: &Path) -> Result<()> {
        std::fs::create_dir_all(outbox)?;
        let read = |part: &Part| -> Result<Audio> {
            // One second more, so that a loop too long is refused and not cut.
            let mut audio = loop_audio::read(&part.wav, LONGEST + 1.)?;
            ensure!(
                audio.frames() > 0 && audio.frames() as f64 <= LONGEST * f64::from(audio.rate),
                "Loop {} · supera i 120 secondi accettati da IntervalsMaster",
                part.number
            );
            earlier(&mut audio, self.delay_ms);
            loop_audio::resample(audio, RATE)
        };
        let send = |number, audio: &Audio| {
            let file = crate::link::outgoing(outbox, self.import, number);
            // It appears under its name only when it is complete.
            let partial = file.with_extension("part");
            loop_audio::write(&partial, audio, loop_audio::DELIVERY)?;
            std::fs::rename(partial, file)?;
            Ok(())
        };
        if !self.merged {
            return self
                .parts
                .iter()
                .try_for_each(|part| send(part.number, &read(part)?));
        }
        let sounds = self.parts.iter().map(read).collect::<Result<Vec<_>>>()?;
        send(MERGED, &merge(&self.parts, &sounds)?)
    }
}

/// Removes a delay from a loop: what comes before its start is its own end.
fn earlier(audio: &mut Audio, ms: f64) {
    let frames = audio.frames() as i64;
    let by = (ms * f64::from(audio.rate) / 1000.).round() as i64;
    audio
        .samples
        .rotate_left(by.rem_euclid(frames) as usize * 2);
}

/// The frames after which all the loops start again together, when they are few
/// repetitions of the longest; otherwise the longest one.
fn span(lengths: &[usize]) -> usize {
    let longest = lengths.iter().copied().max().unwrap_or(0);
    // A loop recorded on the beat may differ by a few milliseconds.
    let whole = |total: usize, length: usize| {
        let times = (total as f64 / length as f64).round();
        (total as f64 - times * length as f64).abs() <= times * f64::from(RATE) * 0.005
    };
    (1..=4)
        .map(|times| times * longest)
        .take_while(|total| *total as f64 <= LONGEST * f64::from(RATE))
        .find(|total| lengths.iter().all(|length| whole(*total, *length)))
        .unwrap_or(longest)
}

/// How much of a channel at `position` (0 left, 1 right) reaches the two sides,
/// with the law of SooperLooper: 3 dB less in the centre.
fn sides(position: f64) -> [f32; 2] {
    let scale = 2. - 4. * 10f64.powf(-3. / 20.);
    [1. - position, position].map(|side| (side * (scale * side + 1. - scale)) as f32)
}

fn merge(parts: &[Part], sounds: &[Audio]) -> Result<Audio> {
    let lengths: Vec<_> = sounds.iter().map(Audio::frames).collect();
    let total = span(&lengths);
    ensure!(total > 0, "Il loop è vuoto");
    let mut samples = vec![0f32; total * 2];
    for (part, sound) in parts.iter().zip(sounds) {
        let gain = 10f64.powf(part.db / 20.) as f32;
        let (first, second) = fx_kit_core::controls::pan_positions(part.pan)?;
        let (first, second) = (sides(first), sides(second));
        // Every repetition starts on its beat, whatever the few frames of difference.
        let length = sound.frames();
        let times = (total as f64 / length as f64).round().max(1.);
        let exact = total as f64 / times;
        let step = if (exact - length as f64).abs() <= f64::from(RATE) * 0.005 {
            exact
        } else {
            length as f64
        };
        for (at, frame) in samples.as_chunks_mut::<2>().0.iter_mut().enumerate() {
            let inside = at - ((at as f64 / step).floor() * step).round() as usize;
            let Some([a, b]) = sound.samples.as_chunks::<2>().0.get(inside) else {
                continue;
            };
            for side in 0..2 {
                frame[side] += gain * (a * first[side] + b * second[side]);
            }
        }
    }
    let peak = samples.iter().fold(0f32, |peak, v| peak.max(v.abs()));
    ensure!(peak.is_finite(), "Audio del loop non valido");
    if peak > 1. {
        samples.iter_mut().for_each(|v| *v /= peak);
    }
    Ok(Audio {
        rate: RATE,
        samples,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone(frames: usize, level: f32) -> Audio {
        Audio {
            rate: RATE,
            samples: (0..frames)
                .flat_map(|n| if n == 0 { [1., 1.] } else { [level, level] })
                .collect(),
        }
    }
    fn part(number: u16, db: f64, pan: f64) -> Part {
        Part {
            number,
            wav: PathBuf::new(),
            db,
            pan,
        }
    }

    #[test]
    fn a_delay_is_removed_from_a_loop_without_losing_its_end() {
        let ramp = || Audio {
            rate: RATE,
            samples: (0..9_600).flat_map(|n| [n as f32, -(n as f32)]).collect(),
        };
        let (mut early, mut late) = (ramp(), ramp());
        earlier(&mut early, 10.);
        earlier(&mut late, -10.);
        assert_eq!(early.samples[..2], [480., -480.]);
        assert_eq!(early.samples[9_120 * 2..9_120 * 2 + 2], [0., 0.]);
        assert_eq!(late.samples[..2], [9_120., -9_120.]);
        assert_eq!((early.frames(), late.frames()), (9_600, 9_600));
        // A loop shorter than the correction only turns more than once.
        let mut short = tone(100, 0.);
        earlier(&mut short, 100.);
        assert_eq!(short.samples[..2], [1., 1.]);
        assert!(check_delay(100.5).is_err() && check_delay(f64::NAN).is_err());
    }
    #[test]
    fn loops_of_different_lengths_meet_at_their_common_end() {
        assert_eq!(span(&[96_000, 192_000]), 192_000);
        assert_eq!(span(&[144_000, 192_000]), 576_000);
        assert_eq!(span(&[96_100, 192_000]), 192_000);
        assert_eq!(span(&[100_000, 173_111]), 173_111);
        // Not beyond what the site accepts.
        assert_eq!(span(&[3_600_000, 2_400_000]), 3_600_000);
    }
    #[test]
    fn a_single_file_keeps_volume_position_and_beats() {
        let sounds = [tone(48_000, 0.), tone(24_010, 0.)];
        let mixed = merge(&[part(1, -6., -100.), part(2, 0., 100.)], &sounds).unwrap();
        assert_eq!(mixed.frames(), 48_000);
        let at = |frame: usize| [mixed.samples[frame * 2], mixed.samples[frame * 2 + 1]];
        // Both channels of a loop on one side add up: 2 at the loudest, brought to 1.
        assert!((at(0)[1] - 1.).abs() < 1e-6 && (at(0)[0] - 0.501_187).abs() < 1e-4);
        // The second repetition is on its beat and not ten frames late.
        assert!((at(24_000)[1] - 1.).abs() < 1e-6 && at(24_000)[0] == 0.);
        assert_eq!(at(24_010), [0., 0.]);
        // A centred stereo loop stays as it is.
        let same = merge(&[part(1, 0., 0.)], &[tone(4_800, 0.25)]).unwrap();
        assert_eq!(same.samples, tone(4_800, 0.25).samples);
        assert!((sides(0.5)[0] - 0.707_9).abs() < 1e-3);
    }
    #[test]
    fn a_parcel_becomes_files_for_the_site_and_leaves_no_scratch() {
        let dir = tempfile::tempdir().unwrap();
        let outbox = dir.path().join("outbox");
        let parcel = |seconds: usize, merged| {
            let parts = [1, 4].map(|number| {
                let wav = dir.path().join(format!("{number}.wav"));
                let audio = tone(RATE as usize * seconds, 0.1);
                loop_audio::write(&wav, &audio, loop_audio::FORMATS[0].2).unwrap();
                Part {
                    wav,
                    ..part(number, 0., 0.)
                }
            });
            Parcel {
                import: 7,
                missing: vec![],
                parts: parts.into(),
                merged,
                delay_ms: 0.,
            }
        };
        let sent = || {
            let mut names: Vec<_> = std::fs::read_dir(&outbox)
                .unwrap()
                .map(|e| e.unwrap().file_name().into_string().unwrap())
                .map(|name| name.rsplit_once('-').unwrap().0.to_owned())
                .collect();
            names.sort();
            names
        };
        parcel(1, false).pack(&outbox).unwrap();
        assert_eq!(sent(), ["7-1", "7-4"]);
        parcel(1, true).pack(&outbox).unwrap();
        assert_eq!(sent(), ["7-0", "7-1", "7-4"]);
        assert!(parcel(121, false).pack(&outbox).is_err());
        assert_eq!(std::fs::read_dir(dir.path()).unwrap().count(), 1);
    }
}
