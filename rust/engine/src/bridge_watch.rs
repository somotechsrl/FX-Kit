//! Supervision of the zita-a2j/zita-j2a bridges. A bridge sometimes loses the
//! lock between the card clock and JACK: its resampling ratio swings and the
//! sound wavers until the bridge restarts. The detector reads the `-v` trace of
//! zita (`<error> <ratio> <n>` once a second) with the thresholds of the
//! desktop JACK monitor the user used before FX-Kit managed the bridges.
use std::collections::VecDeque;
use std::time::{Duration, Instant};

/// No verdict in the first seconds, while zita locks.
const WARMUP: Duration = Duration::from_secs(30);
/// A fault must last this long.
const SUSTAIN: Duration = Duration::from_secs(10);
/// Phase error, in samples, beyond which the bridge is out of sync.
const ERROR_SAMPLES: f64 = 64.0;
/// After a JACK hiccup zita recovers by itself: the error shrinks over 10-20
/// seconds, still beyond ERROR_SAMPLES. While it is at most this fraction of
/// the largest one within SUSTAIN, a restart would only add a gap.
const RECOVERING: f64 = 0.5;
/// Swing of the ratio within SUSTAIN, in ppm: an audible wavering.
const RATIO_SPAN_PPM: f64 = 1000.0;
/// Distance of the ratio from 1, in ppm: a clock no card has.
const RATIO_LIMIT_PPM: f64 = 10000.0;
/// Pause between two automatic restarts of the same bridge.
pub const COOLDOWN: Duration = Duration::from_secs(60);
/// At most this many automatic restarts per bridge within WINDOW.
pub const MAX_RESTARTS: usize = 3;
pub const WINDOW: Duration = Duration::from_secs(600);

/// `<error> <ratio> <n>`, the trace line of zita -v.
pub fn telemetry(line: &str) -> Option<(f64, f64)> {
    let mut parts = line.split_whitespace();
    let error = parts.next()?.parse::<f64>().ok()?;
    let ratio = parts.next()?.parse::<f64>().ok()?;
    parts.next()?.parse::<i64>().ok()?;
    parts.next().is_none().then_some((error, ratio))
}

pub struct Detector {
    started: Instant,
    samples: VecDeque<(Instant, f64)>,
    errors: VecDeque<(Instant, f64)>,
    bad_since: Option<Instant>,
    /// The excursion in progress: its start and its largest error.
    excursion: Option<(Instant, f64)>,
    report: Option<String>,
    invalid_since: Option<Instant>,
    last_sample: Option<Instant>,
    lost_sync: VecDeque<Instant>,
    timing_faults: VecDeque<Instant>,
}

impl Detector {
    pub fn new(started: Instant) -> Self {
        Self {
            started,
            samples: VecDeque::new(),
            errors: VecDeque::new(),
            bad_since: None,
            excursion: None,
            report: None,
            invalid_since: None,
            last_sample: None,
            lost_sync: VecDeque::new(),
            timing_faults: VecDeque::new(),
        }
    }

    /// A line for the log once an excursion of the error is over.
    pub fn take_report(&mut self) -> Option<String> {
        self.report.take()
    }

    /// The error now and the largest one of the current excursion.
    pub fn error(&self) -> (f64, f64) {
        (
            self.errors.back().map_or(0., |(_, e)| *e),
            self.excursion.map_or(0., |(_, peak)| peak),
        )
    }

    fn track(&mut self, error: f64, now: Instant) {
        self.errors.push_back((now, error.abs()));
        while self
            .errors
            .front()
            .is_some_and(|(t, _)| now.duration_since(*t) > SUSTAIN)
        {
            self.errors.pop_front();
        }
        if error.abs() > ERROR_SAMPLES {
            let (_, peak) = self.excursion.get_or_insert((now, 0.));
            *peak = peak.max(error.abs());
        } else if self
            .errors
            .iter()
            .rev()
            .take_while(|(t, _)| now.duration_since(*t) <= Duration::from_secs(2))
            .all(|(_, e)| *e <= ERROR_SAMPLES)
            && let Some((since, peak)) = self.excursion.take()
        {
            self.report = Some(format!(
                "fuori passo di {peak:.0} campioni, rientrato da solo in {} s",
                now.duration_since(since).as_secs()
            ));
        }
    }

    fn recovering(&self, error: f64) -> bool {
        let peak = self.errors.iter().fold(0f64, |peak, (_, e)| peak.max(*e));
        error.abs() <= peak * RECOVERING
    }

    /// Feeds one output line of zita; returns why the bridge must restart.
    pub fn feed(&mut self, line: &str, now: Instant) -> Option<&'static str> {
        let warming = now.duration_since(self.started) < WARMUP;
        let gap = |last: Option<Instant>| {
            last.is_none_or(|t| now.duration_since(t) > Duration::from_secs(2))
        };
        if let Some((error, ratio)) = telemetry(line) {
            if gap(self.last_sample) {
                self.samples.clear();
                self.errors.clear();
                self.bad_since = None;
                if !(error.is_finite() && ratio.is_finite()) {
                    self.invalid_since = None;
                }
            }
            self.last_sample = Some(now);
            if !(error.is_finite() && ratio.is_finite()) {
                self.samples.clear();
                self.bad_since = None;
                if warming {
                    self.invalid_since = None;
                    return None;
                }
                let since = *self.invalid_since.get_or_insert(now);
                return (now.duration_since(since) >= SUSTAIN)
                    .then_some("dati di sincronizzazione non validi");
            }
            self.invalid_since = None;
            if warming {
                return None;
            }
            self.track(error, now);
            self.samples.push_back((now, ratio));
            while self
                .samples
                .front()
                .is_some_and(|(t, _)| now.duration_since(*t) > SUSTAIN)
            {
                self.samples.pop_front();
            }
            let (low, high) = self
                .samples
                .iter()
                .fold((f64::MAX, f64::MIN), |(lo, hi), (_, r)| {
                    (lo.min(*r), hi.max(*r))
                });
            let span = (high - low) * 1e6;
            let enough = self.samples.front().is_some_and(|(t, _)| {
                now.duration_since(*t).as_secs_f64() >= SUSTAIN.as_secs_f64() * 0.8
            });
            // Repeated large excursions, not one transient still in the window.
            let mut crossings = 0;
            if span > RATIO_SPAN_PPM {
                let quarter = (high - low) * 0.25;
                let mut side = 0;
                for (_, r) in &self.samples {
                    let new = if *r <= low + quarter {
                        -1
                    } else if *r >= high - quarter {
                        1
                    } else {
                        0
                    };
                    if new != 0 {
                        if side != 0 && new != side {
                            crossings += 1;
                        }
                        side = new;
                    }
                }
            }
            let bad = error.abs() > ERROR_SAMPLES
                || (ratio - 1.0).abs() * 1e6 > RATIO_LIMIT_PPM
                || (enough && span > RATIO_SPAN_PPM && crossings >= 3);
            if !bad {
                self.bad_since = None;
                return None;
            }
            let since = *self.bad_since.get_or_insert(now);
            let swinging = enough && span > RATIO_SPAN_PPM && crossings >= 3;
            let lasting = now.duration_since(since) >= SUSTAIN;
            return (lasting && (swinging || !self.recovering(error)))
                .then_some("sincronizzazione instabile (suono ondeggiante)");
        }
        if warming {
            return None;
        }
        if line.contains("excessive timing errors") {
            return repeated(&mut self.timing_faults, now, Duration::from_secs(45))
                .then_some("errori di temporizzazione ripetuti");
        }
        // A return from silence or freewheel is not a fault.
        if line.contains("Starting synchronisation") && !gap(self.last_sample) {
            return repeated(&mut self.lost_sync, now, Duration::from_secs(30))
                .then_some("perdite di sincronizzazione ripetute");
        }
        None
    }
}

/// Records `now` and tells whether three events fell within `window`.
fn repeated(events: &mut VecDeque<Instant>, now: Instant, window: Duration) -> bool {
    events.push_back(now);
    while events
        .front()
        .is_some_and(|t| now.duration_since(*t) > window)
    {
        events.pop_front();
    }
    events.len() >= 3
}

/// Whether an automatic restart is allowed now, given the previous ones.
pub fn may_restart(history: &mut VecDeque<Instant>, now: Instant) -> bool {
    while history
        .front()
        .is_some_and(|t| now.duration_since(*t) > WINDOW)
    {
        history.pop_front();
    }
    history.len() < MAX_RESTARTS
        && history
            .back()
            .is_none_or(|t| now.duration_since(*t) >= COOLDOWN)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn feed_for(
        d: &mut Detector,
        start: Instant,
        from: u64,
        to: u64,
        line: impl Fn(u64) -> String,
    ) -> Option<&'static str> {
        (from..to).find_map(|s| d.feed(&line(s), start + Duration::from_secs(s)))
    }

    #[test]
    fn reads_the_zita_trace() {
        assert_eq!(telemetry("  -1.234  1.000012  0"), Some((-1.234, 1.000012)));
        assert!(telemetry("nan nan 0").is_some_and(|(e, _)| e.is_nan()));
        assert_eq!(telemetry("Starting synchronisation."), None);
    }

    #[test]
    fn a_steady_bridge_is_left_alone() {
        let start = Instant::now();
        let mut d = Detector::new(start);
        let ratio = |s: u64| format!("0.5 {} 0", 1.0 + (s % 3) as f64 * 20e-6);
        assert_eq!(feed_for(&mut d, start, 0, 120, ratio), None);
    }

    #[test]
    fn a_swinging_ratio_restarts_the_bridge() {
        let start = Instant::now();
        let mut d = Detector::new(start);
        let swing = |s: u64| {
            format!(
                "3.0 {} 0",
                if s.is_multiple_of(2) { 1.0012 } else { 0.9988 }
            )
        };
        assert_eq!(feed_for(&mut d, start, 0, 30, swing), None, "warm-up");
        assert!(feed_for(&mut d, start, 30, 60, swing).is_some());
    }

    /// The loop of zita after a hiccup, critically damped at 0.05 Hz.
    fn recovery(start: f64, seconds: f64) -> f64 {
        let x = 0.314 * seconds;
        start * (1. - x) * (-x).exp()
    }

    #[test]
    fn a_bridge_recovering_by_itself_is_left_alone() {
        for size in [256., 1000., 3000., 6000.] {
            let start = Instant::now();
            let mut d = Detector::new(start);
            let mut report = None;
            for quarter in 0..400u64 {
                let t = quarter as f64 / 4.;
                let error = if t < 40. {
                    0.2
                } else {
                    recovery(size, t - 40.)
                };
                let line = format!("{error:.3} 1.000010 200");
                let now = start + Duration::from_millis(quarter * 250);
                assert_eq!(d.feed(&line, now), None, "{size} samples, {t} s");
                report = report.or(d.take_report());
            }
            assert!(report.is_some_and(|r| r.contains("rientrato da solo")));
        }
    }

    #[test]
    fn a_bridge_stuck_out_of_sync_restarts() {
        let start = Instant::now();
        let mut d = Detector::new(start);
        let stuck = |s: u64| format!("{} 1.000010 200", if s < 40 { 0.2 } else { -900. });
        assert_eq!(feed_for(&mut d, start, 0, 49, stuck), None);
        assert!(feed_for(&mut d, start, 49, 55, stuck).is_some());
        assert_eq!(d.error(), (900., 900.));
    }

    #[test]
    fn repeated_lost_sync_restarts_the_bridge() {
        let start = Instant::now();
        let mut d = Detector::new(start);
        let mut verdict = None;
        for s in 30..40 {
            let now = start + Duration::from_secs(s);
            d.feed("0.1 1.0 0", now);
            if s % 3 == 0 {
                verdict = verdict.or(d.feed("Starting synchronisation.", now));
            }
        }
        assert!(verdict.is_some());
    }

    #[test]
    fn restarts_are_limited() {
        let start = Instant::now();
        let mut history = VecDeque::new();
        let mut done = 0;
        for s in (0..600).step_by(10) {
            let now = start + Duration::from_secs(s);
            if may_restart(&mut history, now) {
                history.push_back(now);
                done += 1;
            }
        }
        assert_eq!(done, MAX_RESTARTS);
    }
}
