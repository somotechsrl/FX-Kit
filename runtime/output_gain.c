/* Stereo output gain and peaks. The JACK callback never allocates or blocks. */
#include <jack/jack.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <math.h>

typedef struct {
    jack_client_t *client;
    jack_port_t *input[2], *output[2];
    _Atomic float target, peak[2];
    _Atomic int alive,reset;
    float gain, step;
} Output;

static void peak_max(_Atomic float *slot, float value) {
    float old=atomic_load_explicit(slot,memory_order_relaxed);
    while (value>old && !atomic_compare_exchange_weak_explicit(slot,&old,value,memory_order_relaxed,memory_order_relaxed)) {}
}

static int process(jack_nframes_t frames, void *opaque) {
    Output *state=opaque;
    const float *left=jack_port_get_buffer(state->input[0],frames);
    const float *right=jack_port_get_buffer(state->input[1],frames);
    float *out_left=jack_port_get_buffer(state->output[0],frames);
    float *out_right=jack_port_get_buffer(state->output[1],frames);
    float gain=atomic_exchange(&state->reset,0)?0:state->gain;
    float target=atomic_load_explicit(&state->target,memory_order_relaxed),peaks[2]={0,0};
    for (jack_nframes_t frame=0;frame<frames;frame++) {
        float change=target-gain;
        gain+=fmaxf(-state->step,fminf(state->step,change));
        out_left[frame]=left[frame]*gain;out_right[frame]=right[frame]*gain;
        peaks[0]=fmaxf(peaks[0],fabsf(out_left[frame]));peaks[1]=fmaxf(peaks[1],fabsf(out_right[frame]));
    }
    state->gain=gain;peak_max(&state->peak[0],peaks[0]);peak_max(&state->peak[1],peaks[1]);
    return 0;
}

static void shutdown(void *opaque) {Output *state=opaque;atomic_store(&state->alive,0);}

void *fx_output_open(const char *name) {
    Output *state=calloc(1,sizeof(*state));
    if (!state) return NULL;
    atomic_init(&state->target,0);atomic_init(&state->peak[0],0);atomic_init(&state->peak[1],0);atomic_init(&state->alive,0);atomic_init(&state->reset,0);
    jack_status_t status;
    state->client=jack_client_open(name,JackNoStartServer|JackUseExactName,&status);
    if (!state->client) {free(state);return NULL;}
    state->step=1.f/(jack_get_sample_rate(state->client)*.02f);
    const char *inputs[2]={"input_1","input_2"},*outputs[2]={"output_1","output_2"};
    for (int channel=0;channel<2;channel++) {
        state->input[channel]=jack_port_register(state->client,inputs[channel],JACK_DEFAULT_AUDIO_TYPE,JackPortIsInput,0);
        state->output[channel]=jack_port_register(state->client,outputs[channel],JACK_DEFAULT_AUDIO_TYPE,JackPortIsOutput,0);
        if (!state->input[channel] || !state->output[channel]) {jack_client_close(state->client);free(state);return NULL;}
    }
    atomic_store(&state->alive,1);
    jack_on_shutdown(state->client,shutdown,state);
    jack_set_process_callback(state->client,process,state);
    if (jack_activate(state->client)) {jack_client_close(state->client);free(state);return NULL;}
    return state;
}

int fx_output_alive(Output *state) {return atomic_load(&state->alive);}
void fx_output_gain(Output *state,float value,int reset) {
    if (isfinite(value)) atomic_store(&state->target,fmaxf(0,fminf(1.9952623f,value)));
    if (reset) atomic_store(&state->reset,1);
}
void fx_output_peaks(Output *state,float *values) {
    for (int channel=0;channel<2;channel++) values[channel]=atomic_exchange(&state->peak[channel],0);
}
void fx_output_close(Output *state) {
    if (atomic_load(&state->alive)) jack_deactivate(state->client);
    jack_client_close(state->client);free(state);
}

/* Graph clients need only a native shutdown flag. Never enter Python from a
 * Windows JACK notification thread owned by a different C runtime. */
typedef struct { jack_client_t *client; _Atomic int alive; } GraphContext;
static void graph_shutdown(void *opaque) {
    GraphContext *state=opaque; atomic_store(&state->alive,0);
}
void *fx_graph_open(const char *name) {
    GraphContext *state=calloc(1,sizeof(*state));
    if (!state) return NULL;
    atomic_init(&state->alive,1);
    jack_status_t status;
    state->client=jack_client_open(name,JackNoStartServer,&status);
    if (!state->client) { free(state); return NULL; }
    jack_on_shutdown(state->client,graph_shutdown,state);
    return state;
}
void *fx_graph_client(GraphContext *state) { return state->client; }
int fx_graph_alive(GraphContext *state) { return atomic_load(&state->alive); }
void fx_graph_close(GraphContext *state) { jack_client_close(state->client); free(state); }
