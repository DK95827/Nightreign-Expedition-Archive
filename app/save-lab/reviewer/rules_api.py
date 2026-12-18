"""Local rule editor endpoints; previews never mutate review records."""
import contextlib,copy,json,hashlib,sqlite3,uuid
from pathlib import Path
import rule_store

def apply_batches(prepared,kind,writer):
 backups=[]
 for target,rows in prepared:
  from library_guard import snapshot
  path=snapshot(target.DB,'before-rules-'+kind)
  backups.append((target,path))
 try:
  for target,rows in prepared:
   with target.connect() as connection:writer(target,rows,connection)
   target.load_additions()
 except Exception:
  for target,path in backups:
   with contextlib.closing(sqlite3.connect(path)) as source,target.connect() as destination:source.backup(destination)
   target.load_additions()
  raise
 return [str(path) for target,path in backups]

def payload():
 config=copy.deepcopy(rule_store.load())
 return dict(config=config,etag=rule_store.digest(config),roles=rule_store.ROLES,path=str(rule_store.path()),foundTypes=list(rule_store.FOUND_TYPES),jobChangeTerms={role:list(terms) for role,terms in rule_store.JOB_CHANGE_TERMS.items()})

def record_for(module,item,query):
 from libraries import selected,locate,context
 ids=selected(module,query);rid=item.get('recordId','')
 if not rid:raise ValueError('请先选择一条战果，用当前配装试算规则')
 if len(ids)>1:target,rid=locate(module,rid,ids)
 else:target=context(module,ids[0]);rid=rid.split('::')[-1]
 if rid not in target.BYID:raise ValueError('当前配装不是已自动录入战果，请先在全部记录中选择一条')
 return target,target.BYID[rid]

def post(module,route,item,query):
 from libraries import main,contexts,invalidate
 root=main(module)
 if route.endswith('/save'):
  before=rule_store.load();data=rule_store.save(item['config'],item.get('etag'))
  import ce_library_service,ce_library
  if before['internal']!=data['internal']:
   ce_library_service._ready.clear();ce_library._snapshots.clear();ce_library_service._audit_cached.cache_clear()
   for target in contexts(root):target._ce_sources_dirty=True
  import statistics_cache
  statistics_cache.CACHE.clear()
  return {**payload(),'saved':True}
 if route.endswith('/preview'):
  config=rule_store.validate(item['config']);target,record=record_for(module,item,query)
  from style_classifier import classify_record
  from relic_legality import inspect_record
  with rule_store.preview(config):
   result=classify_record(record,config);audit=inspect_record(record)
  return dict(tags=result['tags'],evidence=result['evidence'],relicAudit=audit,illegalCe=audit['visibleIllegalCe'],darkModifiedCe=audit['darkModifiedCe'],role=record['role'],name=record['name'])
  if route.endswith('/defaults'):return dict(config=copy.deepcopy(rule_store.defaults()),foundTypes=list(rule_store.FOUND_TYPES))
 if route.endswith('/recheck'):
  if item.get('etag')!=rule_store.digest(rule_store.load()):raise ValueError('规则已变化，请先重新打开规则编辑器')
  from relic_legality import inspect_record
  selected=contexts(root);prepared=[];count=0
  with contextlib.ExitStack() as stack:
   for target in selected:stack.enter_context(target.LOCK)
   for target in selected:
    rows=[(r['id'],inspect_record(r)) for r in target.DATA];prepared.append((target,rows));count+=len(rows)
   def write(target,rows,c):c.executemany('INSERT INTO relic_audits VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated=excluded.updated',[(rid,json.dumps(a,ensure_ascii=False),target.now()) for rid,a in rows])
   backups=apply_batches(prepared,'relics',write)
   for target,rows in prepared:target._ce_sources_dirty=True
   invalidate(root)
  from player_record_links import sync
  sync(root)
  return dict(saved=True,records=count,backups=backups,message='遗物规则依据已更新，人工标签及人工CE字段未改动')
 if route.endswith('/recalculate'):
  if item.get('etag')!=rule_store.digest(rule_store.load()):raise ValueError('规则已变化，请先重新打开规则编辑器')
  from style_classifier import classify_record
  selected=contexts(root);prepared=[];count=0;changes=0
  with contextlib.ExitStack() as stack:
   for target in selected:stack.enter_context(target.LOCK)
   # Calculate first, then back up every affected database before any write.
   for target in selected:
    rows=[]
    for record in target.DATA:
     result=classify_record(record);rows.append((record['id'],result));count+=1;changes+=result['tags']!=record.get('baseTags',[])
    prepared.append((target,rows))
   def write(target,rows,c):c.executemany('INSERT INTO system_initials VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET tags=excluded.tags,evidence=excluded.evidence,rule_version=excluded.rule_version,updated=excluded.updated',[(rid,json.dumps(r['tags'],ensure_ascii=False),json.dumps(r['evidence'],ensure_ascii=False),r['version'],target.now()) for rid,r in rows])
   backups=apply_batches(prepared,'initials',write)
   invalidate(root)
  return dict(saved=True,records=count,changed=changes,backups=backups,message='系统初始判定已更新，人工标签与CE判断未改动')
 raise ValueError('未知规则操作')
