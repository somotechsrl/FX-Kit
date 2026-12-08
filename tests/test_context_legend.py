import json,unittest
from pathlib import Path
from multi_loop import Selection,context_name
from context_legend import gesture_labels, gesture_bindings

class ContextLegendTests(unittest.TestCase):
    def setUp(self):
        config=json.loads((Path(__file__).resolve().parents[1]/'apps/tlzoom-kit/config/kit.json').read_text())
        self.selection=Selection(config['instances'],config['chocolate_contexts'],config['chocolate_bindings'],config['chocolate_hold_bindings'],post_fx=config['looper_post_fx'])
    def test_real_bindings_for_each_context(self):
        cases={1:[('A','REC/PLAY','Loop Restart On/Off'),('B','DUB','Undo'),('C','Stop/Restart','Clear')],
               0:[('A','Play',None),('B','Pausa/Riprendi',None),('C','Stop',None)],
               'drums':[('A','Start','Post FX On/Off'),('B','Stop',None),('C','Pausa/Riprendi',None)],
               'routing':[('A','Ingresso successivo','Ingresso precedente'),('B','PLAY On/Off',None),('C','—',None)],
               'editor':[('A','Patch successiva','Patch precedente'),('B','Effetto successivo','Effetto precedente'),('C','On/Off',None)]}
        for context,expected in cases.items():
            self.selection.selected=context
            from copy import copy
            following, preceding = copy(self.selection), copy(self.selection)
            following.dispatch('next'); preceding.dispatch('previous')
            self.assertEqual(gesture_labels(self.selection),expected+[('D',context_name(following.selected),context_name(preceding.selected))])
            self.assertEqual(self.selection.selected,context)
    def test_configuration_is_the_source_for_short_and_long_actions(self):
        selection=Selection(2,('editor',),{'editor':{'record_play':'editor:toggle','undo':'editor:effect-next'}},{'editor':{'record_play':'undo','pause':'previous'}})
        selection.selected='editor'
        self.assertEqual(gesture_labels(selection)[:3],[('A','On/Off','Effetto successivo'),('B','—',None),('C','—','Master Loop Control')])
        self.assertEqual(selection.selected,'editor')

    def test_navigation_labels_include_wraparound_and_routing(self):
        for context, following, preceding in [('drums', 'Master Loop Control', 'Loop 6'),
                (0, 'Effetto', 'Batteria'), ('editor', 'Loop 1', 'Master Loop Control'),
                (1, 'Loop 2', 'Effetto'), (6, 'Batteria', 'Loop 5'),
                ('routing', 'Batteria', 'Loop 6')]:
            self.selection.selected = context
            self.assertEqual(gesture_labels(self.selection)[-1], ('D', following, preceding))
            self.assertEqual(self.selection.selected, context)

    def test_eight_bindings_match_dispatch_without_changing_context(self):
        from copy import copy
        for context in self.selection.contexts:
            self.selection.selected = context
            bindings = gesture_bindings(self.selection)
            self.assertEqual([(b['letter'], b['held']) for b in bindings],
                             [(letter, held) for letter in 'ABCD' for held in (False, True)])
            for binding in bindings:
                expected = copy(self.selection).dispatch(binding['action']) if binding['action'] else []
                self.assertEqual(binding['commands'], [dict(target=target, action=action) for target, action in expected])
            self.assertEqual(self.selection.selected, context)

if __name__=='__main__':unittest.main()
