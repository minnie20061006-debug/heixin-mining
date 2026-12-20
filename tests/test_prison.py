import unittest,json
from copy import deepcopy
from game import Game, RuleError, debt, imprisoned, net_wealth, bank_total, progress_text, C, gear_add
T=C['loans']['term_seconds']; R=C['loans']['prison_seconds']
class PrisonTests(unittest.TestCase):
    def setUp(self):
        self.g=Game({},now=1760000000);self.p=self.g.player('a')
    def advance(self,sec):
        self.g.now+=sec;self.g.advance()
    def test_loan_and_partial_repayment(self):
        old=net_wealth(self.p);self.g.borrow('a',10000);self.assertEqual(self.p['wallet'],20000);self.assertEqual(debt(self.p),11000);self.assertEqual(net_wealth(self.p),old-1000)
        token=self.p['loan']['id'];self.g.repay('a',token,1000);self.assertEqual(debt(self.p),10000);self.g.repay('a',token,10000);self.assertFalse(debt(self.p));self.advance(T);self.assertFalse(imprisoned(self.p))
    def test_invalid_and_duplicate_loan(self):
        before=deepcopy(self.p)
        for n in [0,999,100001,True,1.5]:
            with self.assertRaises(RuleError):self.g.borrow('a',n)
            self.assertEqual(before,self.p)
        self.g.borrow('a',1000)
        with self.assertRaises(RuleError):self.g.borrow('a',1000)
    def test_due_exactly_and_automatic_rounds(self):
        self.g.borrow('a',30000);self.advance(T-1);self.assertFalse(imprisoned(self.p));self.advance(1);self.assertTrue(imprisoned(self.p));self.assertIn('prison',self.p['achievements']);self.assertEqual(debt(self.p),33000)
        gear=deepcopy(self.p['gear']);wallet=self.p['wallet'];self.advance(R-1);self.assertEqual(debt(self.p),33000);self.advance(1);self.assertEqual(debt(self.p),13000);self.advance(R);self.assertFalse(imprisoned(self.p));self.assertEqual(self.p['wallet'],wallet+7000);self.assertEqual(self.p['gear'],gear)
    def test_offline_multiple_rounds_no_double_pay(self):
        self.g.borrow('a',100000);self.p['wallet']=0;g=Game(json.loads(json.dumps(self.g.players)),now=self.g.now+T+6*R);g.advance();p=g.player('a');self.assertFalse(debt(p));self.assertEqual(p['wallet'],10000);before=deepcopy(p);g.advance();self.assertEqual(before,p)
    def test_prison_blocks_operations(self):
        self.g.test_prison('a');self.p['inv']['soil']=50;friend=self.g.player('b');gear=self.p['tool'];self.p['wallet']=100000
        for op in [lambda:self.g.start('a',1),lambda:self.g.prepare('a',1,gear,None,None),lambda:self.g.trade('a','sell','soil',1),lambda:self.g.market_list('a','soil',1,50),lambda:self.g.gift('a','b','coin',1),lambda:self.g.bank_deposit('a','demand',1),lambda:self.g.borrow('a',1000),lambda:self.g.craft('a','soil_pick'),lambda:self.g.repair('a',gear),lambda:self.g.accept('a','b')]:
            with self.assertRaises(RuleError):op()
        self.assertEqual(friend['wallet'],10000)
    def test_phone_does_not_bypass_prison(self):
        self.p['max_mine']=2;self.p['accessory']=gear_add(self.p,'phone');self.g.start('a',2);self.g.force_test_trap('a');self.g.test_prison('a');
        with self.assertRaises(RuleError):self.g.bank_deposit('a','demand',1)
    def test_daily_pays_debt(self):
        self.g.test_prison('a',1000);old=self.p['wallet'];self.g.daily('a');self.assertFalse(debt(self.p));self.assertEqual(self.p['wallet'],old+1500)
        with self.assertRaises(RuleError):self.g.daily('a')
    def test_repay_sources_and_stale_token(self):
        self.g.bank_deposit('a','term',5000);self.g.test_prison('a',10000);self.p['market_hold']=1000;token=self.p['loan']['id'];self.g.repay('a',token,5000,'bank');self.g.repay('a',token,1000,'hold');self.g.repay('a',token,4000);self.assertFalse(debt(self.p));self.assertEqual(bank_total(self.p),0);self.assertEqual(self.p['market_hold'],0)
        with self.assertRaises(RuleError):self.g.repay('a',token,1)
    def test_test_commands_no_principal(self):
        self.g.test_prison('a');self.assertEqual(self.p['wallet'],10000);self.g.test_prison_round('a');self.assertEqual(debt(self.p),10000);self.g.test_prison_round('a');self.assertFalse(debt(self.p));self.assertEqual(self.p['wallet'],20000)
        with self.assertRaises(RuleError):self.g.test_prison_round('a')
    def test_reset_clears_loan(self):
        self.g.test_prison('a');b=deepcopy(self.g.player('b'));self.g.reset_progress('a');p=self.g.player('a');self.assertFalse(debt(p));self.assertEqual(p['wallet'],10000);self.assertEqual(self.g.player('b'),b)
    def test_existing_exploration_retained(self):
        self.g.start('a',1);e=self.p['exp'];self.g.test_prison('a');self.assertIs(self.p['exp'],e);e['status']='ready';self.g.claim('a');self.assertTrue(imprisoned(self.p));self.assertIsNone(self.p['exp'])
    def test_progress(self):
        self.g.test_prison('a');self.assertIn('監獄服刑中',progress_text(self.p,self.g.now));self.assertIn('30,000',progress_text(self.p,self.g.now))
    def test_locked_term_before_deadline(self):
        self.g.bank_deposit('a','term',5000);self.g.borrow('a',1000);token=self.p['loan']['id']
        with self.assertRaises(RuleError):self.g.repay('a',token,1000,'bank')
        self.assertEqual(bank_total(self.p),5000)
