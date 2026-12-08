"""Read-only recheck of original illegal audits against complete version-specific rules."""
import json,sqlite3,collections,datetime
from pathlib import Path
import server,relic_legality as rules
OUT=rules.ROOT/'outputs/historical-false-positive-recheck-20261201'
def run():
 server.DB=server.ROOT/'data/reviews.sqlite';server.initialize()
 prior=json.loads((rules.ROOT/'outputs/historical-relic-comparison-20261201/全库历史兼容复核.json').read_text(encoding='utf8'))
 snapshots={q['library']:q['backup'] for q in prior}
 union=json.loads((rules.ROOT/'outputs/historical-relic-rule-union-20261201/历史与现版遗物规则并集.json').read_text(encoding='utf8'))
 retired={q['effectId'] for q in union['retiredEffects']};moved={q['effectId'] for q in union['movedEffects']}
 result={'version':rules.VERSION,'note':'只读复核，不修改人工CE、标签、审核状态或自动审计。','libraries':[]}
 for module in [server,server.legacy_context()]:
  edits=module.edits();uri=Path(snapshots[module.LIBRARY_KIND]).resolve().as_uri()+'?mode=ro'
  with sqlite3.connect(uri,uri=True) as c:original={rid:json.loads(p) for rid,p in c.execute('SELECT id,payload FROM relic_audits')}
  counts=collections.Counter();historical_false=[];uncertain=[];old_illegal_with_affected=[];all_historical_legal=[]
  for row in module.DATA:
   old=original.get(row['id'],{});old_items={q['slot']:q for q in old.get('items',[])}
   current=rules.inspect_record(row);counts['records']+=1;counts['originalIllegalRecords']+=bool(old.get('illegalCe'));counts['currentIllegalRecords']+=current['illegalCe']
   info={k:row[k] for k in ['id','name','role','date','identity']};info['savedCeStatus']=edits.get(row['id'],{}).get('ce_status','unknown')
   for stone,q in zip(row['relics'],current['items']):
    ids=set(stone.get('positiveEffectIds',[]));affected=ids&(retired|moved);previous=old_items.get(q['slot'],{})
    if affected:
     counts['stonesContainingChangedEffects']+=1
     if previous.get('status')=='illegal':old_illegal_with_affected.append({**info,'slot':q['slot'],'effectIds':sorted(affected),'effects':[rules.effect_name(e) for e in sorted(affected)],'currentStatus':q['status'],'remainingViolations':[v['code'] for v in q['violations']]})
    h=q.get('historicalCompatibility',{}).get('acceptedVersion')
    if h:
     detail={**info,'slot':q['slot'],'acceptedVersion':h,'originalStoneStatus':previous.get('status'),'currentStatus':q['status']}
     all_historical_legal.append(detail)
     if previous.get('status')=='illegal':historical_false.append(detail)
   if old.get('illegalCe') and not current['illegalCe']:
    if any(q['status']=='unverifiable' for q in current['items']):
     uncertain.append({**info,'slots':[{'slot':q['slot'],'template':q.get('itemId'),'positiveIds':q.get('positiveIds'),'negativeIds':q.get('negativeIds'),'reason':q.get('unverifiedReason')} for q in current['items'] if q['status']=='unverifiable']})
   counts['historicallyAcceptedStones']=len(all_historical_legal);counts['confirmedHistoricalFalsePositiveStones']=len(historical_false);counts['originalIllegalNowUnverifiableRecords']=len(uncertain)
  result['libraries'].append({'library':module.LIBRARY_KIND,'baselineBackup':snapshots[module.LIBRARY_KIND],'counts':dict(counts),'confirmedHistoricalFalsePositives':historical_false,'unverifiableOriginalIllegal':uncertain,'originalIllegalStonesContainingChangedEffects':old_illegal_with_affected,'historicallyAcceptedStones':all_historical_legal})
  print(module.LIBRARY_KIND,dict(counts),'old illegal affected stones',len(old_illegal_with_affected),flush=True)
 OUT.mkdir(exist_ok=True);(OUT/'历史差异导致非法CE误判复核.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
 lines=['历史版本差异造成非法CE误判：只读复核','原判定取自启用历史规则前的两个数据库备份；现判定逐颗使用17个实际版本的完整模板规则。','未改动人工CE、标签、审核状态。','']
 for lib in result['libraries']:
  lines.append(lib['library']+' '+json.dumps(lib['counts'],ensure_ascii=False))
  for q in lib['confirmedHistoricalFalsePositives']:lines.append('历史合法但原判非法：'+json.dumps(q,ensure_ascii=False))
  for q in lib['unverifiableOriginalIllegal']:
   lines.append(f"原非法已降为未能核实：{q['id']} / {q['date']} / {q['name']} / {q['role']} / 人工CE={q['savedCeStatus']}")
   for s in q['slots']:lines.append('  '+json.dumps(s,ensure_ascii=False))
  lines.append('原非法且含历史变动效果的遗物（仍可能有其他非法依据）：')
  for q in lib['originalIllegalStonesContainingChangedEffects']:lines.append(json.dumps(q,ensure_ascii=False))
  lines.append('')
 (OUT/'核对结论与待复核记录.txt').write_text('\n'.join(lines),encoding='utf-8-sig');return result
if __name__=='__main__':run()
