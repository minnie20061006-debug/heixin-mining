import unittest
from copy import deepcopy
from unittest.mock import patch
from game import Game, progress_text, remaining_text

class ProgressTest(unittest.TestCase):
    def setUp(self):
        self.g=Game({},now=1760000000);self.p=self.g.player('a');self.p['max_mine']=2
    def read(self):
        before=deepcopy(self.g.players)
        text=progress_text(self.p,self.g.now)
        self.assertEqual(before,self.g.players)
        return text
    def trap(self):
        self.g.start('a',2);self.g.force_test_trap('a')
    def test_remaining(self):
        self.assertEqual(remaining_text(3661,0),'1小時 1分 1秒');self.assertEqual(remaining_text(0,1),'0秒');self.assertEqual(remaining_text(.1,0),'1秒')
    def test_running(self):
        self.g.start('a',2);self.g.now+=61
        t=self.read()
        self.assertIn('58分 59秒',t);self.assertNotIn('收穫：',t)
    def test_idle(self):self.assertIn('目前沒有進行中的探索',self.read())
    def test_trapped_waiting(self):
        self.trap();self.g.bounty('a',300);t=self.read();self.assertIn('40分 0秒',t);self.assertIn('等待玩家接單',t)
    def test_official_rescue(self):
        self.trap();self.g.official('a');t=self.read();self.assertIn('草台班子官方救援',t);self.assertIn('30分 0秒',t);self.assertNotIn('距離自行脫困',t)
    def test_both_jobs_and_late_rescue(self):
        self.trap();self.g.bounty('a',300);self.g.now+=39*60;self.g.accept('b','a');self.assertIn('會等救援結束',self.read());b=self.g.player('b');self.g.start('b',1);t=progress_text(b,self.g.now);self.assertIn('剩餘探索時間',t);self.assertIn('正在救援其他玩家',t);self.assertIn('30分 0秒',t)
    def test_completed_and_choice(self):
        self.g.start('a',1);self.g.now+=600
        with patch('game.weighted',return_value='normal'):self.g.advance()
        self.assertIn('已完成，待領取',self.read());self.p['exp']['status']='choice';self.assertIn('等待處理事件',self.read())
    def test_escape_after_advance(self):
        self.trap();self.g.now+=2400;self.g.advance();self.assertIn('目前沒有進行中的探索',self.read())
