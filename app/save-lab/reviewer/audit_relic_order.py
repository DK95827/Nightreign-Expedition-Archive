"""Read-only scan of raw positive effect order; never changes CE judgments."""
import collections,json,sqlite3
from pathlib import Path
from relic_legality import ROOT,PARAMS,OFFICIAL,clean,effect_name,MANIFEST,positive_order_violation

def inspect_order(positive):
 violation=positive_order_violation(positive)
 return violation['expectedEffectIds'] if violation else None

def run():
 rows=[];stats={}
 for library,folder in [('current',ROOT/'save-lab/reviewer/data'),('legacy',ROOT/'save-lab/legacy-library/data')]:
  records={r['id']:r for r in json.loads((folder/'records.json').read_text(encoding='utf8'))}
  with sqlite3.connect((folder/'reviews.sqlite').resolve().as_uri()+'?mode=ro',uri=True) as c:
   records.update((r['id'],r) for (payload,) in c.execute('SELECT payload FROM additional_records') for r in [json.loads(payload)])
   reviews={rid:status for rid,status in c.execute('SELECT id,ce_status FROM reviews')}
   audits={rid:json.loads(payload) for rid,payload in c.execute('SELECT id,payload FROM relic_audits')}
   counts=collections.Counter()
   for rid,payload in c.execute('SELECT id,payload FROM relic_raw_details'):
    record=records.get(rid,{})
    for q in json.loads(payload):
     pos=q.get('positiveEffectIds',[]);filled=clean(pos)
     if len(filled)<2:continue
     if any(e not in PARAMS for e in filled):counts['unknownEffects']+=1;continue
     counts['checked']+=1;expected=inspect_order(pos)
     if expected is None:counts['ordered']+=1;continue
     counts['different']+=1
     rows.append({'library':library,'id':rid,'name':record.get('name'),'role':record.get('role'),'date':record.get('date'),
      'slot':q['slot'],'itemId':q.get('itemId'),'officialId':q.get('itemId') in OFFICIAL,
      'ceStatus':reviews.get(rid,'unknown'),'alreadyIllegalCe':bool(audits.get(rid,{}).get('illegalCe')),
      'actual':filled,'expected':expected,'sortKeys':[{'id':e,'sortId':PARAMS[e]['overrideEffectId'],'name':effect_name(e)} for e in filled]})
   ownrows=[r for r in rows if r['library']==library]
   counts['affectedRecords']=len({r['id'] for r in ownrows})
   counts['recordsNotPreviouslyIllegal']=len({r['id'] for r in ownrows if not r['alreadyIllegalCe']})
   stats[library]=dict(counts)
 out=ROOT/'outputs/relic-order-audit-20261128';out.mkdir(exist_ok=True)
 notes=['规则：正面词条按(overrideEffectId, effectId)升序；检查保存的原始正面效果顺序。',
  '静态证据：创建路径0xe6c961调用排序；0xe6bf58/0xe6bf73读取0xe6e390返回的参数0x34字段；相同时0xc59448比较效果ID，0xe6bf86按有符号小于排列。',
  '旧版按当前已导出参数初筛，尚未核实每个旧补丁的排序字段，旧库结果需保留版本差异的可能。',
  '仅输出调查清单，未修改存档、审核记录或CE判断。相同遗物在多场使用会重复计数。']
 result={'parameterSha256':MANIFEST['sha256'],'notes':notes,'stats':stats,'records':rows}
 (out/'正面词条顺序初筛.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
 lines=['正面词条顺序异常排查']+notes+['',json.dumps(stats,ensure_ascii=False),'']
 for r in rows:
  lines+=[f"{r['library']} {r['id']}　{r['date']}　{r['name']}　{r['role']}　遗物{r['slot']}　编号{r['itemId']}",
   f"当前CE判断：{r['ceStatus']}；此前非法CE：{'是' if r['alreadyIllegalCe'] else '否'}",
   '实际：'+' → '.join(f'{effect_name(e)} [{e}]' for e in r['actual']),
   '应为：'+' → '.join(f'{effect_name(e)} [{e}]' for e in r['expected']),'']
 (out/'正面词条顺序异常清单.txt').write_text('\n'.join(lines),encoding='utf8')
 print(json.dumps(stats,ensure_ascii=False,indent=2))
 print('异常记录CE分布：'+str(dict(collections.Counter((r['library'],r['ceStatus']) for r in { (q['library'],q['id']):q for q in rows}.values()))))
 return result

if __name__=='__main__':run()
