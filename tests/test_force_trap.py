import unittest
from unittest.mock import patch
from game import Game, RuleError, MINE

class ForceTrapTests(unittest.TestCase):
    def setUp(self):
        self.g=Game({},now=1760000000)
        self.p=self.g.player('a');self.p['max_mine']=2
    def test_force_trap_player_rescue(self):
        self.g.start('a',2);e=self.p['exp'];loot=e['loot'].copy();eid=self.p['tool']
        self.g.force_test_trap('a')
        self.assertEqual(e['status'],'trapped');self.assertEqual(e['escape'],self.g.now+2400)
        self.assertEqual(self.p['completed'],1);self.assertEqual(self.p['trapped'],1)
        self.assertEqual(self.p['gear'][eid]['dur'],720);self.assertEqual(e['loot'],loot)
        self.assertEqual(self.p['wallet'],9000)
        self.assertIn('first_trap',self.p['achievements']);self.assertTrue(self.g.notices)
        with self.assertRaises(RuleError):self.g.force_test_trap('a')
        self.g.bounty('a',300);self.g.accept('b','a')
        q=self.g.player('b');self.g.now=e['rescue']['due'];self.g.advance()
        self.assertEqual(q['wallet'],10300);self.assertEqual(q['rescued'],1)
        self.assertEqual(sum(q['inv'].get(k,0) for k in MINE[2]['rescue_weights']),1)
        self.assertEqual(e['status'],'ready');self.g.claim('a')
        self.assertEqual(self.p['gear'][eid]['dur'],660)
        with self.assertRaises(RuleError):self.g.claim('a')
    def test_reject_idle_newbie(self):
        with self.assertRaises(RuleError):self.g.force_test_trap('a')
        self.g.start('a',1)
        with self.assertRaises(RuleError):self.g.force_test_trap('a')
        self.assertEqual(self.p['exp']['status'],'running')
    def test_reject_protected(self):
        self.g.start('a',2);self.p['rescues']=[{'start':self.g.now,'due':self.g.now+10,'victim':'b'}]
        with self.assertRaises(RuleError):self.g.force_test_trap('a')
        self.assertEqual(self.p['exp']['status'],'running')
    def test_official_success(self):
        self.g.start('a',2);self.g.force_test_trap('a');e=self.p['exp'];self.g.official('a')
        self.g.now=e['rescue']['due']
        with patch('game.chance',return_value=True):self.g.advance()
        self.assertEqual(e['status'],'ready');self.assertEqual(self.p['wallet'],8700)
    def test_escape(self):
        self.g.start('a',2);self.g.force_test_trap('a');self.g.bounty('a',300)
        self.g.now=self.p['exp']['escape'];self.g.advance()
        self.assertIsNone(self.p['exp']);self.assertEqual(self.p['wallet'],9000)
        self.assertEqual(self.p['gear'][self.p['tool']]['dur'],720)
