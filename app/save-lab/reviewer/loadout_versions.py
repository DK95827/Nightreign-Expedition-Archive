"""Keep maximal, real per-player loadouts without multiplying match statistics."""
import copy,hashlib,json,struct,unicodedata

FIELDS=('weapons','relics','talismans')

def ensure(module):
 with module.connect() as c:
  c.execute('CREATE TABLE IF NOT EXISTS loadout_versions (record_id TEXT NOT NULL,signature TEXT NOT NULL,payload TEXT NOT NULL,is_primary INTEGER NOT NULL,source TEXT NOT NULL,PRIMARY KEY(record_id,signature))')
  c.execute('CREATE TABLE IF NOT EXISTS imported_match_payloads (match_id TEXT NOT NULL,signature TEXT NOT NULL,PRIMARY KEY(match_id,signature))')

def missing(v):return v is None or v=='' or v==0xffffffff
def text(v):return unicodedata.normalize('NFKC',str(v)).strip()
def subset(a,b):
 if isinstance(a,dict):return isinstance(b,dict) and all(k in b and subset(v,b[k]) for k,v in a.items())
 if isinstance(a,list):
  if not isinstance(b,list):return False
  return len(a)<=len(b) and all(subset(x,b[i]) for i,x in enumerate(a))
 return text(a)==text(b)

def shape(record):
 result={}
 for field in FIELDS:
  slots={}
  for index,item in enumerate(record.get(field,[]),1):
   if item.get('empty') or item.get('unavailable'):continue
   keys={'weapons':('name','skill','spells','positive','negative'),'relics':('itemId','kind','positive','negative','positiveEffectIds','negativeEffectIds'),'talismans':('name','text')}[field]
   values={}
   for key in keys:
    value=item.get(key)
    if isinstance(value,list):
     value=({str(i):v for i,v in enumerate(value) if not missing(v) and v!=0} if key.endswith('EffectIds') else [v for v in value if not missing(v) and v!=0])
    if not missing(value) and value not in ([],{}):values[key]=value
   if values:slots[str(item.get('slot',index))]=values
  result[field]=slots
 return result

def snapshot(record):return {field:copy.deepcopy(record.get(field,[])) for field in FIELDS}
def signature(record):return hashlib.sha256(json.dumps(shape(record),ensure_ascii=False,sort_keys=True).encode()).hexdigest()

def reduce_versions(records):
 """Discard only a snapshot contained by another; never synthesize a loadout."""
 result=[]
 for row in records:
  candidate=shape(row)
  if any(subset(candidate,shape(old)) for old in result):continue
  result=[old for old in result if not subset(shape(old),candidate)];result.append(row)
 return result

def choices(module,record):
 with module.connect() as c:rows=c.execute('SELECT * FROM loadout_versions WHERE record_id=? ORDER BY is_primary DESC,signature',(record['id'],)).fetchall()
 return [dict(json.loads(r['payload']),key=r['signature'],primary=bool(r['is_primary'])) for r in rows] or [dict(snapshot(record),key=signature(record),primary=True)]

def would_change(module,record):
 old=module.BYID.get(record['id'])
 return bool(old and not any(subset(shape(record),shape(v)) for v in choices(module,old)))

def register(module,records,source=''):
 changed=set();improved=set()
 for incoming in records:
  old=module.BYID.get(incoming['id'])
  if old is None:continue
  versions=choices(module,old);primary=next((v for v in versions if v.get('primary')),versions[0])
  reduced=reduce_versions(versions+[snapshot(incoming)])
  if {signature(v) for v in versions}=={signature(v) for v in reduced}:continue
  selected=next((v for v in reduced if subset(shape(primary),shape(v))),reduced[0])
  if signature(selected)!=signature(primary):improved.add(old['id'])
  with module.connect() as c:
   c.execute('DELETE FROM loadout_versions WHERE record_id=?',(old['id'],))
   for v in reduced:c.execute('INSERT INTO loadout_versions VALUES (?,?,?,?,?)',(old['id'],signature(v),json.dumps(snapshot(v),ensure_ascii=False),int(v is selected),source))
  changed.add(old['id'])
 return changed,improved

def attach(module,records,ids=None):
 with module.connect() as c:rows=c.execute('SELECT * FROM loadout_versions ORDER BY is_primary DESC,signature').fetchall()
 grouped={}
 for row in rows:
  if row['record_id'] in records and (ids is None or row['record_id'] in ids):grouped.setdefault(row['record_id'],[]).append(row)
 for rid,versions in grouped.items():
  r=records[rid];primary=next((q for q in versions if q['is_primary']),versions[0]);payload=json.loads(primary['payload'])
  if signature(r)!=signature(payload):r.pop('relicAudit',None);r.pop('illegalCe',None)
  steam_id=r.get('steamId','');r.update(payload);module.enrich_record(r);r['steamId']=steam_id
  r['loadoutVersions']=[dict(json.loads(q['payload']),key=q['signature'],primary=bool(q['is_primary'])) for q in versions]
  r['loadoutVersionKey']=primary['signature'];r['loadoutVersionCount']=len(versions)

def fingerprints(raw):
 """Hash compressed result slots, so unchanged matches need no full decoding."""
 from legacy_parser import decrypt_entries
 meta,result=decrypt_entries(raw);rs=meta.find(b'RSCL');rb=result.find(b'RSLT')
 if rs<0 or rb<0:return {}
 layouts={}
 for stride in (1728,1872):
  rows=[]
  for i in range(100):
   s=meta[rs+20+i*stride:rs+20+(i+1)*stride]
   if len(s)<56:continue
   version,seq,ft=struct.unpack_from('<IIQ',s,8)
   if version in (7,8,9) and 125911584000000000<=ft<157469184000000000:rows.append((i,s,f'{ft}-{seq}'))
  layouts[stride]=rows
 rows=max(layouts.values(),key=len);found={}
 for i,s,mid in rows:
  start=rb+20+i*0x8c04;block=result[start:start+0x8c04]
  if block[:4]!=b'DCX\0':continue
  size=struct.unpack_from('>I',block,32)[0];off=block.find(b'DCA\0',64,128)
  if off<0 or size>0x8c04 or off+8+size>len(block):continue
  found[mid]=hashlib.sha256(s+block[:off+8+size]).hexdigest()
 return found

def unchanged(module,current):
 with module.connect() as c:known={(r['match_id'],r['signature']) for r in c.execute('SELECT * FROM imported_match_payloads')}
 return {mid for mid,sig in current.items() if (mid,sig) in known}

def remember(module,current,match_ids):
 with module.connect() as c:
  for mid in match_ids:
   if mid in current:c.execute('INSERT OR IGNORE INTO imported_match_payloads VALUES (?,?)',(mid,current[mid]))

def select(record,key):
 if not key:return record
 version=next((v for v in record.get('loadoutVersions',[]) if v['key']==key),None)
 if version is None:raise ValueError('该配装版本不存在，请刷新记录')
 result=copy.deepcopy(record);result.update(snapshot(version));result['loadoutVersionKey']=key;result.pop('relicAudit',None)
 return result

def backup_data(module):
 with module.connect() as c:rows=c.execute('SELECT * FROM loadout_versions ORDER BY record_id,is_primary DESC,signature').fetchall()
 grouped={}
 for r in rows:grouped.setdefault(r['record_id'],[]).append(dict(json.loads(r['payload']),primary=bool(r['is_primary'])))
 return [{'id':rid,'versions':items} for rid,items in grouped.items()]

def validate_backup(items,records):
 from save_importer import validate_restored_records
 if not isinstance(items,list) or len(items)>len(records):raise ValueError('配装版本备份格式无效')
 validated=[];seen=set()
 for entry in items:
  if not isinstance(entry,dict) or entry.get('id') not in records or entry['id'] in seen:raise ValueError('配装版本人员编号无效')
  seen.add(entry['id']);values=entry.get('versions')
  if not isinstance(values,list) or not 1<=len(values)<=1000 or sum(v.get('primary') is True for v in values if isinstance(v,dict))!=1:raise ValueError('配装版本必须包含唯一默认版本')
  for v in values:
   if not isinstance(v,dict) or any(not isinstance(v.get(k),list) for k in FIELDS):raise ValueError('配装版本装备结构无效')
   record={**records[entry['id']],**snapshot(v)};validate_restored_records([record])
   validated.append((entry['id'],signature(v),json.dumps(snapshot(v),ensure_ascii=False),int(v.get('primary') is True),'backup'))
 return validated
