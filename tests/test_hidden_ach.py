import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from game import ACH, new_player, unlock, unlocked_achievements

class HiddenAchievementTests(unittest.IsolatedAsyncioTestCase):
    async def screen(self,p):
        calls={}
        class Menu:
            def __init__(self,owner): self.owner=owner
            def options(self,opts,callback,placeholder): calls['options']=opts
        async def defer(i): pass
        async def run(i): return None,{'a':p},{}
        async def reply(i,title,d,view): calls.update(title=title,description=d,owner=view.owner)
        ns=dict(Menu=Menu,defer=defer,run=run,reply=reply,ids=lambda i:('guild','a'),unlocked_achievements=unlocked_achievements)
        tree=ast.parse((Path(__file__).resolve().parents[1]/'main.py').read_text())
        fn=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='achievements')
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'achievements','exec'),ns)
        await ns['achievements'](SimpleNamespace(user=SimpleNamespace(id=123)))
        return calls
    def test_all_config_hidden(self):
        self.assertTrue(all(a['hidden'] for a in ACH.values()))
    async def test_empty(self):
        out=await self.screen(new_player())
        self.assertIn('已解鎖 0 項',out['title']);self.assertIn('尚未解鎖',out['description']);self.assertEqual(out['options'],[])
        for a in ACH.values(): self.assertNotIn(a['name'],out['description'])
    async def test_only_own_unlocked(self):
        p=new_player();unlock(p,'greens');unlock(p,'first_trap');unlock(p,'greens')
        out=await self.screen(p)
        self.assertEqual(set(unlocked_achievements(p)),{'greens','first_trap'})
        self.assertEqual([x[1] for x in out['options']],['greens','first_trap'])
        self.assertEqual(out['owner'],123)
        self.assertIn('已解鎖 2 項',out['title']);self.assertNotIn('/',out['title']);self.assertNotIn('🔒',out['description'])
        for k,a in ACH.items():
            if k in p['achievements']: self.assertIn(a['name']+'｜'+a['condition'],out['description'])
            else: self.assertNotIn(a['name'],out['description'])
    async def test_existing_title_and_progress_preserved(self):
        p=new_player();p['achievements']=['prison','mistletoe'];p['selected']='prison'
        before=p.copy();out=await self.screen(p)
        self.assertEqual(p,before);self.assertEqual([x[1] for x in out['options']],['prison','mistletoe'])
