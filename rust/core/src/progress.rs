//! Display interpolation only: never drives audio transport or MIDI clocks.
#[derive(Debug, Default, Clone)]
pub struct LoopProgress {
    pub value: f64,
    fraction: f64,
    duration: f64,
    running: bool,
    sample_at: f64,
    draw_at: f64,
}
impl LoopProgress {
    pub fn moving(&self, now: f64) -> bool {
        self.running && now < self.sample_at + 0.3
    }
    pub fn advance(&mut self, now: f64) -> f64 {
        if !self.running {
            return self.value;
        }
        let until = now.min(self.sample_at + 0.3);
        let elapsed = (until - self.draw_at).max(0.);
        if elapsed > 0. {
            let step = elapsed / self.duration;
            let predicted = self.value + step;
            let target = self.fraction + (until - self.sample_at) / self.duration;
            let error = (target - predicted + 0.5).rem_euclid(1.) - 0.5;
            let correction = (error * (1. - (-elapsed / 0.15).exp())).clamp(-step / 2., step / 2.);
            self.value = (predicted + correction).rem_euclid(1.);
        }
        self.draw_at = self.draw_at.max(until);
        self.value
    }
    pub fn update(&mut self, fraction: f64, duration: f64, running: bool, now: f64) {
        if !fraction.is_finite() || !duration.is_finite() || !now.is_finite() {
            return;
        }
        let running = running && duration > 0.;
        self.advance(now);
        let mut reset = running != self.running || duration != self.duration;
        if running && !reset && fraction != self.fraction {
            let error = (fraction - self.value + 0.5).rem_euclid(1.) - 0.5;
            reset = error.abs() * duration > 0.3;
        }
        if reset || !running {
            self.value = fraction;
        }
        if reset || fraction != self.fraction || !running {
            self.sample_at = now;
            self.draw_at = now;
        }
        self.fraction = fraction;
        self.duration = duration;
        self.running = running;
    }
}
pub fn record_waiting(ready: bool, state: i32, intro_pending: bool, record_pending: bool) -> bool {
    ready && !matches!(state, 2 | 3 | 5) && (state == 1 || intro_pending || record_pending)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stale_telemetry_stops() {
        let mut p = LoopProgress::default();
        p.update(0.2, 4., true, 0.);
        for n in 1..=10 {
            p.update(0.2, 4., true, n as f64 / 10.);
        }
        assert!(!p.moving(1.));
        assert!((p.advance(2.) - 0.275).abs() < 1e-12);
    }
    #[test]
    fn seek_is_immediate() {
        let mut p = LoopProgress::default();
        p.update(0.1, 8., true, 0.);
        p.update(0.6, 8., true, 0.1);
        assert_eq!(p.value, 0.6);
    }
}
