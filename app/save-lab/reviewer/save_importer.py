"""Read-only Nightreign backup parser; never writes to game files."""
from pathlib import Path
import collections,datetime,hashlib,json,struct,sys,zlib

LAB=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(LAB))
from nr_save_crypto import _decrypt_entry
from record_payload import parse_payload,TEXT,PARAM,effect,weapon_name,accessory,HERO,LEGACY_NO_RELIC_STATUS
from import_scope import eligible_summary,normalize as normalize_scope

ALIASES={'复仇者':'蜗','隐士':'隐','执行者':'执','追踪者':'追','女爵':'爵','学者':'学','送葬者':'修','无赖':'赖','守护者':'鹰','铁之眼':'眼'}
COLORS={1:'蓝',2:'绿',3:'红'}
MENU=json.loads((LAB/'game-menu-zhcn.json').read_text('utf8'))
BOSS_TEXT={**MENU['CL_MenuText.fmg'],**MENU['CL_MenuText_dlc01.fmg']}
import os
_excluded=Path(os.environ.get('NIGHTREIGN_MAIN_DATA',LAB/'merged'))/'excluded-matches.json'
if not _excluded.exists():_excluded=LAB/'merged/excluded-matches.json'
EXCLUDED={r['key'] for r in json.loads(_excluded.read_text('utf8'))}

def negative(v):return bool(PARAM.get(v,{}).get('isDebuff',6800000<=v<7000000))

def match_time(ft):
 try:return (datetime.datetime(1601,1,1)+datetime.timedelta(microseconds=ft//10)).isoformat(' ',timespec='milliseconds')
 except (OverflowError,ValueError):return ''
def clean(vs):return [v for v in vs if v not in (0,0xffffffff)]
def effects(vs,is_negative):return [effect(v) for v in clean(vs) if negative(v)==is_negative]

def convert_player(meta,p):
 role=HERO[p['hero']] if 0<p['hero']<len(HERO) else None
 if role not in ALIASES:raise ValueError('不支持的角色编号 '+str(p['hero']))
 weapons=[]
 for w in p['weapons']:
  name=weapon_name(w['id'])
  weapons.append({'slot':w['slot'],'name':name,'empty':name in ('徒手','空槽'),
   'skill':TEXT.get('ArtsName.fmg',{}).get(str(w['skill_id']),''),
   'spells':[TEXT.get('MagicName.fmg',{}).get(str(v),f'法术ID {v}') for v in clean(w['magic_ids'])],
   'positive':effects(w['effects'],False),'negative':effects(w['effects'],True),
   'positiveEffectIds':[v for v in clean(w['effects']) if not negative(v)],
   'negativeEffectIds':[v for v in clean(w['effects']) if negative(v)]})
 if p['relic_status']=='已提取':
  relics=[]
  for q in p['relics']:
   vs=q['effects']+q['curses']
   relics.append({'slot':q['slot'],'kind':'普通' if q['slot']<=3 else '深夜','unavailable':False,
    'empty':q['id']==0xffffffff,'positive':effects(vs,False),'negative':effects(vs,True),
    'rawItemId':q['id'],'itemId':q['id']&0x7fffffff,'positiveEffectIds':list(q['effects']),'negativeEffectIds':list(q['curses'])})
 elif p['relic_status']==LEGACY_NO_RELIC_STATUS:
  relics=[{'slot':i+1,'kind':'普通' if i<3 else '深夜','unavailable':True,'empty':False,'positive':[],'negative':[]} for i in range(6)]
 else:raise ValueError('在场玩家遗物未完整解析')
 talismans=[{'slot':i+1,'name':accessory(v),'text':TEXT.get('AccessoryInfo.fmg',{}).get(str(v&0x0fffffff),'')} for i,v in enumerate(p['accessories']) if v!=0xffffffff]
 return {'id':meta['key']+':'+str(p['seat']),'matchId':meta['key'],'seat':p['seat'],
  'rosterId':p['roster_id'],'color':COLORS[p['roster_id']],
  'identity':'本人' if p['seat']==1 else '队友','name':p['name'],'role':role,'alias':ALIASES[role],
  'date':meta['date'],'boss':meta['boss'],'depth':meta['depth'],'win':meta['win'],
  'mode':meta.get('mode',2),'modeName':meta.get('modeName','深夜'),'playerCount':meta.get('playerCount',3),
  'level':p['level'],'durationMs':meta.get('durationMs',round(meta['minutes']*60000)),'minutes':meta['minutes'],'baseTags':[],
  'weapons':weapons,'relics':relics,'talismans':talismans,'relicStatus':p['relic_status'],
  'variantStatus':'无','evidence':[],'approvalId':'','sourceSaveSha256':meta['sha256']}

def parse_backup(raw,limit=None,skip_matches=None,scope=None):
 if len(raw)>32_000_000 or len(raw)<512 or raw[:4]!=b'BND4':raise ValueError('不是受支持的 Nightreign PC 存档（BND4）')
 entries={}
 for ix in (10,12):
  size,_,offset=struct.unpack_from('<3i',raw,64+ix*32+8)
  if offset<512 or size<64 or size%16 or offset+size>len(raw):raise ValueError('存档目录长度或偏移无效')
  dec=bytes(_decrypt_entry(raw,offset,size))
  if len(dec)<32 or hashlib.md5(dec[4:-28]).digest()!=dec[-28:-12]:raise ValueError(f'存档第{ix}项校验失败，文件可能未写入完整')
  entries[ix]=dec
 sha=hashlib.sha256(raw).hexdigest()
 return parse_entries(entries[10],entries[12],sha,limit=limit,skip_matches=skip_matches,scope=scope)

def parse_entries(meta,result,sha,limit=None,skip_matches=None,scope=None):
 if limit is not None and (type(limit) is not int or not 1<=limit<=100):raise ValueError('最近场数应为1～100')
 skip_matches=set(skip_matches or ())
 rs=meta.find(b'RSCL');rb=result.find(b'RSLT')
 if rs<0 or rb<0:raise ValueError('未找到战果记录区域，存档格式可能已更新')
 layout=struct.unpack_from('<I',meta,rs+4)[0]
 counters=collections.Counter();issues=[];records=[];seen=set();invalid_ids=set()
 candidates=[]
 for i in range(100):
  s=meta[rs+20+i*1872:rs+20+(i+1)*1872]
  if len(s)!=1872:raise ValueError('战果摘要区域不完整')
  ft=struct.unpack_from('<Q',s,16)[0]
  if ft:candidates.append((ft,struct.unpack_from('<I',s,12)[0],i))
 counters['summarySlots']=len(candidates)
 selected=sorted(candidates,reverse=True)[:limit] if limit is not None else candidates
 counters['selectedSummarySlots']=len(selected)
 for _,_,i in selected:
  s=meta[rs+20+i*1872:rs+20+(i+1)*1872]
  if len(s)!=1872:raise ValueError('战果摘要区域不完整')
  ft=struct.unpack_from('<Q',s,16)[0]
  if not ft:continue
  issue_date=match_time(ft)
  summary_version=struct.unpack_from('<I',s,8)[0]
  if summary_version not in (7,8,9):
   counters['unsupportedSummary']+=1;issues.append({'slot':i,'date':issue_date,'reason':'不支持的摘要版本'});continue
  seq=struct.unpack_from('<I',s,12)[0];key=f'{ft}-{seq}'
  try:info,excluded=eligible_summary(s,scope)
  except ValueError as e:counters['skippedInvalid']+=1;issues.append({'slot':i,'matchId':key,'date':issue_date,'reason':str(e)});invalid_ids.add(key);continue
  if excluded:counters[excluded]+=1;continue
  if key in EXCLUDED:counters['previouslyExcluded']+=1;continue
  if key in skip_matches:counters['alreadyKnownSkipped']+=1;continue
  try:
   date=datetime.datetime(1601,1,1)+datetime.timedelta(microseconds=ft//10)
   if not 2000<=date.year<=2100:raise ValueError('记录时间异常')
   p=rb+20+i*0x8c04
   if result[p:p+4]!=b'DCX\0':raise ValueError('详细结果槽缺失')
   unc,comp=struct.unpack_from('>II',result,p+28)
   a=result.find(b'DCA\0',p+64,p+128)
   if a<0 or unc>1_000_000 or comp>0x8c04 or a+8+comp>p+0x8c04:raise ValueError('详细结果压缩块边界异常')
   counters['detailSlotsDecoded']+=1
   decoder=zlib.decompressobj();d=decoder.decompress(result[a+8:a+8+comp],1_000_001)
   if len(d)!=unc or not decoder.eof:raise ValueError('详细结果解压失败')
   if len(d)<8 or struct.unpack_from('<I',d,4)[0]!=seq:raise ValueError('摘要与详细结果的对局编号不一致')
   result_version=struct.unpack_from('<I',d)[0]
   players=[p for p in parse_payload(s,d) if p['seat'] in info['seats']]
   if result_version==7:
    if any(p['relic_status']!=LEGACY_NO_RELIC_STATUS for p in players):raise ValueError('旧版结果遗物状态异常')
   elif any(p['relic_status']!='已提取' or len(p['relics'])!=6 for p in players):raise ValueError('在场玩家遗物未完整解析')
   boss=s[54];everdark=s[55]
   if boss>=10 or everdark not in (0,1):raise ValueError('未知夜王或永夜标记')
   common={'key':key,'date':date.isoformat(' ',timespec='milliseconds'),'boss':('永夜' if everdark else '')+BOSS_TEXT[str(131050+boss)],'depth':info['depth'],
    'mode':info['mode'],'modeName':info['modeName'],'playerCount':info['playerCount'],'win':bool(s[52]),'durationMs':struct.unpack_from('<I',s,24)[0],'minutes':round(struct.unpack_from('<I',s,24)[0]/60000,3),'sha256':sha}
   people=[convert_player(common,p) for p in players]
   if summary_version<9:
    legacy={'summaryLayout':layout,'summaryVersion':summary_version,'resultVersion':result_version,
            'summarySlot':i,'resultSlot':i,'summaryStride':1872}
    for person in people:person['legacyFormat']=legacy
   if key in seen:counters['duplicateSlots']+=1;continue
   seen.add(key);records.extend(people);counters['eligibleMatches']+=1
   if result_version==7:counters['legacyNoRelicMatches']+=1
  except (ValueError,KeyError,struct.error,zlib.error,OverflowError) as e:
   counters['skippedInvalid']+=1;issues.append({'slot':i,'matchId':key,'date':issue_date,'reason':str(e)});invalid_ids.add(key)
 records.sort(key=lambda r:(r['date'],-r['seat']),reverse=True)
 return records,{'sha256':sha,**counters,'issues':issues,'invalidIds':sorted(invalid_ids)}

def validate_restored_records(records,require_complete=False):
 """Validate only raw appended records; manual decisions are validated separately."""
 if not isinstance(records,list) or len(records)>150000:raise ValueError('新增记录备份格式无效')
 groups=collections.defaultdict(list)
 for r in records:
  if not isinstance(r,dict):raise ValueError('新增记录格式无效')
  if r.get('role') not in ALIASES or r.get('alias')!=ALIASES[r['role']]:raise ValueError('新增记录角色无效')
  if type(r.get('seat')) is not int or r['seat'] not in (1,2,3) or r.get('identity')!=('本人' if r['seat']==1 else '队友'):raise ValueError('新增记录队伍位置无效')
  if not isinstance(r.get('matchId'),str) or not r['matchId'].replace('-','').isdigit() or r.get('id')!=r['matchId']+':'+str(r['seat']):raise ValueError('新增记录编号无效')
  if r.get('rosterId') not in COLORS or r.get('color')!=COLORS[r['rosterId']] or r.get('depth') not in ((1,2,3,4,5) if r.get('mode',2)==2 else (0,)) or type(r.get('win')) is not bool:raise ValueError('新增记录属性无效')
  legacy_no_relics=r.get('relicStatus')==LEGACY_NO_RELIC_STATUS
  for key in ('date','boss','name','relicStatus','variantStatus','approvalId'):
   if not isinstance(r.get(key),str):raise ValueError('新增记录文本无效')
  if not isinstance(r.get('minutes'),(int,float)) or not isinstance(r.get('level'),int):raise ValueError('新增记录等级或时长无效')
  tags=r.get('baseTags');proof=r.get('evidence')
  if not isinstance(tags,list) or len(tags)>20 or any(not isinstance(t,str) or not t.strip() or len(t)>40 or not t.endswith(r['alias']) for t in tags):raise ValueError('新增记录初始流派格式无效')
  if not isinstance(proof,list) or len(proof)>100 or any(not isinstance(e,dict) or e.get('tag') not in tags or not isinstance(e.get('rule'),str) or not isinstance(e.get('text'),str) for e in proof):raise ValueError('新增流派依据格式无效')
  version=r.get('classificationVersion')
  if version is not None and (not isinstance(version,str) or not version or len(version)>100):raise ValueError('流派规则版本无效')
  if (tags or proof) and not version:raise ValueError('自动流派记录缺少规则版本')
  for key in ('weapons','relics'):
   if not isinstance(r.get(key),list) or len(r[key])!=6 or any(not isinstance(x,dict) for x in r[key]) or [x.get('slot') for x in r[key]]!=list(range(1,7)):raise ValueError('新增配装槽位无效')
   for item in r[key]:
    for field in ('positive','negative'):
     if not isinstance(item.get(field),list) or any(not isinstance(t,str) for t in item[field]):raise ValueError('新增词条无效')
    if type(item.get('empty')) is not bool:raise ValueError('新增空槽标记无效')
    if key=='weapons' and (not all(isinstance(item.get(x),str) for x in ('name','skill')) or not isinstance(item.get('spells'),list) or any(not isinstance(x,str) for x in item['spells'])):raise ValueError('新增武器无效')
    if key=='relics':
     if legacy_no_relics:
      if item.get('unavailable') is not True or item.get('kind') not in ('普通','深夜') or item.get('positive') or item.get('negative'):raise ValueError('旧版遗物缺失标记无效')
     elif item.get('unavailable') is not False or item.get('kind') not in ('普通','深夜'):raise ValueError('遗物未完整解析')
  if not isinstance(r.get('talismans'),list) or any(not isinstance(t,dict) or not all(isinstance(t.get(k),str) for k in ('name','text')) for t in r['talismans']):raise ValueError('护符格式无效')
  groups[r['matchId']].append(r)
 for group in groups.values():
  if len({r['seat'] for r in group})!=len(group) or len({r['rosterId'] for r in group})!=len(group):raise ValueError('同一对局的人员位置重复')
  count=group[0].get('playerCount',3)
  if type(count) is not int or count not in (1,2,3) or any(r.get('playerCount',3)!=count or r.get('mode',2) not in (0,1,2) for r in group):raise ValueError('对局人数或模式无效')
  if require_complete and (len(group)!=count or not any(r['seat']==1 for r in group)):raise ValueError('存档解析必须完整包含本场在场玩家')
  if len({(r['date'],r['boss'],r['depth'],r['win']) for r in group})!=1:raise ValueError('三人对局信息不一致')
 return records
