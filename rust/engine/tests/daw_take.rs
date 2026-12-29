//! Measures a take on a real JACK server. Two separate clients stand for the card and its
//! player: whatever leaves the speakers is played back at once by a perfect musician.
//! Run through `packaging/validate_audio_runtime.py --rust-take`, never on the live server.
use fx_kit_engine::daw_take::{Grid, Take};
use jack::{Client, ClientOptions, Control, ProcessScope, jack_sys as j};
use std::{
    ffi::c_void,
    sync::{
        Arc,
        atomic::{AtomicU32, Ordering},
    },
    time::{Duration, Instant},
};

const TABLE: usize = 1 << 17;
/// Declares the delay of a card port, as the JACK drivers and the bridges do.
struct Card {
    port: *mut j::jack_port_t,
    own: u32,
    frames: u32,
}
unsafe extern "C" fn latency(mode: j::jack_latency_callback_mode_t, data: *mut c_void) {
    // SAFETY: the card outlives its client and the port belongs to it.
    unsafe {
        let card = &*(data as *const Card);
        if mode == card.own {
            let mut range = j::jack_latency_range_t {
                min: card.frames,
                max: card.frames,
            };
            j::jack_port_set_latency_range(card.port, mode, &mut range);
        }
    }
}
fn declare(client: &Client, port: *mut j::jack_port_t, own: u32, frames: u32) {
    let card = Box::leak(Box::new(Card { port, own, frames }));
    // SAFETY: the client is not active yet and the card is never freed.
    let failed = unsafe {
        j::jack_set_latency_callback(client.raw(), Some(latency), (card as *mut Card).cast())
    };
    assert_eq!(failed, 0);
}

fn measure(input: u32, output: u32, wrong: i32, grid: Grid) -> i64 {
    let flags = || ClientOptions::NO_START_SERVER | ClientOptions::USE_EXACT_NAME;
    let table: Arc<Vec<AtomicU32>> = Arc::new((0..TABLE).map(|_| AtomicU32::new(0)).collect());
    let round = (input + output) as usize;

    let (speakers, _) = Client::new("Speakers", flags()).unwrap();
    let heard = speakers
        .register_port("in", jack::AudioIn::default())
        .unwrap();
    declare(&speakers, heard.raw(), j::JackPlaybackLatency, output);
    let write = table.clone();
    let speakers = speakers
        .activate_async(
            (),
            jack::contrib::ClosureProcessHandler::new(move |_: &Client, p: &ProcessScope| {
                let at = p.last_frame_time() as usize;
                for (i, v) in heard.as_slice(p).iter().enumerate() {
                    write[(at + i) % TABLE].store(v.to_bits(), Ordering::Relaxed);
                }
                Control::Continue
            }),
        )
        .unwrap();
    let (guitar, _) = Client::new("Guitar", flags()).unwrap();
    let mut played = guitar
        .register_port("out", jack::AudioOut::default())
        .unwrap();
    declare(&guitar, played.raw(), j::JackCaptureLatency, input);
    let guitar = guitar
        .activate_async(
            (),
            jack::contrib::ClosureProcessHandler::new(move |_: &Client, p: &ProcessScope| {
                let at = p.last_frame_time() as usize;
                for (i, v) in played.as_mut_slice(p).iter_mut().enumerate() {
                    let bits = table[(at + i).wrapping_sub(round) % TABLE].load(Ordering::Relaxed);
                    *v = f32::from_bits(bits);
                }
                Control::Continue
            }),
        )
        .unwrap();

    // Noise has a single alignment: any shift is visible and measurable.
    let mut seed = 1u32;
    let base: Vec<[f32; 2]> = (0..grid.length())
        .map(|_| {
            seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            [(seed >> 16) as f32 / 65_536. - 0.5; 2]
        })
        .collect();
    let take = Take::new("Take", grid, base.clone(), 300).unwrap();
    let graph = speakers.as_client();
    graph
        .connect_ports_by_name("Take:output_1", "Speakers:in")
        .unwrap();
    graph
        .connect_ports_by_name("Guitar:out", "Take:input_1")
        .unwrap();
    let deadline = Instant::now() + Duration::from_secs(3);
    while take.latency() != (input, output) {
        assert!(Instant::now() < deadline, "latency {:?}", take.latency());
        std::thread::sleep(Duration::from_millis(5));
    }
    assert!(!take.finished() && take.beat() <= -f64::from(grid.count_in * grid.meter) + 1e-3);
    take.start(wrong).unwrap();
    assert!(take.start(0).is_err());
    let deadline = Instant::now() + Duration::from_secs(20);
    while !take.finished() {
        assert!(take.alive() && Instant::now() < deadline);
        std::thread::sleep(Duration::from_millis(5));
    }
    let audio = take.finish().unwrap();
    assert_eq!(audio.frames(), grid.length());
    drop((guitar, speakers));
    let middle = grid.length() / 2;
    let shift = (-3_000i64..=3_000)
        .find(|s| {
            (0..256).all(|i| {
                let got = audio.samples[(middle + i) * 2];
                (got - base[(middle as i64 + i as i64 - s) as usize][0]).abs() < 1e-6
            })
        })
        .expect("the performance is not in the take");
    if shift == 0 {
        // From the first frame to the last one, nothing lost at either end.
        assert!(
            base.iter()
                .zip(audio.samples.as_chunks::<2>().0)
                .all(|(a, b)| (a[0] - b[0]).abs() < 1e-6)
        );
    }
    shift
}

#[test]
#[ignore = "needs a private JACK server"]
fn a_take_lands_on_the_beat_whatever_the_card_delay() {
    let grid = |tempo, meter, bars, count_in| Grid {
        rate: 48_000,
        tempo,
        meter,
        bars,
        count_in,
    };
    // The delays read on the workstation, a slow card, an uneven one and odd tempos.
    for (input, output, grid) in [
        (544, 544, grid(120., 4, 1, 1)),
        (2_048, 4_096, grid(180., 3, 1, 1)),
        (333, 1_021, grid(197., 5, 1, 0)),
        (256, 512, grid(97., 7, 1, 1)),
    ] {
        let shift = measure(input, output, 0, grid);
        println!("card {input}+{output} frames, {grid:?}: shift {shift}");
        assert_eq!(shift, 0);
    }
    // The manual correction moves the take by exactly that amount.
    assert_eq!(measure(544, 544, -1_088, grid(240., 4, 1, 0)), 1_088);
    assert_eq!(measure(544, 544, 48, grid(240., 4, 1, 0)), -48);
}
