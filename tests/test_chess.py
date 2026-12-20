import unittest
from unittest.mock import patch
from game import *

class ChessTests(unittest.TestCase):
    def setUp(self):
        self.g=Game({},now=100);self.p=self.g.player('a')
    def start(self,mid=1):
        self.p['max_mine']=5;self.p['wallet']=100000
        with patch('game.roll_chess',return_value=None):self.g.start('a',mid)
        return self.p['exp']
    def all_pieces(self):
        for k in CHESS:add(self.p,k,1)
    def exchange(self):
        self.all_pieces();self.g.exchange_chess('a');return next(k for k,v in self.p['gear'].items() if v['item']==IMMORTAL)
    def test_chess_roll_only_missing_all_zones(self):
        for k in CHESS[:-1]:add(self.p,k,1)
        for mid in MINE:
            with patch('game.chance',return_value=True) as c:
                self.assertEqual(roll_chess(self.p,mid),CHESS[-1]);c.assert_called_once_with(C['chess']['drop_bp_by_mine'][str(mid)])
        add(self.p,CHESS[-1],1)
        with patch('game.chance') as c:self.assertIsNone(roll_chess(self.p,5));c.assert_not_called()
    def test_drop_rolled_independently(self):
        with patch('game.roll_chess',return_value=CHESS[0]):self.g.start('a',1)
        self.assertEqual(self.p['exp']['loot'][CHESS[0]],1);self.assertNotIn(CHESS[0],self.p['inv'])
        self.p['exp']['status']='ready';self.g.claim('a');self.assertIn('first_chess',self.p['achievements']);self.assertIn(CHESS[0],self.p['achievements'])
    def test_double_no_multiply(self):
        e=self.start();e['loot']={CHESS[0]:1,'soil':2}
        with patch('game.weighted',return_value='double'):self.g.finish_mine('a',self.p,e,e['due'])
        self.assertEqual(e['loot'],{CHESS[0]:1,'soil':4});self.g.claim('a');self.assertEqual(self.p['inv'][CHESS[0]],1)
    def test_gamble_no_multiply(self):
        e=self.start();e.update(status='choice',event='all_or_nothing',loot={CHESS[0]:1,'soil':2})
        with patch('game.chance',return_value=True):self.g.choose('a','gamble')
        self.assertEqual(e['loot'],{CHESS[0]:1,'soil':20})
    def test_orange_conversion_and_escape_no_collection(self):
        e=self.start();e.update(status='ready',cons='orange',loot={CHESS[0]:1,'soil':2});self.g.claim('a');self.assertEqual(self.p['inv']['soil'],3);self.assertNotIn(CHESS[0],self.p['collection'])
        e=self.start(2);e['loot']={CHESS[0]:1};self.g.force_test_trap('a');self.g.now=e['escape'];self.g.advance();self.assertNotIn(CHESS[0],self.p['collection'])
    def test_unique_and_trade_denied(self):
        k=CHESS[0];add(self.p,k,1)
        for fn in [lambda:add(self.p,k,1),lambda:add(self.p,CHESS[1],2),lambda:self.g.trade('a','sell',k,1),lambda:self.g.trade('a','buy',k,1),lambda:self.g.market_list('a',k,1,100),lambda:self.g.gift('a','b',k,1)]:
            with self.assertRaises(RuleError):fn()
    def test_duplicate_pending_grant_filtered(self):
        e=self.start();e.update(status='ready',loot={CHESS[0]:1,'soil':2});add(self.p,CHESS[0],1);self.g.claim('a');self.assertEqual(self.p['inv'][CHESS[0]],1)
    def test_exchange_once_and_history(self):
        with self.assertRaises(RuleError):self.g.exchange_chess('a')
        eid=self.exchange();self.assertEqual(len(self.p['achievements']),9);self.assertEqual(self.p['collection'][IMMORTAL],1);self.assertTrue(all(k not in self.p['inv'] for k in CHESS))
        self.assertTrue(all(owned_piece(self.p,k) for k in CHESS));self.assertIsNone(roll_chess(self.p,5))
        for fn in [lambda:self.g.exchange_chess('a'),lambda:add(self.p,IMMORTAL,1),lambda:self.g.trade('a','sell',eid,1),lambda:self.g.market_list('a',eid,1,1),lambda:self.g.gift('a','b',eid,1)]:
            with self.assertRaises(RuleError):fn()
    def test_immortal_no_wear_and_cancel(self):
        eid=self.exchange();self.g.equip('a',eid);e=self.start(5);e['status']='ready';self.g.claim('a');self.assertEqual(self.p['gear'][eid]['dur'],720);self.assertEqual(repair_price(self.p['gear'][eid]),0)
        self.g.repair('a',self.p['tool']);self.start(1);self.g.cancel('a');self.assertIn(eid,self.p['gear'])
    def test_immortal_not_robbed(self):
        eid=self.exchange();self.g.equip('a',eid);e=self.start();e.update(status='choice',event='robbery',loot={})
        self.g.choose('a','flee');self.assertIn(eid,self.p['gear'])
    def test_reset_and_gilding_exclusion(self):
        self.exchange();self.assertFalse(set(CHESS+(IMMORTAL,)).intersection(C['gilding']['targets']));self.g.reset_progress('a');p=self.g.player('a');self.assertFalse(any(owned_piece(p,k) for k in CHESS));self.assertNotIn(IMMORTAL,p['collection'])
