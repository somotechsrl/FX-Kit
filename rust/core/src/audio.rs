//! Shared values are kept at calculation precision. Formatting happens only here.
pub const MAX_GAIN_DB: f64 = 6.;
pub fn gain_db(gain: f64) -> f64 {
    if gain > 0. { 20. * gain.log10() } else { -121. }
}
pub fn db_gain(db: f64) -> f64 {
    10f64.powf(db / 20.)
}
pub fn meter_fraction(db: Option<f64>) -> f64 {
    db.filter(|v| v.is_finite())
        .map(|v| ((v + 60.) / 66.).clamp(0., 1.))
        .unwrap_or(0.)
}
pub fn db_text(db: Option<f64>) -> String {
    match db {
        None => "—".into(),
        Some(v) if v < -120. => "−∞ dB".into(),
        Some(v) => format!("{v:.1} dB"),
    }
}
pub fn fade_seconds(value: f64) -> f64 {
    if value.is_finite() {
        value.clamp(0., 10.)
    } else {
        2.
    }
}
#[derive(Debug, Clone, Copy)]
pub struct StopFade {
    pub seconds: f64,
    pub started: f64,
}
impl StopFade {
    pub fn new(seconds: f64, started: f64) -> Self {
        Self {
            seconds: fade_seconds(seconds),
            started,
        }
    }
    pub fn gain(&self, now: f64) -> f64 {
        if self.seconds == 0. {
            0.
        } else {
            (1. - (now - self.started).max(0.) / self.seconds).max(0.)
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn no_display_rounding_in_gain() {
        let d = -12.3456;
        assert!((gain_db(db_gain(d)) - d).abs() < 1e-12);
    }
    #[test]
    fn fades_are_bounded() {
        let f = StopFade::new(2., 10.);
        assert_eq!(f.gain(9.), 1.);
        assert_eq!(f.gain(11.), 0.5);
        assert_eq!(f.gain(14.), 0.);
        assert_eq!(fade_seconds(f64::NAN), 2.);
    }
}
