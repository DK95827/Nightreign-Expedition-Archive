"""One shared matrix and ordered, per-occurrence positive-effect evaluation."""
import contextlib,contextvars,copy,functools,hashlib,json,os,threading,uuid
from pathlib import Path
from drawable_catalog import allowed

DATA=Path(__file__).resolve().parent/'data'
ROLES=['复仇者','隐士','执行者','追踪者','女爵','学者','送葬者','无赖','守护者','铁之眼']
ALIASES=dict(zip(ROLES,['蜗','隐','执','追','爵','学','修','赖','鹰','眼']))
LOCK=threading.RLock();_cache={};_read_scope=contextvars.ContextVar('effective_rules_read_scope',default=None)
FOUND_EXCEPTIONS=[{'effectId':6631800,'role':'女爵','style':'战技'}, {'effectId':6632200,'role':'无赖','style':'*'}]
TRIGGER_GROUPS={'found':'通过潜在能力，能比较容易找到某类武器'}

@functools.lru_cache(maxsize=1)
def all_found_effects():
 from relic_legality import PARAMS,effect_name
 return frozenset(eid for eid,row in PARAMS.items() if not row.get('isDebuff') and effect_name(eid).startswith('通过潜在能力') and '找到' in effect_name(eid))

@functools.lru_cache(maxsize=1)
def found_styles():
 from drawable_catalog import effects
 from relic_legality import effect_name
 aliases={'拳头':'拳套','曲剑':'小曲','大曲剑':'大曲','斧':'小斧','槌':'小槌','特大武器':'特大','手杖':'法','圣印记':'祷'}
 result={}
 for eid,row in effects().items():
  name=effect_name(eid)
  if not row['debuff'] and name.startswith('通过潜在能力') and '找到' in name:
   weapon=name.split('找到',1)[1].strip();result[eid]=aliases.get(weapon,weapon)
 return result

def found_scope_allowed(eid,role,style,config=None):
 # All eligibility is editable in the shared effect/role/style matrix.
 return True

def restrict_found(config,add_defaults=False):
 # Fold the old exception settings into ordinary matrix cells once.
 exceptions=config.pop('foundExceptions',FOUND_EXCEPTIONS if not config.get('foundScopesUnified') else [])
 keys={(c['effectId'],c['role'],c['style']) for c in config['cells']}
 for row in exceptions:
  key=(row['effectId'],row['role'],row['style'])
  if key not in keys:
   config['cells'].append({'effectId':key[0],'mode':'all','role':key[1],'style':key[2],'allow':True});keys.add(key)
 if add_defaults:
  for eid,style in found_styles().items():
   if (eid,'*',style) not in keys:config['cells'].append({'effectId':eid,'mode':'all','role':'*','style':style,'allow':True})
 config['foundScopesUnified']=True
 return config

def path():
 import rule_store
 return Path(os.environ.get('NIGHTREIGN_EFFECTIVE_RULES',rule_store.path().with_name('effective-rules.json')))

@functools.lru_cache(maxsize=1)
def defaults():return unified(json.loads((DATA/'effective-rules-default.json').read_text('utf8')))

def unified(config):
 """Old mode-specific grants become one scope; explicit exclusions survive."""
 if not isinstance(config,dict) or not isinstance(config.get('cells'),list):raise ValueError('有效词条规则格式无效')
 result=copy.deepcopy(config);cells={}
 result.setdefault('settings',{}).setdefault('suspectedMissing',1)
 result['settings'].setdefault('suspectedMinFullRelics',0)
 result['settings'].setdefault('excludeNormalMode',True)
 result.setdefault('conditionalGrants',[])
 for cell in result.get('cells',[]):
  if not isinstance(cell,dict):raise ValueError('规则格子格式无效')
  if cell.get('mode') not in ('normal','deep','all'):raise ValueError('规则格子的遗物类型无效')
  row={**cell,'mode':'all'};key=tuple(row.get(k) for k in ('effectId','role','style'))
  if key in cells:cells[key]['allow']=cells[key]['allow'] and row.get('allow',False)
  else:cells[key]=row
 result['cells']=list(cells.values());return restrict_found(result)

@functools.lru_cache(maxsize=1)
def activation():return json.loads((DATA/'effect-activation.json').read_text('utf8'))

def digest(config):return hashlib.sha256(json.dumps(config,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def load():
 if _read_scope.get() is not None:return _read_scope.get()
 p=path()
 try:s=p.stat();key=(str(p),s.st_mtime_ns,s.st_size)
 except FileNotFoundError:return defaults()
 with LOCK:
  if key not in _cache:
   config=unified(json.loads(p.read_text('utf8')));validate(config);_cache.clear();_cache[key]=config
  return _cache[key]

@contextlib.contextmanager
def read_scope():
 token=_read_scope.set(load())
 try:yield
 finally:_read_scope.reset(token)

def version():return prepare(load())[1]

def grant_targets(row):
 return row.get('targetEffectIds',[row.get('targetEffectId')])

def validate(config):
 if not isinstance(config,dict) or config.get('schemaVersion')!=1 or type(config.get('enabled')) is not bool:raise ValueError('有效词条规则格式无效')
 if not isinstance(config.get('cells'),list) or len(config['cells'])>50000:raise ValueError('规则格子数量过多')
 seen=set()
 for c in config['cells']:
  if not isinstance(c,dict) or c.get('role') not in ROLES+['*'] or c.get('mode') not in ('normal','deep','all') or type(c.get('allow')) is not bool:raise ValueError('规则格子的角色、模式或状态无效')
  if type(c.get('effectId')) is not int or not allowed(c['effectId'],None,False):raise ValueError('规则只能选择可抽取的正面词条')
  if not isinstance(c.get('style'),str) or not c['style'].strip() or len(c['style'])>80:raise ValueError('流派名无效')
  key=tuple(c[k] for k in ('effectId','mode','role','style'))
  if key in seen:raise ValueError('规则有重复格子')
  seen.add(key)
 settings=config.get('settings',{})
 if type(settings.get('suspectedMissing',1)) is not int or not 0<=settings.get('suspectedMissing',1)<=18:raise ValueError('疑似CE缺口须为0～18的整数')
 if type(settings.get('suspectedMinFullRelics',0)) is not int or not 0<=settings.get('suspectedMinFullRelics',0)<=6:raise ValueError('三有效遗物最低数量须为0～6的整数')
 if type(settings.get('excludeNormalMode',True)) is not bool:raise ValueError('普通模式是否参与判断须为开关')
 if any(type(settings.get(k)) is not bool for k in ('officialConflicts','requireThree')):raise ValueError('有效词条检查设置无效')
 exceptions=config.get('foundExceptions',[])
 if not isinstance(exceptions,list) or len(exceptions)>300:raise ValueError('找到类有效词条例外最多300条')
 for row in exceptions:
  if not isinstance(row,dict) or row.get('effectId') not in found_styles() or row.get('role') not in ROLES+['*'] or not isinstance(row.get('style'),str) or not row['style'].strip() or len(row['style'])>80:raise ValueError('找到类有效词条例外无效')
 grants=config.get('conditionalGrants',[])
 if not isinstance(grants,list) or len(grants)>300:raise ValueError('词条搭配规则最多300条')
 for row in grants:
  if not isinstance(row,dict) or type(row.get('enabled')) is not bool or row.get('mode') not in ('all','any','none'):raise ValueError('词条搭配规则无效')
  if not isinstance(row.get('name',''),str) or len(row.get('name',''))>100:raise ValueError('搭配规则名称过长')
  targets=grant_targets(row)
  if not isinstance(targets,list) or not 1<=len(targets)<=100 or any(type(eid) is not int or not allowed(eid,None,False) for eid in targets) or len(set(targets))!=len(targets):raise ValueError('请选择1～100个不同的可抽取正面词条')
  roles=row.get('roles',[])
  if not isinstance(roles,list) or any(role not in ROLES for role in roles) or len(set(roles))!=len(roles):raise ValueError('搭配规则角色范围无效')
  required=row.get('requireEffectIds',[]);groups=row.get('requireEffectGroups',[])
  if not isinstance(groups,list) or any(not isinstance(g,str) or g not in TRIGGER_GROUPS for g in groups) or len(set(groups))!=len(groups):raise ValueError('触发词条组无效或重复')
  if not isinstance(required,list) or not 1<=len(required)+len(groups)<=30 or any(type(eid) is not int or not allowed(eid,None) for eid in required) or len(set(required))!=len(required):raise ValueError('请选择1～30个不同的触发词条或词条组')
 overrides=config.get('stackOverrides',{})
 if not isinstance(overrides,dict) or len(overrides)>2000:raise ValueError('叠加规则无效')
 for eid,row in overrides.items():
  if not eid.isdigit() or not isinstance(row,dict) or row.get('mode') not in ('parameter','stack','once','unknown'):raise ValueError('叠加覆盖规则无效')
  if not isinstance(row.get('group',''),str) or len(row.get('group',''))>100:raise ValueError('互斥组名过长')

def save(config,expected):
 config=unified(config);validate(config);p=path();p.parent.mkdir(parents=True,exist_ok=True)
 import msvcrt,time
 with LOCK,p.with_suffix('.lock').open('a+b') as lock:
  lock.seek(0);lock.write(b'0');lock.flush()
  for attempt in range(150):
   try:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1);break
   except OSError:time.sleep(.02)
  else:raise ValueError('规则正在保存，请稍后再试')
  try:
   old=load()
   if expected!=digest(old):raise ValueError('其他页面已修改规则，请重新打开；未覆盖其修改')
   backup=p.parent/'backups';backup.mkdir(exist_ok=True)
   (backup/('effective-rules-'+uuid.uuid4().hex+'.json')).write_text(json.dumps(old,ensure_ascii=False,indent=2),'utf8')
   for stale in sorted(backup.glob('effective-rules-*.json'),key=lambda f:f.stat().st_mtime_ns,reverse=True)[5:]:
    try:stale.unlink()
    except OSError:pass
   result=copy.deepcopy(config);result['revision']=old.get('revision',0)+1
   temp=p.with_suffix('.'+uuid.uuid4().hex+'.tmp');temp.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8');temp.replace(p);_cache.clear()
   return result
  finally:lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)

@functools.lru_cache(maxsize=12)
def _index(raw):
 result={}
 for c in json.loads(raw)['cells']:result.setdefault((c['effectId'],'all'),[]).append(c)
 return result

_prepared_cache={};_prepare_lock=threading.RLock()

def prepare(config):
 canonical=config is load()
 if canonical:
  with _prepare_lock:
   previous=_prepared_cache.get(id(config))
   if previous and previous[0] is config:return previous[1:]
 raw=json.dumps(config,sort_keys=True,ensure_ascii=False)
 value=(config,_index(raw),hashlib.sha256(raw.encode()).hexdigest()[:16])
 if canonical:
  with _prepare_lock:
   _prepared_cache[id(config)]=value
   while len(_prepared_cache)>4:_prepared_cache.pop(next(iter(_prepared_cache)))
 return value[1:]

def cell_allowed(rows,role,style):
 matches=[c for c in rows if c['role'] in ('*',role) and c['style'] in ('*',style)]
 if not matches:return False
 rank=lambda c:int(c['role']!='*')+int(c['style']!='*')
 best=max(map(rank,matches))
 return all(c['allow'] for c in matches if rank(c)==best)

def plain_tags(tags,role):
 alias=ALIASES.get(role,'')
 return list(dict.fromkeys(t[:-len(alias)] if alias and t.endswith(alias) else t for t in tags if isinstance(t,str) and t))

def evaluate(record,audit=None,tags=None,config=None):
 from ce_library import positive_ids,is_official
 from relic_legality import effect_name
 config=load() if config is None else config;role=record.get('role','')
 if tags is None:tags=record.get('tags',record.get('systemStyles',record.get('baseTags')))
 if tags is None:
  from style_classifier import classify_record
  tags=classify_record(record)['tags']
 styles=plain_tags(tags,role);(rules,rule_version)=prepare(config);items={q.get('slot'):q for q in (audit or {}).get('items',[])}
 profiles=activation()['effects'];seen={};occurrences=[];complete=True;stones=0;nonofficial=0;slots=set()
 mode=record.get('mode',2 if record.get('depth',0)>0 else 1);deep_mode=mode==2
 present=set();staged=[]
 for q in sorted(record.get('relics',[]),key=lambda q:q.get('slot',99)):
  slot=q.get('slot')
  if not deep_mode and type(slot) is int and slot>3:continue
  if type(slot) is not int or slot not in range(1,7) or slot in slots:complete=False;continue
  slots.add(slot)
  if q.get('unavailable'):complete=False;continue
  if q.get('empty'):
   if slot<=3:
    nonofficial+=3
    staged.append(('empty',slot,q,False,None,[]))
   continue
  present.update(eid for eid in q.get('negativeEffectIds',[]) if type(eid) is int)
  official=is_official(q,items.get(slot));ids=positive_ids(q,preserve_order=True,require_three=False)
  if ids is None:
   complete=False
   if not official:stones+=1;nonofficial+=3
   staged.append(('unknown_ids',slot,q,official,None,[]))
   continue
  if not official:
   stones+=1;nonofficial+=3
   if len(ids)>3:complete=False
  entries=[]
  for order,eid in enumerate(ids,1):
   profile=profiles.get(str(eid),{});groups=list(profile.get('groups',[]));known=profile.get('known',False)
   override=config.get('stackOverrides',{}).get(str(eid),{})
   if override.get('mode')=='stack':groups=[];known=True
   if override.get('mode')=='once':groups=['custom-copy:'+str(eid)];known=True
   if override.get('mode')=='unknown':known=False
   if override.get('group'):groups.append('custom:'+override['group'])
   compatible=not profile.get('role') or profile['role']==role
   conflict=next((seen[g] for g in groups if g in seen),None) if compatible else None
   # Eligibility for a build does not affect the game's first effect. An
   # unwanted first weapon-discovery effect still consumes its group.
   participates=not official or config['settings']['officialConflicts']
   if compatible and not conflict and participates:
    for group in groups:seen[group]={'slot':slot,'order':order,'effectId':eid}
   if compatible and not conflict:
    present.add(eid)
   entries.append((order,eid,profile,known,compatible,conflict,participates))
  staged.append(('relic',slot,q,official,ids,entries))
 grants={}
 for row in config.get('conditionalGrants',[]):
  if not row.get('enabled'):continue
  checks=[eid in present for eid in row.get('requireEffectIds',[])]
  if 'found' in row.get('requireEffectGroups',[]):checks.append(bool(present & all_found_effects()))
  if row.get('roles') and role not in row['roles']:continue
  matches=all(checks) if row['mode']=='all' else not any(checks) if row['mode']=='none' else any(checks)
  if matches:
   for target in grant_targets(row):grants.setdefault(target,[]).append(row.get('name') or '词条搭配')
 for kind,slot,q,official,ids,entries in staged:
  if kind=='empty':
   for order in range(1,4):occurrences.append({'slot':slot,'order':order,'effectId':None,'name':'空缺正面词条','official':False,'effective':False,'matchedStyles':[],'reasons':['普通遗物槽为空'],'conflictWith':None,'evidence':[]})
   continue
  if kind=='unknown_ids':
   for order,name in enumerate(q.get('positive',[]),1):occurrences.append({'slot':slot,'order':order,'effectId':None,'name':name,'official':official,'effective':False,'matchedStyles':[],'reasons':['效果ID无法唯一核实'],'conflictWith':None,'evidence':[]})
   continue
  for order,eid,profile,known,compatible,conflict,participates in entries:
   if styles:matched=[s for s in styles if found_scope_allowed(eid,role,s,config) and cell_allowed(rules.get((eid,'all'),[]),role,s)]
   else:matched=['通用／角色'] if cell_allowed(rules.get((eid,'all'),[]),role,'*') else []
   reasons=[]
   if not compatible:reasons.append('角色不适用：'+str(profile['role']))
   if conflict:reasons.append('重复／互斥失效：先出现于遗物'+str(conflict['slot'])+'第'+str(conflict['order'])+'条')
   if not known:
    reasons.append('生效规则尚未核实')
    if participates:complete=False
   if not official and not matched and eid not in grants:reasons.append('不在当前流派的有效词条清单，且未命中词条搭配规则')
   effective=compatible and not conflict and known and (official or bool(matched) or eid in grants) and (official or order<=3)
   occurrences.append({'slot':slot,'order':order,'effectId':eid,'name':effect_name(eid),'official':official,
                       'effective':bool(effective),'matchedConditions':grants.get(eid,[]),'matchedStyles':matched,'reasons':reasons,'conflictWith':conflict,'evidence':profile.get('evidence',[])})
  if not official:
   for order in range(len(ids)+1,4):occurrences.append({'slot':slot,'order':order,'effectId':None,'name':'空缺正面词条','official':False,'effective':False,'matchedStyles':[],'reasons':['正面词条空缺'],'conflictWith':None,'evidence':[]})
 candidates=[o for o in occurrences if not o['official']];valid=sum(o['effective'] for o in candidates)
 full_stones=sum(len(group)==3 and all(o['effective'] for o in group) for slot in {o['slot'] for o in candidates} for group in [[o for o in candidates if o['slot']==slot]])
 missing=nonofficial-valid;threshold=config['settings'].get('suspectedMissing',1);minimum_full=config['settings'].get('suspectedMinFullRelics',0)
 mode_ok=not(config['settings'].get('excludeNormalMode',True) and mode!=2)
 perfect=bool(mode_ok and stones>=2 and complete and (styles or grants or valid) and valid==nonofficial)
 suspected=bool(mode_ok and complete and stones and (styles or grants or valid) and 0<missing<=threshold and full_stones>=minimum_full)
 return {'perfect':perfect,'suspected':suspected,'suspectedMissing':threshold,'fullEffectiveRelics':full_stones,'suspectedMinFullRelics':minimum_full,'complete':complete,'styles':styles,'total':nonofficial,'effective':valid,'ineffective':missing,
         'nonOfficialCount':stones,'occurrences':occurrences,'ruleVersion':rule_version,
          'reason':f'非官方遗物有效正面词条 {valid}/{nonofficial}；三有效遗物 {full_stones} 颗（疑似CE至少 {minimum_full} 颗）'+('；完美遗物至少需要 2 颗非官方遗物' if stones<2 else '')+('；普通模式不参与完美／疑似CE判断' if not mode_ok else '')+('；原始数据不完整或生效规则尚未核实' if not complete else '')+('；无流派标签（按角色通用词条计）' if not styles and not grants else '')}
