"""Explicit per-record Steam links and account-level CE source reconciliation."""
import contextlib,hashlib,json,os,threading,time,traceback,uuid
from pathlib import Path
import player_library as book
from ce_labels import kind as ce_kind
# Root/server locks must be acquired before this lock. Callers such as
# live_assistant and save imports keep the root lock held while calling sync().
LOCK=threading.RLock()
CACHE_VERSION=1
CACHE_FILENAME='player-record-sources-v1.json'
_MISS=object()
_SOURCE_KEYS=('steamId','ceKind','name','date','library','libraryName','recordId','manualCe')
_STARTUP_LOCK=threading.Lock();_STARTUP_BACKGROUND_STARTED=False
_PAGE_READY=threading.Event();_PAGE_READY_WAIT=12.0;_PAGE_READY_SETTLE=5.0


def _canonical(value):
 return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),default=str)


def _cache_path(root):
 return Path(root.DB).parent/'cache'/CACHE_FILENAME


def _file_token(path):
 try:
  stat=path.stat();return [stat.st_size,stat.st_mtime_ns]
 except OSError:
  return None


def _file_hash(path):
 try:return hashlib.sha256(Path(path).read_bytes()).hexdigest()
 except OSError:return None


def _pending_record_notes_digest():
 try:return hashlib.sha256(_canonical(book.record_notes()).encode('utf8')).hexdigest()
 except Exception:return _file_hash(book.path())


def _db_token(path):
 token=_file_token(path)
 wal=Path(str(path)+'-wal')
 try:
  stat=wal.stat();waltoken=[stat.st_size,stat.st_mtime_ns] if stat.st_size else None
 except OSError:waltoken=None
 return {'main':token,'wal':waltoken}


def _code_files():
 reviewer=Path(__file__).resolve().parent;save_lab=reviewer.parent
 return (
  reviewer/'player_record_links.py',reviewer/'ce_library.py',reviewer/'ce_library_service.py',
  reviewer/'effective_rules.py',reviewer/'rule_store.py',reviewer/'relic_legality.py',
  reviewer/'runtime_parameters.py',reviewer/'ce_tags.py',reviewer/'build_presets.py',
  reviewer/'drawable_catalog.py',reviewer/'data/effective-rules-default.json',
  reviewer/'data/effect-activation.json',reviewer/'data/decision-rules-default.json',
  save_lab/'ce_labels.py',save_lab/'tag_policy.py',save_lab/'ce_marking.py',
  reviewer/'player_library.py',reviewer.parents[1]/'relic-lab/data/relic-runtime.json.gz',
 )


def _code_tokens():
 base=Path(__file__).resolve().parent.parents[1];tokens=[]
 for path in _code_files():
  try:label=str(path.relative_to(base))
  except ValueError:label=path.name
  tokens.append([label,_file_hash(path)])
 return tokens


def _source_cache_signature(ce_snapshot):
 import rule_store,effective_rules,ce_marking
 from relic_legality import MANIFEST,VERSION as RELIC_VERSION
 payload={
  'cacheVersion':CACHE_VERSION,
  'rules':rule_store.digest(rule_store.load()),
  'effectiveRules':effective_rules.digest(effective_rules.load()),
  'marking':ce_marking.flags(),
  'ceLibrary':{'revision':ce_snapshot.get('revision'),'settings':ce_snapshot.get('settings'),
               'keys':sorted(ce_snapshot.get('keys') or ())},
  'relicVersion':RELIC_VERSION,
  'relicManifest':hashlib.sha256(_canonical(MANIFEST).encode('utf8')).hexdigest(),
  'files':_code_tokens(),
 }
 return hashlib.sha256(_canonical(payload).encode('utf8')).hexdigest()


def _source_state_signature(root):
 """Cheap whole-sync validity check: file/DB tokens, contents of small rules."""
 from libraries import definitions
 from player_library import select_store
 select_store(root)
 rules=Path(os.environ['NIGHTREIGN_RULES_FILE']) if os.environ.get('NIGHTREIGN_RULES_FILE') else ((Path(os.environ['NIGHTREIGN_SHARED_CE_DB']).parent if os.environ.get('NIGHTREIGN_SHARED_CE_DB') else Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'NightreignShared')/'decision-rules.json')
 effective=Path(os.environ.get('NIGHTREIGN_EFFECTIVE_RULES',rules.with_name('effective-rules.json')))
 marking=Path(os.environ.get('NIGHTREIGN_CE_MARKING',rules.with_name('ce-marking.json')))
 main_data=Path(os.environ.get('NIGHTREIGN_MAIN_DATA',root.ROOT/'data'))
 libraries=[]
 for descriptor in definitions(root):
  library=descriptor['id']
  if library=='current':folder=root.DB.parent;data_folder=main_data;db_path=root.DB
  elif library=='legacy':folder=root.LEGACY_ROOT/'data'
  else:folder=root.DB.parent/'libraries'/library/'data'
  if library!='current':data_folder=folder;db_path=folder/'reviews.sqlite'
  libraries.append({'id':library,'name':descriptor.get('name',''),'format':descriptor.get('format',''),
                    'records':_file_token(data_folder/'records.json'),'db':_db_token(db_path)})
 ce_library=Path(os.environ['NIGHTREIGN_SHARED_CE_DB']) if os.environ.get('NIGHTREIGN_SHARED_CE_DB') else None
 payload={
  'cacheVersion':CACHE_VERSION,
  'rules':_file_hash(rules),'effectiveRules':_file_hash(effective),'marking':_file_hash(marking),
  'recordNotes':_pending_record_notes_digest(),
  'sourceMetadata':_file_hash(main_data/'source-metadata.json'),
  'ceLibrary':_db_token(ce_library) if ce_library is not None else None,
  'libraries':libraries,
  'code':_code_tokens(),
 }
 return hashlib.sha256(_canonical(payload).encode('utf8')).hexdigest()


def _source_structure_signature(root,global_signature):
 """Validity of cached sources except the review DB rows changed by one save."""
 from libraries import definitions
 main_data=Path(os.environ.get('NIGHTREIGN_MAIN_DATA',root.ROOT/'data'))
 libraries=[]
 for descriptor in definitions(root):
  library=descriptor['id']
  if library=='current':data_folder=main_data
  elif library=='legacy':data_folder=root.LEGACY_ROOT/'data'
  else:data_folder=root.DB.parent/'libraries'/library/'data'
  libraries.append({'id':library,'name':descriptor.get('name',''),'format':descriptor.get('format',''),
                    'records':_file_token(data_folder/'records.json')})
 payload={'cacheVersion':CACHE_VERSION,'global':global_signature,
          'recordNotes':_pending_record_notes_digest(),
          'sourceMetadata':_file_hash(main_data/'source-metadata.json'),
          'libraries':libraries}
 return hashlib.sha256(_canonical(payload).encode('utf8')).hexdigest()


def _fast_cache_sources(cache):
 entries=cache.get('records');linked=cache.get('linkedIds')
 if not isinstance(entries,dict) or not isinstance(linked,list):return None
 if cache.get('entriesDigest')!=hashlib.sha256(_canonical(entries).encode('utf8')).hexdigest():return None
 sources={}
 for key,entry in entries.items():
  if not isinstance(entry,dict):return None
  source=entry.get('source')
  if source is not None and (not isinstance(source,dict) or any(k not in source for k in _SOURCE_KEYS)):return None
  if source is not None:sources[key]=source
 return sources,linked


def _record_fingerprint(record,saved,initial,library_title):
 try:
  material={
   'record':{key:record.get(key) for key in ('id','steamId','name','date','role','alias','identity','baseTags','relics','relicAudit','legacyFormat')},
   'saved':saved,'initial':initial,'libraryTitle':library_title,
  }
  return hashlib.sha256(_canonical(material).encode('utf8')).hexdigest()
 except (TypeError,ValueError):
  return ''


def _load_source_cache(path):
 try:
  if path.stat().st_size>64*1024*1024:return None
  data=json.loads(path.read_text('utf8'))
 except (OSError,ValueError):
  return None
 if not isinstance(data,dict) or data.get('version')!=CACHE_VERSION or not isinstance(data.get('records'),dict):return None
 return data


def _cached_source(entries,key,fingerprint,initial):
 if not fingerprint or not isinstance(initial,dict):return _MISS
 entry=entries.get(key)
 if not isinstance(entry,dict) or entry.get('fingerprint')!=fingerprint:return _MISS
 source=entry.get('source')
 if source is not None and (not isinstance(source,dict) or any(k not in source for k in _SOURCE_KEYS)):return _MISS
 return source


def _write_source_cache(path,data):
 temporary=None
 try:
  path.parent.mkdir(parents=True,exist_ok=True)
  temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
  temporary.write_text(json.dumps(data,ensure_ascii=False,separators=(',',':')),encoding='utf8')
  os.replace(temporary,path)
 except (OSError,TypeError,ValueError):
  if temporary is not None:
   try:temporary.unlink(missing_ok=True)
   except OSError:pass

def _fast_sync(root,old_cache):
 try:state=_source_state_signature(root)
 except Exception:state=None
 if state and old_cache and old_cache.get('state')==state:
  loaded=_fast_cache_sources(old_cache)
  if loaded is not None:
   sources,linked=loaded
   with root.LOCK,LOCK:
    book.select_store(root)
    result=book.reconcile_sources(sources)
    from encounters import invalidate
    invalidate()
    from steam_profiles import start
    start(root,set(linked))
   return result
 return _MISS

def _sync_incremental(module,changed):
 """Recompute only review records whose source can change after one save."""
 from libraries import main,contexts
 root=main(module)
 if not isinstance(changed,(list,tuple,set)) or not changed:return _MISS
 from ce_library_service import audit,ensure
 import ce_library,ce_tags,rule_store,effective_rules,ce_marking
 ensure(module);ce_snapshot=ce_library.snapshot()
 global_signature=_source_cache_signature(ce_snapshot)
 keys=[]
 for key in changed:
  if isinstance(key,str) and key not in keys:keys.append(key)
 if not keys:return _MISS
 cache_path=_cache_path(root)
 with root.LOCK,LOCK:
  book.select_store(root)
  old_cache=_load_source_cache(cache_path)
  if not old_cache or old_cache.get('global')!=global_signature:return _MISS
  try:structure=_source_structure_signature(root,global_signature)
  except Exception:return _MISS
  if old_cache.get('struct')!=structure:return _MISS
  loaded=_fast_cache_sources(old_cache)
  if loaded is None:return _MISS
  sources,linked=loaded
  linked_ids=set(linked)
  instances={instance.LIBRARY_KIND:instance for instance in contexts(root)}
  groups={}
  for key in keys:
   if ':' not in key:return _MISS
   library,rid=key.split(':',1)
   instance=instances.get(library)
   if instance is None or rid not in instance.BYID:return _MISS
   groups.setdefault(instance,set()).add(rid)
  from encounters import invalidate
  invalidate()
  next_entries=dict(old_cache['records'])
  with rule_store.preview(rule_store.load()),effective_rules.read_scope(),ce_marking.read_scope():
   for instance,rids in groups.items():
    with instance.LOCK,ce_tags.batch(instance) as initials:
     pending=book.record_notes()
     edits=instance.edits(rids)
     for rid in rids:
      key=instance.LIBRARY_KIND+':'+rid;record=instance.BYID[rid]
      if not record.get('steamId'):
       next_entries.pop(key,None);sources.pop(key,None);continue
      try:sid=book.steam_id(record['steamId'])
      except ValueError:return _MISS
      if rid in pending:book.merge_record_note(rid,sid)
      saved=edits.get(rid) or {};initial=initials.get(rid)
      fingerprint=_record_fingerprint(record,saved,initial,instance.LIBRARY_TITLE) if isinstance(initial,dict) else ''
      evidence=audit(record)
      tags=instance.normalize_tags(json.loads(saved['tags']) if saved and (saved.get('tags_manual',1) or saved.get('tag_sync_from')) else record['baseTags'],record['alias'])
      judgment=ce_library.evaluate(record,evidence,current=ce_snapshot,tags=tags)
      initial=ce_tags.initial(instance,record,judgment)
      editable=ce_tags.resolve(initial,saved,apply_policy=False)
      kind=ce_kind(illegal=evidence.get('visibleIllegalCe',evidence.get('illegalCe',False)),dark=evidence.get('darkModifiedCe'),perfect=editable['perfect'],suspected=editable['suspected'])
      source={'steamId':sid,'ceKind':kind,'name':record['name'],'date':record['date'],'library':instance.LIBRARY_KIND,'libraryName':instance.LIBRARY_TITLE,'recordId':record['id'],'manualCe':bool(initial.get('manualOverride') or saved.get('ce_manual') or saved.get('ce_sync_from'))} if kind else None
      if source:sources[key]=source;linked_ids.add(sid)
      else:sources.pop(key,None)
      if not fingerprint:fingerprint=_record_fingerprint(record,saved,initial,instance.LIBRARY_TITLE)
      next_entries[key]={'fingerprint':fingerprint,'source':source}
  result=book.reconcile_sources(sources)
  from steam_profiles import start
  start(root,linked_ids)
  try:state=_source_state_signature(root)
  except Exception:state=None
  cache={'version':CACHE_VERSION,'global':global_signature,'records':next_entries,'struct':_source_structure_signature(root,global_signature)}
  if state:cache.update(state=state,linkedIds=sorted(linked_ids),entriesDigest=hashlib.sha256(_canonical(next_entries).encode('utf8')).hexdigest())
  _write_source_cache(cache_path,cache)
  return result


def sync_review(module,changed):
 """Use a source cache delta for review edits; fall back to a full sync if unsafe."""
 result=_sync_incremental(module,changed)
 return sync(module) if result is _MISS else result


def _background_startup_sync(module):
 from libraries import main
 root=main(module)
 try:
  _PAGE_READY.wait(timeout=_PAGE_READY_WAIT)
  time.sleep(_PAGE_READY_SETTLE)
  sync(module,fast=True)
 except Exception:
  try:
   with (root.DB.parent/'errors.log').open('a',encoding='utf8') as f:traceback.print_exc(file=f)
  except OSError:pass

def _schedule_background_startup_sync(module):
 global _STARTUP_BACKGROUND_STARTED
 with _STARTUP_LOCK:
  if _STARTUP_BACKGROUND_STARTED:return
  _STARTUP_BACKGROUND_STARTED=True
 threading.Thread(target=_background_startup_sync,args=(module,),daemon=True,name='StartupSourceSync').start()

def notify_page_ready():
 _PAGE_READY.set()

def sync_startup(module):
 """Use a warm cache synchronously; a cold cache rebuilds after the first page paints."""
 from libraries import main
 root=main(module);old_cache=_load_source_cache(_cache_path(root))
 result=_fast_sync(root,old_cache)
 if result is not _MISS:return result
 _schedule_background_startup_sync(module)

def supplement_many(module,items):
 """Fill verified empty links, backing up and reconciling once per batch."""
 from libraries import main,context
 if not isinstance(items,list) or not 1<=len(items)<=2048:raise ValueError('每批需提供1～2048个账号')
 root=main(module);groups={};errors=[];written=[];seen=set()
 for item in items:
  rid=item.get('id') if isinstance(item,dict) else None
  try:
   if not isinstance(rid,str) or rid in seen:raise ValueError('人员编号缺失或重复')
   seen.add(rid);library,raw=rid.split('::',1) if '::' in rid else ('current',rid);instance=context(root,library)
   sid=book.steam_id(item.get('steamId',''))
   if raw not in instance.BYID:raise ValueError('人员记录不存在')
   if instance.BYID[raw].get('identity')=='本人':raise ValueError('自动 SteamID 补全只处理队友')
   groups.setdefault(library,(instance,[]))[1].append((rid,raw,sid))
  except (ValueError,TypeError) as exc:errors.append({'id':rid,'error':str(exc)})
 changed=False
 for instance,rows in groups.values():
  with instance.LOCK:
   accepted=[]
   for wire,raw,sid in rows:
    old=instance.BYID[raw].get('steamId','')
    if old and str(old)!=sid:errors.append({'id':wire,'error':'已有不同的Steam账号，保留原链接，不自动覆盖'})
    elif old:written.append({'id':wire,'steamId':sid})
    else:accepted.append((wire,raw,sid))
   if accepted:
    instance.backup()
    with instance.connect() as c:
     for wire,raw,sid in accepted:c.execute('INSERT INTO record_accounts VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET steam_id=excluded.steam_id,profile_url=excluded.profile_url,updated=excluded.updated',(raw,sid,'https://steamcommunity.com/profiles/'+sid+'/',instance.now()))
    instance.load_additions();changed=True
    written.extend({'id':wire,'steamId':sid} for wire,raw,sid in accepted)
 if changed:sync(root)
 return {'written':written,'errors':errors}

def sync(module,fast=False):
 """Reconcile player CE sources. fast skips re-evaluation when every input is unchanged;
 otherwise each record is checked separately so only changed records are recalculated."""
 from libraries import main,contexts
 root=main(module);cache_path=_cache_path(root);old_cache=_load_source_cache(cache_path)
 if fast:
  result=_fast_sync(root,old_cache)
  if result is not _MISS:return result
 from ce_library_service import audit,ensure
 import ce_library,ce_tags,rule_store,effective_rules,ce_marking
 ensure(module);ce_snapshot=ce_library.snapshot()
 from encounters import invalidate
 invalidate()
 sources={};pending_notes=book.record_notes()
 global_signature=_source_cache_signature(ce_snapshot)
 old_entries=old_cache.get('records',{}) if old_cache and old_cache.get('global')==global_signature else {}
 next_entries={};linked_ids=set()
 with root.LOCK,LOCK:
  book.select_store(root)
  with rule_store.preview(rule_store.load()),effective_rules.read_scope(),ce_marking.read_scope():
   for instance in contexts(root):
    with instance.LOCK,ce_tags.batch(instance) as initials:
     linked=[r for r in instance.DATA if r.get('steamId')]
     linked_ids.update(str(r['steamId']) for r in linked)
     edits=instance.edits({r['id'] for r in linked})
     for r in linked:
      try:sid=book.steam_id(r['steamId'])
      except ValueError:continue
      if r['id'] in pending_notes:book.merge_record_note(r['id'],sid)
      saved=edits.get(r['id']) or {};key=instance.LIBRARY_KIND+':'+r['id']
      initial=initials.get(r['id'])
      fingerprint=_record_fingerprint(r,saved,initial,instance.LIBRARY_TITLE) if isinstance(initial,dict) else ''
      cached=_cached_source(old_entries,key,fingerprint,initial)
      if cached is not _MISS:
       next_entries[key]={'fingerprint':fingerprint,'source':cached}
       if cached is not None:sources[key]=cached
       continue
      evidence=audit(r);kind=None
      tags=instance.normalize_tags(json.loads(saved['tags']) if saved and (saved.get('tags_manual',1) or saved.get('tag_sync_from')) else r['baseTags'],r['alias'])
      judgment=ce_library.evaluate(r,evidence,current=ce_snapshot,tags=tags)
      initial=ce_tags.initial(instance,r,judgment)
      editable=ce_tags.resolve(initial,saved,apply_policy=False)
      kind=ce_kind(illegal=evidence.get('visibleIllegalCe',evidence.get('illegalCe',False)),dark=evidence.get('darkModifiedCe'),perfect=editable['perfect'],suspected=editable['suspected'])
      source={'steamId':sid,'ceKind':kind,'name':r['name'],'date':r['date'],'library':instance.LIBRARY_KIND,'libraryName':instance.LIBRARY_TITLE,'recordId':r['id'],'manualCe':bool(initial.get('manualOverride') or saved.get('ce_manual') or saved.get('ce_sync_from'))} if kind else None
      if source:sources[key]=source
      if not fingerprint:fingerprint=_record_fingerprint(r,saved,initial,instance.LIBRARY_TITLE)
      if fingerprint:next_entries[key]={'fingerprint':fingerprint,'source':source}
  result=book.reconcile_sources(sources)
  from steam_profiles import start
  start(root,set(linked_ids))
  try:state=_source_state_signature(root)
  except Exception:state=None
  cache={'version':CACHE_VERSION,'global':global_signature,'records':next_entries}
  try:cache['struct']=_source_structure_signature(root,global_signature)
  except Exception:pass
  if state:cache.update(state=state,linkedIds=sorted(linked_ids),entriesDigest=hashlib.sha256(_canonical(next_entries).encode('utf8')).hexdigest())
  _write_source_cache(cache_path,cache)
  return result

def save_link(module,item,query):
 from libraries import selected,context,locate
 ids=selected(module,query);rid=item.get('id','')
 if not isinstance(rid,str):raise ValueError('记录编号无效')
 if len(ids)>1:instance,rid=locate(module,rid,ids)
 else:instance=context(module,ids[0]);rid=rid.split('::')[-1]
 if rid not in instance.BYID:raise ValueError('人员记录不存在')
 value=item.get('value','')
 if not isinstance(value,str):raise ValueError('Steam链接格式不正确')
 resolved=book.resolve(value) if value.strip() else None
 book.select_store(module)
 with instance.LOCK:
  old_sid=instance.BYID[rid].get('steamId','')
  if item.get('onlyIfEmpty'):
   if not resolved:raise ValueError('补充账号不能清除已有链接')
   if old_sid and str(old_sid)!=resolved['steamId']:raise ValueError('已有不同的Steam账号，保留原链接，不自动覆盖')
  if not resolved and old_sid:
   old_note=book.account_note(old_sid)['notes'];pending=book.record_note(rid)['notes'];book.record_note(rid,' '.join(dict.fromkeys((pending+' '+old_note).split())))
  instance.backup()
  with instance.connect() as c:
   if resolved:c.execute('INSERT INTO record_accounts VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET steam_id=excluded.steam_id,profile_url=excluded.profile_url,updated=excluded.updated',(rid,resolved['steamId'],resolved['profileUrl'],instance.now()))
   else:c.execute('INSERT INTO record_accounts VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET steam_id=excluded.steam_id,profile_url=excluded.profile_url,updated=excluded.updated',(rid,'','',instance.now()))
  instance.load_additions()
  book.select_store(module)
  book.merge_account_notes(old_sid,instance.BYID[rid].get('steamId',''))
  book.merge_record_note(rid,instance.BYID[rid].get('steamId',''))
 report=sync(module);row=instance.view(instance.BYID[rid],instance.edit(rid),True)
 if len(ids)>1:
  from libraries import qualify
  row['id']=qualify(instance.LIBRARY_KIND,rid)
 return {'record':row,'playerLibrary':report}

def player_note(module,item,query):
 from libraries import main,selected,context,locate
 root=main(module);rid=item.get('id',query.get('id',[''])[0]);book.select_store(root)
 if not isinstance(rid,str):raise ValueError('记录编号无效')
 owner=item.get('liveOwner',query.get('liveOwner',[''])[0]);mid=item.get('liveMatch',query.get('liveMatch',[''])[0])
 if owner and mid:
  import live_assistant as live,live_web
  with live.LOCK,root.LOCK:
   raw=rid.split('::')[-1]
   if raw.rsplit(':',1)[0]!=mid:raise ValueError('记录不属于本场')
   record=live_web.view(root,owner,mid,int(raw.rsplit(':',1)[1]));sid=record.get('steamId','')
 else:
  ids=selected(module,query)
  if len(ids)>1:instance,raw=locate(module,rid,ids)
  else:instance=context(module,ids[0]);raw=rid.split('::')[-1]
  if raw not in instance.BYID:raise ValueError('人员记录不存在')
  sid=instance.BYID[raw].get('steamId','')
 value=item.get('notes');base=item.get('baseNotes')
 if sid:
  if value is not None and item.get('unlinked'):
   book.record_note(raw,value,base);book.merge_record_note(raw,sid);result=book.account_note(sid)
  else:
   book.merge_record_note(raw,sid);result=book.account_note(sid,value,base)
 else:result=book.record_note(raw,value,base)
 return {**result,'recordId':rid,'steamId':sid}
