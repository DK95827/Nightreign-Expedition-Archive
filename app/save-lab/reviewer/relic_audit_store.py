"""Persist relic audit evidence without replacing existing manual CE decisions."""
import collections,contextlib,json,sqlite3
from relic_legality import inspect_record,VERSION,OFFICIAL,MANIFEST,current_version

RAW_FIELDS=('slot','rawItemId','itemId','positiveEffectIds','negativeEffectIds')

def confirm_all_illegal_ce(module,ids=None):
 """Explicit user confirmation of every currently audited illegal record."""
 with module.LOCK:
  module.backup();edits=module.edits();stamp=module.now();changes=[];total=0
  with module.connect() as c:
   for r in module.DATA:
    if not r.get('illegalCe') or ids is not None and r['id'] not in ids:continue
    total+=1;previous=module.view(r,edits.get(r['id']));audit=dict(r.get('relicAudit') or {})
    if previous['ceStatus']!='ce':
     changes.append({'id':r['id'],'name':r['name'],'role':r['role'],'previousCeStatus':previous['ceStatus']})
    if r['id'] in edits:
     c.execute('UPDATE reviews SET ce=1,ce_status=?,ce_manual=1,version=version+1,updated=? WHERE id=?',('ce',stamp,r['id']))
    else:
     c.execute('INSERT INTO reviews (id,tags,ce,notes,reviewed,version,updated,confirmed_tags,ce_status,ce_manual) VALUES (?,?,?,?,?,?,?,?,?,?)',
      (r['id'],json.dumps(previous['tags'],ensure_ascii=False),1,previous.get('notes',''),int(previous['reviewed']),1,stamp,json.dumps(previous['confirmedTags'],ensure_ascii=False),'ce',1))
    audit.update(manualConflict=False,userConfirmedIllegalCe=True,userConfirmedIllegalCeAt=stamp)
    c.execute('UPDATE relic_audits SET payload=?,updated=? WHERE id=?',(json.dumps(audit,ensure_ascii=False),stamp,r['id']))
  module.load_additions()
  return {'library':module.LIBRARY_KIND,'illegalRecords':total,'changedCount':len(changes),'changes':changes}

def apply_audits(module,ids=None):
 with module.LOCK:
  module.backup();edits=module.edits();selected=[r for r in module.DATA if ids is None or r['id'] in ids]
  counts=collections.Counter();conflicts=[];unexplained=[];rows=[];stamp=module.now()
  # Initial CE labels may write app_settings. Complete those writes before
  # opening the audit transaction, instead of nesting SQLite writers.
  import ce_tags
  with ce_tags.batch(module):previous_views={r['id']:module.view(r,edits.get(r['id']),with_ce=False) for r in selected}
  markings=ce_tags.read(module)
  with module.connect() as c:
   for r in selected:
    previous=previous_views[r['id']];audit=inspect_record(r)
    illegal=audit['illegalCe'];manual=previous['ceStatus'];protected=previous['ceManuallyEdited']
    audit.update(originalCeStatus=manual,manualConflict=bool(illegal and manual=='clean'),library=module.LIBRARY_KIND)
    counts['records']+=1;counts['illegalPeople']+=int(illegal)
    for item in audit['items']:counts[item['status']+'Stones']+=1
    violations=[{'slot':item['slot'],**v} for item in audit['items'] for v in item['violations']]
    detail={'id':r['id'],'library':module.LIBRARY_KIND,'name':r['name'],'role':r['role'],'date':r['date'],'boss':r['boss'],
     'depth':r['depth'],'originalCeStatus':manual,'illegalCe':illegal,'violations':violations}
    if illegal and manual=='clean':conflicts.append(detail);counts['manualCleanConflicts']+=1
    if not illegal and manual=='ce':unexplained.append(detail);counts['originalCeNotExplainedByTheseRules']+=1
    # Only unjudged rows are automatically marked CE. A saved
    # manual non-CE decision remains visible as a conflict requiring review.
    if illegal and manual=='unknown' and (markings.get(r['id'],{}).get('marking') or {}).get('illegal',True):
     old=edits.get(r['id'])
     if old:c.execute('UPDATE reviews SET ce=1,ce_status=?,version=version+1,updated=? WHERE id=?',('ce',stamp,r['id']))
     else:c.execute('INSERT INTO reviews (id,tags,ce,notes,reviewed,version,updated,confirmed_tags,ce_status) VALUES (?,?,?,?,?,?,?,?,?)',
      (r['id'],json.dumps(previous['tags'],ensure_ascii=False),1,'',int(previous['reviewed']),1,stamp,json.dumps(previous['confirmedTags'],ensure_ascii=False),'ce'))
     counts['newAutomaticCe']+=1
    c.execute('INSERT INTO relic_audits (id,payload,updated) VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated=excluded.updated',
     (r['id'],json.dumps(audit,ensure_ascii=False),stamp))
    rows.append(detail)
  module.load_additions(ids)
  return {'library':module.LIBRARY_KIND,'version':current_version(),'counts':dict(counts),'manualCleanConflicts':conflicts,
   'originalCeNotExplained':unexplained,'records':rows,'officialRelics':len(OFFICIAL),'parameterSha256':MANIFEST['sha256']}
