"""Pure battle-record decoding, without loading historical analysis snapshots."""
import struct,collections
from relic_legality import TEXT,PARAMS as PARAM
from legacy_versions import LEGACY_NO_RELIC_STATUS

def valid_group(data, offset):
 for j in range(6):
  a=struct.unpack_from('<7I',data,offset+j*28)
  if a[0]!=0xffffffff and not(a[0]>>24==128 and(a[0]&0x7fffffff)<3000000):return False
  if not all(v==0xffffffff or 0<=v<=10000000 for v in a[1:]):return False
 return True
unknown=collections.Counter()
def effect(v):
 if v in (0,0xffffffff):return ''
 row=PARAM.get(v,{})
 tid=row.get('attachTextId',v)
 name=TEXT.get('AttachEffectName.fmg',{}).get(str(tid))
 if not name:unknown[f'effect:{v}']+=1;return f'未映射效果ID {v}'
 name=name.replace('\n',' ').strip()
 # Numeric effects carry their displayed value in AttachEffectParam; the name
 # alone (e.g. "提升近战攻击力") loses the +15% / % suffix shown in game.
 value=row.get('displayedModifierValue') or 0
 if row.get('isNumericEffect') and value and not any(ch in name for ch in ('＋','+','%')):
  sign='-' if row.get('isDebuff') or value<0 else '+'
  suffix=f'{sign}{abs(value):g}' + ('%' if row.get('displayPercentageSymbol') else '')
  name+=suffix
 return name
def weapon_name(v):
 if v==0xffffffff:return '空槽'
 v=v&0x0fffffff;names=TEXT['WeaponName.fmg']
 for key in (v,v//100*100,v//10000*10000):
  if str(key) in names:return names[str(key)]+(f'+{v%100}' if v%100 else '')
 unknown[f'weapon:{v}']+=1;return f'未映射武器ID {v}'
def accessory(v):
 if v==0xffffffff:return ''
 v=v&0x0fffffff
 name=TEXT['AccessoryName.fmg'].get(str(v))
 if not name:unknown[f'accessory:{v}']+=1;return f'未映射护符ID {v}'
 return name
HERO=['未知','追踪者','守护者','铁之眼','女爵','无赖','复仇者','隐士','执行者','学者','送葬者']
def parse_payload(s,d):
 if len(s) not in (1728,1872):raise ValueError('不支持的战果摘要长度 '+str(len(s)))
 player_stride=(len(s)-96)//3
 weapon_stride=(player_stride-112)//6
 pair_valid=len(d)>=8 and struct.unpack_from('<I',s,12)[0]==struct.unpack_from('<I',d,4)[0]
 starts=[]
 result_version=struct.unpack_from('<I',d)[0]
 if pair_valid and result_version>=8:
  if result_version==8:
   p=8
   while p<=len(d)-168:
    if valid_group(d,p):starts.append(p);p+=168
    else:p+=1
  else:
   for p in range(len(d)-167):
    if d[p+3]==128 and valid_group(d,p) and(not starts or p>=starts[-1]+168):starts.append(p)
   if len(starts)==2 and d[-168:]==b'\xff'*168:starts.append(len(d)-168)
 # Solo/duo results may retain three tail groups with empty absent slots.
 if pair_valid and result_version>=8 and len(d)>=504:
  tail=[len(d)-504+j*168 for j in range(3)]
  if all(valid_group(d,p) for p in tail):starts=tail
 status='已提取' if len(starts)==3 and starts[-1]+168==len(d) else f'结果版本{result_version}未定位完整三组遗物'
 if pair_valid and result_version==7:status=LEGACY_NO_RELIC_STATUS
 if not pair_valid:status='摘要与详细结果的对局序号不一致，遗物已隔离，待核验'
 if status!='已提取':starts=[]
 players=[]
 for j in range(3):
  p=0x60+j*player_stride;idx=struct.unpack_from('<I',s,p)[0]
  name=s[p+4:p+36].decode('utf-16le',errors='replace').split('\0')[0]
  hero=struct.unpack_from('<H',s,p+38)[0]
  weapons=[]
  for slot in range(6):
   q=p+72+slot*weapon_stride
   vals=struct.unpack_from('<'+str(weapon_stride//4)+'I',s,q)
   weapons.append({'slot':slot+1,'id':vals[0],'skill_id':vals[1],'effects':list(vals[2:5]),'magic_ids':list(vals[5:7]),
      'variant_id':vals[11],'rarity_raw':s[q+30]})
  accessories=list(struct.unpack_from('<10I',s,p+player_stride-40))
  relics=[]
  if starts:
   for k in range(6):
    vals=list(struct.unpack_from('<7I',d,starts[j]+k*28))
    relics.append({'slot':k+1,'id':vals[0],'effects':vals[1:4],'curses':vals[4:7]})
  players.append({'seat':j+1,'roster_id':idx,'name':name,'hero':hero,'level':struct.unpack_from('<I',s,p+40)[0],
    'weapons':weapons,'accessories':accessories,'relics':relics,'relic_status':status})
 return players
