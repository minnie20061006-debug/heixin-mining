import os, unittest, uuid, asyncio

@unittest.skipUnless(os.getenv('TEST_DATABASE_URL'), '未提供獨立 TEST_DATABASE_URL；不連正式資料庫')
class DBTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from db import DB
        self.db=DB(os.environ['TEST_DATABASE_URL']);await self.db.init();self.gid='test-'+uuid.uuid4().hex
    async def asyncTearDown(self):
        async with await self.db.connect() as c:
            for table in ('heixin_outbox','heixin_operations','heixin_players','heixin_guilds'):
                await c.execute(f'DELETE FROM {table} WHERE guild_id=%s',(self.gid,))
    async def test_atomic_daily_and_reopen(self):
        from game import RuleError
        async def claim(op):
            try:return await self.db.run(self.gid,'user',op,'daily',lambda g:g.daily('user'))
            except RuleError:return None
        a,b=await asyncio.gather(claim('a'),claim('b'))
        self.assertEqual(sum(x is not None for x in (a,b)),1)
        _,p,_=await self.db.run(self.gid,'user');self.assertEqual(p['user']['wallet'],12500)
        await claim('a' if a else 'b');_,p,_=await self.db.run(self.gid,'user');self.assertEqual(p['user']['wallet'],12500)
    async def test_reset_isolation_outbox_and_idempotency(self):
        await self.db.run(self.gid,'admin','sup','supplies',lambda g:g.test_supplies('admin'))
        await self.db.run(self.gid,'friend','friend','daily',lambda g:g.daily('friend'))
        def notices(g):
            g.note('admin','old');g.note('friend','keep')
        await self.db.run(self.gid,'admin','note','notice',notices)
        await self.db.run(self.gid,'admin','reset','admin_reset_progress',lambda g:g.reset_progress('admin'))
        await self.db.run(self.gid,'admin','more','supplies',lambda g:g.test_supplies('admin',100,False))
        await self.db.run(self.gid,'admin','reset','admin_reset_progress',lambda g:g.reset_progress('admin'))
        _,ps,_=await self.db.run(self.gid)
        self.assertEqual(ps['admin']['wallet'],10100);self.assertEqual(ps['friend']['wallet'],12500)
        async with await self.db.connect() as c:
            cur=await c.execute('SELECT user_id FROM heixin_outbox WHERE guild_id=%s AND delivered_at IS NULL',(self.gid,))
            self.assertEqual(await cur.fetchall(),[('friend',)])
    async def test_bank_concurrent_and_replayed_operation(self):
        from game import RuleError, bank_total
        async def deposit(op):
            try:return await self.db.run(self.gid,'user',op,'bank_deposit',lambda g:g.bank_deposit('user','demand',8000))
            except RuleError:return None
        a,b=await asyncio.gather(deposit('bank-a'),deposit('bank-b'))
        self.assertEqual(sum(x is not None for x in (a,b)),1)
        await deposit('bank-a' if a else 'bank-b')
        _,ps,_=await self.db.run(self.gid,'user');p=ps['user']
        self.assertEqual((p['wallet'],bank_total(p)),(2000,8000))
