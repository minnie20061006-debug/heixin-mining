import unittest
from unittest.mock import patch
from game import *

class GameTests(unittest.TestCase):
    def setUp(self):self.g=Game({},now=1760000000);self.p=self.g.player('a')
    def until(self,t):self.g.now=t;self.g.advance()
    def start(self,m=1):self.p['max_mine']=5;self.p['wallet']=100000;self.g.start('a',m);return self.p['exp']
    def trap(self,m=2):
        e=self.start(m)
        with patch('game.weighted',return_value='trap'):self.until(e['due'])
        return e
    def test_initial_and_daily(self):
        self.assertEqual(self.p['wallet'],10000);self.assertEqual(len(self.p['gear']),3);self.assertIs(self.g.player('a'),self.p)
        self.g.daily('a');self.assertEqual(self.p['wallet'],12500)
        with self.assertRaises(RuleError):self.g.daily('a')
        self.g.now+=86400;self.g.daily('a');self.assertEqual(self.p['wallet'],15000)
    def test_claim_once_unlock_and_durability(self):
        self.g.start('a',1);e=self.p['exp'];eid=self.p['tool']
        with patch('game.weighted',return_value='normal'):self.until(e['due'])
        self.g.claim('a');self.assertEqual(self.p['max_mine'],2);self.assertEqual(self.p['xp'],10);self.assertEqual(self.p['gear'][eid]['dur'],710)
        with self.assertRaises(RuleError):self.g.claim('a')
    def test_newbie_pool(self):
        for _ in range(150):
            a=roll_loot(MINE[1],'soil_pick',None,None);self.assertEqual(sum(ITEM[k]['type']=='原料' for k in a),1);self.assertFalse(MYTH.intersection(a));self.assertFalse({'candlestick','statue','ababa','pendant'}.intersection(a))
        self.assertEqual(trap_bp(MINE[1],None,'ancient_coin',500),0)
    def test_all_pool_limits(self):
        for mid,m in MINE.items():
            for _ in range(100):
                loot=roll_loot(m,'gold_pick','bomb','card');
                if mid<3:self.assertFalse(set(m['treasure_weights_bp']).intersection(loot))
                if mid<4:self.assertFalse(MYTH.intersection(loot))
                if mid<5:self.assertNotIn('core',loot)
    def test_gold_counts(self):
        for mid in (3,4,5):
            m=MINE[mid]
            for _ in range(50):
                a=roll_loot(m,'gold_pick',None,None);n=sum(a.get(k,0) for k in m['treasure_weights_bp']);self.assertIn(n,[m['treasure_multiplier'],2*m['treasure_multiplier']])
    def test_cancel(self):
        self.p['inv']['soil']=9;e=self.start(2);eid=self.p['tool'];self.g.cancel('a');self.assertNotIn(eid,self.p['gear']);self.assertEqual(self.p['inv']['soil'],9);self.assertEqual(self.p['wallet'],99000)
    def test_escape(self):
        e=self.trap();eid=self.p['tool'];self.g.bounty('a',500);w=self.p['wallet'];self.until(e['escape']);self.assertEqual(self.p['wallet'],w+500);self.assertEqual(self.p['gear'][eid]['dur'],720);self.assertIsNone(self.p['exp'])
    def test_rescue_cross_deadline(self):
        e=self.trap();self.g.bounty('a',500);self.g.now=e['escape']-1;self.g.accept('b','a');q=self.g.player('b');due=e['rescue']['due'];
        with self.assertRaises(RuleError):self.g.accept('c','a')
        self.until(e['escape']);self.assertEqual(e['status'],'trapped');self.until(due);self.assertEqual(e['status'],'ready');self.assertEqual(q['wallet'],10500);self.assertEqual(q['rescued'],1);self.assertEqual(sum(q['inv'].get(k,0) for k in MINE[2]['rescue_weights']),1);self.g.claim('a');self.assertEqual(self.p['gear'][self.p['tool']]['dur'],660)
        self.until(due+1);self.assertEqual(q['wallet'],10500)
    def test_official_failure_after_deadline(self):
        e=self.trap();self.g.now=e['escape']-1;self.g.official('a')
        with patch('game.chance',return_value=False):self.until(e['rescue']['due'])
        self.assertIsNone(self.p['exp']);self.assertIn('official_fail',self.p['achievements'])
    def test_official_failure_before_deadline(self):
        e=self.trap(3);escape=e['escape'];self.g.official('a')
        with patch('game.chance',return_value=False):self.until(e['rescue']['due'])
        self.assertEqual(e['escape'],escape);self.assertIsNone(e['rescue']);self.g.official('a')
    def test_protection_historical(self):
        q=self.g.player('b');q['max_mine']=5;q['wallet']=100000;e=self.trap(4);self.g.bounty('a',3000);self.g.accept('b','a');self.g.start('b',2);b=q['exp'];b['bp']=10000
        # Only the trap weight is removed; inspect event pool at actual mine due.
        original=weighted
        def check(w):
            if 'trap' in w:self.assertEqual(w['trap'],0);return 'normal'
            return original(w)
        with patch('game.weighted',side_effect=check):self.until(e['rescue']['due']+100)
        self.assertEqual(b['status'],'ready')
    def test_orange(self):
        self.p['inv']['orange']=1;self.g.equip('a','orange');e=self.start();e['loot']={'soil':4,'silver':3,'candlestick':2};e['status']='ready';self.g.claim('a');self.assertEqual(self.p['inv'],{'soil':9});self.assertIn('orange',self.p['achievements'])
    def test_gamble_once(self):
        e=self.start();e.update(status='choice',event='all_or_nothing',loot={'soil':5})
        with patch('game.chance',return_value=True):self.g.choose('a','gamble')
        with self.assertRaises(RuleError):self.g.choose('a','gamble')
        self.g.claim('a');self.assertEqual(self.p['inv']['soil'],50)
    def test_repair_and_craft(self):
        eid=self.p['tool'];self.p['gear'][eid]['dur']=710;w=self.p['wallet'];self.g.repair('a',eid);self.assertEqual(self.p['wallet'],w-3)
        self.p['inv']['soil']=5;self.g.craft('a','soil_pick');self.assertEqual(len(self.p['gear']),3);self.until(self.g.now+3);self.assertEqual(len(self.p['gear']),4);self.assertNotIn('soil',self.p['inv'])
    def test_relief_cannot_sell(self):
        self.p['wallet']=0;self.p['gear']={};self.p['tool']=None;self.g.relief('a');eid=next(iter(self.p['gear']));self.assertEqual(wealth(self.p)[0],0)
        with self.assertRaises(RuleError):self.g.trade('a','sell',eid,1)
        with self.assertRaises(RuleError):self.g.relief('a')
    def test_champagne_durability(self):
        self.p['inv']['champagne']=1;self.g.equip('a','champagne');e=self.start(2);self.assertEqual(e['due']-e['start'],3420);e['status']='ready';self.g.claim('a');self.assertEqual(self.p['gear'][self.p['tool']]['dur'],660)
    def test_no_disabled_item_buy(self):
        with self.assertRaises(RuleError):self.g.trade('a','buy','pigeon',1)
    def test_config(self):
        self.assertEqual(sum(x['enabled'] for x in ITEM.values()),45)
        self.assertEqual(len(ACH),24)
        for m in MINE.values():self.assertEqual(sum(m['material_weights'].values()),100);self.assertEqual(sum(m['rescue_extra_bp'].values()),10000)
        self.assertEqual(level(4500),10)

if __name__=='__main__':unittest.main()
