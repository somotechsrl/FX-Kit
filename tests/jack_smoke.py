"""Cold-start the bundled JACK D-Bus server on a dummy backend, no hardware."""
import subprocess,time
entry=['python3','/opt/fx-kit/runtime/entry.py']
assert subprocess.run(entry+['jack-probe']).returncode==3
server=subprocess.Popen(entry+['jack-server'])
try:
    deadline=time.monotonic()+10
    while time.monotonic()<deadline:
        if subprocess.run(entry+['jack-probe']).returncode==0:break
        time.sleep(.1)
    else:raise RuntimeError('Bundled JACK did not acquire its D-Bus name')
    subprocess.run(['jack_control','ds','dummy','dps','rate','48000','dps','period','256','start'],check=True)
    subprocess.run(['jack_lsp'],check=True)
    subprocess.run(['jack_control','stop'],check=True)
    print('Cold-start JACK dummy backend verified without host packages or audio devices.',flush=True)
finally:
    server.terminate();server.wait(timeout=10)
