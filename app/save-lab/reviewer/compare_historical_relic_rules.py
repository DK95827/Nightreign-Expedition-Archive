"""Read-only comparison of legacy records against decrypted historical params."""
import collections,json,sqlite3
from pathlib import Path
import relic_legality as rules

def run():
 folder=rules.ROOT/'save-lab/legacy-library/data'
 records=json.loads((folder/'records.json').read_text(encoding='utf8'))
 with sqlite3.connect((folder/'reviews.sqlite').resolve().as_uri()+'?mode=ro',uri=True) as c:
  records += [json.loads(p) for p, in c.execute('SELECT payload FROM additional_records')]
  raw={rid:json.loads(p) for rid,p in c.execute('SELECT id,payload FROM relic_raw_details')}
 for r in records:
  details={q['slot']:q for q in raw.get(r['id'],[])}
  r['relics']=[dict(q,**{k:v for k,v in details.get(q['slot'],{}).items() if k in ('itemId','rawItemId','positiveEffectIds','negativeEffectIds')}) for q in r['relics']]
 target=json.loads((rules.ROOT/'outputs/relic-legality-audit-20261128/本人全部记录遗物合法性检查.json').read_text(encoding='utf8'))
 ids={r['id'] for lib in target['libraries'] for r in lib['illegal']}
 saved={k:getattr(rules,k) for k in ('PARAMS','ANTIQUES','POOLS','OFFICIAL')}
 versions=[]
 try:
  for path in sorted((rules.DATA/'historical-legality').glob('*.json')):
   data=json.loads(path.read_text(encoding='utf-8-sig'));tables=data['tables']
   rules.PARAMS={r['ID']:r for r in tables['AttachEffectParam']}
   rules.ANTIQUES={r['ID']:r for r in tables['EquipParamAntique'] if r['ID']<3_000_000}
   rules.POOLS=collections.defaultdict(list)
   for row in tables['AttachEffectTableParam']:rules.POOLS[row['ID']].append(row)
   rules.active.cache_clear();rules.OFFICIAL=rules.official_catalog()
   checked=[];counts=collections.Counter()
   for r in records:
    # Exact old snapshot: enforce its real nonzero weights, not current-weight leniency.
    items=[rules._inspect_relic_current(q,False) for q in r['relics']]
    violations=[{'slot':q['slot'],**v} for q in items for v in q['violations']]
    counts['records']+=1;counts['illegalRecords']+=bool(violations)
    if r['identity']=='本人':counts['ownRecords']+=1;counts['ownIllegalRecords']+=bool(violations)
    checked.append({'id':r['id'],'identity':r['identity'],'name':r['name'],'role':r['role'],'date':r['date'],
     'targetSeventeen':r['id'] in ids,'violations':violations,'unverifiableSlots':[q['slot'] for q in items if q['status']=='unverifiable']})
   versions.append({'binderVersion':data['binderVersion'],'source':data['source'],'sha256':data['sha256'],
    'counts':dict(counts),'targetRecords':[r for r in checked if r['targetSeventeen']],
    'records':checked,'targetTemplates':[rules.ANTIQUES.get(aid) for aid in (2003212,2001202)]})
 finally:
  for k,v in saved.items():setattr(rules,k,v)
  rules.active.cache_clear()
 out=rules.ROOT/'outputs/historical-relic-comparison-20261128';out.mkdir(exist_ok=True)
 result={'notes':['只读取数据库与历史参数，不改变CE或流派。','1.02.2/1.02.3/1.02.4为DLC前参数；1.03.1为DLC后对照。',
  '历史参数已解密并应用参数定义；逐项检查当时的非零权重、槽位、官方固定效果、重复互斥与排序。'], 'versions':versions}
 (out/'历史版本对照.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
 lines=['DLC前遗物参数对照','']+result['notes']+['']
 for version in versions:
  lines += ['版本 '+version['binderVersion'],'来源 '+version['source'],'SHA256 '+version['sha256'],json.dumps(version['counts'],ensure_ascii=False)]
  for template in version['targetTemplates']:lines.append(json.dumps(template,ensure_ascii=False))
  for r in version['targetRecords']:
   lines.append(f"{r['id']} {r['date']} {r['name']} {r['role']}：{'仍命中异常' if r['violations'] else '未命中异常'}")
   lines += [f"  遗物{v['slot']}：{rules.format_violation(v)}" for v in r['violations']]
  lines.append('')
 (out/'DLC前版本核对结论.txt').write_text('\n'.join(lines),encoding='utf8')
 print(json.dumps([{'version':v['binderVersion'],'counts':v['counts'],'targetStillFlagged':sum(bool(r['violations']) for r in v['targetRecords'])} for v in versions],ensure_ascii=False,indent=2))
 return result

if __name__=='__main__':run()
