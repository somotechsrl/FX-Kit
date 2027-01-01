/* Opens and closes a JACK client again and again. Several copies of it at once
 * check that no program loses the answer of the server to another one.
 * Arguments: client name, seconds. */
#include <jack/jack.h>
#include <stdio.h>
#include <stdlib.h>
#include <windows.h>

static volatile LONG64 began;
static volatile LONG count;
static const char *name;
__attribute__((noreturn)) static DWORD WINAPI watch(void *unused) {
    (void)unused;
    for (;;) {
        Sleep(200);
        LONG64 start = began;
        if (start && GetTickCount64() - start > 8000) {
            printf("%s: blocked after %ld\n", name, count);
            fflush(stdout);
            TerminateProcess(GetCurrentProcess(), 3);
        }
    }
}
int main(int argc, char **argv) {
    if (argc < 3) return 64;
    name = argv[1];
    ULONGLONG end = GetTickCount64() + 1000ull * atoi(argv[2]);
    CreateThread(NULL, 0, watch, NULL, 0, NULL);
    while (GetTickCount64() < end) {
        jack_status_t status = 0;
        began = GetTickCount64();
        jack_client_t *client = jack_client_open(name, JackNoStartServer | JackUseExactName, &status);
        if (!client) {
            printf("%s: not opened after %ld, status %#x\n", name, count, status);
            return 2;
        }
        count++;
        jack_client_close(client);
        began = 0;
        Sleep(rand() % 4);
    }
    printf("%s: %ld clients\n", name, count);
    return 0;
}
