"""Build a separate, auditable pre-DLC deep-trio library from a source directory."""
from pathlib import Path
import argparse,collections,hashlib,json,sys,datetime
from legacy_parser import parse_legacy_backup
from save_importer import validate_restored_records
from style_classifier import identify_new_record,RULESET_VERSION

def build(source,destination):
 destination.mkdir(parents=True,exist_ok=True)
 data=destination/'data';data.mkdir(exist_ok=True)
 if (data/'reviews.sqlite').exists():raise ValueError('目标库已启用；请使用主窗口增量导入，不覆盖现有库')
 inventory=[];unique={};errors=[];reports=[];matches={};sources=collections.defaultdict(list);variants=collections.defaultdict(dict)
 for path in sorted(source.rglob('*')):
  if not path.is_file() or path.suffix.lower() not in ('.sl2','.bak'):continue
  raw=path.read_bytes();sha=hashlib.sha256(raw).hexdigest();inventory.append({'path':str(path),'sha256':sha,'bytes':len(raw)})
  if sha in unique:unique[sha].append(str(path));continue
  unique[sha]=[str(path)]
  try:
   rows,report=parse_legacy_backup(raw);validate_restored_records(rows)
   report['source']=str(path);reports.append(report)
   grouped=collections.defaultdict(list)
   for r in rows:grouped[r['matchId']].append(r)
   for key,people in grouped.items():
    people.sort(key=lambda r:r['seat'])
    sources[key].append({'sha256':sha,'summarySlot':people[0]['legacyFormat']['summarySlot'],'resultSlot':people[0]['legacyFormat']['resultSlot']})
    equipment=[{k:r[k] for k in ('name','role','rosterId','weapons','relics','talismans')} for r in people]
    signature=hashlib.sha256(json.dumps(equipment,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    variants[key][signature]={'sourceSha256':sha,'players':people}
    score=sum(sum(not w['empty'] for w in r['weapons'])+sum(len(w['positive']) for w in r['weapons']) for r in people)
    if key not in matches or score>matches[key][0]:matches[key]=(score,people)
  except Exception as e:errors.append({'path':str(path),'sha256':sha,'reason':str(e)})
  if len(unique)%20==0:print(json.dumps({'uniqueSaves':len(unique),'matches':len(matches),'errors':len(errors)}),flush=True)
 records=[]
 for key,(_,people) in matches.items():
  for r in people:
   r['variantStatus']='存在不同存档配装版本' if len(variants[key])>1 else '无'
   identify_new_record(r);records.append(r)
 records.sort(key=lambda r:(r['date'],-r['seat']),reverse=True)
 counts=collections.Counter()
 for report in reports:
  counts.update({k:v for k,v in report.items() if isinstance(v,int) and k not in ('summaryLayout','summaryStride')})
 summary={'createdAt':datetime.datetime.now().isoformat(timespec='seconds'),'sourceRoot':str(source),'scope':'仅DLC前结果版本8、深夜三人、完整遗物；普通/单人/双人不纳入',
  'sourceFiles':len(inventory),'uniqueSaves':len(unique),'duplicateFiles':len(inventory)-len(unique),'parsedSaves':len(reports),'failedSaves':len(errors),
  'matches':len(matches),'people':len(records),'dates':[min((r['date'] for r in records),default=None),max((r['date'] for r in records),default=None)],
  'layoutCounts':dict(collections.Counter(r['summaryStride'] for r in reports)),'rawCounters':dict(counts),'variantMatches':sum(len(v)>1 for v in variants.values()),
  'classificationVersion':RULESET_VERSION,'recognizedPeople':sum(bool(r['baseTags']) for r in records),'fileErrors':errors}
 def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf8')
 write(data/'records.json',records);write(destination/'build-report.json',summary);write(destination/'source-inventory.json',{'files':inventory,'unique':unique})
 write(destination/'parse-audit.json',reports);write(destination/'match-sources.json',dict(sources))
 write(destination/'loadout-variants.json',{key:list(v.values()) for key,v in variants.items() if len(v)>1})
 print(json.dumps(summary,ensure_ascii=False),flush=True)
 return summary

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,required=True);parser.add_argument('--destination',type=Path,required=True);args=parser.parse_args()
 build(args.source,args.destination)
