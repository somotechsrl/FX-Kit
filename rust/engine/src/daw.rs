//! The request received from a DAW and the takes recorded for it. The engine owns the
//! JACK routing; this session owns the backing, the running take and its files.
use crate::{
    daw_take::{Grid, Take},
    loop_audio::{self, Audio},
};
use anyhow::{Context, Result, bail, ensure};
use fx_kit_core::api::{DawRequest, DawState};
use std::{
    path::{Path, PathBuf},
    time::{Duration, Instant},
};

pub const CLIENT: &str = "FXKit_Rust_DAW";
/// JACK recomputes the delays shortly after the connections: start once they hold still.
const SETTLED: Duration = Duration::from_millis(200);
const WIRING: Duration = Duration::from_secs(3);

type Saving = (
    crossbeam_channel::Receiver<Result<PathBuf>>,
    std::thread::JoinHandle<()>,
);
enum Phase {
    Idle,
    /// Waiting for the connections and a steady delay.
    Wiring {
        since: Instant,
        steady: Instant,
        latency: (u32, u32),
    },
    Recording,
    Listening,
}
pub struct Session {
    pub request: DawRequest,
    folder: PathBuf,
    base: Vec<[f32; 2]>,
    base_db: f64,
    adjust: i32,
    take: Option<Take>,
    phase: Phase,
    latency: (u32, u32),
    saving: Option<Saving>,
    takes: Vec<PathBuf>,
    selected: usize,
}
impl Session {
    /// `folder` belongs to this session and is removed with it.
    pub fn new(request: DawRequest, folder: PathBuf, rate: u32, max_seconds: u32) -> Result<Self> {
        ensure!(
            request.title.chars().count() <= 120 && request.track.chars().count() <= 120,
            "Nome troppo lungo"
        );
        grid(&request, rate).check(max_seconds)?;
        std::fs::create_dir_all(&folder)?;
        Ok(Self {
            request,
            folder,
            base: vec![],
            base_db: 0.,
            adjust: 0,
            take: None,
            phase: Phase::Idle,
            latency: (0, 0),
            saving: None,
            takes: vec![],
            selected: 0,
        })
    }
    /// The mix of the other tracks; any format and rate the loops accept.
    pub fn load_base(&mut self, file: &Path, rate: u32) -> Result<()> {
        ensure!(self.take.is_none(), "Ferma la ripresa in corso");
        let seconds = grid(&self.request, rate).length() as f64 / f64::from(rate);
        let audio = loop_audio::resample(loop_audio::read(file, seconds + 1.)?, rate)?;
        self.base = audio.samples.as_chunks().0.to_vec();
        Ok(())
    }
    pub fn base_volume(&mut self, db: f64) -> Result<()> {
        ensure!((-60. ..=6.).contains(&db), "Volume non valido");
        self.base_db = db;
        if let (Some(take), Phase::Wiring { .. } | Phase::Recording) = (&self.take, &self.phase) {
            take.gain(self.base_gain());
        }
        Ok(())
    }
    fn base_gain(&self) -> f64 {
        if self.base_db <= -60. {
            0.
        } else {
            10f64.powf(self.base_db / 20.)
        }
    }
    /// Delay added by the card and not reported by JACK, in frames.
    pub fn adjust(&mut self, frames: i32) -> Result<()> {
        ensure!((-4_800..=4_800).contains(&frames), "Correzione non valida");
        self.adjust = frames;
        Ok(())
    }
    pub fn record(&mut self, rate: u32, max_seconds: u32) -> Result<()> {
        ensure!(self.idle(), "Ripresa già in corso");
        ensure!(self.takes.len() < 32, "Troppe riprese: annulla o invia");
        let take = Take::new(
            CLIENT,
            grid(&self.request, rate),
            self.base.clone(),
            max_seconds,
        )?;
        take.gain(self.base_gain());
        self.take = Some(take);
        let now = Instant::now();
        self.phase = Phase::Wiring {
            since: now,
            steady: now,
            latency: (0, 0),
        };
        Ok(())
    }
    /// Plays the selected take over the backing, through the same outputs.
    pub fn listen(&mut self, rate: u32, max_seconds: u32) -> Result<()> {
        ensure!(self.idle(), "Ripresa già in corso");
        let file = self.takes.get(self.selected).context("Nessuna ripresa")?;
        let audio = loop_audio::resample(loop_audio::read(file, f64::from(max_seconds))?, rate)?;
        let mut mix: Vec<[f32; 2]> = audio.samples.as_chunks().0.to_vec();
        let gain = self.base_gain() as f32;
        for (out, base) in mix.iter_mut().zip(&self.base) {
            *out = [out[0] + base[0] * gain, out[1] + base[1] * gain];
        }
        let mut grid = grid(&self.request, rate);
        grid.count_in = 0;
        self.take = Some(Take::new(CLIENT, grid, mix, max_seconds)?);
        self.phase = Phase::Listening;
        Ok(())
    }
    /// Stops at once; an incomplete take is not kept.
    pub fn stop(&mut self) {
        self.take = None;
        self.phase = Phase::Idle;
    }
    pub fn select(&mut self, take: usize) -> Result<()> {
        ensure!(take < self.takes.len(), "Ripresa non disponibile");
        ensure!(self.take.is_none(), "Ferma la ripresa in corso");
        self.selected = take;
        Ok(())
    }
    pub fn selected(&self) -> Option<&Path> {
        self.takes.get(self.selected).map(PathBuf::as_path)
    }
    fn idle(&self) -> bool {
        self.take.is_none() && self.saving.is_none()
    }
    /// Whether the performance has to reach the take: not while listening.
    pub fn wants_input(&self) -> bool {
        matches!(self.phase, Phase::Wiring { .. } | Phase::Recording)
    }
    pub fn plays(&self) -> bool {
        self.take.is_some()
    }
    /// `wired` tells that the last routing pass connected every port of the take.
    pub fn tick(&mut self, wired: bool) -> Result<Option<String>> {
        if let Some((result, _)) = &self.saving
            && let Ok(result) = result.try_recv()
        {
            if let Some((_, thread)) = self.saving.take() {
                let _ = thread.join();
            }
            self.takes.push(result?);
            self.selected = self.takes.len() - 1;
            return Ok(Some(format!("DAW · ripresa {} pronta", self.takes.len())));
        }
        let Some(take) = &self.take else {
            return Ok(None);
        };
        if !take.alive() {
            self.stop();
            bail!("DAW · JACK interrotto: ripresa annullata");
        }
        match &mut self.phase {
            Phase::Wiring {
                since,
                steady,
                latency,
            } => {
                let now = take.latency();
                if !wired || now != *latency {
                    *latency = now;
                    *steady = Instant::now();
                }
                if steady.elapsed() >= SETTLED {
                    self.latency = now;
                    take.start(self.adjust)?;
                    self.phase = Phase::Recording;
                } else if since.elapsed() >= WIRING {
                    self.stop();
                    bail!("DAW · accendi un ingresso e un’uscita prima di registrare");
                }
            }
            Phase::Listening if wired && take.beat() < 0.001 => {
                // Already started when the position moves; a second start is refused.
                let _ = take.start(0);
            }
            Phase::Listening if take.finished() => self.stop(),
            Phase::Recording if take.finished() => {
                let audio = self.take.take().context("Ripresa assente")?.finish()?;
                self.phase = Phase::Idle;
                self.save(audio)?;
            }
            _ => {}
        }
        Ok(None)
    }
    /// Files are written away from the engine loop, which also serves pedals and loops.
    fn save(&mut self, audio: Audio) -> Result<()> {
        let path = loop_audio::scratch(&self.folder, "wav");
        let (tx, rx) = crossbeam_channel::bounded(1);
        let thread = std::thread::Builder::new()
            .name("FX-Kit DAW take".into())
            .spawn(move || {
                let format = loop_audio::FORMATS[0].2;
                let _ = tx.send(loop_audio::write(&path, &audio, format).map(|()| path));
            })?;
        self.saving = Some((rx, thread));
        Ok(())
    }
    pub fn view(&self) -> DawState {
        DawState {
            request: self.request.clone(),
            phase: match self.phase {
                _ if self.saving.is_some() => "saving",
                Phase::Idle => "ready",
                Phase::Wiring { .. } => "arming",
                Phase::Recording => "recording",
                Phase::Listening => "listening",
            }
            .into(),
            beat: self.take.as_ref().map(Take::beat),
            peak_db: self
                .take
                .as_ref()
                .filter(|_| self.wants_input())
                .map(Take::peak_db),
            base: !self.base.is_empty(),
            base_db: self.base_db,
            takes: self.takes.len(),
            selected: self.selected,
            latency_frames: self.latency.0 + self.latency.1,
            adjust_frames: self.adjust,
        }
    }
}
impl Drop for Session {
    fn drop(&mut self) {
        self.take = None;
        if let Some((_, thread)) = self.saving.take() {
            let _ = thread.join();
        }
        let _ = std::fs::remove_dir_all(&self.folder);
    }
}
fn grid(request: &DawRequest, rate: u32) -> Grid {
    Grid {
        rate,
        tempo: request.tempo,
        meter: request.meter,
        bars: request.bars,
        count_in: request.count_in,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_session_checks_its_request_and_removes_its_folder() {
        let dir = tempfile::tempdir().unwrap();
        let request = DawRequest {
            title: "Blues".into(),
            track: "Chitarra".into(),
            start_bar: 9,
            bars: 8,
            tempo: 120.,
            meter: 4,
            count_in: 1,
        };
        let open = |request: DawRequest, name: &str| {
            Session::new(request, dir.path().join(name), 48_000, 300)
        };
        for wrong in [
            DawRequest {
                bars: 0,
                ..request.clone()
            },
            DawRequest {
                tempo: 5.,
                ..request.clone()
            },
            DawRequest {
                bars: 400,
                ..request.clone()
            },
            DawRequest {
                title: "x".repeat(121),
                ..request.clone()
            },
        ] {
            assert!(open(wrong, "refused").is_err());
        }
        assert!(!dir.path().join("refused").exists());
        let mut session = open(request.clone(), "take").unwrap();
        assert!(session.select(0).is_err() && session.listen(48_000, 300).is_err());
        assert!(session.base_volume(7.).is_err() && session.adjust(5_000).is_err());
        session.base_volume(-60.).unwrap();
        assert_eq!(session.base_gain(), 0.);
        let view = session.view();
        assert_eq!(
            (view.phase.as_str(), view.takes, view.beat),
            ("ready", 0, None)
        );
        assert_eq!(view.request, request);
        drop(session);
        assert!(!dir.path().join("take").exists());
    }
}
