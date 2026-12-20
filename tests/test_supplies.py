import unittest
from collections import Counter
from copy import deepcopy
from game import Game, ITEM, TEST_SUPPLIES, RuleError, MYTH

class TestSupplies(unittest.TestCase):
    def setUp(self):
        self.g=Game({},now=1760000000)
        self.a=self.g.player('admin');self.b=self.g.player('friend')

    def test_default_bundle_and_existing_progress(self):
        self.a['xp']=70;self.a['max_mine']=3
        self.a['inv']['soil']=4;old_tool=self.a['tool'];other=deepcopy(self.b)
        self.g.start('admin',1);exp=deepcopy(self.a['exp'])
        old_gear=Counter(v['item'] for v in self.a['gear'].values())
        self.g.test_supplies('admin')
        self.assertEqual(self.a['wallet'],210000)
        self.assertEqual(self.a['xp'],70);self.assertEqual(self.a['max_mine'],3)
        self.assertEqual(self.a['tool'],old_tool);self.assertEqual(self.a['exp'],exp)
        self.assertEqual(self.b,other)
        for k,n in TEST_SUPPLIES.items():
            self.assertTrue(ITEM[k]['enabled']);self.assertNotIn(k,MYTH)
            self.assertIsNotNone(ITEM[k]['npc_sell_value'])
            if ITEM[k]['stackable']:self.assertEqual(self.a['inv'][k],n+(4 if k=='soil' else 0))
            else:self.assertEqual(sum(v['item']==k for v in self.a['gear'].values()),old_gear[k]+n)
        self.assertEqual(self.g.notices,[])

    def test_money_only_and_repeat(self):
        old=deepcopy(self.a)
        self.g.test_supplies('admin',5000,False)
        self.g.test_supplies('admin',5000,False)
        old['wallet']+=10000;self.assertEqual(self.a,old)

    def test_items_only_and_repeat(self):
        self.g.test_supplies('admin',0,True)
        self.g.test_supplies('admin',0,True)
        self.assertEqual(self.a['wallet'],10000)
        self.assertEqual(self.a['inv']['soil'],40)
        self.assertEqual(sum(v['item']=='phone' for v in self.a['gear'].values()),2)

    def test_invalid_inputs_unchanged(self):
        old=deepcopy(self.a)
        for coin,items in [(-1,True),(1000001,True),(0,False),(1.5,True),(True,True),(1,'yes')]:
            with self.assertRaises(RuleError):self.g.test_supplies('admin',coin,items)
        self.assertEqual(self.a,old)

    def test_sell_and_market(self):
        self.g.test_supplies('admin')
        self.g.trade('admin','sell','candlestick',1)
        self.assertEqual(self.a['wallet'],230000)
        self.g.market_list('admin','soil',5,1000)
        lid=next(iter(self.a['market']))
        self.g.market_buy('friend','admin',lid,1000)
        self.assertEqual(self.a['wallet'],230950)
        self.assertEqual(self.b['wallet'],9000)
        self.assertEqual(self.b['inv']['soil'],5)
        phone=next(k for k,v in self.a['gear'].items() if v['item']=='phone')
        self.g.trade('admin','sell',phone,1)
        self.assertEqual(self.a['wallet'],245950)
