"""One-time conversion from flat style rules and special found rules to style groups.

This is a development migration helper, not part of the runtime rule format.
The resulting schemaVersion 2 rule file has no policy layer, no first_found kind,
no stored foundTypes, and no nightlord/nickname matching fields.
"""
import argparse,copy,json
from pathlib import Path
import rule_store

ALIASES={'复仇者':'蜗','隐士':'隐','执行者':'执','追踪者':'追','女爵':'爵','学者':'学','送葬者':'修','无赖':'赖','守护者':'鹰','铁之眼':'眼'}
ALIAS_TO_ROLE={v:k for k,v in ALIASES.items()}
# Initial categories for existing default rules. Newer rule IDs beginning with M/W/O
# are used as a fallback for labels that are not in these legacy lists.
LEGACY_MAGIC=set('辉剑 挖石 迅剑 隐形 爆散 重力 荆棘 黄金律法 雷枪 巨人火 狩猎神祇 兽爪 癫火 龙飨'.split())
LEGACY_WEAPON=set('短剑 直剑 大剑 特大剑 小曲 大曲剑 刀 双头剑 刺剑 重刺剑 小斧 大斧 小槌 大槌 连枷 矛 大矛 戟 镰刀 拳套 钩爪 软鞭 特大 弓 大弓 弩 弩炮 法 祷 小盾 中盾 大盾'.split())
CATEGORY_BY_PREFIX={'M':'magic','W':'weapon','O':'other'}

def dump(data,path):
 Path(path).write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')

def migrate(old,extra_magic=()):
 if old.get('schemaVersion')!=1:raise ValueError('只有旧版 schemaVersion 1 规则可转换')
 groups={};regular_ids={}
 def add(label,branch,rule_id=None,found_only=False):
  group=groups.get(label)
  if group is None:
   group=groups[label]={'label':label,'branches':[],'_regular':[],'_foundOnly':found_only}
  elif not found_only:
   group['_foundOnly']=False
  branch=dict(branch)
  if rule_id is not None:
   branch['_sourceId']=rule_id
   group['_regular'].append(rule_id)
  group['branches'].append(branch)
  return group
 def compact_roles(roles):
  ordered=[role for role in rule_store.ROLES if role in set(roles)]
  return [] if ordered==list(rule_store.ROLES) else ordered
 for rule_id,row in sorted(old['styles'].items(),key=lambda item:(item[1].get('onlyEmpty',False),item[1].get('order',0),item[0])):
  label=row.get('label','')
  if row.get('kind')=='first_found':
   continue
  if row.get('bosses') or row.get('names'):continue
  branch={
   'enabled':row.get('enabled',True),'order':row.get('order',0),'onlyEmpty':row.get('onlyEmpty',False),
   'roles':list(row.get('roles',[])),
   'excludeTags':list(row.get('excludeTags',[])),'join':row.get('join','all'),
   'conditions':copy.deepcopy(row.get('conditions',[])),'description':row.get('description',''),
  }
  add(label,branch,rule_id)
 # Migrate every special found rule into ordinary found conditions on branches.
 for rule_id,row in sorted(old['styles'].items(),key=lambda item:(item[1].get('onlyEmpty',False),item[1].get('order',0),item[0])):
  if row.get('kind')!='first_found':continue
  if row.get('bosses') or row.get('names'):continue
  aliases=row.get('foundAliases',{});overrides=row.get('foundOverrides',{});suppress=row.get('suppressFound',{})
  base_roles=set(row.get('roles') or rule_store.ROLES)
  for found in [name for name in row.get('foundTypes',[]) if name in rule_store.FOUND_TYPES]:
   assignments={}
   for role in base_roles:
    override=overrides.get(role,{}).get(found)
    label=(override or {}).get('label') or aliases.get(found,found)
    description=(override or {}).get('description',row.get('description',''))
    assignments.setdefault((label,description),set()).add(role)
   for (label,description),roles in assignments.items():
    excluded=set(row.get('excludeTags',[]))
    for tag,exceptions in suppress.items():
     if found not in exceptions:excluded.add(tag)
    branch={
     'enabled':row.get('enabled',True),'order':row.get('order',0),'onlyEmpty':row.get('onlyEmpty',False),
     'roles':compact_roles(roles),
     'excludeTags':list(dict.fromkeys(excluded)),'join':'all',
     'conditions':[{'kind':'found','name':'找到'+found,'minimum':1,'foundType':found}],
     'description':description,
    }
    add(label,branch,None,found_only=label not in groups)
 # Policy.dropped used only as a migration input. Its removed role combinations
 # become explicit role exclusions on the corresponding style branches.
 excluded_by_label={}
 for tag in (old.get('policy') or {}).get('dropped',[]):
  if not tag:continue
  role=ALIAS_TO_ROLE.get(tag[-1])
  if role is None:continue
  excluded_by_label.setdefault(tag[:-1],set()).add(role)
 branches_removed=roles_removed=0
 for label,group in list(groups.items()):
  kept=[]
  excluded=excluded_by_label.get(label,set())
  for branch in group['branches']:
   allowed=set(branch['roles'] or rule_store.ROLES)-excluded
   if not allowed:
    branches_removed+=1;continue
   if branch['roles'] and len(allowed)<len(set(branch['roles'])):roles_removed+=1
   branch['roles']=compact_roles(allowed)
   kept.append(branch)
  group['branches']=kept
  if not kept:groups.pop(label,None)
 # Choose stable group IDs from the earliest regular source rule. Found-only groups
 # receive generated IDs; labels are the merged identity.
 used=set()
 for label,group in list(groups.items()):
  ids=group.get('_regular',[])
  group_id=ids[0] if ids else None
  if group_id is None or group_id in used:
   n=1
   while 'FND%03d'%n in used or 'FND%03d'%n in old['styles']:n+=1
   group_id='FND%03d'%n
  used.add(group_id);group['id']=group_id
 # Initial editable style catalog. Legacy names keep their existing display
 # grouping; explicit M/W/O prefixes cover newer names such as 野兽.
 catalog={'magic':set(LEGACY_MAGIC),'weapon':set(LEGACY_WEAPON)}
 category_counts={key:0 for key in rule_store.CATEGORIES}
 for label,group in groups.items():
  if label in LEGACY_MAGIC:category='magic'
  elif label in LEGACY_WEAPON:category='weapon'
  else:
   ids=group.get('_regular',[])
   prefixes={str(i)[0] for i in ids}
   category=CATEGORY_BY_PREFIX.get(next(iter(prefixes)),'other') if prefixes and len(prefixes)==1 else 'other'
   if group.get('_foundOnly') and label not in LEGACY_WEAPON and not (ids and prefixes=={'M'}):category='weapon'
  if label in extra_magic:category='magic'
  category_counts[category]=category_counts.get(category,0)+1
  if category in catalog:catalog[category].add(label)
 # Sort branches for presentation while preserving each branch's own order/onlyEmpty.
 for group in groups.values():
  group['branches'].sort(key=lambda b:(b['onlyEmpty'],b['order']))
 result={
  'schemaVersion':2,'revision':old.get('revision',0),
  'styleCatalog':{key:sorted(catalog[key]) for key in ('magic','weapon')},
  'styles':{group['id']:{'id':group['id'],'label':group['label'],
   'branches':[{k:v for k,v in branch.items() if not k.startswith('_')} for branch in group['branches']]}
   for group in sorted(groups.values(),key=lambda g:g['id'])},
  'internal':copy.deepcopy(old.get('internal',{})),
 }
 if 'visibilityPolicyVersion' in old:result['visibilityPolicyVersion']=old['visibilityPolicyVersion']
 rule_store.validate(result)
 return result,{'groups':len(groups),'branches':sum(len(g['branches']) for g in groups.values()),'internalFoundTypes':len(rule_store.FOUND_TYPES),'branchesRemovedByPolicy':branches_removed,'rolesRemovedByPolicy':roles_removed,'styleCatalog':{k:len(v) for k,v in result['styleCatalog'].items()},'categories':category_counts}

def main():
 ap=argparse.ArgumentParser();ap.add_argument('input');ap.add_argument('output');ap.add_argument('--extra-magic',nargs='*',default=[])
 args=ap.parse_args();old=json.loads(Path(args.input).read_text('utf-8-sig'))
 result,report=migrate(old,args.extra_magic);dump(result,args.output)
 print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
