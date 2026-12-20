import unittest, json
from copy import deepcopy
from game import Game, RuleError, bank_summary, wealth, bank_total, gear_add, C

W=C['bank']['week_seconds']
class BankTests(unittest.TestCase):
    def setUp(self):
        self.g=Game({},now=1760000000);self.p=self.g.player('a');self.p['wallet']=100000
    def advance(self,seconds):
        self.g.now+=seconds;self.g.advance()
    def test_legacy_player_and_wealth(self):
        self.assertNotIn('bank',self.p);self.assertEqual(bank_total(self.p),0)
        before=wealth(self.p);self.g.bank_deposit('a','term',20000);self.assertEqual(self.p['wallet'],80000);self.assertEqual(wealth(self.p),before)
    def test_demand_can_withdraw_anytime(self):
        self.g.bank_deposit('a','demand',10000);self.advance(W-1);self.g.bank_withdraw('a','demand',4000)
        self.assertEqual(bank_total(self.p),6000);self.advance(1);self.assertEqual(bank_total(self.p),6030)
    def test_demand_separate_deposit_clocks(self):
        self.g.bank_deposit('a','demand',10000);self.advance(W-1);self.g.bank_deposit('a','demand',10000);self.advance(1)
        self.assertEqual(bank_total(self.p),20050);self.advance(W-1);self.assertEqual(bank_total(self.p),20100)
    def test_term_lock_boundary(self):
        self.g.bank_deposit('a','term',10000);self.advance(W-1);before=deepcopy(self.p)
        with self.assertRaises(RuleError):self.g.bank_withdraw('a','term',1)
        self.assertEqual(self.p,before);self.advance(1);self.assertEqual(bank_summary(self.p,self.g.now)['mature'],10100)
        self.g.bank_withdraw('a','term',10100);self.assertEqual(self.p['wallet'],100100);self.assertFalse(self.p['bank'])
    def test_compound_after_maturity_and_restart(self):
        self.g.bank_deposit('a','term',10000);self.g.bank_deposit('a','demand',10000)
        g=Game(json.loads(json.dumps(self.g.players)),now=self.g.now+3*W);g.advance();p=g.player('a');b=bank_summary(p,g.now)
        self.assertEqual((b['demand'],b['mature']),(10150,10303));before=deepcopy(p);g.advance();self.assertEqual(p,before)
    def test_term_mature_withdraw_excludes_new(self):
        self.g.bank_deposit('a','term',10000);self.advance(W);self.g.bank_deposit('a','term',15000)
        with self.assertRaises(RuleError):self.g.bank_withdraw('a','term',10101)
        self.g.bank_withdraw('a','term',10100);self.assertEqual(bank_summary(self.p,self.g.now)['locked'],15000)
    def test_invalid_and_insufficient_no_mutation(self):
        before=deepcopy(self.p)
        for k,n in [('bad',1),('term',0),('term',-1),('term',1.5),('term',True),('term',100001)]:
            with self.assertRaises(RuleError):self.g.bank_deposit('a',k,n)
            self.assertEqual(self.p,before)
        for k,n in [('bad',1),('demand',-1),('demand',1),('demand',True)]:
            with self.assertRaises(RuleError):self.g.bank_withdraw('a',k,n)
            self.assertEqual(self.p,before)
    def test_no_spend_and_no_false_relief(self):
        self.g.bank_deposit('a','term',100000);self.p['gear']={};self.p['tool']=None
        with self.assertRaises(RuleError):self.g.relief('a')
        self.assertTrue(bank_summary(self.p,self.g.now)['emergency'])
        self.g.bank_withdraw('a','emergency',1000);self.assertEqual(self.p['wallet'],1000);self.assertEqual(bank_total(self.p),99000)
        with self.assertRaises(RuleError):self.g.bank_withdraw('a','emergency',1)
    def test_emergency_not_when_other_assets(self):
        self.g.bank_deposit('a','term',100000)
        self.assertFalse(bank_summary(self.p,self.g.now)['emergency'])
        with self.assertRaises(RuleError):self.g.bank_withdraw('a','emergency',100)
        self.p['gear']={};self.p['tool']=None;self.p['wallet']=200;self.g.bank_deposit('a','demand',200)
        self.assertFalse(bank_summary(self.p,self.g.now)['emergency'])
    def test_trapped_phone_and_passive_interest(self):
        self.g.bank_deposit('a','demand',10000);self.p['max_mine']=2;self.g.start('a',2);self.g.force_test_trap('a')
        with self.assertRaises(RuleError):self.g.bank_deposit('a','term',1)
        with self.assertRaises(RuleError):self.g.bank_withdraw('a','demand',1)
        self.p['exp']['gear'].append(gear_add(self.p,'phone'));self.g.bank_withdraw('a','demand',1000)
        self.advance(W);self.assertEqual(bank_total(self.p),9045)
    def test_reset_and_stale_confirmation(self):
        self.g.bank_deposit('a','term',10000);self.g.bank_deposit('b','demand',1000);friend=deepcopy(self.g.player('b'))
        self.g.reset_progress('a');p=self.g.player('a');self.assertEqual(bank_total(p),0);self.assertEqual(p['wallet'],10000)
        self.assertEqual(self.g.player('b'),friend)
        with self.assertRaises(RuleError):self.g.bank_deposit('a','term',100,None)
        self.g.bank_deposit('a','term',100,p['reset_revision']);self.assertEqual(bank_total(p),100)
    def test_integer_rounding_and_no_total_cap(self):
        self.p['wallet']=10**12;self.g.bank_deposit('a','term',10**12-100);self.g.bank_deposit('a','demand',100)
        self.advance(W);self.assertEqual(bank_summary(self.p,self.g.now)['demand'],100)
        self.assertGreater(bank_total(self.p),10**12)
