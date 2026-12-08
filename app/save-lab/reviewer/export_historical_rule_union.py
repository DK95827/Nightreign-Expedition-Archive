"""Read-only union of verified historical relic parameter rules and retired rows."""
from pathlib import Path
import collections,json,hashlib
import relic_legality as r
OUT=r.ROOT/'outputs/historical-relic-rule-union-20261201'
def version(v):
 n=int(v);return f'{n//10000000}.{n//100000%100:02d}.{n//10000%10}'
def build(d):
 templates={q['ID']:q for q in d['tables']['EquipParamAntique'] if q['ID']<3000000}
 pools=collections.defaultdict(set);weights={}
 for q in d['tables']['AttachEffectTableParam']:
  key=(q['ID'],q['attachEffectId']);weights[key]={k:q.get(k,0) for k in ('chanceWeight','chanceWeight_dlc')}
  if q['attachEffectId']>0 and any(v>0 for v in weights[key].values()):pools[q['ID']].add(q['attachEffectId'])
 refs=collections.defaultdict(list)
 for aid,t in templates.items():
  if not t.get('disableParam_NT'):
   for pid in r.slots(t)+r.slots(t,True):refs[pid].append(aid)
 return templates,pools,refs,weights

def run():
 OUT.mkdir(exist_ok=True)
 docs=[json.loads(p.read_text(encoding='utf-8-sig')) for p in sorted((r.DATA/'historical-legality').glob('*.json'))]
 assert r.HISTORICAL_VERSIONS<={d['binderVersion'] for d in docs}
 sources=[];models={}
 for d in docs:
  actual=hashlib.sha256(Path(d['source']).read_bytes()).hexdigest().upper();assert actual==d['sha256'].upper()
  v=d['binderVersion'];sources.append({'version':v,'name':version(v),'source':d['source'],'sha256':actual});models[v]=build(d)
 current='10350000';ca,cp,cr,cw=models[current]
 union=collections.defaultdict(lambda:collections.defaultdict(list));variants=collections.defaultdict(lambda:collections.defaultdict(list));oldonly=collections.defaultdict(list)
 fields=[f'attachEffectTableId_{i}' for i in (1,2,3)]+[f'attachEffectTableId_curse{i}' for i in (1,2,3)]
 for v,(a,p,refs,weights) in models.items():
  for pid,effects in p.items():
   for eid in effects:
    if refs[pid]:union[pid][eid].append(v)
    if eid not in cp[pid]:oldonly[(pid,eid)].append({'version':v,'templateIds':sorted(set(refs[pid])),'weight':weights[(pid,eid)]})
  for aid,t in a.items():
   if t.get('disableParam_NT'):continue
   layout=tuple(t.get(f,-1) for f in fields)
   if any(x!=-1 for x in layout):variants[aid][layout].append(v)
 removed=[];unused=[]
 for (pid,eid),versions in sorted(oldonly.items()):
  historical=[q for q in versions if q['templateIds']]
  now_pools=sorted(p for p in cp if eid in cp[p] and cr[p])
  item={'oldPool':pid,'effectId':eid,'effect':r.effect_name(eid),'historical':versions,'currentWeight':cw.get((pid,eid)),'currentTemplatePools':now_pools}
  (removed if historical else unused).append(item)
 retired=[q for q in removed if not q['currentTemplatePools']];moved=[q for q in removed if q['currentTemplatePools']]
 changes=[]
 for aid,layouts in sorted(variants.items()):
  if aid not in ca:continue
  current_layout=tuple(ca[aid].get(f,-1) for f in fields)
  old=[{'positivePools':list(k[:3]),'negativePools':list(k[3:]),'versions':vs} for k,vs in layouts.items() if k!=current_layout]
  if old:
   cover=True
   for entry in old:
    for v in entry['versions']:
     _,p,_,_=models[v]
     old_pos=[p[q] for q in entry['positivePools'] if q!=-1];new_pos=[cp[q] for q in current_layout[:3] if q!=-1]
     # Same ordered slots with superset domains suffice to preserve all old assignments.
     if len(old_pos)!=len(new_pos) or not all(x<=y for x,y in zip(old_pos,new_pos)):cover=False
   changes.append({'templateId':aid,'name':r.TEXT.get('AntiqueName.fmg',{}).get(str(aid),str(aid)),
     'currentPositivePools':list(current_layout[:3]),'currentNegativePools':list(current_layout[3:]),'oldVariants':old,'oldPositiveDomainsCoveredSlotBySlot':cover})
 result={'currentVersion':current,'sources':sources,'policy':'整颗遗物的合法集合取各版本的并集；完整组合必须在同一版本成立，不能独立合并槽池、负面要求和互斥后拼接。',
  'summary':{'verifiedVersions':len(docs),'removedReachablePoolEffectPairs':len(removed),'retiredEffectIds':len({q['effectId'] for q in retired}),'movedPoolEffectPairs':len(moved),'unreferencedTableRows':len(unused),'changedTemplateIds':len(changes)},
  'retiredEffects':retired,'movedEffects':moved,'changedTemplates':changes,'unreferencedRemovedRows':unused,
  'poolUnion':[{'poolId':pid,'effects':[{'effectId':eid,'name':r.effect_name(eid),'availableIn':vs} for eid,vs in sorted(es.items())]} for pid,es in sorted(union.items())],
  'templateUnion':[{'templateId':aid,'name':r.TEXT.get('AntiqueName.fmg',{}).get(str(aid),str(aid)),
    'variants':[{'positivePools':list(k[:3]),'negativePools':list(k[3:]),'availableIn':vs} for k,vs in layouts.items()]} for aid,layouts in sorted(variants.items())]}
 (OUT/'历史与现版遗物规则并集.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
 lines=['历史与现版遗物抽取规则并集及差异','现版：1.03.5；来源：本地17份真实regulation.bin，均核对SHA256。',result['policy'],'','一、历史模板支持、现版所有可用遗物模板池均已无非零权重的效果']
 for q in retired:
  vs=sorted({version(v['version']) for v in q['historical'] if v['templateIds']});weights=sorted({str(v['weight']['chanceWeight']) for v in q['historical'] if v['templateIds']})
  lines.append(f"{q['effectId']}　{q['effect']}　历史：{'、'.join(vs)}；旧池{q['oldPool']}，历史权重{'/'.join(weights)}；现版该池权重{q['currentWeight']}")
 lines+=['','二、词条现版仍可出，但原槽池不再允许']
 for q in moved:lines.append(f"{q['effectId']}　{q['effect']}　旧池{q['oldPool']} → 现版池{'/'.join(map(str,q['currentTemplatePools']))}；历史1.02.0/1.02.1仍接受原池规则。")
 lines+=['','三、遗物模板槽池改动']
 for q in changes:
  lines.append(f"{q['templateId']}　{q['name']}；现版正面池{q['currentPositivePools']}；旧正面可选集合是否逐槽被现版覆盖：{q['oldPositiveDomainsCoveredSlotBySlot']}")
  for old in q['oldVariants']:lines.append('  历史 '+','.join(version(v) for v in old['versions'])+'；正面池'+str(old['positivePools'])+'；负面池'+str(old['negativePools']))
  if q['templateId']==2001:
   lines+=['  野兽的暗夜旧固定词条：攻击命中回精＋1、出击战技炎击、火属性攻击力＋1。','  现版固定词条：攻击命中回精＋1、受到攻击时提升攻击力、火属性攻击力＋2。']
 lines+=['','四、仅参数行变动，未发现当时有可用遗物模板直接引用；不能凭这些行声称玩家能抽到']
 for q in unused:lines.append(f"池{q['oldPool']} / 效果{q['effectId']} / {q['effect']}")
 lines+=['','完整并集、全部版本及权重证据见同目录JSON。旧石头可以继续合法持有，现版不能新抽到不等于原石头非法。']
 (OUT/'历史可出现但现版有变化的遗物规则.txt').write_text('\n'.join(lines),encoding='utf-8-sig')
 print(json.dumps(result['summary'],ensure_ascii=False));print('retired',[(q['effectId'],q['effect']) for q in retired]);return result
if __name__=='__main__':run()
