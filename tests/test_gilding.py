import unittest, json
from unittest.mock import patch
from copy import deepcopy
from game import *

SPEED={'rank':5,'kind':'speed','percent':15}
DROP={'rank':5,'kind':'drop','target':'statue','percent':30}
class GildTests(unittest.TestCase):
    def setUp(self):
        self.g=Game({},now=1760000000);self.p=self.g.player('a');self.eid=self.p['tool'];self.p['inv']['gem_legend']=4
    def roll(self,slot=0,attr=SPEED):
        with patch('game.roll_affix',return_value=attr.copy()):self.g.gild_roll('a',self.eid,slot,'gem_legend')
        return self.p['gild_pending']['id']
    def test_cost_and_accept_once(self):
        t=self.roll();self.assertEqual(self.p['wallet'],9700);self.assertEqual(self.p['inv']['gem_legend'],3);self.assertEqual(affixes(self.p['gear'][self.eid]),[None,None]);self.g.gild_resolve('a',t,True);self.assertEqual(affixes(self.p['gear'][self.eid]),[SPEED,None]);self.assertRaises(RuleError,self.g.gild_resolve,'a',t,True)
    def test_discard_keeps_old_and_cost(self):
        self.g.gild_resolve('a',self.roll(),True);t=self.roll(attr=DROP);self.g.gild_resolve('a',t,False);self.assertEqual(affixes(self.p['gear'][self.eid]),[SPEED,None]);self.assertEqual(self.p['wallet'],9400);self.assertEqual(self.p['inv']['gem_legend'],2)
    def test_pending_persists_and_blocks_second_roll(self):
        t=self.roll();g=Game(json.loads(json.dumps(self.g.players)));p=g.player('a');self.assertRaises(RuleError,g.gild_roll,'a',self.eid,0,'gem_legend');g.gild_resolve('a',t,True);self.assertEqual(affixes(p['gear'][self.eid]),[SPEED,None])
    def test_second_slot_and_speed_durability(self):
        self.assertRaises(RuleError,self.g.gild_roll,'a',self.eid,1,'gem_legend');self.g.gild_resolve('a',self.roll(),True);self.g.gild_resolve('a',self.roll(1),True);self.p['inv']['champagne']=1;self.p['consumable']='champagne';self.g.start('a',1);e=self.p['exp'];self.assertEqual(e['due']-e['start'],399);e['status']='ready';self.g.claim('a');self.assertEqual(self.p['gear'][self.eid]['dur'],710)
    def test_locked_and_invalid_no_charge(self):
        self.g.start('a',1);before=deepcopy(self.p);self.assertRaises(RuleError,self.g.gild_roll,'a',self.eid,0,'gem_legend');self.assertEqual(self.p,before)
    def test_trapped_can_gild_spare_pick(self):
        self.p['max_mine']=2;self.g.start('a',2);self.g.force_test_trap('a');spare=next(k for k in self.p['gear'] if k!=self.eid);self.g.gild_roll('a',spare,0,'gem_legend');self.g.gild_resolve('a',self.p['gild_pending']['id'],True);self.assertIsNotNone(affixes(self.p['gear'][spare])[0]);self.assertEqual(self.p['exp']['status'],'trapped')
    def test_market_preserves(self):
        self.g.gild_resolve('a',self.roll(),True);self.g.market_list('a',self.eid,1,1000);lid=next(iter(self.p['market']));self.g.market_buy('b','a',lid,1000);self.assertEqual(affixes(self.g.player('b')['gear'][self.eid]),[SPEED,None])
    def test_gift_preserves(self):
        self.g.gild_resolve('a',self.roll(),True);self.g.gift('a','b',self.eid,1);self.assertEqual(affixes(self.g.player('b')['gear'][self.eid]),[SPEED,None])
    def test_reset_clears_pending(self):
        self.roll();self.g.reset_progress('a');self.assertNotIn('gild_pending',self.g.player('a'));self.assertTrue(all(affixes(g)==[None,None] for g in self.g.player('a')['gear'].values()))
    def test_weights_and_pool_limit(self):
        w=boosted_weights({'core':5,'statue':95},[DROP,DROP]);self.assertEqual(w,{'core':500,'statue':15200});self.assertEqual(boosted_weights({'core':0},[DROP])['core'],0)
        for _ in range(100):self.assertNotIn('core',roll_loot(MINE[4],'gold_pick','bomb','card',[DROP,DROP]))
    def test_gem_quality_each_unit(self):
        m=deepcopy(MINE[2]);m['material_weights']={'gem_common':100};m['material_quantity']={'gem_common':[3,3]}
        with patch('game.weighted',side_effect=['gem_common','gem_common','gem_good','gem_legend']),patch('game.chance',return_value=False):self.assertEqual(roll_loot(m,'soil_pick',None,None),{'gem_common':1,'gem_good':1,'gem_legend':1})
    def test_tables_and_no_bad_rank_legend(self):
        self.assertEqual(sum(C['gilding']['gem_weights'].values()),100)
        for w in C['gilding']['rank_weights'].values():self.assertEqual(sum(w),10000)
        for _ in range(100):self.assertGreaterEqual(roll_affix('gem_legend')['rank'],2)
    def test_old_exploration_unchanged(self):
        self.g.start('a',1);old=deepcopy(self.p['exp']);g=Game(json.loads(json.dumps(self.g.players)),now=self.g.now);self.assertEqual(g.player('a')['exp'],old)
    def test_retry_keeps_old_and_charges_once(self):
        self.g.gild_resolve('a',self.roll(),True)
        token=self.roll(attr=DROP)
        with patch('game.roll_affix',return_value={'rank':0,'kind':'none','percent':0}):
            self.g.gild_retry('a',token)
        r=self.p['gild_pending'];self.assertNotEqual(r['id'],token)
        self.assertEqual((r['gear'],r['slot'],r['gem'],r['old']),(self.eid,0,'gem_legend',SPEED))
        self.assertEqual(affixes(self.p['gear'][self.eid]),[SPEED,None])
        self.assertEqual(self.p['wallet'],9100);self.assertEqual(self.p['inv']['gem_legend'],1)
        before=deepcopy(self.p);self.assertRaises(RuleError,self.g.gild_retry,'a',token);self.assertEqual(self.p,before)
    def test_retry_insufficient_preserves_pending(self):
        token=self.roll();self.p['wallet']=299;before=deepcopy(self.p)
        self.assertRaises(RuleError,self.g.gild_retry,'a',token);self.assertEqual(self.p,before)
        self.p['wallet']=1000;self.p['inv']['gem_legend']=0;before=deepcopy(self.p)
        self.assertRaises(RuleError,self.g.gild_retry,'a',token);self.assertEqual(self.p,before)
    def test_retry_second_slot_after_reload(self):
        self.g.gild_resolve('a',self.roll(),True);token=self.roll(1)
        g=Game(json.loads(json.dumps(self.g.players)));g.gild_retry('a',token)
        p=g.player('a');self.assertEqual(p['gild_pending']['slot'],1);self.assertEqual(affixes(p['gear'][self.eid]),[SPEED,None])
    def test_old_pending_can_resolve(self):
        token=self.roll();self.p['gild_pending'].pop('gem');before=deepcopy(self.p)
        self.assertRaises(RuleError,self.g.gild_retry,'a',token);self.assertEqual(self.p,before)
        self.g.gild_resolve('a',token,False);self.g.gild_roll('a',self.eid,0,'gem_legend');self.assertEqual(self.p['gild_pending']['gem'],'gem_legend')
