/* Native fixture: generate a known stereo signal without Python in the callback. */
#include <jack/jack.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static jack_port_t *ports[2];
static _Atomic float level=.25f;
static int process(jack_nframes_t frames,void *unused) {
    (void)unused;
    float value=atomic_load(&level);
    for(int channel=0;channel<2;channel++) {
        float *samples=jack_port_get_buffer(ports[channel],frames);
        for(jack_nframes_t frame=0;frame<frames;frame++)samples[frame]=value;
    }
    return 0;
}
int main(void) {
    jack_status_t status;
    jack_client_t *client=jack_client_open("Audio_Test",JackNoStartServer,&status);
    if(!client)return 2;
    for(int channel=0;channel<2;channel++) {
        char name[32];snprintf(name,sizeof(name),"capture_%d",channel+1);
        ports[channel]=jack_port_register(client,name,JACK_DEFAULT_AUDIO_TYPE,JackPortIsOutput|JackPortIsPhysical,0);
        snprintf(name,sizeof(name),"playback_%d",channel+1);
        if(!ports[channel] || !jack_port_register(client,name,JACK_DEFAULT_AUDIO_TYPE,JackPortIsInput|JackPortIsPhysical,0))return 3;
    }
    jack_set_process_callback(client,process,NULL);
    if(jack_activate(client))return 4;
    char line[64];
    while(fgets(line,sizeof(line),stdin)) {
        /* Windows PowerShell may start its first line with a UTF-8 BOM. */
        const char *text=strncmp(line,"\xEF\xBB\xBF",3)?line:line+3;
        if(text[0]=='q')break;
        atomic_store(&level,strtof(text,NULL));
    }
    jack_client_close(client);
    return 0;
}
