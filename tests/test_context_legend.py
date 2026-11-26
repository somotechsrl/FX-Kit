import json,unittest
from pathlib import Path
from multi_loop import Selection
from context_legend import gesture_labels

class ContextLegendTests(unittest.TestCase):
    def setUp(self):
        config=json.loads((Path(__file__).resolve().parents[1]/'apps/tlzoom-kit/config/kit.json').read_text())
        self.selection=Selection(config['instances'],config['chocolate_contexts'],config['chocolate_bindings'],config['chocolate_hold_bindings'])
    def test_real_bindings_for_each_context(self):
        cases={1:[('A','REC/PLAY',None),('B','DUB','Undo'),('C','Stop/Restart','Clear')],
               0:[('A','Play',None),('B','Pausa/Riprendi',None),('C','Stop',None)],
               'drums':[('A','Start',None),('B','Stop',None),('C','Pausa/Riprendi',None)],
               'mixer':[('A','Ingresso successivo','Ingresso precedente'),('B','PLAY On/Off',None),('C','—',None)],
               'editor':[('A','Patch successiva','Patch precedente'),('B','Effetto successivo',None),('C','On/Off',None)],
               'setlists':[('A','Play',None),('B','Pausa/Riprendi',None),('C','Stop',None)]}
        for context,expected in cases.items():
            self.selection.selected=context
            self.assertEqual(gesture_labels(self.selection),expected+[('D','Avanti','Indietro')])
            self.assertEqual(self.selection.selected,context)
    def test_configuration_is_the_source_for_short_and_long_actions(self):
        selection=Selection(2,('editor',),{'editor':{'record_play':'editor:toggle','undo':'editor:effect-next'}},{'editor':{'record_play':'undo','pause':'previous'}})
        selection.selected='editor'
        self.assertEqual(gesture_labels(selection)[:3],[('A','On/Off','Effetto successivo'),('B','—',None),('C','—','Indietro')])
        self.assertEqual(selection.selected,'editor')

if __name__=='__main__':unittest.main()
