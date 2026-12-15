"""Shared opt-in automatic labels; changing switches never deletes human edits."""
import contextlib,contextvars,hashlib,json,os,threading,time,uuid
from pathlib import Path
import msvcrt

DEFAULTS={key:True for key in ('styles','illegal','dark','perfect','suspected')}
LOCK=threading.RLock();_cache={}
_SCOPE=contextvars.ContextVar('ce_marking_scope',default=None)

def path():
 if os.environ.get('NIGHTREIGN_CE_MARKING'):return Path(os.environ['NIGHTREIGN_CE_MARKING'])
 if os.environ.get('NIGHTREIGN_RULES_FILE'):return Path(os.environ['NIGHTREIGN_RULES_FILE']).with_name('ce-marking.json')
 parent=Path(os.environ['NIGHTREIGN_SHARED_CE_DB']).parent if os.environ.get('NIGHTREIGN_SHARED_CE_DB') else Path(os.environ['LOCALAPPDATA'])/'NightreignShared'
 return parent/'ce-marking.json'

def flags():
 scoped=_SCOPE.get()
 if scoped is not None:return dict(scoped)
 p=path()
 try:s=p.stat();key=(str(p),s.st_mtime_ns,s.st_size)
 except FileNotFoundError:key=(str(p),None)
 with LOCK:
  if key not in _cache:
   value=json.loads(p.read_text('utf8')).get('flags',{}) if key[1] is not None else {}
   if any(k not in DEFAULTS or type(v)is not bool for k,v in value.items()):raise ValueError('自动标注设置无效')
   _cache.clear();_cache[key]={**DEFAULTS,**value}
 return dict(_cache[key])

@contextlib.contextmanager
def read_scope():
 # One file-state check per batch instead of one per evaluated record.
 value=flags();token=_SCOPE.set(value)
 try:yield value
 finally:_SCOPE.reset(token)

def payload():
 value=flags();revision=hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
 return {'flags':value,'revision':revision}

def update(changes):
 if not isinstance(changes,dict) or not changes or any(k not in DEFAULTS or type(v)is not bool for k,v in changes.items()):raise ValueError('自动标注开关必须为布尔值')
 p=path();p.parent.mkdir(parents=True,exist_ok=True)
 with LOCK,(p.with_suffix('.lock')).open('a+b') as stream:
  if os.fstat(stream.fileno()).st_size==0:stream.write(b'1');stream.flush()
  for attempt in range(100):
   try:stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1);break
   except OSError:
    if attempt==99:raise ValueError('设置正在保存，请重试')
    time.sleep(.01)
  try:
   value={**flags(),**changes};temporary=p.with_name(p.name+'.'+uuid.uuid4().hex+'.tmp')
   try:temporary.write_text(json.dumps({'schemaVersion':1,'flags':value},ensure_ascii=False,indent=2)+'\n','utf8');os.replace(temporary,p)
   finally:temporary.unlink(missing_ok=True)
   _cache.clear();return payload()
  finally:stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)

def audit_flags(audit,current=None):
 current=flags() if current is None else current
 raw_visible=bool(audit.get('visibleIllegalCe',audit.get('illegalCe')))
 visible=raw_visible and current['illegal']
 dark=bool(audit.get('darkModifiedCe')) and current['dark'] and not visible
 return {'illegalCe':bool(visible or dark),'visibleIllegalCe':visible,'darkModifiedCe':dark}

def filter_kind(kind,current=None,*,manual=False):
 current=flags() if current is None else current
 if kind=='perfect_dark':
  perfect=current['perfect'] or manual
  return 'perfect_dark' if current['dark'] and perfect else 'dark' if current['dark'] else 'perfect' if perfect else ''
 if manual and kind in ('perfect','ce'):return kind
 return kind if current.get({'illegal':'illegal','dark':'dark','perfect':'perfect','ce':'suspected'}.get(kind,''),False) else ''

def filter_editable(value,initial,saved=None,current=None):
 current=flags() if current is None else current;saved=saved or {}
 if initial.get('manualOverride') or saved.get('ce_manual') or saved.get('ce_sync_from'):return value
 base=initial if 'perfect' in initial or 'suspected' in initial else value
 return {'perfect':bool(base.get('perfect') and current['perfect']),'suspected':bool(base.get('suspected') and current['suspected'])}
