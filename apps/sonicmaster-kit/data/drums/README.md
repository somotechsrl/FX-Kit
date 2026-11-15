# Standalone drum library

510 authored grooves in 15 genres and eight kits, exported from IntervalsMaster
revision `05a1fc2692d36083ee371b5a7c2fa838546f101a` with its canonical
`drum_licks.calculate` and `fluid_banks.bank` APIs. No user recordings are included.
`manifest.json` lists all packaged sound banks and their SHA-256 hashes.

`patterns.json.gz` stores the canonical 32-bar, neutral-feel phrases for fill
intervals 0/2/4/8. Each hit is `[beat, MIDI pitch, velocity]`. Any whole-bar prefix
is playable at 30–240 BPM without stretching samples. Native playback selects
the nearest of the original three velocity layers, scales its gain, chokes hats,
and mixes natural decay tails across repeat boundaries. Stereo PCM is streamed
continuously through GStreamer/JACK; the intro is a separate, one-time prefix.

Regenerate with `packaging/export_drums.py` in a development environment containing
IntervalsMaster's Python dependencies, soundfonts and sfizz. This tooling is not
used at runtime. Keep the export cache: existing `.ogg` files are reused.

Pattern data: IntervalsMaster, GPL-3.0, see `LICENSES/IntervalsMaster-GPL-3.0.txt`.
AVL kits (Black Pearl, Red Zeppelin, Blonde Bop, Hot Rods, Buskman's Holiday):
Glen MacArthur, CC BY-SA 3.0. The included Ogg banks are derivative sample
previews rendered with FluidSynth; attribution and license text are in
`LICENSES/AVL-Drums-copyright.txt`.
TR-808 and Brushes: FluidR3, Frank Wen and contributors, MIT, see
`LICENSES/FluidR3-copyright.txt`.
Salamander: Alexander Holm, with SFZ reconstruction by kinwie and trimmed mapping
by Jesse Chappell; see `LICENSES/Salamander-SOURCES.json` and
`LICENSES/Salamander-README.md` for upstream attribution and licensing history.

Runtime requires neither IntervalsMaster nor its SoundFonts/sfizz/FluidSynth,
Docker, a network connection, nor a web server. The eight local Ogg banks
(three velocity layers each) carry the same samples used by IntervalsMaster.
