"""Real embedded Guitarix and two loop engines, isolated from desktop and audio.

Run under xvfb-run and dbus-run-session; JACK uses a named dummy server.
Settings and recordings live in a temporary HOME, with no MIDI devices in the
graph. ALSA's sequencer device must be accessible for SooperLooper's virtual
MIDI port; no physical MIDI device is discovered or connected. Screenshots are
written only when FX_KIT_SCREENSHOTS is supplied.
"""
import json, os, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
BASE=Path(__file__).resolve().parents[1]
if not (BASE/'runtime').is_dir():BASE=Path('/opt/fx-kit')
sys.path.insert(0,str(BASE/'runtime'))


def wait(fn,seconds=25):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        try:
            result=fn()
            if result:return result
        except (OSError,ValueError,KeyError):pass
        time.sleep(.1)
    raise AssertionError('Timed out')


def main():
    with tempfile.TemporaryDirectory(prefix='guitarix-embed-') as directory:
        home=Path(directory);root=home/'kit';shutil.copytree(BASE/'apps/guitarix-kit',root)
        for name in ('state','log'):(root/name).mkdir()
        (home/'run').mkdir(mode=0o700);(home/'commands').mkdir()
        (home/'no-alsa/seq').mkdir(parents=True);(home/'no-alsa/seq/clients').write_text('')
        ctl=home/'commands/jack_control';ctl.write_text('#!/bin/sh\nexit 0\n');ctl.chmod(0o755)
        server='guitarix-test-'+str(os.getpid())
        os.environ.update(HOME=directory,XDG_CONFIG_HOME=str(home/'settings'),XDG_RUNTIME_DIR=str(home/'run'),
                          JACK_DEFAULT_SERVER=server,FX_KIT_APP='guitarix-kit',FX_KIT_ROOT=str(root),
                          FX_KIT_UNITS=str(home/'units'),FX_KIT_MULTI_LOOP='1',FX_KIT_AUDIO_SOURCE='ardour',
                          FX_KIT_ASOUND_ROOT=str(home/'no-alsa'),
                          PATH=str(home/'commands')+':'+str(BASE/'runtime')+':'+os.environ['PATH'],
                          PYTHONPATH=str(BASE/'runtime'))
        # Tell the editor which private test JACK server to use explicitly.
        from app_resources import APPS
        APPS['guitarix-kit']['editor_command']+=['-s',server]
        from units import stop_all, active
        log=(home/'jack.log').open('w')
        jack=subprocess.Popen(['jackd','--no-realtime','-n',server,'-d','dummy','-r','48000','-p','256'],stdout=log,stderr=log)
        wm=subprocess.Popen(['openbox','--sm-disable'],stdout=log,stderr=log)
        try:
            time.sleep(1)
            from embedded_app import main as launch, read_state
            launch()
            from drums_config import RUNTIME,STATUS
            gui=read_state(RUNTIME/'guitarix-gui.json')
            nested=dict(os.environ,DISPLAY=gui['display'],XAUTHORITY=gui['xauthority'])
            def windows(env=None):return subprocess.check_output(['wmctrl','-lpG'],env=env,text=True).splitlines()
            host=wait(lambda:next((row.split()[0] for row in windows() if row.endswith(' Guitarix')),None))
            editor=wait(lambda:next((row.split()[0] for row in windows(nested) if 'Guitarix:' in row),None))
            print('Embedded editor:',windows(nested),flush=True)
            assert not any('GUITARIX ERROR' in row for row in windows(nested)),windows(nested)
            from jack_graph import JackGraph
            graph=JackGraph('GuitarixSmoke')
            config=json.loads((root/'config/kit.json').read_text())
            from multi_loop import instance
            expected={(f'FXKit_Guitarix:out_{channel-1}',f'{instance(config,number)["config"]["jack_client"]}:common_in_{channel}') for number in range(1,config['instances']+1) for channel in (1,2)}
            def connected():
                g=graph.read()
                return all(b in g.get(a,{}).get('connections',[]) for a,b in expected)
            wait(connected)
            assert len(read_state(STATUS)['loops'])==3
            assert not any(name.startswith('JUCEJack:') for name in graph.read())
            from osc import encode,decode
            udp=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);udp.bind(('127.0.0.1',0));udp.settimeout(1)
            url=f'osc.udp://127.0.0.1:{udp.getsockname()[1]}/'
            def value(number,key):
                udp.sendto(encode('/sl/0/get',key,url,'/smoke'),('127.0.0.1',config['osc_port']+number-1))
                return decode(udp.recv(8192))[1][2]
            assert all(value(number,'state')==0 for number in range(1,config['instances']+1))
            # Only the first engine monitors the live processed signal.
            for number in range(1,config['instances']+1):
                udp.sendto(encode('/get','dry',url,'/smoke'),('127.0.0.1',config['osc_port']+number-1))
                assert decode(udp.recv(8192))[1][-1]==(1. if number==1 else 0.)
                with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as control:
                    control.sendto(b'record_play',str(RUNTIME/instance(config,number)['socket']))
                wait(lambda:value(number,'state')==2);time.sleep(.25)
                with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as control:
                    control.sendto(b'record_play',str(RUNTIME/instance(config,number)['socket']))
                wait(lambda:value(number,'state')==4)
            import gi
            gi.require_version('Gdk','3.0')
            from gi.repository import Gdk
            output=os.environ.get('FX_KIT_SCREENSHOTS')
            scale=int(os.environ.get('GDK_SCALE','1'))
            for width,height in ((1506,920),(900,700)):
                subprocess.run(['wmctrl','-ir',host,'-e',f'0,0,0,{width*scale},{height*scale}'],check=True)
                time.sleep(2)
                host_row=next(row.split(None,8) for row in windows() if row.startswith(host))
                assert int(host_row[5])<=width*scale+8,(width,host_row)
                rows=windows(nested)
                assert len([r for r in rows if 'Guitarix:' in r])==1,rows
                # Native minimum must always be honoured, including after shrink.
                row=next(r.split(None,8) for r in rows if r.startswith(editor))
                hints=subprocess.check_output(['xprop','-id',editor,'WM_NORMAL_HINTS'],env=nested,text=True)
                from window_layout import minimum_size
                minimum=minimum_size(hints,(848,350))
                assert int(row[5])>=minimum[0] and int(row[6])>=minimum[1],(row,minimum)
                if output:
                    Path(output).mkdir(parents=True,exist_ok=True)
                    display=Gdk.Display.get_default();screen=display.get_default_screen();window=screen.get_root_window()
                    pixbuf=Gdk.pixbuf_get_from_window(window,0,0,screen.get_width(),screen.get_height())
                    pixbuf.savev(str(Path(output)/f'guitarix-{width}x{height}.png'),'png',[],[])
            graph.close();udp.close()
            subprocess.run(['wmctrl','-ic',host],check=True)
            wait(lambda:not active('guitarix-gui'))
            assert (root/'state/editor-config/guitarix/ui_rc').is_file()
            saved=list((root/'state/editor-config/guitarix').glob('*_rc'))
            assert any(p.name!='ui_rc' for p in saved),saved
            assert (root/'state/looper.slsess').is_file()
            for number in range(2,config['instances']+1):
                assert (root/f'state/looper-{number}.slsess').is_file()
            print('Guitarix embedded, four real engines Rec/Play, one live monitor, resize and settings OK',flush=True)
        finally:
            stop_all();wm.terminate();wm.wait(timeout=5);jack.terminate();jack.wait(timeout=10)
            if sys.exc_info()[0]:
                for p in (home/'units').glob('*.log'):print(p.name,p.read_text()[-3500:])
                for p in (root/'log').glob('*.log'):print(p.name,p.read_text()[-3500:])

if __name__=='__main__':main()
