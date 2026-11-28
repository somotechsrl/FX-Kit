#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <jack/jack.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef void *(*symbol_lookup)(void *, const char *);
typedef jack_client_t *(*open_client)(const char *, jack_options_t, jack_status_t *, ...);
typedef int (*connect_ports)(jack_client_t *, const char *, const char *);
typedef int (*open_file)(const char *, int, ...);

static symbol_lookup real_lookup(void)
{
    return (symbol_lookup)dlvsym(RTLD_NEXT, "dlsym", "GLIBC_2.2.5");
}

static void *jack_symbol(const char *symbol)
{
    symbol_lookup lookup = real_lookup();
    void *library = dlopen("libjack.so.0", RTLD_LAZY | RTLD_LOCAL);
    return library && lookup ? lookup(library, symbol) : NULL;
}

int open(const char *path, int flags, ...)
{
    open_file original = (open_file)real_lookup()(RTLD_NEXT, "open");
    char private_lock[PATH_MAX];
    const char *home = getenv("HOME");
    const char *filename = strrchr(path, '/');
    filename = filename ? filename + 1 : path;
    /* JUCE uses a machine-wide lock for its standalone application. */
    if (home && getenv("FX_KIT_JACK_NAME") && strstr(filename, "juceAppLock_")) {
        int length = snprintf(private_lock, sizeof private_lock, "%s/%s", home, filename);
        if (length > 0 && (size_t)length < sizeof private_lock)
            path = private_lock;
    }

    if ((flags & O_CREAT) || (flags & O_TMPFILE) == O_TMPFILE) {
        va_list extra;
        va_start(extra, flags);
        mode_t mode = va_arg(extra, mode_t);
        va_end(extra);
        return original(path, flags, mode);
    }
    return original(path, flags);
}

jack_client_t *jack_client_open(const char *name, jack_options_t options, jack_status_t *status, ...)
{
    open_client open = (open_client)jack_symbol("jack_client_open");
    if (!open)
        return NULL;

    const char *arguments[2] = {NULL, NULL};
    unsigned int index = 0;
    va_list extra;
    va_start(extra, status);
    if (options & JackServerName)
        arguments[index++] = va_arg(extra, const char *);
    if (options & JackSessionID)
        arguments[index] = va_arg(extra, const char *);
    va_end(extra);

    const char *assigned = getenv("FX_KIT_JACK_NAME");
    if (assigned && *assigned) {
        name = assigned;
        options |= JackUseExactName | JackNoStartServer;
    }
    return open(name, options, status, arguments[0], arguments[1]);
}

int jack_connect(jack_client_t *client, const char *source, const char *destination)
{
    const char *assigned = getenv("FX_KIT_JACK_NAME");
    if (assigned && *assigned)
        return 0; /* FX-Kit owns the connections for this instance. */
    connect_ports connect = (connect_ports)jack_symbol("jack_connect");
    return connect ? connect(client, source, destination) : -1;
}

void *dlsym(void *library, const char *symbol)
{
    symbol_lookup lookup = real_lookup();
    if (!lookup)
        return NULL;
    void *found = lookup(library, symbol);
    if (found && getenv("FX_KIT_JACK_NAME")) {
        if (strcmp(symbol, "jack_client_open") == 0)
            return (void *)jack_client_open;
        if (strcmp(symbol, "jack_connect") == 0)
            return (void *)jack_connect;
    }
    return found;
}
