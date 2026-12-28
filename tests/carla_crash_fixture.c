/* A plug-in that stops its host half a second after it starts playing. */
#include <stdint.h>
#include <stdlib.h>
typedef struct Descriptor Descriptor;
struct Descriptor {
    const char *URI;
    void *(*instantiate)(const Descriptor *, double, const char *, const void *const *);
    void (*connect_port)(void *, uint32_t, void *);
    void (*activate)(void *);
    void (*run)(void *, uint32_t);
    void (*deactivate)(void *);
    void (*cleanup)(void *);
    const void *(*extension_data)(const char *);
};
static void *create(const Descriptor *d, double rate, const char *bundle, const void *const *features) {
    return calloc(1, sizeof(uint32_t));
}
static void *create_failing(const Descriptor *d, double rate, const char *bundle, const void *const *features) {
    abort();
}
static void connect_port(void *handle, uint32_t port, void *data) {}
static void run(void *handle, uint32_t frames) {
    if ((*(uint32_t *)handle += frames) > 24000) abort();
}
static const Descriptor descriptors[] = {
    {"urn:fx-kit:crash-playing", create, connect_port, NULL, run, NULL, free, NULL},
    {"urn:fx-kit:crash-loading", create_failing, connect_port, NULL, run, NULL, free, NULL},
};
const Descriptor *lv2_descriptor(uint32_t index) {
    return index < 2 ? &descriptors[index] : NULL;
}
