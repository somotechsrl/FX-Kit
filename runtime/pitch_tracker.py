"""YIN pitch estimation on raw samples, independent of effects and display timing."""
from collections import deque
import math
import numpy as np


def detect_pitch(samples,rate,minimum=35.,maximum=1200.):
    data=np.asarray(samples,dtype=np.float64)
    if data.ndim!=1 or len(data)<rate/minimum*2 or not np.isfinite(data).all():return None
    data=data-data.mean();rms=float(np.sqrt(np.mean(data*data)))
    if rms<.0007:return None
    length=len(data);last=min(length//2,int(rate/minimum));first=max(2,int(rate/maximum))
    size=1<<(2*length-1).bit_length()
    spectrum=np.fft.rfft(data,size)
    correlation=np.fft.irfft(spectrum*np.conj(spectrum),size)[:last+1]
    energy=np.r_[0.,np.cumsum(data*data)];lags=np.arange(last+1)
    difference=np.maximum(0.,energy[length-lags]+energy[length]-energy[lags]-2*correlation)
    cumulative=np.cumsum(difference[1:]);normalized=np.ones(last+1)
    normalized[1:]=difference[1:]*np.arange(1,last+1)/np.maximum(cumulative,1e-20)
    candidates=np.flatnonzero(normalized[first:last]<.15)
    if not len(candidates):return None
    lag=int(candidates[0])+first
    while lag<last and normalized[lag+1]<normalized[lag]:lag+=1
    confidence=float(1-normalized[lag])
    if lag>=last:return None
    left,middle,right=normalized[lag-1:lag+2];denominator=left-2*middle+right
    refined=lag+(.5*(left-right)/denominator if abs(denominator)>1e-12 else 0.)
    frequency=rate/refined
    return dict(frequency=float(frequency),confidence=confidence,level_db=20*math.log10(rms))


def note_for(frequency):
    value=69+12*math.log2(frequency/440.);midi=round(value)
    names=('C','C♯','D','D♯','E','F','F♯','G','G♯','A','A♯','B')
    return dict(note=names[midi%12],octave=midi//12-1,cents=(value-midi)*100)


class PitchTracker:
    def __init__(self,hold_seconds=.45):
        self.hold_seconds=hold_seconds;self.history=deque(maxlen=3);self.last=None;self.last_at=0.
    def reset(self):self.history.clear();self.last=None;self.last_at=0.
    def update(self,samples,rate,now):
        detected=detect_pitch(samples,rate)
        if detected:
            frequency=detected['frequency']
            if self.history and abs(1200*math.log2(frequency/self.history[-1]))>80:self.history.clear()
            self.history.append(frequency);frequency=float(np.median(self.history))
            self.last=dict(detected,frequency=frequency,**note_for(frequency));self.last_at=now
            return dict(self.last,held=False)
        if self.last and now-self.last_at<=self.hold_seconds:return dict(self.last,held=True)
        self.history.clear();self.last=None;return None
