"""Ephemeral previews; only explicit selection commits change a library."""
import collections,hashlib,re,threading,time,uuid
from libraries import main,context

LOCK=threading.RLock()
CACHE=collections.OrderedDict()
TTL=3600
PREVIEW_SESSIONS=collections.OrderedDict()
SESSION_TTL=7200
SESSION_LIMIT=32
SESSION_ID=re.compile(r'[A-Za-z0-9_-]{16,64}')

def _session_key(root,target_id,value):
 if not isinstance(value,str) or not SESSION_ID.fullmatch(value):return None
 return (str(root.DB.absolute()),target_id,value)

def _session_seen(key,sha):
 if not key:return {},False
 now=time.monotonic()
 with LOCK:
  for old,entry in list(PREVIEW_SESSIONS.items()):
   if now-entry['created']>SESSION_TTL:PREVIEW_SESSIONS.pop(old,None)
  entry=PREVIEW_SESSIONS.get(key)
  if not entry:
   entry={'created':now,'files':set(),'signatures':{}}
   PREVIEW_SESSIONS[key]=entry
   while len(PREVIEW_SESSIONS)>SESSION_LIMIT:PREVIEW_SESSIONS.popitem(last=False)
  return {match_id:set(signatures) for match_id,signatures in entry['signatures'].items()},sha in entry['files']

def _session_commit(key,sha,fingerprints):
 if not key:return
 with LOCK:
  entry=PREVIEW_SESSIONS.get(key)
  if not entry:
   entry={'created':time.monotonic(),'files':set(),'signatures':{}}
   PREVIEW_SESSIONS[key]=entry
  entry['files'].add(sha)
  for match_id,signature in fingerprints.items():entry['signatures'].setdefault(match_id,set()).add(signature)

def _cache_preview(token,entry):
 with LOCK:
  now=time.monotonic()
  for old,item in list(CACHE.items()):
   if now-item['created']>TTL:CACHE.pop(old,None)
  CACHE[token]=entry

def preview(module,raw,filename,target_id,session=None,source_path=None):
 root=main(module)
 if len(raw)>32000000:raise ValueError('单份存档上限32MB')
 target=context(root,target_id)
 sha=hashlib.sha256(raw).hexdigest()
 session_key=_session_key(root,target_id,session)
 seen,duplicate=_session_seen(session_key,sha)
 if duplicate:
  return {'duplicate':True,'filename':filename,'targetLibrary':target_id,'targetLibraryName':target.LIBRARY_TITLE,'matches':[],
   'report':{'sha256':sha,'skippedInvalid':0,'issues':[],'invalidIds':[]},'expiresInSeconds':TTL}
 from save_importer import validate_restored_records
 from auto_save_parser import parse_backup
 from delivery_config import get_import_config
 scope=get_import_config(root)['scope']
 payload_fingerprints={}
 try:
  from loadout_versions import fingerprints
  payload_fingerprints=fingerprints(raw)
 except Exception:payload_fingerprints={}
 skip_matches={match_id for match_id,signature in payload_fingerprints.items() if session_key and signature in seen.get(match_id,set())}
 records,report=parse_backup(raw,scope=scope,skip_matches=skip_matches);validate_restored_records(records,require_complete=True)
 grouped={}
 for row in records:grouped.setdefault(row['matchId'],[]).append(row)
 with root.LOCK,target.LOCK,target.connect() as c:
  excluded={r['match_id'] for r in c.execute('SELECT match_id FROM excluded_matches')}
  excluded_ids={r['id'] for r in c.execute('SELECT id FROM excluded_records')};known=set(target.BYID)
 matches=[]
 from loadout_versions import would_change
 for mid,people in grouped.items():
  row=people[0];player_rows=[]
  for r in people:
   is_excluded=mid in excluded or r['id'] in excluded_ids
   player_rows.append({'id':r['id'],'name':r['name'],'role':r['role'],'identity':r['identity'],
    'isNew':not is_excluded and r['id'] not in known,
    'isNewVersion':not is_excluded and r['id'] in known and would_change(target,r),
    'excluded':is_excluded})
  fresh=sum(p['isNew'] for p in player_rows)
  new_versions=sum(p['isNewVersion'] for p in player_rows)
  matches.append({'newVersions':new_versions,'matchId':mid,'date':row['date'],'boss':row['boss'],'depth':row['depth'],'modeName':row.get('modeName','深夜'),'playerCount':row.get('playerCount',3),'win':row['win'],'minutes':row['minutes'],'newPeople':fresh,
   'status':'可导入' if fresh else '可补充配装版本' if new_versions else '此前已排除' if any(p['excluded'] for p in player_rows) else '库中已存在',
   'players':player_rows})
 matches.sort(key=lambda r:(r['date'],r['matchId']),reverse=True);token=uuid.uuid4().hex
 steam_snapshot=None
 if matches:
  try:
   from import_steam_sync import capture_snapshot
   steam_snapshot=capture_snapshot(raw)
  except Exception:pass
 candidates=[r['matchId'] for r in matches if not (r['newPeople'] or r['newVersions'])]
 counts={}
 if candidates and steam_snapshot:
  try:
   from import_steam_sync import pending_steam_counts_from_snapshot
   counts=pending_steam_counts_from_snapshot(module,steam_snapshot,target_id,candidates)
  except Exception:
   counts={}
 for row in matches:
  count=counts.get(row['matchId'],0)
  row['needsSteamSync']=count>0
  row['missingSteamIds']=count
 if matches:
  entry={'root':str(root.DB.absolute()),'target':target_id,'filename':filename,'source_path':source_path or filename,'parsed':(records,report),'scope':scope,'created':time.monotonic(),'session':session_key[2] if session_key else None,'sha':sha,'payload_fingerprints':payload_fingerprints,'steam_snapshot':steam_snapshot,'match_ids':[row['matchId'] for row in matches]}
  _cache_preview(token,entry)
 _session_commit(session_key,sha,payload_fingerprints)
 return {'token':token,'filename':filename,'targetLibrary':target_id,'targetLibraryName':target.LIBRARY_TITLE,'matches':matches,'report':report,'expiresInSeconds':TTL}

def commit(module,item,port=None):
 if not isinstance(item,dict) or not isinstance(item.get('token'),str):raise ValueError('导入预览编号无效')
 selected=item.get('matchIds')
 if not isinstance(selected,list) or not selected or len(selected)>100 or any(not isinstance(x,str) for x in selected):raise ValueError('请勾选1～100场对局')
 auto=item.get('autoSteamSync',False)
 if type(auto) is not bool:raise ValueError('SteamID 自动补全选项格式无效')
 include_deleted=item.get('includeDeleted',False)
 if type(include_deleted) is not bool:raise ValueError('以前已删除对局的导入选项格式无效')
 sync_ids=item.get('autoSteamSyncMatchIds',selected)
 if not isinstance(sync_ids,list) or any(not isinstance(x,str) for x in sync_ids) or not set(sync_ids)<=set(selected):raise ValueError('SteamID 自动补全对局格式无效')
 root=main(module)
 with LOCK:
  entry=CACHE.get(item['token'])
  if not entry or entry['root']!=str(root.DB.absolute()) or time.monotonic()-entry['created']>TTL:raise ValueError('存档预览已过期，请重新选择文件预览')
 if not set(selected)<=set(entry.get('match_ids') or []):raise ValueError('所选对局不在这份存档预览中，请重新预览')
 with root.LOCK:
  target=context(root,entry['target'])
  with target.LOCK:
   match_rows=[];record_rows=[]
   if include_deleted:
    parsed_records=(entry.get('parsed') or ([],{}))[0]
    selected_set=set(selected)
    record_ids={record['id'] for record in parsed_records if record.get('matchId') in selected_set}
    match_marks=','.join('?' for _ in selected)
    record_marks=','.join('?' for _ in record_ids)
    with root.connect() as c:
     match_rows=[tuple(row) for row in c.execute('SELECT match_id,reason,created FROM excluded_matches WHERE match_id IN ('+match_marks+')',tuple(selected))]
     if record_ids:record_rows=[tuple(row) for row in c.execute('SELECT id,reason,created FROM excluded_records WHERE id IN ('+record_marks+')',tuple(record_ids))]
     if match_rows:c.executemany('DELETE FROM excluded_matches WHERE match_id=?',[(row[0],) for row in match_rows])
     if record_rows:c.executemany('DELETE FROM excluded_records WHERE id=?',[(row[0],) for row in record_rows])
    if match_rows or record_rows:root.load_additions()
   try:
    report=target.import_save(None,entry['filename'],selected_matches=selected,parsed=entry['parsed'],source_sha=entry['sha'],source_fingerprints=entry['payload_fingerprints'],source_path=entry.get('source_path'))
   except Exception:
    if match_rows or record_rows:
     with root.connect() as c:
      c.executemany('INSERT OR IGNORE INTO excluded_matches VALUES (?,?,?)',match_rows)
      c.executemany('INSERT OR IGNORE INTO excluded_records VALUES (?,?,?)',record_rows)
     root.load_additions()
    raise
 from recent_sync import attach_records
 report=attach_records(target,report)
 if entry.get('steam_snapshot'):
  try:
   from import_steam_sync import record_snapshot_lookups
   record_snapshot_lookups(module,entry['steam_snapshot'],selected)
  except Exception:pass
 if auto and sync_ids:
  try:
   from import_steam_sync import enqueue
   base_url='http://127.0.0.1:'+str(int(port)) if port else None
   report['steamSync']=enqueue(module,None,sync_ids,entry['target'],base_url,snapshot=entry.get('steam_snapshot'),source_sha=entry['sha'])
  except Exception as exc:
   report['steamSync']={'requested':True,'queued':False,'error':str(exc)}
 return report

def queue_sync(module,item,port=None):
 if not isinstance(item,dict) or not isinstance(item.get('session'),str) or not SESSION_ID.fullmatch(item['session']):raise ValueError('预览会话编号无效')
 selected=item.get('matchIds')
 if not isinstance(selected,list) or not selected or len(selected)>10000 or any(not isinstance(x,str) for x in selected):raise ValueError('补全对局列表无效')
 selected=list(dict.fromkeys(selected))
 root=main(module);root_key=str(root.DB.absolute());session=item['session']
 with LOCK:
  entries=[entry for entry in CACHE.values() if entry.get('root')==root_key and entry.get('session')==session and time.monotonic()-entry['created']<=TTL]
 if not entries:raise ValueError('预览会话已过期，请重新选择文件预览')
 unassigned=set(selected);assigned={}
 for entry in entries:
  hit=unassigned.intersection(entry.get('match_ids') or ())
  if not hit:continue
  for match_id in hit:assigned[match_id]=entry
  unassigned.difference_update(hit)
  if not unassigned:break
 if unassigned:raise ValueError('部分对局不在本次预览会话中，请重新选择文件预览')
 from import_steam_sync import enqueue,ensure_worker,merge_snapshots
 groups={};skipped=0
 for entry in entries:
  owned=[match_id for match_id in selected if assigned.get(match_id) is entry]
  if not owned:continue
  snapshot=entry.get('steam_snapshot')
  if not isinstance(snapshot,dict) or not snapshot.get('owner'):
   skipped+=len(owned);continue
  groups.setdefault((entry['target'],snapshot['owner']),[]).append({'snapshot':snapshot,'match_ids':owned,'sha':entry.get('sha','')})
 specs=[];unsupported=[]
 for (target_id,owner),parts in groups.items():
  merged,missing,collision=merge_snapshots([(part['snapshot'],part['match_ids']) for part in parts])
  if collision:
   for part in parts:
    single,missing_one,_=merge_snapshots([(part['snapshot'],part['match_ids'])])
    specs.append({'target_id':target_id,'selected_matches':part['match_ids'],'snapshot':single,'source_sha':part['sha']})
    unsupported.extend(missing_one)
  else:
   shas=sorted({part['sha'] for part in parts if part.get('sha')})
   source_sha=shas[0] if len(shas)==1 else (hashlib.sha256('|'.join(shas).encode()).hexdigest() if shas else '')
   specs.append({'target_id':target_id,'selected_matches':[match_id for part in parts for match_id in part['match_ids']],'snapshot':merged,'source_sha':source_sha})
   unsupported.extend(missing)
 base_url='http://127.0.0.1:'+str(int(port)) if port else None
 infos=[];errors=[]
 for spec in specs:
  try:infos.append(enqueue(module,None,spec['selected_matches'],spec['target_id'],None,snapshot=spec['snapshot'],source_sha=spec['source_sha']))
  except Exception as exc:errors.append(str(exc))
 queued=[info for info in infos if info.get('queued')]
 worker=None
 if queued and base_url:
  try:worker=ensure_worker(base_url)
  except Exception as exc:errors.append(str(exc))
 result={'requested':True,'queued':bool(queued)}
 if queued:
  result['pendingMatches']=sum(int(info.get('pendingMatches',0)) for info in queued)
  result['pendingPlayers']=sum(int(info.get('pendingPlayers',0)) for info in queued)
  if any(info.get('unsupportedMatches') for info in queued):result['unsupportedMatches']=sum(int(info.get('unsupportedMatches',0)) for info in queued)
  if worker is not None:result['worker']=worker
 else:
  message=next((info.get('message') for info in infos if info.get('message')), '')
  if message:result['message']=message
 if errors:result['error']='；'.join(errors[-3:])
 elif skipped and not queued:result['error']='没有可用的 Steam 查询快照，未能启动自动补全'
 return {'steamSync':result,'skippedMatches':skipped,'unsupportedMatches':len(set(unsupported))}

def release(module,item):
 if not isinstance(item,dict) or not isinstance(item.get('session'),str) or not SESSION_ID.fullmatch(item['session']):raise ValueError('预览会话编号无效')
 root=main(module);root_key=str(root.DB.absolute());session=item['session']
 with LOCK:
  tokens=[token for token,entry in CACHE.items() if entry.get('root')==root_key and entry.get('session')==session]
  for token in tokens:CACHE.pop(token,None)
  sessions=[key for key in PREVIEW_SESSIONS if key[0]==root_key and key[2]==session]
  for key in sessions:PREVIEW_SESSIONS.pop(key,None)
 return {'released':len(tokens),'sessions':len(sessions)}
