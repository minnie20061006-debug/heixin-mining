import unittest
from unittest.mock import patch
from game import Game, RuleError, gear_add, repair_price, wealth, MINE

class V02(unittest.TestCase):
    def setUp(self):
        self.g=Game({},now=1760000000);self.a=self.g.player('a');self.b=self.g.player('b');self.a['max_mine']=5
    def test_prepare_and_repair(self):
        k=self.a['tool'];self.a['gear'][k]['dur']=10
        with self.assertRaises(RuleError):self.g.prepare('a',2,k,None,None)
        self.assertEqual(self.a['wallet'],10000);self.assertIsNone(self.a['exp'])
        self.g.repair_selected('a',{k:10});self.assertEqual(self.a['gear'][k]['dur'],720);self.assertEqual(self.a['wallet'],9852)
        self.g.prepare('a',2,k,None,None);self.assertEqual(self.a['wallet'],8852)
        with self.assertRaises(RuleError):self.g.repair_selected('a',{k:720})
    def test_repair_two_atomic(self):
        k=self.a['tool'];acc=gear_add(self.a,'lantern');self.a['gear'][k]['dur']=0;self.a['gear'][acc]['dur']=0
        with self.assertRaises(RuleError):self.g.repair_selected('a',{k:0,acc:1})
        self.assertEqual(self.a['wallet'],10000);self.assertEqual(self.a['gear'][k]['dur'],0)
        self.g.repair_selected('a',{k:0,acc:0});self.assertEqual(self.a['wallet'],5825)
    def test_prepare_with_consumable(self):
        k=gear_add(self.a,'iron_pick');acc=gear_add(self.a,'lantern');self.a['inv']['coffee']=1
        self.g.prepare('a',3,k,acc,'coffee');self.assertEqual(self.a['exp']['gear'],[k,acc]);self.assertEqual(self.a['exp']['bp'],0);self.assertNotIn('coffee',self.a['inv'])
    def test_market_stack_and_double_buy(self):
        self.a['inv']['soil']=10;w=wealth(self.a)[0];self.g.market_list('a','soil',5,1000);lid=next(iter(self.a['market']))
        self.assertEqual(wealth(self.a)[0],w);self.assertEqual(self.a['inv']['soil'],5)
        self.g.market_buy('b','a',lid,1000);self.assertEqual(self.a['wallet'],10950);self.assertEqual(self.b['wallet'],9000);self.assertEqual(self.b['inv']['soil'],5)
        with self.assertRaises(RuleError):self.g.market_buy('b','a',lid,1000)
        self.assertEqual(self.b['wallet'],9000)
    def test_market_cancel_gear_preserves_durability(self):
        k=self.a['tool'];self.a['gear'][k]['dur']=123;self.g.market_list('a',k,1,200);lid=next(iter(self.a['market']));self.assertNotIn(k,self.a['gear']);self.assertIsNone(self.a['tool'])
        self.g.market_cancel('a',lid);self.assertEqual(self.a['gear'][k]['dur'],123)
        self.g.market_list('a',k,1,200);lid=next(iter(self.a['market']));self.g.market_buy('b','a',lid,200);self.assertEqual(self.b['gear'][k]['dur'],123)
    def test_market_locked_and_relief(self):
        k=self.a['tool'];self.g.start('a',1)
        with self.assertRaises(RuleError):self.g.market_list('a',k,1,500)
        k=gear_add(self.a,'soil_pick',True)
        with self.assertRaises(RuleError):self.g.market_list('a',k,1,500)
    def test_market_hold_when_trapped(self):
        self.a['inv']['soil']=10;self.g.market_list('a','soil',2,1000);lid=next(iter(self.a['market']));self.g.start('a',2);self.g.force_test_trap('a');self.g.market_buy('b','a',lid,1000)
        self.assertEqual(self.a['market_hold'],950);self.assertEqual(self.a['wallet'],9000)
        with self.assertRaises(RuleError):self.g.market_collect('a')
        self.g.now=self.a['exp']['escape'];self.g.advance();self.g.market_collect('a');self.assertEqual(self.a['wallet'],9950)
        with self.assertRaises(RuleError):self.g.market_collect('a')
    def test_phone_trapped_and_repair(self):
        self.a['wallet']=100000;self.g.trade('a','buy','phone',1);phone=next(k for k,v in self.a['gear'].items() if v['item']=='phone');self.a['gear'][phone]['dur']=360
        self.assertEqual(repair_price(self.a['gear'][phone]),3750);self.g.repair('a',phone);self.g.prepare('a',2,self.a['tool'],phone,None);self.g.force_test_trap('a');self.a['inv']['soil']=4;self.g.market_list('a','soil',1,100)
        with self.assertRaises(RuleError):self.g.market_list('a',phone,1,200)
        self.a['market_hold']=300;self.g.market_collect('a');self.assertEqual(self.a['market_hold'],0)
    def test_gifts_caps_and_reset(self):
        self.a['inv']['soil']=30;self.g.gift('a','b','soil',25);self.g.gift('a','b','coin',2500)
        with self.assertRaises(RuleError):self.g.gift('a','b','soil',1)
        with self.assertRaises(RuleError):self.g.gift('a','b','coin',1)
        self.assertEqual(self.b['inv']['soil'],25);self.assertEqual(self.b['wallet'],12500);self.g.now+=86400;self.g.gift('a','b','soil',5);self.assertEqual(self.b['inv']['soil'],30)
    def test_notice_both_channels_and_claim_once(self):
        self.g.start('a',1);e=self.a['exp'];self.g.now=e['due']
        with patch('game.weighted',return_value='normal'):self.g.advance()
        self.assertEqual([x[1] for x in self.g.notices],['claim_dm','claim_channel']);self.assertEqual(self.g.notices[0][2],self.g.notices[1][2]);self.g.completion_action('a',e['id'],'claim')
        with self.assertRaises(RuleError):self.g.completion_action('a',e['id'],'claim')
    def test_market_limit_and_fee_rounding(self):
        self.a['inv']['soil']=21
        for _ in range(20):self.g.market_list('a','soil',1,1)
        with self.assertRaises(RuleError):self.g.market_list('a','soil',1,1)
        lid=next(iter(self.a['market']));self.g.market_buy('b','a',lid,1);self.assertEqual(self.a['wallet'],10000);self.assertEqual(self.b['wallet'],9999)
