"""Pure game rules. All mutations run inside a database transaction."""
import json, math, random, time, uuid, hashlib
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from collections import Counter

C = json.loads(Path(__file__).with_name('game_config.json').read_text(encoding='utf-8'))
ITEM = {i['id']: i for i in C['items']}
MINE = {m['id']: m for m in C['mines']}
ACH = {a['id']: a for a in C['achievements']}
MYTH = {'necklace','gold_cup','core'}
CHESS = tuple(C['chess']['pieces'])
IMMORTAL = 'mistletoe'

def owned_piece(p,k):
    return bool(p['collection'].get(k) or p['inv'].get(k))

def roll_chess(p,mid):
    missing=[k for k in CHESS if not owned_piece(p,k)]
    if missing and chance(C['chess']['drop_bp_by_mine'][str(mid)]):
        return random.choice(missing)
    return None
# Legacy mythic affixes retain their rank and magnitude, with a fixed safe target.
LEGACY_DROP_TARGET = {'necklace':'pendant','core':'statue','gold_cup':'candlestick'}

def normalize_affix(a):
    if a and a.get('kind')=='drop' and a.get('target') in LEGACY_DROP_TARGET:
        return {**a,'target':LEGACY_DROP_TARGET[a['target']]}
    return a
# Admin-only testing bundle; normal inventory, not special non-saleable items.
TEST_SUPPLIES = {
    **dict.fromkeys(('soil','iron','silver','gold','gem_common','fire_seed','powder'),20),
    **dict.fromkeys(('gem_good','gem_rare','gem_epic','gem_legend'),3),
    **dict.fromkeys(('candlestick','statue','ababa','pendant','rescue_candle','rescue_rabbit','rescue_camera'),2),
    **dict.fromkeys(('ancient_coin','champagne','card','greens','coffee','orange'),3),
    **dict.fromkeys(('soil_pick','iron_pick','silver_pick','gold_pick','lantern','bomb','phone','lantern_blueprint','bomb_blueprint'),1),
}
class RuleError(Exception): pass

def require(ok, message):
    if not ok: raise RuleError(message)
def uid(): return uuid.uuid4().hex[:16]
def name(k): return ITEM[k]['name']
def value(bag): return sum((ITEM[k]['npc_sell_value'] or 0)*v for k,v in bag.items())
def show(bag): return '\n'.join(f'{name(k)} × {v:,}' for k,v in bag.items() if v) or '沒有物品'
def weighted(w):
    keys = [k for k,v in w.items() if v>0]
    return random.choices(keys, [w[k] for k in keys])[0]
def chance(bp): return random.randrange(10000)<bp
def level(xp): return (1+math.isqrt(1+8*xp//100))//2

def remaining_text(due, now):
    seconds=max(0,math.ceil(due-now))
    hours,seconds=divmod(seconds,3600)
    minutes,seconds=divmod(seconds,60)
    return (f'{hours}小時 ' if hours else '')+(f'{minutes}分 ' if hours or minutes else '')+f'{seconds}秒'

def progress_text(p, now):
    """Read-only view of current state after normal due transitions; never exposes loot."""
    def deadline(label,due):
        return f'{label}：**{remaining_text(due,now)}**\n預定時間：<t:{int(due)}:F>（<t:{int(due)}:R>）'
    e=p.get('exp'); lines=[]
    if imprisoned(p):
        lines.extend(['**監獄服刑中**',f'剩餘欠款：{debt(p):,} coin',deadline('距離下輪還款',p['loan']['prison_due']),'使用 `/監獄` 查看或提前還款。'])
    elif debt(p):lines.extend([f'銀行欠款：{debt(p):,} coin',deadline('距離還款期限',p['loan']['due'])])
    if not e:
        lines.append('沒有一般探索。' if imprisoned(p) else '目前沒有進行中的探索。使用 `/探索` 開始。')
    else:
        lines.append('礦區：'+e['rule']['name'])
        state=e['status']
        if state=='running':
            lines.extend(['狀態：探索中',deadline('剩餘探索時間',e['due'])])
        elif state=='trapped':
            lines.append('狀態：受困')
            r=e.get('rescue')
            if r:
                lines.extend(['救援方式：'+('草台班子官方救援' if r['user'] is None else '玩家救援'),deadline('剩餘救援時間',r['due'])])
                if r['due']>e['escape']:lines.append('救援已接取，會等救援結束才處理自行脫困。')
            else:
                lines.append(deadline('距離自行脫困',e['escape']))
                if e.get('bounty'):lines.append(f'等待玩家接單｜懸賞 {e["bounty"]:,} coin')
                lines.append('自行脫困會失去本輪收穫。使用 `/救援` 查看救援選項。')
        elif state=='ready':lines.append('狀態：已完成，待領取。使用 `/探索` 或完成通知領取。')
        elif state=='choice':lines.append('狀態：已完成，等待處理事件。使用 `/探索` 查看選項。')
    for r in p.get('rescues',[]):
        if r['due']>now:
            lines.extend(['\n**正在救援其他玩家**',deadline('剩餘救援時間',r['due'])])
    lines.append('\n剩餘時間為查詢當下的數值，可按重新整理；Discord 相對時間會自動更新。')
    return '\n'.join(lines)

def new_player():
    p = dict(wallet=C['initial']['coin'], xp=0, max_mine=1, inv={}, gear={}, tool=None, accessory=None, consumable=None, exp=None, rescues=[], crafts=[], blueprints=[], daily=None, collection={}, achievements=[], selected=None, hidden=False, completed=0, trapped=0, streak=0, rescued=0)
    for _ in range(C['initial']['soil_pick']):
        eid=gear_add(p,'soil_pick'); p['tool']=p['tool'] or eid
    return p

def gear_add(p,k,relief=False):
    eid=uid(); p['gear'][eid]={'item':k,'dur':720,'relief':relief}; collect(p,k,1); return eid

def collect(p,k,n): p['collection'][k]=p['collection'].get(k,0)+n

def add(p,k,n):
    if k in CHESS:
        require(n==1 and not owned_piece(p,k),'棋子每色只能取得一次。')
        p['inv'][k]=1;collect(p,k,1);unlock(p,'first_chess');unlock(p,k);return
    require(k!=IMMORTAL,'槲寄生須透過集齊棋子兌換。')
    if ITEM[k]['stackable']:
        p['inv'][k]=p['inv'].get(k,0)+n; collect(p,k,n)
    else:
        for _ in range(n): gear_add(p,k)

def take(p,k,n):
    require(n>0 and p['inv'].get(k,0)>=n,'物品不足。')
    p['inv'][k]-=n
    if not p['inv'][k]: del p['inv'][k]
    if p['consumable']==k and k not in p['inv']: p['consumable']=None

def debit(p,n):
    require(n>=0 and p['wallet']>=n,'coin 不足。'); p['wallet']-=n

def unlock(p,k):
    if k not in p['achievements']: p['achievements'].append(k)
def unlocked_achievements(p):
    """Only reveal achievements earned by this player, in acquisition order."""
    return {k:ACH[k] for k in p['achievements'] if k in ACH}

def locked(p,eid): return bool(p['exp'] and eid in p['exp']['gear'])
def remove_gear(p,eid):
    if p['gear'].get(eid,{}).get('item')==IMMORTAL:return
    p['gear'].pop(eid,None)
    for slot in ('tool','accessory'):
        if p[slot]==eid:p[slot]=None

def repair_price(g):
    if g['item']==IMMORTAL:return 0
    full=C['phone_full_repair_cost'] if g['item']=='phone' else C['recipes'][g['item']]['full_repair_cost']
    return math.ceil(full*(720-g['dur'])/720)

def imprisoned(p):return bool((p.get('loan') or {}).get('prison_due') is not None)
def debt(p):return (p.get('loan') or {}).get('remaining',0)
def free_player(p):require(not imprisoned(p),'監獄服刑期間不可進行此操作，請使用 /監獄。')

def can_trade(p):
    if imprisoned(p):return False
    e=p['exp']
    return not(e and e['status']=='trapped') or any(p['gear'].get(k,{}).get('item')=='phone' for k in e['gear'])

def bank_total(p):
    return sum(lot['amount'] for lot in p.get('bank',[]))

def bank_accrue(p, now):
    """Whole weeks per deposit, exact integer compounding; no credit before a full week."""
    week=C['bank']['week_seconds']
    for lot in p.get('bank',[]):
        count=max(0,int((now-lot['credited_at'])//week))
        rate=C['bank'][lot['kind']+'_bp']
        for _ in range(count):
            interest=lot['amount']*rate//10000
            if not interest:break  # With no growth all subsequent weeks earn zero too.
            lot['amount']+=interest
        lot['credited_at']+=count*week

def bank_summary(p, now):
    lots=p.get('bank',[]);week=C['bank']['week_seconds']
    demand=sum(x['amount'] for x in lots if x['kind']=='demand')
    mature=sum(x['amount'] for x in lots if x['kind']=='term' and now>=x['opened']+week)
    locked_lots=[x for x in lots if x['kind']=='term' and now<x['opened']+week]
    locked=sum(x['amount'] for x in locked_lots)
    return dict(demand=demand,term=mature+locked,mature=mature,locked=locked,
                next_maturity=min((x['opened']+week for x in locked_lots),default=None),
                next_demand=min((x['credited_at']+week for x in lots if x['kind']=='demand'),default=None),
                next_term=min((x['credited_at']+week for x in lots if x['kind']=='term'),default=None),
                emergency=bool(locked and wealth(p)[0]-locked<C['bank']['emergency_available_assets_lt']))

def wealth(p):
    bag=value(p['inv'])+sum(ITEM[g['item']]['npc_sell_value'] or 0 for g in p['gear'].values() if not g['relief'])
    for x in p.get('market',{}).values():bag+=(ITEM[x['item']]['npc_sell_value'] or 0)*x['qty']
    escrow=(p['exp'] or {}).get('bounty',0)+p.get('market_hold',0)
    return p['wallet']+escrow+bag+bank_total(p),bag

def net_wealth(p):return wealth(p)[0]-debt(p)

def trap_bp(m,a,c,delta=0):
    if m['id']==1:return 0
    bp=m['trap_bp']+(C['effects']['coffee_trap_delta_bp'] if c=='coffee' else delta if c=='ancient_coin' else 0)
    if a=='lantern':bp=round(bp*C['effects']['lantern_trap_multiplier'])
    return max(0,min(10000,bp))

def affix_text(a):
    if not a:return '未鍍金'
    a=normalize_affix(a)
    rank=C['gilding']['ranks'][a['rank']]
    if a['kind']=='none':return '無效果'
    target='寶石（所有品質）' if a.get('target')=='gem_common' else name(a['target']) if a.get('target') else ''
    return f'{rank}｜'+(f'探索時間縮短 {a["percent"]}%' if a['kind']=='speed' else f'{target}掉落權重 +{a["percent"]}%')

def affixes(g):return [normalize_affix(a) for a in (list((g or {}).get('affixes',[]))+[None,None])[:2]]
def affix_summary(g):return '\n'.join(f'詞條{i+1}：{affix_text(a)}' for i,a in enumerate(affixes(g)))
def exploration_duration(m,cons,g=None):
    speed=sum(a['percent'] for a in affixes(g) if a and a['kind']=='speed')
    return math.ceil(m['duration_minutes']*60*(100-speed)/100*(C['effects']['champagne_duration_multiplier'] if cons=='champagne' else 1))
def boosted_weights(weights,attrs):
    attrs=[normalize_affix(a) for a in attrs]
    return {k:v*(100+sum(a['percent'] for a in attrs if a and a['kind']=='drop' and a['target']==k and k not in MYTH)) for k,v in weights.items()}

def treasure_group(weights,attrs,n):
    """Preserve the entire baseline mythic outcome distribution, including
    two distinct draws. Roll baseline slots first; only replace ordinary slots
    using boosted ordinary weights. No mythic odds change via normalization."""
    base=weights.copy(); picks=[]
    for _ in range(n):
        k=weighted(base);picks.append(k);base[k]=0
    boosted=boosted_weights(weights,attrs)
    if not any(boosted[k]!=v*100 for k,v in weights.items() if k not in MYTH):
        return picks
    ordinary={k:v for k,v in boosted.items() if k not in MYTH}
    for i,k in enumerate(picks):
        if k not in MYTH:
            k=weighted(ordinary);picks[i]=k;ordinary[k]=0
    return picks
def roll_affix(gem):
    r=weighted(dict(enumerate(C['gilding']['rank_weights'][gem])))
    if r==0:return {'rank':0,'kind':'none','percent':0}
    if chance(5000):return {'rank':r,'kind':'speed','percent':C['gilding']['speed_percent'][r]}
    return {'rank':r,'kind':'drop','target':random.choice([k for k in C['gilding']['targets'] if k not in MYTH]),'percent':C['gilding']['drop_percent'][r]}

def roll_loot(m,tool,accessory,cons,attrs=()):
    loot=Counter(); material=boosted_weights(m['material_weights'],attrs); treasure=m['treasure_weights_bp']; pool=material.copy(); t=C['tool_rules'][tool]
    for _ in range(t['material_draws']+(C['effects']['bomb_extra_material_draws'] if accessory=='bomb' else 0)):
        if not any(pool.values()):pool=material.copy()
        k=weighted(pool); pool[k]=0; n=random.randint(*m['material_quantity'][k])
        if k=='gem_common':
            for _ in range(n):loot[weighted(C['gilding']['gem_weights'])]+=1
        else:loot[k]+=n
    if m['treasure_multiplier']:
        n=random.choices(range(3),t['treasure_count_weights'])[0]
        for _ in range(m['treasure_multiplier']):
            for k in treasure_group(treasure,attrs,n):loot[k]+=1
        if accessory=='bomb' and chance(C['effects']['bomb_extra_treasure_bp']): loot[treasure_group(treasure,attrs,1)[0]]+=1
    if chance(m['consumable_bp']):loot[weighted(C['consumable_weights'])]+=1
    if chance(C['chess']['mistletoe_book_bp'] if accessory==IMMORTAL else m['secret_book_bp']):loot['secret_book']+=1
    if cons=='card':
        outcome=weighted(C['effects']['card_outcome_bp'])
        if outcome=='extra_treasure' and m['treasure_multiplier']:loot[treasure_group(treasure,attrs,1)[0]]+=1
        elif outcome=='material_triple':
            for k in loot:
                if ITEM[k]['type']=='原料':loot[k]*=3
    return dict(loot)

def merchant_offers():
    cfg=C['merchant'];offers={}
    for mode,stock,slots,bp,field in [('buy',cfg['buy_stock'],cfg['buy_slots'],cfg['buy_discount_bp'],'npc_buy_price'),('sell',cfg['sell_stock'],cfg['sell_slots'],cfg['sell_premium_bp'],'npc_sell_value')]:
        offers[mode]={k:{'price':max(1,ITEM[k][field]*bp//10000),'left':stock[k]} for k in random.sample(list(stock),slots)}
    return offers

def guild_day(now):
    return datetime.fromtimestamp(now,ZoneInfo(C['timezone'])).date().isoformat()

def guild_offers(day,seed):
    cfg=C['guild_purchase'];stock=cfg['stock']
    rng=random.Random(hashlib.sha256((seed+':'+day).encode()).hexdigest())
    return {k:{'price':max(1,ITEM[k]['npc_sell_value']*cfg['premium_bp']//10000),'limit':stock[k]} for k in rng.sample(list(stock),cfg['slots'])}

def item_display(k):
    # Sources and internal balance notes are never included in player-facing text.
    a=ITEM[k];return '\n'.join(x for x in (a['rarity']+'｜'+a['type'],a['description'],a.get('effect','')) if x)

class Game:
    def __init__(self,players, settings=None, now=None):
        self.players=players; self.settings=settings if settings is not None else {}; self.now=time.time() if now is None else now; self.notices=[]
    def player(self,u):
        if u not in self.players:self.players[u]=new_player()
        return self.players[u]
    def borrow(self,u,n,revision=None):
        p=self.player(u);require(p.get('reset_revision')==revision,'遊戲進度已重置，請重新開啟銀行。')
        require(can_trade(p),'目前不可借款。');require(not debt(p),'請先清償現有貸款。')
        cfg=C['loans'];require(type(n) is int and cfg['minimum']<=n<=cfg['maximum'],'貸款金額須為1,000至100,000 coin。')
        fee=(n*cfg['fee_bp']+9999)//10000
        p['loan']=dict(id=uid(),principal=n,remaining=n+fee,due=self.now+cfg['term_seconds'],prison_due=None)
        p['wallet']+=n
        return f'已借入 {n:,} coin；7天內應還 {n+fee:,} coin（含利息 {fee:,}）。'
    def reduce_debt(self,u,p,n,reason):
        l=p['loan'];paid=min(n,l['remaining']);l['remaining']-=paid
        if not l['remaining']:
            was_prison=imprisoned(p);p.pop('loan');self.note(u,'欠款已全數清償！'+('你已出獄。' if was_prison else ''))
        return paid
    def repay(self,u,token,n,source='wallet'):
        p=self.player(u);l=p.get('loan');require(l and l['id']==token,'貸款已變更或清償。')
        require(type(n) is int and 0<n<=l['remaining'],'請輸入不超過剩餘欠款的正整數。')
        require(imprisoned(p) or can_trade(p),'受困期間無法還款，除非本輪裝備手機。')
        if source=='wallet':debit(p,n)
        elif source=='bank':
            bank_accrue(p,self.now)
            eligible=[x for x in p.get('bank',[]) if imprisoned(p) or x['kind']=='demand' or self.now>=x['opened']+C['bank']['week_seconds']]
            require(sum(x['amount'] for x in eligible)>=n,'可用銀行存款不足，未到期定存僅入獄後可用於還款。')
            left=n
            for lot in sorted(eligible,key=lambda x:(x['kind']!='demand',x['opened'])):
                v=min(left,lot['amount']);lot['amount']-=v;left-=v
                if not left:break
            p['bank']=[x for x in p['bank'] if x['amount']>0]
        elif source=='hold':
            require(p.get('market_hold',0)>=n,'黑市暫存款不足。');p['market_hold']-=n
        else:raise RuleError('無效還款方式。')
        self.reduce_debt(u,p,n,'manual')
        return f'已還款 {n:,} coin，剩餘欠款 {debt(p):,} coin。'
    def enter_prison(self,u,p,at):
        l=p['loan'];l['prison_due']=at+C['loans']['prison_seconds'];unlock(p,'prison')
        self.note(u,f'銀行貸款逾期！已進入監獄，剩餘欠款 {debt(p):,} coin。使用 /監獄 查詢或還款。')
    def prison_round(self,u,p,at):
        pay=C['loans']['prison_pay'];paid=self.reduce_debt(u,p,pay,'prison');p['wallet']+=pay-paid
        if debt(p):
            p['loan']['prison_due']=at+C['loans']['prison_seconds']
            self.note(u,f'監獄挖礦完成，自動還款 {paid:,} coin，剩餘 {debt(p):,} coin。')
        else:self.note(u,f'監獄挖礦完成，還款 {paid:,} coin，剩餘工資 {pay-paid:,} coin 已入帳。')
    def test_prison(self,u,n=30000):
        p=self.player(u);require(not debt(p),'已有貸款，請先還清。')
        require(type(n) is int and 1000<=n<=110000,'測試欠款須為1,000至110,000 coin。')
        p['loan']=dict(id=uid(),principal=0,remaining=n,due=self.now,prison_due=None)
        self.enter_prison(u,p,self.now);return '【管理員測試】已進入監獄，沒有發放貸款金錢。使用 /監獄 查看。'
    def test_prison_round(self,u):
        p=self.player(u);require(imprisoned(p),'目前不在監獄。');self.prison_round(u,p,self.now);return f'【管理員測試】已完成一輪監獄挖礦，剩餘欠款 {debt(p):,} coin。'
    def bank_deposit(self,u,kind,n,revision=None):
        p=self.player(u);require(p.get('reset_revision')==revision,'遊戲進度已重置，請重新開啟銀行。')
        require(kind in ('demand','term') and type(n) is int and n>0,'請輸入正整數存款金額。')
        require(can_trade(p),'受困期間無法操作銀行，除非本輪裝備手機。')
        require(p['wallet']>=n,'coin 不足。')
        bank_accrue(p,self.now);debit(p,n)
        at=self.now;lots=p.setdefault('bank',[])
        lots.append(dict(kind=kind,amount=n,opened=at,credited_at=at))
        return f'已存入 {n:,} coin（'+('活存' if kind=='demand' else '定存')+'）。'
    def bank_withdraw(self,u,kind,n,revision=None):
        p=self.player(u);require(p.get('reset_revision')==revision,'遊戲進度已重置，請重新開啟銀行。')
        require(kind in ('demand','term','emergency') and type(n) is int and n>0,'請輸入正整數提款金額。')
        require(can_trade(p),'受困期間無法操作銀行，除非本輪裝備手機。')
        bank_accrue(p,self.now);b=bank_summary(p,self.now);week=C['bank']['week_seconds']
        if kind=='emergency':require(b['emergency'],'未達緊急解約條件，請先使用可動用資產。')
        eligible=[x for x in p.get('bank',[]) if (x['kind']=='demand' if kind=='demand' else x['kind']=='term' and ((self.now>=x['opened']+week) if kind=='term' else (self.now<x['opened']+week)))]
        require(sum(x['amount'] for x in eligible)>=n,'可提領金額不足，未滿7天的定存不能一般提款。')
        left=n
        for lot in sorted(eligible,key=lambda x:x['opened']):
            take_n=min(left,lot['amount']);lot['amount']-=take_n;left-=take_n
            if not left:break
        p['bank']=[x for x in p['bank'] if x['amount']>0];p['wallet']+=n
        return f'已提領 {n:,} coin'+('（緊急解約，未滿週不計息）。' if kind=='emergency' else '。')
    def test_supplies(self,u,coin=200000,items=True):
        require(type(coin) is int and 0<=coin<=1000000,'測試金額須為0至1,000,000 coin。')
        require(type(items) is bool and (coin>0 or items),'請至少選擇一種測試物資。')
        bundle={k:n for k,n in TEST_SUPPLIES.items() if ITEM[k]['enabled']} if items else {}
        p=self.player(u);p['wallet']+=coin
        for k,n in bundle.items():add(p,k,n)
        return (f'管理員測試物資已發放\n測試資金：+{coin:,} coin\n目前持有：{p["wallet"]:,} coin\n'
                +('\n'+show(bundle)+'\n' if bundle else '')
                +'這些是真實遊戲資產，會影響財富及收藏紀錄。可使用 /背包 出售，或 /黑市 上架。')
    def gild_roll(self,u,eid,slot,gem):
        p=self.player(u);free_player(p);g=p['gear'].get(eid)
        require(g and ITEM[g['item']]['type']=='工具' and not locked(p,eid),'只能鍍金未鎖定的礦鎬。')
        require(type(slot) is int and slot in (0,1),'無效詞條欄位。')
        require(not p.get('gild_pending'),'請先處理上一次鍍金結果。')
        require(gem in C['gilding']['gem_weights'] and p['inv'].get(gem,0)>0,'寶石不足。')
        require(p['wallet']>=C['gilding']['fee'],'coin 不足。')
        old=affixes(g);require(slot==0 or old[0] is not None,'請先鍍金第一個欄位。')
        debit(p,C['gilding']['fee']);take(p,gem,1)
        p['gild_pending']={'id':uid(),'gear':eid,'slot':slot,'old':old[slot],'new':roll_affix(gem),'gem':gem}
        return '已抽出新詞條，請確認保留或替換。'
    def gild_resolve(self,u,token,accept):
        p=self.player(u);r=p.get('gild_pending');require(r and r['id']==token,'此鍍金結果已處理或不再有效。')
        if accept:
            free_player(p)
            g=p['gear'].get(r['gear']);require(g and not locked(p,r['gear']),'礦鎬已不在背包或正在探索，請稍後再試或放棄。')
            old=affixes(g);require(old[r['slot']]==normalize_affix(r['old']),'原詞條已變動，請放棄此次結果。')
            old[r['slot']]=normalize_affix(r['new']);g['affixes']=old
        p.pop('gild_pending')
        return ('已套用：'+affix_text(r['new']) if accept else '已保留原本詞條。')+' 本次寶石及費用不退還。'
    def gild_retry(self,u,token):
        """Discard pending roll and immediately roll again with the same inputs.
        Validate before discarding so an unaffordable retry leaves the choice intact.
        """
        p=self.player(u);free_player(p);r=p.get('gild_pending')
        require(r and r['id']==token,'此鍍金結果已處理或不再有效。')
        gem=r.get('gem');g=p['gear'].get(r['gear'])
        require(gem in C['gilding']['gem_weights'],'舊版鍍金結果，請先保留或套用，再選擇寶石。')
        require(g and ITEM[g['item']]['type']=='工具' and not locked(p,r['gear']),'礦鎬已不在背包或正在探索。')
        old=affixes(g);require(old[r['slot']]==normalize_affix(r['old']) and (r['slot']==0 or old[0] is not None),'原詞條已變動，請放棄此次結果。')
        require(p['inv'].get(gem,0)>0,'寶石不足，請先處理目前結果。')
        require(p['wallet']>=C['gilding']['fee'],'coin 不足，請先處理目前結果。')
        self.gild_resolve(u,token,False)
        return self.gild_roll(u,r['gear'],r['slot'],gem)
    def reset_progress(self,u,expected_revision=None):
        p=self.player(u)
        require(p.get('reset_revision')==expected_revision,'這是舊的重置確認，請重新輸入 /重置進度。')
        # A player rescue is a shared obligation; do not wipe either participant.
        for victim,q in self.players.items():
            e=q.get('exp') or {};r=e.get('rescue') or {}
            if e.get('status')=='trapped' and r.get('user') is not None:
                require(victim!=u and r['user']!=u,'你有尚未完成的玩家救援，請等救援結束後再重置。')
        fresh=new_player();fresh['reset_revision']=uid()
        self.players[u]=fresh
        self.notices=[n for n in self.notices if n[0]!=u]
        return '遊戲進度已重置！初始 10,000 coin、3 把土製礦鎬、Lv. 1、新手礦區。'
    def note(self,u,text,kind='dm'):self.notices.append((u,kind,text))
    def completion_notice(self,u,e,text):
        # Keep the exact exploration ID in the durable outbox, not the latest player state.
        body=dict(eid=e['id'],mine=e['rule']['name'],status=e['status'],event=e['event'],text=text)
        if e['status']=='choice' and e['event']=='all_or_nothing':body['preview']=show(e['loot'])
        self.note(u,json.dumps(body,ensure_ascii=False),'claim_dm')
        self.note(u,json.dumps(body,ensure_ascii=False),'claim_channel')
    def completion_action(self,u,eid,action):
        p=self.players.get(u);e=p.get('exp') if p else None
        require(e and e['id']==eid,'這輪探索已結算或不再有效，請使用遊戲面板查看最新進度。')
        if action=='claim':return self.claim(u)
        require(action in ('flee','fight','keep','gamble'),'無效選項。')
        return self.choose(u,action)
    def announce(self,u,loot):
        if any(k in MYTH for k in loot):self.note(u,f'🎉 <@{u}> 獲得神話寶物！\n'+show({k:v for k,v in loot.items() if k in MYTH}),'announce')
    def advance(self):
        for p in self.players.values():bank_accrue(p,self.now)
        # Replay due transitions by their actual timestamps, not poll time.
        while True:
            jobs=[]
            for u,p in self.players.items():
                e=p['exp']
                if e:
                    if e['status']=='running':jobs.append((e['due'],2,u,'mine',None))
                    elif e['status']=='trapped':
                        r=e.get('rescue'); jobs.append((r['due'],0,u,'rescue',None) if r else (e['escape'],1,u,'escape',None))
                l=p.get('loan')
                if l:jobs.append((l['prison_due'] if imprisoned(p) else l['due'],4,u,'prison_round' if imprisoned(p) else 'loan_due',None))
                for j in p['crafts']:jobs.append((j['due'],3,u,'craft',j['id']))
            if not jobs:break
            at,_,u,kind,jid=min(jobs)
            if at>self.now:break
            p=self.players[u]; e=p['exp']
            if kind=='craft':
                j=next(j for j in p['crafts'] if j['id']==jid); gear_add(p,j['item']);p['crafts'].remove(j);self.note(u,f'製作完成：{name(j["item"])}')
            elif kind=='loan_due':self.enter_prison(u,p,at)
            elif kind=='prison_round':self.prison_round(u,p,at)
            elif kind=='mine':self.finish_mine(u,p,e,at)
            elif kind=='escape':self.escape(u,p,e)
            elif kind=='rescue':self.finish_rescue(u,p,e,at)
    def start(self,u,mid):
        p=self.player(u);free_player(p); require(not p['exp'],'請先結算或處理目前探索。');require(mid in MINE and mid<=p['max_mine'],'尚未解鎖此礦區。')
        m=MINE[mid]; tool=p['gear'].get(p['tool']); acc=p['gear'].get(p['accessory']); cons=p['consumable']
        require(tool and tool['dur']>=m['duration_minutes'],'礦鎬未裝備或耐久不足。');require(not acc or acc['dur']>=m['duration_minutes'],'飾品耐久不足。')
        require(not cons or p['inv'].get(cons,0)>0,'消耗品不足。');debit(p,m['entry_fee'])
        if cons:take(p,cons,1)
        if cons=='greens':unlock(p,'greens')
        delta=random.choice(C['effects']['ancient_coin_delta_bp_choices']) if cons=='ancient_coin' else 0
        duration=exploration_duration(m,cons,tool)
        # Pre-roll base loot at start to preserve config across updates. Never display until eligible.
        p['exp']=dict(id=uid(),status='running',mine=mid,start=self.now,due=self.now+duration,gear=[k for k in (p['tool'],p['accessory']) if k],cons=cons,loot=roll_loot(m,tool['item'],acc['item'] if acc else None,cons,affixes(tool)),bp=trap_bp(m,acc['item'] if acc else None,cons,delta),bounty=0, event=None,rule=m.copy(),event_rates=C['events_bp'].copy(),outcomes=C['event_outcomes'].copy(),official_success=C['official_rescue_success_bp'],cons_weights=C['consumable_weights'].copy())
        piece=roll_chess(p,mid)
        if piece:p['exp']['loot'][piece]=1
        return f'已進入{m["name"]}礦區，預計 <t:{int(self.now+duration)}:R> 完成。'
    def force_test_trap(self,u):
        # Administrator-only command at the Discord layer; DB.run audits each call.
        p=self.player(u);e=p['exp']
        require(e and e['status']=='running' and self.now<e['due'],'請先開始一輪尚未完成的探索。')
        require(e['mine']>=2,'新手礦區不會受困，請先進入簡單以上礦區。')
        require(not any(r['start']<=self.now<r['due'] for r in p['rescues']),'正在救援其他玩家，請先完成救援。')
        e['due']=self.now
        self.finish_mine(u,p,e,self.now,force_trap=True)
        return f'【管理員測試】已在{e["rule"]["name"]}立即觸發受困。\n使用 `/救援` 發布懸賞或請求官方救援。\n自行脫困時間：<t:{int(e["escape"])}:R>。本輪依正常規則結算。'
    def finish_mine(self,u,p,e,at,force_trap=False):
        m=e['rule']; p['completed']+=1
        protected=any(r['start']<=at<r['due'] for r in p['rescues'])
        bp=0 if protected else e['bp']; rates=e.get('event_rates',C['events_bp']); event='trap' if force_trap else weighted({'trap':bp,**rates,'normal':10000-bp-sum(rates.values())});e['event']=event
        if event=='trap':
            p['trapped']+=1;p['streak']+=1;unlock(p,'first_trap')
            if p['streak']>=2:unlock(p,'trap_streak')
            e.update(status='trapped',escape=at+m['auto_escape_minutes']*60,rescue=None)
            self.note(u,'你受困了！請前往救援公會，或在伺服器使用 `/進度` 查詢剩餘時間。');self.note(u,'你受困了！使用 `/救援` 查看選項，或使用 `/進度` 查詢剩餘時間。','trap_channel');return
        p['streak']=0
        if event=='double':e['loot']={k:(1 if k in CHESS else v*2) for k,v in e['loot'].items()}
        if event=='all_or_nothing':unlock(p,'all_or_nothing')
        if event=='merchant':e['merchant']=merchant_offers()
        e['status']='choice' if event in ('robbery','all_or_nothing','merchant') else 'ready'
        self.completion_notice(u,e,'探索完成！')
    def cancel(self,u):
        p=self.player(u);e=p['exp'];require(e and e['status']=='running' and self.now<e['due'],'無法取消已完成的探索。')
        for eid in e['gear']:remove_gear(p,eid)
        p['exp']=None;p['streak']=0;return '探索取消，本輪裝備已失去（不可遺失的裝備除外），入場費不退。'
    def choose(self,u,choice):
        p=self.player(u);e=p['exp'];require(e and e['status']=='choice','目前沒有待處理事件。')
        m=e['rule']; out=''; outcomes=e.get('outcomes',C['event_outcomes'])
        if e['event']=='merchant':
            require(choice=='skip_merchant','無效選項。');e['status']='ready';self.completion_notice(u,e,'已離開特殊商人！');return '已離開商人，請領取探索所得。'
        if e['event']=='robbery':
            require(choice in ('fight','flee'),'無效選項。')
            if choice=='fight' and chance(outcomes['fight_win_bp']):
                k=weighted(m['treasure_weights_bp'] if m['treasure_multiplier'] else e.get('cons_weights',C['consumable_weights'])); e['loot'][k]=e['loot'].get(k,0)+1;out='迎戰成功！'
            else:
                pool=[('item',k) for k in e['loot']]+[('gear',k) for k in e['gear'] if k in p['gear'] and p['gear'][k]['item']!=IMMORTAL]; n=1 if choice=='flee' else 2; lost=[]
                for typ,k in random.sample(pool,min(n,len(pool))):
                    if typ=='item':lost.append(name(k));del e['loot'][k]
                    else:lost.append(name(p['gear'][k]['item']));remove_gear(p,k)
                out='失去：'+ '、'.join(lost)
        else:
            require(choice in ('keep','gamble'),'無效選項。')
            if choice=='gamble':
                if chance(outcomes['gamble_win_bp']):e['loot']={k:(1 if k in CHESS else v*outcomes['gamble_win_multiplier']) for k,v in e['loot'].items()};out='十倍獎勵！'
                else:e['loot']={};out='賭輸了，收穫全部消失。'
            else:out='已保留原本的收穫。'
        e['status']='ready';return out+' 請領取結算。'
    def claim(self,u):
        p=self.player(u);e=p['exp'];require(e and e['status']=='ready','沒有可領取的探索。')
        m=e['rule'];loot={k:(1 if k in CHESS else v) for k,v in e['loot'].items() if k not in CHESS or not owned_piece(p,k)}
        if any(p['gear'].get(k,{}).get('item')=='phone' for k in e['gear']):unlock(p,'phone')
        if e['cons']=='orange' and loot:
            loot={'soil':sum(loot.values())};unlock(p,'orange')
        for eid in e['gear']:
            if eid in p['gear'] and p['gear'][eid]['item']!=IMMORTAL:p['gear'][eid]['dur']-=m['duration_minutes']
        for k,n in loot.items():add(p,k,n)
        if loot:
            p['xp']+=m['exploration_xp'];p['max_mine']=max(p['max_mine'],min(5,m['id']+1))
            if value(loot)>=1000000:unlock(p,'million')
            for k in ('necklace','core','candlestick','ababa'):
                if k in loot:unlock(p,k)
        p['exp']=None;self.announce(u,loot)
        return f'探索結算完成！\n{show(loot)}\n總價值：{value(loot):,} coin'
    def exchange_chess(self,u):
        p=self.player(u)
        require(not p['collection'].get(IMMORTAL) and not any(g['item']==IMMORTAL for g in p['gear'].values()),'已取得收藏獎勵。')
        require(all(p['inv'].get(k,0)==1 for k in CHESS),'尚未集齊七色棋子。')
        for k in CHESS:take(p,k,1)
        gear_add(p,IMMORTAL);unlock(p,'mistletoe')
        return '已兌換槲寄生，解鎖成就「擊落神明」。'
    def trapped_exp(self,p):
        e=p['exp'];require(e and e['status']=='trapped','你目前沒有受困。');return e
    def bounty(self,u,n):
        p=self.player(u);e=self.trapped_exp(p);require(not e.get('rescue') and not e['bounty'],'已有救援或懸賞。');require(n>=e['rule']['min_bounty'],'低於最低懸賞。');debit(p,n);e['bounty']=n;unlock(p,'bounty');self.note(u,f'🆘 <@{u}> 受困於{e["rule"]["name"]}，懸賞 {n:,} coin。請使用救援公會接單。','rescue');return '懸賞已發布。'
    def refund(self,p,e):p['wallet']+=e['bounty'];e['bounty']=0
    def withdraw(self,u):
        p=self.player(u);e=self.trapped_exp(p);require(e['bounty'] and not e.get('rescue'),'沒有可撤回的懸賞。');self.refund(p,e);return '已撤回懸賞。'
    def accept(self,u,v):
        require(u!=v and v in self.players,'無效救援對象。');p=self.player(u);free_player(p);require(not(p['exp'] and p['exp']['status']=='trapped'),'受困時不能接單。');require(not any(r['due']>self.now for r in p['rescues']),'已有救援任務。')
        e=self.trapped_exp(self.players[v]);require(e['bounty'] and not e.get('rescue') and self.now<e['escape'],'懸賞已失效或被接取。')
        r={'user':u,'start':self.now,'due':self.now+e['rule']['rescue_minutes']*60};e['rescue']=r;p['rescues'].append({**r,'victim':v});unlock(p,'rescue');return f'接單成功，<t:{int(r["due"])}:R> 完成。'
    def official(self,u):
        p=self.player(u);e=self.trapped_exp(p);require(not e.get('rescue'),'已有救援進行中。');require(p['wallet']+e['bounty']>=e['rule']['official_fee'],'coin 不足。');self.refund(p,e);debit(p,e['rule']['official_fee']);e['rescue']={'user':None,'start':self.now,'due':self.now+e['rule']['rescue_minutes']*60};return '草台班子已出發，成功率75%。'
    def escape(self,u,p,e):
        self.refund(p,e);p['exp']=None;self.note(u,'你已自行脫困，本輪收穫全部失去，裝備未扣耐久。')
    def finish_rescue(self,u,p,e,at):
        r=e['rescue'];m=e['rule'];rescuer=r['user'];e['rescue']=None
        if rescuer is None:
            if not chance(e.get('official_success',C['official_rescue_success_bp'])):
                unlock(p,'official_fail');self.note(u,'草台班子救援失敗！')
                if at>=e['escape']:self.escape(u,p,e)
                return
        else:
            q=self.players[rescuer];money=e['bounty'];q['wallet']+=money;e['bounty']=0
            loot=Counter({weighted(m['rescue_weights']):1});k=weighted(m['rescue_extra_bp']);
            if k!='none':loot[k]+=1
            for k,n in loot.items():add(q,k,n)
            q['xp']+=m['rescue_xp'];q['rescued']+=1;self.note(rescuer,f'救援成功！懸賞 {money:,} coin\n'+show(loot));self.announce(rescuer,loot)
        e['status']='ready';self.completion_notice(u,e,'你已成功獲救！')
    def merchant_trade(self,u,eid,mode,k,n,expected_price):
        p=self.player(u);e=p['exp'];require(e and e['id']==eid and e['status']=='choice' and e['event']=='merchant','商人已離開或此輪探索已結束。')
        require(mode in ('buy','sell') and type(n) is int and n>0,'無效交易。')
        offer=e['merchant'][mode].get(k);require(offer and offer['price']==expected_price,'商品已變更，請重新查看。')
        require(n<=offer['left'],'商人剩餘交易額度不足。');require(can_trade(p),'目前無法交易。')
        total=n*offer['price']
        if mode=='buy':debit(p,total);add(p,k,n)
        else:take(p,k,n);p['wallet']+=total
        offer['left']-=n
        return f'{"購買" if mode=="buy" else "出售"}成功：{name(k)} ×{n:,}｜{total:,} coin'
    def guild_board(self,u):
        p=self.player(u);day=guild_day(self.now)
        # Saved once per day in guild settings, shared offers but individual quotas.
        board=self.settings.get('guild_purchase_board')
        if not board or board['day']!=day:
            seed=self.settings.setdefault('guild_purchase_seed',uid())
            board={'day':day,'offers':guild_offers(day,seed)};self.settings['guild_purchase_board']=board
        record=p.get('guild_purchase',{})
        sold=record.get('sold',{}) if record.get('day')==day else {}
        return day,{k:{**v,'left':max(0,v['limit']-sold.get(k,0))} for k,v in board['offers'].items()}
    def guild_sell(self,u,day,k,n,expected_price):
        p=self.player(u);require(can_trade(p),'受困期間無法交易，除非本輪裝備手機。')
        current,offers=self.guild_board(u);require(day==current,'每日收購已更新，請重新開啟。')
        require(type(n) is int and n>0,'數量必須是正整數。')
        offer=offers.get(k);require(offer and offer['price']==expected_price,'收購項目已變更。');require(n<=offer['left'],'今日剩餘收購額度不足。')
        take(p,k,n);total=n*offer['price'];p['wallet']+=total
        if p.get('guild_purchase',{}).get('day')!=day:p['guild_purchase']={'day':day,'sold':{}}
        sold=p['guild_purchase']['sold'];sold[k]=sold.get(k,0)+n
        return f'公會收購完成：{name(k)} ×{n:,}｜+{total:,} coin'
    def daily(self,u):
        p=self.player(u);d=datetime.fromtimestamp(self.now,ZoneInfo(C['timezone'])).date().isoformat();require(p['daily']!=d,'今日已領取。');p['daily']=d;n=C['daily_reward'];paid=self.reduce_debt(u,p,n,'daily') if imprisoned(p) else 0;p['wallet']+=n-paid;return f'每日獎勵 +{n:,} coin'+(f'，其中 {paid:,} coin 自動還款。' if paid else '')
    def equip(self,u,k):
        p=self.player(u);free_player(p);require(not p['exp'],'探索或結算期間不可更換裝備。')
        if k in ('none_accessory','none_consumable'):p[k[5:]]=None
        elif k in p['gear']:
            slot='tool' if ITEM[p['gear'][k]['item']]['type']=='工具' else 'accessory';p[slot]=k
        else:
            require(k in C['consumable_weights'] and p['inv'].get(k,0)>0,'沒有該消耗品。');p['consumable']=k
        return '裝備已更新。'
    def trade(self,u,mode,k,n):
        p=self.player(u);require(can_trade(p),'受困期間無法交易，除非本輪裝備手機。');require(0<n<=1000000,'數量須為1至1,000,000。')
        if mode=='sell' and k in p['gear']:
            g=p['gear'][k];require(n==1 and not locked(p,k) and not g['relief'],'該裝備不能出售。');price=ITEM[g['item']]['npc_sell_value'];require(price is not None,'不可出售。');remove_gear(p,k);p['wallet']+=price;return f'出售成功 +{price:,} coin'
        require(k in ITEM and ITEM[k]['enabled'],'未開放物品。');i=ITEM[k]
        if mode=='buy':
            price=i['npc_buy_price'];require(price is not None,'商店不販售。');require(i['stackable'] or n<=100,'一次最多購買100件裝備。');debit(p,n*price);add(p,k,n);return f'購買成功 −{n*price:,} coin'
        require(mode=='sell' and i['stackable'] and i['npc_sell_value'] is not None,'不可出售。');take(p,k,n);p['wallet']+=n*i['npc_sell_value'];return f'出售成功 +{n*i["npc_sell_value"]:,} coin'
    def blueprint(self,u,k):
        p=self.player(u);free_player(p);recipe=next((a for a,r in C['recipes'].items() if r['blueprint']==k),None);require(recipe and recipe not in p['blueprints'],'圖紙已解鎖或無效。');take(p,k,1);p['blueprints'].append(recipe);return f'已解鎖{name(recipe)}配方。'
    def craft(self,u,k):
        p=self.player(u);free_player(p);require(k in C['recipes'],'無效配方。');r=C['recipes'][k];require(not r['blueprint'] or k in p['blueprints'],'請先使用圖紙。');require(all(p['inv'].get(i,0)>=n for i,n in r['materials'].items()),'製作原料不足。');debit(p,r['fee'])
        for i,n in r['materials'].items():take(p,i,n)
        p['crafts'].append({'id':uid(),'item':k,'due':self.now+r['duration_seconds']});return '製作已開始，3秒後完成。'
    def repair(self,u,k):
        p=self.player(u);free_player(p);require(k in p['gear'] and not locked(p,k),'裝備不存在或鎖定。');g=p['gear'][k];price=repair_price(g);debit(p,price);g['dur']=720;return f'修理完成，花費 {price:,} coin。'
    def relief(self,u):
        p=self.player(u);free_player(p);require(not debt(p),'有未清償貸款，請先還款。');require(wealth(p)[0]<100,'資產未低於100 coin。');require(not any(g['item']=='soil_pick' and (g['dur']>=10 or p['wallet']>=math.ceil(150*(720-g['dur'])/720)) for g in p['gear'].values()),'仍有可使用或可修理的土鎬。');gear_add(p,'soil_pick',True);return '已發放不可出售的土製礦鎬。'

    def prepare(self,u,mid,tool,acc,cons):
        p=self.player(u);free_player(p);require(not p['exp'],'請先處理目前探索。')
        require(mid in MINE and mid<=p['max_mine'],'尚未解鎖此礦區。')
        require(tool in p['gear'] and ITEM[p['gear'][tool]['item']]['type']=='工具','礦鎬不存在。')
        require(acc is None or (acc in p['gear'] and ITEM[p['gear'][acc]['item']]['type']=='飾品'),'飾品不存在。')
        require(cons is None or (cons in C['consumable_weights'] and p['inv'].get(cons,0)>0),'消耗品不足。')
        require(all(p['gear'][k]['dur']>=MINE[mid]['duration_minutes'] for k in (tool,acc) if k),'裝備耐久不足。')
        require(p['wallet']>=MINE[mid]['entry_fee'],'coin 不足。')
        p.update(tool=tool,accessory=acc,consumable=cons)
        return self.start(u,mid)
    def repair_selected(self,u,quotes):
        p=self.player(u);free_player(p);require(not p['exp'],'探索期間不可修理。')
        require(bool(quotes),'沒有需要修理的裝備。')
        for k,old in quotes.items():require(k in p['gear'] and p['gear'][k]['dur']==old,'裝備已變動，請重新報價。')
        total=sum(repair_price(p['gear'][k]) for k in quotes);debit(p,total)
        for k in quotes:p['gear'][k]['dur']=720
        return f'修理完成，花費 {total:,} coin。'
    def market_list(self,u,k,n,price):
        p=self.player(u);require(can_trade(p),'受困期間無法交易。')
        require(0<n<=1000000 and 0<price<=10**12,'數量或總價超出範圍。')
        listings=p.setdefault('market',{});require(len(listings)<20,'最多同時上架20筆。')
        gear=p['gear'].get(k);item=gear['item'] if gear else k
        require(item in ITEM and ITEM[item]['enabled'] and ITEM[item]['player_trade_allowed'],'此物品不可交易。')
        if gear:
            require(n==1 and not locked(p,k) and not gear['relief'],'此裝備不可交易。')
        else:require(ITEM[item]['stackable'] and p['inv'].get(item,0)>=n,'物品不足。')
        lid=uid();listings[lid]=dict(item=item,qty=n,price=price,gear=gear.copy() if gear else None,gear_id=k if gear else None,created=self.now)
        if gear:remove_gear(p,k)
        else:take(p,item,n)
        if self.settings.get('market_channel'):
            self.note(u,f'黑市新商品：{name(item)} ×{n:,}｜總價 {price:,} coin。使用 `/黑市` 查看。','market_announce')
        return f'上架成功：{name(item)} ×{n:,}｜總價 {price:,} coin｜編號 {lid}'
    def market_cancel(self,u,lid):
        p=self.player(u);require(can_trade(p),'受困期間無法交易。');ls=p.get('market',{});require(lid in ls,'商品已成交或下架。');x=ls.pop(lid)
        if x['gear']:p['gear'][x['gear_id']]=x['gear']
        else:p['inv'][x['item']]=p['inv'].get(x['item'],0)+x['qty']
        return '已下架，物品已返還。'
    def market_buy(self,u,seller,lid,expected):
        require(u!=seller and seller in self.players,'不可購買自己的商品。');p=self.player(u);q=self.players[seller];require(can_trade(p),'受困期間無法交易。')
        ls=q.get('market',{});require(lid in ls and ls[lid]['price']==expected,'商品已成交、下架或價格變動。');x=ls[lid];price=x['price'];fee=(price*5+99)//100;debit(p,price);del ls[lid]
        if x['gear']:p['gear'][x['gear_id']]=x['gear'];collect(p,x['item'],1)
        else:add(p,x['item'],x['qty'])
        if can_trade(q):q['wallet']+=price-fee
        else:q['market_hold']=q.get('market_hold',0)+price-fee
        self.note(seller,f'黑市成交：{name(x["item"])} ×{x["qty"]}，扣除手續費後 {price-fee:,} coin。'+('款項暫存，脫困後可領取。' if not can_trade(q) else '已入帳。'))
        return f'購買成功：{name(x["item"])} ×{x["qty"]}｜支付 {price:,} coin。'
    def market_collect(self,u):
        p=self.player(u);require(can_trade(p),'受困期間無法領取。');n=p.get('market_hold',0);require(n>0,'沒有待領款項。');p['wallet']+=n;p['market_hold']=0;return f'已領取黑市款項 {n:,} coin。'
    def gift(self,u,target,k,n):
        require(u!=target,'不能贈送給自己。');p=self.player(u);q=self.player(target);require(can_trade(p) and can_trade(q),'受困期間無法交易。');require(n>0,'數量必須為正整數。')
        day=datetime.fromtimestamp(self.now,ZoneInfo(C['timezone'])).date().isoformat();old=p.get('gift_usage',{});usage=old.copy() if old.get('day')==day else dict(day=day,units=0,coin=0)
        if k=='coin':
            require(usage['coin']+n<=2500,'每日贈送 coin 上限2500。');debit(p,n);q['wallet']+=n;usage['coin']+=n;desc=f'{n:,} coin'
        else:
            gear=p['gear'].get(k);item=gear['item'] if gear else k;require(item in ITEM and ITEM[item]['enabled'] and ITEM[item]['player_trade_allowed'],'此物品不可交易。')
            units=math.ceil(n/5) if ITEM[item]['type']=='原料' else n;require(usage['units']+units<=5,'每日贈送上限5單位（原料每5個算1單位）。')
            if gear:
                require(n==1 and not gear['relief'] and not locked(p,k),'該裝備不能贈送。');q['gear'][k]=gear.copy();remove_gear(p,k);collect(q,item,1)
            else:require(ITEM[item]['stackable'],'請選擇裝備編號。');take(p,k,n);add(q,k,n)
            usage['units']+=units;desc=f'{name(item)} ×{n}'
        p['gift_usage']=usage;self.note(target,f'收到 <@{u}> 贈送的 {desc}。');return f'贈送成功：{desc}。'
