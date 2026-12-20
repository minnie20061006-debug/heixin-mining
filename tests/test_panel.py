import ast
from pathlib import Path
from types import SimpleNamespace
import unittest

class PanelTests(unittest.TestCase):
    def setUp(self):
        self.tree=ast.parse((Path(__file__).resolve().parents[1]/'main.py').read_text())
        self.namespace={}
        class FakeMenu:
            def __init__(self,owner):self.owner=owner;self.buttons=[]
            def button(self,label,callback,style,cid):self.buttons.append((label,callback,style,cid))
        self.namespace['Menu']=FakeMenu
        self.namespace['discord']=SimpleNamespace(ButtonStyle=SimpleNamespace(primary=1,secondary=2))
        self.actions=next(n for n in self.tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='HOME_ACTIONS' for t in n.targets))
        self.home=next(n for n in self.tree.body if isinstance(n,ast.FunctionDef) and n.name=='home')
        for node in ast.walk(self.actions):
            if isinstance(node,ast.Name):self.namespace[node.id]=lambda i:None
        constants=[n for n in self.tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in ('PANEL_GROUPS','PANEL_CHANNELS','PANEL_LABELS') for t in n.targets)]
        resolver=next(n for n in self.tree.body if isinstance(n,ast.FunctionDef) and n.name=='panel_kind')
        exec(compile(ast.Module(body=[self.actions,*constants,resolver,self.home],type_ignores=[]),'panel','exec'),self.namespace)
    def test_public_buttons(self):
        buttons=self.namespace['home']().buttons
        self.assertEqual(len(buttons),20)
        self.assertEqual(len({b[3] for b in buttons}),20)
        self.assertTrue(all(b[3].startswith('heixin:v01:') and callable(b[1]) for b in buttons))
        self.assertEqual({b[0] for b in buttons},set('探索 進度 背包 玩家資料 每日獎勵 裝備工坊 鍍金 商店 黑市 贈送 商人 公會收購 銀行 貸款 監獄 救援公會 排行榜 圖鑑 成就 收藏'.split()))
    def test_private_buttons(self):
        view=self.namespace['home'](123)
        self.assertEqual(view.owner,123)
        self.assertTrue(all(b[3] is None for b in view.buttons))
    def test_old_public_ids_preserved(self):
        self.assertTrue({'heixin:v01:'+x for x in 'mine bag craft shop bank rescue rank catalog ach daily profile'.split()} <= {b[3] for b in self.namespace['home']().buttons})

    def test_channel_auto_selection(self):
        choose=self.namespace['panel_kind']
        for name,kind in {'一般':'general','賺錢勿擾':'mining','誰來救一下':'rescue','黑市':'market','工坊':'workshop','商店':'shop','銀行':'bank','監獄':'prison','遊戲大廳':'all','自訂頻道':'all'}.items():
            self.assertEqual(choose(name),kind)
        self.assertEqual(choose('一般','bank'),'bank')
        self.assertEqual(choose('銀行','all'),'all')
    def test_channel_buttons(self):
        home=self.namespace['home']
        expected={'general':'profile bag daily rank catalog ach collection','mining':'mine progress merchant','rescue':'rescue progress','market':'market gift','workshop':'craft bag gild','shop':'shop bag guildbuy','bank':'bank loan','prison':'prison loan progress'}
        registered={b[3]:b[1] for b in home().buttons}
        for kind,ids in expected.items():
            buttons=home(kind=kind).buttons
            self.assertEqual([b[3] for b in buttons],['heixin:v01:'+x for x in ids.split()])
            self.assertTrue(all(registered[b[3]] is b[1] for b in buttons))
            self.assertLessEqual(len(buttons),25)
    def test_restart_registers_all_channel_buttons(self):
        hook=next(n for n in ast.walk(self.tree) if isinstance(n,ast.AsyncFunctionDef) and n.name=='setup_hook')
        self.assertTrue(any(isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='add_view' and n.args and isinstance(n.args[0],ast.Call) and isinstance(n.args[0].func,ast.Name) and n.args[0].func.id=='home' for n in ast.walk(hook)))
        full={b[3] for b in self.namespace['home']().buttons}
        for kind in self.namespace['PANEL_GROUPS']:
            self.assertTrue({b[3] for b in self.namespace['home'](kind=kind).buttons} <= full)
