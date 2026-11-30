"""Switch real JACK input/output connections on a private dummy server."""
import argparse,ctypes as C,json,os,subprocess,sys,tempfile,time
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
from jack_graph import JackGraph
from tonelib_inputs import select_endpoint
from output_level import destination_client,bus_ports,OUTPUT_CLIENT,read_state,set_level,level_db
from tonelib_inputs import selected_outputs
from editor_chain import apply_processor_routes,plan
from device_settings import save

parser=argparse.ArgumentParser();parser.add_argument('--library',default=str(ROOT/'runtime/output_gain.so'))
parser.add_argument('--post-fx',action='store_true')
args=parser.parse_args()


with tempfile.TemporaryDirectory() as directory,tempfile.TemporaryFile() as log:
    os.environ.update(JACK_DEFAULT_SERVER='fx_routes_'+str(os.getpid()),XDG_CONFIG_HOME=directory,
                      FX_KIT_APP='tlzoom-kit',FX_KIT_ROOT=str(Path(directory)/'kit'),XDG_RUNTIME_DIR=str(Path(directory)/'run'))
    (Path(directory)/'run').mkdir(mode=0o700)
    kit=Path(directory)/'kit';(kit/'config').mkdir(parents=True)
    (kit/'config/kit.json').write_bytes((ROOT/'apps/tlzoom-kit/config/kit.json').read_bytes())
    server=subprocess.Popen(['jackd','-r','-n',os.environ['JACK_DEFAULT_SERVER'],'-d','dummy','-r','48000','-p','256','-w','5333'],stdout=log,stderr=log)
    clients=[];callbacks=[];worker=None
    try:
        time.sleep(1)
        config=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text())
        specs={'DeviceIn':[(f'capture_{n}',6) for n in (1,2)],
               'FXKit_Device_in':[(f'capture_{n}',2) for n in (1,2)],
               'DeviceOut':[(f'playback_{n}',5) for n in (1,2,3,4)],
               'FXKit_Carla':[(f'audio-in{n}',1) for n in (1,2)]+[(f'audio-out{n}',2) for n in (1,2)],
               'JUCEJack':[(f'in_{n}',1) for n in (1,2)]+[(f'out_{n}',2) for n in (1,2)],
               'TLZoom_Drums':[(f'out_{n}',2) for n in (1,2)]}
        for n in range(1,5):
            client='TLZoom_Looper'+(f'_{n}' if n>1 else '')
            specs[client]=[(f'common_in_{c}',1) for c in (1,2)]+[(f'common_out_{c}',2) for c in (1,2)]
        tone_clients={'TLZoom_Looper'}
        for name,ports in specs.items():
            graph=JackGraph(name);clients.append(graph);lib=graph.lib
            lib.jack_port_register.argtypes=[C.c_void_p,C.c_char_p,C.c_char_p,C.c_ulong,C.c_ulong]
            lib.jack_port_register.restype=C.c_void_p
            registered=[]
            for port,flags in ports:
                pointer=lib.jack_port_register(graph.client,port.encode(),b'32 bit float mono audio',flags,0);assert pointer
                if flags&2:registered.append(pointer)
            lib.jack_port_get_buffer.argtypes=[C.c_void_p,C.c_uint];lib.jack_port_get_buffer.restype=C.c_void_p
            callback_type=C.CFUNCTYPE(C.c_int,C.c_uint,C.c_void_p)
            def make_callback(lib,outputs,name):
                position=[0]
                @callback_type
                def process(frames,_):
                    tone=name in tone_clients
                    audio=(.1*np.sin(2*np.pi*220*(position[0]+np.arange(frames))/48000)).astype(np.float32) if tone else None
                    for port in outputs:
                        buffer=lib.jack_port_get_buffer(port,frames)
                        if tone:C.memmove(buffer,audio.ctypes.data,frames*4)
                        else:C.memset(buffer,0,frames*4)
                    position[0]+=frames;return 0
                return process
            callback=make_callback(lib,registered,name);callbacks.append(callback)
            lib.jack_set_process_callback.argtypes=[C.c_void_p,callback_type,C.c_void_p]
            assert lib.jack_set_process_callback(graph.client,callback,None)==0
            lib.jack_activate.argtypes=[C.c_void_p];lib.jack_activate.restype=C.c_int
            assert lib.jack_activate(graph.client)==0
        graph=clients[0]
        worker=subprocess.Popen([sys.executable,str(ROOT/'runtime/output_service.py'),'--library',args.library],stdout=log,stderr=log)
        deadline=time.monotonic()+6
        while len(bus_ports(graph.read(),OUTPUT_CLIENT,False))<2 or len(bus_ports(graph.read(),OUTPUT_CLIENT,True))<2:
            if time.monotonic()>deadline:raise AssertionError(('Output stage not ready',worker.poll(),read_state()))
            time.sleep(.05)
        editor=config['effect_control']['devices']['carla']['audio_editor']
        owned=[profile['audio_editor'] for profile in config['effect_control']['devices'].values() if profile.get('audio_mode')=='processor']
        # Ignore loop-bypass flags left behind by older installations.
        save(bypassed_sources=['TLZoom_Looper'])
        def apply(post_enabled=(),*,direct=False):
            if direct:
                sys.path.insert(0,str(ROOT/'apps/tlzoom-kit/bin'))
                from zoom_device import plan as direct_plan
                add,remove=direct_plan(graph.read(),input_source='jack',post_enabled=post_enabled,loop_config=config,owned_editors=owned)
            else:
                add,remove=plan(graph.read(),config,editor,'TLZoom_Drums',post_enabled=post_enabled,owned_editors=owned)
            for fn,edges in ((graph.lib.jack_connect,add),(graph.lib.jack_disconnect,remove)):
                for source,target in edges:assert fn(graph.client,source.encode(),target.encode())==0,(source,target)
            deadline=time.monotonic()+4
            expected=selected_outputs(graph.read(),config)
            while time.monotonic()<deadline:
                if {tuple(output['ports']) for output in read_state().get('outputs',[])}=={tuple(group) for group in expected} and read_state().get('ready'):break
                if worker.poll() is not None:raise AssertionError(('output worker exited',worker.returncode))
                time.sleep(.05)
            time.sleep(.1)
            return graph.read()
        def wait_peak(names,db):
            deadline=time.monotonic()+4
            while time.monotonic()<deadline:
                state=read_state();peaks=next((item['peaks'] for item in state.get('outputs',[]) if item['ports']==names),[])
                if len(peaks)==2 and all(peak is not None and abs(peak-db)<.5 for peak in peaks):return
                time.sleep(.05)
            raise AssertionError(('Output meter',db,read_state()))
        first=['DeviceOut:playback_1','DeviceOut:playback_2']
        second=['DeviceOut:playback_3','DeviceOut:playback_4']
        from tonelib_inputs import available_inputs
        save(device='pocket')
        usb=[f'FXKit_Device_in:capture_{n}' for n in (1,2)]
        for n,port in enumerate(usb,1):assert (f'Pocket Master · {n}',[port]) in available_inputs(graph.read())
        select_endpoint(graph.read(),'input',usb)
        ports=apply()
        for n,port in enumerate(usb,1):assert ports[f'FXKit_Carla:audio-in{n}']['connections']==[port]
        print('Real JACK: USB capture bridge without physical flag is visible and selectable in stereo')
        select_endpoint(graph.read(),'input',['DeviceIn:capture_1'])
        select_endpoint(graph.read(),'output',first)
        apply();wait_peak(first,-20.)
        set_level(second,-12.)
        select_endpoint(graph.read(),'input',['DeviceIn:capture_2'])
        select_endpoint(graph.read(),'output',second,active=True)
        ports=apply();wait_peak(first,-20.);wait_peak(second,-32.)
        for channel in (1,2):
            assert ports[f'FXKit_Carla:audio-in{channel}']['connections']==['DeviceIn:capture_2']
            for names in (first,second):
                assert destination_client(names)+f':output_{channel}' in ports[names[channel-1]]['connections']
            assert f'TLZoom_Drums:out_{channel}' in ports[bus_ports(ports,OUTPUT_CLIENT,False)[channel-1]]['connections']
            for n in range(1,5):
                client='TLZoom_Looper'+(f'_{n}' if n>1 else '')
                assert ports[f'{client}:common_out_{channel}']['connections']==[bus_ports(ports,OUTPUT_CLIENT,False)[channel-1]]
        ports=apply(direct=True)
        for channel,bus in enumerate(bus_ports(ports,OUTPUT_CLIENT,False),1):
            assert 'DeviceIn:capture_2' in ports[bus]['connections']
            assert editor['outputs'][channel-1] not in ports[bus]['connections']
        gfx=config['effect_control']['devices']['gfx']['audio_editor']
        for processor in (gfx,editor):
            added,removed=plan(graph.read(),config,processor,'TLZoom_Drums',owned_editors=owned)
            targets={target for source,target in added if source in processor['outputs']}
            buses=bus_ports(graph.read(),OUTPUT_CLIENT,False)
            assert set(buses)<=targets
            def connect(client,source,target):
                name=target.decode()
                if name in targets:
                    connections=graph.read()[name]['connections']
                    if name in buses:
                        assert not set(connections).intersection(
                            ['DeviceIn:capture_2',*editor['outputs'],*gfx['outputs']]),name
                    else:
                        assert not connections,name
                return graph.lib.jack_connect(client,source,target)
            from types import SimpleNamespace
            routing_client=SimpleNamespace(client=graph.client,lib=SimpleNamespace(
                jack_connect=connect,jack_disconnect=graph.lib.jack_disconnect))
            apply_processor_routes(routing_client,added,removed,processor)
            ports=graph.read()
            assert all(source in ports[target]['connections'] for source,target in added if target in targets)
        tone_clients.clear()
        tone_clients.add('FXKit_Carla')
        wait_peak(first,-20.);wait_peak(second,-32.)
        save(monitor_enabled=False)
        ports=apply()
        for channel,bus in enumerate(bus_ports(ports,OUTPUT_CLIENT,False),1):
            assert editor['outputs'][channel-1] not in ports[bus]['connections']
            assert editor['outputs'][channel-1] in ports[f'TLZoom_Looper:common_in_{channel}']['connections']
        wait_peak(first,-121.);wait_peak(second,-121.)
        save(monitor_enabled=True)
        ports=apply()
        assert all(source in ports[bus]['connections'] for source,bus in
                   zip(editor['outputs'],bus_ports(ports,OUTPUT_CLIENT,False)))
        wait_peak(first,-20.)
        tone_clients.clear()
        tone_clients.add('TLZoom_Looper')
        if args.post_fx:
            from post_fx_gui_check import check_post_fx
            check_post_fx(ROOT,Path(directory),config,graph,log,apply,lambda:wait_peak(first,-20.))
            ports=apply()
        set_level(second,-60.);wait_peak(second,-121.);wait_peak(first,-20.)
        set_level(second,-12.);wait_peak(second,-32.)
        select_endpoint(ports,'output',first,active=False);ports=apply();wait_peak(second,-32.)
        assert all(not ports[name]['connections'] for name in first)
        select_endpoint(ports,'output',second,active=False);ports=apply()
        assert all(not ports[name]['connections'] for name in first+second)
        print('Real JACK: output selection, independent saved gain, stereo meter at -20/-32 dB and mute OK')
    finally:
        if worker is not None:
            worker.terminate()
            try:worker.wait(timeout=3)
            except subprocess.TimeoutExpired:worker.kill();worker.wait()
        log.seek(0);(ROOT/'.cache-build/output-smoke-last.log').write_bytes(log.read())
        for client in reversed(clients):client.close()
        server.terminate();server.wait(timeout=5)
