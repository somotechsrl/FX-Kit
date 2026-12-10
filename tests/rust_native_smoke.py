"""Exercise native GTK layouts without opening audio, MIDI or personal data."""
from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
binary = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'target/debug/fx-kit-native'
for width in (1500, 1180, 981, 720, 390, 320):
    env = dict(os.environ, GSK_RENDERER='cairo')
    subprocess.run(['xvfb-run', '-a', '-s', '-screen 0 1600x1000x24 -nolisten tcp',
                    str(binary), '--smoke', '--width', str(width), '--screenshot',
                    str(ROOT / f'.cache-build/rust-native-{width}.png')],
                   env=env, check=True, timeout=20)

for width in (1180,720,390,320):
    subprocess.run(['xvfb-run','-a','-s','-screen 0 1600x1000x24 -nolisten tcp',str(binary),'--preview','--smoke-popups','--width',str(width)],env=dict(os.environ,GSK_RENDERER='cairo'),check=True,timeout=20)
