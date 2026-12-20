import unittest
from copy import deepcopy
from game import Game, RuleError

class TestReset(unittest.TestCase):
    def setUp(self):
        self.g=Game({}, {'mining':'1'}, now=1760000000)
        self.a=self.g.player('admin');self.b=self.g.player('friend')
    def test_reset_own_progress_and_keep_other(self):
        self.g.test_supplies('admin'); self.g.daily('admin');self.a.update(xp=900,max_mine=5,completed=30,trapped=5,rescued=3,selected='greens',achievements=['greens'],market_hold=123,hidden=True,blueprints=['lantern'])
        self.g.market_list('admin','soil',2,100)
        self.g.start('admin',1);self.g.note('admin','old');self.g.note('friend','keep')
        self.a['crafts']=[{'id':'old','item':'soil_pick','due':self.g.now+10}]
        before=deepcopy(self.b); self.g.reset_progress('admin');p=self.g.player('admin')
        self.assertEqual((p['wallet'],p['xp'],p['max_mine']),(10000,0,1)); self.assertEqual(len(p['gear']),3)
        self.assertTrue(all(g['item']=='soil_pick' and g['dur']==720 for g in p['gear'].values()))
        for k in ('inv','achievements','crafts','blueprints','rescues'):self.assertFalse(p[k])
        for k in ('exp','daily','selected','accessory','consumable'):self.assertIsNone(p[k])
        for k in ('market','market_hold','completed','trapped','rescued','streak','hidden'):self.assertFalse(p.get(k))
        self.assertEqual(p['collection'],{'soil_pick':3});self.assertEqual(self.g.player('friend'),before)
        self.assertEqual(self.g.settings,{'mining':'1'});self.assertEqual(self.g.notices,[('friend','dm','keep')])
    def test_old_confirmation_and_old_claim(self):
        self.g.start('admin',1);eid=self.a['exp']['id'];self.g.reset_progress('admin');p=self.g.player('admin')
        self.g.test_supplies('admin',100,False)
        with self.assertRaises(RuleError):self.g.reset_progress('admin')
        with self.assertRaises(RuleError):self.g.completion_action('admin',eid,'claim')
        self.assertEqual(p['wallet'],10100);self.g.reset_progress('admin',p['reset_revision']);self.assertEqual(self.g.player('admin')['wallet'],10000)
    def test_shared_rescue_blocks_both_players(self):
        self.a['max_mine']=2; self.g.start('admin',2);self.g.force_test_trap('admin');self.g.bounty('admin',300);self.g.accept('friend','admin')
        before=deepcopy(self.g.players)
        for u in ('admin','friend'):
            with self.assertRaises(RuleError):self.g.reset_progress(u)
        self.assertEqual(self.g.players,before)
        self.g.now+=1801;self.g.advance();friend=deepcopy(self.b);self.g.reset_progress('admin');self.assertEqual(self.g.player('friend'),friend)
    def test_completed_trade_not_reversed(self):
        self.g.test_supplies('admin');self.g.market_list('admin','soil',5,1000);lid=next(iter(self.a['market']));self.g.market_buy('friend','admin',lid,1000)
        before=deepcopy(self.b);self.g.reset_progress('admin');self.assertEqual(self.g.player('friend'),before)
