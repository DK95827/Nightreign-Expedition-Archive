"""Recover original item IDs and six effect positions from prior parsed sources."""
from pathlib import Path
import collections,json
from save_importer import effects,HERO
from legacy_parser import parse_legacy_backup
from relic_audit_store import RAW_FIELDS

def matches(record,relics):
 if len(record['relics'])!=6 or len(relics)!=6:return False
 for before,after in zip(record['relics'],relics):
  if before['slot']!=after['slot'] or before['empty']!=after['empty']:return False
  if before['empty']:continue
  if before['positive']!=after['positive'] or before['negative']!=after['negative']:return False
 return True

def raw_relic(q):
 values=q['effects']+q['curses']
 return {'slot':q['slot'],'empty':q['id']==0xffffffff,'rawItemId':q['id'],'itemId':q['id']&0x7fffffff,
  'positiveEffectIds':q['effects'],'negativeEffectIds':q['curses'],'positive':effects(values,False),'negative':effects(values,True)}

def backfill(current,legacy):
 found={};provenance={};issues=[]
 raw=json.loads((current.ROOT.parent/'merged/all-loadouts-raw.json').read_text(encoding='utf8'))
 for match in raw:
  for player in match['players']:
   rid=match['key']+':'+str(player['seat'])
   if rid not in current.BYID:continue
   items=[raw_relic(q) for q in player['relics']]
   person=current.BYID[rid]
   if player['name']==person['name'] and HERO[player['hero']]==person['role'] and matches(person,items):found[('current',rid)]=items;provenance[('current',rid)]=match['sha256']
   else:issues.append({'library':'current','id':rid,'reason':'历史原始槽位与当前显示词条未完全一致，未套用'})
 # Only read source files explicitly under the user-authorized archive directory.
 inventory=json.loads((legacy.DB.parent.parent/'source-inventory.json').read_text(encoding='utf8'))
 by_sha={sha:paths[0] for sha,paths in inventory['unique'].items()}
 wanted=collections.defaultdict(list)
 for r in legacy.DATA:wanted[r['sourceSaveSha256']].append(r['id'])
 for sha,rids in wanted.items():
  path=Path(by_sha[sha]);allowed=Path(json.loads((legacy.DB.parent.parent/'build-report.json').read_text(encoding='utf8'))['sourceRoot'])
  if not path.resolve().is_relative_to(allowed.resolve()):raise ValueError('存档来源不在用户指定的D盘目录中')
  rows,_=parse_legacy_backup(path.read_bytes());by_id={r['id']:r for r in rows}
  for rid in rids:
   candidate=by_id.get(rid)
   if candidate and matches(legacy.BYID[rid],candidate['relics']):
    found[('legacy',rid)]=candidate['relics'];provenance[('legacy',rid)]=sha
   else:issues.append({'library':'legacy','id':rid,'reason':'旧版原始槽位与当前显示词条未完全一致，未套用'})
 for module in (current,legacy):
  with module.connect() as c:
   for (kind,rid),items in found.items():
    if kind!=module.LIBRARY_KIND:continue
    payload=[{key:q[key] for key in RAW_FIELDS} for q in items]
    c.execute('INSERT INTO relic_raw_details (id,payload,source_sha) VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,source_sha=excluded.source_sha',
     (rid,json.dumps(payload),provenance[(kind,rid)]))
  module.load_additions()
 return {'recoveredRecords':dict(collections.Counter(kind for kind,rid in found)),'issues':issues}
