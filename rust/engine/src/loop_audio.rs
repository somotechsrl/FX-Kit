//! Loop audio import/export around SooperLooper's load_loop/save_loop.
//! SooperLooper reads and writes stereo WAV at the JACK rate only: libsndfile converts
//! other formats, libsamplerate matches the rate and imports are cut to whole bars.
use anyhow::{Context, Result, bail, ensure};
use libloading::Library;
use std::{
    ffi::{CStr, CString, c_char, c_int, c_long, c_void},
    path::Path,
};

/// Largest accepted upload; decoding stops anyway at the loop memory length.
pub const UPLOAD_LIMIT: usize = 512 * 1024 * 1024;

#[repr(C)]
#[derive(Default)]
struct SfInfo {
    frames: i64,
    samplerate: c_int,
    channels: c_int,
    format: c_int,
    sections: c_int,
    seekable: c_int,
}
#[repr(C)]
struct SrcData {
    data_in: *const f32,
    data_out: *mut f32,
    input_frames: c_long,
    output_frames: c_long,
    input_frames_used: c_long,
    output_frames_gen: c_long,
    end_of_input: c_int,
    src_ratio: f64,
}
const SFM_READ: c_int = 0x10;
const SFM_WRITE: c_int = 0x20;
const SF_FORMAT_WAV: c_int = 0x01_0000;
const SF_FORMAT_AIFF: c_int = 0x02_0000;
const SF_FORMAT_FLAC: c_int = 0x17_0000;
const SF_FORMAT_OGG: c_int = 0x20_0000;
const SF_FORMAT_MPEG: c_int = 0x23_0000;
const SF_FORMAT_PCM_16: c_int = 0x0002;
const SF_FORMAT_PCM_24: c_int = 0x0003;
const SF_FORMAT_FLOAT: c_int = 0x0006;
const SF_FORMAT_VORBIS: c_int = 0x0060;
const SF_FORMAT_OPUS: c_int = 0x0064;
const SF_FORMAT_MPEG_LAYER_III: c_int = 0x0082;
const SRC_SINC_MEDIUM_QUALITY: c_int = 1;
/// Peak of a loop which had to be lowered, with room for compressed formats.
const CEILING: f32 = 0.98;

/// Export formats offered by the UI: id, file extension, libsndfile format.
pub const FORMATS: [(&str, &str, c_int); 6] = [
    ("wav", "wav", SF_FORMAT_WAV | SF_FORMAT_PCM_24),
    ("flac", "flac", SF_FORMAT_FLAC | SF_FORMAT_PCM_24),
    ("ogg", "ogg", SF_FORMAT_OGG | SF_FORMAT_VORBIS),
    ("opus", "opus", SF_FORMAT_OGG | SF_FORMAT_OPUS),
    ("mp3", "mp3", SF_FORMAT_MPEG | SF_FORMAT_MPEG_LAYER_III),
    ("aiff", "aiff", SF_FORMAT_AIFF | SF_FORMAT_PCM_24),
];
/// The format in which the loops are delivered to the DAW.
pub const DELIVERY: c_int = SF_FORMAT_WAV | SF_FORMAT_PCM_16;
pub fn format(id: &str) -> Result<(&'static str, &'static str, c_int)> {
    FORMATS
        .iter()
        .find(|f| f.0 == id)
        .copied()
        .with_context(|| format!("Formato audio non supportato: {id}"))
}

fn open(names: &[&str], what: &str) -> Result<Library> {
    for name in names {
        // SAFETY: system audio libraries without load-time side effects.
        if let Ok(library) = unsafe { Library::new(name) } {
            return Ok(library);
        }
    }
    bail!("{what} non disponibile")
}
struct SndFile {
    lib: Library,
}
type Open = unsafe extern "C" fn(*const c_char, c_int, *mut SfInfo) -> *mut c_void;
type Frames = unsafe extern "C" fn(*mut c_void, *mut f32, i64) -> i64;
type Close = unsafe extern "C" fn(*mut c_void) -> c_int;
type StrError = unsafe extern "C" fn(*mut c_void) -> *const c_char;
impl SndFile {
    fn new() -> Result<Self> {
        Ok(Self {
            lib: open(
                &[
                    "libsndfile.so.1",
                    "libsndfile.1.dylib",
                    "libsndfile-1.dll",
                    "sndfile.dll",
                ],
                "libsndfile",
            )?,
        })
    }
    fn error(&self, handle: *mut c_void) -> String {
        // SAFETY: sf_strerror accepts NULL and returns a static string.
        unsafe {
            let f: libloading::Symbol<StrError> = match self.lib.get(b"sf_strerror\0") {
                Ok(f) => f,
                Err(_) => return String::new(),
            };
            CStr::from_ptr(f(handle)).to_string_lossy().into_owned()
        }
    }
    fn open(&self, path: &Path, mode: c_int, info: &mut SfInfo) -> Result<Handle<'_>> {
        let name = CString::new(path.to_str().context("Percorso audio non valido")?)?;
        // SAFETY: valid C string and SF_INFO for the duration of the call.
        let handle = unsafe { self.lib.get::<Open>(b"sf_open\0")?(name.as_ptr(), mode, info) };
        ensure!(
            !handle.is_null(),
            "File audio non leggibile: {}",
            self.error(std::ptr::null_mut())
        );
        Ok(Handle { file: self, handle })
    }
}
struct Handle<'a> {
    file: &'a SndFile,
    handle: *mut c_void,
}
impl Handle<'_> {
    fn frames(
        &self,
        symbol: &[u8],
        buffer: &mut [f32],
        channels: usize,
        count: usize,
    ) -> Result<usize> {
        ensure!(
            buffer.len() >= count * channels,
            "Buffer audio insufficiente"
        );
        // SAFETY: the buffer holds count frames of the given channels.
        let n = unsafe {
            self.file.lib.get::<Frames>(symbol)?(self.handle, buffer.as_mut_ptr(), count as i64)
        };
        ensure!(n >= 0, "Errore audio: {}", self.file.error(self.handle));
        Ok(n as usize)
    }
}
impl Drop for Handle<'_> {
    fn drop(&mut self) {
        // SAFETY: the handle comes from sf_open and is closed once.
        unsafe {
            if let Ok(close) = self.file.lib.get::<Close>(b"sf_close\0") {
                close(self.handle);
            }
        }
    }
}

/// Stereo interleaved samples at a given rate.
pub struct Audio {
    pub rate: u32,
    pub samples: Vec<f32>,
}
impl Audio {
    pub fn frames(&self) -> usize {
        self.samples.len() / 2
    }
}

/// Reads any libsndfile format as stereo, at most `max_seconds` long.
pub fn read(path: &Path, max_seconds: f64) -> Result<Audio> {
    let file = SndFile::new()?;
    let mut info = SfInfo::default();
    let handle = file.open(path, SFM_READ, &mut info)?;
    ensure!(
        info.samplerate > 0 && info.channels > 0,
        "Formato audio non riconosciuto"
    );
    let channels = info.channels as usize;
    let limit = (max_seconds * f64::from(info.samplerate)).ceil() as usize;
    let mut samples = Vec::new();
    let mut block = vec![0f32; 65536 * channels];
    while samples.len() / 2 < limit {
        let want = (limit - samples.len() / 2).min(65536);
        let n = handle.frames(b"sf_readf_float\0", &mut block, channels, want)?;
        if n == 0 {
            break;
        }
        for frame in block[..n * channels].chunks_exact(channels) {
            // Mono plays on both sides; extra channels beyond the stereo pair are dropped.
            samples.extend([frame[0], frame[1.min(channels - 1)]]);
        }
    }
    ensure!(!samples.is_empty(), "Il file audio è vuoto");
    Ok(Audio {
        rate: info.samplerate as u32,
        samples,
    })
}

/// Writes stereo samples with a libsndfile format.
/// Writes a file and tells by how many dB it was lowered. A loop may exceed the
/// full scale, which only the float format can hold: elsewhere the excess would
/// turn into the opposite sign, so the whole loop goes down instead.
pub fn write(path: &Path, audio: &Audio, format: c_int) -> Result<f64> {
    let file = SndFile::new()?;
    let mut info = SfInfo {
        samplerate: audio.rate as c_int,
        channels: 2,
        format,
        ..SfInfo::default()
    };
    let handle = file.open(path, SFM_WRITE, &mut info)?;
    let mut samples = audio.samples.clone();
    let peak = samples.iter().fold(0f32, |peak, v| peak.max(v.abs()));
    ensure!(peak.is_finite(), "Audio del loop non valido");
    let excess = if format & 0xffff != SF_FORMAT_FLOAT && peak > 1. {
        peak / CEILING
    } else {
        1.
    };
    if excess > 1. {
        samples.iter_mut().for_each(|v| *v /= excess);
    }
    for chunk in samples.chunks_mut(65536 * 2) {
        let frames = chunk.len() / 2;
        let n = handle.frames(b"sf_writef_float\0", chunk, 2, frames)?;
        ensure!(n == frames, "Scrittura audio incompleta");
    }
    Ok(20. * f64::from(excess).log10())
}

/// Converts stereo samples to another rate.
pub fn resample(audio: Audio, rate: u32) -> Result<Audio> {
    if audio.rate == rate {
        return Ok(audio);
    }
    let lib = open(
        &[
            "libsamplerate.so.0",
            "libsamplerate.0.dylib",
            "libsamplerate-0.dll",
            "samplerate.dll",
        ],
        "libsamplerate",
    )?;
    let ratio = f64::from(rate) / f64::from(audio.rate);
    let frames = audio.frames();
    let capacity = (frames as f64 * ratio).ceil() as usize + 16;
    let mut out = vec![0f32; capacity * 2];
    let mut data = SrcData {
        data_in: audio.samples.as_ptr(),
        data_out: out.as_mut_ptr(),
        input_frames: frames as c_long,
        output_frames: capacity as c_long,
        input_frames_used: 0,
        output_frames_gen: 0,
        end_of_input: 1,
        src_ratio: ratio,
    };
    // SAFETY: input and output buffers outlive the call and match the declared sizes.
    let error = unsafe {
        lib.get::<unsafe extern "C" fn(*mut SrcData, c_int, c_int) -> c_int>(b"src_simple\0")?(
            &mut data,
            SRC_SINC_MEDIUM_QUALITY,
            2,
        )
    };
    ensure!(
        error == 0,
        "Conversione della frequenza non riuscita ({error})"
    );
    out.truncate(data.output_frames_gen as usize * 2);
    Ok(Audio { rate, samples: out })
}

pub struct Plan {
    pub rate: u32,
    /// Frames per bar when Sync is on.
    pub bar: Option<usize>,
    pub max_frames: usize,
    /// Scratch folder for uploads and SooperLooper files, next to the user's loops.
    pub folder: std::path::PathBuf,
}
pub fn scratch(folder: &Path, extension: &str) -> std::path::PathBuf {
    folder.join(format!("{}.{extension}", uuid::Uuid::new_v4().simple()))
}

/// Decodes an upload into the stereo WAV SooperLooper loads; returns its summary.
pub fn prepare_import(upload: &Path, plan: &Plan, wav: &Path) -> Result<String> {
    let max_seconds = plan.max_frames as f64 / f64::from(plan.rate) + 1.;
    let source = read(upload, max_seconds)?;
    let original = source.frames() as f64 / f64::from(source.rate);
    let mut audio = resample(source, plan.rate)?;
    let frames = fit_frames(audio.frames(), plan.bar, plan.max_frames);
    audio.samples.resize(frames * 2, 0.);
    write(wav, &audio, SF_FORMAT_WAV | SF_FORMAT_FLOAT)?;
    let seconds = frames as f64 / f64::from(plan.rate);
    Ok(match plan.bar {
        Some(bar) => format!("{} batt. · {seconds:.2} s / {original:.2} s", frames / bar),
        None => format!("{seconds:.2} s"),
    })
}
/// Converts the WAV saved by SooperLooper to the requested export format.
pub fn prepare_export(wav: &Path, format_id: &str, output: &Path) -> Result<Vec<u8>> {
    let (_, _, sf_format) = format(format_id)?;
    let audio = read(wav, f64::MAX)?;
    write(output, &audio, sf_format)?;
    Ok(std::fs::read(output)?)
}

/// Loop length after import: with Sync, whole bars (at least one) and the excess cut, as a
/// REC Sync recording would be. A last bar missing under 5% (codec or save rounding, a
/// few milliseconds) is kept and padded with silence. Without Sync the original length.
pub fn fit_frames(frames: usize, bar: Option<usize>, max: usize) -> usize {
    match bar.filter(|b| *b > 0) {
        Some(bar) if max >= bar => {
            let nearly = usize::from(frames % bar >= bar - bar / 20);
            (frames / bar + nearly).clamp(1, max / bar) * bar
        }
        Some(_) => max,
        None => frames.min(max),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_loop_beyond_full_scale_is_lowered_and_never_folds() {
        let dir = tempfile::tempdir().unwrap();
        let wave = |level: f32| Audio {
            rate: 48_000,
            samples: (0..48_000)
                .flat_map(|n| [(n as f32 * 0.03).sin() * level; 2])
                .collect(),
        };
        let (loud, quiet) = (wave(1.212), wave(0.7));
        for (id, extension, format) in FORMATS.into_iter().chain([("daw", "wav", DELIVERY)]) {
            let path = dir.path().join(format!("{id}.{extension}"));
            let lowered = write(&path, &loud, format).unwrap();
            assert!((lowered - 1.845).abs() < 0.01, "{id} {lowered}");
            if !["ogg", "opus", "mp3"].contains(&id) {
                let gain = 10f64.powf(lowered / 20.) as f32;
                let back = read(&path, 2.).unwrap();
                let same = back.samples.iter().zip(&loud.samples);
                assert!(same.into_iter().all(|(a, b)| (a * gain - b).abs() < 1e-3), "{id}");
            }
            assert_eq!(write(&path, &quiet, format).unwrap(), 0.);
        }
        // SooperLooper reads the float format, which holds any level.
        let path = dir.path().join("float.wav");
        assert_eq!(write(&path, &loud, SF_FORMAT_WAV | SF_FORMAT_FLOAT).unwrap(), 0.);
        assert_eq!(read(&path, 2.).unwrap().samples, loud.samples);
    }

    #[test]
    fn imports_are_cut_to_whole_bars() {
        // 120 BPM 4/4 at 48 kHz: one bar is 96000 frames.
        assert_eq!(fit_frames(250_000, Some(96_000), 14_400_000), 192_000);
        assert_eq!(fit_frames(287_000, Some(96_000), 14_400_000), 288_000);
        // A saved 24-bar loop 145 frames short stays 24 bars.
        assert_eq!(fit_frames(1_295_855, Some(54_000), 14_400_000), 1_296_000);
        assert_eq!(fit_frames(40_000, Some(96_000), 14_400_000), 96_000);
        assert_eq!(fit_frames(250_000, None, 14_400_000), 250_000);
        assert_eq!(fit_frames(20_000_000, Some(96_000), 14_400_000), 14_400_000);
        assert_eq!(
            fit_frames(20_000_000, Some(100_000), 14_400_000),
            14_400_000 / 100_000 * 100_000
        );
    }
}
