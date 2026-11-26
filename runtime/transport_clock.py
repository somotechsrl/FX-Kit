"""Musical position derived exclusively from the supplied audio clock."""
import math


def beat_clock(position,duration,tempo,meter,running=False,bars=None):
    values=(position,duration,tempo,meter)
    valid=all(isinstance(value,(int,float)) and math.isfinite(value) for value in values)
    valid=valid and duration>0 and tempo>0 and meter>=1 and int(meter)==meter
    if not valid:
        count=int(meter) if isinstance(meter,(int,float)) and math.isfinite(meter) and meter>=1 and int(meter)==meter else 4
        return dict(bar=None,bars=None,beat=None,meter=count,phase=0.,fraction=0.,running=False)
    position=max(0.,min(position,duration));beats=position*tempo/60
    # At the end of a one-shot count-in retain its final beat, not a new bar.
    if position==duration:beats=max(0.,beats-1e-9)
    total=duration*tempo/(60*meter)
    count=int(bars) if isinstance(bars,(int,float)) and math.isfinite(bars) and bars>=1 and int(bars)==bars else max(1,math.ceil(total-1e-4))
    whole=int(beats)
    return dict(bar=min(count,whole//int(meter)+1),bars=count,beat=whole%int(meter)+1,meter=int(meter),
                phase=beats-whole,fraction=position/duration,running=bool(running))

