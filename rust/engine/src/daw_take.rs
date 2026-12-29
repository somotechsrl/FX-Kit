//! One take for a DAW: the backing plays and the performance is recorded on a single
//! sample timeline. The round trip through the card is removed, so the first recorded
//! frame is what the player heard and played on the first beat.
use crate::jack_audio::{Alive, f32_load, f32_store, peak_max};
use anyhow::{Context, Result, ensure};
use jack::{AudioIn, AudioOut, Client, ClientOptions, Control, LatencyType, ProcessScope};
use std::sync::{
    Arc,
    atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering},
};

/// The musical request; lengths follow the tempo without accumulating rounding.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Grid {
    pub rate: u32,
    pub tempo: f64,
    /// Beats in a bar.
    pub meter: u32,
    pub bars: u32,
    pub count_in: u32,
}
impl Grid {
    pub fn check(&self, max_seconds: u32) -> Result<()> {
        ensure!(
            self.rate > 0 && self.tempo.is_finite() && (20. ..=400.).contains(&self.tempo),
            "BPM non validi"
        );
        ensure!((1..=32).contains(&self.meter), "Metro non valido");
        ensure!(self.count_in <= 4, "Conteggio non valido");
        ensure!(
            self.bars > 0 && self.length() <= max_seconds as usize * self.rate as usize,
            "La ripresa supera la durata massima"
        );
        Ok(())
    }
    fn frames(&self, beats: u64) -> usize {
        (beats as f64 * f64::from(self.rate) * 60. / self.tempo).round() as usize
    }
    /// Frames of the recorded bars.
    pub fn length(&self) -> usize {
        self.frames(u64::from(self.bars) * u64::from(self.meter))
    }
    /// Frames of the count-in before them.
    pub fn intro(&self) -> usize {
        self.frames(u64::from(self.count_in) * u64::from(self.meter))
    }
    /// Count-in clicks, the first of each bar higher and louder.
    fn clicks(&self) -> Vec<f32> {
        let mut out = vec![0.; self.intro()];
        let rate = f64::from(self.rate);
        for beat in 0..u64::from(self.count_in * self.meter) {
            let accent = beat % u64::from(self.meter) == 0;
            let (pitch, level) = if accent { (1760., 0.5) } else { (1320., 0.3) };
            for (i, sample) in out[self.frames(beat)..]
                .iter_mut()
                .take((rate * 0.03) as usize)
                .enumerate()
            {
                let t = i as f64 / rate;
                *sample =
                    (level * (-t * 150.).exp() * (std::f64::consts::TAU * pitch * t).sin()) as f32;
            }
        }
        out
    }
}

pub struct TakeState {
    playing: AtomicBool,
    finished: AtomicBool,
    alive: Arc<AtomicBool>,
    /// Frames of the timeline already played, count-in included.
    position: AtomicU64,
    /// Frames between a beat leaving the player and its performance coming back.
    round_trip: AtomicU64,
    gain: AtomicU32,
    peak: AtomicU32,
}
struct Processor {
    input: [jack::Port<AudioIn>; 2],
    output: [jack::Port<AudioOut>; 2],
    clicks: Vec<f32>,
    base: Vec<[f32; 2]>,
    /// Allocated and touched before the client starts: nothing is allocated here.
    take: Vec<[f32; 2]>,
    recorded: usize,
    at: usize,
    gain: f32,
    step: f32,
    state: Arc<TakeState>,
}
impl jack::ProcessHandler for Processor {
    fn process(&mut self, _: &Client, scope: &ProcessScope) -> Control {
        let [left, right] = self.input.each_ref().map(|p| p.as_slice(scope));
        let [a, b] = &mut self.output;
        let (out_left, out_right) = (a.as_mut_slice(scope), b.as_mut_slice(scope));
        if !self.state.playing.load(Ordering::Acquire) {
            out_left.fill(0.);
            out_right.fill(0.);
            return Control::Continue;
        }
        let first = self.clicks.len() + self.state.round_trip.load(Ordering::Acquire) as usize;
        let target = f32_load(&self.state.gain);
        let mut peak = 0f32;
        for i in 0..left.len() {
            self.gain += (target - self.gain).clamp(-self.step, self.step);
            // The count-in keeps its level when the backing is turned down.
            let sample = match self.clicks.get(self.at) {
                Some(click) => [*click; 2],
                None => self
                    .base
                    .get(self.at - self.clicks.len())
                    .map_or([0.; 2], |s| s.map(|v| v * self.gain)),
            };
            out_left[i] = sample[0];
            out_right[i] = sample[1];
            if self.at >= first && self.recorded < self.take.len() {
                self.take[self.recorded] = [left[i], right[i]];
                self.recorded += 1;
                peak = peak.max(left[i].abs()).max(right[i].abs());
            }
            self.at += 1;
        }
        peak_max(&self.state.peak, peak);
        self.state.position.store(self.at as u64, Ordering::Release);
        if self.recorded == self.take.len() {
            self.state.finished.store(true, Ordering::Release);
        }
        Control::Continue
    }
}

pub struct Take {
    active: Option<jack::AsyncClient<Alive, Processor>>,
    ports: [jack::Port<jack::Unowned>; 4],
    pub state: Arc<TakeState>,
    pub grid: Grid,
    pub name: String,
}
impl Take {
    /// Opens the client, still silent, so that its ports can be connected.
    pub fn new(name: &str, grid: Grid, mut base: Vec<[f32; 2]>, max_seconds: u32) -> Result<Self> {
        grid.check(max_seconds)?;
        let (client, _) = Client::new(
            name,
            ClientOptions::NO_START_SERVER | ClientOptions::USE_EXACT_NAME,
        )?;
        ensure!(client.sample_rate() == grid.rate, "Frequenza JACK cambiata");
        base.truncate(grid.length());
        let input = [
            client.register_port("input_1", AudioIn::default())?,
            client.register_port("input_2", AudioIn::default())?,
        ];
        let output = [
            client.register_port("output_1", AudioOut::default())?,
            client.register_port("output_2", AudioOut::default())?,
        ];
        let ports = [
            input[0].clone_unowned(),
            input[1].clone_unowned(),
            output[0].clone_unowned(),
            output[1].clone_unowned(),
        ];
        let state = Arc::new(TakeState {
            playing: AtomicBool::new(false),
            finished: AtomicBool::new(false),
            alive: Arc::new(AtomicBool::new(true)),
            position: AtomicU64::new(0),
            round_trip: AtomicU64::new(0),
            gain: AtomicU32::new(1f32.to_bits()),
            peak: AtomicU32::new(0),
        });
        let process = Processor {
            input,
            output,
            clicks: grid.clicks(),
            base,
            // A value other than zero makes the system hand over every page now.
            take: vec![[f32::MIN_POSITIVE; 2]; grid.length()],
            recorded: 0,
            at: 0,
            gain: 1.,
            step: 1. / (grid.rate as f32 * 0.02),
            state: state.clone(),
        };
        let active = client.activate_async(Alive(state.alive.clone()), process)?;
        Ok(Self {
            active: Some(active),
            ports,
            state,
            grid,
            name: name.into(),
        })
    }
    /// Input and output delay reported by JACK for the ports as connected now. Paths that
    /// end nowhere report zero, so the longest one is the path through the card.
    pub fn latency(&self) -> (u32, u32) {
        let [a, b, c, d] = &self.ports;
        let longest = |ports: [&jack::Port<jack::Unowned>; 2], mode| {
            ports
                .map(|p| p.get_latency_range(mode).1)
                .into_iter()
                .max()
                .unwrap_or(0)
        };
        (
            longest([a, b], LatencyType::Capture),
            longest([c, d], LatencyType::Playback),
        )
    }
    /// Starts the count-in. `adjust` adds the delay JACK cannot know, in frames.
    pub fn start(&self, adjust: i32) -> Result<()> {
        ensure!(self.alive(), "JACK non disponibile");
        ensure!(
            !self.state.playing.load(Ordering::Acquire),
            "Ripresa già avviata"
        );
        let (input, output) = self.latency();
        let round_trip = (i64::from(input) + i64::from(output) + i64::from(adjust)).max(0);
        self.state
            .round_trip
            .store(round_trip as u64, Ordering::Release);
        self.state.playing.store(true, Ordering::Release);
        Ok(())
    }
    pub fn rate(&self) -> u32 {
        self.grid.rate
    }
    pub fn gain(&self, value: f64) {
        if value.is_finite() {
            f32_store(&self.state.gain, value.clamp(0., 2.) as f32);
        }
    }
    pub fn alive(&self) -> bool {
        self.state.alive.load(Ordering::Relaxed)
    }
    pub fn finished(&self) -> bool {
        self.state.finished.load(Ordering::Acquire)
    }
    /// Beats since the first recorded one; negative during the count-in.
    pub fn beat(&self) -> f64 {
        let frames = self.state.position.load(Ordering::Acquire) as f64 - self.grid.intro() as f64;
        frames / f64::from(self.grid.rate) * self.grid.tempo / 60.
    }
    pub fn peak_db(&self) -> f64 {
        fx_kit_core::audio::gain_db(
            f32::from_bits(self.state.peak.swap(0, Ordering::Relaxed)) as f64
        )
    }
    /// Closes the client and returns the whole bars, stereo and interleaved.
    pub fn finish(mut self) -> Result<crate::loop_audio::Audio> {
        ensure!(self.finished(), "Ripresa non completata");
        let (_, _, process) = self
            .active
            .take()
            .context("Ripresa già chiusa")?
            .deactivate()?;
        Ok(crate::loop_audio::Audio {
            rate: self.grid.rate,
            samples: process.take.into_flattened(),
        })
    }
}
impl Drop for Take {
    fn drop(&mut self) {
        if let Some(active) = self.active.take() {
            let _ = active.deactivate();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    const GRID: Grid = Grid {
        rate: 48_000,
        tempo: 120.,
        meter: 4,
        bars: 2,
        count_in: 1,
    };

    #[test]
    fn a_take_is_whole_bars_after_its_count() {
        assert_eq!((GRID.intro(), GRID.length()), (96_000, 192_000));
        // 97 BPM: 24 beats of 29690.72… frames, rounded once and not at every beat.
        let odd = Grid {
            tempo: 97.,
            meter: 3,
            bars: 8,
            ..GRID
        };
        assert_eq!(odd.length(), 712_577);
        for (grid, seconds) in [
            (Grid { tempo: 0., ..GRID }, 300),
            (
                Grid {
                    tempo: f64::NAN,
                    ..GRID
                },
                300,
            ),
            (Grid { bars: 0, ..GRID }, 300),
            (Grid { meter: 0, ..GRID }, 300),
            (
                Grid {
                    count_in: 5,
                    ..GRID
                },
                300,
            ),
            (Grid { bars: 2, ..GRID }, 3),
        ] {
            assert!(grid.check(seconds).is_err(), "{grid:?}");
        }
        GRID.check(4).unwrap();
    }
    #[test]
    fn the_count_marks_each_beat_and_accents_the_bar() {
        let clicks = GRID.clicks();
        let peak = |beat: usize| {
            clicks[beat * 24_000..][..1_440]
                .iter()
                .fold(0f32, |m, v| m.max(v.abs()))
        };
        assert!(peak(0) > peak(1) * 1.3 && peak(1) > 0.1);
        assert!((1..4).all(|b| {
            clicks[b * 24_000 - 2_000..b * 24_000]
                .iter()
                .all(|v| *v == 0.)
        }));
        assert!(
            Grid {
                count_in: 0,
                ..GRID
            }
            .clicks()
            .is_empty()
        );
    }
}
