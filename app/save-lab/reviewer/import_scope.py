"""Shared import eligibility for manual, recent and automatic archival."""
import struct

DEFAULT = {'modes': ['normal', 'deep'], 'playerCounts': [1, 2, 3]}

def normalize(value=None):
 value=DEFAULT if value is None else value
 if not isinstance(value,dict):raise ValueError('导入范围格式无效')
 modes=value.get('modes',DEFAULT['modes']);counts=value.get('playerCounts',DEFAULT['playerCounts'])
 if not isinstance(modes,list) or not modes or any(x not in ('normal','deep') for x in modes):raise ValueError('至少选择一种模式：普通或深夜')
 if not isinstance(counts,list) or not counts or any(type(x) is not int or x not in (1,2,3) for x in counts):raise ValueError('至少选择一种对局人数：1、2或3人')
 return {'modes':[x for x in ('normal','deep') if x in modes],'playerCounts':[x for x in (1,2,3) if x in counts]}

def record_mode(record):
 return 'deep' if record.get('mode',2 if record.get('depth',0)>0 else 1)==2 else 'normal'

def accepts(record,scope=None,count=None):
 scope=normalize(scope)
 return record_mode(record) in scope['modes'] and (count if count is not None else record.get('playerCount',3)) in scope['playerCounts']

def summary_metadata(summary):
 stride=(len(summary)-96)//3;mode=summary[53]
 if mode not in (0,1,2):raise ValueError('未知出击模式')
 if mode==2 and summary[76] not in (1,2,3,4,5):raise ValueError('深夜深度无效')
 seats=[];colors=[]
 for j in range(3):
  pos=96+j*stride;color=struct.unpack_from('<I',summary,pos)[0]
  if color not in (1,2,3):continue
  hero=struct.unpack_from('<H',summary,pos+38)[0]
  if hero not in range(1,11):raise ValueError('在场玩家的角色编号无效')
  seats.append(j+1);colors.append(color)
 if not seats or 1 not in seats or len(set(colors))!=len(colors):raise ValueError('对局人员或颜色位置无效')
 return {'mode':mode,'modeName':'深夜' if mode==2 else '普通','depth':summary[76] if mode==2 else 0,'playerCount':len(seats),'seats':seats}

def eligible_summary(summary,scope=None):
 info=summary_metadata(summary);scope=normalize(scope)
 if record_mode(info) not in scope['modes']:return info,'notDeep'
 if info['playerCount'] not in scope['playerCounts']:return info,'notThreePlayers'
 return info,None
