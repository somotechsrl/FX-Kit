"""Feedback safety and stereo routing of configured embedded editors."""
import json, os, sys, unittest
from pathlib import Path
from unittest.mock import patch
BASE=Path(__file__).resolve().parents[1];sys.path.insert(0,str(BASE/'runtime'))
from editor_chain import plan
from app_resources import APPS
from tonelib_inputs import tonelib_inputs
from multi_loop import instance


from audio_fixtures import add_output_stage

class EditorChain(unittest.TestCase):
    def setUp(self):
        prefs=patch('device_settings.load',return_value={'direct_input':['USB:left','USB:right']});self.prefs=prefs.start();self.addCleanup(prefs.stop)
        self.config=json.loads((BASE/'apps/guitarix-kit/config/kit.json').read_text())
        self.info={'editor_clients':['FXKit_Guitarix'],'drums_client':'Guitarix_Drums','audio_editor':{'inputs':['FXKit_Guitarix:in_0'],'input_channels':['FXKit_Guitarix:in_0']*2,'outputs':['FXKit_Guitarix:out_0','FXKit_Guitarix:out_1']}};self.g={}
        add_output_stage(self.g)
        def port(name,output=False,connections=()):self.g[name]={'output':output,'physical':name.startswith('USB:'),'connections':list(connections)}
        port('USB:left',True);port('USB:right',True)
        port('ardour:Guitar/audio_in 1',connections=['USB:left'])
        port('ardour:Guitar/audio_in 2',connections=['USB:right'])
        port('FXKit_Guitarix:in_0')
        for i in (1,2):
            port(f'FXKit_Guitarix:out_{i-1}',True)
            port(f'Guitarix_Drums:out_{i}',True)
            port(f'ardour:FX-Kit/audio_in {i}')
            for client in ('Guitarix_Looper','Guitarix_Looper_2'):
                port(f'{client}:common_in_{i}');port(f'{client}:common_out_{i}',True)
        catalog=patch.dict(APPS,{'guitarix-kit':self.info});catalog.start();self.addCleanup(catalog.stop)
        self.env=patch.dict(os.environ,FX_KIT_APP='guitarix-kit',FX_KIT_AUDIO_SOURCE='ardour',FX_KIT_ROOT=str(BASE/'apps/guitarix-kit'));self.env.start();self.addCleanup(self.env.stop)

    def test_inactive_processor_never_touches_an_external_editor(self):
        self.g['FXKit_Guitarix:in_0']['connections']=['USB:left']
        self.g['FXKit_Guitarix:out_0']['connections']=['External:input']
        added,removed=plan(self.g,self.config,self.info['audio_editor'],self.info['drums_client'],enabled=False)
        self.assertFalse(any(a.startswith('FXKit_Guitarix:') or b.startswith('FXKit_Guitarix:') for a,b in added|removed))
    def test_parked_owned_processor_is_disconnected_without_touching_loop_returns(self):
        old=dict(inputs=['Parked:in'],outputs=['Parked:out1','Parked:out2'])
        self.g['Parked:in']=dict(output=False,connections=['USB:left'])
        self.g['Parked:out1']=dict(output=True,connections=['FXKit_Output:input_1'])
        self.g['Parked:out2']=dict(output=True,connections=['Guitarix_Looper:common_in_2'])
        self.g['Guitarix_Looper:common_out_1']['connections']=['FXKit_Output:input_1']
        added,removed=plan(self.g,self.config,self.info['audio_editor'],self.info['drums_client'],owned_editors=[old])
        self.assertIn(('USB:left','Parked:in'),removed)
        self.assertIn(('Parked:out1','FXKit_Output:input_1'),removed)
        self.assertIn(('Parked:out2','Guitarix_Looper:common_in_2'),removed)
        self.assertNotIn(('Guitarix_Looper:common_out_1','FXKit_Output:input_1'),removed)

    def test_selected_source_is_processed_once_drums_bypass_both_recorders(self):
        added,removed=plan(self.g,self.config,self.info['audio_editor'],self.info['drums_client'])
        self.assertTrue(all(instance(self.config,n)['config']['monitor_dry']==0.
                            for n in range(1,self.config['instances']+1)))
        self.assertIn(('USB:left','FXKit_Guitarix:in_0'),added)
        self.assertIn(('USB:right','FXKit_Guitarix:in_0'),added)
        for i in (1,2):
            self.assertIn((f'Guitarix_Drums:out_{i}',f'FXKit_Output:input_{i}'),added)
            self.assertIn((f'FXKit_Guitarix:out_{i-1}',f'FXKit_Output:input_{i}'),added)
            for client in ('Guitarix_Looper','Guitarix_Looper_2'):
                self.assertIn((f'FXKit_Guitarix:out_{i-1}',f'{client}:common_in_{i}'),added)
                self.assertNotIn((f'Guitarix_Drums:out_{i}',f'{client}:common_in_{i}'),added)
        self.assertFalse(removed)

    def test_deselection_disconnects_input_and_feedback_sources_are_excluded(self):
        self.g['FXKit_Guitarix:in_0']['connections']=['USB:left']
        self.g['ardour:Guitar/audio_in 1']['connections']+=['FXKit_Guitarix:out_0','Guitarix_Looper_2:common_out_1','Guitarix_Drums:out_1']
        channels=tonelib_inputs(self.g)
        self.assertEqual(channels,[{'USB:left'},{'USB:right'}])
        self.prefs.return_value={'direct_input':[]}
        added,removed=plan(self.g,self.config,self.info['audio_editor'],self.info['drums_client'])
        self.assertIn(('USB:left','FXKit_Guitarix:in_0'),removed)
        self.assertFalse(any(target=='FXKit_Guitarix:in_0' for _,target in added))


if __name__=='__main__':unittest.main()
