"""Shared rule-based CE checks. The archived stone catalog no longer participates."""
import contextlib,datetime,functools,json,os,sqlite3,threading
from pathlib import Path
import ce_library as core
from relic_legality import inspect_record,VERSION,current_version

# Library/root locks must be acquired before this lock. Do not resolve library
# contexts while holding it: handlers can hold the root lock while calling ensure().
LOCK=threading.RLock()
_ready=set()

@functools.lru_cache(maxsize=128)
def resolved(path):
 return path.resolve()

def select_store(module):
 main=module.PARENT_LIBRARY or module
 desired=None if resolved(main.DB.parent)==resolved(main.ROOT/'data') or os.environ.get('NIGHTREIGN_SHARED_CE_DB') else main.DB.parent/'shared-ce.sqlite'
 if core._override!=desired:core.set_default_path(desired)
 return main

def contexts(module):
 select_store(module)
 from libraries import contexts as all_contexts
 return all_contexts(module)

@functools.lru_cache(maxsize=2048)
def _audit_cached(version,raw):
 return inspect_record(json.loads(raw))

def audit(record):
 saved=record.get('relicAudit');version=current_version()
 if saved and saved.get('version')==version:return saved
 raw=json.dumps({'relics':record.get('relics',[]),'legacyFormat':bool(record.get('legacyFormat'))},sort_keys=True,ensure_ascii=False)
 return _audit_cached(version,raw)

def backup(module):
 select_store(module);core.revision();path=core.db_path();target=path.parent/'backups';target.mkdir(exist_ok=True)
 dest=target/('ce-library-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.sqlite')
 with contextlib.closing(sqlite3.connect(path)) as source,contextlib.closing(sqlite3.connect(dest)) as other:source.backup(other)
 return str(dest)

def ensure(module):
 modules=contexts(module)
 with LOCK:
  key=str(resolved(core.db_path()))
  if key not in _ready or any(getattr(c,'_ce_sources_dirty',False) for c in modules):rebuild(module,modules)
  else:
   for context in modules:
    ids=getattr(context,'_ce_sources_dirty_ids',set())
    if ids:
     sync_after_review(context,ids);context._ce_sources_dirty_ids=set()

def evaluate(module,record,tags=None,marking=None):
 ensure(module);return core.evaluate(record,audit(record),tags=tags,marking=marking)

def payload(module,search=''):
 from build_presets import list_presets
 ensure(module);return {'entries':core.list_entries(search),'settings':core.get_settings(),'presets':list_presets(),'revision':core.revision(),'path':str(core.db_path()),'policyVersion':2,'libraryMatchMode':'all_nonofficial','presetRoleScope':'same_role'}


def rebuild(module,modules=None):
 modules=contexts(module) if modules is None else modules
 for context in modules:context._ce_sources_dirty=False;context._ce_sources_dirty_ids=set()
 _ready.add(str(resolved(core.db_path())))
 return {'added':0,'updated':0,'removedSources':0,'entries':0,'revision':core.revision(),'evaluationMode':'effective_rules'}

def sync_after_review(module,record_ids,explicit_ce=False):
 # Manual perfect flags stay on records; they no longer contribute stones.
 return False

def sync_live(module):return False
