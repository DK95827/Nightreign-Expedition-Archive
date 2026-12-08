"""Declarative classifier shared by imports, previews and the live detector."""
import re,unicodedata
import rule_store

def classify(record,config=None):
 from style_classifier import record_terms,norm,ALIASES,GREATSWORDS
 config=config or rule_store.load();terms=record_terms(record);role=record['role'];alias=ALIASES[role];labels=[];evidence=[]
 def unique(groups):return list({(t['source'],t['position']):t for group in groups for t in group}.values())
 def matching(c):
  if c['kind']=='weapon':
   found=[]
   for w in record.get('weapons',[]):
    if w.get('empty'):continue
    name=w.get('name','');skill=w.get('skill','')
    if c.get('nameContains') and c['nameContains'] not in name:continue
    if c.get('skill') and norm(skill)!=norm(c['skill']):continue
    if c.get('weaponType')=='大剑' and re.sub(r'\+\d+$','',unicodedata.normalize('NFKC',name).strip()) not in GREATSWORDS:continue
    suffix='；武器类型：大剑' if c.get('weaponType') else '；战技：'+skill
    found.append({'source':'武器','position':f'武器{w["slot"]}/'+('类型' if c.get('weaponType') else '名称与战技'),'text':name+suffix,'norm':norm(name)})
   return found
  selected=[t for t in terms if c['source']=='全部' or t['source']==c['source'] or c['source']=='装备' and t['source'] in ('武器','护符')]
  groups=[[t for t in selected if norm(word) in t['norm']] for word in c.get('words',[])]
  for special in c.get('specials',[]):
   if special=='direct_hp':groups.append([t for t in selected if re.fullmatch(r'提升血量上限\d*',t['norm'])])
   if special=='physical_dr2':groups.append([t for t in selected if re.fullmatch(r'(?:提升)?物理减伤率\+2',re.sub(r'\s+','',unicodedata.normalize('NFKC',t['text'])))])
  return max(groups,key=len,default=[]) if c.get('mode')=='any' else [t for t in selected if any(t in group for group in groups)]
 for row in sorted(config['styles'].values(),key=lambda r:(r['onlyEmpty'],r['order'],r['id'])):
  if not row['enabled'] or row['roles'] and role not in row['roles'] or row['onlyEmpty'] and labels:continue
  if any(t in labels for t in row.get('excludeTags',[])):continue
  if row.get('bosses') and record.get('boss','').removeprefix('永夜') not in row['bosses']:continue
  if row.get('names') and record.get('name','') not in row['names']:continue
  rid=row['id'];label=row['label'];description=row.get('description','');parts=[];found=''
  if row.get('kind')=='first_found':
   first=next((t for t in terms if t['source']=='遗物' and '找到' in t['norm']),None)
   if not first:continue
   found=next((w for w in sorted(row['foundTypes'],key=len,reverse=True) if norm('找到'+w) in first['norm']),'')
   if not found:continue
   if any(tag in labels and found not in exceptions for tag,exceptions in row.get('suppressFound',{}).items()):continue
   label=row['label'].replace('{found}',row.get('foundAliases',{}).get(found,found))
   override=row.get('foundOverrides',{}).get(role,{}).get(found,{})
   label=override.get('label',label);rid=override.get('ruleId',rid)
   description=override.get('description',description or '只采用遗物中第一条正面找到类词条；匹配武器类别：'+found)
   parts=[('第一条正面遗物找到类',[first],1)]
  else:
   parts=[(c.get('name') or '条件'+str(i),matching(c),c['minimum']) for i,c in enumerate(row['conditions'],1)]
   checks=[len(ts)>=minimum for _,ts,minimum in parts]
   if checks and not (all(checks) if row['join']=='all' else any(checks)):continue
  tag=label+alias
  if tag in config['policy']['dropped']:continue
  if tag not in labels:labels.append(tag)
  condition_text='；'.join(f'{name}≥{minimum}（命中{len(ts)}）' for name,ts,minimum in parts)
  values=dict(conditions=condition_text,boss=record.get('boss',''),role=role,alias=alias,label=label,found=found)
  for i,((name,ts,minimum),c) in enumerate(zip(parts,row.get('conditions',[])),1):values.update({f'minimum{i}':minimum,f'count{i}':len(ts),f'keywords{i}':'、'.join(c.get('words',[]))})
  # Plain variable substitution only, never Python formatting or expressions.
  rule_text=re.sub(r'\{([^{}]+)\}',lambda m:str(values.get(m[1],m[0])),description) if description else condition_text
  if row['onlyEmpty']:rule_text='此前尚未命中流派时；'+rule_text
  proof=unique(ts for _,ts,_ in parts)
  evidence.append(dict(tag=tag,ruleId=rid,rule=rid+'：'+rule_text,text='\n'.join(t['position']+'：'+t['text'] for t in proof) or f'角色为{role}，且执行到本步骤时尚未命中其他流派。',counts={name:len(ts) for name,ts,_ in parts}))
 from tag_policy import transform_tags
 final,mapping=transform_tags(labels,alias,policy=config['policy'])
 evidence=[{**proof,'tag':mapping[proof['tag']]} for proof in evidence if proof['tag'] in mapping]
 version=rule_store.digest({'styles':config['styles'],'policy':config['policy']})[:16]
 from style_classifier import RULESET_VERSION
 version=RULESET_VERSION if config['styles']==rule_store.defaults()['styles'] and config['policy']==rule_store.defaults()['policy'] else 'editable-'+version
 return dict(tags=final,evidence=evidence,version=version)
