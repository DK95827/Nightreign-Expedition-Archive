"""Choose verified pre/post-DLC layouts without tying format to library names."""
import hashlib,struct
from legacy_parser import decrypt_entries,parse_legacy_entries
from save_importer import parse_entries

def parse_backup(raw,limit=None,skip_matches=None,scope=None):
 meta,result=decrypt_entries(raw);rs=meta.find(b'RSCL')
 if rs<0:raise ValueError('未找到战果摘要')
 def candidates(stride):
  rows=[]
  for index in range(100):
   start=rs+20+index*stride
   if start+stride>len(meta):continue
   version,seq,ft=struct.unpack_from('<IIQ',meta,start+8)
   if version in (7,8,9) and seq<10000000 and 125911584000000000<=ft<157469184000000000 and meta[start+53] in (0,1,2):rows.append((version,seq,ft,index))
  return rows
 layouts={s:candidates(s) for s in (1728,1872)};sha=hashlib.sha256(raw).hexdigest()
 if not any(layouts.values()):return [],{'sha256':sha,'issues':[],'summarySlots':0,'detailSlotsDecoded':0,'detectedFormat':'empty'}
 stride=max(layouts,key=lambda s:len(layouts[s]))
 if len(layouts[1728])==len(layouts[1872]):raise ValueError('无法唯一确认战果摘要格式')
 modern=stride==1872 and any(row[0]>=9 for row in layouts[stride])
 if modern:records,report=parse_entries(meta,result,sha,limit=limit,skip_matches=skip_matches,scope=scope)
 else:records,report=parse_legacy_entries(meta,result,sha,limit=limit,skip_matches=skip_matches,scope=scope)
 report['detectedFormat']='current' if modern else 'legacy'
 return records,report
