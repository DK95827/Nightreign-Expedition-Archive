"""Build a reviewable matrix seed and compact stacking metadata, without editing user rules."""
import collections,contextlib,hashlib,json,sqlite3
from pathlib import Path
import ce_library
from relic_legality import PARAMS,effect_name

ROOT=Path(__file__).resolve().parents[2]
DATA=Path(__file__).resolve().parent/'data'
ALIASES={'复仇者':'蜗','隐士':'隐','执行者':'执','追踪者':'追','女爵':'爵','学者':'学','送葬者':'修','无赖':'赖','守护者':'鹰','铁之眼':'眼'}

def target(row):
 n=row['name'].split('｜')[-1];role=row['role']
 for word,label in [('卡利亚剑','迅剑'),('结晶人','爆散'),('挖石','挖石'),('荆棘','荆棘'),('辉剑','辉剑'),('重力','重力'),('隐形','隐形'),('巨人火焰','巨人火'),('狩猎神祇','狩猎神祇'),('王城古龙','雷枪'),('癫火','癫火'),('黄金律法','黄金律法'),('龙飨','龙飨')]:
  if word in n:return [label]
 if '野兽' in n:return ['兽爪']
 if n.startswith(('物理战技','属性战技')):return ['战技']+(['大弓'] if '大弓' in n else [])
 if n.startswith('非战技物理·'):
  weapon=n.split('·')[-1];weapon={'拳头':'拳套','曲剑':'小曲','槌':'小槌','斧':'小斧','特大武器':'特大'}.get(weapon,weapon)
  if role=='追踪者' and weapon=='大剑':return ['跳劈']
  if role=='无赖' and weapon=='特大':return ['蓄力']
  return [weapon]
 for word,label in [('垃圾王','垃圾王'),('防反','防反'),('太奶','太奶'),('特大蓄力','蓄力'),('短剑重演','短剑'),('壶人','壶'),('毒弓','弓')]:
  if word in n:return [label]
 if n=='肉鸟':return ['肉']
 if n=='肉追':return ['肉']
 if n=='拳头肉赖':return ['肉','拳套']
 # User mapping confirmed: frozen hooked-club Wylder belongs to skill Wylder.
 if '冻折钩棒' in n:return ['战技']
 raise ValueError(n)

def build():
 with contextlib.closing(sqlite3.connect(ce_library.db_path().as_uri()+'?mode=ro',uri=True)) as c:
  c.row_factory=sqlite3.Row
  rows=[{**dict(r),**json.loads(r['payload'])} for r in c.execute('SELECT * FROM build_presets WHERE deleted=0 ORDER BY role,name,id')]
 grants=set();migration=[]
 for role in ALIASES:
  rs=[r for r in rows if r['role']==role]
  for mode,field in [('normal','normalPositive'),('deep','deepPositive')]:
   common=set.intersection(*(set(r[field]) for r in rs))
   grants.update((e,mode,role,'*') for e in common)
   for r in rs:
    labels=target(r)
    grants.update((e,mode,role,label) for e in set(r[field])-common for label in labels)
 for r in rows:migration.append({'id':r['id'],'name':r['name'],'role':r['role'],'styles':target(r),'effects':{'normal':r['normalPositive'],'deep':r['deepPositive']},'status':'已映射' if target(r) else '待分配'})
 seed={'schemaVersion':1,'revision':0,'enabled':True,'settings':{'officialConflicts':True,'requireThree':True},
       'cells':[{'effectId':e,'mode':m,'role':r,'style':s,'allow':True} for e,m,r,s in sorted(grants)],
       'stackOverrides':{},'migration':migration}
 from effective_additions import apply
 seed=apply(seed)
 (DATA/'effective-rules-default.json').write_text(json.dumps(seed,ensure_ascii=False,indent=2),'utf8')
 # The 170 MB SpEffect file is read only during export. Runtime needs this
 # compact evidence, rather than a second copy of the entire regulation.
 sp_path=ROOT/'sinner-lab/data/SpEffectParam.json'
 sp={r['ID']:r for r in json.loads(sp_path.read_text('utf-8-sig'))}
 profiles={}
 for eid,param in PARAMS.items():
  if param.get('isDebuff'):continue
  passive=[sp[x] for k in ('passiveSpEffectId_1','passiveSpEffectId_2','passiveSpEffectId_3','onHitSpEffect') if (x:=param.get(k,-1)) in sp]
  permanent=sp.get(param.get('permanentSpEffectId'),{})
  groups=[];proof=[];once=False
  if param.get('exclusivityId',-1)>0:groups.append('exclusive:'+str(param['exclusivityId']));proof.append('AttachEffectParam.exclusivityId='+str(param['exclusivityId']))
  if any(r.get('weaponTypeDiscovery',-1)>=0 for r in passive):groups.append('weapon_discovery');proof.append('SpEffectParam.weaponTypeDiscovery；找到类仅第一条生效（用户确认）')
  if permanent.get('saveCategory')==9:groups.append('counter:'+str(permanent['ID']));once=True;proof.append('permanentSpEffectId='+str(permanent['ID'])+'；saveCategory=9，事件计数效果不因重复携带多计')
  if param.get('isStrongestEffect'):once=True;proof.append('AttachEffectParam.isStrongestEffect=1')
  if passive and all(r.get('spCategory')!=10 for r in passive):once=True;proof.append('同一SpEffect实例；全部直接效果spCategory≠10（代码资料对照）')
  if any(r.get('wepTypeTriggerCount',0)>=3 for r in passive):once=True;proof.append('三把武器触发效果，同效果重复无收益（外部实测补充）')
  if any(r.get('additionalCharacterSkillUse',0)>0 for r in passive):groups.append('extra_skill_uses:'+str(next((k for k in ALIASES if '【'+k+'】' in effect_name(eid)),'all')));proof.append('额外技艺次数重复无收益（外部实测补充）')
  identity=tuple(r['ID'] for r in passive) or (eid,)
  if once:groups.append('copy:'+','.join(map(str,identity)))
  role=next((r for r in ALIASES if '【'+r+'】' in effect_name(eid)),None)
  if not proof:proof.append('无整套互斥组；直接SpEffect可重复持有（spCategory=10）' if passive else '尚无直接效果证据')
  profiles[str(eid)]={'groups':groups,'known':bool(passive or permanent or groups),'role':role,'evidence':proof,
                      'compatibilityId':param.get('compatibilityId',-1),'passiveSpEffectIds':list(identity)}
 meta={'schemaVersion':1,'regulationVersion':'10350000','attachSha256':hashlib.sha256((ROOT/'relic-lab/data/AttachEffectParam.json').read_bytes()).hexdigest(),
       'sources':['本地AttachEffectParam、SpEffectParam','https://github.com/DankYeeter/Nightreign-Helper/blob/main/nrplanner/stacking.py','https://github.com/DankYeeter/Nightreign-Helper/blob/main/nrplanner/model.py'],
       'note':'compatibilityId只用于单颗生成，不用于整套生效；互斥按用户要求保留先出现者。条件词条按潜在有效计，不要求战斗中当前已触发。',
       'effects':profiles}
 (DATA/'effect-activation.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),'utf8')
 print(json.dumps({'presets':len(rows),'mapped':sum(bool(r['styles']) for r in migration),'unassigned':[r for r in migration if not r['styles']],
                   'matrixCells':len(seed['cells']),'profiles':len(profiles),'unknownProfiles':sum(not p['known'] for p in profiles.values())},ensure_ascii=False))

if __name__=='__main__':build()
