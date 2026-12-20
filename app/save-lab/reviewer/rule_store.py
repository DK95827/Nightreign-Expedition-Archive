"""Shared, versioned user rules. Atomic JSON writes; no executable expressions."""
import contextlib,contextvars,copy,datetime,functools,hashlib,json,os,re,threading
from pathlib import Path
LOCK=threading.RLock();_cache={};_preview=contextvars.ContextVar('decision_rules_preview',default=None)
SEED=Path(__file__).parent/'data/decision-rules-default.json'
ROLES=['复仇者','隐士','执行者','追踪者','女爵','学者','送葬者','无赖','守护者','铁之眼']
FOUND_TYPES=['短剑','直剑','大剑','特大剑','曲剑','大曲剑','刀','双头剑','刺剑','重刺剑','斧','大斧','槌','大槌','连枷','矛','大矛','戟','镰刀','拳头','钩爪','软鞭','特大武器','弓','大弓','弩','弩炮','小盾','中盾','大盾','手杖','圣印记','火把']
# The 20 role-specific stat-transfer relic affixes ("转职词条"). A branch that
# requires a transfer accepts either affix belonging to the record's role.
JOB_CHANGE_TERMS={
 '复仇者':('【复仇者】提升力气，但降低信仰','【复仇者】提升生命力、耐力，但降低集中力'),
 '隐士':('【隐士】提升生命力、耐力、灵巧，但降低智力、信仰','【隐士】提升智力、信仰，但降低集中力'),
 '执行者':('【执行者】提升灵巧、感应，但降低生命力','【执行者】提升生命力、耐力，但降低感应'),
 '追踪者':('【追踪者】提升智力、信仰，但降低力气、灵巧','【追踪者】提升集中力，但降低生命力'),
 '女爵':('【女爵】提升生命力、力气，但降低集中力','【女爵】提升集中力、信仰，但降低智力'),
 '学者':('【学者】提升耐力、灵巧，但降低智力、感应','【学者】提升集中力，但降低生命力'),
 '送葬者':('【送葬者】提升灵巧，但降低生命力、信仰','【送葬者】提升集中力、信仰，但降低力气'),
 '无赖':('【无赖】提升集中力、智力，但降低生命力、耐力','【无赖】提升感应，但降低生命力'),
 '守护者':('【守护者】提升力气、灵巧，但降低生命力','【守护者】提升集中力、信仰，但降低生命力'),
 '铁之眼':('【铁之眼】提升感应，但降低灵巧','【铁之眼】提升生命力、力气，但降低灵巧'),
}
CATEGORIES=('magic','incantation','weapon','other')
@functools.lru_cache(maxsize=1)
def _internal_defaults():
 data=json.loads(SEED.read_text('utf8'));return data['internal']
@functools.lru_cache(maxsize=1)
def defaults():
 data=json.loads(SEED.read_text('utf8'));upgrade_internal(data);return data
def path():
 if os.environ.get('NIGHTREIGN_RULES_FILE'):return Path(os.environ['NIGHTREIGN_RULES_FILE'])
 parent=Path(os.environ['NIGHTREIGN_SHARED_CE_DB']).parent if os.environ.get('NIGHTREIGN_SHARED_CE_DB') else Path(os.environ['LOCALAPPDATA'])/'NightreignShared'
 return parent/'decision-rules.json'
def upgrade_internal(data):
 old=data.get('internal') if isinstance(data.get('internal'),dict) else {}
 final={}
 for key,default in _internal_defaults().items():
  row=copy.deepcopy(default);prior=old.get(key)
  if isinstance(prior,dict):
   for field in ('title','enabled','explanation'):
    if field in prior:row[field]=prior[field]
  final[key]=row
 data['internal']=final
 data.pop('visibilityPolicyVersion',None)
 return data
def normalize_catalog(data):
 if isinstance(data,dict) and isinstance(data.get('styleCatalog'),dict):
  cat=data['styleCatalog']
  if 'incantation' not in cat:cat['incantation']=[]
 return data
def style_catalog():
 cat=load().get('styleCatalog') or {}
 return {k:list(cat.get(k) or []) for k in ('magic','incantation','weapon')}
def load():
 if _preview.get() is not None:return _preview.get()
 p=path()
 try:stat=p.stat();key=(str(p),stat.st_mtime_ns,stat.st_size)
 except FileNotFoundError:return defaults()
 with LOCK:
  if key not in _cache:
   data=json.loads(p.read_text('utf-8-sig'))
   if isinstance(data,dict) and data.get('schemaVersion')==1:
    from migrate_style_groups_v2 import migrate
    data,_=migrate(data)
   normalize_catalog(data)
   validate(data);_cache.clear();_cache[key]=data
  return _cache[key]
@contextlib.contextmanager
def preview(config):
 validate(config);token=_preview.set(config)
 try:yield
 finally:_preview.reset(token)
def digest(data):return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def version(section):
 data=load();part=data['styles'] if section=='styles' else data['internal'];original=defaults()['styles'] if section=='styles' else defaults()['internal']
 return '' if part==original else digest(part)[:16]
def validate(data):
 def text(v,n=4000):
  if not isinstance(v,str) or len(v)>n:raise ValueError('规则文本无效或过长')
 def words(v):
  if not isinstance(v,list) or len(v)>150:raise ValueError('关键词列表无效')
  for w in v:
   text(w,500)
   if not w.strip():raise ValueError('关键词／列表项不能为空')
 def explanation(v):
  text(v)
  fields=re.findall(r'\{([^{}]+)\}',v)
  for field in fields:
   if field not in ('conditions','boss','role','alias','label','found','message') and not re.fullmatch(r'(minimum|count|keywords)\d+',field):raise ValueError('不支持的说明变量：'+field)
 if not isinstance(data,dict) or data.get('schemaVersion')!=2:raise ValueError('规则配置格式不正确')
 if 'policy' in data:raise ValueError('规则配置已移除旧版标签策略字段')
 if 'foundTypes' in data:raise ValueError('找到类武器类别已改为内部固定名录，规则文件不应包含 foundTypes')
 catalog=data.get('styleCatalog')
 if not isinstance(catalog,dict) or not set(catalog)<={'magic','incantation','weapon'} or not {'magic','weapon'}<=set(catalog):raise ValueError('流派分类名录格式无效')
 catalog.setdefault('incantation',[])
 for key in ('magic','incantation','weapon'):
  names=catalog.get(key)
  if not isinstance(names,list) or len(names)>1000:raise ValueError('流派分类名录无效')
  for name in names:
   text(name,39)
   if not name.strip():raise ValueError('流派分类名录不能有空项')
  if len(set(names))!=len(names):raise ValueError('流派分类名录不能重复')
 if (set(catalog['magic'])&set(catalog['incantation'])) or (set(catalog['magic'])&set(catalog['weapon'])) or (set(catalog['incantation'])&set(catalog['weapon'])):
  raise ValueError('同一流派名不能同时归入多个分类名录')
 if not isinstance(data.get('styles'),dict) or not 1<=len(data['styles'])<=800:raise ValueError('流派数量应为1～800')
 labels=set()
 for key,group in data['styles'].items():
  if not re.fullmatch(r'[A-Za-z0-9_-]{1,50}',key) or group.get('id')!=key:raise ValueError('流派编号无效或重复')
  text(group.get('label',''),39)
  if not group.get('label','').strip():raise ValueError('流派名称不能为空')
  if group['label'] in labels:raise ValueError('流派名称不能重复，请把同名判定合并到一个流派的多个分支')
  labels.add(group['label'])
  branches=group.get('branches')
  if not isinstance(branches,list) or not 1<=len(branches)<=100:raise ValueError('每个流派需要1～100个判定分支')
  for branch in branches:
   if not isinstance(branch,dict):raise ValueError('判定分支格式不正确')
   explanation(branch.get('description',''))
   if type(branch.get('enabled')) is not bool or type(branch.get('onlyEmpty')) is not bool:raise ValueError('启用／仅补空应为开关')
   if type(branch.get('order')) is not int or not -100000<=branch['order']<=100000:raise ValueError('执行顺序无效')
   if branch.get('join') not in ('all','any'):raise ValueError('条件关系应为全部或任一')
   if not isinstance(branch.get('roles'),list) or any(r not in ROLES for r in branch['roles']):raise ValueError('角色范围无效')
   requirements=branch.get('jobChangeRequirements')
   if requirements is not None:
    if not isinstance(requirements,dict):raise ValueError('转职词条要求格式不正确')
    for role,selected in requirements.items():
     if role not in branch['roles']:raise ValueError('转职词条要求的角色必须在角色范围内')
     if not isinstance(selected,list) or not selected or any(not isinstance(term,str) for term in selected) or len(set(selected))!=len(selected):raise ValueError('转职词条选择格式不正确')
     if any(term not in JOB_CHANGE_TERMS.get(role,()) for term in selected):raise ValueError('转职词条不在对应角色的转职词条中')
   if 'bosses' in branch or 'names' in branch:raise ValueError('判定分支不再支持夜王／昵称匹配')
   words(branch.get('excludeTags',[]))
   conditions=branch.get('conditions',[])
   if not isinstance(conditions,list) or len(conditions)>24:raise ValueError('一个分支最多24个条件')
   for c in conditions:
    if not isinstance(c,dict) or c.get('kind') not in ('terms','weapon','found'):raise ValueError('未知条件类型')
    if type(c.get('minimum')) is not int or not 1<=c['minimum']<=99:raise ValueError('次数必须为1～99')
    text(c.get('name',''),300)
    if c['kind']=='terms':
     if c.get('source') not in ('全部','遗物','武器','护符','装备') or c.get('mode') not in ('total','any'):raise ValueError('词条来源／计数方式无效')
     words(c.get('words',[]))
     if any(s not in ('direct_hp','physical_dr2') for s in c.get('specials',[])):raise ValueError('特殊匹配类型无效')
     if not c.get('words') and not c.get('specials'):raise ValueError('至少填写一个关键词')
    elif c['kind']=='weapon':
     for name in ('nameContains','skill','weaponType'):text(c.get(name,''),120)
     if c.get('weaponType','') and c.get('weaponType') not in FOUND_TYPES:raise ValueError('武器类型不在内部名录中：'+c.get('weaponType',''))
    else:
     text(c.get('foundType',''),39)
     if not c.get('foundType','').strip():raise ValueError('请填写找到类武器的具体类别')
     if c.get('foundType') not in FOUND_TYPES:raise ValueError('找到类武器类别不在内部名录中：'+c.get('foundType',''))
     if c['minimum']!=1:raise ValueError('找到类武器条件的次数只能为1')
 upgrade_internal(data)
 if not isinstance(data.get('internal'),dict):raise ValueError('内部检查表无效')
 for key,row in data['internal'].items():
  if row.get('id')!=key or not re.fullmatch(r'[a-z_]{1,80}',key):raise ValueError('内部检查编号无效')
  if type(row.get('enabled')) is not bool or type(row.get('show')) is not bool or row.get('category') not in ('auto','illegal','dark'):raise ValueError('内部检查设置无效')
  text(row.get('title',''),200);explanation(row.get('explanation','{message}'))
  if 'visibleCategory' in row and row['visibleCategory'] not in ('illegal','dark'):raise ValueError('可见异常的CE分类无效')
 if len(json.dumps(data,ensure_ascii=False).encode())>1500000:raise ValueError('规则配置超过1.5MB')
 return data
def save(data,expected):
 import msvcrt,time
 validate(data);p=path();p.parent.mkdir(parents=True,exist_ok=True)
 with LOCK,(p.parent/'rules.lock').open('a+b') as f:
  if f.tell()==0:f.write(b'0');f.flush()
  for _ in range(100):
   try:f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1);break
   except OSError:time.sleep(.02)
  else:raise ValueError('规则正在被其他程序保存，请稍后重试')
  try:
   old=load()
   if expected!=digest(old):raise ValueError('规则已在其他页面更新，请重新打开；未覆盖其修改')
   result=copy.deepcopy(data);result['revision']=int(old.get('revision',0))+1
   backup=p.parent/'backups';backup.mkdir(exist_ok=True)
   (backup/('decision-rules-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.json')).write_text(json.dumps(old,ensure_ascii=False,indent=2),'utf8')
   for stale in sorted(backup.glob('decision-rules-*.json'),key=lambda f:f.stat().st_mtime_ns,reverse=True)[5:]:
    try:stale.unlink()
    except OSError:pass
   import uuid
   tmp=p.with_suffix('.'+uuid.uuid4().hex+'.tmp')
   try:tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8');os.replace(tmp,p)
   finally:tmp.unlink(missing_ok=True)
   _cache.clear();return result
  finally:f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
