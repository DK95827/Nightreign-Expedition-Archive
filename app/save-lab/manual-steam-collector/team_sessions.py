"""Extract the previously validated quick-match session lobby from WebIO parts."""
import base64,collections,hashlib,json,struct,zlib
MAX_BODY=16*1024*1024

def objects(body):
 if len(body)>MAX_BODY:return
 if body.startswith(b'\x1f\x8b'):
  decoder=zlib.decompressobj(31);body=decoder.decompress(body,MAX_BODY+1)
  if len(body)>MAX_BODY or not decoder.eof:return
 try:text=body.decode('utf-8-sig')
 except UnicodeError:return
 decoder=json.JSONDecoder();position=0
 for _ in range(2000):
  starts=[p for p in (text.find('{',position),text.find('[',position)) if p>=0]
  if not starts:return
  start=min(starts)
  try:value,end=decoder.raw_decode(text,start)
  except ValueError:position=start+1;continue
  yield value;position=end

def lobby(value):
 if not isinstance(value,str) or len(value)>4096:return None
 try:data=base64.b64decode(value,validate=True)
 except (ValueError,TypeError):return None
 if len(data)!=150 or struct.unpack_from('<I',data)[0]!=2:return None
 number=struct.unpack_from('<Q',data,52)[0]
 if number>>56!=1 or number>>52&15!=8 or not (number>>32&0xfffff)&0x40000 or not number&0xffffffff:return None
 return str(number)

def extract(parts):
 grouped=collections.defaultdict(bytearray);times={}
 for part in parts:
  key=str(part['requestId']);data=base64.b64decode(part['dataBase64'],validate=True)
  if len(data)!=int(part['length']) or len(grouped[key])+len(data)>MAX_BODY:continue
  grouped[key].extend(data);times[key]=part.get('time')
 found=[]
 for key,body in grouped.items():
  for obj in objects(bytes(body)):
   if not isinstance(obj,dict) or obj.get('type')!='ResponsePollingParams':continue
   value=obj.get('value')
   if not isinstance(value,dict):continue
   rows=value.get('accept_quick_match')
   if not isinstance(rows,list):continue
   for row in rows:
    if not isinstance(row,dict) or not isinstance(row.get('accept_message'),dict):continue
    blob=row['accept_message'].get('session_info');number=lobby(blob)
    if number:found.append({'lobbyId':number,'signature':hashlib.sha256(blob.encode()).hexdigest(),'receivedAt':times[key],'source':'ResponsePollingParams.accept_quick_match.accept_message.session_info'})
 return found
