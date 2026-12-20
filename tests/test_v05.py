import json, unittest
from copy import deepcopy
from unittest.mock import patch
from game import *

class V05(unittest.TestCase):
    def setUp(self):
        self.g=Game({},now=1760000000);self.p=self.g.player('a');self.p['wallet']=1000000
    def encounter(self):
        self.g.start('a',1);e=self.p['exp']
        with patch('game.weighted',return_value='merchant'):self.g.finish_mine('a',self.p,e,e['due'])
        return e
    def test_config_chess_and_merchant(self):
        self.assertEqual(set(C['chess']['drop_bp_by_mine'].values()),{50})
        self.assertEqual(C['events_bp']['merchant'],1000)
        self.assertEqual(C['chess']['mistletoe_book_bp'],5000)
        self.assertFalse(set(CHESS+(IMMORTAL,'secret_book')).intersection(C['gilding']['targets']))
    def test_book_probability_all_zones(self):
        for m in MINE.values():
            for acc,bp in [(IMMORTAL,5000),(None,m['secret_book_bp'])]:
                with patch('game.chance',side_effect=lambda x:x==bp) as rng:
                    loot=roll_loot(m,'soil_pick',acc,None)
                    self.assertIn('secret_book',loot);self.assertEqual(rng.call_args_list[-1].args,(bp,))
    def test_book_not_guaranteed(self):
        with patch('game.chance',return_value=False):
            self.assertNotIn('secret_book',roll_loot(MINE[5],'soil_pick',IMMORTAL,None))
    def test_copy_exact_and_no_source(self):
        self.assertEqual(ITEM['greens']['description'],'眾所周知，青菜不一定是青色的對吧？究竟會寄還是會成為傳說呢？')
        self.assertEqual(ITEM['coffee']['description'],'買咖啡也不用兩個人一起買吧')
        self.assertEqual(ITEM['rescue_candle']['source'],'白枝不可棲-小穗玉')
        self.assertEqual(item_display(IMMORTAL),'？？？｜飾品\n未知')
        for k,a in ITEM.items():
            if a['source']:self.assertNotIn(a['source'],item_display(k))
    def test_merchant_persist_and_private(self):
        e=self.encounter();self.assertEqual(e['status'],'choice');self.assertEqual(len(e['merchant']['buy']),4);self.assertEqual(len(e['merchant']['sell']),4)
        self.assertTrue(all('preview' not in json.loads(b) for _,k,b in self.g.notices if k=='claim_channel'))
        g=Game(json.loads(json.dumps(self.g.players)),now=self.g.now+1000000);g.advance();self.assertEqual(g.player('a')['exp']['merchant'],e['merchant'])
    def test_merchant_buy_sell_and_limits(self):
        e=self.encounter();offers=e['merchant'];k,a=next(iter(offers['buy'].items()));price=a['price'];n=a['left'];w=self.p['wallet'];self.g.merchant_trade('a',e['id'],'buy',k,n,price)
        self.assertEqual(self.p['wallet'],w-price*n);self.assertEqual(self.p['inv'][k],n);before=deepcopy(self.p)
        with self.assertRaises(RuleError):self.g.merchant_trade('a',e['id'],'buy',k,1,price)
        self.assertEqual(self.p,before)
        k,a=next(iter(offers['sell'].items()));add(self.p,k,2);w=self.p['wallet'];self.g.merchant_trade('a',e['id'],'sell',k,1,a['price']);self.assertEqual(self.p['wallet'],w+a['price']);self.assertEqual(a['left'],C['merchant']['sell_stock'][k]-1)
    def test_merchant_no_stale_or_wrong_price(self):
        e=self.encounter();k,a=next(iter(e['merchant']['buy'].items()));before=deepcopy(self.p)
        for eid,price,n in [('old',a['price'],1),(e['id'],1,1),(e['id'],a['price'],-1)]:
            with self.assertRaises(RuleError):self.g.merchant_trade('a',eid,'buy',k,n,price)
            self.assertEqual(self.p,before)
        self.g.choose('a','skip_merchant');self.assertEqual(e['status'],'ready')
        with self.assertRaises(RuleError):self.g.merchant_trade('a',e['id'],'buy',k,1,a['price'])
        self.g.claim('a');self.assertIsNone(self.p['exp'])
    def test_daily_shared_board_personal_quota(self):
        day,offers=self.g.guild_board('a');self.assertEqual(len(offers),3);self.assertEqual((day,offers),self.g.guild_board('b'))
        k,a=next(iter(offers.items()));n=a['left'];add(self.p,k,n+1);w=self.p['wallet'];self.g.guild_sell('a',day,k,n,a['price']);self.assertEqual(self.p['wallet'],w+n*a['price']);self.assertEqual(self.g.guild_board('a')[1][k]['left'],0);self.assertEqual(self.g.guild_board('b')[1][k]['left'],n)
        with self.assertRaises(RuleError):self.g.guild_sell('a',day,k,1,a['price'])
        g=Game(json.loads(json.dumps(self.g.players)),json.loads(json.dumps(self.g.settings)),now=self.g.now);self.assertEqual(g.guild_board('a')[1][k]['left'],0)
    def test_daily_stale_and_midnight(self):
        self.g.now=datetime(2026,12,13,23,59,59,tzinfo=ZoneInfo('Asia/Taipei')).timestamp();day,o=self.g.guild_board('a');k,a=next(iter(o.items()));add(self.p,k,100);self.g.guild_sell('a',day,k,1,a['price']);self.g.now+=2;new,offers=self.g.guild_board('a');self.assertNotEqual(day,new);self.assertTrue(all(a['left']==a['limit'] for a in offers.values()))
        with self.assertRaises(RuleError):self.g.guild_sell('a',day,k,1,a['price'])
    def test_guild_trapped_phone_rule(self):
        self.p['max_mine']=2;self.g.start('a',2);self.g.force_test_trap('a');day,o=self.g.guild_board('a');k,a=next(iter(o.items()));add(self.p,k,1)
        with self.assertRaises(RuleError):self.g.guild_sell('a',day,k,1,a['price'])
        eid=gear_add(self.p,'phone');self.p['exp']['gear'].append(eid);self.g.guild_sell('a',day,k,1,a['price'])
    def test_merchant_and_guild_prices_no_npc_arbitrage(self):
        for _ in range(20):
            o=merchant_offers()
            for k,a in o['buy'].items():self.assertGreater(a['price'],ITEM[k]['npc_sell_value'])
            for k,a in o['sell'].items():
                retail=ITEM[k]['npc_buy_price'];self.assertTrue(retail is None or a['price']<retail)
                if k in o['buy']:self.assertLess(a['price'],o['buy'][k]['price'])
        for k in C['guild_purchase']['stock']:
            a=ITEM[k];self.assertTrue(a['npc_buy_price'] is None or a['npc_sell_value']*1.3<a['npc_buy_price']*.8)
