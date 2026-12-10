//! Pure shared transport transitions; the OSC service is responsible for timing.
use anyhow::{Result, ensure};
use serde::Serialize;
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Transition {
    pub commands: Vec<String>,
    pub state: i32,
    pub save: bool,
}
pub fn transition(action: &str, state: i32, length: f64) -> Transition {
    let result = |commands: Vec<&str>, state, save| Transition {
        commands: commands.into_iter().map(str::to_owned).collect(),
        state,
        save,
    };
    let empty = length <= 0. || state == 0;
    if state < 0 {
        return result(vec![], state, false);
    }
    match action {
        "record" | "record_play" | "restart" => {
            if action == "restart" || action == "record_play" && !empty && !matches!(state, 1..=3) {
                if empty {
                    return result(vec![], state, false);
                }
                let mut c = vec![];
                if state == 5 {
                    c.push("overdub");
                }
                c.push("trigger");
                return result(c, 4, state == 5);
            }
            if matches!(state, 2 | 3) {
                return result(vec!["record"], 4, true);
            }
            if empty {
                return result(vec!["record"], 2, false);
            }
            let mut c = vec![];
            if state == 5 {
                c.push("overdub");
            }
            c.extend(["pause_off", "mute_off", "record"]);
            result(c, 2, false)
        }
        "overdub" => {
            if state == 5 {
                return result(vec!["overdub"], 4, true);
            }
            if matches!(state, 2 | 3) {
                return result(vec!["overdub"], 5, false);
            }
            if empty {
                return result(vec![], state, false);
            }
            result(vec!["pause_off", "mute_off", "overdub"], 5, false)
        }
        "pause" => {
            if matches!(state, 2 | 3) {
                return result(vec!["record", "pause_on"], 14, true);
            }
            if state == 5 {
                return result(vec!["overdub", "pause_on"], 14, true);
            }
            if empty {
                return result(vec![], state, false);
            }
            if state == 14 {
                return result(vec!["trigger"], 4, false);
            }
            result(vec!["pause_on"], 14, true)
        }
        "clear" => {
            let mut c = vec![];
            if matches!(state, 2 | 3) {
                c.push("record");
            } else if state == 5 {
                c.push("overdub");
            }
            c.extend(["pause_off", "undo_all"]);
            result(c, 0, true)
        }
        _ => result(vec![], state, false),
    }
}
pub fn loop_gain(db: f64) -> Result<f64> {
    ensure!(
        db.is_finite() && (-60. ..=0.).contains(&db),
        "Invalid loop volume"
    );
    Ok(if db == -60. { 0. } else { 10f64.powf(db / 20.) })
}
pub fn loop_db(gain: f64) -> f64 {
    if gain > 0. {
        (20. * gain.log10()).clamp(-60., 0.)
    } else {
        -60.
    }
}
pub fn pan_positions(pan: f64) -> Result<(f64, f64)> {
    ensure!(
        pan.is_finite() && (-100. ..=100.).contains(&pan),
        "Invalid stereo pan"
    );
    Ok(((pan / 100.).max(0.), (1. + pan / 100.).min(1.)))
}
pub fn pan_value(first: f64, second: f64) -> f64 {
    ((first + second - 1.) * 100.).clamp(-100., 100.)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn centre_preserves_stereo() {
        assert_eq!(pan_positions(0.).unwrap(), (0., 1.));
        assert_eq!(pan_positions(-100.).unwrap(), (0., 0.));
        assert_eq!(pan_positions(100.).unwrap(), (1., 1.));
    }
    #[test]
    fn overdub_restart_finishes_dub() {
        assert_eq!(
            transition("record_play", 5, 12.).commands,
            ["overdub", "trigger"]
        );
    }
    #[test]
    fn bottom_is_silence() {
        assert_eq!(loop_gain(-60.).unwrap(), 0.);
        assert!(loop_gain(f64::NAN).is_err());
    }
}
