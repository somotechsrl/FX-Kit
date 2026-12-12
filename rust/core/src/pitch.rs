//! FFT-accelerated YIN, using the same thresholds as the existing audio tuner.
use rustfft::{FftPlanner, num_complex::Complex};
use serde::{Deserialize, Serialize};
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Pitch {
    pub frequency: f64,
    pub confidence: f64,
    pub level_db: f64,
    pub note: String,
    pub octave: i32,
    pub cents: f64,
    pub held: bool,
}
pub fn detect(samples: &[f64], rate: f64, minimum: f64, maximum: f64) -> Option<Pitch> {
    if !rate.is_finite()
        || rate <= 0.
        || minimum <= 0.
        || maximum <= minimum
        || samples.len() < (rate / minimum * 2.) as usize
        || samples.iter().any(|v| !v.is_finite())
    {
        return None;
    }
    let n = samples.len();
    let mean = samples.iter().sum::<f64>() / n as f64;
    let data: Vec<_> = samples.iter().map(|v| v - mean).collect();
    let rms = (data.iter().map(|v| v * v).sum::<f64>() / n as f64).sqrt();
    if rms < 0.0007 {
        return None;
    }
    let last = (n / 2).min((rate / minimum) as usize);
    let first = 2usize.max((rate / maximum) as usize);
    if first >= last {
        return None;
    }
    let size = (2 * n).next_power_of_two();
    let mut planner = FftPlanner::new();
    let mut spectrum = vec![Complex::new(0., 0.); size];
    for (i, v) in data.iter().enumerate() {
        spectrum[i].re = *v;
    }
    planner.plan_fft_forward(size).process(&mut spectrum);
    for v in &mut spectrum {
        *v = Complex::new(v.norm_sqr(), 0.);
    }
    planner.plan_fft_inverse(size).process(&mut spectrum);
    let mut energy = Vec::with_capacity(n + 1);
    energy.push(0.);
    for v in &data {
        energy.push(energy.last().copied().unwrap() + v * v);
    }
    let mut normalized = vec![1.; last + 1];
    let mut sum = 0.;
    for lag in 1..=last {
        let difference =
            (energy[n - lag] + energy[n] - energy[lag] - 2. * spectrum[lag].re / size as f64)
                .max(0.);
        sum += difference;
        normalized[lag] = difference * lag as f64 / sum.max(1e-20);
    }
    let mut lag = (first..last).find(|i| normalized[*i] < 0.15)?;
    while lag < last && normalized[lag + 1] < normalized[lag] {
        lag += 1;
    }
    if lag >= last {
        return None;
    }
    let denominator = normalized[lag - 1] - 2. * normalized[lag] + normalized[lag + 1];
    let refined = lag as f64
        + if denominator.abs() > 1e-12 {
            0.5 * (normalized[lag - 1] - normalized[lag + 1]) / denominator
        } else {
            0.
        };
    let frequency = rate / refined;
    Some(note(frequency, 1. - normalized[lag], 20. * rms.log10()))
}
fn note(frequency: f64, confidence: f64, level_db: f64) -> Pitch {
    let value = 69. + 12. * (frequency / 440.).log2();
    let midi = value.round_ties_even() as i32;
    let names = [
        "C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B",
    ];
    Pitch {
        frequency,
        confidence,
        level_db,
        note: names[midi.rem_euclid(12) as usize].into(),
        octave: midi.div_euclid(12) - 1,
        cents: (value - midi as f64) * 100.,
        held: false,
    }
}
#[derive(Default)]
pub struct PitchTracker {
    history: Vec<f64>,
    last: Option<Pitch>,
    last_at: f64,
}
impl PitchTracker {
    pub fn reset(&mut self) {
        *self = Self::default();
    }
    pub fn update(&mut self, samples: &[f64], rate: f64, now: f64) -> Option<Pitch> {
        if let Some(mut found) = detect(samples, rate, 35., 1200.) {
            if self
                .history
                .last()
                .is_some_and(|last| (1200. * (found.frequency / last).log2()).abs() > 80.)
            {
                self.history.clear();
            }
            self.history.push(found.frequency);
            if self.history.len() > 3 {
                self.history.remove(0);
            }
            let mut values = self.history.clone();
            values.sort_by(f64::total_cmp);
            let frequency = if values.len() == 2 {
                (values[0] + values[1]) / 2.
            } else {
                values[values.len() / 2]
            };
            found = note(frequency, found.confidence, found.level_db);
            self.last = Some(found.clone());
            self.last_at = now;
            Some(found)
        } else if now - self.last_at <= 0.45 {
            self.last.clone().map(|mut p| {
                p.held = true;
                p
            })
        } else {
            self.reset();
            None
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn detects_guitar_notes_and_silence() {
        for frequency in [41.2, 82.41, 110., 220., 440., 880.] {
            let samples: Vec<_> = (0..8192)
                .map(|i| (i as f64 * frequency * std::f64::consts::TAU / 48000.).sin() * 0.1)
                .collect();
            let pitch = detect(&samples, 48000., 35., 1200.).unwrap();
            assert!(
                (1200. * (pitch.frequency / frequency).log2()).abs() < 2.,
                "{frequency}: {pitch:?}"
            );
        }
        assert!(detect(&[0.; 8192], 48000., 35., 1200.).is_none());
    }
}
