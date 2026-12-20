"""PostgreSQL storage; one transaction/row lock per Discord guild.
Small private servers: serialize mutations across all players to avoid double payments.
"""
from pathlib import Path
import copy, asyncio
import psycopg
from psycopg.types.json import Jsonb
from game import Game, ITEM

class DB:
    def __init__(self,url):self.url=url
    async def connect(self):return await psycopg.AsyncConnection.connect(self.url,connect_timeout=15)
    async def init(self):
        async with await self.connect() as conn:
            await conn.execute('SELECT pg_advisory_xact_lock(874290135)')
            for path in sorted(Path(__file__).with_name('migrations').glob('*.sql')):
                await conn.execute(path.read_text())
            for k,v in ITEM.items():await conn.execute('INSERT INTO heixin_items VALUES (%s,%s) ON CONFLICT(item_id) DO UPDATE SET definition=EXCLUDED.definition',(k,Jsonb(v)))
    async def run(self,gid,u=None,op=None,action='read',fn=None):
        async with await self.connect() as conn:
            await conn.execute('INSERT INTO heixin_guilds(guild_id) VALUES (%s) ON CONFLICT DO NOTHING',(gid,))
            cur=await conn.execute('SELECT settings FROM heixin_guilds WHERE guild_id=%s FOR UPDATE',(gid,)); settings=(await cur.fetchone())[0]
            cur=await conn.execute('SELECT user_id,state FROM heixin_players WHERE guild_id=%s',(gid,)); players=dict(await cur.fetchall()); before=copy.deepcopy(players); old_settings=copy.deepcopy(settings)
            game=Game(players,settings);game.advance()
            if u is not None:game.player(u)
            result=None; cached=False
            if op:
                cur=await conn.execute('SELECT result FROM heixin_operations WHERE guild_id=%s AND op_id=%s',(gid,op)); row=await cur.fetchone()
                if row:result=row[0];cached=True
            if not cached and fn:result=fn(game)
            for k,p in players.items():
                if before.get(k)!=p:await conn.execute('INSERT INTO heixin_players VALUES (%s,%s,%s) ON CONFLICT(guild_id,user_id) DO UPDATE SET state=EXCLUDED.state',(gid,k,Jsonb(p)))
            if settings!=old_settings:await conn.execute('UPDATE heixin_guilds SET settings=%s WHERE guild_id=%s',(Jsonb(settings),gid))
            if action=='admin_reset_progress' and not cached and fn:
                # Keep historical audit records, suppress unsent notifications from old progress.
                await conn.execute('UPDATE heixin_outbox SET delivered_at=now() WHERE guild_id=%s AND user_id=%s AND delivered_at IS NULL',(gid,u))
            for target,kind,body in game.notices:await conn.execute('INSERT INTO heixin_outbox(guild_id,user_id,kind,body) VALUES (%s,%s,%s,%s)',(gid,target,kind,body))
            if op and not cached:await conn.execute('INSERT INTO heixin_operations(guild_id,op_id,user_id,action,result) VALUES (%s,%s,%s,%s,%s)',(gid,op,u,action,str(result)))
            return result,players,settings
    async def guilds(self):
        async with await self.connect() as conn:
            cur=await conn.execute('SELECT guild_id FROM heixin_guilds');return [r[0] for r in await cur.fetchall()]
    async def notices(self):
        async with await self.connect() as conn:
            cur=await conn.execute('SELECT o.id,o.guild_id,o.user_id,o.kind,o.body,g.settings,o.attempts FROM heixin_outbox o JOIN heixin_guilds g USING(guild_id) WHERE delivered_at IS NULL AND attempts<5 ORDER BY o.id LIMIT 30');return await cur.fetchall()
    async def mark(self,i,done):
        async with await self.connect() as conn:
            await conn.execute('UPDATE heixin_outbox SET attempts=attempts+1, delivered_at=CASE WHEN %s THEN now() ELSE delivered_at END WHERE id=%s',(done,i))
