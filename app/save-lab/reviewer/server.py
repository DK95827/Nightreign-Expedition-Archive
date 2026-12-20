"""Loopback-only review application. Original extracted data is read-only."""
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import urlsplit,parse_qs,unquote,urlencode
import time
import argparse,json,sqlite3,datetime,hashlib,io,csv,socket,threading,webbrowser,urllib.request,sys,traceback,contextlib,importlib.util,copy
ROOT=Path(__file__).resolve().parent
LIBRARY_KIND='current';LIBRARY_TITLE='默认库';OTHER_LIBRARY=None;PARENT_LIBRARY=None
import os
DEFAULT_DATA=Path(os.environ.get('NIGHTREIGN_MAIN_DATA',ROOT/'data'))
LEGACY_ROOT=Path(os.environ.get('NIGHTREIGN_LEGACY_ROOT',ROOT.parent/'legacy-library'))
sys.path.insert(0,str(ROOT.parent))
from tag_policy import normalize_tags,TAG_ALIASES,DROPPED_TAGS,auto_confirmed_tags
from ce_consistency import ce_conflicts,group_members
from statistics_report import build_report,export_bundle,export_workbook,personnel_rows,csv_content,filter_records_by_date,statistics_selection
from battle_outcome import is_interrupted,outcome
from style_classifier import RULESET_VERSION,ruleset_version
from legacy_versions import is_legacy_result
BASE_DATA=json.loads((DEFAULT_DATA/'records.json').read_text('utf8'));DATA=list(BASE_DATA);BYID={r['id']:r for r in DATA}
from source_metadata import load as load_source_metadata
repaired_matches,legacy_roster,steam_map=load_source_metadata(ROOT)
def enrich_record(r):
 r['interrupted']=is_interrupted(r);r['result']=outcome(r);r.pop('dataNotice',None);r['wasRepaired']=r['matchId'] in repaired_matches
 r['rosterId']=r.get('rosterId',legacy_roster.get((r['matchId'],r['seat'])))
 r['color']={1:'蓝',2:'绿',3:'红'}.get(r['rosterId'],'未知')
 r['relicSearch']='\n'.join(t for g in r['relics'] if not g['unavailable'] and not g['empty'] for t in g['positive']+g['negative'])
 r['equipmentSearch']='\n'.join(t.replace('\r',' ').replace('\n',' ') for t in [t for w in r['weapons'] if not w['empty'] for t in w['positive']+w['negative']]+[g['text'] for g in r['talismans']])
 r['weaponSearch']='\n'.join(w['name'] for w in r['weapons'] if not w['empty'])
 r['steamId']=steam_map.get((r['matchId'],r['seat']),r.get('steamId',''))
 return r
for r in DATA:enrich_record(r)
SHA=hashlib.sha256((DEFAULT_DATA/'records.json').read_bytes()).hexdigest();APP='nightreign-loadout-review-v1'
LOCK=threading.RLock();DB=None
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')
@contextlib.contextmanager
def connect(guard=True):
 from library_guard import GuardedConnection
 c=sqlite3.connect(DB,timeout=15,factory=GuardedConnection);c.row_factory=sqlite3.Row
 if guard:c.guarded_db=DB
 try:
  with c:yield c
 finally:c.close()
def initialize():
 DB.parent.mkdir(parents=True,exist_ok=True)
 if DB.exists():
  with contextlib.closing(sqlite3.connect(DB)) as source:
   columns={r[1] for r in source.execute('PRAGMA table_info(reviews)')}
   if columns and not {'confirmed_tags','ce_status','tags_manual','perfect_ce','ce_manual','tag_sync_from','ce_sync_from'}<=columns:
    from library_guard import snapshot as protect
    protect(DB,'before-per-tag' if 'confirmed_tags' not in columns else 'before-loadout-sync')
 with connect(guard=False) as c:
  c.execute('PRAGMA journal_mode=WAL')
  c.execute('CREATE TABLE IF NOT EXISTS additional_records (id TEXT PRIMARY KEY,payload TEXT NOT NULL,source_sha TEXT NOT NULL,imported_at TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS excluded_matches (match_id TEXT PRIMARY KEY,reason TEXT NOT NULL,created TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS excluded_records (id TEXT PRIMARY KEY,reason TEXT NOT NULL,created TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY,value TEXT NOT NULL,updated TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS library_registry (id TEXT PRIMARY KEY,name TEXT NOT NULL,format TEXT NOT NULL,created TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS library_matches (match_id TEXT NOT NULL,library_id TEXT NOT NULL,created TEXT NOT NULL,PRIMARY KEY(match_id,library_id))')
  c.execute('CREATE TABLE IF NOT EXISTS deleted_libraries (id TEXT PRIMARY KEY,name TEXT NOT NULL,deleted TEXT NOT NULL,backup TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS library_operations (id TEXT PRIMARY KEY,kind TEXT NOT NULL,source_library TEXT NOT NULL,target_library TEXT NOT NULL,match_id TEXT NOT NULL,state TEXT NOT NULL,payload TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS system_initials (id TEXT PRIMARY KEY,tags TEXT NOT NULL,evidence TEXT NOT NULL,rule_version TEXT NOT NULL,updated TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS relic_raw_details (id TEXT PRIMARY KEY,payload TEXT NOT NULL,source_sha TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS relic_audits (id TEXT PRIMARY KEY,payload TEXT NOT NULL,updated TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS record_accounts (id TEXT PRIMARY KEY,steam_id TEXT NOT NULL,profile_url TEXT NOT NULL,updated TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS save_imports (sha TEXT PRIMARY KEY,filename TEXT NOT NULL,report TEXT NOT NULL,created TEXT NOT NULL)')
  c.execute('CREATE TABLE IF NOT EXISTS ce_conflict_dismissals (key TEXT PRIMARY KEY,updated TEXT NOT NULL)')
  if 'member_ids' not in {r['name'] for r in c.execute('PRAGMA table_info(ce_conflict_dismissals)')}:
   c.execute('ALTER TABLE ce_conflict_dismissals ADD COLUMN member_ids TEXT NOT NULL DEFAULT ""')
  c.execute('CREATE TABLE IF NOT EXISTS reviews (id TEXT PRIMARY KEY,tags TEXT NOT NULL,ce INTEGER NOT NULL DEFAULT 0,notes TEXT NOT NULL DEFAULT "",reviewed INTEGER NOT NULL DEFAULT 0,version INTEGER NOT NULL DEFAULT 1,updated TEXT NOT NULL)')
  had_confirmed='confirmed_tags' in {r['name'] for r in c.execute('PRAGMA table_info(reviews)')}
  if not had_confirmed:
   c.execute("ALTER TABLE reviews ADD COLUMN confirmed_tags TEXT NOT NULL DEFAULT '[]'")
   for row in c.execute('SELECT id,tags,reviewed FROM reviews').fetchall():
    tags=json.loads(row['tags']);confirmed=tags if row['reviewed'] and len(tags)==1 else []
    c.execute('UPDATE reviews SET reviewed=?,confirmed_tags=?,version=version+1 WHERE id=?',(int(bool(confirmed)),json.dumps(confirmed,ensure_ascii=False),row['id']))
  if 'ce_status' not in {r['name'] for r in c.execute('PRAGMA table_info(reviews)')}:
   c.execute("ALTER TABLE reviews ADD COLUMN ce_status TEXT NOT NULL DEFAULT 'unknown'")
   for row in c.execute('SELECT id,tags,confirmed_tags,ce FROM reviews').fetchall():
    tags=json.loads(row['tags']);confirmed=json.loads(row['confirmed_tags']);r=BYID.get(row['id'])
    complete=bool(tags) and all(t in confirmed for t in tags)
    ce_status=('ce' if row['ce'] else 'clean' if complete else 'unknown') if r and r['identity']=='队友' else 'unknown'
    c.execute('UPDATE reviews SET ce_status=?,version=version+1 WHERE id=?',(ce_status,row['id']))
  columns={r['name'] for r in c.execute('PRAGMA table_info(reviews)')}
  if 'perfect_ce' not in columns:c.execute('ALTER TABLE reviews ADD COLUMN perfect_ce INTEGER NOT NULL DEFAULT 0')
  for field in ('tags_manual','ce_manual'):
   if field not in columns:
    c.execute(f'ALTER TABLE reviews ADD COLUMN {field} INTEGER NOT NULL DEFAULT 0')
    c.execute(f'UPDATE reviews SET {field}=1') # Historical manual edits cannot be reconstructed reliably.
  for field in ('tag_sync_from','ce_sync_from'):
   if field not in columns:c.execute(f'ALTER TABLE reviews ADD COLUMN {field} TEXT NOT NULL DEFAULT ""')
 from loadout_versions import ensure as ensure_loadouts
 ensure_loadouts(sys.modules[__name__])
 load_additions()
 with connect() as c:
  imported={r['id']:r['imported_at'] for r in c.execute('SELECT id,imported_at FROM additional_records')}
  for row in c.execute('SELECT key,updated FROM ce_conflict_dismissals WHERE member_ids=""').fetchall():
   members=group_members([{**r,'library':LIBRARY_KIND} for r in DATA if r['id'] not in imported or imported[r['id']]<=row['updated']],row['key'])
   c.execute('UPDATE ce_conflict_dismissals SET member_ids=? WHERE key=?',(json.dumps(sorted(members)),row['key']))
 with connect() as c:
  if not c.execute("SELECT 1 FROM app_settings WHERE key='library_memberships_v1'").fetchone():
   c.executemany('INSERT OR IGNORE INTO library_matches VALUES (?,?,?)',[(mid,'current',now()) for mid in {r['matchId'] for r in DATA}])
   c.execute("INSERT INTO app_settings VALUES ('library_memberships_v1','1',?)",(now(),))

def dismissed_groups():
 with connect() as c:return {r['key']:json.loads(r['member_ids']) for r in c.execute('SELECT key,member_ids FROM ce_conflict_dismissals')}

def dismiss_group(key,dismiss=True,combined=False):
 records=combined_records() if combined else [{**r,'library':LIBRARY_KIND} for r in DATA]
 members=group_members(records,key)
 if not members:raise ValueError('核对分组无效；默认昵称Player不参与核对')
 backup()
 with LOCK,connect() as c:
  if dismiss:c.execute('INSERT INTO ce_conflict_dismissals (key,updated,member_ids) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET updated=excluded.updated,member_ids=excluded.member_ids',(key,now(),json.dumps(sorted(members))))
  else:c.execute('DELETE FROM ce_conflict_dismissals WHERE key=?',(key,))
 if combined and not dismiss:
  with legacy_context().connect() as c:c.execute('DELETE FROM ce_conflict_dismissals WHERE key=?',(key,))

def load_additions(record_ids=None):
 global DATA,BYID
 if record_ids is not None:
  ids=set(record_ids)
  if not ids:return
  placeholders=','.join('?' for _ in ids);args=tuple(ids)
  with connect() as c:
   selected={r['id']:json.loads(r['payload']) for r in c.execute('SELECT id,payload FROM additional_records WHERE id IN ('+placeholders+')',args)}
   audits={r['id']:json.loads(r['payload']) for r in c.execute('SELECT id,payload FROM relic_audits WHERE id IN ('+placeholders+')',args)}
  for rid in ids:
   r=BYID.get(rid) or selected.get(rid)
   if r is None:continue
   r=enrich_record(r)
   if rid in audits:r.update(relicAudit=audits[rid],illegalCe=audits[rid].get('illegalCe',False))
   BYID[rid]=r
  from loadout_versions import attach as attach_loadouts
  attach_loadouts(sys.modules[__name__],BYID,ids)
  DATA=sorted(BYID.values(),key=lambda r:(r['date'],-r['seat']),reverse=True)
  globals()['_ce_sources_dirty_ids']=getattr(sys.modules[__name__],'_ce_sources_dirty_ids',set())|ids
  return
 globals()['_ce_sources_dirty']=True
 with connect() as c:
  added=[json.loads(r['payload']) for r in c.execute('SELECT payload FROM additional_records')]
  excluded={r['match_id'] for r in c.execute('SELECT match_id FROM excluded_matches')}
  excluded_ids={r['id'] for r in c.execute('SELECT id FROM excluded_records')}
  initials={r['id']:dict(r) for r in c.execute('SELECT * FROM system_initials')}
  raw_relics={r['id']:json.loads(r['payload']) for r in c.execute('SELECT id,payload FROM relic_raw_details')}
  audits={r['id']:json.loads(r['payload']) for r in c.execute('SELECT id,payload FROM relic_audits')}
  accounts={r['id']:r['steam_id'] for r in c.execute('SELECT id,steam_id FROM record_accounts')}
 base={r['id']:dict(r) for r in BASE_DATA}
 for r in added:
  if r.get('recordSource')=='library-move':base[r['id']]=enrich_record(r)
  else:base.setdefault(r['id'],enrich_record(r))
 for rid,initial in initials.items():
  if rid in base:base[rid].update(baseTags=json.loads(initial['tags']),evidence=json.loads(initial['evidence']),classificationVersion=initial['rule_version'])
 for rid,details in raw_relics.items():
  if rid in base:
   by_slot={q['slot']:q for q in details}
   base[rid]['relics']=[{**q,**by_slot.get(q['slot'],{})} for q in base[rid]['relics']]
 for rid,audit in audits.items():
  if rid in base:base[rid].update(relicAudit=audit,illegalCe=audit.get('illegalCe',False))
 for r in base.values():
  if r.pop('steamLinkManual',False):r['steamId']=r.pop('originalSteamId','')
 for rid,sid in accounts.items():
  if rid in base:base[rid].update(originalSteamId=base[rid].get('steamId',''),steamId=sid,steamLinkManual=True)
 from loadout_versions import attach as attach_loadouts
 attach_loadouts(sys.modules[__name__],base)
 DATA=sorted((r for r in base.values() if r['matchId'] not in excluded and r['id'] not in excluded_ids),key=lambda r:(r['date'],-r['seat']),reverse=True);BYID={r['id']:r for r in DATA}

def import_save(raw,filename,limit=None,selected_matches=None,parsed=None,retain_source=False,skip_record_ids=None,scope=None,library=None,source_sha=None,source_fingerprints=None,source_path=None,record_history=True):
 from save_importer import validate_restored_records
 from auto_save_parser import parse_backup
 from style_classifier import identify_new_record,RULESET_VERSION
 from import_scope import normalize as normalize_scope,accepts
 from delivery_config import get_import_config
 from libraries import definitions,library_matches,invalidate_views
 scope=normalize_scope(scope if scope is not None else get_import_config(sys.modules[__name__])['scope'])
 target=library or LIBRARY_KIND
 if target not in {d['id'] for d in definitions(sys.modules[__name__])}:raise ValueError('目标库不存在')
 if source_sha is None:
  if raw is None:raise ValueError('缺少存档内容与校验值')
  source_sha=hashlib.sha256(raw).hexdigest()
 sha=source_sha;import_token=sha if limit is None else sha+':recent:'+str(limit)
 if selected_matches is not None:
  if not isinstance(selected_matches,list) or not selected_matches or any(not isinstance(x,str) for x in selected_matches):raise ValueError('请选择要导入的对局')
  selected_matches=set(selected_matches);import_token=sha+':selection:'+hashlib.sha256(json.dumps(sorted(selected_matches)).encode()).hexdigest()
 import_token+=':target:'+target+':loadouts-v1:scope:'+hashlib.sha256(json.dumps(scope,sort_keys=True).encode()).hexdigest()[:16]
 with connect() as c:skipped={q['match_id'] for q in c.execute('SELECT match_id FROM excluded_matches')}
 with connect() as c:excluded_ids={q['id'] for q in c.execute('SELECT id FROM excluded_records')}
 known=set(BYID)|excluded_ids
 from loadout_versions import fingerprints,register,remember
 if source_fingerprints is None:payload_fingerprints=fingerprints(raw) if raw is not None else {}
 else:payload_fingerprints=source_fingerprints
 if parsed is not None:records,report=copy.deepcopy(parsed)
 elif raw is not None:records,report=parse_backup(raw,limit=limit,skip_matches=skipped,scope=scope)
 else:raise ValueError('缺少存档内容与预解析数据')
 records=[r for r in records if accepts(r,scope)]
 if selected_matches is not None:
  available={r['matchId'] for r in records}
  if not selected_matches<=available:raise ValueError('所选对局不在这份存档预览中，请重新预览')
  records=[r for r in records if r['matchId'] in selected_matches];report.update(selectedMatches=len(selected_matches),notSelectedMatches=len(available-selected_matches))
 validate_restored_records(records,require_complete=True)
 with LOCK:
  with connect() as c:excluded={r['match_id'] for r in c.execute('SELECT match_id FROM excluded_matches')}
  existing=set(BYID)|set(skip_record_ids or ())
  with connect() as c:excluded_ids={q['id'] for q in c.execute('SELECT id FROM excluded_records')}
  fresh=[r for r in records if r['id'] not in existing and r['id'] not in excluded_ids and r['matchId'] not in excluded]
  report['excludedMatches']=len({r['matchId'] for r in records if r['matchId'] in excluded})
  for r in fresh:identify_new_record(r)
  classified=[r for r in fresh if not is_legacy_result(r)]
  eligible=[r for r in records if r['id'] not in excluded_ids and r['matchId'] not in excluded]
  eligible_matches={r['matchId'] for r in eligible}
  target_before=library_matches(sys.modules[__name__],target)
  new_target_matches=eligible_matches-target_before
  added_ids=[r['id'] for r in eligible if r['matchId'] in new_target_matches]
  report.update(filename=filename,sourcePath=source_path or filename,targetLibrary=target,addedMatches=len(new_target_matches),addedPeople=len(added_ids),addedIds=added_ids,duplicateMatches=len(eligible_matches & target_before),alreadyImported=False,
   classificationVersion=ruleset_version(),classificationEligiblePeople=len(classified),recognizedPeople=sum(bool(r['baseTags']) for r in classified),unclassifiedPeople=sum(not r['baseTags'] for r in classified))
  backup()
  with connect() as c:
   for r in fresh:c.execute('INSERT INTO additional_records VALUES (?,?,?,?)',(r['id'],json.dumps(r,ensure_ascii=False),sha,now()))
   c.executemany('INSERT OR IGNORE INTO library_matches VALUES (?,?,?)',[(mid,target,now()) for mid in sorted(eligible_matches)])
   if record_history:c.execute('INSERT INTO save_imports VALUES (?,?,?,?) ON CONFLICT(sha) DO UPDATE SET filename=excluded.filename,report=excluded.report,created=excluded.created',(import_token,filename,json.dumps(report,ensure_ascii=False),now()))
  version_records=[r for r in records if r['id'] in BYID and r['id'] not in excluded_ids and r['matchId'] not in excluded]
  loadout_changed,loadout_improved=register(sys.modules[__name__],version_records,sha)
  report.update(loadoutUpdates=len(loadout_changed),loadoutImprovements=len(loadout_improved),updatedIds=sorted(loadout_changed))
  report['alreadyImported']=not (new_target_matches or fresh or loadout_changed)
  remember(sys.modules[__name__],payload_fingerprints,{r['matchId'] for r in records})
  if fresh or loadout_changed:load_additions({r['id'] for r in fresh}|loadout_changed)
  if record_history:
   with connect() as c:c.execute('UPDATE save_imports SET report=? WHERE sha=?',(json.dumps(report,ensure_ascii=False),import_token))
  if fresh:
   from relic_audit_store import apply_audits
   audit=apply_audits(sys.modules[__name__],{r['id'] for r in fresh});report['illegalPeople']=audit['counts'].get('illegalPeople',0)
   list_views([BYID[r['id']] for r in fresh],edits({r['id'] for r in fresh}))
   if record_history:
    with connect() as c:c.execute('UPDATE save_imports SET report=? WHERE sha=?',(json.dumps(report,ensure_ascii=False),import_token))
 invalidate_views(sys.modules[__name__])
 return report
def edits(record_ids=None):
 with connect() as c:
  if record_ids is None:return {r['id']:dict(r) for r in c.execute('SELECT * FROM reviews') if r['id'] in BYID}
  ids=list(record_ids);result={}
  for offset in range(0,len(ids),800):
   chunk=ids[offset:offset+800]
   result.update((r['id'],dict(r)) for r in c.execute('SELECT * FROM reviews WHERE id IN ('+','.join('?' for _ in chunk)+')',chunk) if r['id'] in BYID)
  return result

def edit(rid):
 with connect() as c:
  row=c.execute('SELECT * FROM reviews WHERE id=?',(rid,)).fetchone()
  return dict(row) if row else None
def view(r,e=None,full=False,with_ce=True,ensure_ce=True,ce_snapshot=None,metadata=None,queue_initial=None):
 o=dict(r) if full else {k:r[k] for k in ['id','identity','name','role','date','boss','depth','win','interrupted','result','alias','approvalId','relicSearch','equipmentSearch','weaponSearch','wasRepaired','steamId','color']}
 o['libraries']=list(r.get('libraries',[]))
 o['legacyResult']=is_legacy_result(r)
 o['matchId']=r['matchId'];o['mode']=r.get('mode',2);o['modeName']=r.get('modeName','深夜');o['playerCount']=r.get('playerCount',3)
 o['steamLinkManual']=bool(r.get('steamLinkManual') and r.get('steamId'))
 o['steamProfileUrl']='https://steamcommunity.com/profiles/'+r['steamId']+'/' if r.get('steamId') else ''
 if metadata is None:metadata=view_metadata()
 sid=str(r.get('steamId',''));o['steamName']=metadata['names'].get(sid,'');o['accountNotes']=metadata['notes'].get(sid,'') if sid else metadata.get('recordNotes',{}).get(r['id'],'')
 o['encounterCount']=metadata['encounters'].get(sid,0) if r.get('identity')=='队友' else 0
 o.update(tags=json.loads(e['tags']) if e else r['baseTags'],ce=bool(e['ce']) if e else False,notes=e['notes'] if e else '',reviewed=bool(e['reviewed']) if e else False,version=e['version'] if e else 0,updated=e['updated'] if e else '')
 if e and not e.get('tags_manual',1) and not e.get('tag_sync_from'):o['tags']=r['baseTags']
 o['tags']=normalize_tags(o['tags'],r['alias'])
 o['autoConfirmedTags']=auto_confirmed_tags(o['tags'],r['alias'])
 o['confirmedTags']=list(dict.fromkeys(([t for t in normalize_tags(json.loads(e['confirmed_tags']),r['alias']) if t in o['tags']] if e else [])+o['autoConfirmedTags']))
 o['reviewed']=bool(o['tags']) and len(o['confirmedTags'])==len(o['tags'])
 o['partial']=bool(o['confirmedTags']) and not o['reviewed']
 o['reviewStatus']='complete' if o['reviewed'] else 'partial' if o['partial'] else 'pending'
 o['ceStatus']='ce' if e and e['ce_status']=='ce' else 'unknown'
 o['ce']=o['ceStatus']=='ce'
 o['manualPerfectCe']=bool(e and e.get('perfect_ce',0) and o['ce']);o['perfectCe']=o['manualPerfectCe']
 o['manualSuspectedCe']=bool(o['ce'] and not o['manualPerfectCe'])
 import ce_tags
 entry=queue_initial if queue_initial is not None else ce_tags.lookup(sys.modules[__name__],r['id'])
 marking=(entry or {}).get('marking') if isinstance(entry,dict) else None
 if not isinstance(marking,dict):
  from ce_marking import flags as marking_flags
  marking=marking_flags()
 if queue_initial is not None:
  from ce_library_service import audit
  from ce_marking import audit_flags
  checked=audit(r)
  verdict=dict(audit_flags(checked,marking),libraryMatches=[],reasons=[],evaluationMode='effective_rules')
 elif not with_ce:
  saved_audit=r.get('relicAudit') or {}
  from ce_library import evaluate as direct_ce_evaluate
  verdict=direct_ce_evaluate(r,saved_audit,current=ce_snapshot,tags=o['tags'],marking=marking)
 elif ensure_ce:
  from ce_library_service import evaluate as shared_ce_evaluate
  verdict=shared_ce_evaluate(sys.modules[__name__],r,tags=o['tags'],marking=marking)
 else:
  from ce_library import evaluate as direct_ce_evaluate
  from ce_library_service import audit
  verdict=direct_ce_evaluate(r,audit(r),current=ce_snapshot,tags=o['tags'],marking=marking)
 o['effectiveAudit']=verdict.get('effectiveAudit') if full else None;o['evaluationMode']=verdict.get('evaluationMode');o['manualCeStatus']=o['ceStatus'];o['ceLibraryMatches']=verdict['libraryMatches'];o['ceVerdictReasons']=verdict['reasons']
 if queue_initial is not None:
  tags_ce=ce_tags.resolve(queue_initial,e)
 else:
  initial=ce_tags.initial(sys.modules[__name__],r,verdict,marking)
  tags_ce=ce_tags.resolve(initial,e)
 o['rulePerfectCe']=bool(verdict.get('automaticPerfectCe'));o['ruleSuspectedCe']=bool(verdict.get('suspectedCe'))
 o['automaticPerfectCe']=False;o['perfectCe']=tags_ce['perfect'];o['suspectedCe']=tags_ce['suspected']
 o['ceDerived']=False
 o['manualPerfectCe']=o['perfectCe'];o['manualSuspectedCe']=o['suspectedCe']
 o['ceStatus']='ce' if o['perfectCe'] or o['suspectedCe'] else 'unknown';o['ce']=o['ceStatus']=='ce';o['manualCeStatus']=o['ceStatus']
 if queue_initial is not None:
  for k in ('ceVerdictReasons','ceLibraryMatches','rulePerfectCe','ruleSuspectedCe'):o.pop(k,None)
 o['illegalCe']=bool(verdict.get('visibleIllegalCe',r.get('illegalCe')))
 o['darkModifiedCe']=bool(verdict.get('darkModifiedCe') and not o['illegalCe'])
 o['ceLocked']=bool(o['illegalCe'] or o['darkModifiedCe'])
 if o['ceLocked']:
  o['ceDerived']=True;o['ceStatus']='ce';o['ce']=True;o['suspectedCe']=False
 from ce_labels import labels as ce_labels
 o['ceKinds']=ce_labels(o)
 o.update(tagsManuallyEdited=bool(e.get('tags_manual',1)) if e else False,ceManuallyEdited=bool(e.get('ce_manual',1)) if e else False,
  tagSyncFrom=e.get('tag_sync_from','') if e else '',ceSyncFrom=e.get('ce_sync_from','') if e else '')
 if full:
  from relic_display import present_relics
  o['relics']=present_relics(o.get('relics',[]))
 if full and with_ce:
  from ce_library_service import audit
  o['relicAudit']=audit(r)
 o['modified']=set(o['tags'])!=set(normalize_tags(r['baseTags'],r['alias']));o['library']=LIBRARY_KIND;o['libraryName']=LIBRARY_TITLE;return o

def queue_rows(records):
 # Use saved CE choices for summaries. Recompute detail-only evidence on demand.
 if not records:return []
 import rule_store,ce_tags
 module=sys.modules[__name__]; initial=ce_tags.read(module)
 saved=edits() if len(records)>500 else edits({r['id'] for r in records})
 missing=[r for r in records if r['id'] not in initial]
 if missing:
  list_views(missing,saved)
  initial=ce_tags.read(module)
 metadata=view_metadata()
 with rule_store.preview(rule_store.load()):
  return [view(r,saved.get(r['id']),metadata=metadata,queue_initial=initial[r['id']]) for r in records]

def queue_limit(query):
 try:value=int(query.get('limit',[''])[0])
 except (TypeError,ValueError,IndexError):return None
 return max(1,min(value,500)) if value>0 else None

def view_metadata():
 from steam_profiles import names
 import player_library
 from encounters import counts
 player_library.select_store(sys.modules[__name__])
 return {'names':names(sys.modules[__name__]),'notes':player_library.account_notes(),'recordNotes':player_library.record_notes(),'encounters':counts(sys.modules[__name__])}

def list_views(records,edit_rows,full=False,ce_snapshot=None):
 if ce_snapshot is None:
  from ce_library_service import ensure
  from ce_library import snapshot as ce_snapshot_read
  ensure(sys.modules[__name__]);ce_snapshot=ce_snapshot_read()
 import rule_store,effective_rules,ce_tags
 metadata=view_metadata()
 # Read one consistent rule and account snapshot for this batch. A later
 # request observes saved changes immediately; no per-row filesystem calls.
 with rule_store.preview(rule_store.load()),effective_rules.read_scope(),ce_tags.batch(sys.modules[__name__]):
  return [view(r,edit_rows.get(r['id']),full,ensure_ce=False,ce_snapshot=ce_snapshot,metadata=metadata) for r in records]

def configure_library(base_path,data_dir,kind,title):
 global BASE_DATA,DATA,BYID,SHA,DB,LIBRARY_KIND,LIBRARY_TITLE
 LIBRARY_KIND=kind;LIBRARY_TITLE=title
 raw=base_path.read_bytes();BASE_DATA=json.loads(raw);DATA=[enrich_record(r) for r in BASE_DATA];BYID={r['id']:r for r in DATA}
 SHA=hashlib.sha256(raw).hexdigest();DB=data_dir/'reviews.sqlite'

def legacy_context():
 global OTHER_LIBRARY
 with LOCK:
  if OTHER_LIBRARY is None:
   path=LEGACY_ROOT/'data/records.json'
   if not path.is_file():raise ValueError('旧版库尚未建立')
   name='nightreign_legacy_library_server'
   spec=importlib.util.spec_from_file_location(name,ROOT/'server.py');module=importlib.util.module_from_spec(spec);sys.modules[name]=module;spec.loader.exec_module(module)
   module.PARENT_LIBRARY=sys.modules[__name__];module.configure_library(path,LEGACY_ROOT/'data','legacy','旧版库（DLC前）');module.initialize();OTHER_LIBRARY=module
  return OTHER_LIBRARY

def library_options():
 from libraries import options
 return options(sys.modules[__name__])

def combined_records(full=False):
 from libraries import combined_records as collect
 return collect(sys.modules[__name__],full)

def csv_bytes(rows):
 f=io.StringIO(newline='');w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader()
 for row in rows:w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for k,v in row.items()})
 return ('\ufeff'+f.getvalue()).encode('utf8')
def snapshot():
 e=edits()
 with connect() as c:
  added=[json.loads(r['payload']) for r in c.execute('SELECT payload FROM additional_records')]
  dismissed=[dict(r) for r in c.execute('SELECT key,member_ids FROM ce_conflict_dismissals')]
  excluded=[{'matchId':r['match_id'],'reason':r['reason'],'created':r['created']} for r in c.execute('SELECT * FROM excluded_matches')]
  excluded_records=[dict(r) for r in c.execute('SELECT * FROM excluded_records')]
  initials=[{'id':r['id'],'tags':json.loads(r['tags']),'evidence':json.loads(r['evidence']),'version':r['rule_version']} for r in c.execute('SELECT * FROM system_initials')]
  relic_details=[{'id':r['id'],'relics':json.loads(r['payload']),'sourceSha256':r['source_sha']} for r in c.execute('SELECT * FROM relic_raw_details')]
  relic_audits=[{'id':r['id'],'audit':json.loads(r['payload'])} for r in c.execute('SELECT * FROM relic_audits')]
  accounts=[dict(r) for r in c.execute('SELECT * FROM record_accounts')]
 return {'ceInitialTags':__import__('ce_tags').read(sys.modules[__name__]),'application':APP,'dataset':SHA,'exportedAt':now(),'excludedMatches':excluded,'excludedRecords':excluded_records,'additionalRecords':added,'systemInitials':initials,'ceDismissedKeys':[r['key'] for r in dismissed],
  'ceDismissedGroups':[{'key':r['key'],'members':json.loads(r['member_ids'])} for r in dismissed],'relicDetails':relic_details,'relicAudits':relic_audits,
  'recordAccounts':accounts,'loadoutVersions':__import__('loadout_versions').backup_data(sys.modules[__name__]),'reviews':[{**view(r,e[r['id']]),'ceStatus':e[r['id']]['ce_status'],'ce':e[r['id']]['ce_status']=='ce','perfectCe':bool(e[r['id']].get('perfect_ce',0))} for r in DATA if r['id'] in e]}
def backup():
 from library_guard import snapshot as protect
 return protect(DB)
def validate(item,records=None):
 records=BYID if records is None else records
 if not isinstance(item,dict) or item.get('id') not in records:raise ValueError('记录编号不存在')
 r=records[item['id']];tags=item.get('tags');notes=item.get('notes','')
 if not isinstance(tags,list) or not 0<=len(tags)<=20 or any(not isinstance(t,str) or not t.strip() or len(t)>40 or not t.endswith(r['alias']) for t in tags):raise ValueError('流派格式错误，请带正确角色简称')
 tags=normalize_tags([t.strip() for t in tags],r['alias']) if tags else []
 if not isinstance(notes,str) or len(notes)>4000:raise ValueError('备注最多4000字')
 ce=item.get('ce',False);reviewed=item.get('reviewed',False)
 if not isinstance(ce,bool) or not isinstance(reviewed,bool):raise ValueError('标签格式错误')
 ce_status=item.get('ceStatus')
 if ce_status is None:ce_status='ce' if ce else 'unknown'
 if ce_status not in ('ce','clean','unknown'):raise ValueError('CE判断必须是CE、非CE或未判断')
 if type(item.get('perfectCe',False)) is not bool:raise ValueError('完美遗物标记必须是布尔值')
 if item.get('perfectCe') and ce_status!='ce':raise ValueError('完美遗物必须同时设为已标记')
 ce=ce_status=='ce'
 confirmed=item.get('confirmedTags',tags if reviewed and len(tags)==1 else [])
 if isinstance(confirmed,list):
  confirmed=normalize_tags([t for t in confirmed if t!='力蜗'],r['alias'])
  if r['alias']=='爵' and '通用法爵' not in tags:confirmed=[t for t in confirmed if t!='通用法爵']
 if not isinstance(confirmed,list) or any(not isinstance(t,str) or t not in tags for t in confirmed):raise ValueError('已确认流派必须来自当前标签')
 confirmed=list(dict.fromkeys(confirmed+auto_confirmed_tags(tags,r['alias'])));reviewed=bool(tags) and len(confirmed)==len(tags)
 return tags,ce,notes,reviewed,confirmed,ce_status
class Handler(BaseHTTPRequestHandler):
 disable_nagle_algorithm=True
 def log_message(self,*a):pass
 def send(self,status,body,kind='application/json; charset=utf-8',download=None):
  if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False).encode('utf8')
  self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
  if download:self.send_header('Content-Disposition',f'attachment; filename="{download}"')
  self.end_headers();self.wfile.write(body)
 def do_GET(self):
  try:
   p=urlsplit(self.path);q=parse_qs(p.query)
   if p.path in ('/api/bootstrap','/api/record'):
    try:
     from player_record_links import notify_page_ready
     notify_page_ready()
    except Exception:pass
   if p.path=='/api/reviewer-events':
    import reviewer_events
    if self.headers.get('X-NEA')!='1':return self.send(403,{})
    return self.send(200,reviewer_events.wait(q))
   if p.path=='/api/reviewer-delta':
    import reviewer_events
    return self.send(200,reviewer_events.delta(sys.modules[__name__],q))
   if p.path=='/api/ce-policy':
    from ce_marking import payload
    return self.send(200,payload())
   if p.path in ('/api/steam-sync','/api/steam-sync/records'):
    from steam_sync import payload,records
    return self.send(200,(records if p.path.endswith('/records') else payload)(sys.modules[__name__]))
   if p.path=='/api/import-steam-sync/status':
    from import_steam_sync import status
    return self.send(200,status(sys.modules[__name__]))
   if p.path.startswith('/api/live-assistant/'):
    from live_assistant import get
    return self.send(200,get(sys.modules[__name__],p.path,q))
   if p.path=='/api/effective-rules':
    from effective_api import payload
    return self.send(200,payload(sys.modules[__name__]))
   if p.path=='/api/rules':
    from rules_api import payload
    return self.send(200,payload())
   if p.path=='/api/portable/preferences':
    from portable_api import get
    return self.send(200,get(sys.modules[__name__]))
   if p.path=='/api/data-locations':
    from data_locations import payload
    return self.send(200,payload(sys.modules[__name__]))
   if p.path=='/api/libraries':
    from libraries import catalogue
    return self.send(200,catalogue(sys.modules[__name__]))
   if p.path=='/api/library-matches':
    from libraries import library_match_rows
    return self.send(200,library_match_rows(sys.modules[__name__],q.get('id',['current'])[0]))
   if p.path=='/api/health' and PARENT_LIBRARY is None and not q:
    self.send(200,{'application':APP,'dataset':SHA,'records':len(DATA),'classificationRules':ruleset_version()})
    try:self.wfile.flush()
    except OSError:pass
    _ensure_startup_warmup(sys.modules[__name__])
    return
   if p.path=='/api/encounters':
    from encounters import history
    return self.send(200,history(sys.modules[__name__],q.get('steamId',[''])[0]))
   if p.path=='/api/record-player-note':
    from player_record_links import player_note
    return self.send(200,player_note(sys.modules[__name__],{},q))
   if p.path=='/api/player-library/account-note':
    from player_library import account_note,select_store
    select_store(sys.modules[__name__])
    return self.send(200,account_note(q.get('steamId',[''])[0]))
   if p.path=='/api/player-library':
    from player_library import payload
    from player_record_links import sync
    sync(sys.modules[__name__])
    result=payload()
    from steam_profiles import names
    nicknames=names(sys.modules[__name__])
    result['players']=[{**row,'steamName':nicknames.get(row['steamId'],'')} for row in result['players']]
    return self.send(200,result)
   if p.path.startswith('/api/ce-library'):
    from ce_library_service import payload,ensure
    ensure(sys.modules[__name__])
    if p.path=='/api/ce-library':return self.send(200,payload(sys.modules[__name__],q.get('search',[''])[0]))
    if p.path=='/api/ce-library/effects':
     from drawable_catalog import effects
     return self.send(200,{'effects':list(effects().values())})
    if p.path=='/api/ce-library/preset-import-report':
     return self.send(200,json.loads((ROOT/'data/nrrelics-presets-import-report.json').read_text('utf8')))
    return self.send(404,{'error':'接口不存在'})
   if p.path=='/api/sync-config':
    from recent_sync import get_config
    return self.send(200,get_config(sys.modules[__name__]))
   if p.path=='/api/import-config':
    from delivery_config import get_import_config
    return self.send(200,get_import_config(sys.modules[__name__]))
   if p.path=='/api/archive-config':
    from delivery_config import get_archive_config
    return self.send(200,get_archive_config(sys.modules[__name__]))
   library=q.get('library',['current'])[0]
   if PARENT_LIBRARY is None and p.path.startswith('/api/'):
    from libraries import selected,view as library_view,combined_get
    ids=selected(sys.modules[__name__],q)
    if len(ids)>1:return combined_get(self,sys.modules[__name__],p,q,ids)
    target=library_view(sys.modules[__name__],ids[0])
    kept={k:v[0] for k,v in q.items() if k not in ('library','libraries')}
    self.path=p.path+('?' + urlencode(kept) if kept else '')
    return target.Handler.do_GET(self)
   if p.path=='/api/health':return self.send(200,{'application':APP,'dataset':SHA,'records':len(DATA),'classificationRules':ruleset_version()})
   if p.path=='/api/official-relics':
    from relic_legality import OFFICIAL,MANIFEST
    return self.send(200,{'parameterSha256':MANIFEST['sha256'],'relics':list(OFFICIAL.values())})
   if p.path=='/api/bootstrap':
    limit=queue_limit(q);records=DATA[:limit] if limit else DATA
    import rule_store
    return self.send(200,{'dataset':SHA,'records':queue_rows(records),'roles':list(dict.fromkeys(r['role'] for r in records)),'library':LIBRARY_KIND,'libraryTitle':LIBRARY_TITLE,'libraries':library_options(),'selectedLibraryIds':[LIBRARY_KIND],'recordCount':len(DATA),'styleCatalog':rule_store.style_catalog()})
   if p.path=='/api/ce-conflicts':
    e=edits();return self.send(200,ce_conflicts(list_views(DATA,e),dismissed_groups()))
   if p.path in ('/api/statistics-report','/api/statistics-bundle','/api/statistics-workbook'):
    from statistics_cache import get as statistics_snapshot
    records,report=statistics_snapshot(sys.modules[__name__],q,details=p.path!='/api/statistics-report')
    backup=snapshot() if p.path=='/api/statistics-bundle' else None
    if p.path=='/api/statistics-report':return self.send(200,report)
    if p.path=='/api/statistics-workbook':
     return self.send(200,export_workbook(records,report),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','nightreign-statistics-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'.xlsx')
    content=export_bundle(records,backup,report)
    return self.send(200,content,'application/zip','nightreign-statistics-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'.zip')
   if p.path=='/api/import-history':
    with connect() as c:imports=[{'filename':r['filename'],'created':r['created'],**json.loads(r['report'])} for r in c.execute('SELECT * FROM save_imports ORDER BY created DESC')]
    return self.send(200,{'imports':imports})
   if p.path=='/api/record':
    rid=q.get('id',[''])[0]
    if rid not in BYID:return self.send(404,{'error':'没有这条记录'})
    from loadout_versions import select as select_loadout
    return self.send(200,view(select_loadout(BYID[rid],q.get('loadout',[''])[0]),edit(rid),True))
   if p.path=='/api/backup':return self.send(200,snapshot(),download='nightreign-review-backup.json')
   if p.path=='/api/export':
    e=edits();out=[]
    for r in filter_records_by_date(DATA,q.get('dateFrom',[''])[0],q.get('dateTo',[''])[0]):
     v=view(r,e.get(r['id']));row={'对局ID':r['matchId'],'队伍位置':r['seat'],'身份':r['identity'],'名字':r['name'],'角色':r['role'],'记录时间_时区待核':r['date'],'夜王':r['boss'],'深度':r['depth'],'是否胜利':'中断' if is_interrupted(r) else '胜利' if r['win'] else '失败','系统初始判定':'\n'.join(r['baseTags']),'现流派':'\n'.join(v['tags']),'已审核':'是' if v['reviewed'] else '','CE':'CE' if v['ce'] else '','人工备注':v['notes'],'修改时间UTC':v['updated']}
     row.update(确认状态='已确认' if v['reviewed'] else '部分确认' if v['partial'] else '未审核',已确认流派='\n'.join(v['confirmedTags']),未确认流派='\n'.join(t for t in v['tags'] if t not in v['confirmedTags']))
     from ce_labels import label as ce_label
     row['CE']=ce_label(v) if r['identity']=='队友' else ''
     for w in r['weapons']:
      row['武器'+str(w['slot'])]='\n'.join([w['name']]+(['战技：'+w['skill']] if w['skill'] else [])+w['positive']+w['negative']+['法术：'+s for s in w['spells']])
     row['护符']='\n'.join(t['name']+'\n'+t['text'] for t in r['talismans'])
     for g in r['relics']:row['遗物'+str(g['slot'])]='未完整解析' if g['unavailable'] else '空槽' if g['empty'] else '\n'.join(g['positive']+g['negative'])
     out.append(row)
    return self.send(200,csv_bytes(out),'text/csv; charset=utf-8','nightreign-review.csv')
   if p.path=='/api/statistics':
    e=edits();counts={}
    for r in filter_records_by_date(DATA,q.get('dateFrom',[''])[0],q.get('dateTo',[''])[0]):
     v=view(r,e.get(r['id']))
     for t in v['tags']:
      o=counts.setdefault(t,{'流派':t,'本人总次数':0,'本人胜利次数':0,'队友总次数':0,'队友胜利次数':0,'队友CE标记次数':0,'队友非CE次数':0,'队友未判断次数':0,'中断次数':0})
      o[r['identity']+'总次数']+=int(not is_interrupted(r));o[r['identity']+'胜利次数']+=int(r['win'] and not is_interrupted(r));o['中断次数']+=int(is_interrupted(r));o['队友CE标记次数']+=int(v['ce'])
      if r['identity']=='队友':
       if v['ceStatus']=='clean':o['队友非CE次数']+=1
       elif v['ceStatus']=='unknown':o['队友未判断次数']+=1
    return self.send(200,csv_bytes(sorted(counts.values(),key=lambda r:-(r['本人总次数']+r['队友总次数']))),'text/csv; charset=utf-8','nightreign-style-statistics.csv')
   allowed={'/desktop.js':'desktop.js','/desktop.css':'desktop.css','/ce-policy.js':'ce-policy.js','/app-icon.png':'app-icon.png','/rule-forms.js':'rule-forms.js','/steam-sync.js':'steam-sync.js','/':'index.html','/index.html':'index.html','/app.js':'app.js','/live-review.js':'live-review.js','/rules-editor.js':'rules-editor.js','/effective-rules.js':'effective-rules.js','/build-presets.js':'build-presets.js','/player-library.js':'player-library.js','/library-manager.js':'library-manager.js','/import-selection.js':'import-selection.js','/style.css':'style.css'}
   if p.path not in allowed:return self.send(404,{'error':'页面不存在'})
   fn=ROOT/'web'/allowed[p.path];kind='text/html' if fn.suffix=='.html' else 'text/javascript' if fn.suffix=='.js' else 'image/png' if fn.suffix=='.png' else 'image/png' if fn.suffix=='.png' else 'text/css'
   data=fn.read_bytes();etag='"'+hashlib.sha256(data).hexdigest()+'"'
   self.send_response(304 if self.headers.get('If-None-Match')==etag else 200)
   self.send_header('Content-Type',kind+('' if kind.startswith('image/') else '; charset=utf-8'));self.send_header('ETag',etag)
   self.send_header('Cache-Control','private, no-cache');self.send_header('X-Content-Type-Options','nosniff')
   if self.headers.get('If-None-Match')!=etag:self.send_header('Content-Length',str(len(data)))
   self.end_headers()
   if self.headers.get('If-None-Match')!=etag:self.wfile.write(data)
   return
  except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
  except (ValueError,TypeError) as e:self.send(400,{'error':str(e)})
  except Exception:
   with (DB.parent/'errors.log').open('a',encoding='utf8') as f:traceback.print_exc(file=f)
   self.send(500,{'error':'读取失败，请查看本地服务日志'})
 def combined_get(self,p,q):
  from libraries import combined_get,selected
  return combined_get(self,sys.modules[__name__],p,q,selected(sys.modules[__name__],q))
 def do_POST(self):
  if self.path=='/api/reviewer-open':
   # Navigation does not touch the library or wait behind an active import.
   return Handler.portable_post(self)
  import portable_api
  with portable_api.WRITE_LOCK:
   if portable_api.SEALED and urlsplit(self.path).path!='/api/portable/checkpoint':return self.send(409,{'error':'便携数据已保存，此会话只读；继续编辑请重新载入工具箱'})
   return Handler.portable_post(self)
 def portable_post(self):
  origin=self.headers.get('Origin');port=self.server.server_port
  if origin and origin not in [f'http://127.0.0.1:{port}',f'http://localhost:{port}']:return self.send(403,{'error':'不允许跨站修改'})
  try:
   p=urlsplit(self.path);library=parse_qs(p.query).get('library',['current'])[0];self.path=p.path
   size=int(self.headers.get('Content-Length',0))
   if not 0<size<=64_000_000:raise ValueError('数据大小不正确（上限64MB）')
   body=self.rfile.read(size)
   if len(body)!=size:raise ValueError('上传未完成，请重新选择文件')
   if self.path=='/api/reviewer-open':
    import reviewer_events
    if origin:return self.send(403,{})
    return self.send(200,reviewer_events.navigate(json.loads(body).get('path')))
   if self.path=='/api/migrate-data':
    from migration_bridge import start
    return self.send(200,start('http://127.0.0.1:'+str(self.server.server_port)))
   if self.path=='/api/prepare-migration':
    from migration_bridge import prepare
    return self.send(200,prepare(json.loads(body)))
   if self.path=='/api/ce-policy':
    from ce_marking import update
    result=update(json.loads(body).get('flags',{}))
    import statistics_cache
    statistics_cache.CACHE.clear()
    return self.send(200,result)
   if self.path.startswith('/api/steam-sync/'):
    if self.path=='/api/steam-sync/supplement':
     from player_record_links import supplement_many
     return self.send(200,supplement_many(sys.modules[__name__],json.loads(body).get('items')))
    from steam_sync import post
    return self.send(200,post(sys.modules[__name__],self.path.rsplit('/',1)[-1],self.server.server_port,json.loads(body)))
   if self.path.startswith('/api/live-assistant/'):
    from live_assistant import post,LiveConflict
    try:
     result=post(sys.modules[__name__],self.path,json.loads(body))
     if self.path=='/api/live-assistant/observe':
      import reviewer_events
      reviewer_events.notify(result)
     return self.send(200,result)
    except LiveConflict as e:return self.send(409,{'error':str(e)})
   if self.path=='/api/statistics-complete':
    from statistics_exports import complete
    content,kind,filename=complete(sys.modules[__name__],json.loads(body),parse_qs(p.query))
    return self.send(200,content,kind,filename)
   if self.path=='/api/statistics-view-workbook':
    sheet=json.loads(body).get('table')
    if not isinstance(sheet,dict) or not isinstance(sheet.get('name'),str) or not isinstance(sheet.get('headers'),list) or not 1<=len(sheet['headers'])<=80 or not isinstance(sheet.get('rows'),list) or len(sheet['rows'])>100000:raise ValueError('统计表格式无效')
    if any(not isinstance(h,str) or len(h)>100 for h in sheet['headers']) or any(not isinstance(row,list) or len(row)!=len(sheet['headers']) or any(v is not None and type(v) not in (str,int,float,bool) or isinstance(v,str) and len(v)>32767 for v in row) for row in sheet['rows']):raise ValueError('统计表单元格格式无效')
    from portable_xlsx import export
    return self.send(200,export({'tables':[sheet]}),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet','nightreign-selected-statistics.xlsx')
   if self.path.startswith('/api/effective-rules/'):
    from effective_api import post
    return self.send(200,post(sys.modules[__name__],self.path,json.loads(body),parse_qs(p.query)))
   if self.path.startswith('/api/rules/'):
    from rules_api import post
    return self.send(200,post(sys.modules[__name__],self.path,json.loads(body),parse_qs(p.query)))
   if self.path.startswith('/api/portable/'):
    from portable_api import post
    return self.send(200,post(sys.modules[__name__],self.path,json.loads(body)))
   if self.path=='/api/import-preview':
    from import_selection import preview
    source_path=unquote(self.headers.get('X-Save-Path',''))[:2048].replace('\x00','').strip()
    return self.send(200,preview(sys.modules[__name__],body,Path(unquote(self.headers.get('X-Save-Name','NR0000.sl2'))).name[:200],self.headers.get('X-Target-Library','current'),self.headers.get('X-Import-Session',''),source_path))
   if self.path=='/api/import-selection':
    from import_selection import commit
    return self.send(200,commit(sys.modules[__name__],json.loads(body),self.server.server_port))
   if self.path=='/api/import-selection/sync':
    from import_selection import queue_sync
    return self.send(200,queue_sync(sys.modules[__name__],json.loads(body),self.server.server_port))
   if self.path=='/api/import-preview/release':
    from import_selection import release
    return self.send(200,release(sys.modules[__name__],json.loads(body)))
   if self.path=='/api/import-steam-sync/retry':
    from import_steam_sync import retry_worker
    return self.send(200,retry_worker('http://127.0.0.1:'+str(self.server.server_port)))
   if self.path=='/api/import-steam-sync/stop':
    from import_steam_sync import stop_worker
    return self.send(200,stop_worker())
   if self.path=='/api/import-steam-sync/prepare':
    from import_steam_sync import prepare_worker
    return self.send(200,prepare_worker('http://127.0.0.1:'+str(self.server.server_port)))
   if self.path=='/api/import-steam-sync/all':
    from import_steam_sync import enqueue_all_pending
    return self.send(200,enqueue_all_pending(sys.modules[__name__],'http://127.0.0.1:'+str(self.server.server_port)))
   if self.path.startswith('/api/libraries/'):
    from libraries import create,delete_library,rename,match_operation
    item=json.loads(body)
    if self.path=='/api/libraries/delete':return self.send(200,delete_library(sys.modules[__name__],item.get('library'),item.get('name'),item.get('uniqueAction'),item.get('targetLibrary')))
    if self.path=='/api/libraries/rename':return self.send(200,rename(sys.modules[__name__],item.get('library'),item.get('name')))
    if self.path=='/api/libraries/create':return self.send(200,create(sys.modules[__name__],item.get('name')))
    if self.path=='/api/libraries/match-operation':
      return self.send(200,match_operation(sys.modules[__name__],item.get('library'),item.get('operation'),item.get('matchIds'),item.get('targetLibrary'),item.get('uniqueAction')))
    return self.send(404,{'error':'接口不存在'})
   if self.path.startswith('/api/player-library/'):
    from player_library import save,delete,resolve,import_players
    from player_library import select_store
    select_store(sys.modules[__name__])
    item=json.loads(body)
    if self.path=='/api/player-library/account-note':
     from player_library import account_note
     return self.send(200,account_note(item.get('steamId',''),item.get('notes'),item.get('baseNotes')))
    if self.path=='/api/player-library/save':return self.send(200,save(item))
    if self.path=='/api/player-library/delete':return self.send(200,delete(item.get('steamId','')))
    if self.path=='/api/player-library/resolve':return self.send(200,resolve(item.get('value','')))
    if self.path=='/api/player-library/import':return self.send(200,import_players(item.get('players'),item.get('selection')))
    return self.send(404,{'error':'接口不存在'})
   if self.path=='/api/record-player-note':
    from player_record_links import player_note
    return self.send(200,player_note(sys.modules[__name__],json.loads(body),parse_qs(p.query)))
   if self.path=='/api/record-steam':
    from player_record_links import save_link
    return self.send(200,save_link(sys.modules[__name__],json.loads(body),parse_qs(p.query)))
   if self.path in ('/api/sync-config','/api/sync-recent'):
    from recent_sync import save_config,sync_recent
    item=json.loads(body)
    return self.send(200,save_config(sys.modules[__name__],item.get('savePath'),item.get('targetLibrary'),item.get('limit'),item.get('scope')) if self.path=='/api/sync-config' else sync_recent(sys.modules[__name__]))
   if self.path=='/api/import-config':
    from delivery_config import save_import_config
    item=json.loads(body)
    return self.send(200,save_import_config(sys.modules[__name__],item.get('targetLibrary'),item.get('scope')))
   if self.path=='/api/archive-config':
    from delivery_config import save_archive_config
    item=json.loads(body)
    return self.send(200,save_archive_config(sys.modules[__name__],item.get('scope')))
   if self.path.startswith('/api/ce-library/'):
    from ce_library_service import ensure,backup as library_backup,rebuild
    import ce_library
    ensure(sys.modules[__name__]);item=json.loads(body);library_backup(sys.modules[__name__])
    if self.path=='/api/ce-library/preset':
     from build_presets import save
     return self.send(200,save(item))
    if self.path=='/api/ce-library/preset-delete':
     from build_presets import delete
     return self.send(200,delete(item.get('id')))
    if self.path=='/api/ce-library/entry':return self.send(200,ce_library.update_entry(item.get('key'),item.get('positiveEffectIds'),item.get('enabled'),item.get('notes'),item.get('reviewStatus')))
    if self.path=='/api/ce-library/confirm-pending':return self.send(200,ce_library.confirm_pending())
    if self.path=='/api/ce-library/delete':return self.send(200,ce_library.delete_entry(item['key']))
    if self.path=='/api/ce-library/settings':
     settings=ce_library.update_settings(item)
     if settings['collectCe']:rebuild(sys.modules[__name__])
     return self.send(200,settings)
    if self.path=='/api/ce-library/rebuild':return self.send(200,rebuild(sys.modules[__name__]))
    return self.send(404,{'error':'接口不存在'})
   if PARENT_LIBRARY is None:
    from libraries import dispatch_post
    if dispatch_post(self,sys.modules[__name__],p,parse_qs(p.query),body):return
   if self.path=='/api/import-save':
    if size>32_000_000:raise ValueError('单份存档上限32MB')
    filename=Path(unquote(self.headers.get('X-Save-Name','NR0000.sl2.bak'))).name[:200]
    from recent_sync import attach_records
    return self.send(200,attach_records(sys.modules[__name__],import_save(body,filename)))
   item=json.loads(body)
   if self.path=='/api/ce-conflicts/dismiss':
    key=item.get('key');dismiss=item.get('dismiss',True)
    valid={('name:'+r['name'].strip()) for r in DATA if r['identity']=='队友' and r['name'].strip()}|{('steam:'+r['steamId']) for r in DATA if r.get('steamId')}
    if not isinstance(key,str) or key not in valid or type(dismiss) is not bool:raise ValueError('检查分组无效')
    dismiss_group(key,dismiss)
    return self.send(200,{'saved':True})
   if self.path=='/api/review':
    tags,ce,notes,reviewed,confirmed,ce_status=validate(item)
    if type(item.get('version')) is not int:raise ValueError('缺少记录版本')
    from loadout_sync import save_review,VersionConflict
    try:result=save_review(sys.modules[__name__],item)
    except VersionConflict as e:return self.send(409,{'error':str(e)})
    source_changed=bool(result.pop('reviewSourceChanged',False))
    source_keys=result.pop('reviewSourceChangedKeys',[])
    from ce_library_service import sync_after_review
    changed=sync_after_review(sys.modules[__name__],[item['id']],explicit_ce=bool(item.get('ceExplicit')))
    for peer in result.get('loadoutSync',{}).get('records',[]):
     from libraries import context
     target=context(sys.modules[__name__],peer.get('library','current'))
     changed=sync_after_review(target,[peer['id'].split('::')[-1]]) or changed
    if changed:result={**view(BYID[item['id']],edit(item['id']),True),**{k:v for k,v in result.items() if k=='loadoutSync'},'ceLibraryChanged':True}
    if source_changed:
     from player_record_links import sync_review
     sync_review(sys.modules[__name__],source_keys)
    backup();return self.send(200,result)
   if self.path=='/api/import':
    if item.get('application')!=APP or item.get('dataset')!=SHA:raise ValueError('备份不是这批数据，不能导入')
    from save_importer import validate_restored_records
    additions=validate_restored_records(item.get('additionalRecords',[]))
    prospective={**{r['id']:r for r in BASE_DATA},**{r['id']:r for r in additions},**BYID}
    from loadout_versions import validate_backup as validate_loadout_backup
    restored_loadouts=validate_loadout_backup(item.get('loadoutVersions',[]),prospective)
    relic_details=item.get('relicDetails',[]);relic_audits=item.get('relicAudits',[])
    if not isinstance(relic_details,list) or not isinstance(relic_audits,list) or len(relic_details)>len(prospective) or len(relic_audits)>len(prospective):raise ValueError('遗物校验备份格式无效')
    for entry in relic_details:
     if not isinstance(entry,dict) or entry.get('id') not in prospective or not isinstance(entry.get('relics'),list) or len(entry['relics'])!=6 or not isinstance(entry.get('sourceSha256',''),str):raise ValueError('遗物原始数据无效')
     if [q.get('slot') for q in entry['relics']]!=list(range(1,7)):raise ValueError('原始遗物槽位无效')
     for q in entry['relics']:
      if any(type(q.get(k)) is not int or not 0<=q[k]<=0xffffffff for k in ('rawItemId','itemId')):raise ValueError('原始遗物ID无效')
      if any(not isinstance(q.get(k),list) or len(q[k])!=3 or any(type(v) is not int or not 0<=v<=0xffffffff for v in q[k]) for k in ('positiveEffectIds','negativeEffectIds')):raise ValueError('原始词条槽无效')
    for entry in relic_audits:
     if not isinstance(entry,dict) or entry.get('id') not in prospective or not isinstance(entry.get('audit'),dict) or type(entry['audit'].get('illegalCe')) is not bool:raise ValueError('遗物校验结果无效')
    ce_initials=item.get('ceInitialTags',{})
    if not isinstance(ce_initials,dict) or any(k not in prospective or not isinstance(v,dict) or any(type(v.get(f)) is not bool for f in ('perfect','suspected')) for k,v in ce_initials.items()):raise ValueError('初始CE标签备份格式无效')
    initials=item.get('systemInitials',[])
    if not isinstance(initials,list) or len(initials)>len(prospective) or any(not isinstance(x,dict) or not isinstance(x.get('id'),str) for x in initials) or len({x['id'] for x in initials})!=len(initials):raise ValueError('系统初始判定备份格式无效')
    for initial in initials:
     rid=initial['id'];tags=initial.get('tags');proof=initial.get('evidence');version=initial.get('version')
     if rid not in prospective or not isinstance(tags,list) or len(tags)>20 or any(not isinstance(t,str) or len(t)>40 or not t.endswith(prospective[rid]['alias']) for t in tags):raise ValueError('系统初始判定标签无效')
     if not isinstance(proof,list) or len(proof)>100 or any(not isinstance(e,dict) or e.get('tag') not in tags or not isinstance(e.get('rule'),str) or not isinstance(e.get('text'),str) for e in proof):raise ValueError('系统初始判定依据无效')
     if not isinstance(version,str) or not version or len(version)>100:raise ValueError('系统初始判定版本无效')
    excluded=item.get('excludedMatches',[]);known_matches={r['matchId'] for r in prospective.values()}
    if not isinstance(excluded,list) or any(not isinstance(q,dict) or q.get('matchId') not in known_matches or not isinstance(q.get('reason',''),str) or len(q.get('reason',''))>2000 or not isinstance(q.get('created',''),str) for q in excluded):raise ValueError('已删除对局备份无效')
    excluded_records=item.get('excludedRecords',[])
    if not isinstance(excluded_records,list) or any(not isinstance(q,dict) or q.get('id') not in prospective or not isinstance(q.get('reason',''),str) or len(q.get('reason',''))>2000 or not isinstance(q.get('created',''),str) for q in excluded_records):raise ValueError('已删除人员记录备份无效')
    incoming=item.get('reviews')
    accounts=item.get('recordAccounts',[])
    from player_library import steam_id
    if not isinstance(accounts,list) or len(accounts)>len(prospective) or any(not isinstance(x,dict) or x.get('id') not in prospective for x in accounts):raise ValueError('Steam关联备份格式无效')
    for x in accounts:steam_id(x.get('steam_id',''))
    if len({x['id'] for x in accounts})!=len(accounts):raise ValueError('Steam关联备份存在重复记录')
    if not isinstance(incoming,list) or len(incoming)>len(prospective) or any(not isinstance(x,dict) for x in incoming) or len({x.get('id') for x in incoming})!=len(incoming):raise ValueError('备份记录无效或重复')
    validated=[(v,validate(v,prospective)) for v in incoming]
    for v in incoming:
     if any(k in v and type(v[k]) is not bool for k in ('tagsManuallyEdited','ceManuallyEdited')):raise ValueError('人工修改标记格式无效')
     if any(k in v and not isinstance(v[k],str) for k in ('tagSyncFrom','ceSyncFrom')):raise ValueError('同步来源格式无效')
    dismissed=item.get('ceDismissedKeys',[])
    if not isinstance(dismissed,list) or any(not isinstance(key,str) or not key.startswith(('name:','steam:')) or len(key)>200 for key in dismissed):raise ValueError('已移出检查的分组格式无效')
    dismissed_members=item.get('ceDismissedGroups',[])
    if not isinstance(dismissed_members,list) or any(not isinstance(g,dict) or g.get('key') not in dismissed or not isinstance(g.get('members'),list) or any(not isinstance(m,str) or len(m)>200 for m in g['members']) for g in dismissed_members):raise ValueError('隐藏分组成员格式无效')
    member_map={g['key']:g['members'] for g in dismissed_members}
    with LOCK:
     # Preserve a complete export immediately before an explicit import.
     dest=DB.parent/'backups';dest.mkdir(exist_ok=True);(dest/('before-import-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.json')).write_text(json.dumps(snapshot(),ensure_ascii=False),encoding='utf8')
     with connect() as c:
      for rid in {r[0] for r in restored_loadouts}:c.execute('DELETE FROM loadout_versions WHERE record_id=?',(rid,))
      c.executemany('INSERT INTO loadout_versions VALUES (?,?,?,?,?)',restored_loadouts)
      for q in excluded:c.execute('INSERT OR IGNORE INTO excluded_matches VALUES (?,?,?)',(q['matchId'],q.get('reason',''),q.get('created') or now()))
      for q in excluded_records:c.execute('INSERT OR IGNORE INTO excluded_records VALUES (?,?,?)',(q['id'],q.get('reason',''),q.get('created') or now()))
      for entry in relic_details:c.execute('INSERT INTO relic_raw_details VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,source_sha=excluded.source_sha',(entry['id'],json.dumps(entry['relics']),entry.get('sourceSha256','backup')))
      for entry in relic_audits:c.execute('INSERT INTO relic_audits VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated=excluded.updated',(entry['id'],json.dumps(entry['audit'],ensure_ascii=False),now()))
      for x in accounts:c.execute('INSERT INTO record_accounts VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET steam_id=excluded.steam_id,profile_url=excluded.profile_url,updated=excluded.updated',(x['id'],x['steam_id'],'https://steamcommunity.com/profiles/'+x['steam_id']+'/',now()))
      for r in additions:
       if r['id'] not in BYID:c.execute('INSERT OR IGNORE INTO additional_records VALUES (?,?,?,?)',(r['id'],json.dumps(r,ensure_ascii=False),r.get('sourceSaveSha256','backup'),now()))
      for key in dismissed:
       members=member_map.get(key,sorted(group_members([{**r,'library':LIBRARY_KIND} for r in prospective.values()],key)))
       c.execute('INSERT INTO ce_conflict_dismissals (key,updated,member_ids) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET updated=excluded.updated,member_ids=excluded.member_ids',(key,now(),json.dumps(members)))
      if ce_initials:c.execute('INSERT INTO app_settings VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated',(__import__('ce_tags').KEY,json.dumps(ce_initials),now()))
      for initial in initials:c.execute('INSERT INTO system_initials VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET tags=excluded.tags,evidence=excluded.evidence,rule_version=excluded.rule_version,updated=excluded.updated',(initial['id'],json.dumps(initial['tags'],ensure_ascii=False),json.dumps(initial['evidence'],ensure_ascii=False),initial['version'],now()))
      for v,(tags,ce,notes,reviewed,confirmed,ce_status) in validated:
       old=c.execute('SELECT version FROM reviews WHERE id=?',(v['id'],)).fetchone();version=old['version'] if old else 0
       c.execute('INSERT INTO reviews (id,tags,ce,notes,reviewed,version,updated,confirmed_tags,ce_status) VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET tags=excluded.tags,ce=excluded.ce,notes=excluded.notes,reviewed=excluded.reviewed,version=excluded.version,updated=excluded.updated,confirmed_tags=excluded.confirmed_tags,ce_status=excluded.ce_status',(v['id'],json.dumps(tags,ensure_ascii=False),int(ce),notes,int(reviewed),version+1,now(),json.dumps(confirmed,ensure_ascii=False),ce_status))
       c.execute('UPDATE reviews SET tags_manual=?,ce_manual=?,tag_sync_from=?,ce_sync_from=? WHERE id=?',(int(v.get('tagsManuallyEdited',True)),int(v.get('ceManuallyEdited',True)),v.get('tagSyncFrom',''),v.get('ceSyncFrom',''),v['id']))
       c.execute('UPDATE reviews SET perfect_ce=? WHERE id=?',(int(v.get('perfectCe',False) and ce_status=='ce'),v['id']))
     load_additions()
    from player_record_links import sync
    sync(sys.modules[__name__]);return self.send(200,{'imported':len(validated),'additionalPeople':len(additions)})
   return self.send(404,{'error':'接口不存在'})
  except (ValueError,TypeError,KeyError,json.JSONDecodeError) as e:return self.send(400,{'error':str(e)})
  except Exception:
   with (DB.parent/'errors.log').open('a',encoding='utf8') as f:traceback.print_exc(file=f)
  self.send(500,{'error':'保存失败，原记录未被替换，请重试'})

_WARMUP_LOCK=threading.Lock();_WARMUP_STARTED=False

def _ensure_startup_warmup(module):
 global _WARMUP_STARTED
 with _WARMUP_LOCK:
  if _WARMUP_STARTED:return
  _WARMUP_STARTED=True
 threading.Thread(target=_startup_warmup,args=(module,),daemon=True,name='StartupWarmup').start()

def _startup_warmup(module):
 # Move lazy CE/library imports and legacy-context loading off the health and
 # first-paint path. The page still requests its own data normally.
 try:
  # Rule-module import and the independent library contexts can overlap.
  errors=[]
  def load_modules():
   try:
    import ce_library,ce_library_service,relic_legality
   except Exception as exc:errors.append(exc)
  def load_contexts():
   try:
    from libraries import contexts
    contexts(module)
   except Exception as exc:errors.append(exc)
  tasks=[threading.Thread(target=fn,daemon=True) for fn in (load_modules,load_contexts)]
  for task in tasks:task.start()
  for task in tasks:task.join()
  if errors:raise errors[0]
  from ce_library_service import ensure
  ensure(module)
 except Exception:
  with (DB.parent/'errors.log').open('a',encoding='utf8') as f:traceback.print_exc(file=f)

def _existing_instance(url,port):
 # A refused loopback connect can wait a full second on Windows. Probe the
 # port cheaply first, then keep the normal 1s health request for a real server.
 try:
  with socket.create_connection(('127.0.0.1',port),timeout=.05):pass
 except OSError:return None
 try:
  with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url+'/api/health',timeout=1) as f:return json.load(f)
 except Exception:return None

def main():
 global DB
 ap=argparse.ArgumentParser();ap.add_argument('--port',type=int,default=8769);ap.add_argument('--data-dir',type=Path,default=DEFAULT_DATA);ap.add_argument('--open',action='store_true');ap.add_argument('--players',action='store_true');args=ap.parse_args()
 if args.data_dir.resolve()==(ROOT/'data').resolve() and args.port in (8769,8770,8772,8773,8774,8775,8776,8777,8778,8779,8780,8781,8782,8783,8784):args.port=8785
 DB=args.data_dir/'reviews.sqlite';url=f'http://127.0.0.1:{args.port}'
 existing=_existing_instance(url,args.port)
 if existing and existing.get('application')==APP and existing.get('dataset')==SHA:
  if args.open:webbrowser.open(url+'/#players' if args.players else url)
  return
 initialize()
 from loadout_sync import recover_pending_reviews
 recover_pending_reviews(sys.modules[__name__])
 from player_record_links import sync_startup
 try:sync_startup(sys.modules[__name__])
 except Exception:
  with (DB.parent/'errors.log').open('a',encoding='utf8') as f:traceback.print_exc(file=f)
 server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
 if args.open:threading.Timer(.5,lambda:webbrowser.open(url+'/#players' if args.players else url)).start()
 if sys.stdout:print(url,flush=True)
 _ensure_startup_warmup(sys.modules[__name__])
 server.serve_forever()
if __name__=='__main__':main()
