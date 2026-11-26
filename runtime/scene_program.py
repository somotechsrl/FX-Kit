"""A continuous drum timeline: scene boundaries are sample positions, never GUI timers."""
from bisect import bisect_right
import math
import numpy as np


def scene_phrase_count(phrase_frames,loop_seconds,rate,tolerance_seconds=0.):
    """A repetition spans the longest recording, closed on a whole drum phrase."""
    durations=[float(value) for value in loop_seconds]
    if any(not math.isfinite(value) or value<0 for value in durations):raise ValueError('Durata loop non valida')
    longest=max(durations,default=0.)
    return max(1,math.ceil(max(0.,longest-tolerance_seconds)*rate/phrase_frames))


class SceneProgram:
    rate=44100
    def __init__(self,scenes,lead=0,loop=False):
        self.loop=bool(loop);self.lead=lead;self.scenes=scenes;self.starts=[];self.tick_starts=[];self.total_frames=0;self.total_ticks=0
        self.on_boundary=None;self.on_presented=None;self.on_finished=None;self.stopped=False;self.frozen=None
        for index,scene in enumerate(scenes):
            pcm,intro=scene['audio'];selection=scene['selection'];meter=scene['meter']
            scene=dict(scene,pcm=pcm,intro=intro,lead=lead if index==0 else 0)
            scenes[index]=scene;self.starts.append(self.total_frames);self.tick_starts.append(self.total_ticks)
            scene['intro_frames']=len(intro)+scene['lead'];scene['intro_ticks']=selection['intro']*meter*24
            scene['phrase_ticks']=selection['bars']*meter*24
            scene['phrases_per_cycle']=scene_phrase_count(len(pcm),scene.get('loop_seconds',()),self.rate,scene.get('boundary_tolerance_seconds',0.))
            scene['cycle_frames']=len(pcm)*scene['phrases_per_cycle']
            scene['cycle_ticks']=scene['phrase_ticks']*scene['phrases_per_cycle']
            scene['frames']=scene['intro_frames']+scene['cycle_frames']*scene['repeats']
            scene['ticks']=scene['intro_ticks']+scene['cycle_ticks']*scene['repeats']
            self.total_frames+=scene['frames'];self.total_ticks+=scene['ticks']
        self.starts.append(self.total_frames);self.tick_starts.append(self.total_ticks)
        self.repeat_starts=[0];self.repeat_tick_starts=[0]
        for scene in self.scenes:
            self.repeat_starts.append(self.repeat_starts[-1]+scene['cycle_frames']*scene['repeats'])
            self.repeat_tick_starts.append(self.repeat_tick_starts[-1]+scene['cycle_ticks']*scene['repeats'])
        self.repeat_frames=self.repeat_starts[-1];self.repeat_ticks=self.repeat_tick_starts[-1]

    @staticmethod
    def segment(value,starts):
        index=min(len(starts)-2,max(0,bisect_right(starts,value)-1))
        return index,value-starts[index]

    def repeated_position(self,value,starts):
        cycle,local=divmod(value,starts[-1])
        index,at=self.segment(local,starts)
        return cycle,index,at

    def cycle_frame(self,frame):
        if self.loop and frame>=self.total_frames:
            _,index,at=self.repeated_position(frame-self.total_frames,self.repeat_starts)
            return self.starts[index]+self.scenes[index]['intro_frames']+at
        return frame

    def locate(self,frame):
        return self.segment(self.cycle_frame(frame),self.starts)

    def freeze(self,frame):
        self.frozen=self.locate(frame)[0];self.frozen_offset=frame-self.cycle_frame(frame)

    def chunk(self,frame,count=1024):
        if self.frozen is not None:
            scene=self.scenes[self.frozen];audio=scene['pcm']
            offset=max(0,frame-self.frozen_offset-self.starts[self.frozen]-scene['intro_frames'])%len(audio)
            return audio[offset:offset+min(count,len(audio)-offset)]*10**(scene['db']/20)
        if not self.loop and frame>=self.total_frames:return None
        index,at=self.locate(frame);scene=self.scenes[index]
        if at<scene['lead']:
            return np.zeros((min(count,scene['lead']-at),2),dtype='<f4')
        if at<scene['intro_frames']:
            offset=at-scene['lead'];audio=scene['intro'];available=len(audio)-offset
        else:
            offset=(at-scene['intro_frames'])%len(scene['pcm']);audio=scene['pcm'];available=len(audio)-offset
        count=min(count,available,scene['frames']-at)
        return audio[offset:offset+count]*10**(scene['db']/20)

    def position(self,frame):
        index,at=self.locate(frame);scene=self.scenes[index]
        groove=max(0,at-scene['intro_frames'])
        return index,min(scene['repeats'],groove//scene['cycle_frames']+1),groove%len(scene['pcm'])/self.rate,len(scene['pcm'])/self.rate

    def tick_position(self,tick):
        if self.loop and tick>=self.total_ticks:
            cycle,index,local=self.repeated_position(tick-self.total_ticks,self.repeat_tick_starts)
            return cycle,index,local,True
        index,local=self.segment(tick,self.tick_starts)
        return 0,index,local,False

    def frame_at_tick(self,tick):
        cycle,index,local,repeated=self.tick_position(tick);scene=self.scenes[index]
        if repeated:
            return self.total_frames+cycle*self.repeat_frames+self.repeat_starts[index]+local*len(scene['pcm'])/scene['phrase_ticks']
        if scene['intro_ticks'] and local<scene['intro_ticks']:
            frame=scene['lead']+local*len(scene['intro'])/scene['intro_ticks']
        else:frame=scene['intro_frames']+(local-scene['intro_ticks'])*len(scene['pcm'])/scene['phrase_ticks']
        return self.starts[index]+frame

    def tick_at_frame(self,frame):
        if self.loop and frame>=self.total_frames:
            cycle,index,at=self.repeated_position(frame-self.total_frames,self.repeat_starts);scene=self.scenes[index]
            return self.total_ticks+cycle*self.repeat_ticks+self.repeat_tick_starts[index]+at*scene['phrase_ticks']/len(scene['pcm'])
        index,at=self.locate(frame);scene=self.scenes[index]
        if at<scene['intro_frames'] and scene['intro_ticks']:
            tick=(at-scene['lead'])*scene['intro_ticks']/len(scene['intro'])
        else:tick=scene['intro_ticks']+(at-scene['intro_frames'])*scene['phrase_ticks']/len(scene['pcm'])
        return self.tick_starts[index]+tick

    def bar_at_tick(self,tick):
        _,index,local,_=self.tick_position(tick)
        return local%(24*self.scenes[index]['meter'])==0

    def dispatch(self,tick):
        if self.stopped:return
        if not self.loop and tick>=self.total_ticks:
            self.stopped=True
            if self.on_boundary:self.on_boundary(len(self.scenes),'end')
            return
        _,index,local,repeated=self.tick_position(tick);scene=self.scenes[index]
        intro_ticks=0 if repeated else scene['intro_ticks']
        if local==0 and self.on_boundary:self.on_boundary(index,'intro' if intro_ticks else 'groove')
        if local==intro_ticks and local and self.on_boundary:self.on_boundary(index,'groove')
