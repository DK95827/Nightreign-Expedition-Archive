"""Persist import-time CE tags separately from the continuously evaluated audit."""
import contextlib,contextvars,json,threading
from ce_labels import resolve_tags
LOCK=threading.RLock()
_SCOPE=contextvars.ContextVar('ce_tag_scope',default=None)
KEY='ce_tag_initials_v1'

def _marking():
 from ce_marking import flags
 return dict(flags())

def read(module):
 with LOCK,module.connect() as c:
  row=c.execute('SELECT value FROM app_settings WHERE key=?',(KEY,)).fetchone()
  values=json.loads(row['value']) if row else {}
  missing=[value for value in values.values() if isinstance(value,dict) and not isinstance(value.get('marking'),dict)]
  if missing:
   marking=_marking()
   for value in missing:value['marking']=dict(marking)
   c.execute('UPDATE app_settings SET value=?,updated=? WHERE key=?',(json.dumps(values),module.now(),KEY))
  return values

def lookup(module,rid):
 state=_SCOPE.get()
 if state is not None and state['module'] is module:return state['values'].get(rid)
 return read(module).get(rid)

def write(module,values,*,new_only=False):
 with module.connect() as c:
  # Merge instead of overwriting initial tags created by another request.
  row=c.execute('SELECT value FROM app_settings WHERE key=?',(KEY,)).fetchone()
  merged=json.loads(row['value']) if row else {}
  if new_only:
   for key,value in values.items():merged.setdefault(key,value)
  else:merged.update(values)
  c.execute('INSERT INTO app_settings VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated',(KEY,json.dumps(merged),module.now()))

@contextlib.contextmanager
def batch(module):
 # Protect only the snapshot and merge; never hold a global lock while
 # computing all players or calling back into module/player-book locks.
 with LOCK:values=read(module)
 state={'module':module,'values':values,'new':{}};token=_SCOPE.set(state)
 try:yield state['values']
 finally:
  try:
   if state['new']:
    with LOCK:write(module,state['new'],new_only=True)
  finally:_SCOPE.reset(token)

def initial(module,record,verdict,marking=None):
 state=_SCOPE.get()
 if state is None or state['module'] is not module:
  with batch(module):return initial(module,record,verdict,marking)
 rid=record['id']
 if rid not in state['values']:
  value={'perfect':bool(verdict.get('rawAutomaticPerfectCe',verdict.get('automaticPerfectCe'))),'suspected':bool(verdict.get('rawSuspectedCe',verdict.get('suspectedCe'))),'marking':dict(marking) if isinstance(marking,dict) else _marking()}
  state['values'][rid]=value;state['new'][rid]=value
 return state['values'][rid]

def resolve(initial,saved=None,*,apply_policy=True):
 return resolve_tags(initial,saved,apply_policy=apply_policy)

def mark_manual(module,ids):
 with LOCK:
  values=read(module)
  changed={rid:{'perfect':False,'suspected':False,'marking':_marking(),**values.get(rid,{}),'manualOverride':True} for rid in ids}
  if changed:write(module,changed)
