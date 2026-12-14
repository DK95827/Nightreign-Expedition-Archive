"""Bounded, incremental WebIO bodies; no OCR, game input, or web-write waits."""
import base64,collections,hashlib,json,os,queue,subprocess,threading,time,zlib
from pathlib import Path
from result_response_parser import parse_parts,MAX_BODY
from team_sessions import extract
READER=Path(__file__).resolve().parent.parent/'team-assistant/bin/ResultResponseReader.exe'
FLUSH_SECONDS=.05
POLL_SECONDS=.05

def latency_log(job,values,max_bytes=512*1024):
 # Diagnostics contain timings/counts only, never response bodies or account IDs.
 allowed={'stage','renderToReadyMs','eventToReadyMs','eventToCaptureMs','readerToCaptureMs','captureToRenderMs','eventToRenderMs','responses','pendingMatches'}
 path=Path(job)/'response-latency.jsonl'
 try:
  if path.exists() and path.stat().st_size>=max_bytes:os.replace(path,path.with_suffix('.previous.jsonl'))
  with path.open('a',encoding='utf8') as f:f.write(json.dumps({'time':time.time(),**{k:v for k,v in values.items() if k in allowed}})+'\n')
 except OSError:pass

class CaptureSignal:
 """Wake the overlay following publication. Timeout polling remains a fallback."""
 def __init__(self,job):
  import ctypes as c
  self.kernel=c.WinDLL('kernel32',use_last_error=True)
  self.kernel.CreateEventW.restype=c.c_void_p
  name='Local\\NEA-Sync-'+hashlib.sha256(str(Path(job).resolve()).casefold().encode()).hexdigest()
  self.handle=c.c_void_p(self.kernel.CreateEventW(None,False,False,name))
 def notify(self):
  if self.handle:self.kernel.SetEvent(self.handle)
 def wait(self):
  if not self.handle or self.kernel.WaitForSingleObject(self.handle,int(POLL_SECONDS*1000))==-1:
   time.sleep(POLL_SECONDS)
 def close(self):
  if self.handle:self.kernel.CloseHandle(self.handle);self.handle=None


class Assembler:
 def __init__(self):self.groups=collections.OrderedDict();self.seen=collections.OrderedDict();self.total=0
 def feed(self,part):
  data=base64.b64decode(part['dataBase64'],validate=True)
  if len(data)!=int(part['length']) or len(data)>MAX_BODY:raise ValueError('响应片段长度不符')
  now=time.monotonic()
  if 'eventAt' in part:
   fingerprint=(str(part['requestId']),part['eventAt'],part.get('index'),hashlib.sha256(data).digest())
   if fingerprint in self.seen:return [],[]
   self.seen[fingerprint]=True
   while len(self.seen)>4096:self.seen.popitem(last=False)
  key=str(part['requestId'])
  for old,group in list(self.groups.items()):
   if now-group['time']>60 or old==key and data.startswith(b'\x1f\x8b') and (part.get('index')==0 or group.get('complete')):
    self.total-=group['bytes'];del self.groups[old]
  group=self.groups.setdefault(key,{'parts':[],'bytes':0,'time':now,'gzip':data.startswith(b'\x1f\x8b')});self.groups.move_to_end(key)
  if group['bytes']+len(data)>MAX_BODY:
   self.total-=group['bytes'];del self.groups[key];raise ValueError('单一响应超过16MB限制')
  group['parts'].append(part);group['bytes']+=len(data);group['time']=now;self.total+=len(data)
  while self.total>64*1024*1024 or len(self.groups)>128:
   old,removed=self.groups.popitem(last=False);self.total-=removed['bytes']
  if key not in self.groups:return [],[]
  try:results=[p['result'] for p in parse_parts(group['parts'])]
  except (ValueError,zlib.error):return [],[]  # A fragmented gzip body is not complete yet.
  teams=extract(group['parts']);complete=group['gzip']
  if not complete and data.rstrip().endswith((b'}',b']')):
   try:
    body=b''.join(base64.b64decode(p['dataBase64'],validate=True) for p in group['parts'])
    json.loads(body.decode('utf-8-sig'));complete=True
   except (ValueError,UnicodeError):pass
  # A completed body must not be reparsed on every later response that reuses
  # the same WinHTTP request pointer. Partial outer objects are retained.
  if complete:self.total-=group['bytes'];self.groups.pop(key,None)
  return results,teams

class Reader:
 def __init__(self,session,pid,job):
  self.available=threading.Event();self.queue=queue.Queue(maxsize=512);self.closed=threading.Event();self.ready=False;self.error=None
  path=Path(job)/'realtime-reader.log'
  if path.exists() and path.stat().st_size>1024*1024:path.write_text('',encoding='utf8')
  self.log=path.open('a',encoding='utf8')
  import sys
  sys.path.insert(0,str(READER.parent.parent))
  from native_paths import native_path
  self.process=subprocess.Popen([native_path(READER,config=True),'--session',session,'--pid',str(pid)],cwd=READER.parent,stdout=subprocess.PIPE,stderr=self.log,text=True,encoding='utf-8-sig',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW)
  self.thread=threading.Thread(target=self.read,daemon=True);self.thread.start()
 def read(self):
  try:
   for line in self.process.stdout:
    if self.closed.is_set():break
    try:item=json.loads(line)
    except ValueError:continue
    if item.get('kind')=='ready':self.ready=True;continue
    if item.get('kind') in ('error','decode-error'):self.error=item.get('error','实时读取失败');continue
    while not self.closed.is_set():
     try:self.queue.put(item,timeout=.05);self.available.set();break
     except queue.Full:pass
  finally:
   self.process.stdout.close()
   if not self.closed.is_set():self.error=self.error or '实时读取进程已退出'
 def drain(self):
  self.available.clear()
  values=[]
  for _ in range(128):
   try:values.append(self.queue.get_nowait())
   except queue.Empty:break
  return values
 def close(self):
  self.closed.set()
  if self.process.poll() is None:
   self.process.terminate()
   try:self.process.wait(timeout=3)
   except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=3)
  self.thread.join(timeout=1);self.log.close()
