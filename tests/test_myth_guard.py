import unittest
from unittest.mock import patch
from game import *

class MythGuardTests(unittest.TestCase):
    def test_targets(self):
        self.assertFalse(MYTH.intersection(C['gilding']['targets']))
        for gem in C['gilding']['gem_weights']:
            for _ in range(200):
                self.assertNotIn(roll_affix(gem).get('target'),MYTH)
    def test_legacy_mapping(self):
        for k,target in LEGACY_DROP_TARGET.items():
            a={'rank':5,'kind':'drop','target':k,'percent':30}
            self.assertEqual(normalize_affix(a),{**a,'target':target})
            self.assertEqual(a['target'],k)
            self.assertEqual(boosted_weights({k:10,target:90},[a]),{k:1000,target:11700})
    def test_baseline_myth_outcomes_exact(self):
        # All possible two-slot baseline outcomes are preserved as regards mythics.
        w=MINE[5]['treasure_weights_bp'];a={'kind':'drop','target':'statue','percent':30}
        for x in w:
            for y in w:
                if x==y or not w[x] or not w[y]:continue
                ordinary=[k for k in w if k not in MYTH and w[k]>0]
                replacements=ordinary[:sum(k not in MYTH for k in (x,y))]
                with patch('game.weighted',side_effect=[x,y,*replacements]):
                    out=treasure_group(w,[a,a],2)
                self.assertEqual([k for k in out if k in MYTH],[k for k in (x,y) if k in MYTH])
                self.assertEqual(len(set(out)),2)
    def test_extra_draw_preserves_myth(self):
        a={'kind':'drop','target':'statue','percent':30};w=MINE[5]['treasure_weights_bp']
        def choose(pool):
            self.assertEqual(pool,w);return 'core'
        with patch('game.weighted',side_effect=choose) as roll:
            self.assertEqual(treasure_group(w,[a],1),['core']);roll.assert_called_once()
    def test_legacy_pending_accept_and_retry(self):
        g=Game({});p=g.player('a');eid=p['tool'];p['inv']['gem_common']=2
        a={'rank':5,'kind':'drop','target':'necklace','percent':30};p['gear'][eid]['affixes']=[a,None]
        g.gild_roll('a',eid,0,'gem_common');r=p['gild_pending'];r['old']=a;r['new']={**a,'target':'core'}
        g.gild_resolve('a',r['id'],True);self.assertEqual(affixes(p['gear'][eid])[0]['target'],'statue')
        self.assertEqual(p['wallet'],9700)
        p['gear'][eid]['affixes']=[a,None]
        p['inv']['gem_common']=2;g.gild_roll('a',eid,0,'gem_common')
        r=p['gild_pending'];r['old']=a;g.gild_retry('a',r['id'])
        self.assertEqual(p['gild_pending']['old']['target'],'pendant')
    def test_no_myth_in_lower_mines(self):
        a={'rank':5,'kind':'drop','target':'core','percent':30}
        for _ in range(100):
            self.assertFalse(MYTH.intersection(roll_loot(MINE[3],'gold_pick','bomb','card',[a,a])))
