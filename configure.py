"""Local-only credential setup, never sends secrets to ChatGPT or logs them."""
from pathlib import Path
from getpass import getpass
import shlex, os
from urllib.parse import urlsplit
p=Path(__file__).with_name('.env')
if p.exists():
    print('已存在 .env；若需要更改，請在 VS Code 本機編輯。');raise SystemExit(0)
print('黑心礦坑｜第一次設定（貼上時不顯示文字，按 Enter 即可）')
token=getpass('1. Discord Bot Token：').strip()
raw=getpass('2. Neon PostgreSQL 連線網址：').strip()
try:
    if raw.startswith('psql '):raw=shlex.split(raw)[1]
    if not token or any(c.isspace() for c in token) or urlsplit(raw).scheme not in ('postgresql','postgres') or not urlsplit(raw).hostname or any(c.isspace() for c in raw):raise ValueError
except Exception:raise SystemExit('Token 或資料庫網址格式不正確。請重新執行，勿分享金鑰。')
def quote(s):return "'"+s.replace('\\','\\\\').replace("'","\\'")+"'"
fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:f.write('DISCORD_TOKEN='+quote(token)+'\nDATABASE_URL='+quote(raw)+'\nTEST_GUILD_ID=\n')
print('設定完成；金鑰僅保存至這台電腦的 .env。')
