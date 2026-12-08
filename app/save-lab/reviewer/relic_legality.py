"""Auditable relic checks, including fixed official ID/effect consistency."""
from pathlib import Path
import collections,itertools,json,unicodedata,functools

ROOT=Path(__file__).resolve().parents[2];DATA=ROOT/'relic-lab/data'
from runtime_parameters import load as load_runtime,table as runtime_table,histories as runtime_histories
RUNTIME=load_runtime(DATA)
VERSION='relic-legality-2026-12-07-v9-visible-internal'
def current_version():
 from rule_store import version
 signature=version('internal')
 return VERSION+(':'+signature if signature else '')

def load(name):
 if RUNTIME:
  if name=='manifest':return RUNTIME['manifest']
  if name in RUNTIME['current']:return runtime_table(RUNTIME,name)
 return json.loads((DATA/(name+'.json')).read_text(encoding='utf-8-sig'))
PARAMS={r['ID']:r for r in load('AttachEffectParam')}
ANTIQUES={r['ID']:r for r in load('EquipParamAntique') if r['ID']<3_000_000}
POOLS=collections.defaultdict(list)
for row in load('AttachEffectTableParam'):POOLS[row['ID']].append(row)
TEXT=json.loads((ROOT/'save-lab/game-text-zhcn.json').read_text(encoding='utf8'))
for key in list(TEXT):
 if key.endswith('_dlc01.fmg'):TEXT.setdefault(key.replace('_dlc01',''),{}).update(TEXT[key])
MANIFEST=load('manifest')
def effect_name(eid):
 row=PARAMS.get(eid,{})
 return TEXT.get('AttachEffectName.fmg',{}).get(str(row.get('attachTextId',eid)),f'效果ID {eid}').strip().replace('\n',' ')
@functools.lru_cache(maxsize=None)
def active(pool,legacy=False):
 return {r['attachEffectId'] for r in POOLS[pool] if r['attachEffectId']>0 and (legacy or r['chanceWeight']>0 or r['chanceWeight_dlc']>0)}
def slots(a,negative=False):return [a['attachEffectTableId_'+('curse' if negative else '')+str(i)] for i in (1,2,3) if a['attachEffectTableId_'+('curse' if negative else '')+str(i)]!=-1]
def fixed(a):
 pools=slots(a)+slots(a,True)
 return bool(pools) and all(len(active(p))==1 for p in pools)

def official_catalog():
 if RUNTIME:return {int(key):value for key,value in RUNTIME['official'].items()}
 catalog={aid:{'id':aid,'name':TEXT.get('AntiqueName.fmg',{}).get(str(aid),f'遗物ID {aid}'),'color':a['relicColor'],
  'deep':bool(a['isDeepRelic']),'positive':[effect_name(next(iter(active(p)))) for p in slots(a)],
  'negative':[effect_name(next(iter(active(p)))) for p in slots(a,True)],'sources':[]} for aid,a in ANTIQUES.items() if not a['disableParam_NT'] and fixed(a)}
 tables=collections.defaultdict(list)
 for row in load('ItemTableParam'):
  if row['chanceWeight']>0:tables[row['ID']].append(row)
 @functools.lru_cache(maxsize=None)
 def resolve(tid,seen=()):
  if tid in seen or len(seen)>16:return set()
  out=set()
  for r in tables[tid]:
   if r['itemCategory']==5 and r['itemId'] in catalog:out.add(r['itemId'])
   elif r['itemCategory']==7:out.update(resolve(r['itemId'],seen+(tid,)))
  return out
 for row in load('ShopLineupParam'):
  if row['equipType']!=4 or row['equipId'] not in catalog or row['disableParam_NT']:continue
  catalog[row['equipId']]['sources'].append({'kind':'收藏家看板' if row['costType']==5 else '小壶商人','table':'ShopLineupParam','row':row['ID'],'price':row['value'],'currency':row['costType']})
 for name in ['ItemLotParam_map','ItemLotParam_enemy']:
  for row in load(name):
   for i in range(1,9):
    if row[f'lotItemBasePoint{i:02}']<=0:continue
    category=row[f'lotItemCategory{i:02}'];iid=row[f'lotItemId{i:02}']
    ids={iid} if category==5 and iid in catalog else resolve(iid) if category==7 else set()
    for aid in ids:catalog[aid]['sources'].append({'kind':'支线/事件奖励' if name=='ItemLotParam_map' else '敌人奖励','table':name,'row':row['ID'],'slot':i,'viaItemTable':iid if category==7 else None,'flag':row.get('getItemFlagId',0)})
 for aid in resolve(46000):catalog[aid]['sources'].append({'kind':'夜王首胜奖励','table':'ItemTableParam','row':46000})
 for item in catalog.values():
  a=ANTIQUES[item['id']]
  item['positiveEffectIds']=[next(iter(active(p))) for p in slots(a)]
  item['negativeEffectIds']=[next(iter(active(p))) for p in slots(a,True)]
  if not item['sources']:item['sources'].append({'kind':'固定官方参数（具体获取事件待定位）','table':'EquipParamAntique','row':item['id']})
 return catalog

OFFICIAL=official_catalog()
def clean(values):return [v for v in values if v not in (0,0xffffffff,-1)]

def positive_order_violation(positive,params=None):
 params=PARAMS if params is None else params
 pos=clean(positive)
 if len(pos)<2 or any(e not in params for e in pos):return None
 expected=sorted(pos,key=lambda e:(params[e]['overrideEffectId'],e))
 if pos==expected:return None
 describe=lambda ids:' → '.join(f'{effect_name(e)} [{e}]' for e in ids)
 return {'code':'positive_order','message':'正面词条顺序异常；实际：'+describe(pos)+'；应为：'+describe(expected),
  'effectIds':pos,'actualEffectIds':pos,'expectedEffectIds':expected,
  'sortKeys':[{'id':e,'overrideEffectId':params[e]['overrideEffectId']} for e in pos]}

def finalize_relic(result,context=None):
 violation=positive_order_violation(result.get('positiveIds',[]),context.params if context else None)
 if violation:
  result['violations'].append(violation);result['status']='illegal'
 return enrich_relic_evidence(result,context)

def enrich_relic_evidence(item,context=None):
 """Explain aggregate failures without inventing an ID for a missing effect."""
 template=(context.antiques if context else ANTIQUES).get(item.get('itemId'))
 if not template:return item
 pos=clean(item.get('positiveIds',[]));neg=clean(item.get('negativeIds',[]))
 context={'templateId':template['ID'],'positivePoolIds':slots(template),'negativePoolIds':slots(template,True),
  'requiredPositiveCount':len(slots(template)),'actualPositiveCount':len(pos),
  'requiredNegativeCount':len(slots(template,True)),'actualNegativeCount':len(neg),
  'actualPositiveEffects':[{'id':eid,'name':effect_name(eid)} for eid in pos],
  'actualNegativeEffects':[{'id':eid,'name':effect_name(eid)} for eid in neg]}
 for v in item.get('violations',[]):
  v['context']=context
  code=v['code'];v.setdefault('effectIdLabel','涉及效果ID')
  if code in ('positive_count','invalid_positive_combination'):
   v['effectIds']=list(pos);v['effectIdLabel']='参与校验的正面效果ID'
  elif code in ('excess_negative','invalid_negative_combination'):
   v['effectIds']=list(neg);v['effectIdLabel']='参与校验的负面效果ID'
  elif code=='missing_negative':
   v['effectIds']=list(neg);v['effectIdLabel']='已存在的负面效果ID（缺失部分没有固定ID）'
 item['evidenceVersion']=2
 return item

def format_violation(v):
 ids=v.get('effectIds',[]);label=v.get('effectIdLabel','涉及效果ID')
 detail=label+'='+', '.join(map(str,ids)) if ids else '无现有效果ID（本项检查槽位缺失或数量，不指向某个固定效果）'
 context=v.get('context')
 if context:
  detail+='；保存模板ID='+str(context['templateId'])+'；正面生成池='+str(context['positivePoolIds'])+'；负面生成池='+str(context['negativePoolIds'])
 return v['message']+'　'+detail
def can_assign(effects,pools,legacy=False,context=None):
 available=context.active if context else active
 return len(effects)==len(pools) and any(all(e in available(pool,legacy) for e,pool in zip(order,pools)) for order in itertools.permutations(effects))

@functools.lru_cache(maxsize=32)
def paired_curse_domains(context=None):
 """Effects requiring a paired curse, derived within one complete ruleset.
 The creator sorts both saved arrays with the same permutation (RVA
 e6c980/e6ca60). Template positive i and curse i are drawn as a pair.
 Effects seen with both requirements remain undecidable, never guessed.
 """
 antiques=context.antiques if context else ANTIQUES
 available=context.active if context else active
 required=set();plain=set()
 for aid,template in antiques.items():
  if not 2000000<=aid<3000000 or not template.get('isDeepRelic') or template.get('disableParam_NT'):continue
  for i in (1,2,3):
   pool=template['attachEffectTableId_'+str(i)]
   if pool==-1:continue
   (required if template['attachEffectTableId_curse'+str(i)]!=-1 else plain).update(available(pool))
 return frozenset(required-plain),frozenset(plain-required)

def paired_curse_violations(positive,negative,context=None):
 params=context.params if context else PARAMS
 required,plain=paired_curse_domains(context);empty=(0,-1,0xffffffff);result=[]
 for i,(pos,neg) in enumerate(zip(positive,negative),1):
  if pos not in empty and (pos not in params or params[pos]['isDebuff']):continue
  if neg not in empty and neg not in params:continue  # Unknown internal IDs have a separate check.
  present=neg not in empty and bool(params[neg]['isDebuff'])
  if pos in required and not present:
   suffix='，对应负面槽为空' if neg in empty else '，对应负面槽保存的是正面效果'
   result.append({'code':'missing_paired_negative','message':f'第{i}条正面“{effect_name(pos)}”必须附带负面'+suffix,'effectIds':[pos]+([neg] if neg not in empty else []),'positiveSlot':i,'negativeSlot':i})
  elif (pos in plain or pos in empty) and present:
   name=f'第{i}条正面“{effect_name(pos)}”不应附带负面' if pos not in empty else f'第{i}个正面槽为空'
   result.append({'code':'unexpected_paired_negative','message':name+f'，对应负面槽却有“{effect_name(neg)}”','effectIds':([pos] if pos not in empty else [])+[neg],'positiveSlot':i,'negativeSlot':i})
 return result

def _inspect_relic_current(relic,legacy=False,context=None):
 params=context.params if context else PARAMS
 antiques=context.antiques if context else ANTIQUES
 officials=context.official if context else OFFICIAL
 available=context.active if context else active
 result={'slot':relic['slot'],'status':'unverifiable','violations':[]}
 if relic.get('empty'):result['status']='empty';return result
 if relic.get('unavailable'):return result
 aid=relic.get('itemId');positive=relic.get('positiveEffectIds');negative=relic.get('negativeEffectIds')
 if aid is None or not isinstance(positive,list) or not isinstance(negative,list) or len(positive)!=3 or len(negative)!=3:return result
 result.update(itemId=aid,name=TEXT.get('AntiqueName.fmg',{}).get(str(aid),f'遗物ID {aid}'),positiveIds=positive,negativeIds=negative)
 if aid in officials:
  official=officials[aid];problems=[]
  for side,label in [('positive','正面'),('negative','负面')]:
   actual=clean(positive if side=='positive' else negative);expected=official[side+'EffectIds']
   if collections.Counter(actual)!=collections.Counter(expected):
    missing=list((collections.Counter(expected)-collections.Counter(actual)).elements())
    extra=list((collections.Counter(actual)-collections.Counter(expected)).elements())
    describe=lambda ids:'；'.join(f'{effect_name(e)}（{e}）' for e in ids) or '无'
    problems.append({'code':'official_'+side+'_mismatch',
     'message':f'官方遗物编号{aid}的固定{label}词条不符：缺少[{describe(missing)}]；多出或被替换为[{describe(extra)}]',
     'effectIds':list(dict.fromkeys(missing+extra)),
     'expectedEffectIds':expected,'actualEffectIds':actual})
  result.update(status='illegal' if problems else 'official',official=official,violations=problems)
  return finalize_relic(result,context)
 template=antiques.get(aid)
 if not template:return result
 pos=clean(positive);neg=clean(negative);problems=[]
 def issue(code,message,ids=()):problems.append({'code':code,'message':message,'effectIds':list(ids)})
 misplaced=[e for e in neg if e in params and not params[e]['isDebuff']]
 if misplaced:issue('positive_in_negative','正面效果出现在原始负面槽：'+'；'.join(effect_name(e) for e in misplaced),misplaced)
 wrong_positive=[e for e in pos if e in params and params[e]['isDebuff']]
 if wrong_positive:issue('negative_in_positive','负面效果出现在原始正面槽',wrong_positive)
 expected_pos=slots(template);expected_neg=slots(template,True)
 if template.get('isDeepRelic'):problems.extend(paired_curse_violations(positive,negative,context))
 if len(pos)!=len(expected_pos):issue('positive_count',f'模板应有{len(expected_pos)}条正面效果，实际{len(pos)}条')
 allowed=set().union(*(available(p,legacy) for p in expected_pos)) if expected_pos else set()
 disallowed=[e for e in pos if e not in allowed]
 if disallowed:issue('unrollable_positive','正面效果不在该遗物模板的任何正面池：'+'；'.join(effect_name(e) for e in disallowed),disallowed)
 elif len(pos)==len(expected_pos) and not can_assign(pos,expected_pos,legacy,context):issue('invalid_positive_combination','正面效果无法分配到模板的正面槽池')
 if len(neg)<len(expected_neg):issue('missing_negative',f'模板要求{len(expected_neg)}条负面效果，原始负面槽只有{len(neg)}条')
 if len(neg)>len(expected_neg):issue('excess_negative',f'模板仅有{len(expected_neg)}个负面槽，实际存在{len(neg)}条效果')
 allowed_neg=set().union(*(available(p,legacy) for p in expected_neg)) if expected_neg else set()
 wrong_neg=[e for e in neg if e not in allowed_neg]
 if wrong_neg:issue('unrollable_negative','原始负面槽包含该模板负面池不能生成的效果：'+'；'.join(effect_name(e) for e in wrong_neg),wrong_neg)
 elif len(neg)==len(expected_neg) and not can_assign(neg,expected_neg,legacy,context):issue('invalid_negative_combination','负面效果无法分配到模板的负面槽池')
 # The local executable confirms duplicate IDs and nonnegative compatibilityId
 # are filtered. Do not use the unverified exclusivityId field as an extra rule.
 effects=pos+neg;duplicates=[e for e,n in collections.Counter(effects).items() if n>1]
 if duplicates:issue('duplicate_effect','同一遗物重复出现相同效果ID',duplicates)
 families=collections.defaultdict(list)
 for eid in effects:
  group=params.get(eid,{}).get('compatibilityId',-1)
  if group>=0:families[group].append(eid)
 for group,eids in families.items():
  if len(eids)>1:issue('mutually_exclusive',f'同一遗物出现多个互斥效果（compatibilityId={group}）：'+'；'.join(effect_name(e) for e in eids),eids)
 result.update(status='illegal' if problems else 'legal',violations=problems)
 return finalize_relic(result,context)

HISTORICAL_VERSIONS={'10110019','10120000','10130000','10140000','10150000','10160021','10170000',
 '10200000','10210000','10220000','10230000','10240000','10310025','10320000','10330029','10340000','10350000'}

class HistoricalRules:
 def __init__(self,data):
  self.version=data['binderVersion'];self.sha256=data['sha256'];tables=data['tables']
  self.params={q['ID']:q for q in tables['AttachEffectParam']}
  self.antiques={q['ID']:q for q in tables['EquipParamAntique'] if q['ID']<3_000_000}
  self.pools=collections.defaultdict(set)
  for q in tables['AttachEffectTableParam']:
   if q['attachEffectId']>0 and (q['chanceWeight']>0 or q.get('chanceWeight_dlc',0)>0):self.pools[q['ID']].add(q['attachEffectId'])
  self.official={}
  for aid,a in self.antiques.items():
   pools=slots(a)+slots(a,True)
   if not a.get('disableParam_NT') and pools and all(len(self.active(p))==1 for p in pools):
    self.official[aid]={'name':TEXT.get('AntiqueName.fmg',{}).get(str(aid),f'遗物ID {aid}'),
     'sources':[{'kind':'历史版本固定官方参数','table':'EquipParamAntique','row':aid}],
     **OFFICIAL.get(aid,{}),'id':aid,
     'positiveEffectIds':[next(iter(self.active(p))) for p in slots(a)],
     'negativeEffectIds':[next(iter(self.active(p))) for p in slots(a,True)]}
 def active(self,pool,legacy=False):return self.pools[pool]

@functools.lru_cache(maxsize=1)
def historical_rules():
 contexts=[];errors=[]
 if RUNTIME:
  contexts=[HistoricalRules(item) for item in runtime_histories(RUNTIME)]
  return contexts,HISTORICAL_VERSIONS<={q.version for q in contexts}
 for path in sorted((DATA/'historical-legality').glob('*.json')):
  try:contexts.append(HistoricalRules(json.loads(path.read_text(encoding='utf-8-sig'))))
  except (OSError,ValueError,KeyError,TypeError) as exc:errors.append(path.name+': '+str(exc))
 complete=not errors and HISTORICAL_VERSIONS<={q.version for q in contexts}
 return contexts,complete

@functools.lru_cache(maxsize=32768)
def _historical_evaluation(aid,positive,negative):
 contexts,complete=historical_rules();checks=[]
 unknown=any(e not in PARAMS and not any(e in c.params for c in contexts) for e in clean(positive+negative))
 stone={'slot':0,'itemId':aid,'positiveEffectIds':list(positive),'negativeEffectIds':list(negative)}
 for context in contexts:
  if aid not in context.antiques:continue  # This template did not yet exist.
  if any(e not in context.params for e in clean(positive+negative)):
   checks.append({'version':context.version,'status':'illegal','codes':['effect_not_present_in_this_version']});continue
  result=_inspect_relic_current(stone,False,context)
  checks.append({'version':context.version,'status':result['status'],'codes':[v['code'] for v in result['violations']]})
  if result['status'] in ('legal','official'):
   return result,{'acceptedVersion':context.version,'parameterSha256':context.sha256,'checks':checks},True
 return None,{'acceptedVersion':None,'checks':checks,'coverageComplete':complete},complete and not unknown and bool(checks)

def _inspect_relic_with_history(relic,legacy=False):
 # A legacy save flag is not a licence to enable every zero-weight row.
 # Test each real ruleset as a whole, including the item's saved template ID.
 current=_inspect_relic_current(relic,False)
 if current['status'] in ('legal','official','empty') or relic.get('unavailable'):return current
 positive=relic.get('positiveEffectIds');negative=relic.get('negativeEffectIds');aid=relic.get('itemId')
 if aid is None or not isinstance(positive,list) or not isinstance(negative,list) or len(positive)!=3 or len(negative)!=3:return current
 if any(type(e) is not int for e in positive+negative):return {'slot':relic['slot'],'status':'unverifiable','violations':[]}
 accepted,evidence,conclusive=_historical_evaluation(aid,tuple(positive),tuple(negative))
 if accepted is not None:
  # Deep-copy cached evidence before adding the actual stone's slot.
  result=json.loads(json.dumps(accepted));result['slot']=relic['slot'];result['historicalCompatibility']=json.loads(json.dumps(evidence))
  return result
 current['historicalCompatibility']=json.loads(json.dumps(evidence))
 if not conclusive and evidence.get('coverageComplete'):
  contexts,_=historical_rules()
  unknown=[e for e in clean(positive+negative) if e not in PARAMS and not any(e in c.params for c in contexts)]
  if unknown:
   current['violations'].append({'code':'unknown_effect','message':'原始槽位保存无定义效果ID：'+','.join(map(str,sorted(set(unknown)))), 'effectIds':sorted(set(unknown))})
   current['status']='illegal';return enrich_relic_evidence(current)
  if not evidence.get('checks'):
   current['violations'].append({'code':'unknown_template','message':'保存的遗物模板ID在全部已核实版本中均不存在','effectIds':[]})
   current['status']='illegal';return current
 if not conclusive:
  current['unverifiedViolations']=current['violations'];current['violations']=[];current['status']='unverifiable'
  current['unverifiedReason']='历史参数覆盖不完整、模板/效果未知，暂不据此判非法CE'
 return current

@functools.lru_cache(maxsize=256)
def _visible_negative_layouts(context,deep,color):
 # Group actual templates by their positive domains, retaining the least
 # restrictive negative count. Each candidate is from one complete version.
 layouts={}
 for aid,a in context.antiques.items():
  if a.get('disableParam_NT') or bool(a.get('isDeepRelic'))!=deep or color is not None and a.get('relicColor')!=color:continue
  pools=tuple(slots(a));count=len(slots(a,True))
  if pools not in layouts or count<layouts[pools][0]:layouts[pools]=(count,aid)
 return tuple((tuple(context.active(p) for p in pools),count,aid) for pools,(count,aid) in layouts.items())

@functools.lru_cache(maxsize=32768)
def visible_negative_requirement(positive,deep,color=None):
 """Minimum curses demanded by the visible positive combination, independent
 of the saved template. This only classifies visibility, never legalizes it.
 """
 contexts,complete=historical_rules()
 if not complete or not positive:return None
 best=None
 for context in reversed(contexts):
  if any(e not in context.params or context.params[e]['isDebuff'] for e in positive):continue
  groups=[context.params[e].get('compatibilityId',-1) for e in positive]
  if len(set(positive))!=len(positive) or any(g>=0 and groups.count(g)>1 for g in groups):continue
  for domains,count,aid in _visible_negative_layouts(context,deep,color):
   if len(domains)!=len(positive) or best is not None and count>=best['minimumNegativeCount']:continue
   if any(all(e in domain for e,domain in zip(order,domains)) for order in itertools.permutations(positive)):
    best={'minimumNegativeCount':count,'exampleTemplateId':aid,'version':context.version}
    if count==0:return best
 return best

VISIBLE_CODES={'positive_count','mutually_exclusive','positive_order','visible_missing_negative',
 'positive_in_negative','negative_in_positive','visible_positive_count','visible_negative_count','ordinary_negative','missing_paired_negative','unexpected_paired_negative'}

def inspect_relic(relic,legacy=False):
 result=_inspect_relic_with_history(relic,legacy)
 if result['status']=='illegal':
  ids=clean(result.get('positiveIds',[])+result.get('negativeIds',[]))
  known=[e for e in ids if e in PARAMS]
  positives=[e for e in known if not PARAMS[e]['isDebuff']]
  negatives=[e for e in known if PARAMS[e]['isDebuff']]
  def extra(code,message,effects):
   result['violations'].append({'code':code,'message':message,'effectIds':effects})
  if len(positives)>3:extra('visible_positive_count',f'同一颗遗物可识别的正面词条共有{len(positives)}条，超过3条',positives)
  if len(negatives)>3:extra('visible_negative_count',f'同一颗遗物可识别的负面词条共有{len(negatives)}条，超过3条',negatives)
  template=ANTIQUES.get(result.get('itemId'))
  if template and len(known)==len(ids) and len(positives)!=len(slots(template)) and len(positives)<=3:
   extra('visible_positive_count',f'遗物实际可识别正面词条为{len(positives)}条，与品质应有的{len(slots(template))}条不符',positives)
  if template and not template.get('isDeepRelic') and negatives:
   extra('ordinary_negative','普通遗物出现负面效果：'+'；'.join(effect_name(e) for e in negatives),negatives)
  negative_proof=None
  if template and positives and all(e in PARAMS and not PARAMS[e]['isDebuff'] for e in clean(result.get('positiveIds',[]))):
   negative_proof=visible_negative_requirement(tuple(sorted(positives)),bool(template.get('isDeepRelic')),template.get('relicColor'))
  if negative_proof is not None:
   # A named but undefined curse can still look like a negative affix. Do not
   # pretend its internal invalid ID is a visually missing line (e.g. 6850300).
   displayed_negatives=[e for e in ids if e in PARAMS and PARAMS[e]['isDebuff'] or e not in PARAMS and TEXT.get('AttachEffectName.fmg',{}).get(str(e),'').strip()]
   actual=len(displayed_negatives);minimum=negative_proof['minimumNegativeCount']
   result['visibleNegativeRequirement']={**negative_proof,'actualVisibleNegativeCount':actual}
   missing=next((v for v in result['violations'] if v['code']=='missing_negative'),None)
   if actual<minimum:
    message=f'当前正面组合至少需要{minimum}条负面，实际可见负面只有{actual}条'
    if missing:missing.update(message=message,visibleNegativeProof=True)
    else:extra('visible_missing_negative',message,displayed_negatives)
   elif missing:
    missing['message']+=f'；但当前正面组合最低只需{minimum}条，实际可见{actual}条，属于模板内部不匹配，不属于肉眼可见缺负面'
  for v in result['violations']:
   visible=v['code'] in VISIBLE_CODES
   if v['code']=='missing_negative':visible=bool(v.get('visibleNegativeProof'))
   if v['code']=='positive_count' and any(e not in PARAMS for e in ids):visible=False
   if v['code']=='duplicate_effect':visible=bool(v['effectIds']) and all(e in PARAMS for e in v['effectIds'])
   v['ceKind']='非法CE' if visible else '暗改CE'
 from rule_store import load as load_rule_config
 rules=load_rule_config()['internal']
 result['violations']=[v for v in result['violations'] if rules.get(v['code'],{}).get('enabled',True)]
 for v in result['violations']:
  setting=rules.get(v['code'],{})
  category=setting.get('visibleCategory',setting.get('category')) if v.get('ceKind')=='非法CE' else setting.get('category')
  if category in ('illegal','dark'):v['ceKind']='非法CE' if category=='illegal' else '暗改CE'
  v['presentation']={'show':setting.get('show',True),'explanation':setting.get('explanation','{message}'),'title':setting.get('title',v['code'])}
 if result['status']=='illegal' and not result['violations']:result['status']='legal'
 result['visibleIllegalCe']=any(v.get('ceKind')=='非法CE' for v in result['violations'])
 result['darkModifiedCe']=any(v.get('ceKind')=='暗改CE' for v in result['violations'])
 result['ceKinds']=['非法CE'] if result['visibleIllegalCe'] else ['暗改CE'] if result['darkModifiedCe'] else []
 return result

def inspect_record(record):
 items=[inspect_relic(q,bool(record.get('legacyFormat'))) for q in record.get('relics',[])]
 illegal=any(q['status']=='illegal' for q in items)
 visible=any(q['visibleIllegalCe'] for q in items);dark=any(q['darkModifiedCe'] for q in items)
 return {'version':current_version(),'illegalCe':illegal,'visibleIllegalCe':visible,'darkModifiedCe':dark,
  'ceKinds':['非法CE'] if visible else ['暗改CE'] if dark else [],
  'items':items,'parameterSha256':MANIFEST['sha256'],
  'historicalPoolPolicy':'完整历史版本可生成则接受；可见数量、缺负面、互斥、顺序等标非法CE，内部编号和槽池问题标暗改CE；两类均为CE。'}
