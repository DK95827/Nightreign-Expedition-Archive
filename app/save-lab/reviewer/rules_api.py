"""Local rule editor endpoints; previews never mutate review records."""
import contextlib,copy,json,hashlib,sqlite3,threading,uuid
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

_RECALC_LOCK=threading.Lock()
_RECALC_JOBS={}


def _run_recalculate(root,overwrite_tags,progress=None):
 from libraries import contexts,invalidate
 from style_classifier import classify_record
 selected=contexts(root);prepared=[];count=0;changes=0
 total=sum(len(target.DATA) for target in selected)
 if progress:progress(phase='calculating',done=0,total=total)
 with contextlib.ExitStack() as stack:
  for target in selected:stack.enter_context(target.LOCK)
  for target in selected:
   rows=[];edits=target.edits() if not overwrite_tags else {}
   for record in target.DATA:
    result=classify_record(record);old_base=target.normalize_tags(record.get('baseTags',[]),record['alias'])
    rows.append((record['id'],result,old_base,edits.get(record['id'])));count+=1;changes+=result['tags']!=record.get('baseTags',[])
    if progress and (count%50==0 or count==total):progress(phase='calculating',done=count,total=total)
   prepared.append((target,rows))
  if progress:progress(phase='writing',done=count,total=total)
  def write(target,rows,c):
   now=target.now()
   if not overwrite_tags:
    to_insert=[];to_freeze=[]
    for rid,r,old_base,e in rows:
     if old_base==r['tags']:continue
     old_json=json.dumps(old_base,ensure_ascii=False)
     if e is None:
      to_insert.append((rid,old_json,now))
     elif not e.get('tags_manual',1) and not e.get('tag_sync_from'):
      to_freeze.append((old_json,now,rid))
    if to_insert:
     c.executemany("INSERT OR IGNORE INTO reviews (id,tags,confirmed_tags,ce,ce_status,perfect_ce,tags_manual,ce_manual,tag_sync_from,ce_sync_from,notes,reviewed,version,updated) VALUES (?,?,'[]',0,'unknown',0,1,0,'','','',0,1,?)",to_insert)
    if to_freeze:
     c.executemany("UPDATE reviews SET tags=?,tags_manual=1,updated=? WHERE id=?",to_freeze)
   c.executemany('INSERT INTO system_initials VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET tags=excluded.tags,evidence=excluded.evidence,rule_version=excluded.rule_version,updated=excluded.updated',[(rid,json.dumps(r['tags'],ensure_ascii=False),json.dumps(r['evidence'],ensure_ascii=False),r['version'],now) for rid,r,_,_ in rows])
   if overwrite_tags:
    c.executemany("UPDATE reviews SET tags=?,confirmed_tags='[]',tags_manual=0,tag_sync_from='',updated=? WHERE id=?",[(json.dumps(r['tags'],ensure_ascii=False),now,rid) for rid,r,_,_ in rows])
  backups=apply_batches(prepared,'initials',write)
  invalidate(root)
 msg=f'已完成：共处理 {count} 条，其中 {changes} 条流派标签已更新。' if overwrite_tags else f'已完成：共处理 {count} 条，其中 {changes} 条系统初始判定变化。'
 return dict(saved=True,records=count,changed=changes,overwriteTags=overwrite_tags,backups=backups,message=msg)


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
 if route.endswith('/recalculate/start'):
  if item.get('etag')!=rule_store.digest(rule_store.load()):raise ValueError('规则已变化，请先重新打开规则编辑器')
  overwrite_tags=bool(item.get('overwriteTags'))
  with _RECALC_LOCK:
   if any(j.get('status')=='running' for j in _RECALC_JOBS.values()):
    raise ValueError('已有判定更新正在进行，请稍候')
   total=sum(len(target.DATA) for target in contexts(root))
   job_id=uuid.uuid4().hex
   job={'jobId':job_id,'status':'running','phase':'calculating','done':0,'total':total,'overwriteTags':overwrite_tags}
   _RECALC_JOBS[job_id]=job
   for old_id in list(_RECALC_JOBS.keys())[:-8]:
    if _RECALC_JOBS[old_id].get('status')!='running':_RECALC_JOBS.pop(old_id,None)
  def update_progress(**kw):
   with _RECALC_LOCK:job.update(kw)
  def worker():
   try:
    res=_run_recalculate(root,overwrite_tags,progress=update_progress)
    with _RECALC_LOCK:job.update(status='done',phase='done',**res)
   except Exception as exc:
    with _RECALC_LOCK:job.update(status='error',phase='error',error=str(exc))
  threading.Thread(target=worker,daemon=True).start()
  with _RECALC_LOCK:return dict(job)
 if route.endswith('/recalculate/status'):
  job_id=str(item.get('jobId') or '')
  with _RECALC_LOCK:
   job=_RECALC_JOBS.get(job_id)
   if not job:raise ValueError('未找到更新任务')
   return dict(job)
 if route.endswith('/recalculate'):
  if item.get('etag')!=rule_store.digest(rule_store.load()):raise ValueError('规则已变化，请先重新打开规则编辑器')
  return _run_recalculate(root,bool(item.get('overwriteTags')))
 raise ValueError('未知规则操作')
