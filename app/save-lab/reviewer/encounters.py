"""Account-based encounter counts, deduplicated by match across active libraries."""
import threading,time
from pathlib import Path
LOCK=threading.RLock();CACHE={};GENERATION=0

def invalidate():
 global GENERATION
 with LOCK:CACHE.clear();GENERATION+=1

def counts(module):
 from libraries import main,contexts
 root=main(module);key=str(root.DB.resolve());now=time.monotonic()
 # Never hold the cache lock while resolving libraries: callers may already
 # own a library lock, and library discovery itself acquires the root lock.
 with LOCK:
  generation=GENERATION;previous=CACHE.get(key)
  if previous and now-previous['checked']<1:return previous['counts']
 modules=contexts(root);signature=[]
 for target in modules:
  values=[]
  for p in (target.DB,Path(str(target.DB)+'-wal')):
   try:st=p.stat();values.append((st.st_mtime_ns,st.st_size))
   except FileNotFoundError:values.append(None)
  signature.append((target.LIBRARY_KIND,len(target.DATA),values))
 if previous and signature==previous['signature']:
  with LOCK:
   if generation==GENERATION:previous['checked']=now
  return previous['counts']
 matches={}
 for target in modules:
  for r in target.DATA:
   if r.get('identity')=='队友' and r.get('steamId'):matches.setdefault(str(r['steamId']),set()).add(r['matchId'])
 result={sid:len(ids) for sid,ids in matches.items()}
 with LOCK:
  if generation==GENERATION:CACHE[key]={'checked':now,'signature':signature,'counts':result}
 return result

def history(module,steam_id):
 from libraries import main,contexts
 from player_library import steam_id as validate_id
 sid=validate_id(steam_id);groups={}
 for target in contexts(main(module)):
  with target.LOCK:
   records=list(target.DATA)
   matches={r['matchId'] for r in records if r.get('identity')=='队友' and str(r.get('steamId',''))==sid}
   edits=target.edits({r['id'] for r in records if r['matchId'] in matches})
   selected=[r for r in records if r['matchId'] in matches]
   visible=target.list_views(selected,edits)
   for r in visible:
    group=groups.setdefault(r['matchId'],{'matchId':r['matchId'],'date':r['date'],'boss':r.get('boss',''),'depth':r.get('depth',0),'win':r.get('win'), 'interrupted':bool(r.get('interrupted')),'people':{}})
    key=(r.get('rosterId') or r.get('seat'),r['id'])
    if key in group['people']:continue
    group['people'][key]={k:r.get(k) for k in ['id','name','role','color','rosterId','seat','identity','steamId','steamName','accountNotes','illegalCe','darkModifiedCe','perfectCe','suspectedCe','ceKinds','ce','ceStatus']}
    group['people'][key].update(tags=r['tags'],library=target.LIBRARY_KIND,libraryName=target.LIBRARY_TITLE)

 rows=sorted(groups.values(),key=lambda r:r['date'],reverse=True)
 for row in rows:row['people']=sorted(row['people'].values(),key=lambda r:(r.get('rosterId') or r.get('seat') or 9,r['id']))
 return {'steamId':sid,'matchCount':len(rows),'matches':rows}
