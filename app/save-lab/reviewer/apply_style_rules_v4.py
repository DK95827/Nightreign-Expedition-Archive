"""Apply the specifically authorized V4 label changes, preserving other decisions."""
import collections,contextlib,datetime,json,sqlite3
from pathlib import Path
import server
from style_classifier import classify_record,RULESET_VERSION
from tag_policy import normalize_tags,auto_confirmed_tags,DROPPED_TAGS

def apply(module,new_families=('狩猎神祇',)):
 with module.LOCK:
  stamp=module.now();dest=module.DB.parent/'backups'/('before-style-v4-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.sqlite');dest.parent.mkdir(exist_ok=True)
  with module.connect() as c,contextlib.closing(sqlite3.connect(dest)) as target:c.backup(target)
  prior=module.edits();counts=collections.Counter();removed=collections.Counter();added=collections.Counter();results={}
  with module.connect() as c:
   for r in module.DATA:
    row=prior.get(r['id']);before=json.loads(row['tags']) if row else r['baseTags']
    result=classify_record(r)
    results[r['id']]=result
    after=normalize_tags(before,r['alias']) if row else result['tags']
    for family in new_families:
     tag=family+r['alias']
     if tag in result['tags'] and tag not in after:after.append(tag)
    after=normalize_tags(after,r['alias'])
    confirmed=normalize_tags(json.loads(row['confirmed_tags']),r['alias']) if row else []
    confirmed=list(dict.fromkeys([t for t in confirmed if t in after]+auto_confirmed_tags(after,r['alias'])))
    reviewed=bool(after) and len(confirmed)==len(after)
    c.execute('INSERT INTO system_initials VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET tags=excluded.tags,evidence=excluded.evidence,rule_version=excluded.rule_version,updated=excluded.updated',
     (r['id'],json.dumps(result['tags'],ensure_ascii=False),json.dumps(result['evidence'],ensure_ascii=False),RULESET_VERSION,stamp))
    if before!=after:counts['changedTags']+=1;removed.update(set(before)-set(after));added.update(set(after)-set(before))
    old_confirmed=json.loads(row['confirmed_tags']) if row else []
    if set(confirmed)!=set(old_confirmed):counts['changedConfirmations']+=1
    if row:
     if before!=after or confirmed!=old_confirmed or bool(row['reviewed'])!=reviewed:
      c.execute('UPDATE reviews SET tags=?,confirmed_tags=?,reviewed=?,version=version+1,updated=? WHERE id=?',
       (json.dumps(after,ensure_ascii=False),json.dumps(confirmed,ensure_ascii=False),int(reviewed),stamp,r['id']))
    elif confirmed:
     c.execute('INSERT INTO reviews (id,tags,ce,notes,reviewed,version,updated,confirmed_tags,ce_status) VALUES (?,?,?,?,?,?,?,?,?)',
      (r['id'],json.dumps(after,ensure_ascii=False),0,'',int(reviewed),1,stamp,json.dumps(confirmed,ensure_ascii=False),'unknown'))
  module.load_additions();post=module.edits()
  for rid,old in prior.items():
   for key in ('ce','ce_status','notes','tags_manual','ce_manual','tag_sync_from','ce_sync_from'):
    assert post[rid][key]==old[key],(module.LIBRARY_KIND,rid,key)
   original=json.loads(old['tags']);current=json.loads(post[rid]['tags'])
   # Only explicit removals/renaming and the newly requested prayer may change manual tags.
   alias=module.BYID[rid]['alias']
   expected=normalize_tags(original+[family+alias for family in new_families if family+alias in results[rid]['tags']],alias)
   assert current==expected,(rid,current,expected)
  report={'library':module.LIBRARY_KIND,'records':len(module.DATA),'rules':RULESET_VERSION,**counts,'removedTags':dict(removed),'addedTags':dict(added),'backup':str(dest)}
  dest.with_suffix('.report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
  return report

if __name__=='__main__':
 server.DB=server.ROOT/'data/reviews.sqlite';server.initialize()
 reports=[apply(server),apply(server.legacy_context())]
 print(json.dumps(reports,ensure_ascii=False,indent=2))
