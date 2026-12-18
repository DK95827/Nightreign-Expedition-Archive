"""User-selected local save and configurable read-only recent-match limit."""
from pathlib import Path
import json,time
from import_scope import normalize as normalize_scope

def default_options():
 try:return json.loads((Path(__file__).parent.parent/'team-assistant/default-settings.json').read_text('utf8'))
 except (OSError,ValueError):return {}


def candidates():
 root=Path.home()/'AppData/Roaming/Nightreign';found=[]
 if root.is_dir():
  for account in root.iterdir():
   if not account.is_dir() or not account.name.isdigit():continue
   found.extend(q for q in account.iterdir() if q.is_file() and (q.name.lower().endswith('.sl2') or q.name.lower().endswith('.sl2.bak')))
 return sorted(found,key=lambda p:(p.name!='NR0000.sl2',p.name!='NR0000.sl2.bak',str(p)))

def get_config(module):
 from libraries import main,definitions
 from delivery_config import ensure_defaults
 ensure_defaults(module)
 module=main(module)
 with module.connect() as c:
  row=c.execute("SELECT value FROM app_settings WHERE key='default_sync_save'").fetchone()
  target=c.execute("SELECT value FROM app_settings WHERE key='default_sync_library'").fetchone()
  stored_limit=c.execute("SELECT value FROM app_settings WHERE key='default_sync_limit'").fetchone()
  stored_scope=c.execute("SELECT value FROM app_settings WHERE key='import_scope'").fetchone()
 try:limit=int(stored_limit['value']) if stored_limit else int(default_options().get('recentSyncLimit',3))
 except (ValueError,TypeError):limit=3
 if not 1<=limit<=100:limit=3
 libraries=definitions(module);valid={d['id'] for d in libraries}
 library=target['value'] if target and target['value'] in valid else libraries[0]['id']
 scope=normalize_scope(json.loads(stored_scope['value']) if stored_scope else default_options().get('defaultImportScope'))
 choices=candidates();path=row['value'] if row else str(choices[0]) if choices else ''
 return {'savePath':path,'limit':limit,'scope':scope,'targetLibrary':library,'targetLibraryName':next(d['name'] for d in libraries if d['id']==library),'libraries':libraries,'choices':[{'path':str(p),'name':p.name} for p in choices]}

def validate_path(value):
 if not isinstance(value,str) or not value.strip() or len(value)>2048:raise ValueError('请选择或填写默认存档的完整路径')
 p=Path(value.strip()).expanduser()
 if not p.is_absolute():raise ValueError('请填写存档的绝对路径')
 if not(p.name.lower().endswith('.sl2') or p.name.lower().endswith('.sl2.bak')):raise ValueError('请选择 .sl2 或 .sl2.bak 存档文件')
 if not p.is_file():raise ValueError('存档文件不存在或暂时不可读取')
 if not 512<=p.stat().st_size<=32000000:raise ValueError('存档文件大小不受支持')
 return p

def save_config(module,path,target_library=None,limit=None,scope=None):
 from libraries import main,context
 module=main(module);current=get_config(module)
 if path is None:p=current['savePath']
 elif not isinstance(path,str):raise ValueError('默认存档路径格式无效')
 elif path.strip()==current['savePath'] or not path.strip():p=path.strip()
 else:p=str(validate_path(path))
 scope=normalize_scope(get_config(module)['scope'] if scope is None else scope)
 target_library=target_library or get_config(module)['targetLibrary'];context(module,target_library)
 limit=get_config(module)['limit'] if limit is None else limit
 if type(limit) is not int or not 1<=limit<=100:raise ValueError('最近同步场数必须是1～100的整数')
 with module.connect() as c:
  c.execute("INSERT INTO app_settings VALUES ('import_scope',?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated",(json.dumps(scope),module.now()))
  c.execute("INSERT INTO app_settings VALUES ('default_sync_save',?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated",(str(p),module.now()))
  c.execute("INSERT INTO app_settings VALUES ('default_sync_library',?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated",(target_library,module.now()))
  c.execute("INSERT INTO app_settings VALUES ('default_sync_limit',?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated",(str(limit),module.now()))
 return get_config(module)

def read_snapshot(path):
 for attempt in range(3):
  try:
   a=path.stat();data=path.read_bytes();b=path.stat()
   if (a.st_size,a.st_mtime_ns)==(b.st_size,b.st_mtime_ns) and len(data)==b.st_size:return data
  except OSError as e:
   if attempt==2:raise ValueError('存档暂时无法读取，请等游戏保存完成后重试') from e
  time.sleep(.1)
 raise ValueError('存档正在保存，请稍后再同步')

def sync_recent(module):
 started=time.perf_counter();config=get_config(module);path=validate_path(config['savePath']);raw=read_snapshot(path)
 from libraries import context
 module=context(module,config['targetLibrary'])
 report=module.import_save(raw,path.name,limit=config['limit'],scope=config['scope'])
 report=attach_records(module,report)
 return {**report,'savePath':str(path),'syncLimit':config['limit'],'targetLibrary':module.LIBRARY_KIND,'elapsedSeconds':round(time.perf_counter()-started,3)}


def attach_records(module,report):
 from ce_library_service import sync_after_review,select_store
 ids=list(dict.fromkeys(report.get('addedIds',[])+report.get('updatedIds',[])))
 select_store(module)
 if ids:
  sync_after_review(module,ids)
  module._ce_sources_dirty_ids=getattr(module,'_ce_sources_dirty_ids',set())-set(ids)
 edits=module.edits() if ids else {}
 if ids:
  from player_record_links import sync
  sync(module)
 return {**report,'targetLibrary':module.LIBRARY_KIND,'targetLibraryName':module.LIBRARY_TITLE,'recentRecords':[module.view(module.BYID[rid],edits.get(rid),full=True,ensure_ce=False) for rid in ids]}
