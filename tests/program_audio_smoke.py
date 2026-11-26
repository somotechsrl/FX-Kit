"""Exercise real appsrc feeding across scene boundaries without an audio restart."""
import sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'runtime'))
import gi
gi.require_version('Gst','1.0')
from gi.repository import Gst
from synthetic_drums import SyntheticDrums
from scene_program import SceneProgram
Gst.init(None)
scenes=[]
for frames,value,tempo,repeats in ((44100,.125,240,2),(58800,.25,180,1)):
    scenes.append(dict(audio=(np.full((frames,2),value,dtype='<f4'),np.zeros((0,2),dtype='<f4')),selection=dict(tempo=tempo,bars=1,intro=0),meter=4,repeats=repeats,db=0))
program=SceneProgram(scenes)
player=SyntheticDrums.__new__(SyntheticDrums);player.program=program;player.program_eos=False;player._sent=0
pipeline=Gst.parse_launch('appsrc name=source format=time caps="audio/x-raw,format=F32LE,layout=interleaved,channels=2,rate=44100" ! appsink name=sink sync=false')
source=pipeline.get_by_name('source');source.set_property('max-bytes',32768);source.connect('need-data',player._feed)
sink=pipeline.get_by_name('sink');pipeline.set_state(Gst.State.PLAYING)
chunks=[];timestamps=[]
try:
    while True:
        sample=sink.emit('try-pull-sample',Gst.SECOND)
        if sample:
            buffer=sample.get_buffer();timestamps.append((buffer.pts,buffer.duration))
            chunks.append(np.frombuffer(buffer.extract_dup(0,buffer.get_size()),dtype='<f4').reshape(-1,2).copy())
        elif sink.get_property('eos'):break
        else:raise AssertionError('Audio feeding stalled')
    audio=np.concatenate(chunks)
    assert len(audio)==program.total_frames
    np.testing.assert_array_equal(audio[:88200],.125)
    np.testing.assert_array_equal(audio[88200:],.25)
    assert all(a+d==b for (a,d),(b,_) in zip(timestamps,timestamps[1:])),timestamps[:5]
    print('GStreamer: one continuous pipeline, exact frame counts, 240→180 BPM scene boundary and contiguous timestamps OK')
finally:pipeline.set_state(Gst.State.NULL)
