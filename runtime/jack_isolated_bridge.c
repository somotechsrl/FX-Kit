/* One JACK client per graph. The two processes share stereo SPSC queues. */
#define _POSIX_C_SOURCE 200809L
#include <jack/jack.h>
#include <fcntl.h>
#include <math.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define CAPACITY 8192u
#define MASK (CAPACITY - 1u)
#define MIN_TARGET 512u
#define OUTPUT_PAIRS 64

typedef struct {
    _Atomic uint32_t read, write;
    float samples[CAPACITY][2];
} Queue;

typedef struct {
    Queue to_private, to_public;
    _Atomic uint32_t public_period;
} Bridge;

typedef struct {
    Queue *send, *receive;
    jack_port_t *in[2], *out[2];
    _Atomic(jack_port_t *) additional[OUTPUT_PAIRS - 1][2];
    _Atomic float targets[OUTPUT_PAIRS];
    float gains[OUTPUT_PAIRS];
    _Atomic uint32_t *public_period;
    float fraction, correction;
    int primed;
    _Atomic int alive;
} Client;

static volatile sig_atomic_t stopping;

static void stop(int unused) { (void)unused; stopping = 1; }
static void shutdown(void *opaque) { atomic_store(&((Client *)opaque)->alive, 0); }

static int process(jack_nframes_t frames, void *opaque)
{
    Client *client = opaque;
    const float *left = jack_port_get_buffer(client->in[0], frames);
    const float *right = jack_port_get_buffer(client->in[1], frames);
    float *out_left = jack_port_get_buffer(client->out[0], frames);
    float *out_right = jack_port_get_buffer(client->out[1], frames);

    Queue *queue = client->send;
    uint32_t write = atomic_load_explicit(&queue->write, memory_order_relaxed);
    uint32_t read = atomic_load_explicit(&queue->read, memory_order_acquire);
    if (frames <= CAPACITY - (write - read)) {
        for (uint32_t i = 0; i < frames; i++) {
            queue->samples[(write + i) & MASK][0] = left[i];
            queue->samples[(write + i) & MASK][1] = right[i];
        }
        atomic_store_explicit(&queue->write, write + frames, memory_order_release);
    }

    queue = client->receive;
    write = atomic_load_explicit(&queue->write, memory_order_acquire);
    read = atomic_load_explicit(&queue->read, memory_order_relaxed);
    uint32_t available = write - read;
    uint32_t period = atomic_load_explicit(client->public_period, memory_order_relaxed);
    uint32_t target = period > MIN_TARGET ? period : MIN_TARGET;
    if (available < frames + 4)
        client->primed = 0;
    if (!client->primed && available >= target + frames) {
        read = write - target - frames;
        available = write - read;
        client->fraction = 0;
        client->primed = 1;
    }
    if (!client->primed) {
        memset(out_left, 0, frames * sizeof(float));
        memset(out_right, 0, frames * sizeof(float));
        return 0;
    }

    /* The graphs have independent clocks at the same nominal sample rate. */
    float error = (float)available - (float)(target + frames / 2);
    float wanted = fmaxf(-.002f, fminf(.002f, error * .000002f));
    client->correction += .04f * (wanted - client->correction);
    float cursor = client->fraction;
    for (uint32_t i = 0; i < frames; i++) {
        uint32_t offset = (uint32_t)cursor;
        float mix = cursor - offset;
        const float *a = queue->samples[(read + offset) & MASK];
        const float *b = queue->samples[(read + offset + 1) & MASK];
        out_left[i] = a[0] + mix * (b[0] - a[0]);
        out_right[i] = a[1] + mix * (b[1] - a[1]);
        cursor += 1.f + client->correction;
    }
    uint32_t used = (uint32_t)cursor;
    client->fraction = cursor - used;
    atomic_store_explicit(&queue->read, read + used, memory_order_release);
    return 0;
}

static int process_public(jack_nframes_t frames, void *opaque)
{
    Client *client = opaque;
    atomic_store_explicit(client->public_period, frames, memory_order_relaxed);
    process(frames, opaque);
    float *main[2] = {jack_port_get_buffer(client->out[0], frames),
                      jack_port_get_buffer(client->out[1], frames)};
    for (int pair = OUTPUT_PAIRS - 1; pair >= 0; pair--) {
        jack_port_t *left = pair ? atomic_load(&client->additional[pair - 1][0]) : client->out[0];
        jack_port_t *right = pair ? atomic_load(&client->additional[pair - 1][1]) : client->out[1];
        if (!left || !right) continue;
        float target = atomic_load(&client->targets[pair]);
        float gain = client->gains[pair];
        float *out_left = jack_port_get_buffer(left, frames);
        float *out_right = jack_port_get_buffer(right, frames);
        for (uint32_t i = 0; i < frames; i++) {
            gain += fmaxf(-.001f, fminf(.001f, target - gain));
            out_left[i] = main[0][i] * gain;
            out_right[i] = main[1][i] * gain;
        }
        client->gains[pair] = gain;
    }
    return 0;
}

static void update_outputs(jack_client_t *jack, Client *state, const char *path)
{
    FILE *file = fopen(path, "r");
    if (!file) return;
    int active;
    float gain;
    for (int pair = 0; pair < OUTPUT_PAIRS && fscanf(file, "%d %f", &active, &gain) == 2; pair++) {
        if (pair && active) {
            for (int channel = 0; channel < 2; channel++) {
                if (atomic_load(&state->additional[pair - 1][channel])) continue;
                char name[24];
                snprintf(name, sizeof(name), "output_%d", pair * 2 + channel + 1);
                jack_port_t *port = jack_port_register(jack, name, JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
                if (port) atomic_store(&state->additional[pair - 1][channel], port);
            }
        }
        atomic_store(&state->targets[pair], gain);
    }
    fclose(file);
}

int main(int argc, char **argv)
{
    if (argc < 3 || argc > 4 || (strcmp(argv[1], "public") && strcmp(argv[1], "private")))
        return 2;
    int outer = !strcmp(argv[1], "public");
    int fd = open(argv[2], outer ? O_RDWR | O_CREAT | O_EXCL : O_RDWR, 0600);
    if (fd < 0 || (outer && ftruncate(fd, sizeof(Bridge)))) {
        perror("FX-Kit bridge");
        return 1;
    }
    Bridge *bridge = mmap(NULL, sizeof(Bridge), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (bridge == MAP_FAILED) {
        perror("FX-Kit bridge");
        return 1;
    }
    if (outer) {
        atomic_init(&bridge->to_private.read, 0);
        atomic_init(&bridge->to_private.write, 0);
        atomic_init(&bridge->to_public.read, 0);
        atomic_init(&bridge->to_public.write, 0);
        atomic_init(&bridge->public_period, 0);
    }

    Client state = {
        .send = outer ? &bridge->to_private : &bridge->to_public,
        .receive = outer ? &bridge->to_public : &bridge->to_private,
        .public_period = &bridge->public_period,
        .alive = 1,
    };
    atomic_init(&state.targets[0], 1.f);
    jack_status_t status;
    jack_client_t *jack = jack_client_open(outer ? "FX-Kit" : "FXKit_Bridge",
                                           JackNoStartServer | JackUseExactName, &status);
    if (!jack || jack_get_sample_rate(jack) != 48000 || jack_get_buffer_size(jack) > 1024) {
        fprintf(stderr, "FX-Kit JACK: richiesti 48000 Hz e un buffer fino a 1024 frame (stato %x)\n", status);
        return 1;
    }
    const char *input[2] = {"input_1", "input_2"}, *output[2] = {"output_1", "output_2"};
    const char *playback[2] = {"playback_1", "playback_2"}, *capture[2] = {"capture_1", "capture_2"};
    unsigned long flags = outer ? 0 : JackPortIsPhysical;
    for (int channel = 0; channel < 2; channel++) {
        state.in[channel] = jack_port_register(jack, outer ? input[channel] : playback[channel],
                                               JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput | flags, 0);
        state.out[channel] = jack_port_register(jack, outer ? output[channel] : capture[channel],
                                                JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput | flags, 0);
        if (!state.in[channel] || !state.out[channel])
            return 1;
    }
    signal(SIGTERM, stop);
    signal(SIGINT, stop);
    jack_on_shutdown(jack, shutdown, &state);
    if (jack_set_process_callback(jack, outer ? process_public : process, &state) || jack_activate(jack))
        return 1;

    const struct timespec delay = {.tv_nsec = 50000000};
    while (!stopping && atomic_load(&state.alive)) {
        if (outer && argc == 4) update_outputs(jack, &state, argv[3]);
        nanosleep(&delay, NULL);
    }
    jack_client_close(jack);
    munmap(bridge, sizeof(Bridge));
    return stopping ? 0 : 1;
}
