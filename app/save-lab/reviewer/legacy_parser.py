"""Read-only battle records from legacy-layout saves. Never changes a source save."""
import collections,datetime,hashlib,struct,zlib
from save_importer import _decrypt_entry,parse_payload,convert_player,BOSS_TEXT,LEGACY_NO_RELIC_STATUS,match_time
from import_scope import eligible_summary

def decrypt_entries(raw):
 if not 512<=len(raw)<=32_000_000 or raw[:4]!=b'BND4':raise ValueError('不是PC BND4存档')
 entries={}
 for ix in (10,12):
  size,_,offset=struct.unpack_from('<3i',raw,64+ix*32+8)
  if offset<512 or size<64 or size%16 or offset+size>len(raw):raise ValueError('存档目录边界异常')
  dec=bytes(_decrypt_entry(raw,offset,size))
  if hashlib.md5(dec[4:-28]).digest()!=dec[-28:-12]:raise ValueError('存档校验失败')
  entries[ix]=dec
 return entries[10],entries[12]

def parse_legacy_backup(raw,limit=None,skip_matches=None,scope=None):
 meta,result=decrypt_entries(raw)
 return parse_legacy_entries(meta,result,hashlib.sha256(raw).hexdigest(),limit=limit,skip_matches=skip_matches,scope=scope)

def parse_legacy_entries(meta,result,sha,limit=None,skip_matches=None,scope=None):
 if limit is not None and (type(limit) is not int or not 1<=limit<=100):raise ValueError('最近场数应为1～100')
 skip_matches=set(skip_matches or ())
 rs=meta.find(b'RSCL');rb=result.find(b'RSLT')
 if rs<0 or rb<0:raise ValueError('未找到战果区域')
 layout=struct.unpack_from('<I',meta,rs+4)[0]
 if layout not in (2,3):raise ValueError('未知RSCL布局版本 '+str(layout))
 # RSCL's own version stays 2 across both layouts. Its total chunk size also
 # includes variable data, so neither can identify the summary stride.
 def layout_score(stride):
  count=0
  for i in range(100):
   start=rs+20+i*stride
   if start+stride>len(meta):continue
   sv,seq,ft=struct.unpack_from('<IIQ',meta,start+8)
   if sv in (7,8,9) and seq<10_000_000 and 125911584000000000<=ft<157469184000000000 and meta[start+52] in (0,1) and meta[start+53] in (0,1,2) and meta[start+54]<10 and meta[start+55] in (0,1):count+=1
  return count
 scores={s:layout_score(s) for s in (1728,1872)}
 if not max(scores.values()) or len(set(scores.values()))==1:raise ValueError('无法唯一识别旧/新摘要步长 '+str(scores))
 stride=max(scores,key=scores.get)
 counters=collections.Counter();issues=[];records=[];details=collections.defaultdict(list);invalid_ids=set()
 selected=None
 if limit is not None:
  slots=[]
  for i in range(100):
   pos=rs+20+i*stride
   if pos+stride<=len(meta):
    sv,seq,ft=struct.unpack_from('<IIQ',meta,pos+8)
    if ft:slots.append((ft,seq,i))
  selected=sorted(slots,reverse=True)[:limit]
  counters['selectedSummarySlots']=len(selected)
  wanted={i for ft,seq,i in selected if f'{ft}-{seq}' not in skip_matches}

 # Only inflate full detail payloads whose sequence belongs to a new eligible match.
 wanted_sequences=set()
 for index in ([q[2] for q in selected] if selected is not None else range(100)):
  s=meta[rs+20+index*stride:rs+20+(index+1)*stride]
  if len(s)!=stride:continue
  sv,seq,ft=struct.unpack_from('<IIQ',s,8)
  if not ft or f'{ft}-{seq}' in skip_matches:continue
  try:info,excluded=eligible_summary(s,scope)
  except ValueError:continue
  if excluded:continue
  wanted_sequences.add(seq)

 for index in range(100):
  if not wanted_sequences:break
  if selected is not None and index not in wanted:continue
  p=rb+20+index*0x8c04
  if result[p:p+4]!=b'DCX\0':continue
  try:
   unc,comp=struct.unpack_from('>II',result,p+28);a=result.find(b'DCA\0',p+64,p+128)
   if a<0 or unc>1_000_000 or comp>0x8c04 or a+8+comp>p+0x8c04:raise ValueError('压缩块边界异常')
   prefix=zlib.decompressobj().decompress(result[a+8:a+8+comp],8)
   if len(prefix)<8 or struct.unpack_from('<I',prefix,4)[0] not in wanted_sequences:continue
   counters['detailSlotsDecoded']+=1
   decoder=zlib.decompressobj();d=decoder.decompress(result[a+8:a+8+comp],1_000_001)
   if len(d)!=unc or not decoder.eof or len(d)<8:raise ValueError('详细结果解压异常')
   pv,seq=struct.unpack_from('<II',d);details[seq].append((index,pv,d))
  except (ValueError,struct.error,zlib.error) as e:issues.append({'resultSlot':index,'reason':str(e)})
 for index in ([t[2] for t in selected] if selected is not None else range(100)):
  s=meta[rs+20+index*stride:rs+20+(index+1)*stride]
  if len(s)!=stride:raise ValueError('摘要区域不完整')
  sv,seq,ft=struct.unpack_from('<IIQ',s,8)
  if not ft:continue
  issue_date=match_time(ft)
  if sv not in (7,8,9):counters['unsupportedSummary']+=1;continue
  counters['summarySlots']+=1
  key=f'{ft}-{seq}'
  try:info,excluded=eligible_summary(s,scope)
  except ValueError as e:counters['skippedInvalid']+=1;issues.append({'slot':index,'matchId':key,'date':issue_date,'reason':str(e)});invalid_ids.add(key);continue
  if excluded:counters[excluded]+=1;continue
  if key in skip_matches:counters['alreadyKnownSkipped']+=1;continue
  try:
   candidates=details.get(seq,[])
   same_slot=[x for x in candidates if x[0]==index]
   if len(same_slot)==1:candidate=same_slot[0]
   elif len(candidates)==1:candidate=candidates[0]
   else:raise ValueError('未找到唯一的同序号详细结果')
   detail_slot,pv,d=candidate
   if pv not in (7,8,9):raise ValueError('旧结果版本'+str(pv)+'暂不支持')
   players=[p for p in parse_payload(s,d) if p['seat'] in info['seats']]
   if pv==7:
    if any(p['relic_status']!=LEGACY_NO_RELIC_STATUS for p in players):raise ValueError('旧版结果遗物状态异常')
   elif any(p['relic_status']!='已提取' or len(p['relics'])!=6 for p in players):raise ValueError('在场玩家遗物未完整解析')
   date=datetime.datetime(1601,1,1)+datetime.timedelta(microseconds=ft//10)
   if not 2000<=date.year<=2100:raise ValueError('记录时间异常')
   if s[54]>=10 or s[55] not in (0,1):raise ValueError('夜王或永夜标记异常')
   common={'key':key,'date':date.isoformat(' ',timespec='milliseconds'),'boss':('永夜' if s[55] else '')+BOSS_TEXT[str(131050+s[54])],
    'depth':info['depth'],'mode':info['mode'],'modeName':info['modeName'],'playerCount':info['playerCount'],'win':bool(s[52]),'durationMs':struct.unpack_from('<I',s,24)[0],'minutes':round(struct.unpack_from('<I',s,24)[0]/60000,3),'sha256':sha}
   people=[convert_player(common,p) for p in players]
   if sv<9:
    for r in people:r['legacyFormat']={'summaryLayout':layout,'summaryVersion':sv,'resultVersion':pv,'summarySlot':index,'resultSlot':detail_slot,'summaryStride':stride}
   if pv==7:counters['legacyNoRelicMatches']+=1
   records.extend(people);counters['eligibleMatches']+=1
   if detail_slot!=index:counters['repairedSlotPairs']+=1
  except (ValueError,KeyError,struct.error,zlib.error,OverflowError) as e:
   counters['skippedInvalid']+=1;issues.append({'slot':index,'matchId':key,'date':issue_date,'reason':str(e)});invalid_ids.add(key)
 return records,{'sha256':sha,'summaryLayout':layout,'summaryStride':stride,'strideScores':scores,**counters,'issues':issues,'invalidIds':sorted(invalid_ids)}
