"""Check backend switching, stale results, Carla and chain layout without MIDI."""
import os,json,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'runtime'))
import gi
gi.require_version('Gtk','3.0')
from gi.repository import Gtk
from unittest.mock import patch
from effect_editor import EffectEditor
from effect_engine import BACKENDS
from status_message import StatusMessage
from section_style import ModuleFrame

class Device:
    def __init__(self,config):self.label=config['label'];self.closed=False;self.actions=[]
    def execute(self,action=None):
        self.actions.append(action);time.sleep(.015)
        return dict(connected=True,patch_number=1,patch_count=2,patch_name=self.label,effect_count=9,effect_number=1,effect_name='Drive',effect_slot=0,enabled=True,
                    patches=[dict(number=1,name=self.label),dict(number=2,name='Clean')],effects=[dict(slot=i,id=i+10,name='Drive '+str(i+1),enabled=bool(i%2)) for i in range(9)])
    def close(self):self.closed=True

with tempfile.TemporaryDirectory() as directory,patch.dict(os.environ,XDG_CONFIG_HOME=directory),patch.dict(BACKENDS,{'zoom-g-series':Device,'pocket-master':Device,'carla':Device}):
    config=json.loads((ROOT/'apps/tlzoom-kit/config/kit.json').read_text())
    panel=EffectEditor(config,Path(directory),lambda *args:None,StatusMessage())
    window=Gtk.Window();window.add(ModuleFrame('Effetti','editor',panel));window.show_all()
    def pump():
        until=time.monotonic()+.15
        while time.monotonic()<until:
            panel.poll('editor')
            while Gtk.events_pending():Gtk.main_iteration_do(False)
            time.sleep(.004)
    try:
        pump();assert panel.state['patch_name']==config['effect_control']['devices']['zoom']['label']
        for width in (1100,700,390):
            window.resize(width,300);pump()
            assert window.get_size().width==width,window.get_size()
            positions=panel.chain.placements(panel.chain.get_allocated_width())[0]
            assert len(positions)==9
            assert all(x>=0 and x+w<=panel.chain.get_allocated_width() for child,x,y,w,h in positions),positions
        commands=[];panel.command_for=lambda *args:commands.append(args)
        panel.poll(1)
        toggle=panel.cards[2][1]
        assert toggle.get_sensitive(), 'Mouse controls must work from a loop context'
        toggle.clicked()
        assert json.loads(commands[-1][1])['command']==dict(op='toggle',patch=1,slot=2,effect_id=12)
        state=dict(panel.state)
        state['effects']=[dict(effect,toggle_available=False) if effect['slot']==2 else effect for effect in state['effects']]
        panel.render(state);panel.poll(1)
        assert not toggle.get_sensitive(), 'Unavailable controllers must remain disabled'
        definition=dict(patch=1,slot=0,effect_id=10,name='Drive',parameters=[dict(id='gain',name='Gain',min=0,max=100,step=1,value=42),dict(id='mode',name='Mode',options=[dict(value=0,label='A'),dict(value=1,label='B')],value=0)])
        panel.render(dict(panel.state,parameter_editor=definition));pump()
        assert panel.parameter_popup
        panel.parameter_popup.controls['gain'].set_value(43);panel.parameter_popup.submit()
        request=json.loads(commands[-1][1])['command']
        assert request==dict(op='set-parameters',patch=1,slot=0,effect_id=10,values={'gain':43.0}),request
        old=panel.backend
        panel.device_selector.set_active_id('pocket');pump()
        assert not old.closed and panel.label=='Pocket Master' and panel.state['patch_name']=='Pocket Master'
        assert json.loads(panel.device_file.read_text())['audio_source']=='auto'
        panel.device_selector.set_active_id('carla');pump()
        assert panel.label=='Carla' and panel.chain.get_visible() and panel.state['connected']
        assert panel.native_button.get_sensitive()
        assert json.loads(panel.device_file.read_text())=={'device':'carla','audio_source':'jack'}
        panel.device_selector.set_active_id('zoom');pump()
        assert panel.backend is old and not old.closed
        assert not panel.no_fx.get_visible() and panel.chain.get_visible() and panel.state['connected']
        print('Device selector: Zoom / Pocket Master / Carla; centered chain at 1100, 700, 390: OK')
    finally:panel.close();window.destroy()
