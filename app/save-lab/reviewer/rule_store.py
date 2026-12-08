"""Shared, versioned user rules. Atomic JSON writes; no executable expressions."""
import contextlib,contextvars,copy,datetime,functools,hashlib,json,os,re,threading
from pathlib import Path
LOCK=threading.RLock();_cache={};_preview=contextvars.ContextVar('decision_rules_preview',default=None)
SEED=Path(__file__).parent/'data/decision-rules-default.json'
ROLES=['复仇者','隐士','执行者','追踪者','女爵','学者','送葬者','无赖','守护者','铁之眼']
@functools.lru_cache(maxsize=1)
def defaults():
 data=json.loads(SEED.read_text('utf8'));upgrade_policy(data['policy']);upgrade_internal(data);return data
def path():
 if os.environ.get('NIGHTREIGN_RULES_FILE'):return Path(os.environ['NIGHTREIGN_RULES_FILE'])
 parent=Path(os.environ['NIGHTREIGN_SHARED_CE_DB']).parent if os.environ.get('NIGHTREIGN_SHARED_CE_DB') else Path(os.environ['LOCALAPPDATA'])/'NightreignShared'
 return parent/'decision-rules.json'
def upgrade_policy(policy):
 if 'outputRules' not in policy:
  names=policy.get('magic',[])
  policy['outputRules']=[{'enabled':True,'roles':['女爵'],'whenAny':[name+'爵' for name in names],'action':'remove','from':tag,'to':''} for tag in ('法爵','通用法爵')] if names else []
 policy.pop('magic',None)
 return policy

def upgrade_internal(data):
 for key,title in [('missing_paired_negative','正面词条对应槽缺少必需负面'),('unexpected_paired_negative','无需负面的正面词条对应槽出现负面')]:
  data.setdefault('internal',{}).setdefault(key,{'id':key,'title':title,'enabled':True,'category':'illegal','show':True,'explanation':'{message}'})
 visible={'positive_count','mutually_exclusive','positive_order','visible_missing_negative','visible_positive_count','visible_negative_count','ordinary_negative','positive_in_negative','negative_in_positive'}
 # One-time adoption of the agreed visible/internal policy; later user edits remain editable.
 if data.get('visibilityPolicyVersion',0)<2:
  for key,row in data.get('internal',{}).items():
   if key in ('positive_in_negative','negative_in_positive'):row['category']='illegal'
   if key in ('missing_negative','excess_negative'):row['category']='dark'
   if key=='missing_negative':row['visibleCategory']='illegal'
  data['visibilityPolicyVersion']=2
 dynamic={'duplicate_effect','positive_count','missing_negative'}
 for key,row in data.get('internal',{}).items():
  if row.get('category')!='auto':continue
  row['category']='illegal' if key in visible else 'dark'
  if key in dynamic:row.update(category='dark',visibleCategory='illegal')
 return data

def load():
 if _preview.get() is not None:return _preview.get()
 p=path()
 try:stat=p.stat();key=(str(p),stat.st_mtime_ns,stat.st_size)
 except FileNotFoundError:return defaults()
 with LOCK:
  if key not in _cache:
   data=json.loads(p.read_text('utf-8-sig'));validate(data);_cache.clear();_cache[key]=data
  return _cache[key]
@contextlib.contextmanager
def preview(config):
 validate(config);token=_preview.set(config)
 try:yield
 finally:_preview.reset(token)

def digest(data):return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
def version(section):
 data=load();part={k:data[k] for k in ('styles','policy')} if section=='styles' else data['internal']
 original={k:defaults()[k] for k in ('styles','policy')} if section=='styles' else defaults()['internal']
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
 if not isinstance(data,dict) or data.get('schemaVersion')!=1:raise ValueError('规则配置格式不正确')
 if not isinstance(data.get('styles'),dict) or not 1<=len(data['styles'])<=800:raise ValueError('流派规则数量应为1～800')
 for key,row in data['styles'].items():
  if not re.fullmatch(r'[A-Za-z0-9_-]{1,50}',key) or row.get('id')!=key:raise ValueError('规则编号无效或重复')
  text(row.get('label',''),39)
  if not row.get('label','').strip():raise ValueError('流派名称不能为空')
  explanation(row.get('description',''))
  if type(row.get('enabled')) is not bool or type(row.get('onlyEmpty')) is not bool:raise ValueError('启用／仅补空应为开关')
  if type(row.get('order')) is not int or not -100000<=row['order']<=100000:raise ValueError('执行顺序无效')
  if row.get('join') not in ('all','any'):raise ValueError('条件关系应为全部或任一')
  if not isinstance(row.get('roles'),list) or any(r not in ROLES for r in row['roles']):raise ValueError('角色范围无效')
  for name in ('bosses','names','excludeTags'):words(row.get(name,[]))
  if row.get('kind','conditions') not in ('conditions','first_found'):raise ValueError('未知流派规则类型')
  if row.get('kind')=='first_found':
   words(row.get('foundTypes',[]))
   if any(len(v)>39 for v in row.get('foundTypes',[])):raise ValueError('武器类别名称过长')
   if not isinstance(row.get('foundAliases',{}),dict) or not isinstance(row.get('foundOverrides',{}),dict) or not isinstance(row.get('suppressFound',{}),dict):raise ValueError('找到类映射无效')
  conditions=row.get('conditions',[])
  if not isinstance(conditions,list) or len(conditions)>24:raise ValueError('一条规则最多24个条件')
  for c in conditions:
   if c.get('kind') not in ('terms','weapon'):raise ValueError('未知条件类型')
   if type(c.get('minimum')) is not int or not 1<=c['minimum']<=99:raise ValueError('次数必须为1～99')
   text(c.get('name',''),300)
   if c['kind']=='terms':
    if c.get('source') not in ('全部','遗物','武器','护符','装备') or c.get('mode') not in ('total','any'):raise ValueError('词条来源／计数方式无效')
    words(c.get('words',[]))
    if any(s not in ('direct_hp','physical_dr2') for s in c.get('specials',[])):raise ValueError('特殊匹配类型无效')
    if not c.get('words') and not c.get('specials'):raise ValueError('至少填写一个关键词')
   else:
    for name in ('nameContains','skill','weaponType'):text(c.get(name,''),120)
    if c.get('weaponType','') not in ('','大剑'):raise ValueError('当前武器类型识别支持大剑；其他类型可用名称条件')
 upgrade_internal(data)
 if not isinstance(data.get('internal'),dict):raise ValueError('内部检查表无效')
 for key,row in data['internal'].items():
  if row.get('id')!=key or not re.fullmatch(r'[a-z_]{1,80}',key):raise ValueError('内部检查编号无效')
  if type(row.get('enabled')) is not bool or type(row.get('show')) is not bool or row.get('category') not in ('auto','illegal','dark'):raise ValueError('内部检查设置无效')
  text(row.get('title',''),200);explanation(row.get('explanation','{message}'))
  if 'visibleCategory' in row and row['visibleCategory'] not in ('illegal','dark'):raise ValueError('可见异常的CE分类无效')
 policy=data.get('policy')
 if not isinstance(policy,dict):raise ValueError('标签输出设置无效')
 words(policy.get('dropped',[]));upgrade_policy(policy)
 if not isinstance(policy.get('outputRules'),list) or len(policy['outputRules'])>300:raise ValueError('标签替换与排除规则最多300条')
 for row in policy['outputRules']:
  if not isinstance(row,dict) or type(row.get('enabled')) is not bool or row.get('action') not in ('remove','replace'):raise ValueError('标签处理动作无效')
  if not isinstance(row.get('roles'),list) or any(r not in ROLES for r in row['roles']):raise ValueError('标签处理角色无效')
  words(row.get('whenAny',[]));text(row.get('from',''),40);text(row.get('to',''),40)
  if not row.get('from','').strip() or row['action']=='replace' and not row.get('to','').strip():raise ValueError('请填写要处理的标签和替换后的标签')
 # Read old exports, but do not preserve the retired confirmation configuration.
 policy.pop('autoConfirmRoles',None);policy.pop('autoConfirmExtra',None)
 policy.pop('aliases',None);policy.pop('roleLabelOverrides',None)
 for row in data['styles'].values():
  if row.get('kind')!='first_found':continue
  for key,value in row.get('foundAliases',{}).items():text(key,39);text(value,39)
  for key,values in row.get('suppressFound',{}).items():text(key,40);words(values)
  for role,overrides in row.get('foundOverrides',{}).items():
   if role not in ROLES or not isinstance(overrides,dict):raise ValueError('找到类角色替换无效')
   for word,entry in overrides.items():
    text(word,39)
    if not isinstance(entry,dict):raise ValueError('找到类替换项无效')
    text(entry.get('label',''),39);explanation(entry.get('description',''))
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,50}',entry.get('ruleId','F01')):raise ValueError('找到类说明编号无效')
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
   import uuid
   tmp=p.with_suffix('.'+uuid.uuid4().hex+'.tmp')
   try:tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8');os.replace(tmp,p)
   finally:tmp.unlink(missing_ok=True)
   _cache.clear();return result
  finally:f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
