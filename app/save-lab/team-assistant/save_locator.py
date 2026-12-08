"""Read-only local Steam account and Nightreign save discovery; stdlib only."""
import contextlib,json,os,re,sqlite3
from pathlib import Path

STEAM_BASE=76561197960265728

def manual_preference(settings,state_dir,review_db):
 """A queued or web-saved explicit path wins over a lagging UI settings copy."""
 outbox=Path(state_dir)/'outbox.sqlite'
 if outbox.is_file():
  try:
   with contextlib.closing(sqlite3.connect(outbox.resolve().as_uri()+'?mode=ro',uri=True)) as c:
    for row in c.execute("SELECT body FROM jobs WHERE route='/api/sync-config' ORDER BY updated DESC"):
     body=json.loads(row[0])
     if isinstance(body.get('savePath'),str):return body['savePath']
  except (sqlite3.Error,ValueError):pass
 db=Path(review_db)
 if db.is_file():
  try:
   with contextlib.closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)) as c:
    row=c.execute("SELECT value FROM app_settings WHERE key='default_sync_save'").fetchone()
    if row:return row[0]
  except sqlite3.Error:pass
 return settings.get('savePath','')

def _registry(key,name):
 try:
  import winreg
  hive,path=key.split('\\',1)
  with winreg.OpenKey(getattr(winreg,hive),path) as handle:return winreg.QueryValueEx(handle,name)[0]
 except (ImportError,OSError,AttributeError,ValueError):return None

def parse_vdf(text):
 # VDF is quoted key/value text with nested braces, not executable content.
 tokens=re.finditer(r'"((?:\\.|[^"\\])*)"|([{}])|(?://[^\n]*)',text)
 root={};stack=[root];pending=None
 for token in tokens:
  quoted,brace=token.group(1,2)
  if quoted is None and brace is None:continue
  if brace=='{':
   if pending is None:continue
   child={};stack[-1][pending]=child;stack.append(child);pending=None
  elif brace=='}':
   if len(stack)>1:stack.pop()
   pending=None
  elif quoted is not None:
   value=re.sub(r'\\([\\"])',r'\1',quoted)
   if pending is None:pending=value
   else:stack[-1][pending]=value;pending=None
 return root

def active_account():
 active=_registry('HKEY_CURRENT_USER\\Software\\Valve\\Steam\\ActiveProcess','ActiveUser')
 try:return str(STEAM_BASE+(int(active)&0xffffffff)) if active and int(active)!=0 else ''
 except (ValueError,TypeError):return ''

def steam_accounts():
 paths=[]
 for key,name in [('HKEY_CURRENT_USER\\Software\\Valve\\Steam','SteamPath'),('HKEY_LOCAL_MACHINE\\SOFTWARE\\Valve\\Steam','InstallPath'),('HKEY_LOCAL_MACHINE\\SOFTWARE\\WOW6432Node\\Valve\\Steam','InstallPath')]:
  value=_registry(key,name)
  if value and Path(str(value)) not in paths:paths.append(Path(str(value)))
 active_id=active_account()
 accounts={}
 for path in paths:
  try:users=parse_vdf((path/'config/loginusers.vdf').read_text('utf-8-sig'))
  except (OSError,UnicodeError,ValueError):continue
  users=next((v for k,v in users.items() if k.lower()=='users'),{})
  if not isinstance(users,dict):continue
  for sid,info in users.items():
   if not re.fullmatch(r'7656119\d{10}',sid) or not isinstance(info,dict):continue
   info={k.lower():v for k,v in info.items()}
   accounts.setdefault(sid,{'steamId':sid,'name':str(info.get('personaname') or info.get('accountname') or sid),'recent':info.get('mostrecent')=='1'})
 if active_id:accounts.setdefault(active_id,{'steamId':active_id,'name':active_id,'recent':False})
 return active_id,list(accounts.values())

def discover(preferred='',appdata=None,active_id=None,accounts=None):
 """Current Steam user wins over a copied preference. Never write game files."""
 folder=Path(appdata or os.environ['APPDATA'])/'Nightreign'
 if active_id is None or accounts is None:
  found_active,found_accounts=steam_accounts()
  if active_id is None:active_id=found_active
  if accounts is None:accounts=found_accounts
 names={r['steamId']:r['name'] for r in accounts}
 candidates=[]
 for account_dir in sorted(folder.glob('*')):
  if not account_dir.is_dir() or not re.fullmatch(r'7656119\d{10}',account_dir.name):continue
  path=next((account_dir/name for name in ('NR0000.sl2','NR0000.sl2.bak') if (account_dir/name).is_file()),None)
  if path:candidates.append({'path':str(path),'steamId':account_dir.name,'name':names.get(account_dir.name,account_dir.name)})
 recent=[r['steamId'] for r in accounts if r.get('recent')]
 target=active_id or (recent[0] if len(recent)==1 else '')
 if target:
  match=next((r for r in candidates if r['steamId']==target),None)
  # Do not silently read another user's save if this Steam user has never played here.
  return {'path':match['path'] if match else str(folder/target/'NR0000.sl2'),'source':'steam-active' if active_id else 'steam-recent','candidates':candidates}
 if preferred:
  old=Path(preferred)
  if old.is_file() and old.parent.parent.resolve()==folder.resolve():
   main=old.parent/'NR0000.sl2'
   return {'path':str(main if main.is_file() else old),'source':'local-preference','candidates':candidates}
 if len(candidates)==1:return {'path':candidates[0]['path'],'source':'only-save','candidates':candidates}
 return {'path':'','source':'choose' if candidates else 'not-found','candidates':candidates}
