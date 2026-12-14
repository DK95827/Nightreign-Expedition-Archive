"""Cached public Steam nicknames, separate from game names and CE decisions."""
import concurrent.futures
import contextlib
import json
from pathlib import Path
import sqlite3
import re
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET

LOCK=threading.RLock()
CACHE={}
JOBS={}

def database(module):
 root=module.PARENT_LIBRARY or module
 return root.DB.parent/'steam-profiles.sqlite'

@contextlib.contextmanager
def connect(path):
 c=sqlite3.connect(path,timeout=15)
 try:
  c.execute('CREATE TABLE IF NOT EXISTS profiles(steam_id TEXT PRIMARY KEY,name TEXT NOT NULL,checked REAL NOT NULL,error TEXT NOT NULL)')
  with c:yield c
 finally:c.close()

def names(module):
 path=database(module)
 with LOCK:
  cached=CACHE.get(str(path))
  if cached and time.monotonic()-cached[0]<2:return cached[1]
  if not path.exists():result={}
  else:
   with connect(path) as c:result={sid:name for sid,name in c.execute("SELECT steam_id,name FROM profiles WHERE name!=''")}
  CACHE[str(path)]=(time.monotonic(),result)
  return result

def fetch(sid, timeout=10):
 from player_library import steam_id
 sid=steam_id(sid)
 q=urllib.request.Request('https://steamcommunity.com/profiles/'+sid+'/?xml=1',headers={'User-Agent':'NightreignLocalReview/1.0','Accept':'application/xml,text/xml'})
 with urllib.request.urlopen(q,timeout=timeout) as response:
  if not response.geturl().startswith('https://steamcommunity.com/'):raise ValueError('Steam资料跳转异常')
  raw=response.read(2000001)
 if len(raw)>2000000:raise ValueError('Steam资料过大')
 profile=ET.fromstring(raw)
 if profile.tag!='profile' or profile.findtext('steamID64')!=sid:raise ValueError('返回账号与请求不一致')
 name=profile.findtext('steamID','').strip()
 if not name:
  # Some profiles omit their persona in XML; use only target-specific page data,
  # never the signed-in viewer's g_steamID or a page title.
  request=urllib.request.Request('https://steamcommunity.com/profiles/'+sid+'/',headers={'User-Agent':'NightreignLocalReview/1.0'})
  with urllib.request.urlopen(request,timeout=timeout) as response:
   if not response.geturl().startswith('https://steamcommunity.com/'):raise ValueError('Steam资料跳转异常')
   page=response.read(2000001)
  if len(page)>2000000:raise ValueError('Steam资料过大')
  page=page.decode('utf8','replace');match=re.search(r'\bg_rgProfileData\s*=\s*',page)
  if match:
   data=json.JSONDecoder().raw_decode(page[match.end():])[0]
   if isinstance(data,dict) and str(data.get('steamid'))==sid:name=str(data.get('personaname','')).strip()
 if not name:raise ValueError('Steam未返回昵称')
 return name[:120]

def remember(module,sid,name):
 from player_library import steam_id
 sid=steam_id(sid);name=str(name or '').strip()[:120]
 if not sid or not name:return
 path=database(module)
 with connect(path) as c:
  c.execute('INSERT INTO profiles VALUES(?,?,?,?) ON CONFLICT(steam_id) DO UPDATE SET name=excluded.name,checked=excluded.checked,error=excluded.error',(sid,name,time.time(),''))
  c.commit()
 with LOCK:CACHE.pop(str(path),None)

def refresh(path,ids):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 with connect(path) as c:
  previous={sid:(name,checked,error) for sid,name,checked,error in c.execute('SELECT * FROM profiles')}
  due=[sid for sid in sorted(set(ids)) if sid not in previous or time.time()-previous[sid][1]>(3600 if previous[sid][2] else 7*86400)]
  done=0;failed=0
  # A small bounded pool avoids delaying page loads or creating one request per record.
  with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
   pending={pool.submit(fetch,sid):sid for sid in due}
   for future in concurrent.futures.as_completed(pending):
    sid=pending[future];error=''
    try:name=future.result()
    except Exception as exc:name=previous.get(sid,('',0,''))[0];error=str(exc)[:300];failed+=1
    c.execute('INSERT INTO profiles VALUES(?,?,?,?) ON CONFLICT(steam_id) DO UPDATE SET name=excluded.name,checked=excluded.checked,error=excluded.error',(sid,name,time.time(),error));c.commit()
    done+=1
    with LOCK:CACHE.pop(str(path),None)
    if done%100==0:print(f'Steam nicknames {done}/{len(due)}, failed {failed}',flush=True)
  return {'requested':len(due),'completed':done,'failed':failed,'cached':len(previous)}

def start(module,ids):
 path=database(module);key=str(path)
 with LOCK:
  if key in JOBS and JOBS[key].is_alive():return
  worker=threading.Thread(target=refresh,args=(path,list(ids)),name='SteamNicknameCache',daemon=True)
  JOBS[key]=worker;worker.start()

if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser();parser.add_argument('--ids',type=Path,required=True);args=parser.parse_args()
 print(json.dumps(refresh(Path(__file__).parent/'data/steam-profiles.sqlite',json.loads(args.ids.read_text('utf8')))),flush=True)
