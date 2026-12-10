//! Musical display telemetry derived from an audio position; it never schedules audio.
use serde::Serialize;
#[derive(Debug, Clone, Serialize)]
pub struct BeatClock {
    pub bar: Option<u32>,
    pub bars: Option<u32>,
    pub beat: Option<u32>,
    pub meter: u32,
    pub phase: f64,
    pub fraction: f64,
    pub running: bool,
}
pub fn beat_clock(
    position: f64,
    duration: f64,
    tempo: u32,
    meter: u32,
    running: bool,
    bars: Option<u32>,
) -> BeatClock {
    let mut clock = BeatClock {
        bar: None,
        bars: None,
        beat: None,
        meter: meter.max(1),
        phase: 0.,
        fraction: 0.,
        running: false,
    };
    if !position.is_finite() || !duration.is_finite() || duration <= 0. || tempo == 0 || meter == 0
    {
        return clock;
    }
    let position = position.clamp(0., duration);
    let mut beats = position * tempo as f64 / 60.;
    if position == duration {
        beats = (beats - 1e-9).max(0.);
    }
    let count = bars.filter(|n| *n > 0).unwrap_or_else(|| {
        ((duration * tempo as f64 / (60. * meter as f64) - 1e-4).ceil() as u32).max(1)
    });
    let whole = beats as u64;
    clock.bar = Some(count.min((whole / meter as u64 + 1) as u32));
    clock.bars = Some(count);
    clock.beat = Some((whole % meter as u64 + 1) as u32);
    clock.phase = beats - whole as f64;
    clock.fraction = position / duration;
    clock.running = running;
    clock
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn intro_end_retains_its_last_beat() {
        let c = beat_clock(4., 4., 120, 4, true, None);
        assert_eq!((c.bar, c.beat), (Some(2), Some(4)));
        assert!(c.phase > 0.99);
    }
    #[test]
    fn missing_audio_has_no_invented_position() {
        let c = beat_clock(0., 0., 120, 4, true, None);
        assert!(c.bar.is_none() && !c.running);
    }
}
