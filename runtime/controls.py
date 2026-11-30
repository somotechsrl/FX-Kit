"""Pedal transitions for one SooperLooper loop; no audio or GUI dependencies."""
def transition(action,state,length):
 if state<0:return [],state,False
 empty=length<=0 or state==0
 if action in ('record','record_play','restart'):
  if action=='restart' or action=='record_play' and not empty and state not in (1,2,3):
   if empty:return [],state,False
   return (['overdub'] if state==5 else [])+['trigger'],4,state==5
  if state in (2,3):return ['record'],4,True
  if empty:return ['record'],2,False
  ending=['overdub'] if state==5 else []
  return ending+['pause_off','mute_off','record'],2,False
 if action=='overdub':
  if state==5:return ['overdub'],4,True
  if state in (2,3):return ['overdub'],5,False
  if empty:return [],state,False
  return ['pause_off','mute_off','overdub'],5,False
 if action=='pause':
  if state in (2,3):return ['record','pause_on'],14,True
  if state==5:return ['overdub','pause_on'],14,True
  if empty:return [],state,False
  if state==14:return ['trigger'],4,False
  return ['pause_on'],14,True
 if action=='clear':
  ending=['record'] if state in (2,3) else ['overdub'] if state==5 else []
  return ending+['pause_off','undo_all'],0,True
 return [],state,False


LOOP_MIN_DB=-60.


def loop_gain(db):
 """Validated per-loop gain; the bottom of the fader is silence."""
 import math
 if isinstance(db,bool) or not isinstance(db,(int,float)) or not math.isfinite(db) or not LOOP_MIN_DB<=db<=0:
  raise ValueError('Volume loop non valido')
 return 0. if db==LOOP_MIN_DB else 10**(db/20)


def loop_db(gain):
 import math
 return max(LOOP_MIN_DB,min(0.,20*math.log10(gain))) if gain and gain>0 else LOOP_MIN_DB
