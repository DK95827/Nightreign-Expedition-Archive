"""User-maintained Steam account list shared with the P2P overlay."""
import contextlib,datetime,functools,json,os,re,socket,tempfile,threading,urllib.request,urllib.error,urllib.parse,xml.etree.ElementTree as ET
from pathlib import Path

LOCK=threading.RLock()
BASE=76561197960265728
from ce_labels import PRIORITY,LABELS
_override=None

def select_store(module):
 global _override
 root=module.PARENT_LIBRARY or module
 _override=None if root.DB.parent.absolute()==(root.ROOT/'data').absolute() else root.DB.parent/'players.json'

def path():
 return Path(os.environ['NIGHTREIGN_PLAYER_LIBRARY']) if os.environ.get('NIGHTREIGN_PLAYER_LIBRARY') else _override or Path(os.environ['LOCALAPPDATA'])/'NightreignShared/players.json'

@functools.lru_cache(maxsize=4)
def _account_notes_snapshot(filename,mtime,size):
 data=json.loads(Path(filename).read_text(encoding='utf-8-sig'))
 players=data.get('players',{});prefs=data.get('accountPreferences',{})
 return {sid:prefs.get(sid,{}).get('notes',players.get(sid,{}).get('notes','')) for sid in set(players)|set(prefs)}

def account_notes():
 # One JSON read per published revision, rather than one per queue row.
 p=path()
 try:stat=p.stat()
 except FileNotFoundError:return {}
 return _account_notes_snapshot(str(p),stat.st_mtime_ns,stat.st_size)

def steam_id(value):
 text=str(value).strip().replace('\\','')
 if re.fullmatch(r'\d{17}',text):sid=text
 else:
  url=urllib.parse.urlsplit(text if '://' in text else 'https://'+text)
  if url.scheme not in ('http','https') or url.hostname not in ('steamcommunity.com','www.steamcommunity.com') or url.username or url.port not in (None,80,443):raise ValueError('请输入 SteamID64 或 steamcommunity.com 个人主页链接')
  match=re.fullmatch(r'/profiles/(\d{17})/?',url.path)
  if not match:raise ValueError('自定义主页请先点击“解析账号”')
  sid=match[1]
 if not BASE<int(sid)<BASE+2**32:raise ValueError('不是有效的个人 SteamID64')
 return sid

def resolve(value):
 try:
  sid=steam_id(value)
  return {'steamId':sid,'profileUrl':'https://steamcommunity.com/profiles/'+sid+'/'}
 except ValueError:pass
 text=str(value).strip().replace('\\','')
 url=urllib.parse.urlsplit(text if '://' in text else 'https://'+text)
 if url.scheme not in ('http','https') or url.hostname not in ('steamcommunity.com','www.steamcommunity.com') or url.username or url.port not in (None,80,443):raise ValueError('仅接受 Steam 社区个人主页')
 match=re.fullmatch(r'/id/([A-Za-z0-9_-]{1,80})/?',url.path)
 if not match:raise ValueError('个人主页地址格式不正确')
 alias=match[1];base='https://steamcommunity.com/id/'+alias+'/'
 errors=[]
 # Use only official, target-specific profile data. g_steamID is the signed-in
 # viewer and must never be used to identify the owner of the visited page.
 for endpoint,kind in [(base+'?xml=1','xml'),(base,'html'),(base+'?xml=1','xml')]:
  request=urllib.request.Request(endpoint,headers={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) NightreignLocalReview/1.0','Accept':'application/xml,text/xml,text/html;q=0.9,*/*;q=0.8'})
  try:
   with urllib.request.urlopen(request,timeout=5) as response:
    if hasattr(response,'geturl'):
     final=urllib.parse.urlsplit(response.geturl())
     if final.scheme!='https' or final.hostname not in ('steamcommunity.com','www.steamcommunity.com'):raise ValueError('Steam响应跳转到了非官方页面，未采用其账号数据')
    raw=response.read(2000001)
   if len(raw)>2000000:raise ValueError('Steam资料响应过大，未完成解析')
   if kind=='xml':
    profile=ET.fromstring(raw)
    if profile.tag!='profile' or not profile.findtext('steamID64'):raise ValueError('Steam XML没有返回有效的个人资料，可能是暂时限制或主页不存在')
    sid=steam_id(profile.findtext('steamID64'));name=profile.findtext('steamID','')
   else:
    page=raw.decode('utf-8','replace');start=re.search(r'\bg_rgProfileData\s*=\s*',page)
    if not start:raise ValueError('Steam备用网页未包含可核实的目标账号')
    profile=json.JSONDecoder().raw_decode(page[start.end():])[0]
    if not isinstance(profile,dict):raise ValueError('Steam备用网页的资料格式不正确')
    target=urllib.parse.urlsplit(profile.get('url',''))
    sid=steam_id(profile.get('steamid',''))
    if target.hostname not in ('steamcommunity.com','www.steamcommunity.com') or target.path.rstrip('/').casefold() not in ('/id/'+alias.casefold(),'/profiles/'+sid):raise ValueError('Steam备用页面资料与输入主页不一致，未采用其账号数据')
    name=profile.get('personaname','')
   return {'steamId':sid,'name':str(name)[:120],'profileUrl':'https://steamcommunity.com/profiles/'+sid+'/'}
  except urllib.error.HTTPError as e:errors.append('Steam返回HTTP '+str(e.code)+('（请求过于频繁）' if e.code==429 else ''))
  except (TimeoutError,socket.timeout):errors.append('连接Steam超时')
  except urllib.error.URLError as e:errors.append('连接Steam超时' if isinstance(e.reason,(TimeoutError,socket.timeout)) else '无法连接Steam（网络、代理或证书问题）')
  except OSError:errors.append('读取Steam响应时连接中断')
  except ET.ParseError:errors.append('Steam XML接口未返回有效XML')
  except (ValueError,TypeError) as e:errors.append(str(e))
 raise ValueError('无法解析Steam自定义主页：'+'；'.join(dict.fromkeys(errors))+'。已尝试官方XML及备用网页，可稍后重试或直接填写17位SteamID64。')

def _read():
 p=path()
 if not p.exists():return {'schemaVersion':1,'revision':0,'players':{}}
 data=json.loads(p.read_text(encoding='utf-8-sig'))
 if data.get('schemaVersion')!=1 or not isinstance(data.get('players'),dict):raise ValueError('玩家库格式异常，未覆盖原文件')
 # Fold the cancelled automatic subtype into its parent without touching notes.
 for section in ('players','manualPlayers','recordSources'):
  for row in data.get(section,{}).values():
   if row.get('ceKind')=='order':row['ceKind']='illegal'
   if row.get('status')=='order':row['status']='illegal'
   if row.get('label')=='乱序CE':row['label']='非法CE'
   for source in row.get('sourceRecords',[]):
    if source.get('ceKind')=='order':source['ceKind']='illegal'
 return data

@contextlib.contextmanager
def locked():
 import msvcrt,time
 p=path();p.parent.mkdir(parents=True,exist_ok=True)
 with LOCK,(p.parent/'players.lock').open('a+b') as f:
  if f.tell()==0:f.write(b'0');f.flush()
  for attempt in range(100):
   try:f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1);break
   except OSError:
    if attempt==99:raise ValueError('玩家库正在保存，请重试')
    time.sleep(.02)
  try:yield
  finally:f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)

def all_ce_kinds(row):
 values=list(row.get('ceKinds',[])) if isinstance(row.get('ceKinds'),list) else []
 values+=[row.get('ceKind',row.get('status',''))]
 values+=[r.get('ceKind',r.get('status','')) for r in row.get('sourceRecords',[]) if isinstance(r,dict)]
 return sorted({('illegal' if k=='order' else k) for k in values if k in PRIORITY or k=='order'},key=lambda k:-PRIORITY[k])

def _payload_rows(data):
 rows=[]
 for sid,row in data['players'].items():
  prefs=data.get('accountPreferences',{}).get(sid,{})
  from ce_marking import filter_kind
  sources=[{**r,'ceKind':filter_kind(r.get('ceKind',''),manual=bool(r.get('manualCe')))} for r in row.get('sourceRecords',[])]
  sources=[r for r in sources if r['ceKind']]
  manual=data.get('manualPlayers',{}).get(sid,{})
  kinds=sorted(set(all_ce_kinds(manual)+[r['ceKind'] for r in sources]+(all_ce_kinds(row) if not row.get('sourceRecords') and not manual else [])),key=lambda k:-PRIORITY[k])
  strongest=max(kinds,key=PRIORITY.get,default='')
  if not kinds and not prefs.get('notes',row.get('notes','')).strip():continue
  rows.append({**row,'ceKind':strongest,'label':LABELS.get(strongest,''),'ceKinds':kinds,'sourceRecords':sources,'sourceCount':len(sources),'notes':prefs.get('notes',row.get('notes',''))})
 for sid,prefs in data.get('accountPreferences',{}).items():
  if sid not in data['players'] and prefs.get('notes','').strip():
   rows.append({'steamId':sid,'name':prefs.get('name',''),'notes':prefs['notes'],'enabled':prefs.get('enabled',True),'status':'','ceKind':'','ceKinds':[],'label':'','profileUrl':'https://steamcommunity.com/profiles/'+sid+'/','sourceCount':0,'sourceRecords':[]})
 return sorted(rows,key=lambda p:(-PRIORITY.get(p.get('ceKind',''),0),p.get('updated',''),p['steamId']))

def payload():
 with LOCK:data=_read()
 return {'players':_payload_rows(data),'revision':data['revision'],'path':str(path())}

def _prepare(data):
 if 'manualPlayers' not in data:data['manualPlayers']={sid:dict(row) for sid,row in data['players'].items()}
 data.setdefault('recordSources',{})
 data.setdefault('accountPreferences',{});data.setdefault('suppressedAccounts',{})

def _source_token(sources):return sorted((r['source'],r['ceKind']) for r in sources)

def _materialize(data):
 previous=data['players'];result={};groups={}
 for source,row in data['recordSources'].items():groups.setdefault(row['steamId'],[]).append({**row,'source':source})
 for sid in set(data['manualPlayers'])|set(groups):
  manual=data['manualPlayers'].get(sid);sources=sorted(groups.get(sid,[]),key=lambda r:(r.get('date',''),r['source']),reverse=True)
  if not manual and data['suppressedAccounts'].get(sid)==[list(x) for x in _source_token(sources)]:continue
  kinds=[r['ceKind'] for r in sources]+(all_ce_kinds(manual) if manual else [])
  kind=max(kinds,key=PRIORITY.__getitem__);old=previous.get(sid,{})
  prefs=data['accountPreferences'].get(sid,{})
  row=dict(manual) if manual else {'steamId':sid,'name':prefs.get('name',sources[0].get('name','')),'enabled':prefs.get('enabled',old.get('enabled',True)),'notes':prefs.get('notes',old.get('notes','')),'profileUrl':'https://steamcommunity.com/profiles/'+sid+'/'}
  row.update(status='illegal' if kind=='illegal' else 'ce',ceKind=kind,ceKinds=sorted(set(kinds),key=lambda k:-PRIORITY[k]),label=LABELS[kind],sourceCount=len(sources),sourceRecords=sources)
  stamp=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='microseconds');row['created']=old.get('created',row.get('created',stamp));row['updated']=old.get('updated',row.get('updated',stamp))
  if row!=old:row['updated']=stamp
  result[sid]=row
 data['players']=result

def reconcile_sources(sources):
 with locked():
  data=_read();before=json.dumps(data,sort_keys=True,ensure_ascii=False);_prepare(data);data['recordSources']=sources;_materialize(data)
  changed=json.dumps(data,sort_keys=True,ensure_ascii=False)!=before
  if changed:_write(data)
 return {'changed':changed,'players':len(data['players'])}

def _write(data):
 p=path();p.parent.mkdir(parents=True,exist_ok=True)
 if len(json.dumps(data,ensure_ascii=False).encode('utf-8'))>15000000:raise ValueError('玩家库超过15MB，请减少备注或账号数量')
 if p.exists():
  backups=p.parent/'backups';backups.mkdir(exist_ok=True)
  (backups/('players-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.json')).write_bytes(p.read_bytes())
  for old in sorted(backups.glob('players-*.json'),key=lambda f:f.stat().st_mtime_ns,reverse=True)[5:]:
   try:old.unlink()
   except OSError:pass
 data['revision']+=1
 fd,tmp=tempfile.mkstemp(prefix='players-',suffix='.tmp',dir=p.parent)
 try:
  with os.fdopen(fd,'w',encoding='utf-8') as f:json.dump(data,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
  os.replace(tmp,p)
 finally:
  if os.path.exists(tmp):os.unlink(tmp)

def account_note(sid, value=None, base=None):
 sid=steam_id(sid)
 with locked():
  data=_read();_prepare(data)
  row=data['players'].get(sid,{})
  current=data['accountPreferences'].get(sid,{}).get('notes',row.get('notes',''))
  if value is not None:
   if not isinstance(value,str) or len(value)>4000:raise ValueError('玩家标注最多4000字')
   if base is not None and base!=current and value!=current:raise ValueError('这个账号的标注已在其他页面修改，请刷新后重试；当前输入尚未清除')
   if value!=current:
    data['accountPreferences'].setdefault(sid,{})['notes']=value
    if sid in data['manualPlayers']:data['manualPlayers'][sid]['notes']=value
    _materialize(data);_write(data)
   current=value
  return dict(steamId=sid,notes=current,revision=data['revision'])

def merge_account_notes(source, target):
 if not source or not target or source==target:return
 source,target=steam_id(source),steam_id(target)
 with locked():
  data=_read();_prepare(data)
  def note(sid):return data['accountPreferences'].get(sid,{}).get('notes',data['players'].get(sid,{}).get('notes',''))
  before=note(target);combined=' '.join(dict.fromkeys((note(source)+' '+before).split()))
  if len(combined)>4000:raise ValueError('两个账号的合并标注超过4000字，请先缩短标注')
  if combined!=before:
   data['accountPreferences'].setdefault(target,{})['notes']=combined
   if target in data['manualPlayers']:data['manualPlayers'][target]['notes']=combined
   _materialize(data);_write(data)

def _validate(item):
 if not isinstance(item,dict):raise ValueError('玩家条目必须是对象')
 sid=steam_id(item.get('steamId',''));kinds=all_ce_kinds(item)
 supplied=item.get('ceKind',item.get('status',''))
 if supplied and supplied not in PRIORITY and supplied!='order':raise ValueError('CE标签无效')
 if type(item.get('enabled',True)) is not bool:raise ValueError('启用状态无效')
 for key,limit in (('name',120),('notes',4000)):
  if not isinstance(item.get(key,''),str) or len(item.get(key,''))>limit:raise ValueError('昵称或标注过长')
 kind=kinds[0] if kinds else ''
 return {'steamId':sid,'name':item.get('name','').strip(),'status':'illegal' if kind=='illegal' else 'ce' if kind else '', 'ceKind':kind,'ceKinds':kinds,'enabled':item.get('enabled',True),'notes':item.get('notes',''),'profileUrl':'https://steamcommunity.com/profiles/'+sid+'/'}

def save(item):
 row=_validate(item)
 with locked():
  data=_read();_prepare(data);old=data['players'].get(row['steamId'],{});stamp=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='microseconds')
  row.update(created=old.get('created',stamp),updated=stamp)
  if not row['ceKind']:
   data['accountPreferences'].setdefault(row['steamId'],{}).update({key:row[key] for key in ('name','notes','enabled')})
   if not item.get('preferencesOnly'):data['manualPlayers'].pop(row['steamId'],None)
  elif item.get('preferencesOnly'):
   updates={key:row[key] for key in ('enabled','name','notes') if key in item}
   if row['steamId'] in data['manualPlayers']:data['manualPlayers'][row['steamId']].update(updates)
   else:data['accountPreferences'].setdefault(row['steamId'],{}).update(updates)
  else:data['manualPlayers'][row['steamId']]=row;data['suppressedAccounts'].pop(row['steamId'],None)
  _materialize(data);_write(data)
 return next((r for r in _payload_rows(data) if r['steamId']==row['steamId']),row)

def delete(sid):
 sid=steam_id(sid)
 with locked():
  data=_read()
  if sid not in data['players']:
   if not data.get('accountPreferences',{}).get(sid,{}).get('notes'):raise ValueError('该账号不在玩家库中')
   data['accountPreferences'][sid]['notes']='';_write(data);return {'deleted':True,'steamId':sid}
  _prepare(data);data['manualPlayers'].pop(sid,None);sources=[{**row,'source':key} for key,row in data['recordSources'].items() if row['steamId']==sid];data['suppressedAccounts'][sid]=[list(x) for x in _source_token(sources)];data['players'].pop(sid,None);_write(data)
 return {'deleted':True,'steamId':sid}

def import_players(items,selection=None):
 if not isinstance(items,list) or len(items)>50000:raise ValueError('玩家记录格式无效或超过50000条')
 if selection is not None:
  if not isinstance(selection,dict) or not isinstance(selection.get('ceKinds',[]),list) or not isinstance(selection.get('notes',[]),list):raise ValueError('导入选择无效')
  allowed_kinds=selection.get('ceKinds',[]);allowed_notes=selection.get('notes',[])
  if any(k not in PRIORITY for k in allowed_kinds) or any(not isinstance(t,str) or len(t)>4000 for t in allowed_notes):raise ValueError('导入标签无效')
  allowed_kinds=set(allowed_kinds);allowed_notes=set(allowed_notes)
 rows=[]
 for item in items:
  row=_validate(item)
  if selection is not None:
   row['ceKinds']=[k for k in row['ceKinds'] if k in allowed_kinds]
   row['ceKind']=row['ceKinds'][0] if row['ceKinds'] else ''
   row['status']='illegal' if row['ceKind']=='illegal' else 'ce' if row['ceKind'] else ''
   row['notes']=' '.join(dict.fromkeys(token for token in row['notes'].split() if token in allowed_notes))
  if row['ceKinds'] or row['notes'].strip():rows.append(row)
 if len({p['steamId'] for p in rows})>10000:raise ValueError('一次最多导入10000个不同账号')
 with locked():
  data=_read();_prepare(data);stamp=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='microseconds');before={r['steamId'] for r in _payload_rows(data)};touched=set()
  for row in rows:
   sid=row['steamId'];old=data['players'].get(sid,{});manual=data['manualPlayers'].get(sid,{})
   prefs=data['accountPreferences'].setdefault(sid,{})
   notes=' '.join(dict.fromkeys((prefs.get('notes',old.get('notes',''))+' '+row['notes']).split()))
   if len(notes)>4000:raise ValueError('合并后的玩家标注超过4000字')
   prefs['notes']=notes;prefs.setdefault('name',manual.get('name') or old.get('name') or row['name']);prefs.setdefault('enabled',old.get('enabled',row['enabled']))
   kinds=sorted(set(all_ce_kinds(manual)+row['ceKinds']),key=lambda k:-PRIORITY[k])
   if kinds:
    kind=kinds[0];data['manualPlayers'][sid]={**row,'ceKind':kind,'ceKinds':kinds,'status':'illegal' if kind=='illegal' else 'ce','notes':notes,'name':prefs['name'],'enabled':prefs['enabled'],'created':old.get('created',stamp),'updated':stamp};data['suppressedAccounts'].pop(sid,None)
   touched.add(sid)
  if touched:_materialize(data);_write(data)
 return {'imported':len(touched),'added':len(touched-before),'merged':len(touched&before),'ignored':len(items)-len(rows)}

@functools.lru_cache(maxsize=4)
def _record_notes_snapshot(filename,mtime,size):
 data=json.loads(Path(filename).read_text(encoding='utf-8-sig'))
 return {rid:row.get('notes','') for rid,row in data.get('recordNotes',{}).items() if row.get('notes')}

def record_notes():
 p=path()
 try:stat=p.stat()
 except FileNotFoundError:return {}
 return _record_notes_snapshot(str(p),stat.st_mtime_ns,stat.st_size)

def record_note(rid,value=None,base=None):
 rid=str(rid).split('::')[-1]
 if not rid or len(rid)>150:raise ValueError('记录编号无效')
 with locked():
  data=_read();current=data.get('recordNotes',{}).get(rid,{}).get('notes','')
  if value is not None:
   if not isinstance(value,str) or len(value)>4000:raise ValueError('玩家标注最多4000字')
   if base is not None and base!=current and value!=current:raise ValueError('这条玩家标注已在其他页面修改，请刷新后重试；当前输入保留')
   if value!=current:
    data.setdefault('recordNotes',{})[rid]={'notes':value};_write(data)
   current=value
  return {'recordId':rid,'notes':current,'revision':data['revision']}

def merge_record_note(rid,sid):
 if not sid:return
 rid=str(rid).split('::')[-1];sid=steam_id(sid)
 with locked():
  data=_read();pending=data.get('recordNotes',{}).get(rid)
  if pending is None:return
  _prepare(data);old=data['accountPreferences'].get(sid,{}).get('notes',data['players'].get(sid,{}).get('notes',''))
  combined=' '.join(dict.fromkeys((old+' '+pending.get('notes','')).split()))
  if len(combined)>4000:raise ValueError('合并后的玩家标注超过4000字')
  data['accountPreferences'].setdefault(sid,{})['notes']=combined
  if sid in data['manualPlayers']:data['manualPlayers'][sid]['notes']=combined
  data['recordNotes'].pop(rid,None);_materialize(data);_write(data)

def discard_record_notes(record_ids):
 with locked():
  data=_read();notes=data.get('recordNotes',{});changed=False
  for rid in record_ids:
   if rid in notes:notes.pop(rid);changed=True
  if changed:_write(data)
