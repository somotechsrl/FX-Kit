#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef void *Handle;
typedef struct { const char *URI; void *data; } Feature;
typedef struct Descriptor Descriptor;
struct Descriptor {
    const char *URI;
    Handle (*instantiate)(const Descriptor *, double, const char *, const Feature *const *);
    void (*connect_port)(Handle, uint32_t, void *);
    void (*activate)(Handle);
    void (*run)(Handle, uint32_t);
    void (*deactivate)(Handle);
    void (*cleanup)(Handle);
    const void *(*extension_data)(const char *);
};
typedef struct { float *ports[6]; } Delay;
static Handle create(const Descriptor *d, double rate, const char *bundle, const Feature *const *features) {
    return calloc(1, sizeof(Delay));
}
static void connect_port(Handle handle, uint32_t port, void *data) {
    ((Delay *)handle)->ports[port] = data;
}
static void run(Handle handle, uint32_t frames) {
    float **ports = ((Delay *)handle)->ports;
    memcpy(ports[2], ports[0], frames * sizeof(float));
    memcpy(ports[3], ports[1], frames * sizeof(float));
    *ports[4] = *ports[5];
}
static const Descriptor descriptor = {
    "urn:fx-kit:latency-test", create, connect_port, NULL, run, NULL, free, NULL
};
const Descriptor *lv2_descriptor(uint32_t index) {
    return index == 0 ? &descriptor : NULL;
}
