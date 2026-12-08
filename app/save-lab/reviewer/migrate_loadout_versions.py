"""Recover retained backup variations; never edits reviews or classification rules."""
import json,sys,struct
from pathlib import Path
import loadout_versions as versions

def migrate(root):
 from libraries import contexts,snapshot_backup
 from record_payload import parse_payload
 from save_importer import convert_player
 modules=contexts(root);report={'files':0,'playersCompared':0,'updatedRecords':0,'improvedRecords':0,'issues':[]};changed={m.LIBRARY_KIND:set() for m in modules}
 report['backups']={}
 for m in modules:versions.ensure(m);report['backups'][m.LIBRARY_KIND]=snapshot_backup(m,'before-loadout-versions')
 variants=root.ROOT.parent/'merged';files=list(variants.glob('*.variant.result'))
 # Include the selected source as well, because the old main table may have
 # selected only one player's richer snapshot from that source.
 mids={'-'.join(p.name.split('-')[:2]) for p in files}
 files+=[variants/(mid+'.result') for mid in mids if (variants/(mid+'.result')).is_file()]
 for path in sorted(files):
  mid='-'.join(path.name.split('-')[:2]).removesuffix('.result');targets=[m for m in modules if mid+':1' in m.BYID]
  if not targets:continue
  try:
   summary=path.with_suffix('.summary').read_bytes();payload=path.read_bytes();raw_people=parse_payload(summary,payload)
   report['files']+=1
   for m in targets:
    reference=m.BYID[mid+':1'];meta=dict(key=mid,date=reference['date'],boss=reference['boss'],depth=reference['depth'],win=reference['win'],minutes=reference['minutes'],sha256='retained:'+path.name,mode=reference.get('mode',2),playerCount=reference.get('playerCount',3))
    people=[convert_player(meta,p) for p in raw_people if p['relic_status']=='已提取']
    people=[r for r in people if r['id'] in m.BYID and r['role']==m.BYID[r['id']]['role']]
    report['playersCompared']+=len(people);ids,improved=versions.register(m,people,path.name);changed[m.LIBRARY_KIND].update(ids);report['improvedRecords']+=len(improved)
  except (ValueError,KeyError,OSError,struct.error,IndexError) as exc:report['issues'].append({'file':str(path),'reason':str(exc)})
 legacy=root.LEGACY_ROOT/'loadout-variants.json'
 if legacy.is_file():
  for mid,rows in json.loads(legacy.read_text('utf-8')).items():
   for row in rows:
    for m in modules:
     ids,improved=versions.register(m,row['players'],row.get('sourceSha256','legacy'));changed[m.LIBRARY_KIND].update(ids);report['improvedRecords']+=len(improved)
 for m in modules:
  if changed[m.LIBRARY_KIND]:m.load_additions(changed[m.LIBRARY_KIND])
 report['updatedRecords']=sum(map(len,changed.values()));report['changedByLibrary']={k:sorted(v) for k,v in changed.items()}
 report['recordsWithMultipleVersions']=sum(sum(r.get('loadoutVersionCount',1)>1 for r in m.DATA) for m in modules)
 return report

if __name__=='__main__':
 import argparse
 p=argparse.ArgumentParser();p.add_argument('--report',type=Path,required=True);args=p.parse_args()
 import server
 server.DB=server.ROOT/'data/reviews.sqlite';server.initialize()
 result=migrate(server);args.report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({k:v for k,v in result.items() if k!='changedByLibrary'},ensure_ascii=False))
