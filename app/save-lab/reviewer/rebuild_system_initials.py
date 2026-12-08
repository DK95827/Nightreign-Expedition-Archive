"""Rebuild system baselines without replacing any current manual decisions."""
import argparse,collections,contextlib,datetime,hashlib,json,sqlite3
from pathlib import Path
import server
from style_classifier import classify_record,RULESET_VERSION

def rebuild(module=None):
 module=module or server
 with module.LOCK:
  edits=module.edits();current={r['id']:module.view(r,edits.get(r['id']),with_ce=False) for r in module.DATA}
  results={r['id']:classify_record(r) for r in module.DATA}
  dest=module.DB.parent/'backups'/('before-system-initials-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.sqlite')
  dest.parent.mkdir(exist_ok=True)
  with module.connect() as c,contextlib.closing(sqlite3.connect(dest)) as b:c.backup(b)
  with module.connect() as c:
   before={r['id']:dict(r) for r in c.execute('SELECT * FROM reviews')}
   changed=0;frozen=0;stamp=module.now()
   for rid,result in results.items():
    old=current[rid]
    changed+=int(module.BYID[rid]['baseTags']!=result['tags'])
    # Rows without an edit previously inherited their displayed tags from the
    # baseline. Freeze those current tags if the new baseline would change them.
    if rid not in before and old['tags']!=result['tags']:
     c.execute('INSERT INTO reviews (id,tags,ce,notes,reviewed,version,updated,confirmed_tags,ce_status) VALUES (?,?,?,?,?,?,?,?,?)',
      (rid,json.dumps(old['tags'],ensure_ascii=False),int(old.get('manualCeStatus',old['ceStatus'])=='ce'),old['notes'],int(old['reviewed']),1,stamp,json.dumps(old['confirmedTags'],ensure_ascii=False),old.get('manualCeStatus',old['ceStatus'])))
     frozen+=1
    c.execute('INSERT INTO system_initials VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET tags=excluded.tags,evidence=excluded.evidence,rule_version=excluded.rule_version,updated=excluded.updated',
     (rid,json.dumps(result['tags'],ensure_ascii=False),json.dumps(result['evidence'],ensure_ascii=False),result['version'],stamp))
  module.load_additions()
  with module.connect() as c:after={r['id']:dict(r) for r in c.execute('SELECT * FROM reviews')}
  assert all(after[rid]==row for rid,row in before.items()),'An existing manual review changed'
  for rid,old in current.items():
   new=module.view(module.BYID[rid],after.get(rid),with_ce=False)
   for key in ('tags','confirmedTags','reviewed','partial','ce','ceStatus','notes'):
    assert new[key]==old[key],(rid,key)
  report={'ruleVersion':RULESET_VERSION,'records':len(results),'changedSystemInitials':changed,'matched':sum(bool(r['tags']) for r in results.values()),
   'unmatched':sum(not r['tags'] for r in results.values()),'existingManualReviewsPreserved':len(before),'frozenInheritedTags':frozen,'backup':str(dest)}
  (dest.parent/(dest.stem+'-report.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
  return report

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--data-dir',type=Path,default=server.ROOT/'data');args=parser.parse_args()
 server.DB=args.data_dir/'reviews.sqlite';server.initialize()
 print(json.dumps(rebuild(),ensure_ascii=False))
