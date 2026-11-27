#!/usr/bin/python3
"""Run JACK audio checks in a private IPC namespace, away from live desktop audio."""
import os,shlex,subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
ENGINE=shlex.split(os.environ.get('FX_KIT_BUILD_ENGINE','sudo -n docker'))
image='fx-kit-runtime:'+(ROOT/'VERSION').read_text().strip()
for script,extra in (('routing_audio_smoke.py',['--library','/opt/fx-kit/runtime/output_gain.so']),('tuner_audio_smoke.py',[])):
    subprocess.run([*ENGINE,'run','--rm','--network','none','--ipc','private',
                    '--entrypoint','/usr/bin/python3','--mount',f'type=bind,src={ROOT},dst=/work',
                    '--workdir','/work',image,'tests/'+script,*extra],check=True)
print('Output gain and tuner validated with isolated JACK/IPC.')
