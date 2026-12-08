"""Filter raw rows first; aggregate saved reviews without rerunning relic detection."""
import collections,contextlib,threading,time
from pathlib import Path
from statistics_report import filter_records_by_date,statistics_selection

LOCK=threading.RLock()
CACHE=collections.OrderedDict()
MAX_ENTRIES=8

def _file(path):
 try:
  s=path.stat();return s.st_size,s.st_mtime_ns
 except FileNotFoundError:return None

def _key(instances,start,end):
 root=getattr(instances[0],'PARENT_LIBRARY',None) or instances[0]
 profiles=root.DB.parent/'steam-profiles.sqlite'
 import rule_store,player_library,ce_marking
 return (ce_marking.payload()['revision'],_file(rule_store.path()),_file(player_library.path()),_file(profiles),_file(Path(str(profiles)+'-wal')),tuple((str(m.DB.absolute()),id(m.DATA),_file(m.DB),_file(Path(str(m.DB)+'-wal'))) for m in instances),start,end)

def get(module,query,ids=None,details=False):
 import libraries
 import ce_library
 from ce_library_service import ensure
 ensure(module);ce_snapshot=ce_library.snapshot()
 started=time.perf_counter();root=libraries.main(module)
 if ids is None:ids=[module.LIBRARY_KIND]
 instances=[libraries.context(root,library) for library in ids]
 start=query.get('dateFrom',[''])[0];end=query.get('dateTo',[''])[0]
 filter_records_by_date([],start,end)
 with LOCK,contextlib.ExitStack() as stack:
  stack.enter_context(root.LOCK)
  for instance in instances:stack.enter_context(instance.LOCK)
  key=(_key(instances,start,end),query.get('depths',[''])[0],ce_snapshot['revision']);entry=CACHE.get(key);hit=entry is not None
  if entry is None:
   # A profile DB update invalidates this report immediately, including during
   # the short nickname-cache TTL; do not freeze an old name in a new report.
   from steam_profiles import CACHE as profile_cache,LOCK as profile_lock,database as profile_database
   with profile_lock:profile_cache.pop(str(profile_database(root)),None)
   records=[];seen=set()
   for instance in instances:
    selected=filter_records_by_date(instance.DATA,start,end)
    edits=instance.edits({r['id'] for r in selected})
    from statistics_rows import build
    for row in build(instance,[r for r in selected if r['id'] not in seen],edits):
     rid=row['id']
     if len(ids)>1:row['id']=libraries.qualify(instance.LIBRARY_KIND,rid)
     records.append(row);seen.add(rid)
   records.sort(key=lambda r:(r['date'],r['id']),reverse=True)
   records,report=statistics_selection(records,query)
   entry={'records':records,'report':report};key=(_key(instances,start,end),query.get('depths',[''])[0],ce_snapshot['revision']);CACHE[key]=entry
   while len(CACHE)>MAX_ENTRIES:CACHE.popitem(last=False)
  else:CACHE.move_to_end(key)
  records=entry['records']
  if details and records:
   from ce_library_service import ensure
   import ce_library
   ensure(root);revision=ce_library.revision()
   if entry.get('detailRevision')!=revision:
    rich=[];edits={i.LIBRARY_KIND:i.edits({r['id'].split('::')[-1] for r in records if r['library']==i.LIBRARY_KIND}) for i in instances}
    by_id={}
    for instance in instances:
     wanted=[row['id'].split('::')[-1] for row in records if row['library']==instance.LIBRARY_KIND]
     views=instance.list_views([instance.BYID[rid] for rid in wanted],edits[instance.LIBRARY_KIND],full=True)
     for full in views:
      key=(instance.LIBRARY_KIND,full['id']);by_id[key]=full
    for row in records:
     full=dict(by_id[row['library'],row['id'].split('::')[-1]]);full['id']=row['id'];rich.append(full)
    entry.update(detailRecords=rich,detailRevision=ce_library.revision())
   records=entry['detailRecords']
  return records,{**entry['report'],'cacheHit':hit,'elapsedSeconds':round(time.perf_counter()-started,4)}
