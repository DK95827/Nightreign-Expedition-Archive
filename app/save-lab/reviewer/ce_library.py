"""Shared, editable CE relic signatures. No dependency on the review server."""
from __future__ import annotations
import collections,contextlib,datetime,hashlib,json,os,sqlite3,threading,unicodedata,functools
from pathlib import Path
from relic_legality import PARAMS,OFFICIAL,inspect_record,inspect_relic,effect_name

DEFAULT_SETTINGS={'useIllegal':True,'useLibrary':True,'usePresets':True,'collectCe':True,'propagateInferred':False}
_override=None
_lock=threading.RLock()
_snapshots={}
_initialized={}
_batch_local=threading.local()

def set_default_path(path=None):
 global _override
 _override=Path(path) if path is not None else None
 _snapshots.clear()

def db_path():
 if _override is not None:return _override
 if os.environ.get('NIGHTREIGN_SHARED_CE_DB'):return Path(os.environ['NIGHTREIGN_SHARED_CE_DB'])
 return Path(os.environ.get('LOCALAPPDATA',Path.home()))/'NightreignShared/ce_relics.sqlite'

def _now():return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='microseconds')

@contextlib.contextmanager
def _connect():
 active=getattr(_batch_local,'connection',None)
 if active is not None:
  yield active;return
 path=db_path();path.parent.mkdir(parents=True,exist_ok=True)
 c=sqlite3.connect(path,timeout=20);c.row_factory=sqlite3.Row
 try:
  identity=(path.stat().st_ino,path.stat().st_ctime_ns)
  cachekey=str(path.resolve())
  if _initialized.get(cachekey)!=identity:
   c.execute('PRAGMA journal_mode=WAL')
   with c:
    c.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY,value TEXT NOT NULL)')
    c.execute('INSERT OR IGNORE INTO meta VALUES (?,?)',('revision','0'))
    c.execute('CREATE TABLE IF NOT EXISTS relics (key TEXT PRIMARY KEY,effect_ids TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,deleted INTEGER NOT NULL DEFAULT 0,manual INTEGER NOT NULL DEFAULT 0,notes TEXT NOT NULL DEFAULT "",created TEXT NOT NULL,updated TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS sources (relic_key TEXT NOT NULL,source_id TEXT NOT NULL,label TEXT NOT NULL,PRIMARY KEY(relic_key,source_id))')
    c.execute("CREATE TABLE IF NOT EXISTS source_orders (relic_key TEXT NOT NULL,source_id TEXT NOT NULL,original_order TEXT NOT NULL DEFAULT '[]',PRIMARY KEY(relic_key,source_id))")
    if 'manual_order' not in {q[1] for q in c.execute('PRAGMA table_info(relics)')}:
     c.execute("ALTER TABLE relics ADD COLUMN manual_order TEXT NOT NULL DEFAULT '[]'");_bump(c)
    if 'review_status' not in {q[1] for q in c.execute('PRAGMA table_info(relics)')}:
     c.execute("ALTER TABLE relics ADD COLUMN review_status TEXT NOT NULL DEFAULT 'pending'")
     _bump(c)
    if 'origin' not in {q[1] for q in c.execute('PRAGMA table_info(relics)')}:
     c.execute("ALTER TABLE relics ADD COLUMN origin TEXT NOT NULL DEFAULT 'legacy'")
     _bump(c)
    if 'kind' not in {q[1] for q in c.execute('PRAGMA table_info(sources)')}:
     c.execute("ALTER TABLE sources ADD COLUMN kind TEXT NOT NULL DEFAULT 'legacy_ce'")
     _bump(c)
    from build_presets import initialize
    initialize(c)
    if not c.execute("SELECT 1 FROM meta WHERE key='perfect_library_auto_active_v1'").fetchone():
     c.execute("UPDATE relics SET review_status='confirmed' WHERE deleted=0")
     c.execute('INSERT INTO meta VALUES (?,?)',('perfect_library_auto_active_v1','1'));_bump(c)
   _initialized[cachekey]=(path.stat().st_ino,path.stat().st_ctime_ns)
  with c:yield c
 finally:c.close()

@contextlib.contextmanager
def batch():
 """Commit a library reconciliation once, rather than once per player."""
 with _lock,_connect() as c:
  previous=getattr(_batch_local,'connection',None);_batch_local.connection=c
  try:yield c
  finally:_batch_local.connection=previous

def _bump(c):
 c.execute("UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='revision'");_snapshots.clear()

def _token():
 path=db_path();values=[]
 for candidate in (path,Path(str(path)+'-wal')):
  try:s=candidate.stat();values.append((s.st_ino,s.st_size,s.st_mtime_ns))
  except FileNotFoundError:values.append(None)
 return tuple(values)

def snapshot():
 """Cross-process invalidated settings/signature cache; no SQL per review row."""
 with _lock:
  key=os.path.abspath(os.fspath(db_path()));token=_token();cached=_snapshots.get(key)
  if cached and cached[0]==token:return cached[1]
  for _ in range(3):
   before=_token()
   with _connect() as c:
    c.execute('BEGIN')
    from build_presets import compiled
    value={'settings':_settings(c),'revision':int(c.execute("SELECT value FROM meta WHERE key='revision'").fetchone()[0]),
     'keys':frozenset(r['key'] for r in c.execute('SELECT key FROM relics WHERE enabled=1 AND deleted=0 AND json_array_length(effect_ids)=3 AND (origin=\'manual\' OR EXISTS (SELECT 1 FROM sources WHERE sources.relic_key=relics.key AND kind="perfect"))')),
     'presets':compiled(c)}
   after=_token()
   if before==after:
    _snapshots[key]=(after,value);return value
  return value

def revision():return snapshot()['revision']

def _settings(c):
 row=c.execute("SELECT value FROM meta WHERE key='settings'").fetchone()
 saved=json.loads(row[0]) if row else {}
 return {k:saved.get(k,v) for k,v in DEFAULT_SETTINGS.items()}

def get_settings():
 return dict(snapshot()['settings'])

def update_settings(changes):
 if not isinstance(changes,dict) or set(changes)-set(DEFAULT_SETTINGS):raise ValueError('CE设置字段无效')
 for k,v in changes.items():
  if type(v) is not bool:raise ValueError(k+'必须为开关值')
  if k=='propagateInferred' and v:raise ValueError('仅库匹配推断的CE不继续扩充遗物库')
 with _lock,_connect() as c:
  current=_settings(c);new={**current,**changes}
  if new!=current:
   c.execute('INSERT INTO meta VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',('settings',json.dumps(new)));_bump(c)
 return new

def _validate_ids(ids):
 if not isinstance(ids,(list,tuple)) or not 1<=len(ids)<=6:raise ValueError('正面词条需要1～6个效果ID')
 for eid in ids:
  if type(eid) is not int or eid not in PARAMS or PARAMS[eid].get('isDebuff'):raise ValueError('存在未知或负面效果ID')
 return sorted(ids)

def signature(positive_ids):
 ids=_validate_ids(positive_ids)
 return _signature_tuple(tuple(ids))

@functools.lru_cache(maxsize=20000)
def _signature_tuple(ids):
 return hashlib.sha256(json.dumps(ids,separators=(',',':')).encode()).hexdigest()

def _norm(value):return ''.join(unicodedata.normalize('NFKC',str(value)).split())
_text_ids=collections.defaultdict(set)
for _eid,_param in PARAMS.items():
 if not _param.get('isDebuff'):_text_ids[_norm(effect_name(_eid))].add(_eid)

def positive_ids(relic,preserve_order=False,require_three=True):
 """Actual positive effects, including positives illegally stored in curse slots."""
 if relic.get('empty') or relic.get('unavailable'):return None
 pos=relic.get('positiveEffectIds');neg=relic.get('negativeEffectIds')
 if isinstance(pos,list) and isinstance(neg,list):
  values=[e for e in pos+neg if e not in (0,-1,0xffffffff)]
  if any(type(e) is not int or e not in PARAMS for e in values):return None
  ids=[e for e in values if e in PARAMS and not PARAMS[e].get('isDebuff')]
 else:
  texts=relic.get('positive',[])
  if not isinstance(texts,list):return None
  ids=[]
  for text in texts:
   candidates=_text_ids.get(_norm(text),set())
   # Identical displayed names can belong to distinct effects; do not invent IDs.
   if len(candidates)!=1:return None
   ids.append(next(iter(candidates)))
 if require_three and len(ids)!=3 or not require_three and not 1<=len(ids)<=3:return None
 return ids if preserve_order else sorted(ids)

def is_official(relic,audit_item=None):
 if audit_item is not None:
  return audit_item.get('status')=='official'
 aid=relic.get('itemId')
 if aid not in OFFICIAL:return False
 return inspect_relic(relic).get('status')=='official'

def display_ids(ids):
 """Show game effect order; numeric-ID ordering is only for the signature."""
 return sorted(ids,key=lambda e:(PARAMS[e]['overrideEffectId'],e))

def _stones(record,audit):
 audited={q.get('slot'):q for q in (audit or {}).get('items',[])};seen=set()
 for index,q in enumerate(record.get('relics',[]),1):
  slot=q.get('slot',index)
  if type(slot) is not int or not 1<=slot<=6 or slot in seen:continue
  seen.add(slot)
  if is_official(q,audited.get(slot)):continue
  ids=positive_ids(q,preserve_order=True)
  if ids:yield {'slot':slot,'key':signature(ids),'positiveEffectIds':ids,'positive':[effect_name(e) for e in ids]}

def _entry(c,row):
 if row is None:return None
 stored=json.loads(row['effect_ids']);sources=[]
 for q in c.execute('SELECT s.source_id,s.label,COALESCE(o.original_order,"[]") original_order FROM sources s LEFT JOIN source_orders o ON s.relic_key=o.relic_key AND s.source_id=o.source_id WHERE s.relic_key=? ORDER BY s.source_id',(row['key'],)):
  order=json.loads(q['original_order'])
  sources.append({'sourceId':q['source_id'],'label':q['label'],'positiveEffectIds':order,'positive':[effect_name(e) for e in order]})
 source=next((q for q in sources if collections.Counter(q['positiveEffectIds'])==collections.Counter(stored)),None)
 manual=json.loads(row['manual_order']);manual_valid=collections.Counter(manual)==collections.Counter(stored)
 ids=source['positiveEffectIds'] if source else manual if manual_valid else display_ids(stored)
 return {'key':row['key'],'positiveEffectIds':ids,'positive':[effect_name(e) for e in ids],
  'displaySourceId':source['sourceId'] if source else None,'displaySourceLabel':source['label'] if source else None,
  'displayOrderKnown':bool(source or manual_valid),'effects':[{'id':e,'name':effect_name(e)} for e in ids],
  'enabled':bool(row['enabled']),'deleted':bool(row['deleted']),'manual':bool(row['manual']),'origin':row['origin'],'notes':row['notes'],'reviewStatus':row['review_status'],
  'createdAt':row['created'],'updatedAt':row['updated'],'sourceCount':len(sources),'sources':sources}

def get_entry(key):
 with _connect() as c:return _entry(c,c.execute('SELECT * FROM relics WHERE key=?',(str(key),)).fetchone())

def list_entries(search='',include_deleted=False):
 if not isinstance(search,str):raise ValueError('搜索内容应为文字')
 with _connect() as c:
  rows=[_entry(c,r) for r in c.execute('SELECT * FROM relics '+('' if include_deleted else 'WHERE deleted=0 AND (origin=\'manual\' OR EXISTS (SELECT 1 FROM sources WHERE sources.relic_key=relics.key AND kind="perfect")) ')+'ORDER BY updated DESC,key')]
 needle=_norm(search).casefold()
 return [r for r in rows if (include_deleted or len(r['positiveEffectIds'])==3) and (not needle or needle in _norm(' '.join(r['positive'])+' '+r['notes']+' '+str(r['positiveEffectIds'])+' '+' '.join(s['label'] for s in r['sources'])).casefold())]

def update_entry(key=None,positive_ids=None,enabled=None,notes=None,review_status=None):
 if review_status is not None and review_status not in ('pending','confirmed'):raise ValueError('遗物审核状态无效')
 if enabled is not None and type(enabled) is not bool:raise ValueError('启用状态必须为开关值')
 if notes is not None and (not isinstance(notes,str) or len(notes)>4000):raise ValueError('备注需要4000字以内')
 with _lock,_connect() as c:
  old=c.execute('SELECT * FROM relics WHERE key=?',(str(key),)).fetchone() if key else None
  if key and old is None:raise ValueError('遗物不存在')
  ids=_validate_ids(positive_ids) if positive_ids is not None else json.loads(old['effect_ids']) if old else _validate_ids([])
  if len(ids)!=3:raise ValueError('遗物库必须恰好3条正面词条')
  newkey=signature(ids);stamp=_now();new_enabled=bool(old['enabled']) if enabled is None and old else True if enabled is None else enabled
  if positive_ids is not None and (old is None or old['key']!=newkey):
   from drawable_catalog import allowed
   if any(not allowed(e,negative=False) for e in ids):raise ValueError('只能添加可随机抽取的正面词条')
  new_notes=old['notes'] if notes is None and old else '' if notes is None else notes
  target=c.execute('SELECT * FROM relics WHERE key=?',(newkey,)).fetchone()
  new_review='confirmed'
  origin=old['origin'] if old and old['key']==newkey else 'manual'
  c.execute('INSERT INTO relics (key,effect_ids,enabled,deleted,manual,notes,created,updated,review_status,origin) VALUES (?,?,?,0,1,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET effect_ids=excluded.effect_ids,enabled=excluded.enabled,deleted=0,manual=1,notes=excluded.notes,updated=excluded.updated,review_status=excluded.review_status,origin=excluded.origin',
   (newkey,json.dumps(ids),int(new_enabled),new_notes,stamp,stamp,new_review,origin))
  if positive_ids is not None:c.execute('UPDATE relics SET manual_order=? WHERE key=?',(json.dumps(list(positive_ids)),newkey))
  if old and old['key']!=newkey:
   c.execute('INSERT OR IGNORE INTO sources (relic_key,source_id,label,kind) SELECT ?,source_id,label,kind FROM sources WHERE relic_key=?',(newkey,old['key']))
   c.execute('INSERT OR IGNORE INTO source_orders SELECT ?,source_id,original_order FROM source_orders WHERE relic_key=?',(newkey,old['key']))
   c.execute('UPDATE relics SET deleted=1,enabled=0,manual=1,updated=? WHERE key=?',(stamp,old['key']))
  _bump(c);return _entry(c,c.execute('SELECT * FROM relics WHERE key=?',(newkey,)).fetchone())

def confirm_pending():
 with _lock,_connect() as c:
  count=c.execute("UPDATE relics SET review_status='confirmed',manual=1,updated=? WHERE deleted=0 AND review_status='pending' AND json_array_length(effect_ids)=3",(_now(),)).rowcount
  if count:_bump(c)
 return {'confirmed':count}

def delete_entry(key):
 with _lock,_connect() as c:
  row=c.execute('SELECT * FROM relics WHERE key=?',(str(key),)).fetchone()
  if row is None:raise ValueError('遗物不存在')
  c.execute('UPDATE relics SET deleted=1,enabled=0,manual=1,updated=? WHERE key=?',(_now(),str(key)));_bump(c)
 return {'key':str(key),'deleted':True}

def collect(record,source_id,source_label='',audit=None,perfect=False,manual=False):
 if not isinstance(source_id,str) or not source_id or len(source_id)>512:raise ValueError('来源编号无效')
 if not isinstance(source_label,str) or len(source_label)>2000:raise ValueError('来源说明过长')
 if not perfect or not manual:return {'added':0,'updated':0,'skipped':len(record.get('relics',[])),'reason':'仅手动完美遗物记录贡献遗物'}
 audit=inspect_record(record) if audit is None else audit
 if audit.get('visibleIllegalCe',audit.get('illegalCe')) and not audit.get('items'):return {'added':0,'updated':0,'skipped':len(record.get('relics',[])),'reason':'非法CE遗物不入库'}
 with _lock,_connect() as c:
  counts=collections.Counter();changed=False
  if not _settings(c)['collectCe']:return {'added':0,'updated':0,'skipped':0}
  for stone in _stones(record,audit):
   item=next((i for i in audit.get('items',[]) if i.get('slot')==stone['slot']),{})
   if '非法CE' in item.get('ceKinds',[]) or any(v.get('ceKind')=='非法CE' for v in item.get('violations',[])):
    counts['skipped']+=1;continue
   key=stone['key'];old=c.execute('SELECT * FROM relics WHERE key=?',(key,)).fetchone()
   if old and old['deleted']:counts['skipped']+=1;continue
   if old is None:
    stamp=_now();c.execute('INSERT INTO relics (key,effect_ids,enabled,deleted,manual,notes,created,updated,origin,review_status) VALUES (?,?,1,0,0,?,?,?,"perfect","confirmed")',(key,json.dumps(stone['positiveEffectIds']),'',stamp,stamp));counts['added']+=1;changed=True
   existing=c.execute('SELECT s.label,s.kind,COALESCE(o.original_order,"[]") original_order FROM sources s LEFT JOIN source_orders o ON s.relic_key=o.relic_key AND s.source_id=o.source_id WHERE s.relic_key=? AND s.source_id=?',(key,source_id)).fetchone()
   if existing is None or existing['kind']!='perfect' or existing['label']!=source_label or json.loads(existing['original_order'])!=stone['positiveEffectIds']:
    c.execute('INSERT INTO sources (relic_key,source_id,label,kind) VALUES (?,?,?,"perfect") ON CONFLICT(relic_key,source_id) DO UPDATE SET label=excluded.label,kind="perfect"',(key,source_id,source_label))
    c.execute('INSERT INTO source_orders VALUES (?,?,?) ON CONFLICT(relic_key,source_id) DO UPDATE SET original_order=excluded.original_order',(key,source_id,json.dumps(stone['positiveEffectIds'])));counts['updated']+=1;changed=True
  if changed:_bump(c)
  return {key:counts[key] for key in ('added','updated','skipped')}

def evaluate(record,audit=None,current=None,tags=None,marking=None):
 audit=inspect_record(record) if audit is None else audit
 current=snapshot() if current is None else current;settings=dict(current['settings'])
 from effective_rules import evaluate as effective_evaluate
 effective=effective_evaluate(record,audit,tags=tags)
 from ce_marking import flags,audit_flags
 if marking is None:marking=flags()
 raw_illegal=bool(audit.get('illegalCe'));raw_visible=bool(audit.get('visibleIllegalCe',raw_illegal))
 marks=audit_flags(audit,marking)
 raw_perfect=bool(effective['perfect'] and not raw_visible)
 raw_suspected=bool(effective.get('suspected') and not raw_illegal and not raw_perfect)
 perfect=bool(marking['perfect'] and raw_perfect);suspected=bool(marking['suspected'] and raw_suspected)
 reasons=[]
 if marks['illegalCe']:reasons.append('命中'+('非法CE' if marks['visibleIllegalCe'] else '暗改CE')+'规则')
 if perfect or suspected:reasons.append('当前角色与流派规则：'+effective['reason'])
 return {'ce':bool(marks['illegalCe'] or perfect or suspected),'perfectCe':perfect,'automaticPerfectCe':perfect,'suspectedCe':suspected,
  **marks,'rawAutomaticPerfectCe':raw_perfect,'rawSuspectedCe':raw_suspected,
  'libraryCe':False,'libraryMatches':0,'nonOfficialCount':effective['nonOfficialCount'],'completeRelics':effective['complete'],
  'presetMatches':[],'matches':[],'reasons':reasons,'settings':settings,'revision':current['revision'],
  'evaluationMode':'effective_rules','effectiveAudit':effective}



def remove_source(source_id):
 """Optional reconciliation when a contributing manual judgment is withdrawn."""
 with _lock,_connect() as c:
  keys=[r[0] for r in c.execute('SELECT relic_key FROM sources WHERE source_id=?',(source_id,))]
  c.execute('DELETE FROM sources WHERE source_id=?',(source_id,));c.execute('DELETE FROM source_orders WHERE source_id=?',(source_id,));changed=bool(keys)
  for key in keys:
   if not c.execute('SELECT 1 FROM sources WHERE relic_key=? AND kind="perfect"',(key,)).fetchone():
    c.execute('DELETE FROM relics WHERE key=? AND origin!=\'manual\' AND deleted=0 AND enabled=1',(key,))
  if changed:_bump(c)
 return len(keys)


def prune_nonperfect(trusted_sources):
 """Remove superseded CE-only contributions; keep explicit new manual entries/tombstones."""
 with _lock,_connect() as c:
  stale=[r[0] for r in c.execute('SELECT DISTINCT source_id FROM sources') if r[0] not in trusted_sources]
  for source in stale:
   c.execute('DELETE FROM sources WHERE source_id=?',(source,));c.execute('DELETE FROM source_orders WHERE source_id=?',(source,))
  removed=c.execute('DELETE FROM relics WHERE origin!=\'manual\' AND deleted=0 AND NOT EXISTS (SELECT 1 FROM sources WHERE sources.relic_key=relics.key AND kind="perfect")').rowcount
  if stale or removed:_bump(c)
 return {'removedSources':len(stale),'removedNonPerfectEntries':removed}
