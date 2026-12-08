"""Explicitly requested whole-match removal, backed up and persisted across imports."""
import json,collections,datetime,sqlite3,contextlib
from pathlib import Path
import server,relic_legality as rules,ce_library,ce_library_service

def run():
 server.DB=server.ROOT/'data/reviews.sqlite';server.initialize();modules=[server,server.legacy_context()]
 classified={m.LIBRARY_KIND:{r['id']:rules.inspect_record(r) for r in m.DATA} for m in modules}
 matches={r['matchId'] for m in modules for r in m.DATA if r['identity']=='本人' and classified[m.LIBRARY_KIND][r['id']]['darkModifiedCe']}
 stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S');out=rules.ROOT/'outputs'/('delete-own-dark-matches-'+stamp);out.mkdir()
 shared_backup=ce_library_service.backup(server);catalog_before={q['key']:q for q in ce_library.list_entries(include_deleted=True)}
 report={'rulesVersion':rules.VERSION,'targetMatchIds':sorted(matches),'sharedLibraryBackup':shared_backup,'libraries':[]}
 for module in modules:
  removed=[r for r in module.DATA if r['matchId'] in matches];keep=[r for r in module.DATA if r['matchId'] not in matches]
  by_match=collections.Counter(r['matchId'] for r in removed);assert all(n==3 for n in by_match.values()),'Must remove complete three-person matches'
  dest=out/(module.LIBRARY_KIND+'-before.sqlite')
  with contextlib.closing(sqlite3.connect(module.DB)) as src,contextlib.closing(sqlite3.connect(dest)) as dst:src.backup(dst)
  with module.connect() as c:before=[tuple(q) for q in c.execute('SELECT * FROM reviews ORDER BY id')]
  (out/(module.LIBRARY_KIND+'-removed-records.json')).write_text(json.dumps(removed,ensure_ascii=False,indent=2),encoding='utf8')
  counters=collections.Counter()
  with module.connect() as c:
   for match in by_match:c.execute('INSERT OR IGNORE INTO excluded_matches VALUES (?,?,?)',(match,'用户要求删除本人暗改CE整场及队友；'+rules.VERSION,module.now()))
   for row in keep:
    audit=classified[module.LIBRARY_KIND][row['id']];old=row.get('relicAudit') or {}
    for key in ['originalCeStatus','manualConflict','userConfirmedIllegalCe','userConfirmedIllegalCeAt','library','historicalReviewRequired']:
     if key in old:audit[key]=old[key]
    if audit['illegalCe']:audit['historicalReviewRequired']=False
    c.execute('INSERT INTO relic_audits VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated=excluded.updated',(row['id'],json.dumps(audit,ensure_ascii=False),module.now()))
    counters['illegalCe']+=audit['visibleIllegalCe'];counters['darkModifiedCe']+=audit['darkModifiedCe'];counters['bothKinds']+=audit['visibleIllegalCe'] and audit['darkModifiedCe']
  with module.connect() as c:after=[tuple(q) for q in c.execute('SELECT * FROM reviews ORDER BY id')]
  assert before==after,'Existing review, CE, notes or tags changed'
  module.load_additions();assert len(module.DATA)==len(keep);assert not any(r['matchId'] in matches for r in module.DATA)
  report['libraries'].append({'library':module.LIBRARY_KIND,'removedMatches':len(by_match),'removedPeople':len(removed),'remainingPeople':len(keep),'automaticCategories':dict(counters),'manualDataPreserved':True})
  print(report['libraries'][-1],flush=True)
 report['catalogRebuild']=ce_library_service.rebuild(server)
 catalog_after={q['key']:q for q in ce_library.list_entries(include_deleted=True)}
 for key in catalog_before.keys()&catalog_after.keys():
  for field in ['reviewStatus','enabled','deleted','notes']:
   assert catalog_before[key][field]==catalog_after[key][field],(key,field)
 report['catalogStatusPreserved']=True
 report['catalogCounts']=dict(collections.Counter(q['reviewStatus'] for q in catalog_after.values() if not q['deleted']))
 (out/'删除及规则更新报告.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
 print('REPORT',out,flush=True);print('CATALOG',report['catalogRebuild'],report['catalogCounts'],flush=True)
 return report
if __name__=='__main__':run()
