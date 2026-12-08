"""Ephemeral previews; only explicit selection commits change a library."""
import collections,hashlib,threading,time,uuid
from libraries import main,context

LOCK=threading.RLock()
CACHE=collections.OrderedDict()
TTL=1200

def preview(module,raw,filename,target_id):
 root=main(module)
 if len(raw)>32000000:raise ValueError('单份存档上限32MB')
 target=context(root,target_id)
 from save_importer import parse_backup,validate_restored_records
 kind=getattr(target,'PARSER_KIND','legacy' if target.LIBRARY_KIND=='legacy' else 'current')
 if kind=='legacy':
  from legacy_parser import parse_legacy_backup as parse_backup
 elif kind=='auto':
  from auto_save_parser import parse_backup
 from recent_sync import get_config
 scope=get_config(root)['scope']
 records,report=parse_backup(raw,scope=scope);validate_restored_records(records,require_complete=True)
 grouped={}
 for row in records:grouped.setdefault(row['matchId'],[]).append(row)
 with root.LOCK,target.LOCK,target.connect() as c:
  excluded={r['match_id'] for r in c.execute('SELECT match_id FROM excluded_matches')}
  excluded_ids={r['id'] for r in c.execute('SELECT id FROM excluded_records')};known=set(target.BYID)
 matches=[]
 for mid,people in grouped.items():
  row=people[0];fresh=sum(r['id'] not in known and r['id'] not in excluded_ids and mid not in excluded for r in people)
  from loadout_versions import would_change
  new_versions=sum(would_change(target,r) for r in people if r['id'] in known and r['id'] not in excluded_ids and mid not in excluded)
  matches.append({'newVersions':new_versions,'matchId':mid,'date':row['date'],'boss':row['boss'],'depth':row['depth'],'modeName':row.get('modeName','深夜'),'playerCount':row.get('playerCount',3),'win':row['win'],'minutes':row['minutes'],'newPeople':fresh,
   'status':'可导入' if fresh else '可补充配装版本' if new_versions else '此前已排除' if mid in excluded or any(r['id'] in excluded_ids for r in people) else '库中已存在',
   'players':[{'name':r['name'],'role':r['role'],'identity':r['identity']} for r in people]})
 matches.sort(key=lambda r:(r['date'],r['matchId']),reverse=True);token=uuid.uuid4().hex
 with LOCK:
  for old,entry in list(CACHE.items()):
   if time.monotonic()-entry['created']>TTL:CACHE.pop(old,None)
  CACHE[token]={'root':str(root.DB.absolute()),'target':target_id,'raw':raw,'filename':filename,'parsed':(records,report),'scope':scope,'created':time.monotonic()}
  while len(CACHE)>4:CACHE.popitem(last=False)
 return {'token':token,'filename':filename,'targetLibrary':target_id,'targetLibraryName':target.LIBRARY_TITLE,'matches':matches,'report':report,'expiresInSeconds':TTL}

def commit(module,item):
 if not isinstance(item,dict) or not isinstance(item.get('token'),str):raise ValueError('导入预览编号无效')
 selected=item.get('matchIds')
 if not isinstance(selected,list) or not selected or len(selected)>100 or any(not isinstance(x,str) for x in selected):raise ValueError('请勾选1～100场对局')
 root=main(module)
 with LOCK:
  entry=CACHE.get(item['token'])
  if not entry or entry['root']!=str(root.DB.absolute()) or time.monotonic()-entry['created']>TTL:raise ValueError('存档预览已过期，请重新选择文件预览')
 with root.LOCK:
  target=context(root,entry['target'])
  with target.LOCK:
   report=target.import_save(entry['raw'],entry['filename'],selected_matches=selected,parsed=entry['parsed'])
 from recent_sync import attach_records
 return attach_records(target,report)
