"""Declarative classifier shared by imports, previews and the live detector."""
import re,unicodedata
import rule_store

def classify(record,config=None):
 from style_classifier import record_terms,norm,ALIASES,WEAPON_TYPES
 config=config or rule_store.load();terms=record_terms(record);role=record['role'];alias=ALIASES[role];aliases=set(ALIASES.values());labels=[];evidence=[]
 first_found=next((t for t in terms if t['source']=='遗物' and '找到' in t['norm']),None)
 found_names=sorted(set(rule_store.FOUND_TYPES),key=len,reverse=True)
 matched_found=next((name for name in found_names if first_found and norm('找到'+name) in first_found['norm']),'')
 def unique(groups):return list({(t['source'],t['position']):t for group in groups for t in group}.values())
 def matching(c):
  if c['kind']=='weapon':
   found=[]
   for w in record.get('weapons',[]):
    if w.get('empty'):continue
    name=w.get('name','');skill=w.get('skill','')
    if c.get('nameContains') and c['nameContains'] not in name:continue
    if c.get('skill') and norm(skill)!=norm(c['skill']):continue
    wtype=c.get('weaponType','')
    if wtype and re.sub(r'\+\d+$','',unicodedata.normalize('NFKC',name).strip()) not in WEAPON_TYPES.get(wtype,()):continue
    suffix=f'；武器类型：{wtype}' if wtype else '；战技：'+skill
    found.append({'source':'武器','position':f'武器{w["slot"]}/'+('类型' if c.get('weaponType') else '名称与战技'),'text':name+suffix,'norm':norm(name)})
   return found
  if c['kind']=='found':
   return [first_found] if first_found and c.get('foundType')==matched_found else []
  selected=[t for t in terms if c['source']=='全部' or t['source']==c['source'] or c['source']=='装备' and t['source'] in ('武器','护符')]
  groups=[[t for t in selected if norm(word) in t['norm']] for word in c.get('words',[])]
  for special in c.get('specials',[]):
   if special=='direct_hp':groups.append([t for t in selected if re.fullmatch(r'提升血量上限\d*',t['norm'])])
   if special=='physical_dr2':groups.append([t for t in selected if re.fullmatch(r'(?:提升)?物理减伤率\+2',re.sub(r'\s+','',unicodedata.normalize('NFKC',t['text'])))])
  return max(groups,key=len,default=[]) if c.get('mode')=='any' else [t for t in selected if any(t in group for group in groups)]
 branches=[]
 for group in config['styles'].values():
  for index,branch in enumerate(group.get('branches',[])):branches.append((branch,group,index))
 for branch,group,index in sorted(branches,key=lambda item:(item[0]['onlyEmpty'],item[0]['order'],item[1]['id'],item[2])):
  if not branch['enabled'] or branch['roles'] and role not in branch['roles'] or branch['onlyEmpty'] and labels:continue
  required=(branch.get('jobChangeRequirements') or {}).get(role,())
  if required and not all(any(norm(term) in t['norm'] for t in terms if t['source']=='遗物') for term in required):continue
  exclude=branch.get('excludeTags',[])
  if exclude and (any(entry in labels for entry in exclude) or any(tag[-1:] in aliases and tag[:-1] in exclude for tag in labels)):continue
  label=group['label'];description=branch.get('description','');parts=[]
  conditions=branch.get('conditions',[])
  parts=[(c.get('name') or '条件'+str(i),matching(c),c['minimum']) for i,c in enumerate(conditions,1)]
  checks=[len(ts)>=minimum for _,ts,minimum in parts]
  if checks and not (all(checks) if branch['join']=='all' else any(checks)):continue
  tag=label+alias
  if tag not in labels:labels.append(tag)
  condition_text='；'.join((f'{name}≥{minimum}（命中{len(ts)}）' if minimum>1 else (name if len(ts)==1 else f'{name}（命中{len(ts)}）')) for name,ts,minimum in parts)
  found=next((c.get('foundType','') for c,(_,ts,_) in zip(conditions,parts) if c.get('kind')=='found' and ts),'')
  values=dict(conditions=condition_text,boss=record.get('boss',''),role=role,alias=alias,label=label,found=found)
  for i,((name,ts,minimum),c) in enumerate(zip(parts,conditions),1):values.update({f'minimum{i}':minimum,f'count{i}':len(ts),f'keywords{i}':'、'.join(c.get('words',[]))})
  # Plain variable substitution only, never Python formatting or expressions.
  rule_text=re.sub(r'\{([^{}]+)\}',lambda m:str(values.get(m[1],m[0])),description) if description else condition_text
  if branch['onlyEmpty']:rule_text='此前尚未命中流派时；'+rule_text
  proof=unique(ts for _,ts,_ in parts)
  evidence.append(dict(tag=tag,ruleId=group['id'],rule=group['id']+'：'+rule_text,text='\n'.join(t['position']+'：'+t['text'] for t in proof) or f'角色为{role}，且执行到本步骤时尚未命中其他流派。',counts={name:len(ts) for name,ts,_ in parts}))
 version=rule_store.digest(config['styles'])[:16]
 from style_classifier import RULESET_VERSION
 version=RULESET_VERSION if config['styles']==rule_store.defaults()['styles'] else 'editable-'+version
 return dict(tags=labels,evidence=evidence,version=version)
