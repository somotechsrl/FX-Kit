/* Plays a sine and reports the longest silence heard back: "r" on standard
   input prints and resets "gap frames peak xruns". */
#include <jack/jack.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
static jack_port_t *out, *in;
static volatile unsigned long gap, frames, xruns, reset_wanted;
static volatile float peak;
static unsigned long run_length;
static double phase;
static int process(jack_nframes_t n, void *arg) {
    float *o = jack_port_get_buffer(out, n), *i = jack_port_get_buffer(in, n);
    if (reset_wanted) { gap = frames = xruns = run_length = 0; peak = 0; reset_wanted = 0; }
    for (jack_nframes_t k = 0; k < n; k++) {
        o[k] = 0.25f * (float)sin(phase);
        phase += 2 * M_PI * 997 / 48000;
        run_length = fabsf(i[k]) < 1e-6f ? run_length + 1 : 0;
        if (run_length > gap) gap = run_length;
        if (fabsf(i[k]) > peak) peak = fabsf(i[k]);
    }
    phase = fmod(phase, 2 * M_PI);
    frames += n;
    return 0;
}
static int xrun(void *arg) { xruns++; return 0; }
int main(void) {
    char line[16];
    jack_client_t *c = jack_client_open("Probe", JackNoStartServer, NULL);
    if (!c) return 1;
    out = jack_port_register(c, "out", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
    in = jack_port_register(c, "in", JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
    jack_set_process_callback(c, process, NULL);
    jack_set_xrun_callback(c, xrun, NULL);
    jack_activate(c);
    while (fgets(line, sizeof line, stdin)) {
        printf("%lu %lu %f %lu\n", gap, frames, peak, xruns);
        fflush(stdout);
        reset_wanted = 1;
    }
    jack_client_close(c);
    return 0;
}
