"""Preserve the native ToneLib Zoom profile and shared JACK settings."""
from pathlib import Path

def install_profile(root,home,force=False):
 target=home/'.config/ToneLib Zoom/ToneLib Zoom.cfg'
 if target.exists():return False
 source=root/'config/ToneLib Zoom/ToneLib Zoom.cfg'
 if not source.exists():return False
 import shutil
 target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
 return True

def fresh_qjackctl(home):
 path=home/'.config/rncbc.org/QjackCtl.conf'
 if path.exists():return
 path.parent.mkdir(parents=True,exist_ok=True)
 path.write_text('''[Options]\nDBusEnabled=true\nJackDBusEnabled=true\nStartJack=false\nStopJack=false\nStartupScript=false\nPostStartupScript=false\nShutdownScript=false\nPostShutdownScript=false\n[Settings]\nDriver=dummy\nSampleRate=48000\nFrames=256\nPeriods=1\nRealtime=true\nMidiDriver=none\nServer=jackd\n''')
