//! Packaged drum banks decoded in Rust; JACK advances the sample timeline.
//! Rendering and clock I/O run outside JACK's realtime callback.
use crate::jack_audio::{Alive, f32_load, f32_store, peak_max};
use anyhow::{Context, Result, ensure};
use fx_kit_core::{
    api::{Choice, DrumSettings},
    osc::{send_clock, set_global},
};
use serde::Deserialize;
use std::{
    collections::BTreeMap,
    fs::File,
    io::Read,
    net::{SocketAddr, UdpSocket},
    path::Path,
    sync::{
        Arc,
        atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering},
    },
    thread::JoinHandle,
    time::Duration,
};
use symphonia::core::{
    audio::SampleBuffer, codecs::DecoderOptions, formats::FormatOptions, io::MediaSourceStream,
    meta::MetadataOptions, probe::Hint,
};
pub const FILLS: [u32; 6] = [0, 2, 4, 8, 12, 16];
pub type Note = (f64, u8, f64);
#[derive(Debug, Clone, Deserialize)]
pub struct Pattern {
    pub id: String,
    pub title: String,
    pub genre: String,
    #[serde(default, rename = "genreLabel")]
    pub genre_label: String,
    pub tempo: u32,
    pub meter: u32,
    pub variants: BTreeMap<String, Vec<Note>>,
}
#[derive(Debug, Clone, Deserialize)]
pub struct Click {
    pub midi: u8,
    pub velocity: f64,
}
#[derive(Debug, Clone, Deserialize)]
pub struct Metronome {
    pub accent: Click,
    pub beat: Click,
    pub duration: f64,
}
#[derive(Debug, Clone, Deserialize)]
pub struct Kit {
    pub label: String,
    pub pitches: Vec<u8>,
    pub velocities: Vec<u8>,
    pub slot: f64,
    pub hold: f64,
    pub metronome: Metronome,
}
#[derive(Deserialize)]
struct Manifest {
    kits: BTreeMap<String, Kit>,
}
#[derive(Clone)]
pub struct Library {
    pub assets: std::path::PathBuf,
    pub kits: BTreeMap<String, Kit>,
    pub patterns: BTreeMap<String, Pattern>,
}
impl Library {
    pub fn read(assets: &Path) -> Result<Self> {
        let manifest: Manifest =
            serde_json::from_reader(File::open(assets.join("manifest.json"))?)?;
        let mut bytes = Vec::new();
        flate2::read::GzDecoder::new(File::open(assets.join("patterns.json.gz"))?)
            .take(64 * 1024 * 1024)
            .read_to_end(&mut bytes)?;
        let patterns: Vec<Pattern> = serde_json::from_slice(&bytes)?;
        let mut result = BTreeMap::new();
        for pattern in patterns {
            ensure!(pattern.meter > 0 && pattern.tempo > 0, "Pattern non valido");
            ensure!(
                result.insert(pattern.id.clone(), pattern).is_none(),
                "Pattern duplicato"
            );
        }
        Ok(Self {
            assets: assets.into(),
            kits: manifest.kits,
            patterns: result,
        })
    }
    pub fn validate(&self, s: &DrumSettings) -> Result<()> {
        ensure!(
            self.kits.contains_key(&s.kit) && self.patterns.contains_key(&s.pattern),
            "Kit o groove non disponibile"
        );
        ensure!(
            (30..=240).contains(&s.tempo) && (1..=32).contains(&s.bars) && s.intro <= 2,
            "Impostazioni batteria non valide"
        );
        ensure!(FILLS.contains(&s.fills), "Intervallo Fill non valido");
        ensure!(
            s.db.is_finite()
                && (-40. ..=6.).contains(&s.db)
                && s.stop_fade_seconds.is_finite()
                && (0. ..=10.).contains(&s.stop_fade_seconds),
            "Volume o sfumatura non validi"
        );
        Ok(())
    }
    pub fn choices(&self) -> (BTreeMap<String, Choice>, BTreeMap<String, Choice>) {
        (
            self.kits
                .iter()
                .map(|(id, k)| {
                    (
                        id.clone(),
                        Choice {
                            label: k.label.clone(),
                            ..Choice::default()
                        },
                    )
                })
                .collect(),
            self.patterns
                .iter()
                .map(|(id, p)| {
                    (
                        id.clone(),
                        Choice {
                            title: p.title.clone(),
                            genre: p.genre.clone(),
                            genre_label: p.genre_label.clone(),
                            tempo: p.tempo,
                            meter: p.meter,
                            ..Choice::default()
                        },
                    )
                })
                .collect(),
        )
    }
    pub fn render(&self, s: &DrumSettings, rate: u32) -> Result<Phrase> {
        self.validate(s)?;
        ensure!(
            (8000..=192000).contains(&rate),
            "Frequenza audio non valida"
        );
        let pattern = &self.patterns[&s.pattern];
        let kit = &self.kits[&s.kit];
        let frames_per_beat = rate as f64 * 60. / s.tempo as f64;
        let frames = (s.bars as f64 * pattern.meter as f64 * frames_per_beat).round() as usize;
        // A hard allocation bound also protects small ARM boards from malformed assets.
        ensure!(frames <= 32 * 16 * 2 * 192000, "Frase batteria eccessiva");
        let mut pcm = vec![[0f32; 2]; frames];
        let notes = notes_for_fill(pattern, s.fills)?;
        let notes: Vec<_> = notes
            .into_iter()
            .filter(|n| n.0 < s.bars as f64 * pattern.meter as f64)
            .collect();
        let hats = hat_frames(&notes, frames_per_beat);
        // Fill on demand: one fill bar replacing the phrase bar, then its landing.
        let fill_notes = fill_bar(pattern);
        let fill_hats = hat_frames(&fill_notes, frames_per_beat);
        let bar_frames = (pattern.meter as f64 * frames_per_beat).round() as usize;
        let mut fill = vec![
            [0f32; 2];
            if fill_notes.is_empty() {
                0
            } else {
                2 * bar_frames
            }
        ];
        let intro_frames =
            (s.intro as f64 * pattern.meter as f64 * frames_per_beat).round() as usize;
        let mut intro = vec![[0.; 2]; intro_frames];
        let beats = s.intro * pattern.meter;
        let clicks = (0..beats)
            .map(|beat| {
                let click = if beat % pattern.meter == 0 {
                    &kit.metronome.accent
                } else {
                    &kit.metronome.beat
                };
                let layer = (0..kit.velocities.len())
                    .min_by(|a, b| {
                        ((kit.velocities[*a] as f64 - click.velocity * 127.).abs())
                            .total_cmp(&(kit.velocities[*b] as f64 - click.velocity * 127.).abs())
                    })
                    .context("Banco vuoto")?;
                Ok((beat, click, layer))
            })
            .collect::<Result<Vec<_>>>()?;
        // Decode one velocity bank at a time, shared by the groove and the count-in
        // clicks; do not retain three complete Ogg banks.
        for layer in 0..kit.velocities.len() {
            let decoded = decode(&self.assets.join(format!("{}-{layer}.ogg", s.kit)), rate)?;
            let voice = Voice {
                kit,
                decoded: &decoded,
                layer,
                rate,
                frames_per_beat,
            };
            voice.place(&mut pcm, &notes, &hats, true)?;
            voice.place(&mut fill, &fill_notes, &fill_hats, false)?;
            for (beat, click, _) in clicks.iter().filter(|c| c.2 == layer) {
                let index = kit
                    .pitches
                    .iter()
                    .position(|p| *p == click.midi)
                    .context("Click non disponibile")?;
                let offset = (index as f64 * kit.slot * rate as f64).round() as usize;
                let start = (*beat as f64 * frames_per_beat).round() as usize;
                let count = ((kit.metronome.duration * rate as f64).round() as usize)
                    .min(intro_frames - start);
                let sound = decoded
                    .get(offset..offset + count)
                    .context("Click incompleto")?;
                let gain = (click.velocity * 127. / kit.velocities[layer] as f64).min(1.5) as f32;
                for (i, sample) in sound.iter().enumerate() {
                    for ch in 0..2 {
                        intro[start + i][ch] += sample[ch]
                            * gain
                            * envelope(i, (kit.hold * rate as f64).round() as usize, rate)
                            * release(i, count, (0.01 * rate as f64).round() as usize);
                    }
                }
            }
        }
        let peak = pcm
            .iter()
            .chain(&fill)
            .flatten()
            .copied()
            .map(f32::abs)
            .fold(0., f32::max);
        if peak > 0.95 {
            for v in pcm.iter_mut().chain(fill.iter_mut()).flatten() {
                *v *= 0.95 / peak;
            }
        }
        Ok(Phrase {
            pcm,
            intro,
            fill,
            bar_frames,
            rate,
            tempo: s.tempo,
            meter: pattern.meter,
            bars: s.bars,
        })
    }
}
fn hat_frames(notes: &[Note], frames_per_beat: f64) -> Vec<usize> {
    notes
        .iter()
        .filter(|n| matches!(n.1, 42 | 44 | 46))
        .map(|n| (n.0 * frames_per_beat).round() as usize)
        .collect()
}
/// The authored fill (fourth bar of the "4" variant), followed by the notes its
/// landing adds to the groove, such as the crash on the downbeat.
pub fn fill_bar(p: &Pattern) -> Vec<Note> {
    let (Some(base), Some(fill)) = (p.variants.get("0"), p.variants.get("4")) else {
        return vec![];
    };
    let meter = p.meter as f64;
    let within = |n: &&Note, bar: f64| n.0 >= bar * meter && n.0 < (bar + 1.) * meter;
    let mut notes: Vec<Note> = fill
        .iter()
        .filter(|n| within(n, 3.))
        .map(|n| (n.0 - 3. * meter, n.1, n.2))
        .collect();
    notes.extend(
        fill.iter()
            .filter(|n| within(n, 4.) && !base.contains(n))
            .map(|n| (n.0 - 3. * meter, n.1, n.2)),
    );
    notes
}
struct Voice<'a> {
    kit: &'a Kit,
    decoded: &'a [[f32; 2]],
    layer: usize,
    rate: u32,
    frames_per_beat: f64,
}
impl Voice<'_> {
    /// Mixes the notes of this velocity layer; a looped phrase wraps its tails.
    fn place(
        &self,
        pcm: &mut [[f32; 2]],
        notes: &[Note],
        hats: &[usize],
        wrap: bool,
    ) -> Result<()> {
        let (kit, rate, frames) = (self.kit, self.rate, pcm.len());
        if frames == 0 {
            return Ok(());
        }
        for (beat, midi, velocity) in notes {
            let chosen = (0..kit.velocities.len())
                .min_by(|a, b| {
                    ((kit.velocities[*a] as f64 - velocity * 127.).abs())
                        .total_cmp(&(kit.velocities[*b] as f64 - velocity * 127.).abs())
                })
                .context("Banco vuoto")?;
            if chosen != self.layer {
                continue;
            }
            let index = kit
                .pitches
                .iter()
                .position(|p| p == midi)
                .context("Nota fuori dal banco")?;
            let offset = (index as f64 * kit.slot * rate as f64).round() as usize;
            let hold = (kit.hold * rate as f64).round() as usize;
            let sound = self
                .decoded
                .get(offset..offset + hold)
                .context("Banco batteria incompleto")?;
            let start = (beat * self.frames_per_beat).round() as usize;
            let count = if matches!(midi, 42 | 44 | 46) {
                sound.len().min(
                    hats.iter()
                        .copied()
                        .find(|at| *at > start)
                        .unwrap_or_else(|| hats.first().copied().unwrap_or(0) + frames)
                        - start
                        + (0.025 * rate as f64).round() as usize,
                )
            } else {
                sound.len()
            };
            let gain = (velocity * 127. / kit.velocities[self.layer] as f64).min(1.5) as f32;
            for (i, sample) in sound[..count].iter().enumerate() {
                let envelope = envelope(i, sound.len(), rate)
                    * if count < sound.len() {
                        release(i, count, (0.025 * rate as f64).round() as usize)
                    } else {
                        1.
                    };
                let at = start + i;
                let at = if wrap {
                    at % frames
                } else if at < frames {
                    at
                } else {
                    break;
                };
                for ch in 0..2 {
                    pcm[at][ch] += sample[ch] * gain * envelope;
                }
            }
        }
        Ok(())
    }
}
fn release(i: usize, count: usize, fade: usize) -> f32 {
    if fade <= 1 || count <= 1 {
        return 1.;
    }
    let fade = fade.min(count);
    if i >= count - fade {
        (count - 1 - i) as f32 / (fade - 1) as f32
    } else {
        1.
    }
}
fn envelope(i: usize, count: usize, rate: u32) -> f32 {
    let attack = (0.002 * rate as f64).round() as usize;
    let a = if i < attack && attack > 1 {
        i as f32 / (attack - 1) as f32
    } else {
        1.
    };
    a * release(i, count, (0.025 * rate as f64).round() as usize)
}
pub fn notes_for_fill(p: &Pattern, interval: u32) -> Result<Vec<Note>> {
    ensure!(
        [0, 2, 4, 8, 12, 16].contains(&interval),
        "Intervallo fill non valido"
    );
    if let Some(notes) = p.variants.get(&interval.to_string()) {
        return Ok(notes.clone());
    }
    ensure!(interval > 0, "Variante senza fill mancante");
    let selected = |beat: f64| {
        let bar = (beat / p.meter as f64) as u32;
        (bar + 1).is_multiple_of(interval) || bar > 0 && bar.is_multiple_of(interval)
    };
    let mut notes: Vec<_> = p
        .variants
        .get("0")
        .context("Variante base mancante")?
        .iter()
        .filter(|n| !selected(n.0))
        .copied()
        .collect();
    notes.extend(
        p.variants
            .get("2")
            .context("Variante fill mancante")?
            .iter()
            .filter(|n| selected(n.0))
            .copied(),
    );
    notes.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.1.cmp(&b.1)));
    Ok(notes)
}
pub fn decode(path: &Path, rate: u32) -> Result<Vec<[f32; 2]>> {
    let stream = MediaSourceStream::new(Box::new(File::open(path)?), Default::default());
    let mut hint = Hint::new();
    if let Some(extension) = path.extension().and_then(|v| v.to_str()) {
        hint.with_extension(extension);
    }
    let mut format = symphonia::default::get_probe()
        .format(
            &hint,
            stream,
            &FormatOptions::default(),
            &MetadataOptions::default(),
        )?
        .format;
    let track = format.default_track().context("Traccia audio mancante")?;
    let id = track.id;
    let source_rate = track
        .codec_params
        .sample_rate
        .context("Frequenza audio mancante")?;
    let mut decoder =
        symphonia::default::get_codecs().make(&track.codec_params, &DecoderOptions::default())?;
    let mut frames = Vec::new();
    loop {
        let packet = match format.next_packet() {
            Ok(p) => p,
            Err(symphonia::core::errors::Error::IoError(e))
                if e.kind() == std::io::ErrorKind::UnexpectedEof =>
            {
                break;
            }
            Err(e) => return Err(e.into()),
        };
        if packet.track_id() != id {
            continue;
        }
        let decoded = decoder.decode(&packet)?;
        let channels = decoded.spec().channels.count();
        ensure!(
            channels == 1 || channels == 2,
            "Banco mono/stereo richiesto"
        );
        let mut buffer = SampleBuffer::<f32>::new(decoded.capacity() as u64, *decoded.spec());
        buffer.copy_interleaved_ref(decoded);
        for samples in buffer.samples().chunks(channels) {
            ensure!(
                samples.iter().all(|v| v.is_finite()),
                "Campione audio non valido"
            );
            frames.push([samples[0], samples[channels - 1]]);
        }
        ensure!(
            frames.len() < source_rate as usize * 3600,
            "Banco audio eccessivo"
        );
    }
    ensure!(!frames.is_empty(), "Banco audio vuoto");
    if rate == source_rate {
        return Ok(frames);
    }
    let count = (frames.len() as f64 * rate as f64 / source_rate as f64).round() as usize;
    Ok((0..count)
        .map(|i| {
            let p = i as f64 * source_rate as f64 / rate as f64;
            let at = p as usize;
            let frac = (p - at as f64) as f32;
            let a = frames[at.min(frames.len() - 1)];
            let b = frames[(at + 1).min(frames.len() - 1)];
            std::array::from_fn(|ch| a[ch] + (b[ch] - a[ch]) * frac)
        })
        .collect())
}
pub struct Phrase {
    pub pcm: Vec<[f32; 2]>,
    pub intro: Vec<[f32; 2]>,
    /// Fill bar plus landing bar, empty when the pattern has no fill.
    pub fill: Vec<[f32; 2]>,
    pub bar_frames: usize,
    pub rate: u32,
    pub tempo: u32,
    pub meter: u32,
    pub bars: u32,
}
pub struct PlaybackState {
    pub playing: AtomicBool,
    pub paused: AtomicBool,
    pub frames: AtomicU64,
    pub gain: AtomicU32,
    pub peak: AtomicU32,
    pub alive: Arc<AtomicBool>,
    clock: AtomicBool,
    /// Frame where the requested fill starts; u64::MAX when none is due.
    fill_at: AtomicU64,
}
struct Processor {
    outputs: [jack::Port<jack::AudioOut>; 2],
    phrase: Phrase,
    state: Arc<PlaybackState>,
    at: u64,
    gain: f32,
}
impl jack::ProcessHandler for Processor {
    fn process(&mut self, _: &jack::Client, scope: &jack::ProcessScope) -> jack::Control {
        let [a, b] = &mut self.outputs;
        let left = a.as_mut_slice(scope);
        let right = b.as_mut_slice(scope);
        let running = self.state.playing.load(Ordering::Acquire)
            && !self.state.paused.load(Ordering::Acquire);
        let target = if running {
            f32_load(&self.state.gain)
        } else {
            0.
        };
        let step = 1. / (self.phrase.rate as f32 * 0.02);
        let mut peak = 0f32;
        let fill_at = self.state.fill_at.load(Ordering::Acquire);
        for i in 0..left.len() {
            let sample = if running {
                let at = self.at as usize;
                let mut sample = if at < self.phrase.intro.len() {
                    self.phrase.intro[at]
                } else {
                    self.phrase.pcm[(at - self.phrase.intro.len()) % self.phrase.pcm.len()]
                };
                // The fill bar replaces the groove; its landing and tails add to it.
                if let Some(fill) = (at as u64)
                    .checked_sub(fill_at)
                    .and_then(|k| self.phrase.fill.get(k as usize).map(|f| (k as usize, f)))
                {
                    if fill.0 < self.phrase.bar_frames {
                        sample = *fill.1;
                    } else {
                        sample = [sample[0] + fill.1[0], sample[1] + fill.1[1]];
                    }
                }
                self.at += 1;
                sample
            } else {
                [0.; 2]
            };
            self.gain += (target - self.gain).clamp(-step, step);
            left[i] = sample[0] * self.gain;
            right[i] = sample[1] * self.gain;
            peak = peak.max(left[i].abs()).max(right[i].abs());
        }
        self.state.frames.store(self.at, Ordering::Release);
        if fill_at != u64::MAX && self.at >= fill_at + self.phrase.fill.len() as u64 {
            let _ = self.state.fill_at.compare_exchange(
                fill_at,
                u64::MAX,
                Ordering::AcqRel,
                Ordering::Acquire,
            );
        }
        peak_max(&self.state.peak, peak);
        jack::Control::Continue
    }
}
pub struct Player {
    active: Option<jack::AsyncClient<Alive, Processor>>,
    pub state: Arc<PlaybackState>,
    clock: Option<JoinHandle<()>>,
    pub rate: u32,
    pub intro: u64,
    pub frames: u64,
    pub tempo: u32,
    pub meter: u32,
    pub bars: u32,
    pub name: String,
    lead: u64,
    fill_ready: bool,
}
impl Player {
    pub fn new(
        name: &str,
        mut phrase: Phrase,
        ports: Vec<u16>,
        retrigger_ports: Vec<u16>,
    ) -> Result<Self> {
        ensure!(!phrase.pcm.is_empty(), "Frase vuota");
        let client = crate::jack_audio::open_client(
            name,
            jack::ClientOptions::NO_START_SERVER | jack::ClientOptions::USE_EXACT_NAME,
        )?;
        ensure!(
            client.sample_rate() == phrase.rate,
            "Frequenza JACK cambiata"
        );
        let lead = client.buffer_size() as u64 * 2;
        // Establish the native MIDI grid before arming REC or releasing held loops.
        let warmup = (phrase.rate as f64 * 60. / phrase.tempo as f64).round() as usize;
        let mut intro_pcm = vec![[0.; 2]; warmup];
        intro_pcm.append(&mut phrase.intro);
        phrase.intro = intro_pcm;
        let outputs = [
            client.register_port("output_1", jack::AudioOut::default())?,
            client.register_port("output_2", jack::AudioOut::default())?,
        ];
        let state = Arc::new(PlaybackState {
            playing: AtomicBool::new(false),
            paused: AtomicBool::new(false),
            frames: AtomicU64::new(0),
            gain: AtomicU32::new(0),
            peak: AtomicU32::new(0),
            alive: Arc::new(AtomicBool::new(true)),
            clock: AtomicBool::new(false),
            fill_at: AtomicU64::new(u64::MAX),
        });
        let rate = phrase.rate;
        let intro = phrase.intro.len() as u64;
        let frames = phrase.pcm.len() as u64;
        let tempo = phrase.tempo;
        let meter = phrase.meter;
        let bars = phrase.bars;
        let fill_ready = !phrase.fill.is_empty();
        let active = client.activate_async(
            Alive(state.alive.clone()),
            Processor {
                outputs,
                phrase,
                state: state.clone(),
                at: 0,
                gain: 0.,
            },
        )?;
        let shared = state.clone();
        let socket = UdpSocket::bind("127.0.0.1:0")?;
        let targets: Vec<_> = ports
            .into_iter()
            .map(|port| SocketAddr::from(([127, 0, 0, 1], port)))
            .collect();
        let retrigger: Vec<_> = retrigger_ports
            .into_iter()
            .map(|port| SocketAddr::from(([127, 0, 0, 1], port)))
            .collect();
        let phrase_ticks = bars as i64 * meter as i64 * 24;
        let intro_ticks = (intro as f64 * phrase_ticks as f64 / frames as f64).round() as i64;
        // The global switch and MIDI Start travel through different SooperLooper
        // queues. Keep the switch armed across audio callbacks on both sides of
        // the downbeat, while excluding the MIDI Start at the start of warmup.
        let retrigger_guard = ((lead * phrase_ticks as u64).div_ceil(frames) as i64).clamp(2, 12);
        let tick_frame = move |tick: i64| {
            (intro as f64 + tick as f64 * frames as f64 / phrase_ticks as f64)
                .round()
                .max(0.) as u64
        };
        let clock = std::thread::Builder::new()
            .name("FX-Kit sample clock".into())
            .spawn(move || {
                let mut tick = -intro_ticks;
                let mut started = false;
                let mut last_enabled = false;
                while shared.alive.load(Ordering::Acquire) {
                    let enabled = shared.clock.load(Ordering::Acquire)
                        && shared.playing.load(Ordering::Acquire)
                        && !shared.paused.load(Ordering::Acquire);
                    if enabled {
                        let position = shared.frames.load(Ordering::Acquire);
                        if !last_enabled && !started {
                            tick = (((position as f64 - intro as f64) * phrase_ticks as f64
                                / frames as f64)
                                .ceil() as i64)
                                .max(-intro_ticks);
                        }
                        while tick_frame(tick) <= position + lead {
                            if tick == -retrigger_guard {
                                for target in &retrigger {
                                    let _ = set_global(&socket, *target, "use_midi_start", 1.);
                                }
                            }
                            let message = if !started || tick == 0 { 0xfa } else { 0xf8 };
                            for target in &targets {
                                if tick == retrigger_guard {
                                    let _ = set_global(&socket, *target, "use_midi_start", 0.);
                                }
                                if send_clock(&socket, *target, message).is_err() {
                                    shared.clock.store(false, Ordering::Release);
                                }
                            }
                            started = true;
                            tick += 1;
                        }
                    } else if last_enabled {
                        for target in &targets {
                            let _ = send_clock(&socket, *target, 0xfc);
                        }
                        if !shared.paused.load(Ordering::Acquire) {
                            started = false;
                        }
                    }
                    last_enabled = enabled;
                    std::thread::sleep(Duration::from_micros(500));
                }
                for target in &targets {
                    let _ = set_global(&socket, *target, "use_midi_start", 0.);
                    let _ = send_clock(&socket, *target, 0xfc);
                }
            })?;
        Ok(Self {
            active: Some(active),
            state,
            clock: Some(clock),
            rate,
            intro,
            frames,
            tempo,
            meter,
            bars,
            name: name.into(),
            lead,
            fill_ready,
        })
    }
    /// Plays the pattern fill from the next bar; returns the seconds until it starts.
    pub fn fill(&self) -> Result<f64> {
        ensure!(self.fill_ready, "Fill non disponibile per questo groove");
        ensure!(
            self.state.playing.load(Ordering::Acquire)
                && !self.state.paused.load(Ordering::Acquire),
            "Avvia la batteria per il Fill"
        );
        ensure!(
            self.state.fill_at.load(Ordering::Acquire) == u64::MAX,
            "Fill già in corso"
        );
        let position = self.position();
        let bar = self.frames as f64 / self.bars as f64;
        let from = (position + self.lead).max(self.intro) - self.intro;
        let at = self.intro + ((from as f64 / bar).ceil() * bar).round() as u64;
        self.state.fill_at.store(at, Ordering::Release);
        Ok(at.saturating_sub(position) as f64 / self.rate as f64)
    }
    pub fn start(&self) {
        self.state.playing.store(true, Ordering::Release);
    }
    /// Native REC and PLAY restart are sent half a beat ahead; SooperLooper consumes it on the grid.
    pub fn record_arm_frame(&self, boundary: u64) -> u64 {
        boundary.saturating_sub((self.rate as f64 * 30. / self.tempo as f64).round() as u64)
    }
    pub fn pause(&self, value: bool) {
        self.state.paused.store(value, Ordering::Release);
    }
    pub fn sync(&self, value: bool) {
        self.state.clock.store(value, Ordering::Release);
    }
    pub fn gain(&self, value: f64) {
        f32_store(&self.state.gain, value as f32);
    }
    pub fn position(&self) -> u64 {
        self.state.frames.load(Ordering::Acquire)
    }
    pub fn progress(&self) -> (f64, f64) {
        let frame = self.position().saturating_sub(self.intro);
        (
            (frame % self.frames) as f64 / self.rate as f64,
            self.frames as f64 / self.rate as f64,
        )
    }
    pub fn output_db(&self) -> f64 {
        fx_kit_core::audio::gain_db(
            f32::from_bits(self.state.peak.swap(0, Ordering::Relaxed)) as f64
        )
    }
}
impl Drop for Player {
    fn drop(&mut self) {
        self.state.alive.store(false, Ordering::Release);
        if let Some(thread) = self.clock.take() {
            let _ = thread.join();
        }
        if let Some(active) = self.active.take() {
            let _ = active.deactivate();
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn fill_uses_authored_bar_positions() {
        let pattern = Pattern {
            id: "p".into(),
            title: "".into(),
            genre: "".into(),
            genre_label: "".into(),
            tempo: 100,
            meter: 4,
            variants: BTreeMap::from([
                (
                    "0".into(),
                    vec![(0., 36, 0.8), (4., 36, 0.8), (8., 36, 0.8), (12., 36, 0.8)],
                ),
                (
                    "2".into(),
                    vec![(0., 38, 0.9), (4., 38, 0.9), (8., 38, 0.9), (12., 38, 0.9)],
                ),
            ]),
        };
        assert_eq!(
            notes_for_fill(&pattern, 4).unwrap(),
            vec![(0., 36, 0.8), (4., 36, 0.8), (8., 36, 0.8), (12., 38, 0.9)]
        );
        assert!(notes_for_fill(&pattern, 3).is_err());
    }
    #[test]
    fn fill_bar_takes_the_authored_fill_and_its_landing() {
        let groove = |crash: bool| {
            let mut notes: Vec<Note> = (0..5).map(|bar| (bar as f64 * 4., 36, 0.8)).collect();
            if crash {
                notes.push((12.5, 38, 0.9));
                notes.push((16., 49, 0.9));
            }
            notes
        };
        let pattern = Pattern {
            id: "p".into(),
            title: "".into(),
            genre: "".into(),
            genre_label: "".into(),
            tempo: 100,
            meter: 4,
            variants: BTreeMap::from([("0".into(), groove(false)), ("4".into(), groove(true))]),
        };
        assert_eq!(
            fill_bar(&pattern),
            vec![(0., 36, 0.8), (0.5, 38, 0.9), (4., 49, 0.9)]
        );
    }
    #[test]
    fn envelopes_reach_zero() {
        assert_eq!(envelope(0, 1000, 44100), 0.);
        assert_eq!(envelope(999, 1000, 44100), 0.);
    }
}
