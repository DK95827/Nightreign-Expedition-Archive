"""Background-only website I/O; the display never waits for a database write."""
import threading,time
from model import api,pending,matches

class SyncPipeline:
 def __init__(self,url,records,request=api):
  self.url=url;self.request=request;self.lock=threading.RLock();self.wake=threading.Event();self.stop=threading.Event()
  self.records={r['id']:r for r in records};self.queue={};self.active={};self.failures={};self.intents={};self.saved=set();self.version=0;self.refresh_error=''
  self.thread=threading.Thread(target=self.run,daemon=True)
 def start(self):self.thread.start()
 def snapshot(self):
  with self.lock:return {'records':list(self.records.values()),'queued':len(self.queue),'active':len(self.active),'failures':dict(self.failures),'written':len(self.saved),'version':self.version,'refreshError':self.refresh_error}
 def enqueue(self,people):
  with self.lock:
   for person in people:
    rid=person['id']
    if not person.get('steamId') or self.records.get(rid,{}).get('steamId') or rid in self.queue or rid in self.active or rid in self.failures:continue
    self.queue[rid]=dict(person);self.intents[rid]=dict(person);self.version+=1
  self.wake.set()
 def retry(self):
  with self.lock:
   for rid in list(self.failures):self.queue[rid]=self.intents[rid]
   self.failures.clear();self.version+=1
  self.wake.set()
 def run(self):
  refreshed=time.monotonic()
  while not self.stop.is_set():
   with self.lock:
    batch=dict(list(self.queue.items())[:8])
    for rid in batch:self.queue.pop(rid)
    self.active=batch
    if batch:self.version+=1
   if batch:
    try:
     response=self.request(self.url,'/api/steam-sync/supplement',{'items':[{'id':rid,'steamId':p['steamId']} for rid,p in batch.items()]})
     written={r['id']:r['steamId'] for r in response.get('written',[])};errors={r['id']:r['error'] for r in response.get('errors',[])}
     with self.lock:
      for rid,person in batch.items():
       if written.get(rid)==person['steamId']:
        self.records[rid]={**self.records.get(rid,person),'steamId':person['steamId']};self.saved.add(rid);self.failures.pop(rid,None)
       else:self.failures[rid]={**person,'error':errors.get(rid,'网页未确认写入结果')}
    except Exception as exc:
     with self.lock:
      for rid,person in batch.items():self.failures[rid]={**person,'error':str(exc)}
    finally:
     with self.lock:self.active={};self.version+=1
    continue
   if time.monotonic()-refreshed>=3:
    try:
     records=self.request(self.url,'/api/steam-sync/records')['records']
     with self.lock:
      self.records={r['id']:r for r in records};self.refresh_error=''
      for rid,person in list(self.failures.items()):
       if self.records.get(rid,{}).get('steamId')==person['steamId']:self.failures.pop(rid)
      self.version+=1
    except Exception as exc:
     with self.lock:self.refresh_error=str(exc);self.version+=1
    refreshed=time.monotonic()
   self.wake.wait(.2);self.wake.clear()
 def close(self):self.stop.set();self.wake.set();self.thread.join(timeout=65)

def progress(snapshot,records,captures,failures):
 rows=pending(snapshot,records,captures);unread=[];ready={}
 eligible={mid for mid,m in matches(snapshot['manifest']).items() if m['mode']==2 and m['depth'] in range(1,6) and len(m['players'])==3}
 stored=sum(bool(r.get('steamId')) for r in records if r.get('identity')!='本人' and r['id'].split('::')[-1].rsplit(':',1)[0] in eligible)
 for row in rows:
  missing=[]
  for person in row['missing']:
   if person['steamId']:ready[person['id']]=person
   else:missing.append(person)
  if missing:unread.append({**row,'missing':missing})
 return {'pending':unread,'pendingMatches':len(unread),'pendingPlayers':sum(len(r['missing']) for r in unread),'ready':list(ready.values()),'storedPlayers':stored,'syncPendingPlayers':sum(rid not in failures for rid in ready),'syncFailedPlayers':len(failures)}
