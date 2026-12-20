import os, asyncio, logging, math, uuid, time, json, traceback
from pathlib import Path
import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv
from game import C, ITEM, MINE, ACH, Game, RuleError, require, name, show, value, wealth, level, locked, add, gear_add, repair_price, trap_bp, can_trade, progress_text, affixes, affix_text, affix_summary, exploration_duration, CHESS, IMMORTAL, owned_piece, item_display, bank_summary, bank_total, imprisoned, debt, net_wealth, unlocked_achievements
from db import DB

load_dotenv(Path(__file__).with_name('.env'), interpolate=False)
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
log=logging.getLogger('heixin')
TOKEN=os.getenv('DISCORD_TOKEN'); URL=os.getenv('DATABASE_URL')

def embed(title,desc=''):
    return discord.Embed(title=title,description=desc[:4000],color=0xF1C40F)
def label(k):return name(k)
def ts(n):return f'<t:{int(n)}:R>'

def status(p):
    if imprisoned(p):return '監獄服刑中'
    e=p['exp']; s={'running':'探索中','ready':'待領取','trapped':'受困','choice':'待處理事件'}
    return s[e['status']] if e else '閒置中'
def gear_text(p,k):
    g=p['gear'].get(k)
    if g and g['item']==IMMORTAL:return name(IMMORTAL)+'｜不消耗耐久'
    return f'{name(g["item"])}｜{g["dur"]/7.2:.1f}%'+('（補助）' if g['relief'] else '')+('｜鍍金'+str(sum(a is not None for a in affixes(g))) if any(a is not None for a in affixes(g)) else '') if g else '無'
def profile(p):
    e=p['exp']; lines=[f'持有資金：**{p["wallet"]:,} coin**',f'等級：Lv. {level(p["xp"])}｜{p["xp"]:,} XP',f'最高礦區：{MINE[p["max_mine"]]["name"]}｜{status(p)}',f'礦鎬：{gear_text(p,p["tool"])}',f'飾品：{gear_text(p,p["accessory"])}',f'消耗品：{name(p["consumable"]) if p["consumable"] else "無"}']
    lines.append(f'銀行存款：{bank_total(p):,} coin')
    if debt(p):lines.append(f'銀行欠款：{debt(p):,} coin')
    if p['selected']:lines.append('稱號：'+ACH[p['selected']]['name'])
    if e and e['status']=='running':lines.append('完成時間：'+ts(e['due']))
    if e and e['status']=='trapped':lines.append('自行脫困：'+ts(e['escape']) if not e.get('rescue') else '救援完成：'+ts(e['rescue']['due']))
    return '\n'.join(lines)

class Menu(discord.ui.View):
    def __init__(self,owner=None):super().__init__(timeout=900 if owner else None);self.owner=owner;self.created_at=time.time()
    async def interaction_check(self,i):
        if self.owner and i.user.id!=self.owner:
            await i.response.send_message('請使用自己的遊戲面板。',ephemeral=True);return False
        if self.owner and self.created_at < i.client.reset_cutoffs.get((str(i.guild_id),str(i.user.id)),0):
            await i.response.send_message('遊戲進度已重置，請重新輸入指令。',ephemeral=True);return False
        return True
    async def on_error(self,i,error,item):await fail(i,error)
    def button(self,text,callback,style=discord.ButtonStyle.secondary,cid=None):
        b=discord.ui.Button(label=text,style=style,custom_id=cid);b.callback=callback;self.add_item(b)
    def options(self,opts,callback,placeholder='請選擇'):
        if not opts:return
        s=discord.ui.Select(placeholder=placeholder,options=[discord.SelectOption(label=t[:100],value=str(v),description=d[:100] if d else None) for t,v,d in opts[:25]])
        async def cb(i):await callback(i,s.values[0])
        s.callback=cb;self.add_item(s)

async def fail(i,e):
    if not isinstance(e,RuleError):
        frames=traceback.extract_tb(e.__traceback__)
        log.error('操作失敗：%s｜%s',type(e).__name__, ' > '.join(f'{Path(f.filename).name}:{f.lineno}:{f.name}' for f in frames))
    msg=str(e) if isinstance(e,RuleError) else '操作失敗，請稍後重試；若持續發生請通知管理員。'
    if i.response.is_done():await i.followup.send(msg,ephemeral=True)
    else:await i.response.send_message(msg,ephemeral=True)

def ids(i):
    require(i.guild_id is not None,'請在伺服器內操作。');return str(i.guild_id),str(i.user.id)
async def run(i,fn=None,action='read',mut=False,op=None):
    gid,u=ids(i);result=await i.client.db.run(gid,u,(op or str(i.id)) if mut else None,action,fn)
    i.client.generation+=1;i.client.next_scan=0
    return result
async def reply(i,title,desc='',view=None):
    kwargs={'embed':embed(title,desc),'ephemeral':True}
    if view is not None:kwargs['view']=view
    if not i.response.is_done():await i.response.send_message(**kwargs)
    else:await i.followup.send(**kwargs)
async def defer(i):
    if not i.response.is_done():await i.response.defer(ephemeral=True,thinking=True)

class NumberModal(discord.ui.Modal):
    def __init__(self,title,cb,default='1'):
        super().__init__(title=title,timeout=300);self.cb=cb;self.created_at=time.time()
        self.num=discord.ui.TextInput(label='數量／金額（正整數）',default=default,max_length=12);self.add_item(self.num)
    async def on_submit(self,i):
        try:
            require(self.created_at>=i.client.reset_cutoffs.get((str(i.guild_id),str(i.user.id)),0),'遊戲進度已重置，請重新輸入指令。')
            n=int(self.num.value);require(0<n<=10**9,'請輸入1至10億的整數。');await self.cb(i,n)
        except ValueError:await fail(i,RuleError('請輸入正整數。'))
        except Exception as e:await fail(i,e)

async def mutate(i,action,fn,op=None):
    await defer(i)
    try:
        _,u=ids(i);r,ps,_=await run(i,lambda g:fn(g,u),action,True,op);await reply(i,'黑心礦坑',str(r)+('\n使用 `/進度` 查看剩餘時間。' if action in ('start','official','bounty','accept','admin_test_trap') else '\n使用 `/探索` 查看進度。' if action in ('claim','choice','cancel','withdraw') else ''),progress_view(i.guild_id,i.user.id) if action in ('start','official','bounty','accept','admin_test_trap') else None)
    except Exception as e:await fail(i,e)

def confirm(i,title,desc,action,fn):
    v=Menu(i.user.id);op='confirm:'+uuid.uuid4().hex
    async def cb(j):await mutate(j,action,fn,op)
    v.button('確認',cb,discord.ButtonStyle.danger if action=='cancel' else discord.ButtonStyle.primary)
    return reply(i,title,desc,v)

def exp_guard(g,u,eid):require(g.player(u)['exp'] and g.player(u)['exp']['id']==eid,'這是舊探索面板，請重新開啟。')
def guarded(eid,fn):
    def call(g,u):exp_guard(g,u,eid);return fn(g,u)
    return call

async def explore(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u];e=p['exp'];v=Menu(i.user.id)
    if not e and imprisoned(p):
        await prison_screen(i);return
    if not e:
        async def choose(j,k):
            await prepare_screen(j,int(k))
        v.options([(m['name'],k,f'{m["duration_minutes"]}分鐘｜{m["entry_fee"]:,} coin') for k,m in MINE.items() if k<=p['max_mine']],choose,'選擇礦區')
        await reply(i,'探索礦坑',profile(p),v);return
    eid=e['id'];d=profile(p)
    if e['status']=='running':
        async def cancel(j):await confirm(j,'確定取消？','入場費不退，本次礦鎬及飾品會消失（不可遺失的裝備除外）。','cancel',guarded(eid,lambda g,u:g.cancel(u)))
        v.button('提前取消',cancel,discord.ButtonStyle.danger)
    elif e['status']=='ready':
        async def claim(j):await mutate(j,'claim',guarded(eid,lambda g,u:g.claim(u)))
        v.button('領取收穫',claim,discord.ButtonStyle.success)
    elif e['status']=='trapped':v.button('救援公會',rescue)
    elif e['event']=='merchant':
        await merchant_screen(i);return
    else:
        d+='\n'+('劫匪出現！' if e['event']=='robbery' else '所有或是一無所有\n'+show(e['loot']))
        choices=[('逃跑','flee'),('迎戰','fight')] if e['event']=='robbery' else [('保留','keep'),('賭十倍','gamble')]
        for text,k in choices:
            async def cb(j,k=k):await mutate(j,'choice',guarded(eid,lambda g,u:g.choose(u,k)))
            v.button(text,cb)
    v.button('更新狀態',explore);await reply(i,'探索狀態',d,v)

async def prepare_screen(i,mid,selection=None,pages=None,edit=False,notice=''):
    if edit:
        if not i.response.is_done():await i.response.defer(thinking=False)
    else:await defer(i)
    _,u=ids(i);_,ps,_=await run(i);p=ps[u];require(not p['exp'],'請先結算目前探索。');m=MINE[mid]
    require(mid<=p['max_mine'],'尚未解鎖此礦區。')
    sel=dict(selection) if selection is not None else {k:p[k] for k in ('tool','accessory','consumable')}
    pages=dict(pages or {});v=Menu(i.user.id)
    pools={
        'tool':[(k,gear_text(p,k)) for k,g in p['gear'].items() if ITEM[g['item']]['type']=='工具'],
        'accessory':[(None,'不裝備')]+[(k,gear_text(p,k)) for k,g in p['gear'].items() if ITEM[g['item']]['type']=='飾品'],
        'consumable':[(None,'不使用')]+[(k,f'{name(k)} ×{p["inv"][k]:,}') for k in C['consumable_weights'] if p['inv'].get(k,0)>0]}
    for slot,options in pools.items():
        if sel[slot] not in [k for k,_ in options]:sel[slot]=None
    for row,(slot,title) in enumerate([('tool','選擇礦鎬'),('accessory','選擇飾品'),('consumable','選擇消耗品')]):
        options=pools[slot]
        if not options:continue
        page=max(0,min(pages.get(slot,0),(len(options)-1)//25));pages[slot]=page
        dropdown=discord.ui.Select(placeholder=title, row=row,options=[discord.SelectOption(label=t[:100],value=k or 'none',default=k==sel[slot]) for k,t in options[page*25:(page+1)*25]])
        async def selected(j,slot=slot,dropdown=dropdown):
            new=dict(sel);new[slot]=None if dropdown.values[0]=='none' else dropdown.values[0];await prepare_screen(j,mid,new,pages,True)
        dropdown.callback=selected;v.add_item(dropdown)
    def btn(text,cb,row=4,style=discord.ButtonStyle.secondary,disabled=False):
        b=discord.ui.Button(label=text,row=row,style=style,disabled=disabled);b.callback=cb;v.add_item(b)
    for slot,title in [('tool','礦鎬'),('accessory','飾品')]:
        if len(pools[slot])>25:
            async def more(j,slot=slot):
                new=dict(pages);new[slot]=(pages.get(slot,0)+1)%math.ceil(len(pools[slot])/25);await prepare_screen(j,mid,sel,new,True)
            btn(title+'下一頁',more,3)
    gear={slot:p['gear'].get(sel[slot]) for slot in ('tool','accessory')};cons=sel['consumable'];acc=gear['accessory']['item'] if gear['accessory'] else None
    duration=exploration_duration(m,cons,gear['tool'])
    bp=trap_bp(m,acc,cons);risks=f'{bp/100:g}%'
    if cons=='ancient_coin':
        bps=[trap_bp(m,acc,cons,d) for d in C['effects']['ancient_coin_delta_bp_choices']];risks=f'{min(bps)/100:g}～{max(bps)/100:g}%（隨機）'
    if any(r['start']<=time.time()+duration<r['due'] for r in p['rescues']):risks+='（若完成時仍在救援則0%）'
    d=f'{m["name"]}｜{duration//60}分{duration%60}秒｜入場 {m["entry_fee"]:,} coin\n預估受困率：{risks}\n持有資金：{p["wallet"]:,} coin\n所需耐久：{m["duration_minutes"]/7.2:.1f}%\n'
    quotes={};enough=bool(gear['tool'])
    for slot,title in [('tool','礦鎬'),('accessory','飾品')]:
        g=gear[slot];d+=f'\n{title}：{gear_text(p,sel[slot])}'
        if g:
            if g['dur']<m['duration_minutes']:d+=' ⚠ 耐久不足';enough=False
            if g['dur']<720:quotes[sel[slot]]=g['dur'];d+=f'｜修理 {repair_price(g):,} coin'
    d+='\n消耗品：'+(name(cons) if cons else '不使用')
    if gear['tool'] and any(affixes(gear['tool'])):d+='\n'+affix_summary(gear['tool'])
    if gear['tool']:d+=f'\n材料抽取：{C["tool_rules"][gear["tool"]["item"]]["material_draws"]+(1 if acc=="bomb" else 0)}次'
    total=sum(repair_price(p['gear'][k]) for k in quotes);d+=f'\n全修＋入場合計：{total+m["entry_fee"]:,} coin'
    if not enough:d+='\n⚠ 請選擇耐久足夠的礦鎬及飾品，或先修理。'
    if p['wallet']<m['entry_fee']:d+='\n⚠ 入場費不足。'
    if notice:d+='\n'+notice
    async def repair(j,ks):
        await j.response.defer(thinking=False)
        try:
            r,_,_=await run(j,lambda g:g.repair_selected(u,{k:quotes[k] for k in ks}),'prepare_repair',True)
            await prepare_screen(j,mid,sel,pages,True,str(r))
        except Exception as e:await fail(j,e)
    for slot,title in [('tool','修理礦鎬'),('accessory','修理飾品')]:
        k=sel[slot]
        if k in quotes:
            async def cb(j,k=k):await repair(j,[k])
            btn(title+f' {repair_price(p["gear"][k]):,}',cb,disabled=p['wallet']<repair_price(p['gear'][k]))
    if len(quotes)>1:
        async def allrep(j):await repair(j,list(quotes))
        btn(f'全部修理 {total:,}',allrep,disabled=p['wallet']<total)
    start_op='prepare:'+uuid.uuid4().hex
    async def start(j):
        await j.response.defer(thinking=False)
        try:
            r,_,_=await run(j,lambda g:g.prepare(u,mid,sel['tool'],sel['accessory'],sel['consumable']),'start',True,start_op)
            await j.edit_original_response(embed=embed('黑心礦坑',str(r)+'\n使用 `/進度` 查看剩餘時間。'),view=progress_view(j.guild_id,j.user.id))
        except Exception as e:await fail(j,e)
    async def cancel(j):await j.response.edit_message(embed=embed('已取消','未開始探索，已完成的修理保留。'),view=None)
    btn('確認探索',start,style=discord.ButtonStyle.success,disabled=not enough or p['wallet']<m['entry_fee']);btn('取消',cancel)
    if edit:await i.edit_original_response(embed=embed('確認探索',d),view=v)
    else:await reply(i,'確認探索',d,v)

async def paged(i,title,opts,cb,desc='',page=0):
    v=Menu(i.user.id);v.options(opts[page*25:(page+1)*25],cb)
    if page:
        async def prev(j):await paged(j,title,opts,cb,desc,page-1)
        v.button('上一頁',prev)
    if (page+1)*25<len(opts):
        async def nxt(j):await paged(j,title,opts,cb,desc,page+1)
        v.button('下一頁',nxt)
    await reply(i,title,desc or '選擇項目。',v)
async def bag(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u]
    opts=[(gear_text(p,k),k,'裝備／修理／出售') for k in p['gear']]+[(f'{name(k)} ×{n:,}',k,ITEM[k]['type']) for k,n in p['inv'].items()]
    async def item(j,k):
        v=Menu(j.user.id);g=p['gear'].get(k);item=ITEM[g['item'] if g else k]
        if g or item['type']=='消耗品':
            async def eq(z):await mutate(z,'equip',lambda g,u:g.equip(u,k))
            v.button('裝備',eq)
        if item['type']=='圖紙':
            async def bp(z):await mutate(z,'blueprint',lambda g,u:g.blueprint(u,k))
            v.button('使用圖紙',bp)
        if k in CHESS:v.button('查看收藏',collection_screen)
        if g and g['item']!=IMMORTAL:
            async def repair(z):
                price=repair_price(g)
                def repair_checked(game,u):
                    q=game.player(u)['gear'].get(k);require(q and q['dur']==g['dur'],'耐久已變動，請重新報價。');return game.repair(u,k)
                await confirm(z,'確認修理',f'恢復滿耐久：{price:,} coin','repair',repair_checked)
            v.button('修理',repair)
        if item['npc_sell_value'] is not None and not (g and g['relief']):
            async def sell(z):
                async def do(w,n):await confirm(w,'確認出售',f'{item["name"]} ×{n}｜{item["npc_sell_value"]*n:,} coin','sell',lambda g,u:g.trade(u,'sell',k,n))
                if g:await do(z,1)
                else:await z.response.send_modal(NumberModal('出售物品',do))
            v.button('出售',sell)
        await reply(j,item['name'],item_display(item["id"])+('\n'+affix_summary(g) if g and item['type']=='工具' else ''),v)
    await paged(i,'我的背包',opts,item,f'物品價值：{wealth(p)[1]:,} coin｜共{len(opts)}項\n'+show(p['inv'])[:2500])
async def workshop(i):
    v=Menu(i.user.id)
    async def craft(j,k):
        r=C['recipes'][k];await confirm(j,'確認製作',show(r['materials'])+f'\n製作費 {r["fee"]} coin｜3秒','craft',lambda g,u:g.craft(u,k))
    v.options([(name(k),k,'需要圖紙' if r['blueprint'] else '') for k,r in C['recipes'].items()],craft,'選擇製作配方')
    v.button('背包／修理',bag);v.button('鍍金',gild_screen)
    for slot,txt in [('accessory','卸下飾品'),('consumable','卸下消耗品')]:
        async def cb(j,slot=slot):await mutate(j,'unequip',lambda g,u:g.equip(u,'none_'+slot))
        v.button(txt,cb)
    async def relief(j):await mutate(j,'relief',lambda g,u:g.relief(u))
    v.button('破產補助',relief);await reply(i,'裝備工坊','製作、修理及裝備管理。',v)
async def gild_gem_screen(i,eid,slot,notice=''):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u]
    if p.get('gild_pending'):await gild_screen(i);return
    g=p['gear'].get(eid)
    require(g and ITEM[g['item']]['type']=='工具' and not locked(p,eid),'礦鎬已不存在或鎖定。')
    require(slot==0 or affixes(g)[0] is not None,'請先鍍金第一個欄位。')
    async def gem(z,gid):
        w=Menu(z.user.id);op='gild:'+uuid.uuid4().hex
        async def roll(t):
            await defer(t)
            try:
                await run(t,lambda game:game.gild_roll(u,eid,slot,gid),'gild_roll',True,op)
                w.stop();await gild_screen(t)
            except Exception as e:await fail(t,e)
        w.button('確認鍍金',roll,discord.ButtonStyle.primary)
        await reply(z,'確認鍍金',f'{name(g["item"])}｜詞條 {slot+1}\n消耗 {name(gid)} ×1 ＋300 coin\n抽出新詞條後可選保留或替換。',w)
    opts=[(f'{name(x)} ×{p["inv"].get(x,0)}',x,ITEM[x]['rarity']) for x in C['gilding']['gem_weights'] if p['inv'].get(x,0)>0]
    v=Menu(i.user.id);v.options(opts,gem,'選擇寶石')
    v.button('更換礦鎬／欄位',gild_screen)
    await reply(i,'選擇寶石',(notice+'\n' if notice else '')+f'{name(g["item"])}｜詞條 {slot+1}\n持有資金：{p["wallet"]:,} coin\n'+('每次消耗1顆＋300 coin。' if opts else '目前沒有寶石。'),v)

async def gild_screen(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u]
    pending=p.get('gild_pending')
    if pending:
        r=pending;v=Menu(i.user.id);g=p['gear'].get(r['gear']);gem=r.get('gem')
        async def resolve(j,accept):
            await defer(j)
            try:
                msg,qs,_=await run(j,lambda game:game.gild_resolve(u,r['id'],accept),'gild_resolve',True)
                v.stop();q=qs[u];gear=q['gear'].get(r['gear'])
                if gear and not locked(q,r['gear']):
                    await gild_gem_screen(j,r['gear'],r['slot'],str(msg))
                else:
                    w=Menu(j.user.id);w.button('返回鍍金工坊',gild_screen)
                    await reply(j,'鍍金結果',str(msg),w)
            except Exception as e:await fail(j,e)
        async def accept(j):await resolve(j,True)
        async def reject(j):await resolve(j,False)
        async def retry(j):
            await defer(j)
            try:
                await run(j,lambda game:game.gild_retry(u,r['id']),'gild_retry',True)
                v.stop();await gild_screen(j)
            except Exception as e:await fail(j,e)
        v.button('使用新詞條',accept,discord.ButtonStyle.success);v.button('保留舊詞條',reject)
        can_retry=bool(g and not locked(p,r['gear']) and gem in C['gilding']['gem_weights'] and p['inv'].get(gem,0)>0 and p['wallet']>=C['gilding']['fee'])
        if can_retry:v.button('保留舊詞條並再鍍一次',retry,discord.ButtonStyle.primary)
        extra=(f'\n再次鍍金：{name(gem)} ×1 ＋300 coin｜剩餘 {p["inv"].get(gem,0)} 顆' if gem in C['gilding']['gem_weights'] else '\n舊版結果：保留或套用後即可重新選擇寶石。')
        if not can_retry and gem in C['gilding']['gem_weights']:extra+='\n目前無法直接再鍍，可先保留舊詞條。'
        await reply(i,'鍍金結果',f'{name(g["item"]) if g else "礦鎬已不在背包"}｜詞條 {r["slot"]+1}\n原有：{affix_text(r["old"])}\n新抽取：{affix_text(r["new"])}\n寶石與300 coin 已扣除，放棄不退還。'+extra,v);return
    opts=[(gear_text(p,k)+'｜#'+k[-6:],k,'選擇鍍金礦鎬') for k,g in p['gear'].items() if ITEM[g['item']]['type']=='工具' and not locked(p,k)]
    async def tool(j,eid):
        await defer(j);_,qs,_=await run(j);q=qs[u];g=q['gear'].get(eid);require(g and not locked(q,eid),'礦鎬已不存在或鎖定。')
        v=Menu(j.user.id);old=affixes(g)
        async def slot(k,slot):await gild_gem_screen(k,eid,int(slot))
        v.options([(f'詞條 {a+1}：{affix_text(old[a])}',a,'選擇此欄') for a in range(2) if a==0 or old[0] is not None],slot,'選擇詞條欄位')
        await reply(j,'選擇詞條',name(g['item'])+'\n'+affix_summary(g),v)
    await paged(i,'黑心鍍金工坊',opts,tool,'每次1顆寶石＋300 coin。最多兩個詞條。高品質寶石更容易抽出強詞條。神話寶物不受掉落詞條加成；舊神話詞條自動換成同級一般寶物詞條。\n持有資金：'+f'{p["wallet"]:,} coin\n'+('選擇礦鎬。' if opts else '沒有可鍍金的礦鎬（探索中的裝備不可使用）。'))

async def shop(i):
    async def buy(j,k):
        async def do(z,n):await confirm(z,'確認購買',f'{name(k)} ×{n}｜{ITEM[k]["npc_buy_price"]*n:,} coin','buy',lambda g,u:g.trade(u,'buy',k,n))
        await j.response.send_modal(NumberModal('購買物品',do))
    await paged(i,'NPC商店',[(name(k),k,f'{v["npc_buy_price"]:,} coin') for k,v in ITEM.items() if v['enabled'] and v['npc_buy_price'] is not None],buy,'選擇要購買的物品；出售請前往背包。')
async def offer_confirm(i,title,desc,action,fn,return_screen):
    v=Menu(i.user.id);op='offer:'+uuid.uuid4().hex
    async def accept(j):
        await defer(j)
        try:
            _,u=ids(j);r,_,_=await run(j,lambda g:fn(g,u),action,True,op)
            await return_screen(j,notice=str(r))
        except Exception as e:await fail(j,e)
    v.button('確認交易',accept,discord.ButtonStyle.success)
    v.button('返回',return_screen)
    await reply(i,title,desc,v)

async def merchant_screen(i,notice=''):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u];e=p['exp']
    if not e or e['status']!='choice' or e['event']!='merchant':
        await reply(i,'特殊商人','目前沒有遇到商人。完成探索時有機會遇見。');return
    eid=e['id'];v=Menu(i.user.id);offers=e['merchant']
    d=(notice+'\n\n' if notice else '')+f'持有資金：{p["wallet"]:,} coin\n商人不會限時離開。可交易背包物品，探索收穫須離開後領取。\n\n**本次探索收穫**\n'+show(e['loot'])[:1500]
    for mode,title in [('buy','優惠購買'),('sell','高價出售')]:
        opts=[(name(k),k,f'{a["price"]:,} coin／個｜剩餘 {a["left"]}'+(f'｜持有 {p["inv"].get(k,0)}' if mode=='sell' else '')) for k,a in offers[mode].items() if a['left']>0]
        async def selected(j,k,mode=mode,title=title):
            a=offers[mode][k];price=a['price']
            async def number(z,n):
                await offer_confirm(z,title,f'{name(k)} ×{n:,}｜總額 {n*price:,} coin', 'merchant_trade',lambda g,u:g.merchant_trade(u,eid,mode,k,n,price),merchant_screen)
            await j.response.send_modal(NumberModal(title,number))
        v.options(opts,selected,title)
        d+='\n\n**'+title+'**\n'+('\n'.join(f'{name(k)}｜{a["price"]:,} coin／個｜剩餘 {a["left"]}' for k,a in offers[mode].items()) or '無')
    async def leave(j):
        await defer(j)
        try:
            _,u=ids(j);await run(j,lambda g:guarded(eid,lambda g,u:g.choose(u,'skip_merchant'))(g,u),'merchant_leave',True)
            await explore(j)
        except Exception as ex:await fail(j,ex)
    v.button('離開商人，準備領取',leave,discord.ButtonStyle.success);v.button('重新整理',merchant_screen)
    await reply(i,'特殊商人',d,v)

async def guild_purchase_screen(i,notice=''):
    await defer(i);_,u=ids(i);board,ps,_=await run(i,lambda g:g.guild_board(u));day,offers=board;p=ps[u]
    d=(notice+'\n\n' if notice else '')+f'{day}｜台灣時間每日 00:00 更新\n持有資金：{p["wallet"]:,} coin\n每人獨立收購額度。\n'
    v=Menu(i.user.id)
    async def pick(j,k):
        a=offers[k];price=a['price']
        async def number(z,n):await offer_confirm(z,'確認公會收購',f'{name(k)} ×{n:,}｜收入 {n*price:,} coin','guild_sell',lambda g,u:g.guild_sell(u,day,k,n,price),guild_purchase_screen)
        await j.response.send_modal(NumberModal('出售數量',number))
    for k,a in offers.items():d+=f'\n{name(k)}｜{a["price"]:,} coin／個\n剩餘額度 {a["left"]}/{a["limit"]}｜背包 {p["inv"].get(k,0)}\n'
    v.options([(name(k),k,f'{a["price"]:,} coin／個｜剩餘 {a["left"]}') for k,a in offers.items() if a['left']>0],pick,'選擇要出售的物品')
    v.button('重新整理',guild_purchase_screen)
    await reply(i,'公會每日收購',d,v)

async def bank_screen(i,notice=''):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u];b=bank_summary(p,time.time());revision=p.get('reset_revision')
    d=(notice+'\n\n' if notice else '')+f'可用現金：**{p["wallet"]:,} coin**\n\n**活存（每週0.5%）**\n餘額：{b["demand"]:,} coin\n可隨時提款。'
    if b['next_demand'] is not None:d+='\n下筆利息時間：'+ts(b['next_demand'])
    d+=f'\n\n**定存（每週1%）**\n總額：{b["term"]:,} coin\n已到期可領：{b["mature"]:,} coin\n未滿7天：{b["locked"]:,} coin'
    if b['next_maturity'] is not None:d+='\n下筆到期：'+ts(b['next_maturity'])
    if b['next_term'] is not None:d+='\n下筆利息時間：'+ts(b['next_term'])
    d+='\n\n每筆存款獨立計時，滿7天結息，利息取整數無條件捨去並加入本金；未滿一週的提款部分不計息。定存滿7天後可提領，留存仍每週計息。無總額上限。貸款使用 `/貸款`。'
    v=Menu(i.user.id)
    if imprisoned(p):d+='\n\n服刑期間無法一般存提款，可使用 /監獄 還款。'
    elif not can_trade(p):d+='\n\n受困期間無法存提款，除非本輪裝備手機。'
    else:
        def action(mode,kind,title):
            async def open_modal(j):
                async def number(z,n):
                    def operation(g,u):
                        return (g.bank_deposit if mode=='deposit' else g.bank_withdraw)(u,kind,n,revision)
                    await offer_confirm(z,title,f'金額：{n:,} coin'+('\n提前解約不計未滿週利息。' if kind=='emergency' else ''),'bank_'+mode,operation,bank_screen)
                await j.response.send_modal(NumberModal(title,number))
            return open_modal
        for mode,kind,title in [('deposit','demand','活存存入'),('withdraw','demand','活存提款'),('deposit','term','定存存入'),('withdraw','term','到期定存提款')]:
            v.button(title,action(mode,kind,title),discord.ButtonStyle.primary if mode=='deposit' else discord.ButtonStyle.secondary)
        if b['emergency']:v.button('緊急解約',action('withdraw','emergency','緊急解約'),discord.ButtonStyle.danger)
    v.button('貸款及還款',loan_screen)
    v.button('重新整理',bank_screen)
    await reply(i,'黑心銀行',d,v)

async def loan_screen(i,notice=''):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u];l=p.get('loan');v=Menu(i.user.id)
    d=(notice+'\n\n' if notice else '')+f'持有現金：{p["wallet"]:,} coin\n銀行存款：{bank_total(p):,} coin'
    if not l:
        d+='\n\n貸款額度：1,000～100,000 coin\n期限：7天｜一次性利息10%（提前還款不減免）\n同時只可有一筆貸款。逾期進入監獄。'
        async def open_loan(j):
            async def number(z,n):
                fee=(n*C['loans']['fee_bp']+9999)//10000
                await offer_confirm(z,'確認貸款',f'借入 {n:,} coin，7天內應還 {n+fee:,} coin。逾期進入監獄。','loan_borrow',lambda g,u:g.borrow(u,n,p.get('reset_revision')),loan_screen)
            await j.response.send_modal(NumberModal('借款金額',number,'10000'))
        if can_trade(p):v.button('申請貸款',open_loan,discord.ButtonStyle.danger)
    else:
        b=bank_summary(p,time.time());available_bank=bank_total(p) if imprisoned(p) else b['demand']+b['mature']
        d+=f'\n\n**剩餘欠款：{l["remaining"]:,} coin**\n還款期限：<t:{int(l["due"])}:F>'
        if imprisoned(p):
            d+=f'\n監獄服刑中｜下輪還款：{ts(l["prison_due"])}\n每12小時自動還款20,000 coin，還清立即出獄。'
        else:d+='\n距離到期：'+ts(l['due'])
        d+=f'\n黑市暫存款：{p.get("market_hold",0):,} coin'
        def repayment(source,title):
            async def open_modal(j):
                async def number(z,n):
                    await offer_confirm(z,title,f'還款 {n:,} coin。'+('可動用未到期定存，未滿週不計息。' if source=='bank' and imprisoned(p) else ''),'loan_repay',lambda g,u:g.repay(u,l['id'],n,source),loan_screen)
                await j.response.send_modal(NumberModal(title,number,str(max(1,min(l['remaining'],p['wallet'] if source=='wallet' else available_bank if source=='bank' else p.get('market_hold',0))))))
            return open_modal
        if imprisoned(p) or can_trade(p):
            for source,title,balance in [('wallet','現金還款',p['wallet']),('bank','存款還款',available_bank),('hold','暫存款還款',p.get('market_hold',0))]:
                if balance:v.button(title,repayment(source,title),discord.ButtonStyle.primary)
    v.button('重新整理',loan_screen)
    await reply(i,'黑心銀行・貸款',d,v)

async def prison_screen(i,notice=''):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u];v=Menu(i.user.id)
    if imprisoned(p):
        l=p['loan'];d=f'**監獄服刑中**\n剩餘欠款：{debt(p):,} coin\n每輪12小時，自動還款20,000 coin。\n下輪完成：{ts(l["prison_due"])}\n預計還需 {math.ceil(debt(p)/C["loans"]["prison_pay"])} 輪（不含提前還款）。\n不用裝備、不扣耐久、無入場費、不會受困。\n每日獎勵優先還款，還清立即出獄。'
        if p['exp']:d+='\n入獄前的探索仍依原規則完成，可用 /探索 處理結算。'
        v.button('提前還款',loan_screen,discord.ButtonStyle.primary)
    else:d='你目前不在監獄。'+(f'\n尚有銀行欠款 {debt(p):,} coin。' if debt(p) else '')
    v.button('重新整理',prison_screen)
    await reply(i,'監獄礦區',(notice+'\n\n' if notice else '')+d,v)

async def rescue(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u];e=p['exp'];v=Menu(i.user.id);d='公開懸賞可在救援公會接單。'
    if e and e['status']=='trapped':
        eid=e['id'];d+='\n'+profile(p)
        if not e.get('rescue'):
            if not e['bounty']:
                async def bounty(j):
                    async def do(z,n):await mutate(z,'bounty',guarded(eid,lambda g,u:g.bounty(u,n)))
                    await j.response.send_modal(NumberModal('發布懸賞',do,str(e['rule']['min_bounty'])))
                v.button('發布懸賞',bounty)
            else:
                async def withdraw(j):await mutate(j,'withdraw',guarded(eid,lambda g,u:g.withdraw(u)))
                v.button('撤回懸賞',withdraw)
            async def official(j):await confirm(j,'草台班子救援',f'費用 {e["rule"]["official_fee"]:,} coin｜成功率75%','official',guarded(eid,lambda g,u:g.official(u)))
            v.button('官方救援',official)
    pending=[]
    for a,q in ps.items():
        x=q['exp']
        if a!=u and x and x['status']=='trapped' and x['bounty'] and not x.get('rescue'):pending.append((f'{x["rule"]["name"]}｜{x["bounty"]:,} coin',a,f'玩家 {a}｜{x["rule"]["rescue_minutes"]}分鐘'))
    async def accept(j,a):
        old=ps[a]['exp']
        def cb(g,u):exp_guard(g,a,old['id']);require(g.player(a)['exp']['bounty']==old['bounty'],'懸賞已更新。');return g.accept(u,a)
        await confirm(j,'確認接取救援',f'救援 <@{a}>｜懸賞 {old["bounty"]:,} coin','accept',cb)
    if pending:v.options(pending,accept,'選擇公開懸賞（前25筆）')
    for r in p['rescues']:
        if r['due']>__import__('time').time():d+='\n目前救援完成：'+ts(r['due'])
    v.button('重新整理',rescue);await reply(i,'誰來救一下',d,v)
class ListingModal(discord.ui.Modal):
    def __init__(self,k,isgear,cb):
        super().__init__(title='黑市上架',timeout=300);self.cb=cb;self.created_at=time.time()
        self.qty=discord.ui.TextInput(label='數量（裝備固定1）',default='1',max_length=7);self.price=discord.ui.TextInput(label='整筆商品總價（coin）',max_length=13);self.add_item(self.qty);self.add_item(self.price)
    async def on_submit(self,i):
        try:
            require(self.created_at>=i.client.reset_cutoffs.get((str(i.guild_id),str(i.user.id)),0),'遊戲進度已重置，請重新輸入指令。')
            n=int(self.qty.value);price=int(self.price.value);require(0<n<=1000000 and 0<price<=10**12,'請輸入有效的正整數。');await self.cb(i,n,price)
        except ValueError:await fail(i,RuleError('請輸入正整數。'))
        except Exception as e:await fail(i,e)

async def market(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u];v=Menu(i.user.id)
    def items(q):
        return [(gear_text(q,k),k,'獨立裝備') for k,g in q['gear'].items() if not g['relief'] and not locked(q,k) and ITEM[g['item']]['player_trade_allowed']]+[(f'{name(k)} ×{n:,}',k,'堆疊物品') for k,n in q['inv'].items() if ITEM[k]['enabled'] and ITEM[k]['player_trade_allowed']]
    async def list_item(j,k):
        g=p['gear'].get(k);item=g['item'] if g else k
        async def do(z,n,price):
            require(not g or n==1,'裝備每筆只能上架1件。');fee=(price*5+99)//100
            await confirm(z,'確認上架',f'{name(item)} ×{n:,}｜整筆 {price:,} coin\n成交手續費 {fee:,}，實收 {price-fee:,}。','market_list',lambda game,u:game.market_list(u,k,n,price))
        await j.response.send_modal(ListingModal(k,bool(g),do))
    async def listing(j):await paged(j,'選擇上架物品',items(p),list_item,'物品上架後暫存於黑市，成交才扣5%手續費。')
    async def browse(j):
        await defer(j);_,players,_=await run(j);rows=[(a,lid,x) for a,q in players.items() if a!=u for lid,x in q.get('market',{}).items()];rows.sort(key=lambda x:(x[2]['created'],x[1]),reverse=True);byid={lid:(a,x) for a,lid,x in rows}
        async def buy(z,lid):
            a,x=byid[lid];d=f'{name(x["item"])} ×{x["qty"]:,}\n賣家：<@{a}>\n總價 {x["price"]:,} coin'
            if x['gear']:d+=f'\n耐久 {x["gear"]["dur"]/7.2:.1f}%'+('\n'+affix_summary(x['gear']) if ITEM[x['item']]['type']=='工具' else '')
            await confirm(z,'確認購買',d,'market_buy',lambda g,u:g.market_buy(u,a,lid,x['price']))
        await paged(j,'黑市商品',[(f'{name(x["item"])} ×{x["qty"]:,}',lid,f'{x["price"]:,} coin｜'+(f'耐久 {x["gear"]["dur"]/7.2:.1f}%' if x['gear'] else f'賣家 {a}')) for a,lid,x in rows],buy,'選擇商品（整筆購買）。' if rows else '目前沒有其他玩家上架的商品。')
    async def mine(j):
        await defer(j);_,players,_=await run(j);ls=players[u].get('market',{})
        async def withdraw(z,lid):await confirm(z,'確認下架',f'{name(ls[lid]["item"])} ×{ls[lid]["qty"]:,} 將返還背包。','market_cancel',lambda g,u:g.market_cancel(u,lid))
        await paged(j,'我的上架',[(f'{name(x["item"])} ×{x["qty"]:,}',lid,f'{x["price"]:,} coin') for lid,x in ls.items()],withdraw,f'上架 {len(ls)}/20 筆；選擇商品可下架。')
    async def collect_hold(j):await mutate(j,'market_collect',lambda g,u:g.market_collect(u))
    v.button('瀏覽商品',browse);v.button('上架商品',listing,discord.ButtonStyle.primary);v.button('我的上架／下架',mine);v.button('領取暫存款項',collect_hold)
    await reply(i,'黑市',f'持有資金：{p["wallet"]:,} coin\n上架：{len(p.get("market",{}))}/20\n暫存款項：{p.get("market_hold",0):,} coin\n成交收5%手續費（進位至整數），商品不會自動過期。',v)

async def gift_screen(i,player):
    require(not player.bot and player.id!=i.user.id,'請選擇其他真人玩家。');await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u]
    opts=[('coin','coin','每日最多2500')]+[(gear_text(p,k),k,'獨立裝備') for k,g in p['gear'].items() if not g['relief'] and not locked(p,k) and ITEM[g['item']]['player_trade_allowed']]+[(f'{name(k)} ×{n:,}',k,'物品') for k,n in p['inv'].items() if ITEM[k]['enabled'] and ITEM[k]['player_trade_allowed']]
    async def pick(j,k):
        g=p['gear'].get(k);item=g['item'] if g else k
        async def do(z,n):await confirm(z,'確認贈送',f'贈送給 <@{player.id}>：'+('coin' if item=='coin' else name(item))+f' ×{n:,}，不可撤回。','gift',lambda g,u:g.gift(u,str(player.id),k,n))
        if g:await do(j,1)
        else:await j.response.send_modal(NumberModal('贈送數量',do))
    await paged(i,'贈送物品',opts,pick,f'贈送給 <@{player.id}>。每日最多5個物品單位（原料每5個算1單位），coin另計2500。')

async def ranking(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i)
    async def rank(j,k):
        rows=[]
        for a,p in ps.items():
            if k=='bad' and p['completed']<20:continue
            n={'wealth':net_wealth(p),'items':wealth(p)[1],'trap':p['trapped'],'rescue':p['rescued'],'bad':p['trapped']/max(1,p['completed']),'grudge':sum(p['collection'].get(x,0) for x in ('candlestick','statue','ababa','pendant'))}[k]
            rows.append((n,a,p))
        rows.sort(key=lambda x:(-x[0],x[1]));d='\n'.join(f'{idx}. '+('匿名玩家' if k in ('wealth','items') and p['hidden'] else f'<@{a}>')+'｜'+(f'{n:.1%}' if k=='bad' else f'{n:,}') for idx,(n,a,p) in enumerate(rows[:20],1))
        await reply(j,'排行榜',d or '尚無資料。')
    v=Menu(i.user.id);v.options([(n,k,'') for n,k in [('財富','wealth'),('物品價值','items'),('受困次數','trap'),('救援次數','rescue'),('最衰（至少20輪）','bad'),('怨念','grudge')]],rank)
    async def privacy(j):
        def toggle(g,u):p=g.player(u);p['hidden']=not p['hidden'];return '財富顯示已切換。'
        await mutate(j,'privacy',toggle)
    v.button('切換財富匿名',privacy);await reply(i,'排行榜','選擇榜單（前20名）。',v)
async def catalog(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u]
    async def item(j,k):
        a=ITEM[k];await reply(j,a['name'],item_display(k)+f'\nNPC收購價：{a["npc_sell_value"] if a["npc_sell_value"] is not None else "不可出售"}\n商店售價：{a["npc_buy_price"] or "不販售"}\n歷史取得：{p["collection"].get(k,0)}')
    await paged(i,'物品圖鑑',[(v['name'],k,v['rarity']) for k,v in ITEM.items() if v['enabled'] and (not v['hidden'] or p['collection'].get(k))],item)
async def collection_screen(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u];v=Menu(i.user.id)
    got=[k for k in CHESS if owned_piece(p,k)]
    if not got:
        await reply(i,'收藏','目前尚未發現特殊收藏。');return
    d=f'特殊收藏進度：{len(got)}/7\n'+'\n'.join('✅ '+name(k) for k in got)
    if len(got)<7:d+='\n'+'🔒 ？？？\n'*(7-len(got))
    if p['collection'].get(IMMORTAL):d+='\n已兌換槲寄生。'
    elif all(p['inv'].get(k,0)==1 for k in CHESS):
        async def exchange(j):await confirm(j,'確認兌換','消耗七色棋子各一顆，獲得槲寄生（僅限一次）。','exchange_chess',lambda g,u:g.exchange_chess(u))
        v.button('兌換槲寄生',exchange,discord.ButtonStyle.success)
        d+='\n已集齊，可兌換特殊收藏獎勵。'
    await reply(i,'收藏',d,v)
async def achievements(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);p=ps[u];v=Menu(i.user.id)
    async def select(j,k):
        await defer(j)
        try:
            def set_title(g,u):q=g.player(u);require(k in q['achievements'],'成就尚未解鎖。');q['selected']=k;return '稱號已更新。'
            _,_,_=await run(j,lambda g:set_title(g,str(j.user.id)),'title',True)
            # Roles use a reserved prefix to avoid altering unrelated server roles.
            msg='遊戲稱號已更新。';guild=j.guild;member=j.user;role_name='礦坑｜'+ACH[k]['name']
            try:
                async with j.client.role_lock:
                    _,players,settings=await run(j)
                    require(players[str(j.user.id)]['selected']==k,'稱號已變更，請重新選擇。')
                    mapping=settings.get('achievement_roles',{});rid=mapping.get(k)
                    role=guild.get_role(int(rid)) if rid else None
                    if role is not None and (role.permissions.value or role.managed):raise RuleError('成就身分組已有權限，不予授予。')
                    if role is None:
                        role=await guild.create_role(name=role_name,permissions=discord.Permissions.none(),reason='黑心礦坑成就')
                        def save_role(game):game.settings.setdefault('achievement_roles',{})[k]=str(role.id)
                        await run(j,save_role)
                    known=set(mapping.values())
                    old=[r for r in member.roles if str(r.id) in known and not r.managed and r!=role]
                    if old:await member.remove_roles(*old,reason='切換礦坑稱號')
                    await member.add_roles(role,reason='礦坑稱號');msg+=' Discord 身分組已更新。'
            except (discord.HTTPException,AttributeError,RuleError):msg+=' 身分組設定未成功，請檢查 Manage Roles 與順位。'
            await reply(j,'成就',msg)
        except Exception as e:await fail(j,e)
    earned=unlocked_achievements(p)
    v.options([(a['name'],k,'展示稱號') for k,a in earned.items()],select,'選擇已解鎖稱號')
    d='\n'.join('✅ '+a['name']+'｜'+a['condition'] for a in earned.values()) or '目前尚未解鎖任何成就。繼續探索，發現更多秘密吧！'
    await reply(i,f'我的成就｜已解鎖 {len(earned)} 項',d,v)
async def daily(i):await mutate(i,'daily',lambda g,u:g.daily(u))
COMMAND_GUIDE='\n'.join([
    '`/探索` 選擇礦區、查看進度或結算',
    '`/進度` 查詢探索、受困及救援的剩餘時間',
    '`/背包` 查看物品、裝備、修理及出售',
    '`/裝備工坊` 製作及卸下裝備',
    '`/鍍金` 選擇礦鎬、寶石與詞條',
    '`/商店` 購買道具',
    '`/銀行` 活存、定存及提款',
    '`/貸款` 銀行貸款及還款',
    '`/監獄` 查詢服刑及提前還款',
    '`/商人` 查看本輪遇到的特殊商人',
    '`/公會收購` 查看每日收購委託',
    '`/收藏` 查看特殊收藏',
    '`/救援` 查看及處理救援任務',
    '`/排行榜` 查看榜單及設定匿名',
    '`/圖鑑` 查看物品資料',
    '`/成就` 查看成就及選擇稱號',
    '`/每日獎勵` 領取每日獎勵',
    '`/玩家資料` 查看個人狀態',
    '`/黑市` 上架、購買、下架及領款',
    '`/贈送` 贈送物品或 coin',
    '`/play` 召喚新主選單及指令清單',
    '`/面板` 管理員發布分頻道或完整常駐遊戲入口',
])
async def player_profile(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);await reply(i,'玩家資料',profile(ps[u]))
async def play(i):
    await defer(i);_,u=ids(i);_,ps,_=await run(i);await reply(i,C['title'],profile(ps[u])+'\n\n**遊戲指令**\n'+COMMAND_GUIDE+'\n\n操作按鈕逾時後，可重新輸入對應指令。',home(i.user.id))
async def gift_picker(i):
    v=Menu(i.user.id)
    selector=discord.ui.UserSelect(placeholder='選擇要贈送的玩家',min_values=1,max_values=1)
    async def selected(j):
        await gift_screen(j,selector.values[0])
    selector.callback=selected;v.add_item(selector)
    await reply(i,'贈送','選擇其他真人玩家，再選擇物品或 coin。',v)

# Stable IDs for public entry points, registered on every restart by setup_hook.
# All callbacks open an owner-specific ephemeral response, never edit the public panel.
HOME_ACTIONS=(
    ('探索',explore,'mine'),('進度',lambda i:progress(i),'progress'),
    ('背包',bag,'bag'),('玩家資料',player_profile,'profile'),('每日獎勵',daily,'daily'),
    ('裝備工坊',workshop,'craft'),('鍍金',gild_screen,'gild'),('商店',shop,'shop'),('黑市',market,'market'),('贈送',gift_picker,'gift'),
    ('商人',merchant_screen,'merchant'),('公會收購',guild_purchase_screen,'guildbuy'),('銀行',bank_screen,'bank'),('貸款',loan_screen,'loan'),('監獄',prison_screen,'prison'),
    ('救援公會',rescue,'rescue'),('排行榜',ranking,'rank'),('圖鑑',catalog,'catalog'),('成就',achievements,'ach'),('收藏',collection_screen,'collection'),
)
# The same stable custom IDs are used on every channel panel. Registering the
# complete home view also restores all subset panels after a restart.
PANEL_GROUPS={
    'all':('完整遊戲大廳','所有遊戲功能的快捷入口。',()),
    'general':('玩家大廳','查看自己的資料、領獎及收藏。',('profile','bag','daily','rank','catalog','ach','collection')),
    'mining':('賺錢勿擾','開始探索、查看事件及領取收穫；完成通知仍發送到原本設定的礦坑頻道。',('mine','progress','merchant')),
    'rescue':('誰來救一下','發布懸賞、官方救援、接取其他玩家的救援及查看進度。',('rescue','progress')),
    'market':('黑市','瀏覽商品、上架、下架、領款及贈送。',('market','gift')),
    'workshop':('工坊','製作裝備、修理裝備及鍍金。',('craft','bag','gild')),
    'shop':('商店','購買物品、從背包出售及公會每日收購。',('shop','bag','guildbuy')),
    'bank':('黑心銀行','活存、定存、申請貸款及償還欠款。',('bank','loan')),
    'prison':('黑心監獄','查看服刑進度及提前還款。',('prison','loan','progress')),
}
PANEL_CHANNELS={'一般':'general','玩家大廳':'general','遊戲大廳':'all','賺錢勿擾':'mining','誰來救一下':'rescue','黑市':'market','工坊':'workshop','裝備工坊':'workshop','商店':'shop','銀行':'bank','黑心銀行':'bank','監獄':'prison','黑心監獄':'prison'}
PANEL_LABELS={('mining','mine'):'探索／領取收穫',('rescue','rescue'):'懸賞／救援公會',('workshop','bag'):'背包／修理',('shop','shop'):'購買物品',('shop','bag'):'背包／出售',('bank','bank'):'活存／定存',('bank','loan'):'貸款／還款',('prison','prison'):'服刑進度',('prison','loan'):'償還欠款'}
def panel_kind(channel_name,kind='auto'):
    return PANEL_CHANNELS.get(channel_name,'all') if kind=='auto' else kind

def home(owner=None,kind='all'):
    v=Menu(owner)
    actions={cid:(text,fn) for text,fn,cid in HOME_ACTIONS}
    for cid in (PANEL_GROUPS[kind][2] or tuple(actions)):
        text,fn=actions[cid]
        v.button(PANEL_LABELS.get((kind,cid),text),fn,discord.ButtonStyle.primary if cid=='mine' else discord.ButtonStyle.secondary,'heixin:v01:'+cid if not owner else None)
    return v

# DM interactions have no guild_id: bind each button to its original server, player,
# and exploration. DynamicItem registration restores buttons after a bot restart.
class CompletionButton(discord.ui.DynamicItem[discord.ui.Button],template=r'heixin:claim:v1:(?P<gid>[0-9]{1,20}):(?P<owner>[0-9]{1,20}):(?P<eid>[0-9a-f]{16}):(?P<action>claim|flee|fight|keep|gamble|inspect)'):
    labels={'claim':'領取探索所得','flee':'逃跑','fight':'迎戰','keep':'保留收穫','gamble':'賭十倍','inspect':'私下查看收穫及選擇'}
    def __init__(self,gid,owner,eid,action):
        self.gid=str(gid);self.owner=str(owner);self.eid=eid;self.action=action
        style=discord.ButtonStyle.success if action=='claim' else discord.ButtonStyle.danger if action in ('fight','gamble') else discord.ButtonStyle.secondary
        super().__init__(discord.ui.Button(label=self.labels[action],style=style,custom_id=f'heixin:claim:v1:{self.gid}:{self.owner}:{eid}:{action}'))
    @classmethod
    async def from_custom_id(cls,interaction,item,match):
        return cls(**match.groupdict())
    async def callback(self,i):
        if str(i.user.id)!=self.owner or (i.guild_id is not None and str(i.guild_id)!=self.gid):
            await i.response.send_message('這不是你的探索通知。',ephemeral=i.guild_id is not None);return
        if self.action=='inspect':
            if i.guild_id is None:
                await i.response.send_message('請回原本的伺服器，使用 `/商人` 或 `/探索` 查看本輪探索事件。');return
            try:
                await defer(i);await run(i,lambda g:exp_guard(g,self.owner,self.eid));await explore(i)
            except Exception as e:await fail(i,e)
            return
        try:
            await i.response.defer(thinking=i.guild_id is not None,ephemeral=i.guild_id is not None)
            # DB.run serializes concurrent claims in a guild and uses interaction IDs for retries.
            result,_,_=await i.client.db.run(self.gid,self.owner,str(i.id),'dm_'+self.action,lambda g:g.completion_action(self.owner,self.eid,self.action))
            i.client.generation+=1;i.client.next_scan=0
            view=None if self.action=='claim' else completion_view(self.gid,self.owner,self.eid,'ready',None)
            title='探索結算完成' if self.action=='claim' else '事件處理完成'
            if i.guild_id is not None:
                try:await i.message.edit(embed=embed('探索完成' if self.action=='claim' else '探索事件已處理','已領取探索所得。' if self.action=='claim' else '事件已處理，請領取。'),view=view)
                except discord.HTTPException:pass
                await i.followup.send(embed=embed(title,str(result)),ephemeral=True)
            else:await i.edit_original_response(content=None,embed=embed(title,str(result)),view=view)
        except Exception as e:
            if not isinstance(e,RuleError):log.error('探索領取失敗：%s',type(e).__name__)
            elif i.guild_id is not None:
                try:
                    _,players,_=await i.client.db.run(self.gid);current=players.get(self.owner,{}).get('exp')
                    if not current or current['id']!=self.eid:
                        await i.message.edit(embed=embed('探索通知','本輪已結束或已領取。'),view=None)
                    elif current['status']=='ready' and self.action!='claim':
                        await i.message.edit(embed=embed('探索完成','事件已處理，請領取。'),view=completion_view(self.gid,self.owner,self.eid,'ready',None))
                except Exception:pass
            text=str(e) if isinstance(e,RuleError) else '操作暫時失敗，請回遊戲面板確認是否已結算，再試一次。'
            if i.response.is_done():await i.followup.send(text,ephemeral=i.guild_id is not None)
            else:await i.response.send_message(text,ephemeral=i.guild_id is not None)

def completion_view(gid,owner,eid,status,event,public=False):
    v=discord.ui.View(timeout=None)
    actions=['claim'] if status=='ready' else ['flee','fight'] if event=='robbery' else ['inspect'] if public else ['keep','gamble']
    if status=='choice' and event=='merchant':actions=['inspect']
    for action in actions:
        item=CompletionButton(gid,owner,eid,action)
        if event=='merchant' and action=='inspect':item.item.label='查看特殊商人'
        v.add_item(item)
    return v

def completion_message(gid,owner,body,guild_name,public=False):
    d=json.loads(body);status=d['status'];event=d['event']
    text=f'伺服器：{guild_name}\n礦區：{d["mine"]}\n{d["text"]}'
    if status=='ready':text+='\n點擊下方按鈕，即可直接領取本次探索所得。'
    elif event=='robbery':text+='\n劫匪出現了！請選擇逃跑或迎戰。'
    elif event=='merchant':text+='\n遇到特殊商人！請查看商人優惠，或離開後領取收穫。'
    else:text+=('\n所有或是一無所有！點下方按鈕私下查看收穫，再決定是否賭十倍。' if public else '\n所有或是一無所有！\n本次收穫：\n'+d.get('preview','')+'\n請選擇保留或賭十倍。')
    return embed('探索完成！',text),completion_view(gid,owner,d['eid'],status,event,public)

async def progress(i):
    await defer(i)
    _,u=ids(i)
    # Render in the same transaction/time snapshot used by the normal deadline processing.
    text,_,_=await run(i,lambda g:progress_text(g.player(u),g.now))
    await reply(i,'目前進度',text,progress_view(i.guild_id,i.user.id,refresh=True))

class ProgressButton(discord.ui.DynamicItem[discord.ui.Button],template=r'heixin:progress:v1:(?P<gid>[0-9]{1,20}):(?P<owner>[0-9]{1,20}):(?P<mode>open|refresh)'):
    def __init__(self,gid,owner,mode='open'):
        self.gid=str(gid);self.owner=str(owner);self.mode=mode
        super().__init__(discord.ui.Button(label='重新整理' if mode=='refresh' else '查看剩餘時間',style=discord.ButtonStyle.secondary,custom_id=f'heixin:progress:v1:{self.gid}:{self.owner}:{mode}'))
    @classmethod
    async def from_custom_id(cls,interaction,item,match):return cls(**match.groupdict())
    async def callback(self,i):
        if str(i.user.id)!=self.owner or str(i.guild_id)!=self.gid:
            await i.response.send_message('請使用 `/進度` 查詢自己的狀態。',ephemeral=True);return
        try:
            if self.mode=='refresh' and i.message and i.message.flags.ephemeral:
                await i.response.defer(thinking=False)
                _,u=ids(i);text,_,_=await run(i,lambda g:progress_text(g.player(u),g.now))
                await i.edit_original_response(embed=embed('目前進度',text),view=progress_view(self.gid,self.owner,refresh=True))
            else:await progress(i)
        except Exception as e:await fail(i,e)

def progress_view(gid,owner,refresh=False):
    v=discord.ui.View(timeout=None);v.add_item(ProgressButton(gid,owner,'refresh' if refresh else 'open'));return v

class Bot(discord.Client):
    def __init__(self):
        super().__init__(intents=discord.Intents.default(),allowed_mentions=discord.AllowedMentions.none());self.tree=app_commands.CommandTree(self);self.db=DB(URL);self.next_scan=0;self.generation=0;self.role_lock=asyncio.Lock();self.reset_cutoffs={}
    async def setup_hook(self):
        await self.db.init();self.add_view(home());self.add_dynamic_items(CompletionButton,ProgressButton);self.tick.start()
        test=os.getenv('TEST_GUILD_ID')
        if test:
            g=discord.Object(id=int(test));self.tree.copy_global_to(guild=g);await self.tree.sync(guild=g)
    async def on_ready(self):
        log.info('黑心礦坑已上線；資料庫初始化成功。')
        if not getattr(self,'synced',False) and not os.getenv('TEST_GUILD_ID'):
            for guild in self.guilds:
                try:self.tree.copy_global_to(guild=guild);await self.tree.sync(guild=guild)
                except discord.HTTPException:log.warning('指令同步失敗 guild=%s',guild.id)
            self.synced=True
    async def on_guild_join(self,guild):
        self.tree.copy_global_to(guild=guild);await self.tree.sync(guild=guild)
    @tasks.loop(seconds=8)
    async def tick(self):
        if time.time()<self.next_scan:return
        generation=self.generation;deadline=float('inf')
        try:
            for gid in await self.db.guilds():
                _,ps,_=await self.db.run(gid)
                for p in ps.values():
                    e=p['exp']
                    if e and e['status']=='running':deadline=min(deadline,e['due'])
                    if e and e['status']=='trapped':deadline=min(deadline,e['rescue']['due'] if e.get('rescue') else e['escape'])
                    l=p.get('loan')
                    if l:deadline=min(deadline,l['prison_due'] if imprisoned(p) else l['due'])
                    for job in p['crafts']:deadline=min(deadline,job['due'])
            pending=await self.db.notices()
            if pending:deadline=min(deadline,time.time()+8)
            for i,gid,u,kind,body,settings,attempts in pending:
                try:
                    if kind in ('dm','claim_dm'):target=self.get_user(int(u)) or await self.fetch_user(int(u))
                    else:
                        channel=settings.get('market_channel' if kind=='market_announce' else 'mining' if kind in ('announce','claim_channel','trap_channel') else 'rescue');target=self.get_channel(int(channel)) if channel else None
                        if not target and channel:target=await self.fetch_channel(int(channel))
                        if not target:await self.db.mark(i,False);continue
                    if kind in ('claim_dm','claim_channel'):
                        guild=self.get_guild(int(gid));card,view=completion_message(gid,u,body,guild.name if guild else gid,kind=='claim_channel')
                        await target.send(content=f'<@{u}> 你的探索已完成！' if kind=='claim_channel' else None,embed=card,view=view,allowed_mentions=discord.AllowedMentions(users=True) if kind=='claim_channel' else discord.AllowedMentions.none())
                    elif kind=='trap_channel':await target.send(f'<@{u}> '+body,view=progress_view(gid,u),allowed_mentions=discord.AllowedMentions(users=True))
                    else:await target.send(body+('\n使用 `/救援` 查看懸賞。' if kind=='rescue' else ''),allowed_mentions=discord.AllowedMentions.none())
                    await self.db.mark(i,True)
                except discord.Forbidden:await self.db.mark(i,True)
                except discord.HTTPException:await self.db.mark(i,False)
            self.next_scan=deadline if self.generation==generation else 0
        except Exception as e:
            self.next_scan=0;log.warning('背景工作暫時失敗：%s',type(e).__name__)
    @tick.before_loop
    async def wait(self):await self.wait_until_ready()

bot=Bot()
@bot.tree.command(name='面板',description='管理員：依頻道或指定類型發布常駐遊戲按鈕')
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
@app_commands.rename(kind='類型')
@app_commands.describe(kind='預設自動依目前頻道名稱選擇，也可手動指定')
@app_commands.choices(kind=[app_commands.Choice(name='自動（依頻道名稱）',value='auto')]+[app_commands.Choice(name=title,value=k) for k,(title,_,_) in PANEL_GROUPS.items()])
async def panel_cmd(i:discord.Interaction,kind:str='auto'):
    try:
        require(i.user.guild_permissions.manage_guild,'需要管理伺服器權限。')
        require(isinstance(i.channel,discord.TextChannel),'請在伺服器文字頻道發布面板。')
        kind=panel_kind(i.channel.name,kind);require(kind in PANEL_GROUPS,'面板類型無效。')
        title,desc,_=PANEL_GROUPS[kind]
        await defer(i)
        message=await i.channel.send(embed=embed(C['title']+'｜'+title,desc+'\n\n直接點選下方功能，不必重複輸入指令。\n每位玩家的操作畫面只有自己看得到。\n機器人上線時可使用。'),view=home(kind=kind))
        await reply(i,'面板已發布',f'已發布「{title}」：[前往面板]({message.jump_url})\n請對公開面板按右鍵，選擇釘選訊息。舊面板可手動取消釘選或刪除。')
    except Exception as e:await fail(i,e)

@bot.tree.command(name='play',description='召喚黑心礦坑主選單及指令清單')
@app_commands.guild_only()
async def play_cmd(i:discord.Interaction):
    try:await play(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='探索',description='選擇礦區、查看探索進度或領取收穫')
@app_commands.guild_only()
async def slash_0(i:discord.Interaction):
    try:await explore(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='進度',description='查看自己的探索、受困及救援剩餘時間')
@app_commands.guild_only()
async def progress_cmd(i:discord.Interaction):
    try:await progress(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='背包',description='查看背包、裝備、修理及出售')
@app_commands.guild_only()
async def slash_1(i:discord.Interaction):
    try:await bag(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='裝備工坊',description='製作裝備及卸下裝備')
@app_commands.guild_only()
async def slash_2(i:discord.Interaction):
    try:await workshop(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='收藏',description='查看已發現的特殊收藏')
@app_commands.guild_only()
async def collection_cmd(i:discord.Interaction):
    try:await collection_screen(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='鍍金',description='消耗寶石及300 coin，為礦鎬抽取詞條')
@app_commands.guild_only()
async def gild_cmd(i:discord.Interaction):
    try:await gild_screen(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='商店',description='購買原料及道具')
@app_commands.guild_only()
async def slash_3(i:discord.Interaction):
    try:await shop(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='救援',description='查看懸賞、接取救援或請求救援')
@app_commands.guild_only()
async def slash_4(i:discord.Interaction):
    try:await rescue(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='排行榜',description='查看排行榜及匿名設定')
@app_commands.guild_only()
async def slash_5(i:discord.Interaction):
    try:await ranking(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='圖鑑',description='查詢物品資料')
@app_commands.guild_only()
async def slash_6(i:discord.Interaction):
    try:await catalog(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='成就',description='查看成就及展示稱號')
@app_commands.guild_only()
async def slash_7(i:discord.Interaction):
    try:await achievements(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='每日獎勵',description='領取每日獎勵')
@app_commands.guild_only()
async def slash_8(i:discord.Interaction):
    try:await daily(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='玩家資料',description='查看個人遊戲資料')
@app_commands.guild_only()
async def slash_9(i:discord.Interaction):
    try:await player_profile(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='黑市',description='瀏覽、上架、購買及下架玩家商品')
@app_commands.guild_only()
async def market_cmd(i:discord.Interaction):
    try:await market(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='贈送',description='直接贈送物品或 coin 給其他玩家')
@app_commands.guild_only()
async def gift_cmd(i:discord.Interaction,player:discord.Member):
    try:await gift_screen(i,player)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='銀行',description='查看銀行、活存、定存及提款')
@app_commands.guild_only()
async def bank_cmd(i:discord.Interaction):
    try:await bank_screen(i)
    except Exception as e:await fail(i,e)

@bot.tree.command(name='貸款',description='查看銀行貸款、還款期限及清償欠款')
@app_commands.guild_only()
async def loan_cmd(i:discord.Interaction):
    try:await loan_screen(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='監獄',description='查看監獄挖礦進度及提前還款')
@app_commands.guild_only()
async def prison_cmd(i:discord.Interaction):
    try:await prison_screen(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='測試監獄',description='僅管理員：給自己測試欠款並立即入獄，不發放借款金錢')
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def test_prison_cmd(i:discord.Interaction,coin:app_commands.Range[int,1000,110000]=30000):
    try:
        require(i.user.guild_permissions.administrator,'僅管理員可使用。')
        await mutate(i,'admin_test_prison',lambda g,u:g.test_prison(u,coin))
    except Exception as e:await fail(i,e)
@bot.tree.command(name='測試監獄結算',description='僅管理員：立即完成自己的一輪監獄挖礦')
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def test_prison_round_cmd(i:discord.Interaction):
    try:
        require(i.user.guild_permissions.administrator,'僅管理員可使用。')
        await mutate(i,'admin_test_prison_round',lambda g,u:g.test_prison_round(u))
    except Exception as e:await fail(i,e)
@bot.tree.command(name='商人',description='查看本輪探索遇見的特殊商人')
@app_commands.guild_only()
async def merchant_cmd(i:discord.Interaction):
    try:await merchant_screen(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='公會收購',description='查看每日高價收購及出售指定物品')
@app_commands.guild_only()
async def guild_purchase_cmd(i:discord.Interaction):
    try:await guild_purchase_screen(i)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='黑市設定',description='管理員：在指定頻道發布黑市入口')
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def market_setup(i:discord.Interaction,channel:discord.TextChannel):
    try:
        require(i.user.guild_permissions.manage_guild,'需要管理伺服器權限。');await defer(i)
        def bind(g):g.settings['market_channel']=str(channel.id);return '黑市頻道已設定。'
        await run(i,bind,'market_setup',True);await channel.send(embed=embed('黑市開張！','使用 `/黑市` 瀏覽、上架及購買商品。使用 `/贈送` 直接贈送物品。'));await reply(i,'設定完成','已發布黑市入口。')
    except Exception as e:await fail(i,e)
@bot.tree.command(name='測試',description='測試機器人及資料庫連線')
@app_commands.guild_only()
async def test_cmd(i:discord.Interaction):
    try:await defer(i);await run(i);await reply(i,'黑心礦坑','機器人正常運作｜Neon 資料庫正常')
    except Exception as e:await fail(i,e)
@bot.tree.command(name='測試受困',description='僅管理員：將自己的進行中探索立即轉為受困，供救援測試')
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def test_trap_cmd(i:discord.Interaction):
    try:
        require(i.user.guild_permissions.administrator,'僅伺服器管理員可使用測試指令。')
        await mutate(i,'admin_test_trap',lambda g,u:g.force_test_trap(u))
    except Exception as e:await fail(i,e)
@bot.tree.command(name='測試物資',description='僅管理員：給自己測試資金及一批可出售、可交易的物品')
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
@app_commands.describe(coin='增加的 coin，預設200,000；0表示不發金錢',items='是否同時領取測試物品，預設是')
async def test_supplies_cmd(i:discord.Interaction,coin:app_commands.Range[int,0,1000000]=200000,items:bool=True):
    try:
        require(i.user.guild_permissions.administrator,'僅伺服器管理員可使用測試指令。')
        await mutate(i,'admin_test_supplies',lambda g,u:g.test_supplies(u,coin,items))
    except Exception as e:await fail(i,e)
@bot.tree.command(name='重置進度',description='僅管理員：清除自己在本伺服器的遊戲進度，重新開始')
@app_commands.guild_only()
@app_commands.default_permissions(administrator=True)
async def reset_progress_cmd(i:discord.Interaction):
    try:
        require(i.user.guild_permissions.administrator,'僅伺服器管理員可重置自己的進度。')
        await defer(i);gid,u=ids(i);_,players,_=await run(i);revision=players[u].get('reset_revision')
        v=Menu(i.user.id);op='reset:'+uuid.uuid4().hex
        async def do_reset(j):
            await defer(j)
            try:
                require(j.user.guild_permissions.administrator,'僅伺服器管理員可重置自己的進度。')
                require(ids(j)==(gid,u),'只能重置自己的進度。')
                async with j.client.role_lock:
                    result,_,settings=await run(j,lambda g:g.reset_progress(u,revision),'admin_reset_progress',True,op)
                    j.client.reset_cutoffs[(gid,u)]=time.time()
                    # Remove only registered, non-privileged game achievement roles from this member.
                    role_note=''
                    try:
                        member=await j.guild.fetch_member(j.user.id)
                        known=set(settings.get('achievement_roles',{}).values())
                        roles=[r for r in member.roles if str(r.id) in known and not r.managed and not r.permissions.value]
                        if roles:await member.remove_roles(*roles,reason='黑心礦坑：本人重置遊戲進度')
                        if any(str(r.id) in known and (r.managed or r.permissions.value) for r in member.roles):role_note='\n部分稱號身分組有額外權限，未自動移除，請手動檢查。'
                    except (discord.HTTPException,AttributeError):role_note='\n遊戲進度已重置，但 Discord 稱號身分組未能確認移除，請檢查 Manage Roles 權限與順位。'
                v.stop()
                await reply(j,'重置完成',str(result)+role_note+'\n使用 `/探索` 開始新的遊戲。')
            except Exception as e:await fail(j,e)
        async def cancel(j):
            v.stop();await j.response.edit_message(embed=embed('已取消重置','遊戲資料未變動。'),view=None)
        v.button('確定重置我的進度',do_reset,discord.ButtonStyle.danger)
        v.button('取消',cancel)
        await reply(i,'確定重新開始？','此操作不可復原。將清空你的金錢、銀行存款、貸款及監獄紀錄、背包、裝備、上架商品、暫存款、探索及製作進度、成就、收藏及排行統計，恢復新手初始狀態。\n已完成的交易不會追回，其他玩家的存檔不會被重置。玩家救援進行中時無法重置。',v)
    except Exception as e:await fail(i,e)
@bot.tree.command(name='setup',description='管理員設定礦坑及救援頻道，發布指令說明')
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def setup_cmd(i:discord.Interaction,mining:discord.TextChannel,rescue_channel:discord.TextChannel):
    try:
        require(i.user.guild_permissions.manage_guild,'需要管理伺服器權限。');await defer(i)
        def bind(g):g.settings.update(mining=str(mining.id),rescue=str(rescue_channel.id));return '頻道已綁定。'
        await run(i,bind,'setup',True);await mining.send(embed=embed(C['title'],'歡迎來到黑心礦坑！今天也要努力發財。\n\n'+COMMAND_GUIDE));await rescue_channel.send(embed=embed('誰來救一下','使用 `/救援` 查看懸賞、發布及接取救援。'));await reply(i,'設定完成','已發布遊戲與救援指令說明。')
    except Exception as e:await fail(i,e)
@bot.tree.command(name='grant',description='管理員發放物品或 coin，保留操作紀錄')
@app_commands.guild_only()
@app_commands.default_permissions(manage_guild=True)
async def grant(i:discord.Interaction,player:discord.Member,item_id:str,amount:app_commands.Range[int,1,1000000]):
    try:
        require(i.user.guild_permissions.manage_guild,'需要管理伺服器權限。');require(not player.bot,'不可發給機器人。')
        def award(g,u):
            q=g.player(str(player.id));require(item_id=='coin' or (item_id in ITEM and ITEM[item_id]['enabled']),'物品 ID 無效或未開放。')
            if item_id=='coin':q['wallet']+=amount
            else:require(ITEM[item_id]['stackable'] or amount<=100,'最多100件裝備。');add(q,item_id,amount)
            return f'已發放 {item_id} ×{amount} 給 {player.id}'
        await mutate(i,'grant',award)
    except Exception as e:await fail(i,e)
@grant.autocomplete('item_id')
async def grant_autocomplete(i,current):
    opts=[('coin','coin')]+[(v['name'],k) for k,v in ITEM.items() if v['enabled'] and k!=IMMORTAL]
    return [app_commands.Choice(name=n+'｜'+k,value=k) for n,k in opts if current.lower() in (n+k).lower()][:25]
@bot.tree.error
async def app_error(i,error):await fail(i,getattr(error,'original',error))
if __name__=='__main__':
    if not TOKEN or not URL:raise SystemExit('請先填寫 .env 的 DISCORD_TOKEN 和 DATABASE_URL。')
    bot.run(TOKEN,log_handler=None)
