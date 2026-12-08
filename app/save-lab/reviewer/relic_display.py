"""Display the saved positive/curse slots without repairing illegal layouts."""
EMPTY={0,-1,0xffffffff}
def ordered_effects(relic):
 positive=relic.get('positiveEffectIds');negative=relic.get('negativeEffectIds')
 if not isinstance(positive,list) or not isinstance(negative,list):return None
 from relic_legality import PARAMS,effect_name
 result=[]
 for slot in range(max(len(positive),len(negative))):
  for origin,values in [('positive',positive),('negative',negative)]:
   if slot>=len(values) or values[slot] in EMPTY:continue
   eid=values[slot]
   if type(eid) is not int:continue
   param=PARAMS.get(eid)
   result.append({'slot':slot+1,'source':origin,'effectId':eid,'text':effect_name(eid),'negative':bool(param.get('isDebuff')) if param is not None else None})
 return result

def present_relics(relics):
 return [{**q,'displayEffects':ordered_effects(q)} for q in relics]
